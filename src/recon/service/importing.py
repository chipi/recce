"""What an import needs before it stores anything: capture times, runs and places to read."""

from __future__ import annotations

import calendar
import contextlib
import getpass
import io
import math
import os
import re
import sys
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from PIL import ExifTags, Image

from recon import decode, develop, limits
from recon.service.calibration import intrinsics_from_exif
from recon.video import VIDEO_SUFFIXES

# A new run starts when two photographs, taken in order, are more than this far apart. Half an
# hour separates a visit to one place from a visit another day or another place, and keeps a
# slow walk with long pauses in one run. One constant, so a change is one edit.
RUN_GAP_S = 30 * 60

IMPORT_SUFFIXES = {".jpg", ".jpeg", ".png", ".heic", ".hif", *develop.RAW_SUFFIXES}
# Photographs and videos a camera or a phone writes that are not taken: they are counted and
# named, so that nobody formats a card believing all of it is here.
NOT_SUPPORTED_SUFFIXES = {
    ".tif", ".tiff", ".webp", ".avif", ".bmp", ".gif", ".x3f", ".iiq", ".fff", ".dcr", ".kdc",
    ".mrw", ".mef", ".mos", ".erf", ".braw", ".r3d", ".insv", ".insp", ".mts", ".m2ts",
    ".webm", ".wmv", ".mpg", ".mpeg", ".3gp",
}  # fmt: skip
NOT_SUPPORTED = "not a format Recce reads"
_HEIC_BRANDS = {b"heic", b"heix", b"hevc", b"hevx", b"heim", b"heis", b"mif1", b"msf1"}

NO_CALIBRATION = "no_camera_calibration"

_EXIF_TIME = "%Y:%m:%d %H:%M:%S"


def sniff_format(data: bytes) -> str | None:
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:3] == b"\xff\xd8\xff":
        return "jpeg"
    if data[4:8] == b"ftyp" and data[8:12] in _HEIC_BRANDS:
        return "heic"
    return None


def read_header(path: str) -> dict | None:
    """Run in the decode worker: everything an import needs to know of a file it has not stored,
    in one call: format, declared pixels and size as developed, when it was taken and its
    intrinsics from EXIF. None for what cannot be read; OSError when it cannot be opened."""
    source = Path(path)
    raw = develop.is_raw(source)
    with source.open("rb") as f:
        head = f.read(16)
    if raw:
        fmt, size, pixels = source.suffix.lower()[1:], None, None
        with contextlib.suppress(Exception):  # LibRaw's errors have no common base
            sizes = decode.raw_sizes(path)
            size = [sizes["width"], sizes["height"]]
            size = size[::-1] if sizes["flip"] in (5, 6) else size
            pixels = sizes["raw_width"] * sizes["raw_height"]
    else:
        fmt, size = sniff_format(head), None
        pixels = limits.image_pixels(source)
        if fmt:
            try:
                with Image.open(source) as im:
                    size = list(im.size)
            except Image.DecompressionBombError:
                pass
            except Exception:  # an unreadable image is reported by the caller
                return None
    found = {"format": fmt, "size": size, "pixels": pixels, "taken": None, "intrinsics": None}
    found["gps"] = None
    if pixels is not None and pixels > limits.IMAGE_PIXELS:
        return found
    preview = embedded_preview(source) if raw else None
    found["taken"] = _exif_time(source)
    if found["taken"] is None and preview:
        found["taken"] = _exif_time(io.BytesIO(preview))
    found["gps"] = _position(source, preview)
    shape = size
    if raw and shape is None:  # LibRaw has no sizes: the picture's own, for its EXIF's sake
        with contextlib.suppress(Exception), Image.open(source) as im:
            shape = list(im.size)
    if shape and fmt:
        found["intrinsics"] = intrinsics_from_exif(source.read_bytes(), *shape, formats=None)
        if found["intrinsics"] is None and preview:
            found["intrinsics"] = intrinsics_from_exif(preview, *shape, formats=None)
    return found


_described: OrderedDict[tuple, dict | Exception | None] = OrderedDict()
_described_lock = threading.Lock()
_DESCRIBED = 4096


