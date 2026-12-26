"""A small JPEG of one photograph, in the sizes the scene and the Library ask for."""

from __future__ import annotations

import io
import threading
from pathlib import Path

from PIL import Image, ImageOps

from recon import decode, limits
from recon.project.store import atomic_write

# Long side: enough to recognise a photograph in a camera frustum, and for a large grid cell.
THUMB_PX = 192
LARGE_THUMB_PX = 512
# A large grid asks for dozens at once, each decoding a whole photograph.
_slots = threading.Semaphore(3)


def name_of(stem: str, size: int, recipe: str | None) -> str:
    """The cache file's name; `recipe` last, where the pruning of old recipes reads it."""
    name = stem if size == THUMB_PX else f"{stem}_{size}"
    return f"{name}-{recipe}.jpg" if recipe else f"{name}.jpg"


def stored_turned(source: Path) -> bool:
    """Whether the file's EXIF orientation asks for its pixels to be turned or mirrored."""
    if not limits.read_here(source):
        try:
            return decode.call(decode.heif_orientation, source) in range(2, 9)
        except (decode.DecodeError, decode.DecodeUnavailableError, OSError):
            return False
    try:
        with Image.open(source, formats=limits.IN_PROCESS_FORMATS) as im:
            return im.getexif().get(0x0112) in range(2, 9)
    except (OSError, Image.DecompressionBombError):
        return False


def render(source: Path, size: int, upright: bool = False) -> bytes:
    """`upright` turns the pixels as the file's EXIF orientation says."""
    if source.suffix.lower() in limits.HEIF_SUFFIXES:
        return decode.call(render_heif, source, size, upright)
    return _render(source, size, upright)


def render_heif(source: str, size: int, upright: bool) -> bytes:
    """`render` of a HEIC file, in the decode worker."""
    limits.register_heif()
    return _render(Path(source), size, upright)


def _render(source: Path, size: int, upright: bool) -> bytes:
    limits.check_pixels(source, what="the photograph")
    with Image.open(source) as im:
        im.draft("RGB", (size, size))  # a JPEG is decoded no larger than needed
        small = (ImageOps.exif_transpose(im) if upright else im).convert("RGB")
    small.thumbnail((size, size))
    buf = io.BytesIO()
    small.save(buf, "JPEG", quality=80)
    return buf.getvalue()


def make(source: Path, out: Path, size: int, upright: bool = False) -> None:
    with _slots:
        if out.is_file():
            return
        made = render(source, size, upright)
        out.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(out, made)
