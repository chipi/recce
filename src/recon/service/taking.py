"""Taking in what was written into a folder a move had left, so that the catalog lists it."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager, suppress
from pathlib import Path

from recon import capture_set as cs
from recon import decode, limits
from recon.project import Project, ProjectStore, forgotten, layout, library
from recon.project.moves import flush_to_drive
from recon.project.store import flush
from recon.service import importing, pending, stray

log = logging.getLogger("recon.service")

_RECORD = "recce/project.json"
# The database a project's records are in (recon.project.store.Project.catalog_path): copied
# through SQLite. Every other file, whatever its name, is copied as a file.
_DATABASE = "recce/catalog.sqlite3"
_SIDECARS = ("-wal", "-shm", "-journal")
_LEFT = ("studio.lock", "capture.lock", ".DS_Store")
# What a photograph has beside its `images` folder, under its own number.
_MAPS = ("depth", "confidence")
_CHANGED = "it changed while it was being taken in: left where it is"
_WITH_MAPS = (
    "a photograph with depth maps cannot be taken in: it and its maps are left together, so that"
    " they stay matched"
)

# (bytes, format, (width, height)), or None for what is not a photograph
Read = Callable[[Path], "tuple[bytes, str, tuple[int, int]] | None"]


class HeldError(Exception):
    """Another Studio has the old place open."""


@contextmanager
def held(old: Path | None) -> Iterator[None]:
    """The locks a Studio takes in a catalog it writes into (recon.service.pending.Locks), held
    for the old place of a moved catalog. A lock file made for this goes again."""
    if old is None or not old.is_dir():
        yield
        return
    locks, made = [], []
    try:
        for name in (pending.IMPORTS, pending.CAPTURE):
            existed = os.path.lexists(old / name)
            lock = pending.Locks(name)
            if not lock.hold(old):
                raise HeldError(f"another Studio has {old} open: close it there first")
            locks.append(lock)
            if not existed:
                made.append(old / name)
        yield
    finally:
        for lock in locks:  # before the unlink: Windows removes no open file
            lock.release()
        for path in made:
            path.unlink(missing_ok=True)
        for folder in dict.fromkeys(p for path in reversed(made) for p in path.parents):
            if folder != old and folder.is_relative_to(old):
                with suppress(OSError):
                    folder.rmdir()


def record_id(folder: Path) -> str | None:
    """The id a project folder's record gives; None when there is no record that can be read."""
    try:
        found = str(json.loads((folder / _RECORD).read_bytes())["id"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return found if re.fullmatch(r"[\w-]{1,200}", found) else None


def _signature(path: Path) -> tuple | None:
    try:
        found = path.stat()
    except FileNotFoundError:
        return None
    return found.st_size, found.st_mtime_ns


def _copy_database(source: Path, target: Path) -> tuple:
    """A whole copy with what its log holds; the source's state afterwards."""
    with closing(sqlite3.connect(source)) as held, closing(sqlite3.connect(target)) as copy:
        held.backup(copy)
        if copy.execute("pragma quick_check").fetchone()[0] != "ok":
            raise sqlite3.DatabaseError(f"the copy of {source} is damaged")
    flush(target)
    return _signature(source), _signature(source.with_name(f"{source.name}-wal"))


def _state(path: Path, database: Path) -> object:
    """What shows that a file is as it was copied."""
    if path == database:
        return _signature(path), _signature(path.with_name(f"{path.name}-wal"))
    return cs.sha256_file(path)


def _copy_project(
    source: Path, files: list[Path], target: Path, staging: Path, key: str
) -> tuple[dict[Path, object], set[Path], dict[int, Path]] | None:
    """Each file where this catalog keeps its kind, those of the project's own folder under
    `staging`. Answers the state of each source, the folders written and, of each drive written
    outside `staging`, one file; None when a file is in the way."""
    where = layout.of_project(target, key)
    copied: dict[Path, object] = {}
    folders: set[Path] = set()
    drives: dict[int, Path] = {}
    for path in files:
        relative = path.relative_to(source).as_posix()
        there = where.where(relative)
        if there.is_relative_to(target):
            there = staging / there.relative_to(target)
        else:
            where.require(layout.kind_of(relative), write=True)
        there.parent.mkdir(parents=True, exist_ok=True)
        folders.update(there.parents[: len(Path(relative).parts) + 1])
        if relative == _DATABASE:
            copied[path] = _copy_database(path, there)
            continue
        sha = cs.sha256_file(path)
        # A copy of an earlier try may be in another location already.
        same = there.is_file() and cs.sha256_file(there) == sha
        if not same and not forgotten.copy_in(path, there):
            return None
        copied[path] = sha
        if not there.is_relative_to(staging):
            drives[there.stat().st_dev] = there
    return copied, folders, drives


def _remove_copied(source: Path, copied: dict[Path, object]) -> None:
    """Only what was copied goes, and the folders that leaves empty."""
    for path in copied:
        if path == source / _DATABASE:
            for suffix in _SIDECARS:
                path.with_name(f"{path.name}{suffix}").unlink(missing_ok=True)
        path.unlink(missing_ok=True)
    for folder in sorted((p for p in (source, *source.rglob("*")) if p.is_dir()), reverse=True):
        try:
            folder.rmdir()
        except OSError:  # something is still in it
            continue


def take_project(source: Path, target: Path) -> bool:
    """Brings a project folder the catalog does not hold, whole: its records, its database and
    its files. The old one goes only once every file reads back and the database's copy opens.
    False, with nothing removed, when something is in the way."""
    key = record_id(source)
    if key is None or source.is_symlink() or os.path.lexists(target):
        return False
    found = sorted(source.rglob("*"))
    if any(p.is_symlink() for p in found):
        return False
    database = source / _DATABASE
    logs = {database.with_name(f"{database.name}{suffix}") for suffix in _SIDECARS}
    files = [
        p
        for p in found
        if p.is_file() and p.name not in _LEFT and p not in logs and p.suffix != ".recce-part"
    ]
    staging = target.with_name(f".creating-{target.name}")
    try:
        shutil.rmtree(staging, ignore_errors=True)  # ours, from a copy that was cut short
        answer = _copy_project(source, files, target, staging, key)
        if answer is None:
            return False
        copied, folders, drives = answer
        if any(_state(path, database) != was for path, was in copied.items()):
            return False
        target.parent.mkdir(parents=True, exist_ok=True)
        for folder in folders:  # the new names are on disk before the old ones go
            flush(folder)
        staging.rename(target)
        flush(target.parent)
        written = [*drives.values(), *([target / _DATABASE] if database in copied else [])]
        for path in written:  # out of each drive's own cache too
            flush_to_drive(path)
    except (OSError, sqlite3.Error, layout.LocationError):
        log.warning("%s cannot be taken in", source, exc_info=True)
        return False
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    _remove_copied(source, copied)
    return True


def _project_of(catalog: Path, images: Path) -> tuple[Project, str] | None:
    """The project and run whose photographs are kept in the folder `images`."""
    run = images.parent.name
    for project in ProjectStore(catalog, create=False).list():
        if images == project.layout.root("originals") / "runs" / run / "images":
            return project, run
    return None


def _held(project: Project, sha: str) -> bool:
    """Whether the project already has the photograph, whole."""
    for photo in project.photos():
        if photo["sha256"] != sha:
            continue
        path = project.stored(photo["run"], photo["record"]["file"])
        if path is not None and path.is_file() and cs.sha256_file(path) == sha:
            return True
    return False


def _index(project: Project, run_id: str, target: Path, fmt: str, used: set[int]) -> int:
    """The number its name has when no photograph has had it, so that it keeps its name; else
    the next one that neither a row, a deleted photograph nor a file has."""
    culled = library.highest_culled_index(project, run_id)

    def file_of(number: int) -> Path:
        return target.with_name(f"{number:06d}.{fmt}")

    if re.fullmatch(r"\d{6,9}", target.stem):
        number = int(target.stem)
        if number not in used and number > culled and not os.path.lexists(file_of(number)):
            return number
    number = max(max(used, default=0), culled) + 1
    while os.path.lexists(file_of(number)):
        number += 1
    return number


def _record(path: Path, fmt: str, size: tuple[int, int]) -> dict:
    """The row's record, as an import writes it."""
    record = {
        "source_name": path.name,
        "taken": importing.iso(importing.capture_time(path)) or "",
        "format": fmt,
        "width": size[0],
        "height": size[1],
        **importing.gps_entry(path),
    }
    said = importing.describe(path)
    if said and said["intrinsics"] is not None:
        return record | {"intrinsics": said["intrinsics"]}
    return record | {"held": importing.NO_CALIBRATION}


def _unchanged(path: Path, was: tuple | None, sha: str) -> bool:
    """Whether the file is still what was read: checked just before it is removed."""
    try:
        return was is not None and _signature(path) == was and cs.sha256_file(path) == sha
    except OSError:
        return False


def _maps_of(image: Path) -> list[Path]:
    run = image.parent.parent
    return [p for p in (run / role / f"{image.stem}.png" for role in _MAPS) if p.is_file()]


def _named(project: Project, run_id: str, relative: str) -> bool:
    """Whether a photograph's row says this map is its own."""
    role = relative.partition("/")[0]
    return any(p["record"].get(role) == relative for p in project.photos(run_id))


class Photographs:
    """One take-in's photographs that have no row. The runs it makes or adds to are ended once,
    by `close`."""

    def __init__(self, read: Read, close_run: Callable[[Project, str], None]) -> None:
        self._read, self._close_run = read, close_run
        self._runs: dict[tuple[Path, str], Project] = {}
        # Each run's newly taken-in photographs, looked over for strays at the end.
        self._added: dict[tuple[Path, str], tuple[Project, set[str]]] = {}
        # Why a file was left in the old place, for the take-in's answer.
        self.why: dict[Path, str] = {}

    def take(self, catalog: Path, path: Path, target: Path) -> bool | None:
        """Stores a photograph in the run its folder names, and removes it from the old place.
        True: the project lists it now; False: it is left where it is; None: it is not such a
        file, and is moved as any other."""
        if target.parent.name in _MAPS:
            return self._map(catalog, path, target)
        if target.parent.name != "images" or os.path.lexists(target):
            return None
        found = _project_of(catalog, target.parent)
        if found is None:
            return None
        project, run_id = found
        if any(p["record"]["file"] == f"images/{target.name}" for p in project.photos(run_id)):
            return None  # the row's own file is missing: it goes back under its name
        was = _signature(path)
        read = self._source(path)
        if read is None or isinstance(read, str):
            return None if read is None else self._left(path, read)
        data, fmt, size, record = read
        sha = hashlib.sha256(data).hexdigest()
        held = _held(project, sha)
        if not _unchanged(path, was, sha):
            return self._left(path, _CHANGED)
        if held:
            path.unlink()
            return True
        idx = self._add(project, run_id, target, data, fmt, sha, record, size)
        if idx is None:
            return False
        if not _unchanged(path, was, sha):  # what was stored is cut short
            project.unstore_photo(run_id, f"{idx:06d}.{fmt}")
            return self._left(path, _CHANGED)
        path.unlink()
        project.log(f"took in {path.name} from {path.parent} into {run_id}")
        return True

    def _source(self, path: Path) -> tuple[bytes, str, tuple[int, int], dict] | str | None:
        """The photograph and its record; a reason to leave the file where it is; or None for
        what is moved as any other."""
        if _maps_of(path):
            return _WITH_MAPS
        try:
            photograph = self._read(path)
            if photograph is None:
                return None
            data, fmt, size = photograph
            return data, fmt, size, _record(path, fmt, size)
        except (decode.DecodeTimeoutError, decode.DecodeCrashError) as exc:
            return str(exc)  # says nothing about the file: tried again later
        except (limits.LimitError, decode.DecodeError):
            return None
        except OSError as exc:
            return exc.strerror or str(exc)

    def _add(self, project, run_id, target, data, fmt, sha, record, size) -> int | None:
        """Stores it in the run; its number, or None when the run takes no more."""
        new = run_id not in project.run_ids()
        # A run a take-in made is no capture, open or not.
        ours = new or bool(project.run(run_id)["header"].get("import", {}).get("taken_in"))
        keys = project.photo_keys(run_id)
        if (not ours and run_id in project.open_runs()) or len(keys) >= limits.PHOTOGRAPHS:
            return None
        idx = _index(project, run_id, target, fmt, {k[0] for k in keys})
        if new:
            # "stored" so that a start after a crash only ends the run.
            header = {"import": {"taken_in": True, "stored": 0}}
            project.create_run("capture_set", "studio", header, run_id)
        if ours:
            self._runs[project.path, run_id] = project
        self._store(project, run_id, idx, fmt, data, sha, record, size)
        _, added = self._added.setdefault((project.path, run_id), (project, set()))
        added.add(f"{idx:06d}.{fmt}")
        return idx

    def _left(self, path: Path, why: str) -> bool:
        self.why[path] = why
        return False

    def _map(self, catalog: Path, path: Path, target: Path) -> bool | None:
        """A depth or confidence map goes only to the row that names it: under a number that is
        another photograph's here, it would read as that one's."""
        found = _project_of(catalog, target.parent.parent / "images")
        if found is None or _named(*found, f"{target.parent.name}/{target.name}"):
            return None
        return self._left(path, _WITH_MAPS)

    @staticmethod
    def _store(project, run_id, idx, fmt, data, sha, record, size) -> None:
        name = f"{idx:06d}.{fmt}"
        try:
            project.store_photo(
                run_id, idx, fmt, data, sha, record, *size, scope="import", read_back=True
            )
        except BaseException:
            # A file no row names would stand in the way of the next try; the source stays.
            if not any(p["id"] == name for p in project.photos(run_id)):
                (project.originals_dir(run_id) / "images" / name).unlink(missing_ok=True)
            raise

    def close(self) -> None:
        """Ends each run once, from all its photographs; the strays among those just taken in
        are marked as an import's are."""
        for (_, run_id), (project, added) in self._added.items():
            try:
                stray.mark(project, [run_id], added)
            except Exception:  # unmarked, it goes into the pass as any other
                log.exception("looking for stray pictures in %s failed", project.id)
        for (_, run_id), project in self._runs.items():
            try:
                stored = len(project.photo_keys(run_id))
                said = project.run(run_id)["header"].get("import", {})
                project.update_run_header(run_id, {"import": said | {"stored": stored}})
                self._close_run(project, run_id)
            except Exception:  # the next take-in or start ends it
                log.exception("ending the run %s of taken-in photographs failed", run_id)


__all__ = ["HeldError", "Photographs", "held", "record_id", "take_project"]
