"""Scores the quick shapes of a set against its finished dense mesh, and draws them.

The quick shapes are in the frame of this prototype's own solve; they are laid onto the
reference's frame by a similarity of the camera positions. Distances are point to surface.
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import numpy as np
import open3d as o3d
import trimesh
from PIL import Image

from recon.similarity import errors, robust_similarity
from recon.stages import mesh_cut

SAMPLES = 300_000
THREADS = 12
SHARES = (0.0025, 0.005, 0.01, 0.02)
GLB_TRIANGLES = 100_000
WIDTH = 1200
# glTF is y up, the model z up: the dense stage turns the mesh, and this turns it back.
Y_UP = np.array([[1, 0, 0, 0], [0, 0, 1, 0], [0, -1, 0, 0], [0, 0, 0, 1]], dtype=float)


def mesh_of(vertices: np.ndarray, triangles: np.ndarray) -> o3d.geometry.TriangleMesh:
    return o3d.geometry.TriangleMesh(
        o3d.utility.Vector3dVector(vertices), o3d.utility.Vector3iVector(triangles)
    )


def reference_mesh(glb: Path, points: Path) -> o3d.geometry.TriangleMesh:
    """The dense GLB in the model's frame, held against its cloud to see which way up it is."""
    found = trimesh.load(glb).to_geometry()
    vertices = np.asarray(found.vertices, float)
    cloud = o3d.io.read_point_cloud(str(points))
    tree = o3d.geometry.KDTreeFlann(cloud)
    at = vertices[:: max(1, len(vertices) // 500)]

    def apart(of: np.ndarray) -> float:
        return float(np.median([tree.search_knn_vector_3d(p, 1)[2][0] for p in of]))

    if apart(trimesh.transform_points(at, np.linalg.inv(Y_UP))) < apart(at):
        vertices = trimesh.transform_points(vertices, np.linalg.inv(Y_UP))
    return mesh_of(vertices, np.asarray(found.faces))


def fit_to(reference: Path, solved: Path) -> tuple[tuple, dict]:
    """The similarity from this solve's frame to the reference's, and how well the cameras fit.
    Misplaced cameras (a stray photograph) are left out of the fit."""

    def centres(path: Path) -> dict:
        said = json.loads(path.read_text())["cameras"]
        return {(c["run_id"], c["photo_id"]): c["position"] for c in said}

    theirs, ours = centres(reference), centres(solved)
    both = sorted(theirs.keys() & ours.keys())
    source = np.array([ours[k] for k in both])
    target = np.array([theirs[k] for k in both])
    if not (found := robust_similarity(source, target)):
        raise SystemExit("the two solves' cameras cannot be laid onto each other")
    fit, inliers = found
    said = {
        "cameras": len(both),
        "fitted": int(inliers.sum()),
        "median_error": float(np.median(errors(fit, source, target)[inliers])),
    }
    return fit, said


def scene_of(mesh: o3d.geometry.TriangleMesh) -> o3d.t.geometry.RaycastingScene:
    scene = o3d.t.geometry.RaycastingScene()
    scene.add_triangles(o3d.t.geometry.TriangleMesh.from_legacy(mesh))
    return scene


def away(scene: o3d.t.geometry.RaycastingScene, points: np.ndarray) -> np.ndarray:
    query = o3d.core.Tensor(points.astype(np.float32))
    return scene.compute_distance(query, nthreads=THREADS).numpy()


def sample(mesh: o3d.geometry.TriangleMesh) -> np.ndarray:
    o3d.utility.random.seed(1)
    return np.asarray(mesh.sample_points_uniformly(SAMPLES).points)


def picture(scene: o3d.t.geometry.RaycastingScene, camera: dict, out: Path) -> None:
    """Grey, lit from beside the viewer: one ray a pixel through a camera of the set."""
    s = WIDTH / camera["width"]
    width, height = WIDTH, round(camera["height"] * s)
    u, v = np.meshgrid(np.arange(width) + 0.5, np.arange(height) + 0.5)
    local = np.stack(
        [
            (u - camera["cx"] * s) / (camera["fx"] * s),
            (v - camera["cy"] * s) / (camera["fy"] * s),
            np.ones_like(u),
        ],
        axis=-1,
    )
    turn = np.array(camera["rotation"])
    ray = local @ turn.T
    ray /= np.linalg.norm(ray, axis=-1, keepdims=True)
    origin = np.broadcast_to(camera["position"], ray.shape)
    rays = o3d.core.Tensor(np.concatenate([origin, ray], axis=-1).astype(np.float32))
    hit = scene.cast_rays(rays, nthreads=THREADS)
    normal = hit["primitive_normals"].numpy()
    light = turn @ np.array([-0.4, -0.6, -0.7])
    light /= np.linalg.norm(light)
    facing = np.where((normal * ray).sum(axis=-1) > 0, -1.0, 1.0)[..., None]
    shade = 60 + 180 * np.clip((normal * facing) @ light, 0, 1)
    image = np.where(np.isfinite(hit["t_hit"].numpy()), shade, 20)
    Image.fromarray(image.astype(np.uint8)).save(out)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("reference", type=Path, help="the reference reconstruction's folder")
    ap.add_argument("work", type=Path, help="quick.py's output folder")
    ap.add_argument("solved", type=Path, help="the sfm stage's cameras.json")
    ap.add_argument("results", type=Path)
    ap.add_argument("--crop", action="store_true", help="cut each shape as the dense stage crops")
    args = ap.parse_args()
    args.results.mkdir(parents=True, exist_ok=True)

    products = args.reference / "products"
    reference = reference_mesh(products / "mesh_dense.glb", products / "points.ply")
    low, high = reference.get_min_bound(), reference.get_max_bound()
    diagonal = float(np.linalg.norm(high - low))
    pad = 0.02 * diagonal
    (scale, turn, shift), fitted = fit_to(args.reference / "cameras.json", args.solved)
    ref_scene = scene_of(reference)
    ref_points = sample(reference)
    # A camera a third of the way through the set: the same for every shape.
    cameras = json.loads((args.reference / "cameras.json").read_text())["cameras"]
    camera = cameras[len(cameras) // 3]
    picture(ref_scene, camera, args.results / "D-reference.png")

    found = {
        "diagonal": diagonal,
        "camera_fit": fitted,
        "reference_triangles": len(reference.triangles),
        "methods": {},
    }
    for name, cost in json.loads((args.work / "methods.json").read_text()).items():
        mesh = o3d.io.read_triangle_mesh(cost["mesh"])
        if not len(mesh.triangles):
            found["methods"][name] = cost | {"triangles": 0}
            continue
        vertices = np.asarray(mesh.vertices) @ turn.T * scale + shift
        mesh = mesh_of(vertices, np.asarray(mesh.triangles))
        mesh.compute_vertex_normals()
        ply = args.results / f"{name}.ply"
        o3d.io.write_triangle_mesh(str(ply), mesh)
        if args.crop:
            began = time.monotonic()
            mesh_cut.cut(ply, ply, cameras)
            cost = cost | {"crop_seconds": round(time.monotonic() - began, 2)}
            mesh = o3d.io.read_triangle_mesh(str(ply))
        light = mesh
        if len(mesh.triangles) > GLB_TRIANGLES:
            light = mesh.simplify_quadric_decimation(GLB_TRIANGLES)
        glb = args.results / f"{name}.glb"
        trimesh.Trimesh(
            np.asarray(light.vertices), np.asarray(light.triangles), process=False
        ).export(glb)
        scene = scene_of(mesh)
        points = sample(mesh)
        right = away(ref_scene, points)
        covered = away(scene, ref_points)
        inside = ((points >= low - pad) & (points <= high + pad)).all(axis=1)
        picture(scene, camera, args.results / f"{name}.png")
        found["methods"][name] = cost | {
            "triangles": len(mesh.triangles),
            "ply_mb": round(ply.stat().st_size / 1e6, 2),
            "glb_mb": round(glb.stat().st_size / 1e6, 2),
            "right": [round(float((right <= t * diagonal).mean()), 3) for t in SHARES],
            "inside_share": round(float(inside.mean()), 3),
            "right_inside": [
                round(float((right[inside] <= t * diagonal).mean()), 3) for t in SHARES
            ],
            "covered": [round(float((covered <= t * diagonal).mean()), 3) for t in SHARES],
        }
        print(name, found["methods"][name], flush=True)
    (args.results / "scores.json").write_text(json.dumps(found, indent=1))


if __name__ == "__main__":
    main()