def describe(path: Path) -> dict | None:
    """`read_header` in the worker, once per file: the probe, the run grouping and the store all
    ask. A file that hung or crashed the decoder is not read a second time."""
    found = path.stat()
    key = (str(path), found.st_size, found.st_mtime_ns)
    with _described_lock:
        if key in _described:
            answer = _described[key]
            if isinstance(answer, Exception):
                raise answer
            return answer
    try:
        answer = decode.call(read_header, path)
    except decode.DecodeError as exc:
        answer = exc
    with _described_lock:
        _described[key] = answer
        while len(_described) > _DESCRIBED:
            _described.popitem(last=False)
    if isinstance(answer, Exception):
        raise answer
    return answer


def forget_all() -> None:
    with _described_lock:
        _described.clear()


def embedded_preview(path: Path) -> bytes | None:
    """The JPEG a RAW file carries; some formats keep their EXIF where only this shows it."""
    try:
        return decode.call(decode.raw_thumbnail, path)
    except (decode.DecodeError, OSError):
        return None


def capture_time(path: Path) -> float | None:
    """When the photograph was taken, in seconds on the camera's own clock; None without a date.

    EXIF carries no time zone, so the value is the wall-clock reading read as UTC. Only the
    differences between photographs are used, and those do not depend on the zone. A RAW file
    with no EXIF to read is dated by its file."""
    try:
        said = describe(path)
    except (decode.DecodeError, decode.DecodeUnavailableError, OSError):
        said = None
    found = said and said["taken"]
    if found is not None or not develop.is_raw(path):
        return found
    try:
        modified = path.stat().st_mtime
    except OSError:
        return None
    # The file's time on this machine's clock, read as wall-clock like EXIF.
    return float(calendar.timegm(time.localtime(modified)))


def gps_entry(path: Path) -> dict:
    """The record's `gps`: where the file says it was taken, as a `device` prior (RC-03, "Pose
    source"); empty for a file that does not say. A position on a map: it stays in the project's
    own records."""
    try:
        said = describe(path)
    except (decode.DecodeError, decode.DecodeUnavailableError, OSError):
        return {}
    return {"gps": said["gps"]} if said and said["gps"] else {}


def _position(source: Path, preview: bytes | None) -> dict | None:
    """Where the file, or the JPEG a RAW one carries, says it was taken, with how good it says
    that is."""
    found = _exif_gps(source) or (preview and _exif_gps(io.BytesIO(preview))) or None
    return found and found | {"accuracy": stated_accuracy(source)}


# An XMP packet stands near the start of the files drones write.
XMP_SCAN = 4 * 1024 * 1024
# `drone-dji:Name="v"` or `<drone-dji:Name>v<`; `Camera:` is Pix4D's namespace for accuracy.
_XMP_TAG = re.compile(
    rb"(?:drone-dji|Camera):([A-Za-z]+)(?:\s*=\s*[\"']([^\"'<>]{1,40})[\"']|>([^<>]{1,40})<)"
)


def _xmp_tags(path: Path) -> dict[str, str]:
    """The drone and camera tags of a file's XMP packet."""
    try:
        with Path(path).open("rb") as f:
            head = f.read(XMP_SCAN)
    except OSError:
        return {}
    start = head.find(b"<x:xmpmeta")
    if start < 0:
        return {}
    end = head.find(b"</x:xmpmeta>", start)
    return {
        name.decode(): (attribute or element).decode("ascii", "replace").strip()
        for name, attribute, element in _XMP_TAG.findall(head[start : end if end > 0 else None])
    }


def _tag(tags: dict[str, str], *names: str) -> float | None:
    return next((v for n in names if (v := _number(tags.get(n))) is not None), None)


def _finer_position(tags: dict[str, str]) -> dict | None:
    latitude = _tag(tags, "GpsLatitude", "Latitude")
    # DJI's own spelling of longitude on some aircraft.
    longitude = _tag(tags, "GpsLongtitude", "GpsLongitude", "Longitude")
    altitude = _tag(tags, "AbsoluteAltitude")
    if latitude is None or longitude is None or altitude is None:
        return None
    if abs(latitude) > 90 or abs(longitude) > 180 or not -1000 < altitude < 100_000:
        return None
    return {"latitude": latitude, "longitude": longitude, "altitude_m": altitude}


