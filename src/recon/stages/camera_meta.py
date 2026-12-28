"""Which camera made a photograph, and with what focal length.

A working copy is resized and turned, so what the original said travels inside it: the EXIF tags
COLMAP reads, and in ImageDescription what EXIF cannot hold after a resize (the original size).
A serial number identifies a device: only a hash of it goes further than the original.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import math
from datetime import UTC, datetime
from pathlib import Path

from PIL import ExifTags, Image

_TAG = ExifTags.Base
_PREFIX = "recce:"
_DIAGONAL_35MM = math.hypot(36, 24)
# Millimetres per FocalPlaneResolutionUnit.
_UNIT_MM = {2: 25.4, 3: 10.0, 4: 1.0, 5: 0.001}

# Cameras taken for fisheyes by their maker's name: (make, part of the model; empty for every
# model). A guess: some of their modes deliver straightened pictures. Said as such in the stats.
FISHEYE_CAMERAS = (
    ("gopro", ""),
    ("dji", "osmoaction"),
    ("insta360", ""),
    ("arashivision", ""),
)
# The shape of the frame a maker's 35 mm-equivalent focal length is stated for, where it is not the
# picture's: an iPhone's 16:9 photograph is its 4:3 frame with the top and bottom cut off, and its
# file still says the 4:3 frame's 24 mm. Read against the 16:9 picture's own diagonal, that was
# 2,037 px for Kitchen2 where eight passes solved 2,258 to 2,262; against the 4:3 frame it is 2,219
# (2026-12-28). Other makers are not measured.
NATIVE_ASPECT = {"apple": 4 / 3}
# A set this small of a camera nothing is known about cannot constrain tangential terms.
SMALL_SET = 30
# In a set of several cameras, one of this few photographs cannot constrain them whatever is known
# about it.
FEW_PHOTOGRAPHS = 3
_RAW = {".dng", ".cr2", ".cr3", ".nef", ".arw", ".raf", ".orf", ".rw2", ".pef", ".srw"}


def _text(value: object) -> str | None:
    return (str(value).strip("\x00 ").strip() or None) if value else None


def _number(value: object) -> float | None:
    try:
        if isinstance(value, tuple) and len(value) == 2:
            value = value[0] / value[1]
        found = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError, ZeroDivisionError):
        return None
    return found if math.isfinite(found) and found > 0 else None


def _body(detail: dict) -> str | None:
    """Which device took the photograph, without saying its serial number."""
    serial = _text(detail.get(_TAG.BodySerialNumber))
    if not serial or not serial.strip("0"):
        return None
    return hashlib.sha256(serial.encode()).hexdigest()[:12]


def _equivalent_focal(detail: dict, size: tuple[int, int]) -> float | None:
    if stated := _number(detail.get(_TAG.FocalLengthIn35mmFilm)):
        return stated
    focal = _number(detail.get(_TAG.FocalLength))
    density = _number(detail.get(_TAG.FocalPlaneXResolution))
    unit = _UNIT_MM.get(detail.get(_TAG.FocalPlaneResolutionUnit, 2))
    taken = detail.get(_TAG.ExifImageWidth)
    # The density is per pixel of the photograph as taken: a resized file would mislead.
    if not (focal and density and unit) or (taken and taken not in size):
        return None
    return round(focal * density / unit * _DIAGONAL_35MM / math.hypot(*size), 2)


def _taken(detail: dict) -> str | None:
    """When the photograph was taken, as EXIF writes it, with the fraction of a second."""
    said = _text(detail.get(_TAG.DateTimeOriginal))
    if not said:
        return None
    part = _text(detail.get(_TAG.SubsecTimeOriginal))
    return f"{said}.{part}" if part else said


def raw_identity(path: str) -> dict:
    """What LibRaw says of a RAW file: the EXIF of the JPEG it carries, and where that is silent
    the lens and the shot data (rawpy names no camera). Runs in the decode worker
    (recon.decode.call)."""
    import rawpy

    found: dict = {}
    with rawpy.RawPy() as raw:
        raw.open_file(str(path))
        with contextlib.suppress(Exception):  # no carried JPEG, or one without EXIF
            thumb = raw.extract_thumb()
            if thumb.format == rawpy.ThumbFormat.JPEG:
                with Image.open(io.BytesIO(bytes(thumb.data))) as im:
                    exif = im.getexif()
                    detail = exif.get_ifd(ExifTags.IFD.Exif)
                found = {
                    "make": _text(exif.get(_TAG.Make)),
                    "model": _text(exif.get(_TAG.Model)),
                    "lens": _text(detail.get(_TAG.LensModel)),
                    "focal_mm": _number(detail.get(_TAG.FocalLength)),
                    "f35": _number(detail.get(_TAG.FocalLengthIn35mmFilm)),
                    "taken": _taken(detail),
                    "body": _body(detail),
                }
        with contextlib.suppress(Exception):
            found["lens"] = found.get("lens") or _text(raw.lens.model)
            found["focal_mm"] = found.get("focal_mm") or _number(raw.other.focal_length)
            if not found.get("taken") and raw.other.timestamp:
                when = datetime.fromtimestamp(raw.other.timestamp, UTC)
                found["taken"] = when.strftime("%Y:%m:%d %H:%M:%S")
    return {k: v for k, v in found.items() if v}


def read(path: Path, original_size: tuple[int, int] | None = None) -> dict:
    """`make`, `model`, `lens`, `focal_mm`, `f35` (each None when unsaid), `original`, the
    long and short side as taken, `taken` where the file says when, and `body` where it gives the
    camera's serial number."""
    exif, detail, size = {}, {}, original_size
    # An unreadable header leaves the camera unknown; a RAW container may raise anything.
    with contextlib.suppress(Exception), Image.open(path) as im:
        size = size or im.size
        exif = im.getexif()
        detail = exif.get_ifd(ExifTags.IFD.Exif)
    carried = str(exif.get(_TAG.ImageDescription) or "")
    if carried.startswith(_PREFIX):
        return json.loads(carried.removeprefix(_PREFIX))
    size = size or (0, 0)
    said = {
        "taken": _taken(detail),
        "make": _text(exif.get(_TAG.Make)),
        "model": _text(exif.get(_TAG.Model)),
        "lens": _text(detail.get(_TAG.LensModel)),
        "focal_mm": _number(detail.get(_TAG.FocalLength)),
        "f35": _equivalent_focal(detail, size),
        "body": _body(detail),
    }
    # Pillow opens no RAF, CR3, ORF or RW2, and reads only part of some others.
    if Path(path).suffix.lower() in _RAW and not (said["make"] and said["focal_mm"]):
        from recon import decode  # recon.decode imports this package

        with contextlib.suppress(Exception):
            raw = decode.call(raw_identity, str(path))
            said = {k: v or raw.get(k) for k, v in said.items()}
    where_said = {k: v for k in ("taken", "body") if (v := said.pop(k))}
    return {**where_said, **said, "original": [max(size), min(size)]}


