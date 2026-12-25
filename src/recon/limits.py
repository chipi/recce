"""The limits at every boundary, in one place (RFC-0022 section 7).

Callers read these as `limits.NAME` when they use them, so a test can lower one.
"""

import io
import re
import threading
import warnings
from pathlib import Path

from PIL import Image

from recon.develop import RAW_SUFFIXES

PHOTOGRAPH_BYTES = 200 * 1024 * 1024  # one photograph or RAW file
JSON_BODY_BYTES = 8 * 1024 * 1024  # a request body that is not a file
MULTIPART_MARGIN_BYTES = 16 * 1024 * 1024  # around a photograph: depth, confidence, meta, envelope
IMAGE_PIXELS = 250_000_000  # one image, read from its header before decoding
DEPTH_PIXELS = 16_000_000  # one depth or confidence map: far above any sensor's
PROJECT_NAME_CHARS = 30  # a name typed for a project: one line on its card (owner, 2026-12-25)
PHOTOGRAPHS = 50_000  # in one run or one upload
VIDEO_BYTES = 8 * 1024**3  # one video
VIDEO_SECONDS = 2 * 3600  # its duration
VIDEO_FRAMES = 5000  # the most frames a workflow may ask of one video
VIDEO_DECODE_S = 2 * 3600  # the time the reading of one video may take
VIDEO_MEMORY_GB = 4.0  # and the memory
ARCHIVE_MEMBERS = 500_000  # files in a project archive
ARCHIVE_RATIO = 200  # a project archive's size unpacked, over packed
SIDECAR_BYTES = 2 * 1024 * 1024  # a preset file, or the XMP packet inside a photograph
OPEN_UPLOADS = 4  # staged uploads in progress, per token
UPLOAD_IDLE_S = 3600  # an upload untouched this long no longer counts as in progress
FREE_RESERVE_BYTES = 2 * 1024**3  # disk space nothing that arrives may take

__all__ = ["LimitError", "check_pixels", "image_pixels"]

_BOMB = re.compile(r"\((\d+) pixels\)")
_heif_lock = threading.Lock()
_heif_ready = False


class LimitError(ValueError):
    """Something is over a limit; the message says which."""


def _register_heif() -> None:
    global _heif_ready
    with _heif_lock:
        if _heif_ready:
            return
        import pi_heif

        pi_heif.register_heif_opener()
        _heif_ready = True


def _raw_pixels(path: Path) -> int:
    import rawpy

    with rawpy.imread(str(path)) as raw:
        sizes = raw.sizes
    return sizes.raw_width * sizes.raw_height


def image_pixels(path_or_bytes: str | Path | bytes) -> int:
    """The pixels an image declares in its header, nothing decoded; 0 for what cannot be read."""
    data = isinstance(path_or_bytes, bytes | bytearray | memoryview)
    try:
        if not data and Path(path_or_bytes).suffix.lower() in RAW_SUFFIXES:
            return _raw_pixels(Path(path_or_bytes))
        _register_heif()
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(path_or_bytes) if data else path_or_bytes) as im:
                return im.width * im.height
    except Image.DecompressionBombError as exc:
        # Pillow refuses before it says the size anywhere but in its message.
        found = _BOMB.search(str(exc))
        return int(found[1]) if found else IMAGE_PIXELS + 1
    except Exception:  # decoders and LibRaw share no base class; unknown is 0
        return 0


def check_pixels(
    path_or_bytes: str | Path | bytes, *, what: str = "the image", most: int | None = None
) -> int:
    """`image_pixels`, raising LimitError over `most` (IMAGE_PIXELS by default)."""
    most = IMAGE_PIXELS if most is None else most
    found = image_pixels(path_or_bytes)
    if found > most:
        raise LimitError(
            f"{what} is {found / 1e6:.0f} megapixels, over the limit of {most / 1e6:g}"
        )
    return found
