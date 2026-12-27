"""Part 5, against a reference surface (a laser scan's points, or a mesh): accuracy,
completeness and F-score, by distance, as multi-view stereo benchmarks state them."""

from __future__ import annotations

import json
import re
from pathlib import Path

import numpy as np
import open3d as o3d
from scipy.spatial import cKDTree

from recon.ruler import not_measured, surface_views
from recon.ruler.alignment import Fit

# Tolerances as multiples of the reference's point spacing; the middle one is the summary's.
TOLERANCES = (2, 5, 10)
# A point of the model farther than this many spacings from the reference is outside it.
OUTSIDE = 30
MODEL_SAMPLES = 200_000
REFERENCE_SAMPLES = 500_000
SPACING_SAMPLES = 100_000
SEED = 0


def _matrix_fit(matrix: np.ndarray) -> Fit:
    if matrix.shape != (4, 4) or not np.allclose(matrix[3], [0, 0, 0, 1]):
        raise ValueError("a transform is not a 4x4 with a last row of 0 0 0 1")
    scale = float(np.cbrt(np.linalg.det(matrix[:3, :3])))
    if not scale > 0 or not np.allclose(
        matrix[:3, :3].T @ matrix[:3, :3], scale**2 * np.eye(3), atol=1e-3 * scale**2
    ):
        raise ValueError("a transform is no similarity: it shears, mirrors or stretches")
    return Fit(scale, matrix[:3, :3] / scale, matrix[:3, 3].copy())


def read_transform(path: Path) -> Fit:
    """`{"matrix": 4x4}` or `{"scale", "rotation", "translation"}`: model coordinates to the
    reference's."""
    said = json.loads(path.read_bytes())
    if "matrix" in said:
        return _matrix_fit(np.array(said["matrix"], float))
    matrix = np.eye(4)
    matrix[:3, :3] = float(said["scale"]) * np.array(said["rotation"], float)
    matrix[:3, 3] = np.array(said["translation"], float)
    return _matrix_fit(matrix)


def _ply(path: Path) -> tuple[np.ndarray, np.ndarray | None]:
    """Points, and triangles where the file is a mesh."""
    with path.open("rb") as fh:
        head = fh.read(65536).split(b"end_header")[0]
    faces = re.search(rb"element face (\d+)", head)
    if faces and int(faces.group(1)):
        mesh = o3d.io.read_triangle_mesh(str(path))
        points, triangles = np.asarray(mesh.vertices), np.asarray(mesh.triangles)
    else:
        points = np.asarray(o3d.io.read_point_cloud(str(path)).points)
        triangles = None
    if not len(points):
        raise ValueError(f"{path.name}: no point can be read")
    return points, triangles


def _parts(path: Path) -> list[tuple[Path, np.ndarray]]:
    """A file, or what a MeshLab project (.mlp) lists, each with where it places it."""
    if path.suffix.lower() != ".mlp":
        return [(path, np.eye(4))]
    text = path.read_text()
    found = re.findall(r'filename="([^"]+)".*?<MLMatrix44>(.*?)</MLMatrix44>', text, re.S)
    if not found:
        raise ValueError(f"{path.name}: no mesh with a matrix is listed")
    return [(path.parent / name, np.array(m.split(), float).reshape(4, 4)) for name, m in found]


def _scene(points: np.ndarray, triangles: np.ndarray):
    scene = o3d.t.geometry.RaycastingScene()
    scene.add_triangles(points.astype(np.float32), triangles.astype(np.uint32))
    return scene


def _distance(scene, points: np.ndarray) -> np.ndarray:
    return scene.compute_distance(o3d.core.Tensor(points.astype(np.float32))).numpy()


def _sampled(points: np.ndarray, most: int) -> np.ndarray:
    if len(points) <= most:
        return points
    chosen = np.random.default_rng(SEED).choice(len(points), most, replace=False)
    return points[np.sort(chosen)]


class Reference:
    """The reference in its own units, moved to its middle so that 32 bits are enough."""

    def __init__(self, path: Path) -> None:
        parts = []
        for file, matrix in _parts(path):
            points, triangles = _ply(file)
            parts.append((points @ matrix[:3, :3].T + matrix[:3, 3], triangles))
        points = np.concatenate([p for p, _ in parts])
        self.middle = points.mean(axis=0)
        points = points - self.middle
        self.is_mesh = all(t is not None for _, t in parts)
        if self.is_mesh:
            offsets = np.cumsum([0, *(len(p) for p, _ in parts)])
            triangles = np.concatenate([t + o for (_, t), o in zip(parts, offsets, strict=False)])
            self.scene = _scene(points, triangles)
            corner = points[triangles]
            edges = np.linalg.norm(corner - np.roll(corner, 1, axis=1), axis=2)
            self.spacing = float(np.median(edges))
            surface = [_Part(points, triangles)]
            self.points = surface_views.sample(surface, REFERENCE_SAMPLES)[0]
        else:
            self.tree = cKDTree(points)
            asked = _sampled(points, SPACING_SAMPLES)
            self.spacing = float(np.median(self.tree.query(asked, k=2)[0][:, 1]))
            self.points = _sampled(points, REFERENCE_SAMPLES)
        if not self.spacing > 0:
            raise ValueError("the reference's points have no spacing: the same point twice")
        self.count = len(points)

    def distance(self, points: np.ndarray) -> np.ndarray:
        if self.is_mesh:
            return _distance(self.scene, points)
        return self.tree.query(points)[0]

    def stated(self) -> dict:
        return {
            "is": "a mesh" if self.is_mesh else "points",
            "points": self.count,
            "spacing": self.spacing,
            "tolerances": [t * self.spacing for t in TOLERANCES],
            "outside_beyond": OUTSIDE * self.spacing,
        }

    def against(self, meshes: list, fit: Fit) -> dict:
        """A model's mesh, brought into the reference by `fit`."""
        sampled = fit(surface_views.sample(meshes, MODEL_SAMPLES)[0]) - self.middle
        away = self.distance(sampled)
        inside = away[away <= OUTSIDE * self.spacing]
        vertices = [fit(np.asarray(m.vertices)) - self.middle for m in meshes]
        offsets = np.cumsum([0, *(len(v) for v in vertices)])
        triangles = np.concatenate(
            [np.asarray(m.faces) + o for m, o in zip(meshes, offsets, strict=False)]
        )
        missed = _distance(_scene(np.concatenate(vertices), triangles), self.points)
        at = {}
        for times in TOLERANCES:
            within = times * self.spacing
            precision = float((inside <= within).mean()) if len(inside) else 0.0
            recall = float((missed <= within).mean())
            both = precision + recall
            at[f"{times}x"] = {
                "tolerance": within,
                "accuracy_share": precision,
                "completeness_share": recall,
                "fscore": 2 * precision * recall / both if both else 0.0,
            }
        return {
            "outside_share": float(1 - len(inside) / len(away)),
            "accuracy": _spread(inside)
            if len(inside)
            else not_measured("no point of the model is inside the reference"),
            "completeness": _spread(missed),
            "at": at,
        }


class _Part:
    """Points and triangles as `surface_views.sample` reads a mesh."""

    def __init__(self, vertices: np.ndarray, faces: np.ndarray) -> None:
        self.vertices, self.faces = vertices, faces


def _spread(values: np.ndarray) -> dict:
    return {"median": float(np.median(values)), "p90": float(np.percentile(values, 90))}
