"""The service's side of contract 1: the types it hands a PreviewSession, and the seam.

`PhotoMeta` and `Pose` are module 1's own. `default_preview_factory` falls back to a session that
holds photographs without registering any when the preview cannot load.
"""

import importlib
import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol

from recon import capture_set as cs
from recon import limits
from recon.model import Pose
from recon.preview import PhotoMeta
from recon.safe import UnsafeNameError, resolve_within

log = logging.getLogger("recon.service")


class PreviewLike(Protocol):
    def start_run(self, run_id: str, header: dict) -> list[dict]: ...
    def add_photo(self, image_path: Path, meta: Any, on_event: Any = None) -> list[dict]: ...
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

    def add_photo(self, image_path: Path, meta: Any, on_event: Any = None) -> list[dict]:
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
    k = record.get("intrinsics")
    if not k:
        raise ValueError("the photograph has no intrinsics")
    pose = None
    rec_pose = record.get("pose")
    if rec_pose:
        pose = Pose(*engine_pose(rec_pose, convention))
    return PhotoMeta(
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
        depth_path=_map_file(run_dir, record.get("depth"), photo_id),
        confidence_path=_map_file(run_dir, record.get("confidence"), photo_id),
    )


def _map_file(run_dir: Path, named: str | None, photo_id: str) -> Path | None:
    """A record's depth or confidence map as the preview may open it: inside its run's folder
    and within the pixel limit, else none."""
    if not named:
        return None
    try:
        path = resolve_within(run_dir, named)
        limits.check_pixels(path, what="the depth map", most=limits.DEPTH_PIXELS)
    except (UnsafeNameError, limits.LimitError) as exc:
        log.warning("%s: a stored map is taken for missing: %s", photo_id, exc)
        return None
    return path
