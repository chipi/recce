"""Read-side views of the preview's pycolmap model: cameras, points, why a photo did not join.

`Pose` is the one pose type: `cam_from_world`, OpenCV camera axes, world z up (RC-03 §1). On the
wire a camera pose is its centre `position {x,y,z}` and `orientation {x,y,z,w}` with
`direction: camera_to_world`; never a bare array. Lengths are metres only when the session says so.
Photographs are keyed by `uid`, `"<run_id>/<photo_id>"`, because a photo id is only unique in a run.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
import pycolmap

from recon.capture_set import (
    Mat,
    PoseConvention,
    Vec,
    cam_from_world,
    camera_centre,
    matrix_to_quat,
    transpose,
)

if TYPE_CHECKING:
    from recon.preview.types import PhotoMeta

PAIR_ID_BASE = 2147483647
MAX_TRACK_FOR_ANGLE = 12


@dataclass(frozen=True)
class Pose:
    """World-to-camera rigid transform: `x_cam = rot @ x_world + trans`."""

    rot: Mat
    trans: Vec

    @property
    def centre(self) -> Vec:
        return camera_centre(self.rot, self.trans)

    @property
    def view_direction(self) -> Vec:
        """The optical axis (+z of the camera) in the world."""
        r = transpose(self.rot)
        return (r[0][2], r[1][2], r[2][2])

    @property
    def quaternion(self) -> dict[str, float]:
        """Camera-to-world orientation, `{x, y, z, w}`."""
        x, y, z, w = matrix_to_quat(transpose(self.rot))
        return {"x": x, "y": y, "z": z, "w": w}

    def to_wire(self) -> dict:
        x, y, z = self.centre
        return {
            "position": {"x": x, "y": y, "z": z},
            "orientation": self.quaternion,
            "direction": "camera_to_world",
        }

    @classmethod
    def from_wire(cls, record: dict, convention: PoseConvention) -> Pose:
        """A pose record of a capture set (RC-03 §2.2) converted by the run's convention."""
        pos, o = record["position"], record["orientation"]
        rot, trans = cam_from_world(
            (float(pos["x"]), float(pos["y"]), float(pos["z"])),
            (float(o["x"]), float(o["y"]), float(o["z"]), float(o["w"])),
            convention,
        )
        return cls(rot, trans)


@dataclass
class Inputs:
    """Everything the quality, datasheet and gap rules read from a session."""

    recon: pycolmap.Reconstruction | None
    photos: list[PhotoMeta]
    image_ids: dict[str, int]
    held: dict[str, dict]
    db_path: Path
    aligned: bool
    frame_name: str
    ended: bool
    has_priors: bool
    runs: list[str]
    conversions: list[dict]
    latencies: list[dict] = field(default_factory=list)

    def registered_uids(self) -> list[str]:
        if self.recon is None:
            return []
        regs = {int(i) for i in self.recon.reg_image_ids()}
        return [p.uid for p in self.photos if self.image_ids.get(p.uid) in regs]

    @property
    def scale_state(self) -> str:
        return "metric-from-priors" if self.aligned else "arbitrary"

    @property
    def units(self) -> str:
        return "m" if self.aligned else "model"


@dataclass
class PointTable:
    """Per sparse point: position, observations, widest ray angle (degrees), reprojection error."""

    xyz: np.ndarray
    n_obs: np.ndarray
    angle_deg: np.ndarray
    error_px: np.ndarray
    images: list[list[int]]


def point_table(recon: pycolmap.Reconstruction | None) -> PointTable:
    empty = PointTable(np.zeros((0, 3)), np.zeros(0, int), np.zeros(0), np.zeros(0), [])
    if recon is None or recon.num_points3D() == 0:
        return empty
    centres = {
        int(i): np.asarray(recon.image(i).projection_center()) for i in recon.reg_image_ids()
    }
    xyz, n_obs, ang, err, imgs = [], [], [], [], []
    for p in recon.points3D.values():
        ids = [int(e.image_id) for e in p.track.elements][:MAX_TRACK_FOR_ANGLE]
        ids = [i for i in ids if i in centres]
        if len(ids) < 2:
            continue
        rays = np.array([centres[i] - p.xyz for i in ids])
        rays /= np.linalg.norm(rays, axis=1, keepdims=True)
        cos = np.clip(rays @ rays.T, -1.0, 1.0).min()
        xyz.append(p.xyz)
        n_obs.append(p.track.length())
        ang.append(np.degrees(np.arccos(cos)))
        err.append(p.error)
        imgs.append(sorted(set(ids)))
    if not xyz:
        return empty
    return PointTable(np.array(xyz), np.array(n_obs), np.array(ang), np.array(err), imgs)


