"""datasheet/full: the datasheet of a full pass (RC-03 §5.2), from the mesh and the preview."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np

from recon.capture_set import YUP_TO_ZUP

from . import memory, mesh_size

STATEMENTS = {
    "metric": "True size, in metres, from exact poses.",
    "metric-from-priors": (
        "Metres from the device's own pose estimates; not checked against a reference."
    ),
    "scaled-by-markers": "True size, from references in the scene.",
    "arbitrary": "Size unknown.",
}


def _sha256(path: Path) -> str:
    with path.open("rb") as fh:
        return hashlib.file_digest(fh, "sha256").hexdigest()


# Below this share of its photographs placed, a pass says so before anything else.
LOW_SHARE = 0.8

_SOURCE_LIMIT = {
    True: "Built from the photographs alone: the size is unknown until a known distance or a "
    "marker sets it, and surfaces without texture are missing.",
    False: "The mesh is fused from the phone's depth maps; where depth was missing or low "
    "confidence the surface is absent.",
}


def _surface(inputs: dict[str, Path]) -> mesh_size.Size:
    """The fused surface, or without depth the dense mesh, z-up as the stated frame is: the PLY
    is already, a product GLB is y-up (recon.export)."""
    if "mesh_ply" in inputs:
        return mesh_size.of_ply(inputs["mesh_ply"])
    if "mesh_dense_glb" in inputs:
        return mesh_size.of_glb(inputs["mesh_dense_glb"], np.array(YUP_TO_ZUP))
    return mesh_size.Size()


def _scale_and_limits(from_photos: bool, sfm: dict, snapshot: dict) -> tuple[str, list[str]]:
    """The scale state, and the limits a reader is told about the size and the source."""
    if from_photos and "scale" in sfm:
        state = sfm["scale"]
    else:
        # A model built at the device's poses (no scale of its own) is in the device's metres.
        state = snapshot.get("scale_state", "arbitrary")
    by_markers = sfm.get("markers") if state == "scaled-by-markers" else None
    source = _SOURCE_LIMIT[from_photos]
    if from_photos and state.startswith("metric"):
        source = "Built from the photographs at the device's poses; surfaces without texture "
        source += "are missing."
    if by_markers:
        source = "Built from the photographs alone, sized by printed markers; surfaces without "
        source += "texture are missing."
    limits = ["Coverage was not computed in this pass.", source]
    if by_markers and by_markers.get("check") is not None:
        limits.append(
            f"Scale from {by_markers['markers']} printed markers ({by_markers['from']}); the "
            f"markers' sides agree with it within {by_markers['check'] * 100:.1f}%."
        )
    elif state != "arbitrary":
        limits.append("No accuracy check: no reference or check points were given.")
    return state, limits


def _working(
    snapshot: dict, inputs: dict[str, Path], sfm: dict, texture: dict, dense: dict
) -> dict:
    """The sizes this pass worked at: the copies the Studio sent, then each stage's own."""
    working = snapshot.get("working")
    if not working:
        return {}
    found: dict[str, Any] = {k: working[k] for k in ("long_side", "jpeg_quality") if k in working}
    if "image_long_side" in sfm:
        found["sfm"] = {k: sfm[k] for k in ("image_long_side", "features")}
    if "mesh_dense_glb" in inputs and "dense" in sfm:
        found["mesh_dense"] = sfm["dense"]["mesh_dense"] | dense.get("mesh_dense", {})
    if "splat_ply" in inputs and "image_long_side" in sfm:
        own = dense.get("splat", {})
        asked = own.get("splat_resolution", memory.SPLAT_RESOLUTION)
        found["splat"] = {
            "max_resolution": min(asked, sfm["image_long_side"]),
            "steps": own.get("splat_steps", memory.SPLAT_STEPS),
        }
    if "image_scale" in texture:
        found["texture"] = {"image_scale": texture["image_scale"]}
    look = {"texture": texture.get("look_images"), "dense_and_splat": sfm.get("look_images")}
    if used := {k: v for k, v in look.items() if v}:
        found["look_images"] = used
    return found


def _built_in(state: str, frame: str) -> dict:
    """What a product's own entry states of its size and frame."""
    metric = state.startswith("metric") or state == "scaled-by-markers"
    return {"scale": state, "unit": "m" if metric else "model units", "frame": frame}


