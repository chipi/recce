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

# Decoded by native code wherever they are decoded: in the decode worker, accepted or not.
HEIF_SUFFIXES = (".heic", ".hif")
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
DECODE_S = 60  # reading a still's header or preview, in the decode worker (recon.decode)
DEVELOP_DECODE_S = 300  # developing one RAW file there
DECODE_MEMORY_GB = 6.0  # and the worker's memory
FOLDER_FILES = 200_000  # photographs and videos one folder import looks at
LISTED_ENTRIES = 20_000  # entries of one folder the import page lists
ARCHIVE_MEMBERS = 500_000  # files in a project archive
ARCHIVE_RATIO = 200  # a project archive's size unpacked, over packed
SIDECAR_BYTES = 2 * 1024 * 1024  # a preset file, or the XMP packet inside a photograph
OPEN_UPLOADS = 4  # staged uploads in progress, per token
UPLOAD_IDLE_S = 3600  # an upload untouched this long no longer counts as in progress
UPLOAD_EXPIRY_S = 7 * 24 * 3600  # an unfinished upload idle this long is said to have expired
EXPIRED_NOTICE_BYTES = 1024**3  # that much of them and the owner is told
EXPIRED_NOTICE_EVERY_S = 7 * 24 * 3600  # at most
FREE_RESERVE_BYTES = 2 * 1024**3  # disk space nothing that arrives may take
MEMBER_STORED_GB = 100.0  # what a server keeps for one member, unless its owner says otherwise
MEMBER_OPEN_JOBS = 20  # and that member's jobs not yet finished

__all__ = ["LimitError", "check_pixels", "image_pixels"]

_BOMB = re.compile(r"\((\d+) pixels\)")
_heif_lock = threading.Lock()
_heif_ready = False


class LimitError(ValueError):
    """Something is over a limit; the message says which."""


# What Pillow may parse in the Studio's own process. HEIC is read by the decode worker, and a
# file that is none of these, whatever it is named, is not parsed at all.
IN_PROCESS_FORMATS = ("JPEG", "PNG", "MPO")


def read_here(source: str | Path) -> bool:
    """Whether the Studio's own process may parse this file: a JPEG or a PNG by its bytes."""
    try:
        with open(source, "rb") as held:
            head = held.read(8)
    except OSError:
        return False
    return head.startswith((b"\xff\xd8\xff", b"\x89PNG"))


def is_heif(source: str | Path | bytes) -> bool:
    """By the bytes, not the name: a file is what Pillow would take it for."""
    if isinstance(source, bytes | bytearray | memoryview):
        head = bytes(source[:12])
    else:
        try:
            with open(source, "rb") as held:
                head = held.read(12)
        except OSError:
            return False
    return head[4:8] == b"ftyp" and head[8:12] in (
        b"heic", b"heix", b"hevc", b"hevx", b"heim", b"heis", b"mif1", b"msf1",
    )  # fmt: skip


def register_heif() -> None:
    global _heif_ready
    with _heif_lock:
        if _heif_ready:
            return
        import pi_heif

        pi_heif.register_heif_opener()
        _heif_ready = True


def _raw_pixels(path: Path) -> int:
    from recon import decode  # it takes its limits from this module

    sizes = decode.call(decode.raw_sizes, path)
    return sizes["raw_width"] * sizes["raw_height"]


def _raise_for_the_worker(exc: Exception) -> None:
    """A decoder that hung, died or could not start is not an image of unknown size: asking
    again for its size would only wait again."""
    from recon import decode

    stopped = (decode.DecodeTimeoutError, decode.DecodeCrashError, decode.DecodeUnavailableError)
    if isinstance(exc, stopped):
        raise exc


