"""The cut mesh/openmvs makes between ReconstructMesh and TextureMesh (ADR-0027).

The surface no camera sees leaves the mesh, and on request everything outside the volume the
cameras look at. The mesh and the cameras are in the model's frame: OpenMVS turns the mesh y up
only in the GLB it writes, after this.

**Seen**: at least `MIN_VIEWS` cameras have a point of the face in front of them, inside the
photograph or within `FRAME_MARGIN` of its edge, with the face itself the first thing on the line
to it, to within `HIT_TOLERANCE` of the distance. The points are the face's centre and, where that
is hidden, three points near its corners. Either side of a face counts, and no angle is too
shallow: what is in doubt stays.

**The subject**: a sphere about the point nearest to all the cameras' optical axes, of
`SUBJECT_RADIUS` times the median camera distance to it. There is one only where the cameras
look at one place: their axes are not all alike (`AXES_SPREAD`), and at least `LOOKING_SHARE` of
them point within `LOOKING_ANGLE_DEG` of it.
"""

from __future__ import annotations

import math
import os
from pathlib import Path

import numpy as np
import trimesh

# "No camera sees" is the rule: a higher bar would drop surface that a photograph shows.
MIN_VIEWS = 1
FRAME_MARGIN = 0.02
HIT_TOLERANCE = 0.005
SUBJECT_RADIUS = 1.0
LOOKING_ANGLE_DEG = 45.0
LOOKING_SHARE = 0.75
# The least eigenvalue of the mean of (I - a a^T) over the axes a: 0 when all are parallel.
AXES_SPREAD = 0.05
_FEWEST_CAMERAS = 3
_RAYS = 1 << 19  # cast at once
# The points of a face that are looked for, as weights of its corners, in turn.
_POINTS = ((1 / 3, 1 / 3, 1 / 3), (0.8, 0.1, 0.1), (0.1, 0.8, 0.1), (0.1, 0.1, 0.8))


def seen(points: np.ndarray, faces: np.ndarray, cameras: list[dict]) -> np.ndarray:
    """Which of `faces` (indices into `points`) at least `MIN_VIEWS` of `cameras` see."""
    import open3d as o3d

    points = np.asarray(points, np.float32)
    scene = o3d.t.geometry.RaycastingScene()
    scene.add_triangles(o3d.core.Tensor(points), o3d.core.Tensor(faces.astype(np.uint32)))
    threads = int(os.environ.get("RECCE_THREADS") or 0)
    views = np.zeros(len(faces), np.int32)
    for weights in _POINTS:
        left = np.flatnonzero(views < MIN_VIEWS)
        if not len(left):
            break
        targets = sum(np.float32(w) * points[faces[left, i]] for i, w in enumerate(weights))
        # Counted anew for each point: one camera is never counted twice.
        found = np.zeros(len(left), np.int32)
        for camera in cameras:
            todo = np.flatnonzero(found < MIN_VIEWS)
            for at in range(0, len(todo), _RAYS):
                part = todo[at : at + _RAYS]
                found[part[_sees(scene, camera, targets[part], left[part], threads)]] += 1
        views[left] = found
    return views >= MIN_VIEWS


def _sees(scene, camera: dict, targets: np.ndarray, own: np.ndarray, threads: int) -> np.ndarray:
    """The positions in `targets` (points of the faces `own`) the camera sees."""
    import open3d as o3d

    at = np.asarray(camera["position"], np.float32)
    local = (targets - at) @ np.asarray(camera["rotation"], np.float32)
    front = local[:, 2] > 1e-6
    z = np.where(front, local[:, 2], 1.0)
    u = camera["fx"] * local[:, 0] / z + camera["cx"]
    v = camera["fy"] * local[:, 1] / z + camera["cy"]
    w, h = camera["width"], camera["height"]
    framed = front & (u >= -FRAME_MARGIN * w) & (u <= (1 + FRAME_MARGIN) * w)
    framed &= (v >= -FRAME_MARGIN * h) & (v <= (1 + FRAME_MARGIN) * h)
    index = np.flatnonzero(framed)
    if not len(index):
        return index
    towards = targets[index] - at
    far = np.linalg.norm(towards, axis=1)
    rays = np.empty((len(index), 6), np.float32)
    rays[:, :3] = at
    rays[:, 3:] = towards / np.maximum(far, 1e-12)[:, None]
    cast = scene.cast_rays(o3d.core.Tensor(rays), nthreads=threads)
    first = cast["primitive_ids"].numpy() == own[index]
    return index[first | (cast["t_hit"].numpy() >= far * (1 - HIT_TOLERANCE))]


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


def cut(src: Path, dst: Path, cameras: list[dict], crop: bool) -> dict:
    """The mesh of the PLY `src` less the surface no camera sees and, with `crop`, what lies
    outside the subject, written to `dst`. Returns what was left out, as shares of the area and
    of the triangles of `src`."""
    mesh = trimesh.load(src, process=False)
    faces = len(mesh.faces)
    area = mesh.area_faces
    whole = float(area.sum()) or 1.0
    keep = seen(mesh.vertices, mesh.faces, cameras)
    if not keep.any():
        raise ValueError("no camera sees any of the mesh: it does not lie in the cameras' frame")

    def shares(gone: np.ndarray) -> dict:
        return {
            "area_share": round(float(area[gone].sum()) / whole, 4),
            "triangle_share": round(int(gone.sum()) / faces, 4),
            "triangles": int(gone.sum()),
        }

    said: dict = {
        "min_views": MIN_VIEWS,
        "frame_margin": FRAME_MARGIN,
        "hit_tolerance": HIT_TOLERANCE,
        "unseen": shares(~keep),
    }
    if crop:
        said["crop"] = {"no_subject": True}
        if found := subject(cameras):
            off = np.linalg.norm(mesh.triangles_center - found["centre"], axis=1)
            outside = keep & (off > found["radius"])
            # A volume that holds nothing is not the subject.
            if (keep & ~outside).any():
                said["crop"] = found | {"radius_factor": SUBJECT_RADIUS} | shares(outside)
                keep &= ~outside
    mesh.update_faces(keep)
    mesh.remove_unreferenced_vertices()
    mesh.export(dst, file_type="ply", encoding="binary")
    return said


__all__ = ["cut", "seen", "subject"]
