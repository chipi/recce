"""Views per surface point: from how many cameras, and from how different directions, each part of
the mesh was looked at. It describes only surface that exists: where the mesh has a hole nothing is
sampled, so it is read beside the covered share."""

from __future__ import annotations

import numpy as np
import open3d as o3d

from recon.ruler import not_measured
from recon.ruler.gauges import in_picture
from recon.ruler.load import Camera
from recon.ruler.render import Scene

SAMPLES = 20_000
SEED = 0
# A surface seen at more than this from head on does not count as seen; the gap rules' grazing
# angle (recon.gaps.GRAZING_DEG).
MAX_INCIDENCE_DEG = 75.0
# A camera sees a point when nothing lies this share of the scene's size before it, and never less
# than this share of the distance, which covers the rounding of the ray casting.
TOLERANCE = 0.005
_ROUNDING = 1e-4
FEWER_THAN = (2, 3, 5)
ANGLES_UNDER_DEG = (5.0, 10.0)
# The largest angle of a point is taken over this many of its cameras, evenly through them.
_MOST_FOR_ANGLE = 128


def sample(meshes: list, count: int = SAMPLES) -> tuple[np.ndarray, np.ndarray]:
    """Points on the surface, in proportion to area, and the normal of each one's triangle."""
    triangles = np.concatenate([np.asarray(m.vertices)[np.asarray(m.faces)] for m in meshes])
    normal = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])
    double = np.linalg.norm(normal, axis=1)
    rng = np.random.default_rng(SEED)
    face = np.searchsorted(np.cumsum(double) / double.sum(), rng.random(count), side="right")
    face = np.minimum(face, len(triangles) - 1)
    r, s = np.sqrt(rng.random(count)), rng.random(count)
    weights = np.column_stack([1 - r, r * (1 - s), r * s])
    points = np.einsum("nk,nkj->nj", weights, triangles[face])
    return points, normal[face] / np.maximum(double[face], 1e-300)[:, None]


def seen_by(
    scene: Scene, cameras: list[Camera], points: np.ndarray, normals: np.ndarray, size: float
) -> np.ndarray:
    """Which camera sees which point: in its picture, facing it, and first on the ray."""
    found = np.zeros((len(points), len(cameras)), bool)
    facing = np.cos(np.radians(MAX_INCIDENCE_DEG))
    for i, camera in enumerate(cameras):
        which = np.flatnonzero(in_picture(camera, points))
        towards = points[which] - camera.position
        length = np.linalg.norm(towards, axis=1)
        ahead = -(towards * normals[which]).sum(axis=1) >= facing * length
        which, towards, length = which[ahead], towards[ahead], length[ahead]
        if not len(which):
            continue
        rays = np.empty((len(which), 6), np.float32)
        rays[:, :3] = camera.position
        rays[:, 3:] = towards / length[:, None]
        met = scene.scene.cast_rays(o3d.core.Tensor(rays))["t_hit"].numpy()
        clear = met >= length - np.maximum(TOLERANCE * size, _ROUNDING * length)
        found[which[clear], i] = True
    return found


def largest_angles(cameras: list[Camera], points: np.ndarray, seen: np.ndarray) -> np.ndarray:
    """For each point the largest angle between two of its viewing rays, in degrees; NaN for a
    point with fewer than two."""
    centres = np.array([c.position for c in cameras])
    out = np.full(len(points), np.nan)
    for i in np.flatnonzero(seen.sum(axis=1) >= 2):
        which = np.flatnonzero(seen[i])
        if len(which) > _MOST_FOR_ANGLE:
            which = which[np.linspace(0, len(which) - 1, _MOST_FOR_ANGLE).round().astype(int)]
        rays = centres[which] - points[i]
        rays /= np.linalg.norm(rays, axis=1, keepdims=True)
        out[i] = np.degrees(np.arccos(np.clip((rays @ rays.T).min(), -1, 1)))
    return out


def measure_points(scene: Scene, cameras: list[Camera], size: float) -> dict:
    """`points`, `views` (cameras that see each) and `angle` (degrees) of the sample."""
    points, normals = sample(scene.meshes)
    seen = seen_by(scene, cameras, points, normals, size)
    angle = largest_angles(cameras, points, seen)
    return {"points": points, "views": seen.sum(axis=1), "angle": angle}


def described(found: dict) -> dict:
    views, angle = found["views"], found["angle"]
    two = angle[views >= 2]
    said = (
        {
            "points": len(two),
            "median": float(np.median(two)),
            "share_under": {f"{d:g}": float((two < d).mean()) for d in ANGLES_UNDER_DEG},
        }
        if len(two)
        else not_measured("no point is seen by two cameras")
    )
    return {
        "points": len(views),
        "median_views": float(np.median(views)),
        "share_seen_by_fewer_than": {str(n): float((views < n).mean()) for n in FEWER_THAN},
        "largest_angle_deg": said,
    }


def views_per_surface(scene: Scene, cameras: list[Camera] | None, why: str, gauges: dict) -> dict:
    if not cameras:
        return not_measured(why)
    size = gauges["scene_size"]
    if not (isinstance(size, float) and size > 0):
        return not_measured("the cameras have no spread to measure against")
    return described(measure_points(scene, cameras, size))
