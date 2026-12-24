"""What a photograph's file says about itself, for the Develop page: its size, and from EXIF the
camera, the lens and the exposure. What the file does not say is left out, never guessed."""

from __future__ import annotations

from fractions import Fraction
from pathlib import Path

from PIL import ExifTags, Image, ImageOps

from recon import develop
from recon.service import renditions

_TAG = ExifTags.Base


def _camera(make: str | None, model: str | None) -> str | None:
    if not model:
        return make
    # "NIKON CORPORATION" with "NIKON D850" reads as the model alone.
    if make and make.split()[0].lower() not in model.lower():
        return f"{make} {model}"
    return model


def _shutter(seconds: float) -> str:
    if seconds >= 1:
        return f"{seconds:g} s"
    return f"1/{round(1 / seconds)}"


def _number(value: object) -> float | None:
    try:
        if isinstance(value, tuple) and len(value) == 2:  # a rational as numerator, denominator
            return value[0] / value[1]
        return float(value) if value is not None else None  # type: ignore[arg-type]
    except (TypeError, ValueError, ZeroDivisionError):
        return None


def _text(value: object) -> str | None:
    return (str(value).strip("\x00 ").strip() or None) if value else None


def _tidy(value: float | None) -> float | int | None:
    if value is None:
        return None
    return round(value, 1) if value % 1 else int(value)


def _size(path: Path) -> tuple[int, int]:
    if develop.is_raw(path):
        return renditions.upright_size(path)
    with Image.open(path) as im:
        return ImageOps.exif_transpose(im).size


def _exif(path: Path) -> dict:
    try:
        with Image.open(path) as im:
            exif = im.getexif()
            detail = exif.get_ifd(ExifTags.IFD.Exif)
    except Exception:
        return {}
    iso = detail.get(_TAG.ISOSpeedRatings)
    found = {
        "camera": _camera(_text(exif.get(_TAG.Make)), _text(exif.get(_TAG.Model))),
        "lens": _text(detail.get(_TAG.LensModel)),
        "focal_mm": _tidy(_number(detail.get(_TAG.FocalLength))),
        "aperture": _tidy(_number(detail.get(_TAG.FNumber))),
        "iso": iso[0] if isinstance(iso, tuple) else iso,
    }
    seconds = _number(detail.get(_TAG.ExposureTime))
    if seconds:
        found["shutter"] = _shutter(float(Fraction(seconds).limit_denominator(100000)))
    taken = _text(detail.get(_TAG.DateTimeOriginal))
    if taken and len(taken) >= 19:
        found["taken"] = taken[:10].replace(":", "-") + "T" + taken[11:19]
    return {k: v for k, v in found.items() if v not in (None, "")}


def photo_info(path: Path) -> dict:
    width, height = _size(path)
    return {
        "name": path.name,
        "format": {"JPG": "JPEG"}.get(suffix := path.suffix.lstrip(".").upper(), suffix),
        "raw": develop.is_raw(path),
        "width": width,
        "height": height,
        "megapixels": round(width * height / 1e6, 2),
        "bytes": path.stat().st_size,
    } | _exif(path)
