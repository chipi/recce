"""What a node holds on its disk, and how it is removed.

Everything is inside the node's data folder (its `cache` setting): downloaded inputs in `blobs/`,
results not yet handed in under `results/`, a folder for each task, and under `diagnosis/` what a
failed task left to find out why (the owner's own tasks only), for `DIAGNOSIS_KEPT_H` hours and up
to `DIAGNOSIS_MAX_BYTES` in all. Under `resume/<cache key>/` are the steps a failed task had done,
for a retry (the owner's own tasks only), for `RESUME_KEPT_H` hours and up to `RESUME_MAX_BYTES`
in all. They only save time: no stored result depends on them. Beside them, under
`resume/<step key>/`, are the matching databases of camera solves (ADR-0025), with an age and a
size cap of their own, `MATCHING_KEPT_H` and `MATCHING_MAX_BYTES`. Removal never follows a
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

from .. import sfm_matching
from ..safe import is_sha256, resolve_within
from ..stages.external import DONE_PREFIX
from ..stages.external import RESUME_DIR as TASK_RESUME_DIR

DIAGNOSIS_DIR = "diagnosis"
_DATABASE = "database.db"
DIAGNOSIS_KEPT_H = 72
DIAGNOSIS_MAX_BYTES = 2 * 10**9
# The newest folder is kept past that, with its matching database, up to this.
DIAGNOSIS_ONE_MAX_BYTES = 8 * 10**9
# The steps a failed task had done (ADR-0023).
RESUME_DIR = "resume"
# Long enough for a retry or a new pass the next day, as for what is kept for diagnosis.
RESUME_KEPT_H = 72
# Not measured: a dense cloud of 20 million points with its mesh is a few GB without depth maps.
RESUME_MAX_BYTES = 20 * 10**9
# In a task's folder, what its step folder is kept under and was made from.
WORK_NOTE = "recce-resume.json"
_WORK, _RECORD = "work", "record.json"
# A matching database (ADR-0025) since it was last made or used. A week: the changes to placing
# and judging that it saves matching for come over days (eight in two). A choice, not measured.
MATCHING_KEPT_H = 168
# All of them: room for a few large sets, so that one does not push out the others. The size of a
# database on a real set is not measured. It is also the most one may be.
MATCHING_MAX_BYTES = 20 * 10**9
# Read by the step that writes them alone, and large.
_NOT_KEPT = (".dmap", ".log")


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
    paths = entries(owned(data, data / DIAGNOSIS_DIR))
    _prune(data, paths, DIAGNOSIS_KEPT_H, room, newest)


def _prune(data: Path, paths: list[Path], hours: float, room: int, newest: int) -> None:
    edge = time.time() - hours * 3600
    found = []
    for path in paths:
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


def prune_work(
    data: Path,
    room: int | None = None,
    but: Iterable[str] = (),
    matching_room: int | None = None,
) -> None:
    """Remove kept steps and matching databases past their time, then the oldest of each until
    the rest is within its cap; `room` is the steps' cap, and 0 removes all of both but the
    folders named in `but`."""
    found = entries(owned(data, data / RESUME_DIR))
    but = set(but) - {""}
    if but or room == 0:
        for path in found:
            if path.name not in but:
                remove(data, path)
        return
    matching = [p for p in found if (p / _DATABASE).is_file()]
    steps = [p for p in found if p not in matching]
    room = RESUME_MAX_BYTES if room is None else room
    _prune(data, steps, RESUME_KEPT_H, room, room)
    cap = MATCHING_MAX_BYTES if matching_room is None else matching_room
    _prune(data, matching, MATCHING_KEPT_H, cap, cap)


def _record_of(folder: Path) -> dict:
    """A kept matching database's record; empty where there is none that reads."""
    path = folder / sfm_matching.RECORD
    try:
        if folder.is_symlink() or path.is_symlink():
            return {}
        said = json.loads(path.read_bytes())
    except (OSError, ValueError, RecursionError):
        return {}
    return said if isinstance(said, dict) else {}