def short_id(text: str, n: int = 6) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:n]


def _centre_and_orientation(image) -> tuple[dict, dict]:
    world_from_cam = image.cam_from_world().inverse()
    x, y, z, w = (float(v) for v in world_from_cam.rotation.quat)
    if w < 0:
        x, y, z, w = -x, -y, -z, -w
    px, py, pz = (float(v) for v in world_from_cam.translation)
    return {"x": px, "y": py, "z": pz}, {"x": x, "y": y, "z": z, "w": w}


def camera_dict(
    recon: pycolmap.Reconstruction | None,
    photos: list[PhotoMeta],
    image_ids: dict[str, int],
    uid: str,
) -> dict:
    meta = next(p for p in photos if p.uid == uid)
    out = {
        "photo_id": meta.photo_id,
        "run_id": meta.run_id,
        "registered": False,
        "position": None,
        "orientation": None,
        "direction": "camera_to_world",
        "intrinsics": {
            "fx": meta.fx,
            "fy": meta.fy,
            "cx": meta.cx,
            "cy": meta.cy,
            "width": meta.width,
            "height": meta.height,
        },
    }
    iid = image_ids.get(uid)
    if recon is not None and iid is not None and recon.exists_image(iid):
        image = recon.image(iid)
        if image.has_pose:
            out["registered"] = True
            out["position"], out["orientation"] = _centre_and_orientation(image)
    return out


def point_ids(recon: pycolmap.Reconstruction | None) -> set[int]:
    return set() if recon is None else {int(i) for i in recon.point3D_ids()}


def points_payload(recon: pycolmap.Reconstruction | None, ids: set[int] | None = None) -> dict:
    """`{count, xyz, rgb}` with flat lists; `ids=None` takes every point."""
    if recon is None:
        return {"count": 0, "xyz": [], "rgb": []}
    chosen = sorted(point_ids(recon) if ids is None else ids)
    pts = [recon.points3D[i] for i in chosen if recon.exists_point3D(i)]
    xyz = np.array([p.xyz for p in pts], dtype=float).reshape(-1)
    rgb = np.array([p.color for p in pts], dtype=int).reshape(-1)
    return {"count": len(pts), "xyz": xyz.tolist(), "rgb": rgb.tolist()}


def snapshot(
    recon: pycolmap.Reconstruction | None,
    photos: list[PhotoMeta],
    image_ids: dict[str, int],
    scale_state: str,
    frame: dict,
) -> dict:
    return {
        "scale_state": scale_state,
        "frame": frame,
        "cameras": [camera_dict(recon, photos, image_ids, p.uid) for p in photos],
        "points": points_payload(recon),
    }


def verified_pairs(db_path: Path, image_id: int) -> dict[int, int]:
    """Other image id -> inlier count of the geometrically verified pair, for one image."""
    db = pycolmap.Database.open(db_path)
    try:
        pair_ids, counts = db.read_two_view_geometry_num_inliers()
    finally:
        db.close()
    out: dict[int, int] = {}
    for pair_id, n in zip(pair_ids, counts, strict=True):
        a, b = divmod(int(pair_id), PAIR_ID_BASE)
        if image_id in (a, b):
            out[b if a == image_id else a] = int(n)
    return out


def not_joined_reason(
    db_path: Path, image_ids: dict[str, int], uid: str, registered: set[int]
) -> dict:
    """Why a photograph is outside the model, with the solver's numbers (RC-03 §5.4 evidence)."""
    pairs = verified_pairs(db_path, image_ids[uid])
    to_model = {k: v for k, v in pairs.items() if k in registered}
    best = max(to_model.values(), default=0)
    if best >= 15:
        code = "pose_not_solved"
    elif pairs and not registered:
        code = "no_initial_pair"
    elif pairs:
        code = "too_few_matches"
    else:
        code = "no_pairs_matched"
    return {"reason_code": code, "tried_pairs": len(pairs), "best_inliers": best}
