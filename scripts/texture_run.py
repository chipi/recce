"""Fuse a stored phone run's LiDAR into a mesh and texture it with the photographs (experiment).

Found 2026-12-24: Open3D's `project_images_to_albedo` runs only on x86-64 CPUs, so the texture step
fails on Apple silicon; the fused mesh (`mesh_vertex.glb`) is written before it. The texture goes
through a portable tool instead (overnight plan, phases 3 and 4).

    python scripts/texture_run.py ~/.cache/recce/phone-runs/run-xej684 out/ --confidence 1

The run folder is as the Studio stores it. Poses are the device's, converted to the engine's
convention as the Studio does on arrival. Writes `mesh_vertex.glb` (colour per vertex, as the
full pass does today) and `mesh_textured.glb` (the photographs projected into a texture atlas with
Open3D's `project_images_to_albedo`), both y up like every Studio GLB. Measures what the full pass
could gain before it changes; runs stay in the local data cache, never in git.
"""

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np
from pi_heif import register_heif_opener
from PIL import Image

from recon import surface, texture
from recon.service.preview_api import engine_pose, normalize_convention

register_heif_opener()


def load(folder: Path) -> tuple[list[dict], dict]:
    manifest = json.loads((folder / "manifest.json").read_text())
    records = json.loads((folder / "images.json").read_text())["images"]
    return sorted(records, key=lambda r: r["index"]), normalize_convention(
        manifest["pose_convention"]
    )


def world_to_cam(rec: dict, convention: dict) -> np.ndarray:
    rot, trans = engine_pose(rec["pose"], convention)
    t = np.eye(4)
    t[:3, :3] = np.asarray(rot)
    t[:3, 3] = np.asarray(trans)
    return t


def k_of(rec: dict, scale: float = 1.0) -> np.ndarray:
    k = rec["intrinsics"]
    return np.array(
        [[k["fx"] * scale, 0, k["cx"] * scale], [0, k["fy"] * scale, k["cy"] * scale], [0, 0, 1]]
    )


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("run", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--confidence", type=int, default=surface.MIN_CONFIDENCE)
    ap.add_argument("--voxel", type=float, default=surface.VOXEL_M)
    ap.add_argument("--min-weight", type=float, default=surface.MIN_WEIGHT)
    ap.add_argument(
        "--image-scale", type=float, default=0.5, help="photograph scale for the texture"
    )
    ap.add_argument("--target-faces", type=int, default=0, help="decimate the mesh to this first")
    args = ap.parse_args(argv)
    folder, out = args.run.expanduser(), args.out.expanduser()
    out.mkdir(parents=True, exist_ok=True)
    records, convention = load(folder)
    started = time.monotonic()

    fused = surface.Surface(voxel=args.voxel, coloured=True)
    for rec in records:
        depth = np.asarray(Image.open(folder / rec["depth"]))
        conf = np.asarray(Image.open(folder / rec["confidence"])) if rec.get("confidence") else None
        masked = surface.masked_depth(depth, conf, args.confidence)
        rgb = np.asarray(Image.open(folder / rec["file"]).convert("RGB"))
        k = rec["intrinsics"]
        intr = {
            "fx": k["fx"],
            "fy": k["fy"],
            "cx": k["cx"],
            "cy": k["cy"],
            "width": k["width"],
            "height": k["height"],
        }
        fused.integrate(rec["file"], masked, intr, world_to_cam(rec, convention), rgb)
    mesh = fused.extract(args.min_weight)
    fused_faces = len(mesh.triangles)
    if args.target_faces and len(mesh.triangles) > args.target_faces:
        mesh = mesh.simplify_quadric_decimation(target_number_of_triangles=args.target_faces)
        mesh.compute_vertex_normals()
    fused_s = time.monotonic() - started
    (out / "mesh_vertex.glb").write_bytes(surface.to_glb(mesh))

    # Texture: each face from the photograph that sees it best (recon.texture, portable).
    views = []
    for rec in records:
        depth = np.asarray(Image.open(folder / rec["depth"])).astype(np.float32) / 1000.0
        views.append(
            texture.View(
                key=Path(rec["file"]).stem,
                image=Image.open(folder / rec["file"]).convert("RGB"),
                k=k_of(rec),
                world_to_cam=world_to_cam(rec, convention),
                depth_m=depth,
            )
        )
    t_tex = time.monotonic()
    scene, tex_stats = texture.textured_scene(
        np.asarray(mesh.vertices),
        np.asarray(mesh.triangles),
        np.asarray(mesh.vertex_colors) if mesh.has_vertex_colors() else None,
        views,
        image_scale=args.image_scale,
    )
    scene.apply_transform(surface.ZUP_TO_YUP)
    scene.export(out / "mesh_textured.glb")
    result = {
        "fused_faces": fused_faces,
        "triangles": len(mesh.triangles),
        "glb_mb": round((out / "mesh_textured.glb").stat().st_size / 1e6, 1),
        "confidence": args.confidence,
        "voxel_m": args.voxel,
        **tex_stats,
        "texture_s": round(time.monotonic() - t_tex, 1),
        "fuse_s": round(fused_s, 1),
        "total_s": round(time.monotonic() - started, 1),
    }
    print(json.dumps(result), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
