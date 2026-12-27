"""How each photograph was taken, and how far the scene is expected to have moved across the
sensor while the shutter was open."""

from __future__ import annotations

import math
from datetime import datetime
from pathlib import Path

import numpy as np
from PIL import ExifTags

from recon import decode, develop, limits
from recon.coach import thresholds as limit
from recon.ruler.load import Camera
from recon.service.photo_info import exif_fields
from recon.stages import camera_meta

_TAG = ExifTags.Base
_DIAGONAL_35MM = math.hypot(36, 24)


def _number(value: object) -> float | None:
    try:
        if isinstance(value, tuple):
            value = value[0] if len(value) == 1 else value[0] / value[1]
        found = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError, ZeroDivisionError, IndexError):
        return None
    return found if math.isfinite(found) and found > 0 else None


def _exif(path: Path) -> tuple[dict, dict]:
    """The file's two EXIF directories, opened as the product opens an untrusted file."""
    if limits.is_heif(path):
        exif = decode.exif_of(path)
    else:
        with decode.open_still(path) as im:
            exif = im.getexif()
            exif.get_ifd(ExifTags.IFD.Exif)
    return dict(exif), dict(exif.get_ifd(ExifTags.IFD.Exif))


def _seconds_of(taken: str | None) -> float | None:
    """A capture time as seconds, only where the file states a fraction of a second: with whole
    seconds a gap of one second may be anything from nothing to two."""
    if not taken or "." not in taken:
        return None
    try:
        return datetime.strptime(taken, "%Y:%m:%d %H:%M:%S.%f").timestamp()
    except ValueError:
        return None


def _from_file(path: Path) -> dict:
    if develop.is_raw(path):
        said = decode.call(exif_fields, path)
        out = {k: _number(said.get(k)) for k in ("iso", "aperture", "focal_mm")}
        shutter = str(said.get("shutter") or "").removesuffix(" s")
        top, _, under = shutter.partition("/")
        if _number(top):
            out["seconds"] = _number(top) / (_number(under) or 1)
        return out
    exif, detail = _exif(path)
    out = {
        "seconds": _number(detail.get(_TAG.ExposureTime)),
        "iso": _number(detail.get(_TAG.ISOSpeedRatings)),
        "aperture": _number(detail.get(_TAG.FNumber)),
        "focal_mm": _number(detail.get(_TAG.FocalLength)),
        "f35": _number(detail.get(_TAG.FocalLengthIn35mmFilm)),
    }
    flash = detail.get(_TAG.Flash)
    out["flash"] = bool(flash & 1) if type(flash) is int else None
    taken = detail.get(_TAG.DateTimeOriginal)
    part = str(detail.get(_TAG.SubsecTimeOriginal) or "").strip("\x00 ")
    if taken and part:
        out["taken_s"] = _seconds_of(f"{str(taken).strip(chr(0) + ' ')}.{part}")
    out["camera"] = str(exif.get(_TAG.Model) or "").strip("\x00 ") or None
    if not out["f35"] and not limits.is_heif(path):
        out["f35"] = camera_meta.read(path).get("f35")
    return out


def photograph(path: Path, record: dict | None) -> dict:
    """What is known of how one photograph was taken; `sources` says where each value is from.
    The run's record (a phone's) goes before the file."""
    record = record or {}
    found: dict = {}
    sources: dict[str, str] = {}
    try:
        for name, value in _from_file(path).items():
            if value is not None:
                found[name], sources[name] = value, "EXIF"
    except (OSError, ValueError, decode.DecodeError, decode.DecodeUnavailableError):
        pass
    if seconds := _number(record.get("exposure_duration_s")):
        found["seconds"], sources["seconds"] = seconds, "images.json exposure_duration_s"
    if stamp := _number(record.get("timestamp_ns")):
        found["taken_s"], sources["taken_s"] = stamp / 1e9, "images.json timestamp_ns"
    width, height = record.get("width"), record.get("height")
    if width and height:
        found["long_side"] = max(width, height)
        fx = _number((record.get("intrinsics") or {}).get("fx"))
        if fx and not found.get("f35"):
            found["f35"] = fx * _DIAGONAL_35MM / math.hypot(width, height)
            sources["f35"] = "computed from images.json intrinsics"
    return found | {"sources": sources}


