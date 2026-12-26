"""A camera's intrinsics read from a photograph's EXIF, for photographs that arrive without any.

A guess, not a calibration: square pixels, the principal point at the centre, no distortion.
It is good to a few percent, enough for matching to start; the source says which rule gave it.
"""

from __future__ import annotations

import io
import math

from PIL import ExifTags, Image

from recon import decode, limits

# The diagonal of a 36 x 24 mm frame: the 35 mm equivalent focal length is defined over it.
FULL_FRAME_DIAGONAL_MM = 43.27
# EXIF FocalPlaneResolutionUnit: 2 inch, 3 centimetre, 4 millimetre, 5 micrometre.
_UNIT_MM = {2: 25.4, 3: 10.0, 4: 1.0, 5: 0.001}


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
    focal_px = None
    source = None

    focal_mm = _number(tags.get(base.FocalLength))
    plane = _number(tags.get(base.FocalPlaneXResolution))
    unit_mm = _UNIT_MM.get(int(_number(tags.get(base.FocalPlaneResolutionUnit)) or 2))
    if focal_mm and plane and unit_mm:
        # The focal plane resolution counts the sensor's own pixels; scale to this image's.
        sensor_px = _number(tags.get(base.ExifImageWidth)) or float(max(width, height))
        focal_px = focal_mm * plane / unit_mm * max(width, height) / max(sensor_px, 1.0)
        source = "exif_focal_plane"
    else:
        f35 = _number(tags.get(base.FocalLengthIn35mmFilm))
        if f35:
            focal_px = f35 * math.hypot(width, height) / FULL_FRAME_DIAGONAL_MM
            source = "exif_35mm"
    if focal_px is None:
        return None
    return {
        "fx": focal_px,
        "fy": focal_px,
        "cx": width / 2.0,
        "cy": height / 2.0,
        "source": source,
    }
