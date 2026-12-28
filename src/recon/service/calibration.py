"""A camera's intrinsics read from a photograph's EXIF, for photographs that arrive without any.

A guess, not a calibration: square pixels, the principal point at the centre, no distortion.
It is good to a few percent, enough for matching to start; the source says which rule gave it.
"""

from __future__ import annotations

import io
import math

from PIL import ExifTags, Image

from recon import decode, lens, limits


def _number(value: object) -> float | None:
    try:
        x = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError, ZeroDivisionError):
        return None
    return x if math.isfinite(x) and x > 0 else None


def intrinsics_from_exif(
    data: bytes, width: int, height: int, formats: tuple | None = limits.IN_PROCESS_FORMATS
) -> dict | None:
    """Pinhole intrinsics for a `width` x `height` image; None without a focal length."""
    if limits.png_without_exif(data):
        return None
    try:
        limits.check_pixels(data)
        if limits.is_heif(data):
            exif = decode.exif_of(data)
        else:
            with Image.open(io.BytesIO(data), formats=formats) as im:
                exif = im.getexif()
    except Exception:  # any decoder error means there is no EXIF to read
        return None
    tags = {**exif, **exif.get_ifd(ExifTags.IFD.Exif)}
    base = ExifTags.Base
    size = (width, height)
    # The focal plane resolution counts the sensor's own pixels; scale to this image's.
    plane = lens.plane_focal(
        _number(tags.get(base.FocalLength)),
        _number(tags.get(base.FocalPlaneXResolution)),
        int(_number(tags.get(base.FocalPlaneResolutionUnit)) or 2),
        size,
        _number(tags.get(base.ExifImageWidth)),
    )
    found = lens.stated_focal(
        size,
        make=str(tags.get(base.Make) or "").strip("\x00 "),
        f35=_number(tags.get(base.FocalLengthIn35mmFilm)),
        plane=plane,
    )
    if found is None:
        return None
    focal_px, source = found
    return {
        "fx": focal_px,
        "fy": focal_px,
        "cx": width / 2.0,
        "cy": height / 2.0,
        "source": "exif_focal_plane" if source == "focal plane" else "exif_35mm",
    }
