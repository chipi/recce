"""datasheet/full: the datasheet of a full pass (RC-03 §5.2), from the mesh and the preview."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import trimesh

STATEMENTS = {
    "metric": "True size, in metres, from exact poses.",
    "metric-from-priors": (
        "Metres from the device's own pose estimates; not checked against a reference."
    ),
    "scaled-by-markers": "True size, from references in the scene.",
    "arbitrary": "Size unknown.",
}


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


_SOURCE_LIMIT = {
    True: "Built from the photographs alone: the size is unknown until a known distance or a "
    "marker sets it, and surfaces without texture are missing.",
    False: "The mesh is fused from the phone's depth maps; where depth was missing or low "
    "confidence the surface is absent.",
}


def _surface(inputs: dict[str, Path]) -> trimesh.Trimesh:
    """The fused surface, or without depth the dense mesh. Cached inputs have no file
    extension, so the format is named instead of guessed."""
    if "mesh_ply" in inputs:
        return trimesh.load(inputs["mesh_ply"], file_type="ply", process=False)
    if "mesh_dense_glb" in inputs:
        return trimesh.load(inputs["mesh_dense_glb"], file_type="glb", force="mesh")
    return trimesh.Trimesh()


def run(inputs: dict[str, Path], params: dict, workdir: Path) -> dict[str, Path]:
    snapshot: dict = json.loads(inputs["preview"].read_text()) if "preview" in inputs else {}
    counts = params.get("counts", {})
    fusion = params.get("fusion") or {}
    from_photos = "mesh_ply" not in inputs  # no depth: the photographs alone
    state = "arbitrary" if from_photos else snapshot.get("scale_state", "arbitrary")
    mesh = _surface(inputs)
    verts = np.asarray(mesh.vertices) if len(mesh.vertices) else np.zeros((1, 3))
    cameras = snapshot.get("cameras", [])
    registered = sum(1 for c in cameras if c.get("registered"))
    sfm = json.loads(inputs["sfm_stats"].read_text()) if "sfm_stats" in inputs else {}
    if from_photos and "images" in sfm:
        registered = int(sfm["images"])  # the preview places nothing without depth; COLMAP did
    metric = state.startswith("metric") or state == "scaled-by-markers"
    limits = ["Coverage was not computed in this pass.", _SOURCE_LIMIT[from_photos]]
    if state != "arbitrary":
        limits.append("No accuracy check: no reference or check points were given.")

    sheet: dict[str, Any] = {
        "datasheet": 1,
        "reconstruction": "rec-" + str(params.get("job_id", "unknown")).removeprefix("job-"),
        "kind": "full",
        "made_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "scale": {"state": state, "statement": STATEMENTS.get(state, "Size unknown.")},
        "registration": {"photos": counts.get("photos", len(cameras)), "registered": registered},
        "mesh": {
            "vertices": len(verts),
            "triangles": len(mesh.faces),
            "bbox_min": verts.min(axis=0).round(4).tolist(),
            "bbox_max": verts.max(axis=0).round(4).tolist(),
            "unit": "m" if metric else "model units",
            "depth_maps": counts.get("depth_maps"),
            "poses": fusion.get("poses"),
            "min_confidence": fusion.get("min_confidence"),
        },
        "products": []
        if from_photos
        else [
            {"kind": "mesh", "file": "products/mesh.glb", "sha256": _sha256(inputs["mesh_glb"])},
            {
                "kind": "mesh_ply",
                "file": "products/mesh.ply",
                "sha256": _sha256(inputs["mesh_ply"]),
            },
        ],
        "limits": limits,
    }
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
        )
    if sfm:
        sheet["sfm"] = sfm
    if "frame" in snapshot:
        sheet["frame"] = snapshot["frame"]
    out = workdir / "datasheet.json"
    out.write_text(json.dumps(sheet, indent=2))
    return {"datasheet": out}