def image_pixels(path_or_bytes: str | Path | bytes) -> int:
    """The pixels an image declares in its header, nothing decoded; 0 for what cannot be read."""
    data = isinstance(path_or_bytes, bytes | bytearray | memoryview)
    try:
        if not data and Path(path_or_bytes).suffix.lower() in RAW_SUFFIXES:
            return _raw_pixels(Path(path_or_bytes))
        if is_heif(path_or_bytes):
            from recon import decode

            width, height = decode.header_of(path_or_bytes)["size"]
            return width * height
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", Image.DecompressionBombWarning)
            source = io.BytesIO(path_or_bytes) if data else path_or_bytes
            with Image.open(source, formats=IN_PROCESS_FORMATS) as im:
                return im.width * im.height
    except Image.DecompressionBombError as exc:
        # Pillow refuses before it says the size anywhere but in its message.
        found = _BOMB.search(str(exc))
        return int(found[1]) if found else IMAGE_PIXELS + 1
    except Exception as exc:  # decoders and LibRaw share no base class; unknown is 0
        _raise_for_the_worker(exc)
        return 0


def refuse_over(found: int, what: str, most: int | None = None) -> None:
    most = IMAGE_PIXELS if most is None else most
    if found > most:
        raise LimitError(
            f"{what} is {found / 1e6:.0f} megapixels, over the limit of {most / 1e6:g}"
        )


def png_without_exif(path_or_bytes: str | Path | bytes) -> bool:
    """A PNG with no eXIf chunk, found from the chunk headers. Pillow's `getexif` decodes the
    whole image of such a file to look for one."""
    data = isinstance(path_or_bytes, bytes | bytearray | memoryview)
    try:
        with io.BytesIO(path_or_bytes) if data else open(path_or_bytes, "rb") as f:
            if f.read(8) != b"\x89PNG\r\n\x1a\n":
                return False
            while len(head := f.read(8)) == 8:
                size, kind = int.from_bytes(head[:4], "big"), head[4:]
                if kind == b"eXIf":
                    return False
                if kind == b"IEND":
                    break
                f.seek(size + 4, 1)
    except OSError:
        return False
    return True


def check_pixels(
    path_or_bytes: str | Path | bytes, *, what: str = "the image", most: int | None = None
) -> int:
    """`image_pixels`, raising LimitError over `most` (IMAGE_PIXELS by default)."""
    found = image_pixels(path_or_bytes)
    refuse_over(found, what, most)
    return found


# Why a node takes no new work, as it says it and the server reads it (ADR-0039, ADR-0045).
ON_BATTERY = "on battery"
SHORT_OF_MEMORY = "short of memory"
# What a pass says of the computer it needs, as `condition` under a stage.
WORKING_ON_BATTERY = "Working on battery"
WAITING_FOR_POWER = "Waiting for power"
WAITING_FOR_MEMORY = "Waiting: this computer is short of memory"
CONDITIONS = (WORKING_ON_BATTERY, WAITING_FOR_POWER, WAITING_FOR_MEMORY)

# A render node and its server (ADR-0008, housekeeping). How long a result that could not be handed
# in is kept by the node, and accepted late by the server; each is set apart, in these bounds.
RESULT_KEPT_H = 24
RESULT_KEPT_H_RANGE = (1, 14 * 24)
CACHE_MAX_DAYS_RANGE = (1, 90)  # 0: no age limit


def node_limits_problem(changes: dict, room_bytes: int | None = None) -> str | None:
    """Why these limits of a render node cannot be set; None when they can. `room_bytes`: what the
    node's disk has free, with what its cache already holds; None where it is not known."""
    checks = {"keep_results_h": RESULT_KEPT_H_RANGE, "cache_max_days": CACHE_MAX_DAYS_RANGE}
    if not changes:
        return "nothing to change"
    for name, value in changes.items():
        if name == "cache_max_gb":
            if not isinstance(value, int | float) or isinstance(value, bool) or not value >= 0:
                return "the cache size is a number of GB, 0 or more"
            if value > 1e6 or (room_bytes is not None and value * 1e9 > room_bytes):
                return f"the node's disk has room for {(room_bytes or 0) / 1e9:.0f} GB of cache"
            continue
        if name not in checks:
            return f"{str(name)[:40]!r} is not a limit of a node"
        low, high = checks[name]
        if name == "cache_max_days" and value == 0 and not isinstance(value, bool):
            continue
        if not isinstance(value, int) or isinstance(value, bool) or not low <= value <= high:
            what = (
                "the time a result is kept, in hours,"
                if name == "keep_results_h"
                else ("the cache's age limit, in days,")
            )
            return f"{what} is a whole number from {low} to {high}"
    return None
