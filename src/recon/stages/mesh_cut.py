"""The crop mesh/openmvs makes between ReconstructMesh and TextureMesh when asked (ADR-0027,
ADR-0028).

Everything outside the volume the cameras look at leaves the mesh. The mesh and the cameras are in
the model's frame: OpenMVS turns the mesh y up only in the GLB it writes, after this.

**The subject**: a sphere about the point nearest to all the cameras' optical axes, of
`SUBJECT_RADIUS` times the median camera distance to it. There is one only where the cameras
look at one place: their axes are not all alike (`AXES_SPREAD`), and at least `LOOKING_SHARE` of
them point within `LOOKING_ANGLE_DEG` of it.
"""

from __future__ import annotations

import math
import shutil
from pathlib import Path

import numpy as np
import trimesh

SUBJECT_RADIUS = 1.0
LOOKING_ANGLE_DEG = 45.0
LOOKING_SHARE = 0.75
# The least eigenvalue of the mean of (I - a a^T) over the axes a: 0 when all are parallel.
AXES_SPREAD = 0.05
_FEWEST_CAMERAS = 3


def subject(cameras: list[dict]) -> dict | None:
    """The sphere the cameras look at, `centre` and `radius`; None where they look at no one
    place."""
    if len(cameras) < _FEWEST_CAMERAS:
        return None
    at = np.array([c["position"] for c in cameras], float)
    axes = np.array([c["rotation"] for c in cameras], float)[:, :, 2]
    across = np.eye(3) - axes[:, :, None] * axes[:, None, :]
    total = across.sum(axis=0)
    if np.linalg.eigvalsh(total / len(cameras))[0] < AXES_SPREAD:
        return None
    centre = np.linalg.solve(total, np.einsum("nij,nj->i", across, at))
    towards = centre - at
    far = np.linalg.norm(towards, axis=1)
    least = far * math.cos(math.radians(LOOKING_ANGLE_DEG))
    looking = np.einsum("ij,ij->i", towards, axes) >= least
    radius = SUBJECT_RADIUS * float(np.median(far))
    if radius <= 0 or looking.mean() < LOOKING_SHARE:
        return None
    return {"centre": [round(float(v), 4) for v in centre], "radius": round(radius, 4)}


def cut(src: Path, dst: Path, cameras: list[dict]) -> dict:
    """The mesh of the PLY `src` less what lies outside the subject, written to `dst`; whole where
    there is no subject. Returns what was left out, as shares of the area and of the triangles of
    `src`."""
    nothing = {"crop": {"no_subject": True}}
    if not (found := subject(cameras)):
        shutil.copyfile(src, dst)
        return nothing
    mesh = trimesh.load(src, process=False)
    faces = len(mesh.faces)
    outside = np.linalg.norm(mesh.triangles_center - found["centre"], axis=1) > found["radius"]
    # A volume that holds nothing is not the subject.
    if outside.all():
        shutil.copyfile(src, dst)
        return nothing
    area = mesh.area_faces
    shares = {
        "area_share": round(float(area[outside].sum()) / (float(area.sum()) or 1.0), 4),
        "triangle_share": round(int(outside.sum()) / faces, 4),
        "triangles": int(outside.sum()),
    }
    mesh.update_faces(~outside)
    mesh.remove_unreferenced_vertices()
    mesh.export(dst, file_type="ply", encoding="binary")
    return {"crop": found | {"radius_factor": SUBJECT_RADIUS} | shares}


__all__ = ["cut", "subject"]
