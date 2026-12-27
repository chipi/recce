"""The lengths that differences in an arbitrary frame are measured against."""

from __future__ import annotations

import numpy as np

from recon.ruler import not_measured
from recon.ruler.load import Camera

_STEPS = 200


def geometric_median(points: np.ndarray) -> np.ndarray:
    """The place with the least total distance to the points (Weiszfeld): whichever way the model
    lies, and unmoved by how far off a few of them are."""
    at = points.mean(axis=0)
    for _ in range(_STEPS):
        away = np.maximum(np.linalg.norm(points - at, axis=1), 1e-12)
        at = (points / away[:, None]).sum(axis=0) / (1 / away).sum()
    return at


def scene_size(centres: np.ndarray) -> float:
    """Twice the median distance of the camera centres from their geometric median: a few
    misplaced cameras do not set it."""
    if len(centres) < 2:
        return 0.0
    return float(2 * np.median(np.linalg.norm(centres - geometric_median(centres), axis=1)))


def camera_extent_max(centres: np.ndarray) -> float:
    return max((float(np.linalg.norm(centres - c, axis=1).max()) for c in centres), default=0.0)


def in_picture(camera: Camera, points: np.ndarray) -> np.ndarray:
    """Which points lie in front of the camera and project into its picture. Whether something
    hides them is not asked."""
    local = (points - camera.position) @ camera.rotation
    depth = local[:, 2]
    front = depth > 1e-9
    safe = np.where(front, depth, 1.0)
    u = camera.fx * local[:, 0] / safe + camera.cx
    v = camera.fy * local[:, 1] / safe + camera.cy
    return front & (u >= 0) & (u < camera.width) & (v >= 0) & (v < camera.height)


def working_distance(cameras: list[Camera], points: np.ndarray) -> float | None:
    """The median over cameras of each camera's median distance to the sparse points in its
    picture."""
    said = []
    for camera in cameras:
        seen = points[in_picture(camera, points)]
        if len(seen):
            said.append(np.median(np.linalg.norm(seen - camera.position, axis=1)))
    return float(np.median(said)) if said else None


def gauges(cameras: list[Camera] | None, points: np.ndarray | None, why: str) -> dict:
    if not cameras:
        return {name: not_measured(why) for name in NAMES}
    centres = np.array([c.position for c in cameras])
    distance = working_distance(cameras, points) if points is not None else None
    return {
        "scene_size": scene_size(centres),
        "camera_extent_max": camera_extent_max(centres),
        "working_distance": distance
        if distance is not None
        else not_measured("the reconstruction keeps no sparse points (a phone-pose pass)"),
    }


NAMES = ("scene_size", "camera_extent_max", "working_distance")