def matching_of(data: Path, pictures: str) -> set[str]:
    """The kept matching databases made of these photographs (`sfm_matching.pictures_hash`)."""
    root = owned(data, data / RESUME_DIR)
    return {p.name for p in entries(root) if _record_of(p).get("pictures") == pictures}


def keep_matching(
    data: Path, task_folder: Path, cap: int | None = None, steps_room: int | None = None
) -> int | None:
    """Move what a camera solve left to be kept to `resume/<step key>/`; its bytes, or None when
    nothing new is kept. A database that was used again starts its time anew; a pass from scratch
    that made none removes another task's for its key."""
    outbox = task_folder / sfm_matching.OUTBOX
    said = _record_of(outbox) if not outbox.is_symlink() else {}
    key = said.get("key")
    if not isinstance(key, str) or not is_sha256(key):
        return None
    root = owned(data, data / RESUME_DIR)
    target = root / key
    database = outbox / sfm_matching.DATABASE
    if not database.is_symlink() and database.is_file():
        size = size_of(outbox)
        remove(data, target)
        if size > (MATCHING_MAX_BYTES if cap is None else cap):
            return None
        root.mkdir(exist_ok=True)
        os.replace(outbox, target)
        os.utime(target)  # its time starts now
        prune_work(data, steps_room, matching_room=cap)
        return size
    if said.get("reused"):
        if target.is_dir() and not target.is_symlink():
            os.utime(target)
    elif said.get("from_scratch") and _record_of(target).get("task") != said.get("task"):
        remove(data, target)
    return None


def drop_work(data: Path, key: str) -> None:
    if is_sha256(key):
        remove(data, owned(data, data / RESUME_DIR) / key)


def keep_work(
    data: Path, task_folder: Path, room: int | None = None, matching_room: int | None = None
) -> int | None:
    """Move the finished steps of a task that did not end well to `resume/<key>/`, with what they
    were made from (the task's WORK_NOTE); their bytes, or None when there is nothing to keep."""
    note = task_folder / WORK_NOTE
    if note.is_symlink() or not note.is_file():
        return None
    said = json.loads(note.read_bytes())
    key = said["key"]
    if not is_sha256(key):
        return None
    # The stage's own place for them; where it failed before taking them up, the one given.
    for name in (said["keeps"], TASK_RESUME_DIR):
        source = resolve_within(task_folder, name)
        if source.is_dir() and any(p.name.startswith(DONE_PREFIX) for p in entries(source)):
            break
    else:
        return None
    for path in entries(source):
        if path.is_symlink() or path.suffix in _NOT_KEPT:
            remove(data, path)
    size = size_of(source)
    drop_work(data, key)
    if size > (RESUME_MAX_BYTES if room is None else room):
        return None
    root = owned(data, data / RESUME_DIR)
    root.mkdir(exist_ok=True)
    target = root / key
    target.mkdir()
    (target / _RECORD).write_text(json.dumps(said))
    os.replace(source, target / _WORK)
    os.utime(target)  # its time starts now
    prune_work(data, room, matching_room=matching_room)
    return size


def take_work(data: Path, said: dict, into: Path, own_only: bool = False) -> bool:
    """Move the steps kept under `said["key"]` to `into`, when they were made from what `said`
    names; kept steps of anything else are discarded. `own_only`: a pass from scratch takes only
    what its own task (`said["task"]`) had done."""
    kept = owned(data, data / RESUME_DIR) / said["key"]
    if kept.is_symlink() or not kept.is_dir():
        return False
    try:
        record = json.loads((kept / _RECORD).read_bytes())
        same = not own_only or record["task"] == said["task"]
        same = same and record | {"task": said["task"]} == said
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        same = False
    same = same and (kept / _WORK).is_dir() and not (kept / _WORK).is_symlink()
    if same:
        os.replace(kept / _WORK, into)
    remove(data, kept)
    return same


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
    work = entries(data / RESUME_DIR)
    return {
        "resume": len(work),
        "resume_bytes": sum(map(size_of, work)),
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
