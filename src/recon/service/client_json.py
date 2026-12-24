"""What a client sends to be kept, copied by an allow-list of keys and never whole (RFC-0022
section 6). A file reference is never one of them: the Studio names what it stored itself."""

import math

from recon import limits
from recon.safe import is_sha256

# A capture's own fields (RC-03 section 2.3, docs/reference/capture-set-amendments.md).
PHOTO_KEYS = (
    "index", "sensor", "sha256", "tracking_state", "timestamp_ns", "wall_ns",
    "exposure_duration_s", "exposure_offset", "depth_source", "settings", "bit_depth",
)  # fmt: skip
_NESTED = {
    "pose": ("position", "orientation", "frame", "source"),
    "intrinsics": (
        "width", "height", "fx", "fy", "cx", "cy", "model", "distortion", "distortion_model",
        "source",
    ),
    "pose_sigma": ("rotation_deg", "position_m"),
}  # fmt: skip
RUN_KEYS = (
    "pose_convention", "frame", "frames", "axes", "units", "clock", "depth", "intrinsics",
    "site", "targets", "source_run", "stream", "chunks",
)  # fmt: skip
CAMERA_KEYS = (
    "model", "width", "height", "fx", "fy", "cx", "cy", "distortion", "distortion_model",
    "mount",
)  # fmt: skip
# Above any clock in nanoseconds, far below what overflows a float or the catalog's integers.
_MOST = 1e24
_MOST_INDEX = 10**9
_MOST_SIDE = 100_000
_MOST_FOCAL = 1e8


def check_numbers(value: object, what: str) -> None:
    """ValueError for a NaN, an infinity or a number no measurement is, anywhere in `value`."""
    if isinstance(value, dict):
        for key, item in value.items():
            check_numbers(item, f"{what}.{key}")
    elif isinstance(value, list):
        for item in value:
            check_numbers(item, what)
    elif isinstance(value, int | float) and not (
        -_MOST <= value <= _MOST and (isinstance(value, int) or math.isfinite(value))
    ):
        raise ValueError(f"{what} is not a usable number")


def photo_record(meta: dict) -> dict:
    """A photograph's metadata as the record keeps it."""
    check_numbers(meta, "meta")
    record = {k: meta[k] for k in PHOTO_KEYS if k in meta}
    for key, fields in _NESTED.items():
        if isinstance(found := meta.get(key), dict):
            record[key] = {k: found[k] for k in fields if k in found}
        elif found is not None:
            record[key] = found  # the route's own checks say what is wrong with it
    index = record.get("index")
    if isinstance(index, int) and index > _MOST_INDEX:
        raise ValueError("meta.index is not a usable number")
    if isinstance(record.get("intrinsics"), dict):
        _check_intrinsics(record["intrinsics"])
    return record


def _check_intrinsics(k: dict) -> None:
    sides = [k[key] for key in ("width", "height") if key in k]
    if any(type(v) is not int or not 0 < v <= _MOST_SIDE for v in sides):
        raise ValueError("intrinsics.width and height are whole numbers of pixels")
    if len(sides) == 2 and sides[0] * sides[1] > limits.IMAGE_PIXELS:
        raise ValueError("intrinsics name more megapixels than an image may have")
    for key, low in (("fx", 0.0), ("fy", 0.0), ("cx", -_MOST_FOCAL), ("cy", -_MOST_FOCAL)):
        v = k.get(key)
        if isinstance(v, int | float) and not low < v <= _MOST_FOCAL:
            raise ValueError(f"intrinsics.{key} is out of range")


def run_header(manifest: dict) -> dict:
    check_numbers(manifest, "manifest")
    return {k: manifest[k] for k in RUN_KEYS if k in manifest}


def end_manifest(manifest: dict) -> dict:
    """A run's closing manifest: the header's keys and the list of what was sent."""
    return run_header(manifest) | {k: manifest[k] for k in ("sha256",) if k in manifest}


ITEM_ROLES = ("image", "depth", "confidence")
_GIVEN_UP = ("dropped", "rejected")
_MOST_TEXT = 200


def ledger(found: object) -> list[dict]:
    """A sender's list of what it made (RFC-0022 section 2), one item per file."""
    if not isinstance(found, list) or len(found) > limits.PHOTOGRAPHS * len(ITEM_ROLES):
        raise ValueError("manifest.items is a list of the run's items")
    return [_item(i, item) for i, item in enumerate(found)]


def _item(i: int, item: object) -> dict:
    what = f"manifest.items[{i}]"
    if not isinstance(item, dict):
        raise ValueError(f"{what} is not an object")
    name, role, status = item.get("id"), item.get("role"), item.get("status")
    if not (isinstance(name, str) and 0 < len(name) <= _MOST_TEXT and name.isprintable()):
        raise ValueError(f"{what}.id is not an id")
    if role not in ITEM_ROLES:
        raise ValueError(f"{what}.role is one of {', '.join(ITEM_ROLES)}")
    kept: dict = {"id": name, "role": role}
    if status in _GIVEN_UP:
        kept["status"] = status
    sha = item.get("sha256")
    if isinstance(sha, str) and is_sha256(sha.lower()):
        kept["sha256"] = sha.lower()
    elif sha is not None or "status" not in kept:
        raise ValueError(f"{what}.sha256 is not a sha256")
    if type(size := item.get("bytes")) is int and size >= 0:
        kept["bytes"] = size
    if isinstance(reason := item.get("reason"), str):
        kept["reason"] = "".join(c if c.isprintable() else " " for c in reason[:_MOST_TEXT])
    return kept


def cameras(found: dict) -> dict:
    check_numbers(found, "cameras")
    if not all(isinstance(camera, dict) for camera in found.values()):
        raise ValueError("each camera is an object")
    return {
        sensor: {k: camera[k] for k in CAMERA_KEYS if k in camera}
        for sensor, camera in found.items()
    }
