"""mesh/tsdf: fuse depth maps with their poses into a triangle mesh (Open3D, runs anywhere).

Inputs by name: `preview` (snapshot JSON), `poses` and `intrinsics` (JSON, keyed by photo id),
`depth/<id>` (16-bit PNG, mm), `confidence/<id>` (8-bit PNG, ARKit 0..2), `image/<id>` (optional
working image; the mesh is coloured only when some are given). Poses are objects, never arrays.

The fusion uses Open3D's tensor VoxelBlockGrid, not the legacy ScalableTSDFVolume: in Open3D 0.20
the legacy volume returned an empty mesh for every synthetic scene tried here, even one frame at
the identity pose, as RC-P10 found; the cause was not diagnosed.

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
import open3d.core as o3c
import trimesh
from PIL import Image
from scipy.spatial.transform import Rotation

DEFAULT_VOXEL_M = 0.02
DEFAULT_TRUNC_M = 0.08
DEFAULT_DEPTH_TRUNC_M = 5.0  # LiDAR depth is unreliable beyond a few metres
DEFAULT_MIN_CONFIDENCE = 2  # RC-P10 kept ARKit's confidence 2 only
# Open3D keeps a voxel only when its weight exceeds this; 1 drops what a single view saw, and its
# own default of 3 drops most of a sparse photo set.
DEFAULT_MIN_WEIGHT = 1.0
BLOCK_RESOLUTION = 16
INITIAL_BLOCKS = 10000  # the grid grows past this on its own

# World is z up; glTF is y up, so the browser copy is rotated -90 degrees about x.
_ZUP_TO_YUP = np.array([[1, 0, 0, 0], [0, 0, 1, 0], [0, -1, 0, 0], [0, 0, 0, 1]], dtype=float)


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
    depth = np.asarray(Image.open(inputs[f"depth/{pid}"]))
    if depth.dtype != np.uint16:
        raise ValueError(f"{pid}: depth must be a 16-bit PNG in millimetres")
    conf_name = f"confidence/{pid}"
    if conf_name in inputs and min_conf > 0:
        h, w = depth.shape
        conf = Image.open(inputs[conf_name])
        if conf.size != (w, h):
            conf = conf.resize((w, h), Image.NEAREST)
        depth = np.where(np.asarray(conf) >= min_conf, depth, 0).astype(np.uint16)
    return depth


def _k_matrix(intr: dict, w: int, h: int) -> o3c.Tensor:
    # ARKit depth is smaller than the colour image, so the intrinsics scale with it.
    sx, sy = w / intr["width"], h / intr["height"]
    return o3c.Tensor(
        np.array(
            [
                [intr["fx"] * sx, 0, intr["cx"] * sx],
                [0, intr["fy"] * sy, intr["cy"] * sy],
                [0, 0, 1],
            ]
        ),
        o3c.float64,
    )


def _colour_image(pid: str, inputs: dict[str, Path], w: int, h: int) -> o3d.t.geometry.Image:
    name = f"image/{pid}"
    if name in inputs:
        rgb = np.asarray(Image.open(inputs[name]).convert("RGB").resize((w, h)))
    else:
        rgb = np.full((h, w, 3), 128, np.uint8)  # a view without an image must still integrate
    return o3d.t.geometry.Image(o3c.Tensor(np.ascontiguousarray(rgb)))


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

    grid = o3d.t.geometry.VoxelBlockGrid(
        attr_names=("tsdf", "weight", "color") if coloured else ("tsdf", "weight"),
        attr_dtypes=(o3c.float32,) * (3 if coloured else 2),
        attr_channels=(1, 1, 3) if coloured else (1, 1),
        voxel_size=voxel,
        block_resolution=BLOCK_RESOLUTION,
        block_count=INITIAL_BLOCKS,
        device=o3c.Device("CPU:0"),
    )
    used, skipped = 0, []
    for name in sorted(n for n in inputs if n.startswith("depth/")):
        pid = name.removeprefix("depth/")
        found = _pose_and_intrinsics(pid, mode, snapshot, poses, intrinsics)
        if found is None:
            skipped.append(pid)
            continue
        pose, intr = found
        depth = _masked_depth(pid, inputs, min_conf)
        if not np.any((depth > 0) & (depth < depth_max * 1000)):
            skipped.append(pid)
            continue
        h, w = depth.shape
        k, ext = _k_matrix(intr, w, h), o3c.Tensor(world_to_cam(pose), o3c.float64)
        d_img = o3d.t.geometry.Image(o3c.Tensor(np.ascontiguousarray(depth)))
        mult = trunc / voxel
        blocks = grid.compute_unique_block_coordinates(d_img, k, ext, 1000.0, depth_max, mult)
        if coloured:
            c_img = _colour_image(pid, inputs, w, h)
            grid.integrate(blocks, d_img, c_img, k, k, ext, 1000.0, depth_max, mult)
        else:
            grid.integrate(blocks, d_img, k, ext, 1000.0, depth_max, mult)
        used += 1
    if used == 0:
        raise ValueError(
            "nothing to fuse: no depth map had both a pose and usable depth "
            f"(skipped {len(skipped)})"
        )

    mesh = grid.extract_triangle_mesh(weight_threshold=min_weight).to_legacy()
    if len(mesh.triangles) == 0:
        raise ValueError(f"the {used} depth maps fused to an empty surface")
    mesh.compute_vertex_normals()

    colours = None
    if coloured and mesh.has_vertex_colors():
        colours = np.asarray(mesh.vertex_colors)
        if colours.max() <= 1.0:
            colours = colours * 255
        mesh.vertex_colors = o3d.utility.Vector3dVector(colours / 255.0)
        colours = colours.astype(np.uint8)
    ply = workdir / "mesh.ply"
    o3d.io.write_triangle_mesh(str(ply), mesh)
    tm = trimesh.Trimesh(
        np.asarray(mesh.vertices),
        np.asarray(mesh.triangles),
        vertex_colors=colours,
        process=False,
    )
    tm.apply_transform(_ZUP_TO_YUP)
    glb = workdir / "mesh.glb"
    glb.write_bytes(tm.export(file_type="glb"))
    return {"mesh_ply": ply, "mesh_glb": glb}