def _frames(from_photos: bool, sfm: dict, state: str) -> tuple[dict, dict]:
    """What the fused surface and what the camera model's products were each built in. A model
    that solved the photographs on their own states a `scale` or `upright` of its own; it shares
    neither with a surface fused at the phone's poses."""
    own = "scale" in sfm or "upright" in sfm
    if from_photos:
        both = _built_in(state, "the model's own" if own else "the device's")
        return both, both
    fused = _built_in(state, "the device's")
    if not own:
        return fused, fused
    return fused, _built_in(sfm.get("scale", "arbitrary"), "the model's own")


def _sfm_limits(sfm: dict) -> list[str]:
    limits = []
    if left := sfm.get("without_poses"):
        if (placed := sfm.get("without_poses_placed")) is None:
            limits.append(f"{left} photographs without phone poses were not used.")
        else:
            rest = f", {left - placed} not" if left > placed else ""
            limits.append(
                f"{left} photographs came without phone poses: {placed} were placed against the"
                f" posed ones{rest}."
            )
    if sfm.get("upright", {}).get("determined") is False:
        limits.append("Orientation not determined: the model is not turned upright.")
    if relaxed := sfm.get("relaxed"):
        one = len(relaxed) == 1
        limits.append(
            f"{len(relaxed)} {'photograph was' if one else 'photographs were'} placed with relaxed"
            f" thresholds; {'its position is' if one else 'their positions are'} less certain."
        )
    return limits


def _guarded_limits(sfm: dict) -> list[str]:
    limits = []
    if left := sfm.get("guarded"):
        limits.append(
            f"{left} {'photograph was' if left == 1 else 'photographs were'} left out because too"
            f" few points held {'it' if left == 1 else 'them'}."
        )
    if sfm.get("sift_on_cpu"):
        limits.append(
            "Features were looked for on the processor: the graphics card's SIFT has no"
            " domain-size pooling."
        )
    return limits


def _placement(sfm: dict, registration: dict, limits: list[str]) -> None:
    """The share of the photographs placed and the separate pieces; a low share leads `limits`.
    Those placed with relaxed thresholds are listed."""
    if relaxed := sfm.get("relaxed"):
        registration["relaxed"] = relaxed
    photos, registered = registration["photos"], registration["registered"]
    pieces = len(sfm.get("models") or []) if isinstance(sfm.get("models"), list) else 0
    if not (photos and pieces):
        return
    share = registered / photos
    registration |= {"share": round(share, 3), "pieces": pieces}
    if share >= LOW_SHARE:
        return
    apart = f" They fall into {pieces} separate pieces." if pieces > 1 else ""
    limits.insert(
        0,
        f"Only {registered} of {photos} photographs could be placed: the others did not connect"
        f" to them. The model covers what those {registered} saw.{apart}",
    )


def _frame(snapshot: dict, sfm: dict) -> dict:
    """The datasheet's `frame`. The preview's own frame has no up for a set without a phone's
    gravity; when the pass turned the model upright, up is +z, whatever the preview knew."""
    frame = snapshot.get("frame")
    if not isinstance(frame, dict):
        return {}
    if frame.get("up") is None and sfm.get("upright", {}).get("determined") is True:
        frame = {**frame, "up": "+z"}
    return {"frame": frame}


def _made_from(snapshot: dict) -> dict:
    """The datasheet's `inputs`: what the model was made from, by hash, and what was left out
    (RFC-0022). The Studio's list, printed as given; nothing when it sent none."""
    listed = snapshot.get("inputs")
    if not isinstance(listed, dict):
        return {}
    return {"inputs": {"photos": listed.get("photos", []), "omitted": listed.get("omitted", [])}}


def _provenance(params: dict, working: dict) -> dict:
    """How it was made: the workflow, the server and nodes, the working sizes; those known."""
    found = {k: params.get(k) for k in ("workflow", "made_by")} | {"working": working}
    return {k: v for k, v in found.items() if v}