def ev100(taken: dict) -> float | None:
    """The light the settings were chosen for, as an exposure value at ISO 100."""
    seconds, aperture, iso = (taken.get(k) for k in ("seconds", "aperture", "iso"))
    if not (seconds and aperture and iso):
        return None
    return math.log2(aperture**2 / seconds) - math.log2(iso / 100)


def _turn(a: Camera, b: Camera) -> float:
    return float(np.arccos(np.clip((np.trace(a.rotation.T @ b.rotation) - 1) / 2, -1, 1)))


def _image_motion(camera: Camera, other: Camera, distance: float) -> float | None:
    """How far, in the camera's pixels, points at the working distance move between the two poses:
    a turn that follows the subject while the camera travels cancels here, and not in the sum of
    the two."""
    u, v = np.meshgrid(
        np.linspace(0.2, 0.8, 3) * camera.width, np.linspace(0.2, 0.8, 3) * camera.height
    )
    rays = np.stack(
        [(u - camera.cx) / camera.fx, (v - camera.cy) / camera.fy, np.ones_like(u)], axis=-1
    ).reshape(-1, 3)
    rays /= np.linalg.norm(rays, axis=1, keepdims=True)
    points = camera.position + distance * rays @ camera.rotation.T
    local = (points - other.position) @ other.rotation
    ahead = local[:, 2] > 0
    if not ahead.any():
        return None
    x = camera.fx * local[ahead, 0] / local[ahead, 2] + camera.cx
    y = camera.fy * local[ahead, 1] / local[ahead, 2] + camera.cy
    moved = np.hypot(x - u.reshape(-1)[ahead], y - v.reshape(-1)[ahead])
    return float(np.median(moved))


def smear(
    order: list[tuple[str, str]],
    cameras: dict[tuple[str, str], Camera],
    taken: dict[tuple[str, str], dict],
    distance: dict[tuple[str, str], float],
    working_long: float | None,
) -> dict[tuple[str, str], dict]:
    """For each photograph with a neighbour in capture order close enough in time: the turn and the
    speed against the working distance, taken as steady between the two photographs, and the smear
    they give over the exposure, in pixels of the working size and of the photograph."""
    out = {}
    for i, key in enumerate(order):
        camera, how, away = cameras.get(key), taken.get(key) or {}, distance.get(key)
        seconds, now = how.get("seconds"), how.get("taken_s")
        if camera is None or not (seconds and now and away):
            continue
        turns, speeds, moved = [], [], []
        for j in (i - 1, i + 1):
            if not 0 <= j < len(order) or order[j][0] != key[0]:
                continue
            other, then = cameras.get(order[j]), (taken.get(order[j]) or {}).get("taken_s")
            if other is None or then is None or not 0 < abs(then - now) <= limit.RATE_GAP_S:
                continue
            gap = abs(then - now)
            turns.append(_turn(camera, other) / gap)
            speeds.append(float(np.linalg.norm(other.position - camera.position)) / away / gap)
            if (said := _image_motion(camera, other, away)) is not None:
                moved.append(said / gap)
        if not turns:
            continue
        sensor = max(camera.width, camera.height)
        full = how.get("long_side") or sensor
        working = min(working_long or full, full)
        turn, speed = float(np.mean(turns)), float(np.mean(speeds))
        per_pixel = camera.fx / sensor * (turn + speed) * seconds
        out[key] = {
            "turn_deg_s": math.degrees(turn),
            "speed_per_s": speed,
            "working": per_pixel * working,
            "full": per_pixel * full,
            "followed": float(np.mean(moved)) * seconds * working / sensor if moved else None,
            "focal_working_px": camera.fx / sensor * working,
        }
    return out