def stated_accuracy(path: Path) -> dict | None:
    """What a file's XMP says of how good its position is: `std_m` (east, north, up), DJI's
    `rtk_flag`, and DJI's own finer `position`. None where it says nothing of it.

    DJI writes `RtkStdLon`, `RtkStdLat`, `RtkStdHgt` and `RtkFlag`; the Pix4D camera namespace,
    which OpenDroneMap reads too, `GPSXYAccuracy` and `GPSZAccuracy`. EXIF's horizontal error and
    DOP state no height and no fixed solution, so they make nothing precise."""
    tags = _xmp_tags(path)
    found: dict = {}
    if "RtkFlag" in tags:
        flag = _tag(tags, "RtkFlag")
        found["rtk_flag"] = int(flag) if flag is not None else 0
    std = [_tag(tags, "RtkStdLon"), _tag(tags, "RtkStdLat"), _tag(tags, "RtkStdHgt")]
    if std == [None, None, None]:
        sideways = _tag(tags, "GPSXYAccuracy")
        std = [sideways, sideways, _tag(tags, "GPSZAccuracy")]
    if None not in std:
        found["std_m"] = std
    if found and (position := _finer_position(tags)):
        found["position"] = position
    return found or None


def _degrees(value: object, ref: object, negative: str, most: float) -> float | None:
    try:
        d, m, s = (float(v) for v in value)
    except (TypeError, ValueError, ZeroDivisionError):
        return None
    found = d + m / 60 + s / 3600
    ref = ref.strip("\x00 ").upper() if isinstance(ref, str) else ""
    if not (0 <= found <= most) or ref not in ("N", "S", "E", "W"):
        return None
    return -found if ref == negative else found


def _number(value: object) -> float | None:
    try:
        found = float(value)
    except (TypeError, ValueError, ZeroDivisionError):
        return None
    return found if math.isfinite(found) else None


def _exif_gps(source: Path | io.BytesIO) -> dict | None:
    held = source.getvalue() if isinstance(source, io.BytesIO) else source
    if limits.png_without_exif(held):
        return None
    try:
        limits.check_pixels(held)
        with Image.open(source) as im:
            tags = dict(im.getexif().get_ifd(ExifTags.IFD.GPSInfo))
    except Exception:  # any decoder error means there is no EXIF to read
        return None
    tag = ExifTags.GPS
    if tags.get(tag.GPSStatus) == "V":  # the receiver's own word that this is no fix
        return None
    lat = _degrees(tags.get(tag.GPSLatitude), tags.get(tag.GPSLatitudeRef), "S", 90.0)
    lon = _degrees(tags.get(tag.GPSLongitude), tags.get(tag.GPSLongitudeRef), "W", 180.0)
    # 0, 0 is what a camera without a fix writes.
    if lat is None or lon is None or (lat == 0 and lon == 0):
        return None
    out = {"latitude": lat, "longitude": lon, "source": "device"}
    altitude = _number(tags.get(tag.GPSAltitude))
    if altitude is not None and -1000 < altitude < 100_000:
        below = tags.get(tag.GPSAltitudeRef) in (1, b"\x01")
        out["altitude_m"] = -altitude if below else altitude
    for key, name in ((tag.GPSDOP, "dop"), (tag.GPSHPositioningError, "h_error_m")):
        said = _number(tags.get(key))
        if said is not None and 0 <= said < 10_000:
            out[name] = said
    return out


def _exif_time(source: Path | io.BytesIO) -> float | None:
    held = source.getvalue() if isinstance(source, io.BytesIO) else source
    if limits.png_without_exif(held):
        return None
    try:
        limits.check_pixels(held)
        with Image.open(source) as im:
            exif = im.getexif()
            tags = {**exif, **exif.get_ifd(ExifTags.IFD.Exif)}
    except Exception:  # any decoder error means there is no EXIF to read
        return None
    base = ExifTags.Base
    raw = tags.get(base.DateTimeOriginal)
    if not isinstance(raw, str):
        return None
    try:
        stamp = datetime.strptime(raw.strip().rstrip("\x00"), _EXIF_TIME)
    except ValueError:
        return None
    seconds = float(calendar.timegm(stamp.timetuple()))
    sub = tags.get(base.SubsecTimeOriginal)
    digits = re.match(r"\d+", sub.strip()) if isinstance(sub, str) else None
    if digits:
        seconds += float(f"0.{digits.group()}")
    return seconds


