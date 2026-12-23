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
import open3d as o3d
import open3d.core as o3c
from PIL import Image
from pi_heif import register_heif_opener

from recon import surface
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
    ap.add_argument("--texture", type=int, default=4096, help="texture atlas size in pixels")
    ap.add_argument("--views", type=int, default=40, help="photographs projected into the texture")
    ap.add_argument(
        "--image-scale", type=float, default=0.5, help="photograph scale for the texture"
    )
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
    fused_s = time.monotonic() - started
    (out / "mesh_vertex.glb").write_bytes(surface.to_glb(mesh))

    # Texture: the photographs, a spread of them, projected into a UV atlas.
    tmesh = o3d.t.geometry.TriangleMesh.from_legacy(mesh)
    tmesh.compute_uvatlas(size=args.texture)
    step = max(1, len(records) // args.views)
    chosen = records[::step][: args.views]
    images, ks, exts = [], [], []
    for rec in chosen:
        im = Image.open(folder / rec["file"]).convert("RGB")
        w, h = im.size
        im = im.resize((round(w * args.image_scale), round(h * args.image_scale)), Image.LANCZOS)
        images.append(o3d.t.geometry.Image(o3c.Tensor(np.asarray(im))))
        ks.append(o3c.Tensor(k_of(rec, args.image_scale), o3c.float64))
        exts.append(o3c.Tensor(world_to_cam(rec, convention), o3c.float64))
    tmesh.project_images_to_albedo(images, ks, exts, tex_size=args.texture, update_material=True)
    textured = out / "mesh_textured.glb"
    o3d.t.io.write_triangle_mesh(str(textured), _y_up(tmesh))
    result = {
        "triangles": len(mesh.triangles),
        "confidence": args.confidence,
        "voxel_m": args.voxel,
        "views_projected": len(chosen),
        "fuse_s": round(fused_s, 1),
        "total_s": round(time.monotonic() - started, 1),
    }
    print(json.dumps(result), flush=True)
    return 0


def _y_up(tmesh: o3d.t.geometry.TriangleMesh) -> o3d.t.geometry.TriangleMesh:
    """World z up to glTF y up, as `surface.to_glb` does: rotate -90 degrees about x."""
    rot = np.array([[1, 0, 0, 0], [0, 0, 1, 0], [0, -1, 0, 0], [0, 0, 0, 1]], dtype=np.float64)
    return tmesh.clone().transform(o3c.Tensor(rot))


if __name__ == "__main__":
    sys.exit(main())
