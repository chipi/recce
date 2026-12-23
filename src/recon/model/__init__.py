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
from typing import TYPE_CHECKING, Any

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

    comps: dict[int, pycolmap.Reconstruction]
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
    # The TSDF surface's coverage, the midpoints of the edges where it stops and why it stops
    # there (`recon.surface.classify_edges`), and the floor's height (None without depth).
    coverage: Any = None
    boundary: np.ndarray | None = None
    boundary_kind: np.ndarray | None = None
    floor_z: float | None = None
    # Components hidden because they disagree with the device, with their photographs.
    disagreements: list[dict] = field(default_factory=list)

    def registered_uids(self) -> list[str]:
        regs = {int(i) for r in self.comps.values() for i in r.reg_image_ids()}
        return [p.uid for p in self.photos if self.image_ids.get(p.uid) in regs]

    def component_sizes(self) -> list[int]:
        return sorted((int(r.num_reg_images()) for r in self.comps.values()), reverse=True)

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


def point_table(comps: dict[int, pycolmap.Reconstruction]) -> PointTable:
    """Points of every component together; a point's rays use only its own component's cameras."""
    empty = PointTable(np.zeros((0, 3)), np.zeros(0, int), np.zeros(0), np.zeros(0), [])
    xyz, n_obs, ang, err, imgs = [], [], [], [], []
    for recon in comps.values():
        _collect_points(recon, xyz, n_obs, ang, err, imgs)
    if not xyz:
        return empty
    return PointTable(np.array(xyz), np.array(n_obs), np.array(ang), np.array(err), imgs)


def _collect_points(recon, xyz, n_obs, ang, err, imgs) -> None:
    if recon.num_points3D() == 0:
        return
    centres = {
        int(i): np.asarray(recon.image(i).projection_center()) for i in recon.reg_image_ids()
    }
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
    comps: dict[int, pycolmap.Reconstruction],
    photos: list[PhotoMeta],
    image_ids: dict[str, int],
    uid: str,
    place_by_prior: bool = False,
) -> dict:
    """A camera as on the wire.

    With `place_by_prior` and a usable prior, the camera is at the device's pose, `placed_by:
    "device"` (ADR-0001); `confirmed` says whether the images joined it to a drawn component and
    `agreement_m` how far that component puts its centre from the device's. Otherwise a joined
    photograph is at its matched pose, `placed_by: "images"`, and one in no component has no
    position. `registered` repeats `confirmed` for older readers.
    """
    meta = next(p for p in photos if p.uid == uid)
    out = {
        "photo_id": meta.photo_id,
        "run_id": meta.run_id,
        "registered": False,
        "confirmed": False,
        "component": None,
        "placed_by": None,
        "agreement_m": None,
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
    image = None
    for comp, recon in comps.items():
        if iid is not None and recon.exists_image(iid) and recon.image(iid).has_pose:
            image = recon.image(iid)
            out["registered"] = out["confirmed"] = True
            out["component"] = comp
            break
    if place_by_prior and meta.prior_usable:
        wire = meta.pose.to_wire()
        out["placed_by"] = "device"
        out["position"], out["orientation"] = wire["position"], wire["orientation"]
        if image is not None:
            offset = np.asarray(image.projection_center()) - np.asarray(meta.pose.centre)
            out["agreement_m"] = round(float(np.linalg.norm(offset)), 4)
    elif image is not None:
        out["placed_by"] = "images"
        out["position"], out["orientation"] = _centre_and_orientation(image)
    return out


def point_ids(comps: dict[int, pycolmap.Reconstruction]) -> set[tuple[int, int]]:
    """Point keys `(component, point id)`: ids repeat from 1 in every component."""
    return {(c, int(i)) for c, r in comps.items() for i in r.point3D_ids()}


def points_payload(
    comps: dict[int, pycolmap.Reconstruction], ids: set[tuple[int, int]] | None = None
) -> dict:
    """`{count, xyz, rgb}` with flat lists; `ids=None` takes every point."""
    chosen = sorted(point_ids(comps) if ids is None else ids)
    pts = [comps[c].points3D[i] for c, i in chosen if c in comps and comps[c].exists_point3D(i)]
    xyz = np.array([p.xyz for p in pts], dtype=float).reshape(-1)
    rgb = np.array([p.color for p in pts], dtype=int).reshape(-1)
    return {"count": len(pts), "xyz": xyz.tolist(), "rgb": rgb.tolist()}


def snapshot(
    comps: dict[int, pycolmap.Reconstruction],
    photos: list[PhotoMeta],
    image_ids: dict[str, int],
    scale_state: str,
    frame: dict,
    place_by_prior: bool = False,
) -> dict:
    return {
        "scale_state": scale_state,
        "frame": frame,
        "cameras": [camera_dict(comps, photos, image_ids, p.uid, place_by_prior) for p in photos],
        "points": points_payload(comps),
    }


def all_verified_pairs(db_path: Path) -> dict[tuple[int, int], int]:
    """`(image id, image id)` with the first smaller -> inlier count, for every verified pair."""
    db = pycolmap.Database.open(db_path)
    try:
        pair_ids, counts = db.read_two_view_geometry_num_inliers()
    finally:
        db.close()
    return {divmod(int(i), PAIR_ID_BASE): int(n) for i, n in zip(pair_ids, counts, strict=True)}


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
