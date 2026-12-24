"""mesh/textured: texture the fused mesh with the working photographs (recon.texture).

Inputs by name: `mesh_ply` (from mesh/tsdf), and the inputs mesh/tsdf fused from: `preview`,
`poses`, `intrinsics`, `depth/<id>`, `image/<id>`; and `look/<id>`, which paints the texture in
place of `image/<id>` where there is one. The intrinsics are for the photograph as taken;
the working copy is smaller, so they are scaled by the ratio of widths. A photograph whose working
copy has another aspect ratio, or that has no pose, is left out. The depth map serves only the
occlusion check, unmasked.

Without working images there is nothing to texture: the stage writes only its statistics, with
`textured: false`, and the job goes on with the vertex-coloured mesh.

The mesh is decimated first (`target_faces`), so the file opens on a phone: 400,000 faces gave a
29.7 MB GLB of the 529-photograph living room (overnight plan, phase 1).
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import numpy as np
import open3d as o3d
from PIL import Image

from recon import limits, surface, texture

from .mesh_tsdf import _by_photo, _load, _pose_and_intrinsics, world_to_cam

DEFAULT_TARGET_FACES = 400_000
DEFAULT_IMAGE_SCALE = 0.6


def _views(inputs: dict[str, Path], mode: str) -> tuple[list[texture.View], list[str]]:
    snapshot = _load(inputs, "preview")
    poses, intrinsics = (_by_photo(_load(inputs, n)) for n in ("poses", "intrinsics"))
    views, skipped = [], []
    for name in sorted(n for n in inputs if n.startswith("image/")):
        pid = name.removeprefix("image/")
        found = _pose_and_intrinsics(pid, mode, snapshot, poses, intrinsics)
        if found is None:
            skipped.append(pid)
            continue
        pose, intr = found
        painted = inputs.get(f"look/{pid}", inputs[name])
        limits.check_pixels(painted, what=name)
        image = Image.open(painted).convert("RGB")
        s = image.width / intr["width"]
        if abs(image.height - intr["height"] * s) > 2:
            skipped.append(pid)
            continue
        k = np.array(
            [[intr["fx"] * s, 0, intr["cx"] * s], [0, intr["fy"] * s, intr["cy"] * s], [0, 0, 1]]
        )
        depth_name = f"depth/{pid}"
        depth = None
        if depth_name in inputs:
            limits.check_pixels(inputs[depth_name], what=depth_name, most=limits.DEPTH_PIXELS)
            depth = np.asarray(Image.open(inputs[depth_name])).astype(np.float32) / 1000.0
        views.append(texture.View(pid, image, k, world_to_cam(pose), depth))
    return views, skipped


def run(inputs: dict[str, Path], params: dict, workdir: Path) -> dict[str, Path]:
    stats_path = workdir / "texture.json"
    mode = params.get("poses", "prior")
    views, skipped = _views(inputs, mode)
    if not views:
        stats_path.write_text(
            json.dumps({"textured": False, "reason": "no working image with a pose"})
        )
        return {"texture_stats": stats_path}

    # An agent stores inputs by hash without a suffix, and Open3D reads by suffix.
    ply = workdir / "fused.ply"
    shutil.copyfile(inputs["mesh_ply"], ply)
    mesh = o3d.io.read_triangle_mesh(str(ply))
    fused_faces = len(mesh.triangles)
    if fused_faces == 0:
        raise ValueError("the fused mesh has no faces")
    target = int(params.get("target_faces", DEFAULT_TARGET_FACES))
    if target and fused_faces > target:
        mesh = mesh.simplify_quadric_decimation(target_number_of_triangles=target)
    looks = sum(f"look/{v.key}" in inputs for v in views)
    image_scale = float(params.get("image_scale", DEFAULT_IMAGE_SCALE))
    scene, stats = texture.textured_scene(
        np.asarray(mesh.vertices),
        np.asarray(mesh.triangles),
        np.asarray(mesh.vertex_colors) if mesh.has_vertex_colors() else None,
        views,
        image_scale=image_scale,
        # The correction pulls towards the vertex colours, which are the matching ones.
        colour_correct=not looks,
    )
    scene.apply_transform(surface.ZUP_TO_YUP)
    glb = workdir / "mesh_textured.glb"
    scene.export(glb)
    stats_path.write_text(
        json.dumps(
            {
                "textured": True,
                "poses": mode,
                "image_scale": image_scale,
                **({"look_images": looks} if looks else {}),
                "fused_faces": fused_faces,
                **stats,
                "skipped": len(skipped),
                "glb_bytes": glb.stat().st_size,
            }
        )
    )
    return {"mesh_textured_glb": glb, "texture_stats": stats_path}
