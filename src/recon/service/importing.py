"""What an import needs before it stores anything: capture times, runs and places to read."""

from __future__ import annotations

import calendar
import getpass
import re
from datetime import UTC, datetime
from pathlib import Path

from PIL import ExifTags, Image

# A new run starts when two photographs, taken in order, are more than this far apart. Half an
# hour separates a visit to one place from a visit another day or another place, and keeps a
# slow walk with long pauses in one run. One constant, so a change is one edit.
RUN_GAP_S = 30 * 60

IMPORT_SUFFIXES = {".jpg", ".jpeg", ".png", ".heic"}

NO_CALIBRATION = "no_camera_calibration"

_EXIF_TIME = "%Y:%m:%d %H:%M:%S"


def capture_time(path: Path) -> float | None:
    """When the photograph was taken, in seconds on the camera's own clock; None without a date.

    EXIF carries no time zone, so the value is the wall-clock reading read as UTC. Only the
    differences between photographs are used, and those do not depend on the zone."""
    try:
        with Image.open(path) as im:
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
    files: list[Path], times: dict[Path, float | None], gap_s: float = RUN_GAP_S
) -> list[dict]:
    """Split photographs into runs by capture time.

    Dated photographs sort by time, then name, and a run ends where the gap to the next exceeds
    `gap_s`. Photographs without a date follow, in name order, as one run of their own.
    Each group is {"files", "from", "to"} with the times None for the undated run."""
    dated = sorted((p for p in files if times.get(p) is not None), key=lambda p: (times[p], p.name))
    undated = sorted((p for p in files if times.get(p) is None), key=lambda p: p.name)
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


def default_source_roots() -> list[Path]:
    """Where an operating system mounts removable volumes: Linux under the user's name, macOS
    under /Volumes."""
    user = getpass.getuser()
    return [Path("/media") / user, Path("/run/media") / user, Path("/Volumes")]


def photographs_in(folder: Path) -> list[Path]:
    """The photographs directly in a folder, in name order."""
    try:
        return sorted(
            (p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in IMPORT_SUFFIXES),
            key=lambda p: p.name,
        )
    except OSError:
        return []


def list_sources(roots: list[Path]) -> list[dict]:
    """Volumes under the mount roots and the folders of camera cards (DCIM/<folder>) on them.

    Each is {"path", "label", "kind": "card" | "volume", "photographs"}; one that holds no
    photograph a folder import could read is left out."""
    out: list[dict] = []
    for root in roots:
        try:
            mounts = sorted(p for p in root.iterdir() if p.is_dir())
        except OSError:
            continue
        for mount in mounts:
            dcim = mount / "DCIM"
            for card in _card_folders(dcim):
                n = len(photographs_in(card))
                if n:
                    label = f"{mount.name}, {card.relative_to(mount).as_posix()}"
                    out.append(
                        {"path": str(card), "label": label, "kind": "card", "photographs": n}
                    )
            n = len(photographs_in(mount))
            if n:
                out.append(
                    {"path": str(mount), "label": mount.name, "kind": "volume", "photographs": n}
                )
    return out


def _is_dir(path: Path) -> bool:
    try:
        return path.is_dir()
    except OSError:
        return False


def _card_folders(dcim: Path) -> list[Path]:
    """The folders of a card's DCIM that hold photographs: DCIM/100CANON, or DCIM itself."""
    if not _is_dir(dcim):
        return []
    try:
        return [dcim, *sorted(p for p in dcim.iterdir() if p.is_dir())]
    except OSError:
        return [dcim]