def group_runs(
    files: list[Path],
    times: dict[Path, float | None],
    gap_s: float = RUN_GAP_S,
    order: Callable[[Path], str] = str,
) -> list[dict]:
    """Split photographs into runs by capture time.

    Dated photographs sort by time, then by `order` (the name a photograph is known by), and a
    run ends where the gap to the next exceeds
    `gap_s`. Photographs without a date follow, in name order, as one run of their own.
    Each group is {"files", "from", "to"} with the times None for the undated run."""
    dated = sorted(
        (p for p in files if times.get(p) is not None), key=lambda p: (times[p], order(p))
    )
    undated = sorted((p for p in files if times.get(p) is None), key=order)
    groups: list[dict] = []
    for path in dated:
        t = times[path]
        if groups and groups[-1]["to"] is not None and t - groups[-1]["to"] <= gap_s:
            groups[-1]["files"].append(path)
            groups[-1]["to"] = t
        else:
            groups.append({"files": [path], "from": t, "to": t})
    if undated:
        groups.append({"files": undated, "from": None, "to": None})
    return groups


def iso(seconds: float | None) -> str | None:
    """A capture time as the camera's wall clock, without a zone (it has none)."""
    if seconds is None:
        return None
    stamp = datetime.fromtimestamp(seconds, tz=UTC).replace(tzinfo=None)
    return stamp.isoformat(timespec="seconds")


# Folders an operating system, a NAS or a camera's software keeps for itself.
SYSTEM_FOLDERS = {
    "$recycle.bin",
    "system volume information",
    "lost+found",
    "__macosx",
    "@eadir",
}


def too_broad(folder: Path) -> bool:
    """A folder that is the file system's root, a volume's mount folder's parent, the home folder
    or above it: searching it reads the whole machine."""
    folder = folder.resolve()
    home = Path.home().resolve()
    return folder == Path(folder.anchor) or folder == home or folder in home.parents


class TooManyFilesError(ValueError):
    pass


def left_out(path: Path, link: bool) -> str | None:
    """Why a file that is not hidden in a system folder is not taken although it looks like a
    photograph or a video; None for one that is taken, and for a file that is neither."""
    name, suffix = path.name, path.suffix.lower()
    # "._name" is what macOS leaves beside a file on a card: its metadata, not a photograph.
    if name.startswith("._"):
        return None
    taken = suffix in IMPORT_SUFFIXES | VIDEO_SUFFIXES
    if not taken and suffix not in NOT_SUPPORTED_SUFFIXES:
        return None
    if link:
        return "a link: links are not followed"
    if name.startswith("."):
        return "a hidden file"
    return None if taken else NOT_SUPPORTED


def walk_photographs(
    folder: Path,
    skip: Callable[[Path], bool] | None = None,
    not_supported: list[tuple[Path, str]] | None = None,
) -> tuple[list[Path], int]:
    """The photographs and videos in a folder and every folder under it, in path order, and how
    many of those folders could not be read. Hidden and system folders and files are passed
    over, and links are not followed; `skip` says which other folders are passed over. What
    looks like a photograph or a video and is not taken goes into `not_supported` with why.
    Raises OSError when the folder itself cannot be read and TooManyFilesError past the limit."""
    found: list[Path] = []
    refused: list[OSError] = []
    for where, folders, files in os.walk(folder, onerror=refused.append):
        folders[:] = [
            d
            for d in folders
            if not d.startswith(".")
            and d.lower() not in SYSTEM_FOLDERS
            and not (skip and skip(Path(where) / d))
        ]
        for name in files:
            path = Path(where) / name
            suffix = path.suffix.lower()
            if why := left_out(path, path.is_symlink()):
                if not_supported is not None:
                    not_supported.append((path, why))
            elif not name.startswith(".") and suffix in IMPORT_SUFFIXES | VIDEO_SUFFIXES:
                if path.is_file():
                    found.append(path)
        if len(found) > limits.FOLDER_FILES:
            raise TooManyFilesError(
                f"more than {limits.FOLDER_FILES} photographs and videos: choose a smaller folder"
            )
    if refused and Path(refused[0].filename) == folder:
        raise refused[0]
    return sorted(found, key=str), len(refused)


def default_source_roots() -> list[Path]:
    """The folders whose children are mounted cards, disks and network shares: Linux under the
    user's name, /media, /mnt and the desktop's own network mounts, macOS under /Volumes."""
    user = getpass.getuser()
    roots = [Path("/media") / user, Path("/run/media") / user, Path("/Volumes")]
    roots += [Path("/media"), Path("/mnt")]
    if sys.platform.startswith("linux"):
        roots.append(Path(f"/run/user/{os.getuid()}/gvfs"))
    return roots
