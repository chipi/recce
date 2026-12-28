"""What a node holds on its disk, and how it is removed.

Everything is inside the node's data folder (its `cache` setting): downloaded inputs in `blobs/`,
results not yet handed in under `results/`, a folder for each task, and under `diagnosis/` what a
failed task left to find out why (the owner's own tasks only), for `DIAGNOSIS_KEPT_H` hours and up
to `DIAGNOSIS_MAX_BYTES` in all. Removal never follows a
symbolic link: a link is removed as a link, and a `blobs/` or `results/` that is itself a link
out of the data folder is left alone, with what it leads to.
"""

from __future__ import annotations

import json
import os
import shutil
import stat
import time
from collections.abc import Callable, Iterable
from pathlib import Path

DIAGNOSIS_DIR = "diagnosis"
_DATABASE = "database.db"
DIAGNOSIS_KEPT_H = 72
DIAGNOSIS_MAX_BYTES = 2 * 10**9
# The newest folder is kept past that, with its matching database, up to this.
DIAGNOSIS_ONE_MAX_BYTES = 8 * 10**9


def kept_note(task_id: str) -> str:
    """What a failure says is kept of it; short, as it shares the Studio's 500 characters."""
    return f" Kept {DIAGNOSIS_KEPT_H} h on the node: {DIAGNOSIS_DIR}/{task_id}."


class OutsideError(Exception):
    """A folder to be cleaned leads outside the node's data folder."""


def owned(data: Path, folder: Path) -> Path:
    """`folder`, a direct child of the data folder, when it really is one."""
    if folder.exists() or folder.is_symlink():
        if folder.resolve() != data.resolve() / folder.name:
            raise OutsideError(f"the {folder.name} folder leads outside the node's data folder")
    return folder


def size_of(path: Path) -> int:
    """The bytes under `path`, links not followed."""
    try:
        found = path.lstat()
    except OSError:
        return 0
    if not stat.S_ISDIR(found.st_mode):
        return found.st_size if stat.S_ISREG(found.st_mode) else 0
    total = 0
    for folder, _, files in os.walk(path):  # does not descend into linked folders
        for name in files:
            try:
                one = os.lstat(os.path.join(folder, name))
            except OSError:
                continue
            total += one.st_size if stat.S_ISREG(one.st_mode) else 0
    return total


def remove(data: Path, path: Path) -> int:
    """Delete one entry under the data folder; the bytes that freed. A link goes, what it points
    to stays."""
    parent, root = path.parent.resolve(), data.resolve()
    if parent != root and root not in parent.parents:
        raise OutsideError(f"{path.name} is outside the node's data folder")
    freed = size_of(path)
    try:
        if path.is_symlink() or not path.is_dir():
            path.unlink(missing_ok=True)
        else:
            shutil.rmtree(path)  # removes a link inside it, never what it leads to
    except FileNotFoundError:
        return 0
    return freed


def entries(folder: Path) -> list[Path]:
    try:
        return list(folder.iterdir())
    except OSError:
        return []


def drop_unused(data: Path, blobs: Path, keep: Callable[[str], bool], days: float) -> int:
    """Remove cached inputs not used for `days` days; the bytes freed."""
    edge = time.time() - days * 86400
    freed = 0
    for path in entries(owned(data, blobs)):
        try:
            old = path.lstat().st_mtime < edge
        except OSError:
            continue
        if old and not keep(path.name):
            freed += remove(data, path)
    return freed


def prune_diagnosis(data: Path, room: int | None = None, newest: int | None = None) -> None:
    """Remove what failed tasks left that is past its time, then the oldest folders until the rest
    is within `room` bytes; the newest folder alone may take `newest`."""
    room = DIAGNOSIS_MAX_BYTES if room is None else room
    newest = DIAGNOSIS_ONE_MAX_BYTES if newest is None else newest
    edge = time.time() - DIAGNOSIS_KEPT_H * 3600
    found = []
    for path in entries(owned(data, data / DIAGNOSIS_DIR)):
        try:
            found.append((path.lstat().st_mtime, path.name, path))
        except OSError:
            continue
    total = 0
    for n, (made, _, path) in enumerate(sorted(found, reverse=True)):  # the newest first
        total += size_of(path)
        if made < edge or total > (room if n else max(room, newest)):
            remove(data, path)


def keep_diagnosis(data: Path, source: Path, task_id: str) -> int | None:
    """Move `source`, what a failed task left, to `diagnosis/<task_id>`; its bytes, or None when
    there is nothing to keep. The matching database is the thing wanted, so it is the last to be
    left behind: only when it alone passes DIAGNOSIS_ONE_MAX_BYTES."""
    if source.is_symlink() or not source.is_dir():
        return None
    files = sorted(source.iterdir(), key=lambda p: (p.name != _DATABASE, size_of(p)))
    total = 0
    for path in files:
        size = size_of(path)
        if total + size > DIAGNOSIS_ONE_MAX_BYTES:
            remove(data, path)
        else:
            total += size
    root = owned(data, data / DIAGNOSIS_DIR)
    root.mkdir(exist_ok=True)
    target = root / task_id
    remove(data, target)
    older = DIAGNOSIS_MAX_BYTES - total
    prune_diagnosis(data, older, newest=older)
    os.replace(source, target)
    os.utime(target)  # its time starts now
    return total


def measure(
    data: Path, blobs: Path, results: Path, record_name: str, leftovers: Iterable[Path]
) -> dict:
    """What the node holds now. One look at each entry: the cache is one flat folder."""
    cache_bytes = count = 0
    for path in entries(blobs):
        try:
            found = path.lstat()
        except OSError:
            continue
        if stat.S_ISREG(found.st_mode):
            cache_bytes, count = cache_bytes + found.st_size, count + 1
    kept = bytes_kept = 0
    oldest = None
    for folder in entries(results):
        try:
            made = float(json.loads((folder / record_name).read_text())["made_at"])
        except (OSError, ValueError, KeyError, TypeError):
            continue
        kept, bytes_kept = kept + 1, bytes_kept + size_of(folder)
        age = max(time.time() - made, 0.0)
        oldest = age if oldest is None else max(oldest, age)
    diagnosis = entries(data / DIAGNOSIS_DIR)
    return {
        "diagnosis": len(diagnosis),
        "diagnosis_bytes": sum(map(size_of, diagnosis)),
        "cache_bytes": cache_bytes,
        "cache_entries": count,
        "results": kept,
        "results_bytes": bytes_kept,
        "results_oldest_s": oldest,
        "leftover_tasks": sum(1 for _ in leftovers),
        "disk_free_bytes": shutil.disk_usage(data).free,
    }
