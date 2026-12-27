"""Part 4: how much of each picture the mesh covers, and where the mesh is open or in pieces."""

from __future__ import annotations

import numpy as np

from recon.ruler import not_measured
from recon.ruler.load import Camera
from recon.ruler.render import Scene
from recon.ruler.topology import topology

LONG_SIDE = 480


def shares(scene: Scene, camera: Camera) -> dict:
    cast = scene.cast(camera.fitted(LONG_SIDE))
    return {
        "run_id": camera.run_id,
        "photo_id": camera.photo_id,
        "covered_share": float((cast["hit"] & cast["facing"]).mean()),
        "behind_share": float((cast["hit"] & ~cast["facing"]).mean()),
    }


def covered(scene: Scene, cameras: list[Camera]) -> dict:
    each = [shares(scene, c) for c in cameras]
    values = [s["covered_share"] for s in each]
    return {
        "note": "share of the picture's pixels whose ray first meets a surface that faces the"
        " camera; sky and far background rightly miss",
        "median": float(np.median(values)),
        "p10": float(np.percentile(values, 10)),
        "min": min(values),
        "behind_median": float(np.median([s["behind_share"] for s in each])),
        "per_camera": each,
    }


def completeness(
    scene: Scene,
    cameras: list[Camera] | None,
    why: str,
    diagonal: float,
    size: float | None = None,
) -> dict:
    return {
        "covered": covered(scene, cameras) if cameras else not_measured(why),
        "mesh": topology(scene.meshes, diagonal, size),
    }
