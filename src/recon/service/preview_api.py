"""The service's side of contract 1: the types it hands a PreviewSession, and the seam.

Module 1's `recon.preview` and `recon.model` land from another branch. Until they do, the local
stand-ins below carry the same fields, and `default_preview_factory` returns a session that holds
photographs without registering any.
"""

import importlib
import logging
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from recon import capture_set as cs

log = logging.getLogger("recon.service")


@dataclass(frozen=True)
class Pose:
    """cam_from_world, OpenCV camera axes, world z up: `x_cam = R(quaternion) x_world + t`."""

    quaternion: dict
    translation: dict


@dataclass(frozen=True)
class PhotoMeta:
    photo_id: str
    run_id: str
    sha256: str
    width: int
    height: int
    fx: float
    fy: float
    cx: float
    cy: float
    pose: Pose | None
    pose_source: str | None
    tracking_state: str | None
    depth_path: Path | None
    confidence_path: Path | None


class PreviewLike(Protocol):
    def start_run(self, run_id: str, header: dict) -> list[dict]: ...
    def add_photo(self, image_path: Path, meta: Any) -> list[dict]: ...
    def end_run(self, run_id: str) -> list[dict]: ...
    def snapshot(self) -> dict: ...
    def gaps(self) -> dict: ...
    def quality(self) -> dict: ...
    def datasheet(self) -> dict: ...


PreviewFactory = Callable[[Path], PreviewLike]


def empty_snapshot(scale_state: str = "arbitrary") -> dict:
    return {
        "scale_state": scale_state,
        "frame": {"name": "arkit", "up": "+z"},
        "cameras": [],
        "points": {"count": 0, "xyz": [], "rgb": []},
    }


class NullPreview:
    """Stand-in until module 1 lands: keeps every photograph held, registers none."""

    def __init__(self, workdir: Path) -> None:
        self.workdir = workdir

    def start_run(self, run_id: str, header: dict) -> list[dict]:
        return []

    def add_photo(self, image_path: Path, meta: Any) -> list[dict]:
        return [{"type": "photo_held", "photo_id": meta.photo_id, "reason": "no preview engine"}]

    def end_run(self, run_id: str) -> list[dict]:
        return []

    def snapshot(self) -> dict:
        return empty_snapshot()

    def gaps(self) -> dict:
        return {"gaps": []}

    def quality(self) -> dict:
        return {}

    def datasheet(self) -> dict:
        return {}


def _module(name: str) -> Any | None:
    try:
        return importlib.import_module(name)
    except ImportError:
        return None


def default_preview_factory(workdir: Path) -> PreviewLike:
    mod = _module("recon.preview")
    if mod is None or not hasattr(mod, "PreviewSession"):
        log.warning("recon.preview is not installed; the preview registers no photographs")
        return NullPreview(workdir)
    return mod.PreviewSession(workdir)


_ALIASES = {"axes": "camera_axes", "up": "world_up"}
_CONVENTION_KEYS = {"direction", "camera_axes", "world_up", "handedness"}


def normalize_convention(raw: dict) -> dict:
    """A run's declared pose convention in capture_set's field names, validated.

    The build plan writes `axes` and `up`; the capture-set reader reads `camera_axes` and
    `world_up`. Both are accepted; the capture set on disk gets the reader's names.
    """
    conv = {_ALIASES.get(k, k): v for k, v in raw.items()}
    unknown = set(conv) - _CONVENTION_KEYS
    if unknown:
        raise cs.CaptureSetError(f"pose_convention has unknown fields: {sorted(unknown)}")
    conv.setdefault("handedness", "right")
    missing = _CONVENTION_KEYS - set(conv)
    if missing:
        raise cs.CaptureSetError(f"pose_convention lacks {sorted(missing)}")
    cs.PoseConvention(**conv).validate()
    return conv


def _xyz(v: tuple[float, float, float]) -> dict:
    return {"x": v[0], "y": v[1], "z": v[2]}


def engine_pose(record_pose: dict, convention: dict) -> tuple[cs.Mat, cs.Vec]:
    """A record's pose as cam_from_world `(rot, trans)`: OpenCV axes, z-up world."""
    pos, ori = record_pose["position"], record_pose["orientation"]
    return cs.cam_from_world(
        (float(pos["x"]), float(pos["y"]), float(pos["z"])),
        (float(ori["x"]), float(ori["y"]), float(ori["z"]), float(ori["w"])),
        cs.PoseConvention(**convention),
    )


def wire_pose(record_pose: dict, convention: dict) -> dict:
    """The same pose on the wire: camera centre, camera-to-world quaternion, `direction`."""
    rot, trans = engine_pose(record_pose, convention)
    x, y, z, w = cs.matrix_to_quat(cs.transpose(rot))
    return {
        "position": _xyz(cs.camera_centre(rot, trans)),
        "orientation": {"x": x, "y": y, "z": z, "w": w},
        "direction": "camera_to_world",
    }


def make_meta(record: dict, photo_id: str, run_id: str, run_dir: Path, convention: dict) -> Any:
    """Build a PhotoMeta from an images.json record, converting the prior on arrival."""
    meta_cls = getattr(_module("recon.preview"), "PhotoMeta", PhotoMeta)
    pose_cls = getattr(_module("recon.model"), "Pose", Pose)
    k = record["intrinsics"]
    pose = None
    rec_pose = record.get("pose")
    if rec_pose:
        rot, trans = engine_pose(rec_pose, convention)
        qx, qy, qz, qw = cs.matrix_to_quat(rot)
        pose = pose_cls(quaternion={"x": qx, "y": qy, "z": qz, "w": qw}, translation=_xyz(trans))
    return meta_cls(
        photo_id=photo_id,
        run_id=run_id,
        sha256=record["sha256"],
        width=int(record["width"]),
        height=int(record["height"]),
        fx=float(k["fx"]),
        fy=float(k["fy"]),
        cx=float(k["cx"]),
        cy=float(k["cy"]),
        pose=pose,
        pose_source=(rec_pose or {}).get("source"),
        tracking_state=record.get("tracking_state"),
        depth_path=run_dir / record["depth"] if record.get("depth") else None,
        confidence_path=run_dir / record["confidence"] if record.get("confidence") else None,
    )
