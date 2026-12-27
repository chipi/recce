"""Surface agreement: the sparse points the camera stage triangulated against the mesh. The one
figure about where the surface is that needs no reference. Two halves, because each sees what
the other cannot: how far the points are from the surface (missing or displaced surface), and
how many of them the surface hides from the cameras (surface where there is none)."""

from __future__ import annotations

import numpy as np
import open3d as o3d

from recon.ruler import not_measured
from recon.ruler.gauges import in_picture
from recon.ruler.load import Camera
from recon.ruler.render import Scene

# Shares of the scene's size at which the distances are described; no threshold is meant.
LEVELS = (0.005, 0.01, 0.02)
# A point is hidden from a camera by surface met this share of the scene's size before it.
HIDDEN_BY = 0.02
# A triangulated point was seen by at least this many cameras.
SEEN_BY = 2
_CHUNK = 1 << 20


def distances(scene: Scene, points: np.ndarray) -> np.ndarray:
    """Unsigned distance of each point to the nearest triangle."""
    return scene.scene.compute_distance(o3d.core.Tensor(points.astype(np.float32))).numpy()


def hidden(scene: Scene, cameras: list[Camera], points: np.ndarray, size: float) -> dict:
    """Of the points in the pictures of two cameras or more, the share that fewer than two of
    those cameras can see past the mesh. Which cameras saw a point is not kept, so every camera
    that has it in its picture is asked, and the share is a lower bound."""
    pictured = np.zeros(len(points), int)
    clear = np.zeros((len(LEVELS), len(points)), int)
    for camera in cameras:
        which = np.flatnonzero(in_picture(camera, points))
        if not len(which):
            continue
        towards = points[which] - camera.position
        length = np.linalg.norm(towards, axis=1)
        rays = np.empty((len(which), 6), np.float32)
        rays[:, :3] = camera.position
        rays[:, 3:] = towards / length[:, None]
        met = np.concatenate(
            [
                scene.scene.cast_rays(o3d.core.Tensor(rays[i : i + _CHUNK]))["t_hit"].numpy()
                for i in range(0, len(rays), _CHUNK)
            ]
        )
        pictured[which] += 1
        for row, standoff in enumerate(LEVELS):
            clear[row, which] += met >= length - standoff * size
    asked = pictured >= SEEN_BY
    if not asked.any():
        return not_measured("no point is in the pictures of two cameras")
    at = {
        f"{standoff:g}": float((clear[row, asked] < SEEN_BY).mean())
        for row, standoff in enumerate(LEVELS)
    }
    return {"share": at[f"{HIDDEN_BY:g}"], "points": int(asked.sum()), "at_standoff": at}


def in_view(scene: Scene, camera: Camera, points: np.ndarray | None, size: float | None) -> dict:
    """The sparse points in one camera's picture against the mesh: a camera placed in the wrong
    spot looks at surface that the points there do not lie on. Occlusion is not asked."""
    if points is None:
        return not_measured("the reconstruction keeps no sparse points (a phone-pose pass)")
    if not size:
        return not_measured("the cameras have no spread to measure against")
    mine = points[in_picture(camera, points)]
    if not len(mine):
        return not_measured("no sparse point lies in this camera's picture")
    away = distances(scene, mine)
    return {
        "points": len(mine),
        "median_distance_of_scene_size": float(np.median(away)) / size,
        "within_1pct": float((away <= 0.01 * size).mean()),
    }


def surface_agreement(
    scene: Scene, cameras: list[Camera] | None, points: np.ndarray | None, gauges: dict
) -> dict:
    if points is None:
        return not_measured("the reconstruction keeps no sparse points (a phone-pose pass)")
    size, distance = gauges["scene_size"], gauges["working_distance"]
    if not (isinstance(size, float) and size > 0):
        return not_measured("the cameras have no spread to measure against")
    away = distances(scene, points)

    def spread(gauge: float) -> dict:
        return {
            "median": float(np.median(away)) / gauge,
            "p90": float(np.percentile(away, 90)) / gauge,
        }

    return {
        "points": len(points),
        "of_scene_size": spread(size),
        "of_working_distance": spread(distance) if isinstance(distance, float) else distance,
        "within_of_scene_size": {
            f"{level:g}": float((away <= level * size).mean()) for level in LEVELS
        },
        "hidden": hidden(scene, cameras, points, size),
    }