def to_exif(meta: dict) -> Image.Exif:
    exif = Image.Exif()
    exif[_TAG.ImageDescription] = _PREFIX + json.dumps(meta, sort_keys=True)
    for tag, key in ((_TAG.Make, "make"), (_TAG.Model, "model")):
        if meta.get(key):
            exif[tag] = meta[key]
    detail = {}
    if meta.get("lens"):
        detail[_TAG.LensModel] = meta["lens"]
    if meta.get("focal_mm"):
        detail[_TAG.FocalLength] = float(meta["focal_mm"])
    if meta.get("f35"):
        detail[_TAG.FocalLengthIn35mmFilm] = round(meta["f35"])
    if detail:
        exif[ExifTags.IFD.Exif] = detail
    return exif


def fisheye_rule(meta: dict) -> str | None:
    """What makes this a fisheye: `lens name`, `camera maker` (a guess), or None for not one.
    Never the focal length: a fisheye is how a lens maps the view, and rectilinear lenses are
    made far shorter than any limit."""
    if "fisheye" in (meta.get("lens") or "").lower():
        return "lens name"
    make, model = ("".join((meta.get(k) or "").lower().split()) for k in ("make", "model"))
    if any(m in make and part in model for m, part in FISHEYE_CAMERAS):
        return "camera maker"
    return None


def is_fisheye(meta: dict) -> bool:
    return fisheye_rule(meta) is not None


def colmap_model(
    meta: dict, photographs: int, split: bool = False, fisheye: bool | None = None
) -> str:
    """`split`: the set holds more than one camera (a zoom step, the camera turned on end).
    `fisheye` overrules what the files say of the lens."""
    if is_fisheye(meta) if fisheye is None else fisheye:
        return "OPENCV_FISHEYE"
    unknown = not any(meta.get(k) for k in ("make", "model", "focal_mm", "f35"))
    few = (split and photographs <= FEW_PHOTOGRAPHS) or (unknown and photographs < SMALL_SET)
    return "SIMPLE_RADIAL" if few else "OPENCV"


def focal_pixels(meta: dict, size: tuple[int, int], fisheye: bool | None = None) -> float | None:
    """The focal length in pixels of a `size` photograph, or None when the file does not say.
    `fisheye` overrules what the files say of the lens."""
    if meta.get("f35"):
        long, short = max(size), min(size)
        native = NATIVE_ASPECT.get("".join((meta.get("make") or "").lower().split()))
        if native and long / short > native:
            short = long / native
        return meta["f35"] / _DIAGONAL_35MM * math.hypot(long, short)
    # COLMAP's own default (1.2 x the long side) is far off for a fisheye.
    return 0.5 * max(size) if (is_fisheye(meta) if fisheye is None else fisheye) else None


__all__ = [
    "FISHEYE_CAMERAS",
    "colmap_model",
    "fisheye_rule",
    "focal_pixels",
    "is_fisheye",
    "read",
    "to_exif",
]
