"""Texture a stored phone run with Open3D's projection, to compare with recon.texture (experiment).

    python scripts/texture_o3d.py ~/.cache/recce/phone-runs/run-xej684 out/ --target-faces 150000

Open3D's `project_images_to_albedo` runs only on x86-64, so this runs on the X3, not on Apple
silicon. The mesh is fused and decimated as `texture_run.py` does; Open3D then lays out one UV atlas
(`compute_uvatlas`) and blends every photograph into it. Writes `mesh_o3d.obj` (with its texture)
and `mesh_o3d.glb`, y up like every Studio GLB. Runs stay in the local data cache, never in git.
"""

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np
import open3d as o3d
import trimesh
from pi_heif import register_heif_opener
from PIL import Image

from recon import surface

sys.path.insert(0, str(Path(__file__).parent))
from texture_run import k_of, load, world_to_cam

register_heif_opener()


def grid_uvs(n_faces: int, size: int) -> np.ndarray:
    """A plain atlas: each pair of faces shares one square cell, split along its diagonal, with a
    pixel of margin. Needs no manifold mesh (UVAtlas refuses marching-cubes output)."""
    cells = int(np.ceil(np.sqrt((n_faces + 1) // 2)))
    cell = 1.0 / cells
    pad = 1.0 / size
    i = np.arange(n_faces)
    k = i // 2
    x0, y0 = (k % cells) * cell, (k // cells) * cell
    lo, hi = pad, cell - pad
    upper = (i % 2).astype(bool)
    uv = np.empty((n_faces, 3, 2), np.float32)
    uv[:, 0] = np.stack([x0 + np.where(upper, hi, lo), y0 + np.where(upper, hi, lo)], 1)
    uv[:, 1] = np.stack([x0 + np.where(upper, lo, hi), y0 + np.where(upper, hi, lo)], 1)
    uv[:, 2] = np.stack([x0 + np.where(upper, hi, lo), y0 + np.where(upper, lo, hi)], 1)
    return uv


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("run", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--confidence", type=int, default=1)
    ap.add_argument("--target-faces", type=int, default=150_000)
    ap.add_argument("--atlas", type=int, default=4096, help="texture atlas size in pixels")
    ap.add_argument("--image-scale", type=float, default=0.5)
    ap.add_argument("--uv", choices=("grid", "uvatlas"), default="grid", help="how faces get UVs")
    args = ap.parse_args(argv)
    folder, out = args.run.expanduser(), args.out.expanduser()
    out.mkdir(parents=True, exist_ok=True)
    records, convention = load(folder)
    started = time.monotonic()

    fused = surface.Surface(voxel=surface.VOXEL_M, coloured=True)
    for rec in records:
        depth = np.asarray(Image.open(folder / rec["depth"]))
        conf = np.asarray(Image.open(folder / rec["confidence"])) if rec.get("confidence") else None
        rgb = np.asarray(Image.open(folder / rec["file"]).convert("RGB"))
        k = rec["intrinsics"]
        intr = {n: k[n] for n in ("fx", "fy", "cx", "cy", "width", "height")}
        masked = surface.masked_depth(depth, conf, args.confidence)
        fused.integrate(rec["file"], masked, intr, world_to_cam(rec, convention), rgb)
    mesh = fused.extract(surface.MIN_WEIGHT)
    if len(mesh.triangles) > args.target_faces:
        mesh = mesh.simplify_quadric_decimation(target_number_of_triangles=args.target_faces)
    # UVAtlas takes only a manifold mesh; marching cubes and decimation leave a few bad edges.
    mesh.remove_degenerate_triangles()
    mesh.remove_duplicated_triangles()
    mesh.remove_duplicated_vertices()
    mesh.remove_non_manifold_edges()
    for _ in range(10):  # a vertex shared by two fans: drop the triangles around it
        bad = np.asarray(mesh.get_non_manifold_vertices())
        if len(bad) == 0:
            break
        tri = np.asarray(mesh.triangles)
        mesh.remove_triangles_by_mask(np.isin(tri, bad).any(axis=1))
        mesh.remove_non_manifold_edges()
    mesh.remove_unreferenced_vertices()
    fuse_s = time.monotonic() - started

    t0 = time.monotonic()
    tmesh = o3d.t.geometry.TriangleMesh.from_legacy(mesh)
    if args.uv == "grid":
        tmesh.triangle.texture_uvs = o3d.core.Tensor(grid_uvs(len(mesh.triangles), args.atlas))
    else:
        tmesh.compute_uvatlas(size=args.atlas)
    atlas_s = time.monotonic() - t0
    images, ks, w2cs = [], [], []
    for rec in records:
        im = Image.open(folder / rec["file"]).convert("RGB")
        im = im.resize((round(im.width * args.image_scale), round(im.height * args.image_scale)))
        images.append(o3d.t.geometry.Image(np.ascontiguousarray(np.asarray(im))))
        ks.append(o3d.core.Tensor(k_of(rec, args.image_scale)))
        w2cs.append(o3d.core.Tensor(world_to_cam(rec, convention)))
    t1 = time.monotonic()
    tmesh.project_images_to_albedo(images, ks, w2cs, tex_size=args.atlas, update_material=True)
    project_s = time.monotonic() - t1

    obj = out / "mesh_o3d.obj"
    o3d.t.io.write_triangle_mesh(str(obj), tmesh)
    scene = trimesh.load(obj, process=False)
    scene.apply_transform(surface.ZUP_TO_YUP)
    glb = out / "mesh_o3d.glb"
    scene.export(glb)
    print(
        json.dumps(
            {
                "faces": len(mesh.triangles),
                "views": len(records),
                "atlas": args.atlas,
                "uv": args.uv,
                "glb_mb": round(glb.stat().st_size / 1e6, 1),
                "fuse_s": round(fuse_s, 1),
                "uvatlas_s": round(atlas_s, 1),
                "project_s": round(project_s, 1),
                "total_s": round(time.monotonic() - started, 1),
            }
        ),
        flush=True,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