def run(inputs: dict[str, Path], params: dict, workdir: Path) -> dict[str, Path]:
    snapshot: dict = json.loads(inputs["preview"].read_text()) if "preview" in inputs else {}
    counts = params.get("counts", {})
    fusion = params.get("fusion") or {}
    from_photos = "mesh_ply" not in inputs  # no depth: the photographs alone
    sfm = json.loads(inputs["sfm_stats"].read_text()) if "sfm_stats" in inputs else {}
    state, limits = _scale_and_limits(from_photos, sfm, snapshot)
    mesh = _surface(inputs)
    # A pass with no vertex at all has always stated one, at the origin.
    low, high = (mesh.low, mesh.high) if mesh.vertices else (np.zeros(3), np.zeros(3))
    cameras = snapshot.get("cameras", [])
    registered = sum(1 for c in cameras if c.get("registered"))
    # The pass's own cameras, not the preview's: it may not have run. COLMAP's where the pass
    # solved them, else the poses the Studio sent, which the surface was fused at.
    listed = snapshot.get("inputs")
    if "images" in sfm:
        registered = int(sfm["images"])
    elif isinstance(listed, dict) and type(listed.get("posed")) is int:
        registered = max(listed["posed"], registered)
    fused, dense = _frames(from_photos, sfm, state)

    sheet: dict[str, Any] = {
        "datasheet": 1,
        "reconstruction": "rec-" + str(params.get("job_id", "unknown")).removeprefix("job-"),
        "kind": "full",
        "made_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "scale": {"state": state, "statement": STATEMENTS.get(state, "Size unknown.")}
        | ({"markers": sfm["markers"]} if sfm.get("markers") else {}),
        "registration": {"photos": counts.get("photos", len(cameras)), "registered": registered},
        "mesh": {
            "vertices": mesh.vertices or 1,
            "triangles": mesh.triangles,
            "bbox_min": low.round(4).tolist(),
            "bbox_max": high.round(4).tolist(),
            "unit": fused["unit"],
            "depth_maps": counts.get("depth_maps"),
            "poses": fusion.get("poses"),
            "min_confidence": fusion.get("min_confidence"),
        },
        "products": []
        if from_photos
        else [
            {"kind": "mesh", "file": "products/mesh.glb", "sha256": _sha256(inputs["mesh_glb"])}
            | fused,
            {
                "kind": "mesh_ply",
                "file": "products/mesh.ply",
                "sha256": _sha256(inputs["mesh_ply"]),
            }
            | fused,
        ],
        "limits": limits,
    }
    sheet["limits"] += _sfm_limits(sfm) + _guarded_limits(sfm)
    sheet["registration"] |= {k: sfm[k] for k in ("sift", "guarded") if k in sfm}
    if from_photos:
        _placement(sfm, sheet["registration"], sheet["limits"])
    texture: dict = {}
    if "texture_stats" in inputs:
        texture = json.loads(inputs["texture_stats"].read_text())
        sheet["texture"] = {
            k: texture[k]
            for k in ("textured", "faces", "textured_share", "views_used", "views", "reason")
            if k in texture
        }
        if texture.get("textured") and "mesh_textured_glb" in inputs:
            sheet["products"].append(
                {
                    "kind": "mesh_textured",
                    "file": "products/mesh_textured.glb",
                    "sha256": _sha256(inputs["mesh_textured_glb"]),
                    "triangles": texture.get("faces"),
                }
                | fused
            )
            sheet["limits"].append(
                "The textured mesh is decimated to "
                f"{texture.get('faces'):,} triangles; the mesh statistics are the fused surface's."
            )
    # The products beyond the textured mesh, each with what it is good for (plan, products).
    if "mesh_dense_glb" in inputs:
        sheet["products"].append(
            {
                "kind": "mesh_dense",
                "file": "products/mesh_dense.glb",
                "sha256": _sha256(inputs["mesh_dense_glb"]),
                "renderer": "OpenMVS",
                "good_for": "sharp where the photographs overlap well; holes on blank surfaces",
            }
            | dense
        )
    if "splat_ply" in inputs:
        sheet["products"].append(
            {
                "kind": "splat",
                "file": "products/splat.ply",
                "sha256": _sha256(inputs["splat_ply"]),
                "renderer": "Brush",
                "good_for": "reads as the photographs near where the camera stood; hazy elsewhere",
            }
            | dense
        )
    working = _working(snapshot, inputs, sfm, texture, params.get("dense_params") or {})
    if provenance := _provenance(params, working):
        sheet["provenance"] = provenance
    sheet.update(_made_from(snapshot))
    if sfm:
        # A photo-only model names its cameras (make, lens); one at given poses only counts them.
        sheet["sfm"] = ({"cameras": sfm["images"]} if "images" in sfm else {}) | sfm
    sheet.update(_frame(snapshot, sfm))
    out = workdir / "datasheet.json"
    out.write_text(json.dumps(sheet, indent=2))
    return {"datasheet": out}
