"""mesh/tsdf: fuse depth maps with their poses into a triangle mesh (Open3D, runs anywhere).

Inputs by name: `preview` (snapshot JSON), `poses` and `intrinsics` (JSON, keyed by photo id),
`depth/<id>` (16-bit PNG, mm), `confidence/<id>` (8-bit PNG, ARKit 0..2), `image/<id>` (optional
working image; the mesh is coloured only when some are given). Poses are objects, never arrays.

The fusion is `recon.surface.Surface`, the same one the preview grows photograph by photograph
(ADR-0001).

The phone's own poses fuse by default (`poses: "prior"`). On ARKitScenes 42444858 (E2E-1,
2026-12-22) the preview's aligned poses gave 2,273 pieces and a 4.55 m tall room; ARKit's gave one
piece of 193,573 of 199,768 faces and 2.48 m. A preview component is fitted to the priors as a
whole, so its local error is larger than the tracking's.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import open3d as o3d
from PIL import Image
from scipy.spatial.transform import Rotation

from recon import limits, surface

DEFAULT_VOXEL_M = surface.VOXEL_M
DEFAULT_TRUNC_M = surface.TRUNC_M
DEFAULT_DEPTH_TRUNC_M = surface.DEPTH_MAX_M
DEFAULT_MIN_CONFIDENCE = surface.MIN_CONFIDENCE
DEFAULT_MIN_WEIGHT = surface.MIN_WEIGHT


def _load(inputs: dict[str, Path], name: str) -> dict | list:
    return json.loads(inputs[name].read_text()) if name in inputs else {}


def uid(record: dict) -> str:
    """A photo id is unique only within its run, so a record carrying its run is keyed by both."""
    pid = record["photo_id"]
    return f"{record['run_id']}/{pid}" if record.get("run_id") else pid


def _by_photo(records: dict | list) -> dict:
    """Per-photo records arrive as a list of records or as a mapping keyed by photo."""
    return {uid(r): r for r in records} if isinstance(records, list) else records


def world_to_cam(pose: dict) -> np.ndarray:
    """The 4x4 world-to-camera transform for a wire pose `{position, orientation, direction}`."""
    q, p = pose["orientation"], pose["position"]
    t = np.eye(4)
    t[:3, :3] = Rotation.from_quat([q["x"], q["y"], q["z"], q["w"]]).as_matrix()
    t[:3, 3] = [p["x"], p["y"], p["z"]]
    return t if pose.get("direction") == "world_to_camera" else np.linalg.inv(t)


def _pose_and_intrinsics(
    pid: str, mode: str, snapshot: dict, poses: dict, intrinsics: dict
) -> tuple[dict, dict] | None:
    # Inputs named by photo alone (one run) match a camera by its photo id; otherwise by both.
    def key(c: dict) -> str:
        return uid(c) if "/" in pid else c["photo_id"]

    cams = (c for c in snapshot.get("cameras", []) if c.get("photo_id"))
    cam = next((c for c in cams if key(c) == pid), None)
    if mode == "preview" and cam is not None and cam.get("registered"):
        pose = cam
    else:
        # `preview` mode also lands here for a held photo: its prior is the best pose there is.
        pose = poses.get(pid)
    if pose is None:
        return None
    intr = intrinsics.get(pid) or (cam or {}).get("intrinsics")
    return (pose, intr) if intr else None


def _masked_depth(pid: str, inputs: dict[str, Path], min_conf: int) -> np.ndarray:
    limits.check_pixels(inputs[f"depth/{pid}"], what=f"depth/{pid}", most=limits.DEPTH_PIXELS)
    depth = np.asarray(Image.open(inputs[f"depth/{pid}"]))
    if depth.dtype != np.uint16:
        raise ValueError(f"{pid}: depth must be a 16-bit PNG in millimetres")
    conf_name = f"confidence/{pid}"
    conf = None
    if conf_name in inputs:
        limits.check_pixels(inputs[conf_name], what=conf_name, most=limits.DEPTH_PIXELS)
        conf = np.asarray(Image.open(inputs[conf_name]))
    return surface.masked_depth(depth, conf, min_conf)


def _colour(pid: str, inputs: dict[str, Path]) -> np.ndarray | None:
    name = f"image/{pid}"
    if name not in inputs:
        return None
    limits.check_pixels(inputs[name], what=name)
    return np.asarray(Image.open(inputs[name]).convert("RGB"))


def run(inputs: dict[str, Path], params: dict, workdir: Path) -> dict[str, Path]:
    snapshot = _load(inputs, "preview")
    poses, intrinsics = (_by_photo(_load(inputs, n)) for n in ("poses", "intrinsics"))
    mode = params.get("poses", "prior")
    if mode not in ("preview", "prior"):
        raise ValueError(f"params.poses must be 'preview' or 'prior', not {mode!r}")
    min_conf = int(params.get("min_confidence", DEFAULT_MIN_CONFIDENCE))
    voxel = float(params.get("voxel_length", DEFAULT_VOXEL_M))
    trunc = float(params.get("sdf_trunc", DEFAULT_TRUNC_M))
    depth_max = float(params.get("depth_trunc", DEFAULT_DEPTH_TRUNC_M))
    min_weight = float(params.get("min_weight", DEFAULT_MIN_WEIGHT))
    coloured = any(n.startswith("image/") for n in inputs)

    fused = surface.Surface(voxel=voxel, trunc=trunc, depth_max=depth_max, coloured=coloured)
    used, skipped = 0, []
    for name in sorted(n for n in inputs if n.startswith("depth/")):
        pid = name.removeprefix("depth/")
        found = _pose_and_intrinsics(pid, mode, snapshot, poses, intrinsics)
        if found is None:
            skipped.append(pid)
            continue
        pose, intr = found
        depth = _masked_depth(pid, inputs, min_conf)
        rgb = _colour(pid, inputs) if coloured else None
        if not fused.integrate(pid, depth, intr, world_to_cam(pose), rgb):
            skipped.append(pid)
            continue
        used += 1
    if used == 0:
        raise ValueError(
            "nothing to fuse: no depth map had both a pose and usable depth "
            f"(skipped {len(skipped)})"
        )

    mesh = fused.extract(min_weight)
    if len(mesh.triangles) == 0:
        raise ValueError(f"the {used} depth maps fused to an empty surface")

    ply = workdir / "mesh.ply"
    o3d.io.write_triangle_mesh(str(ply), mesh)
    glb = workdir / "mesh.glb"
    glb.write_bytes(surface.to_glb(mesh))
    return {"mesh_ply": ply, "mesh_glb": glb}
