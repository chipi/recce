"""Move trees of files from one folder to another, so that a crash, a full disk or a damaged
copy never costs a file (ADR-0004).

The order is: copy, read back and compare by sha256, let the caller switch its pointer, then
remove the old copy. A journal on disk says how far a move got.
"""

from __future__ import annotations

import contextlib
import ctypes
import errno
import fcntl
import hashlib
import json
import os
import shutil
import stat
import sys
import threading
import time
import unicodedata
import uuid
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from recon import limits
from recon.project import mounts

PART = ".recce-part"
_CHUNK = 1 << 20
_RATE_AFTER_S = 3.0
_COPY_RETRIES = 2
_LISTED = 1000
_COPYFILE_ACL, _COPYFILE_XATTR = 1 << 0, 1 << 2  # <copyfile.h>
_BEFORE_SWITCH = ("planned", "copying", "verifying", "renaming", "failed")
_AFTER_SWITCH = ("switched", "removing")
_SIDECARS = ("-wal", "-shm", "-journal")
# A project is one once this file is there: it arrives last and leaves last.
_PROJECT_FILE = "recce/project.json"


class MoveRefused(ValueError):  # noqa: N818
    """A move that may not start, or a step that may not be taken; the message says why."""


class LeftoverError(MoveRefused):
    """A part file no move wrote stands where this one reads; `path` names it."""

    def __init__(self, path: Path) -> None:
        super().__init__(f"{path} is a part file of an earlier move; remove it first")
        self.path = path


ENDS = ("source", "target")
_KEEPS_CTIME = (
    "apfs",
    "hfs",
    "ext2",
    "ext3",
    "ext4",
    "btrfs",
    "xfs",
    "zfs",
    "f2fs",
    "tmpfs",
    "overlay",
)
# Files the Studio and the system write for themselves.
_OWN = ("studio.lock", ".DS_Store")


class _CancelledError(Exception):
    pass


@dataclass(frozen=True)
class Pair:
    source: Path
    target: Path
    relpaths: tuple[str, ...] | None = None  # None: everything under source


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


# Durability


def _sync_dir(path: Path) -> None:
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError as exc:
        if exc.errno not in (errno.EINVAL, errno.ENOTSUP, errno.EBADF, errno.EACCES):
            raise
    finally:
        os.close(fd)


def _flush_drive(path: Path) -> None:
    """macOS fsync stops at the drive's cache; F_FULLFSYNC empties it."""
    full = getattr(fcntl, "F_FULLFSYNC", None)
    if full is None:
        return
    with contextlib.suppress(OSError), open(path, "rb") as fh:
        fcntl.fcntl(fh.fileno(), full)


def flush_to_drive(path: Path) -> None:
    """A file already fsynced, out of the drive's own cache too."""
    _flush_drive(path)


def durable_write(path: Path, data: bytes) -> None:
    path = Path(path)
    temporary = path.with_name(path.name + ".tmp")
    with open(temporary, "wb") as out:
        out.write(data)
        out.flush()
        os.fsync(out.fileno())
    os.replace(temporary, path)
    _sync_dir(path.parent)
    # A pointer may be on another drive than the journal: old files go on its word.
    _flush_drive(path)


def _hash_from_disk(path: Path) -> str:
    """The sha256 of a file, asking the system not to answer from its cache where it can."""
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        with contextlib.suppress(OSError, AttributeError):
            os.posix_fadvise(fh.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
        if nocache := getattr(fcntl, "F_NOCACHE", None):
            with contextlib.suppress(OSError):
                fcntl.fcntl(fh.fileno(), nocache, 1)
        while chunk := fh.read(_CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def _database_of(relative: str) -> str:
    """The database a log belongs to; the path itself for any other file."""
    suffix = next((s for s in _SIDECARS if relative.endswith(s)), "")
    database = relative.removesuffix(suffix)
    return database if database.endswith((".db", ".sqlite3")) else relative


def _same_bytes(a: Path, b: Path) -> bool:
    return (
        _is_file(_lstat(a))
        and _is_file(_lstat(b))
        and os.lstat(a).st_size == os.lstat(b).st_size
        and _hash_from_disk(a) == _hash_from_disk(b)
    )


def _differs(database: str, members: list[tuple[Path, Path, str]]) -> bool:
    """Whether the new place has something of its own where these would go."""
    if any(
        _lstat(target) is not None and not _same_bytes(source, target)
        for source, target, _ in members
    ):
        return True
    # A log left without its database must not join the one already at the new place.
    if any(relative == database for _, _, relative in members):
        return False
    return any(
        _lstat(target) is None and _lstat(target.parent / Path(database).name) is not None
        for _, target, _ in members
    )


def _reads_back(path: Path, sha256: str) -> bool:
    try:
        return _hash_from_disk(path) == sha256
    except OSError:
        return False


def _copy_bytes(source: Path, part: Path, progress: Callable[[int], None]) -> str:
    """Copy `source` to `part`, fsynced; the sha256 of what was read."""
    digest = hashlib.sha256()
    with open(source, "rb") as read, open(part, "xb") as out:
        while chunk := read.read(_CHUNK):
            digest.update(chunk)
            out.write(chunk)
            progress(len(chunk))
        out.flush()
        os.fsync(out.fileno())
    return digest.hexdigest()


def _copy_mac_attributes(source: Path, copy: Path) -> bool:
    """Python's copystat copies no extended attributes or ACLs on macOS; copyfile(3) does."""
    try:
        copyfile = ctypes.CDLL(None, use_errno=True).copyfile
        copyfile.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_void_p, ctypes.c_uint32]
        copyfile.restype = ctypes.c_int
        flags = _COPYFILE_XATTR | _COPYFILE_ACL
        return copyfile(os.fsencode(source), os.fsencode(copy), None, flags) == 0
    except (OSError, AttributeError):
        return False


def _copy_metadata(source: Path, copy: Path) -> bool:
    """Mode, times, flags and, where Python can, extended attributes. False when some of it
    did not come across."""
    # Before the mode and flags: a read-only copy takes no attributes.
    complete = sys.platform != "darwin" or _copy_mac_attributes(source, copy)
    try:
        shutil.copystat(source, copy, follow_symlinks=False)
    except OSError:
        complete = False
    # A copy that cannot be changed could be neither renamed into place nor discarded.
    names = ("UF_IMMUTABLE", "UF_APPEND", "SF_IMMUTABLE", "SF_APPEND")
    locked = sum(getattr(stat, name, 0) for name in names)
    flags = getattr(os.lstat(copy), "st_flags", 0)
    if flags & locked:
        complete = False
        with contextlib.suppress(OSError):
            os.chflags(copy, flags & ~locked)
    # copystat passes over an attribute the disk refuses without a word.
    if hasattr(os, "listxattr"):
        try:
            wanted = set(os.listxattr(source, follow_symlinks=False))
            complete &= wanted <= set(os.listxattr(copy, follow_symlinks=False))
        except OSError as exc:
            complete &= exc.errno == errno.ENOTSUP
    return complete


# Looking at trees


def _lstat(path: Path) -> os.stat_result | None:
    try:
        return os.lstat(path)
    except (FileNotFoundError, NotADirectoryError):
        return None


def _is_file(found: os.stat_result | None) -> bool:
    return found is not None and stat.S_ISREG(found.st_mode)


def _nearest(path: Path) -> Path:
    while not path.exists() and path != path.parent:
        path = path.parent
    return path


def _inside(path: Path, folder: Path) -> bool:
    """`path` is `folder` or lies in it, by name or by being the same folder on disk."""
    path, folder = Path(os.path.realpath(path)), Path(os.path.realpath(folder))
    there = _lstat(folder)
    for candidate in (path, *path.parents):
        if candidate == folder:
            return True
        found = _lstat(candidate)
        if there is not None and found is not None and os.path.samestat(found, there):
            return True
    return False


def _overlap(a: Path, b: Path) -> bool:
    return _inside(a, b) or _inside(b, a)


def _entries(folder: Path) -> list[os.DirEntry]:
    with os.scandir(folder) as found:
        return sorted(found, key=lambda e: e.name)


def _walk(root: Path, relative: str, dirs: list[dict], files: list[dict]) -> None:
    """Everything at `root/relative`, "" for what is in root. Errors are raised, never skipped:
    a folder that cannot be read must not look empty."""
    path = root / relative if relative else root
    found = os.lstat(path)
    if stat.S_ISLNK(found.st_mode):
        raise MoveRefused(f"{path} is a symbolic link; a move does not follow or copy links")
    if stat.S_ISDIR(found.st_mode):
        if relative:
            dirs.append({"rel": relative, "mode": stat.S_IMODE(found.st_mode)})
        for entry in _entries(path):
            _walk(root, f"{relative}/{entry.name}" if relative else entry.name, dirs, files)
    elif stat.S_ISREG(found.st_mode):
        if path.name.endswith(PART):
            raise LeftoverError(path)
        files.append(
            {"rel": relative, "size": found.st_size, "mtime_ns": found.st_mtime_ns}
            | {"ctime_ns": found.st_ctime_ns}
        )
    else:
        raise MoveRefused(f"{path} is not a file or a folder; a move cannot take it")


def _clean_relpaths(pair: Pair) -> tuple[str, ...] | None:
    if pair.relpaths is None:
        return None
    cleaned = []
    for given in pair.relpaths:
        parts = Path(given).parts
        if not parts or Path(given).is_absolute() or ".." in parts:
            raise MoveRefused(f"{given!r} is not a path inside {pair.source}")
        cleaned.append("/".join(parts))
    under = set(cleaned)
    return tuple(
        r for r in sorted(under) if not any(str(p) in under for p in list(Path(r).parents)[:-1])
    )


def _scan(pairs: Sequence[Pair]) -> tuple[list[dict], list[dict]]:
    all_dirs: list[dict] = []
    all_files: list[dict] = []
    for index, pair in enumerate(pairs):
        dirs: list[dict] = []
        files: list[dict] = []
        if pair.relpaths is None:
            _walk(pair.source, "", dirs, files)
        else:
            for relative in pair.relpaths:
                for parent in reversed(list(Path(relative).parents)[:-1]):
                    found = _lstat(pair.source / parent)
                    if found is not None and stat.S_ISLNK(found.st_mode):
                        raise MoveRefused(f"{pair.source / parent} is a symbolic link")
                if _lstat(pair.source / relative) is not None:
                    _walk(pair.source, relative, dirs, files)
        all_dirs += [{"pair": index, **d} for d in dirs]
        all_files += [{"pair": index, **f} for f in files]
    return all_dirs, all_files


def _units(pairs: Sequence[Pair]) -> list[dict]:
    """What a rename moves whole: the top-level entries, or the listed paths."""
    out = []
    for index, pair in enumerate(pairs):
        names = pair.relpaths
        if names is None:
            names = [e.name for e in _entries(pair.source)]
        out += [{"pair": index, "rel": n} for n in names if _lstat(pair.source / n) is not None]
    return out


# Preconditions


def _check_pair(pair: Pair, journal_dir: Path) -> None:
    for path, what in ((pair.source, "source"), (pair.target, "target")):
        if path.is_symlink():
            raise MoveRefused(f"the {what} {path} is a symbolic link")
    if not pair.source.is_dir():
        raise MoveRefused(f"the folder {pair.source} is not there")
    if pair.target.exists() and not pair.target.is_dir():
        raise MoveRefused(f"{pair.target} is a file, not a folder")
    if _inside(pair.target, pair.source):
        raise MoveRefused(f"{pair.target} is inside {pair.source}")
    if _inside(pair.source, pair.target):
        raise MoveRefused(f"{pair.source} is inside {pair.target}")
    for folder in (pair.source, pair.target):
        if _inside(journal_dir, folder):
            raise MoveRefused(f"the move's journal {journal_dir} is inside {folder}")
    _check_free(pair)


def _check_free(pair: Pair) -> None:
    """Nothing is where the move would write."""
    if pair.relpaths is None:
        if pair.target.is_dir() and _entries(pair.target):
            raise MoveRefused(f"{pair.target} is not empty")
        return
    for relative in pair.relpaths:
        if _lstat(pair.target / relative) is not None:
            raise MoveRefused(f"{pair.target / relative} is already there")


def _key(path: Path) -> Path:
    # Ignoring case refuses a little too much and never too little.
    return Path(os.path.realpath(path).casefold())


def _held(path: Path, folders: set[Path]) -> bool:
    return path in folders or any(p in folders for p in path.parents)


def _check_between(pairs: Sequence[Pair]) -> None:
    sources: dict[Path, list[Pair]] = {}
    for pair in pairs:
        sources.setdefault(_key(pair.source), []).append(pair)
    targets = {_key(p.target) for p in pairs}
    if len(targets) < len(pairs):
        raise MoveRefused("two targets are one folder")
    for pair in pairs:
        source, target = _key(pair.source), _key(pair.target)
        if any(p in targets for p in target.parents):
            raise MoveRefused(f"two targets overlap at {pair.target}")
        if _held(target, set(sources)):
            raise MoveRefused(f"{pair.target} overlaps a folder being moved")
        if _held(source, targets):
            raise MoveRefused(f"{pair.source} overlaps a target")
        if any(p in sources for p in source.parents):
            raise MoveRefused(f"two sources overlap at {pair.source}")
    for same in sources.values():
        if len(same) > 1:
            _check_shared(same)


def _check_shared(pairs: list[Pair]) -> None:
    """Pairs with one source must list different paths of it."""
    taken: set[Path] = set()
    above: set[Path] = set()
    for pair in pairs:
        if pair.relpaths is None:
            raise MoveRefused(f"{pair.source} is moved twice")
        for relative in pair.relpaths:
            path = Path(relative.casefold())
            if _held(path, taken) or path in above:
                raise MoveRefused(f"{pair.source / relative} is moved twice")
            taken.add(path)
            above.update(path.parents)


def _check_open(pairs: Sequence[Pair], journal_dir: Path) -> None:
    others = open_moves(journal_dir)
    theirs = {_key(Path(p[k])) for o in others for p in o["pairs"] for k in ("source", "target")}
    if not theirs:
        return
    mine = {_key(p) for pair in pairs for p in (pair.source, pair.target)}
    if any(_held(m, theirs) for m in mine) or any(_held(t, mine) for t in theirs):
        raise MoveRefused("an unfinished move uses these folders; resume or discard it first")


def _check_names(pairs: Sequence[Pair], files: list[dict]) -> None:
    """Two names that are one on a disk that ignores case would overwrite each other."""
    seen: dict[tuple[str, str], str] = {}
    for f in files:
        folded = unicodedata.normalize("NFC", f["rel"]).casefold()
        key = (str(pairs[f["pair"]].target).casefold(), folded)
        if key in seen:
            raise MoveRefused(f"{seen[key]} and {f['rel']} differ only in case or accents")
        seen[key] = f["rel"]


def _check_space(pairs: Sequence[Pair], files: list[dict]) -> None:
    needed: dict[int, int] = {}
    where: dict[int, Path] = {}
    for f in files:
        folder = _nearest(pairs[f["pair"]].target)
        device = mounts.device_of(folder)
        needed[device] = needed.get(device, 0) + f["size"]
        where[device] = folder
    for device, size in needed.items():
        free = mounts.disk(where[device])["free_bytes"]
        if free < size + limits.FREE_RESERVE_BYTES:
            raise MoveRefused(
                f"not enough room on the disk of {where[device]}: {size} bytes to copy and "
                f"{limits.FREE_RESERVE_BYTES} to keep free, {free} free"
            )


def _resolve(pairs: Iterable[Pair | tuple]) -> list[Pair]:
    out = []
    for given in pairs:
        pair = given if isinstance(given, Pair) else Pair(*given)
        source = Path(os.path.abspath(pair.source))
        target = Path(os.path.abspath(pair.target))
        relpaths = None if pair.relpaths is None else tuple(pair.relpaths)
        out.append(Pair(source, target, relpaths))
    return out


def _prepare(pairs: list[Pair], journal_dir: Path, found: dict) -> tuple:
    if not pairs:
        raise MoveRefused("there is nothing to move")
    pairs = [Pair(p.source, p.target, _clean_relpaths(p)) for p in pairs]
    for pair in pairs:
        _check_pair(pair, journal_dir)
    _check_between(pairs)
    _check_open(pairs, journal_dir)
    dirs, files = _scan(pairs)
    _check_names(pairs, files)
    renames = all(mounts.same_device(p.source, _nearest(p.target)) for p in pairs)
    found["mode"] = "rename" if renames else "copy"
    found["files"] = len(files)
    found["bytes"] = sum(f["size"] for f in files)
    found["free_bytes"] = min(mounts.disk(p.target)["free_bytes"] for p in pairs)
    if not renames:
        _check_space(pairs, files)
    return pairs, dirs, files


def _mount_point(path: Path, table: list[dict]) -> str | None:
    return mounts.match_mount(os.path.realpath(_nearest(path)), table)["mount_point"]


def plan(pairs: Iterable[Pair | tuple], journal_dir: Path) -> dict:
    """What a move would do, without doing it. `refusal` is a sentence, or None."""
    found = {"refusal": None, "mode": None, "bytes": 0, "files": 0, "free_bytes": None}
    try:
        _prepare(_resolve(pairs), Path(journal_dir), found)
    except LeftoverError as exc:
        found["refusal"], found["leftover"] = str(exc), str(exc.path)
    except MoveRefused as exc:
        found["refusal"] = str(exc)
    except OSError as exc:
        found["refusal"] = f"cannot read {exc.filename}: {exc.strerror}"
    return found


def _is_open(journal: dict) -> bool:
    if journal["phase"] in ("done", "cancelled", "abandoned"):
        return False
    return not (journal["phase"] == "failed" and journal["rolled_back"])


def open_moves(journal_dir: Path) -> list[dict]:
    """The journals a person can still resume or discard, oldest first."""
    out = []
    for path in Path(journal_dir).glob("*.json"):
        try:
            journal = json.loads(path.read_bytes())
            if _is_open(journal):
                out.append(journal)
        except (ValueError, KeyError, TypeError):
            continue
    return sorted(out, key=lambda j: (j["started"], j["id"]))


def _signature(path: str | Path) -> list[int] | None:
    found = _lstat(Path(path))
    return None if found is None else [found.st_size, found.st_mtime_ns]


def left_alone(journal: dict, path: str | Path) -> bool:
    """Whether the person said to keep or leave the file that is at `path`: one written there
    since is another file, and is listed."""
    hidden = journal.get("hidden", {})
    return str(path) in hidden and hidden[str(path)] == _signature(path)


class Move:
    """One move, in the caller's thread. `status` and `cancel` may be called from another.

    `switch()` rewrites the caller's pointer, atomically and idempotently; `is_switched()` says
    whether the pointer names the new place, and nothing else: from then on the new place is in
    use. `confirmed()` says whether all that goes with the pointer is in place too; no old file
    is removed until it does. `late()` is what may have been made in the old place since the
    move began, as pairs with their paths: it is taken after the switch, never over a file that
    differs, and a move is not done before it is. `expected_sha256(source_dir, relpath)` is the
    hash on record, or None. `checkpoint(phase, detail)` is called at every step boundary.
    """

    def __init__(
        self,
        journal_dir: Path,
        journal: dict,
        *,
        switch: Callable[[], None],
        is_switched: Callable[[], bool],
        expected_sha256: Callable[[Path, str], str | None] | None = None,
        checkpoint: Callable[[str, str], None] | None = None,
        confirmed: Callable[[], bool] | None = None,
        late: Callable[[], list[Pair]] | None = None,
    ) -> None:
        self.journal_dir = Path(journal_dir)
        self.id = journal["id"]
        self._journal = journal
        self._switch = switch
        self._is_switched = is_switched
        self._expected = expected_sha256
        self._checkpoint = checkpoint
        self._confirmed = confirmed
        self._late = late
        self._swept: set[Path] = set()  # folders the late files were in
        self._lock = threading.Lock()
        self._running = False
        self._cancel = False
        self._verified_here = False  # the targets were read back by this very run
        self._current: str | None = None
        self._copying_since: float | None = None
        self._copied_now = 0
        self.pairs = [
            Pair(
                Path(p["source"]),
                Path(p["target"]),
                None if p["relpaths"] is None else tuple(p["relpaths"]),
            )
            for p in journal["pairs"]
        ]
        self._dirs: dict[tuple[int, str], dict] = {}
        self._files: dict[tuple[int, str], dict] = {}
        self._claims: set[tuple[int, str]] = set()
        self._made: set[str] = set()
        self._moving: list[dict] = []
        self._log = None

    # Making and opening

    @classmethod
    def create(
        cls,
        pairs: Iterable[Pair | tuple],
        journal_dir: Path,
        *,
        kind: str = "move",
        subject: dict | None = None,
        **callbacks,
    ) -> Move:
        journal_dir = Path(journal_dir)
        journal_dir.mkdir(parents=True, exist_ok=True)
        found: dict = {}
        pairs, dirs, files = _prepare(_resolve(pairs), journal_dir, found)
        move_id = uuid.uuid4().hex
        table = mounts.mount_table()
        journal = {
            "id": move_id,
            "kind": kind,
            "subject": subject or {},
            "source": str(pairs[0].source),
            "target": str(pairs[0].target),
            "pairs": [
                {
                    "source": str(p.source),
                    "target": str(p.target),
                    "relpaths": None if p.relpaths is None else list(p.relpaths),
                    "source_mount": _mount_point(p.source, table),
                    "target_mount": _mount_point(p.target, table),
                    "source_anchor": str(_nearest(p.source)),
                    "target_anchor": str(_nearest(p.target)),
                }
                for p in pairs
            ],
            "mode": found["mode"],
            "phase": "planned",
            "bytes_total": found["bytes"],
            "bytes_done": 0,
            "files_total": found["files"],
            "files_done": 0,
            "error": None,
            "message": None,
            "damaged": [],
            "metadata_lost": 0,
            "kept": [],
            "left": [],
            "strays": [],
            "rolled_back": False,
            "started": _now(),
            "updated": _now(),
        }
        move = cls(journal_dir, journal, **callbacks)
        move._dirs = {(d["pair"], d["rel"]): d for d in dirs}
        move._files = {(f["pair"], f["rel"]): {**f, "sha256": None} for f in files}
        if found["mode"] == "rename":
            move._moving = _units(move.pairs)
        # The manifest first: a journal that is there always has one.
        move._write_manifest()
        move._save()
        return move

    @classmethod
    def open(cls, journal_dir: Path, move_id: str, **callbacks) -> Move:
        journal_dir = Path(journal_dir)
        journal = json.loads((journal_dir / f"{move_id}.json").read_bytes())
        move = cls(journal_dir, journal, **callbacks)
        move._read_manifest()
        if journal["mode"] == "copy":
            move._moving = []
        return move

    # The journal

    @property
    def _manifest(self) -> Path:
        return self.journal_dir / f"{self.id}.manifest.jsonl"

    def _save(self) -> None:
        with self._lock:
            self._journal["updated"] = _now()
            data = json.dumps(self._journal, indent=2).encode()
        durable_write(self.journal_dir / f"{self.id}.json", data)

    def _records(self) -> Iterable[dict]:
        yield from ({"t": "dir", **d} for d in self._dirs.values())
        yield from ({"t": "file", **f} for f in self._files.values())
        yield from ({"t": "unit", **u} for u in self._moving)
        yield from ({"t": "claim", "pair": p, "rel": r} for p, r in sorted(self._claims))
        yield from ({"t": "made", "path": p} for p in sorted(self._made))

    def _write_manifest(self) -> None:
        self._close_log()
        data = "".join(json.dumps(r) + "\n" for r in self._records())
        durable_write(self._manifest, data.encode())

    def _read_manifest(self) -> None:
        for line in self._manifest.read_bytes().splitlines():
            try:
                record = json.loads(line)
            except ValueError:  # a line cut short by a crash; what it announced never began
                continue
            kind = record.pop("t")
            if kind == "file":
                self._files[record["pair"], record["rel"]] = record
            elif kind == "dir":
                self._dirs[record["pair"], record["rel"]] = record
            elif kind == "unit":
                self._moving.append(record)
            elif kind == "claim":
                self._claims.add((record["pair"], record["rel"]))
            else:
                self._made.add(record["path"])

    def _append(self, record: dict) -> None:
        if self._log is None:
            self._log = open(self._manifest, "a+b")
            # A line a crash cut short is ended, so that nothing joins it.
            if self._log.seek(0, os.SEEK_END):
                self._log.seek(-1, os.SEEK_END)
                if self._log.read(1) != b"\n":
                    self._log.write(b"\n")
        self._log.write((json.dumps(record) + "\n").encode())
        self._log.flush()
        os.fsync(self._log.fileno())

    def _close_log(self) -> None:
        if self._log is not None:
            log, self._log = self._log, None
            with contextlib.suppress(OSError):
                log.close()

    def _phase(self, phase: str, **more) -> None:
        with self._lock:
            self._journal.update(phase=phase, **more)
        self._save()
        self._step("phase")

    def _set(self, **values) -> None:
        with self._lock:
            self._journal.update(values)

    def _note(self, key: str, value) -> None:
        with self._lock:
            found = self._journal[key]
            if value not in found and len(found) < _LISTED:
                self._journal[key] = [*found, value]

    def _step(self, detail: str) -> None:
        if self._checkpoint is not None:
            self._checkpoint(self._journal["phase"], detail)

    # What others may ask

    def status(self) -> dict:
        with self._lock:
            out = json.loads(json.dumps(self._journal))
            out["current"] = self._current
            out["seconds_left"] = None
            if out["phase"] == "copying" and self._copying_since is not None:
                elapsed = time.monotonic() - self._copying_since
                if elapsed >= _RATE_AFTER_S and self._copied_now:
                    left = max(out["bytes_total"] - out["bytes_done"], 0)
                    out["seconds_left"] = left * elapsed / self._copied_now
        return out

    def cancel(self) -> bool:
        """Stop before the next file; False once the switch has begun."""
        with self._lock:
            if self._journal["phase"] not in _BEFORE_SWITCH:
                return False
            self._cancel = True
        return True

    def _stop_if_cancelled(self) -> None:
        if self._cancel:
            raise _CancelledError

    # Running

    @contextlib.contextmanager
    def _working(self):
        with self._lock:
            if self._running:
                raise MoveRefused("this move is already running")
            self._running = True
        self._verified_here = False
        try:
            yield
        finally:
            self._close_log()
            with self._lock:
                self._running = False
                self._current = None

    def run(self) -> dict:
        if self._journal["phase"] != "planned":
            raise MoveRefused("this move has started before; resume or discard it")
        with self._working():
            self._set(error=None)
            self._forward()
        return self.status()

    def resume(self) -> dict:
        """Carry on from wherever the journal says the move got."""
        with self._working():
            phase = self._journal["phase"]
            if not _is_open(self._journal):
                return self.status()
            self._set(error=None, leftover=None)
            if phase in _AFTER_SWITCH:
                self._finish()
                return self.status()
            try:
                switched = self._is_switched()
            except (OSError, MoveRefused) as exc:
                self._set(error=str(exc))
                self._save()
                return self.status()
            if switched:
                self._do_switch()
            elif phase == "switching":
                self._resume_switching()
            elif phase == "renaming":
                self._resume_renaming()
            else:
                self._forward(again=True)
        return self.status()

    def discard_refusal(self, *, gone_ok: bool = False) -> str | None:
        """Why `discard` would do nothing now, or None."""
        if not _is_open(self._journal):
            return "this move is over"
        try:
            if self._journal["phase"] in _AFTER_SWITCH or self._is_switched():
                return "the new place is already in use: resume it"
            self._check_discard(gone_ok)
        except (OSError, MoveRefused) as exc:
            return str(exc)
        return None

    def _check_discard(self, gone_ok: bool) -> None:
        """Before the switch, only what the old place needs has to be there: a target that is gone
        keeps its copies. Renames need both ends, to be undone."""
        ends = ("source", "target") if self._moving else ("source",)
        if not gone_ok and not self._moving:
            for pair in self.pairs:
                if not pair.source.is_dir():
                    raise MoveRefused(f"the folder {pair.source} is not there")
        self._check_mounts(ends)
        for unit in self._moving:
            pair = self.pairs[unit["pair"]]
            source, target = pair.source / unit["rel"], pair.target / unit["rel"]
            if _lstat(source) is None and _lstat(target) is None:
                raise MoveRefused(f"{source} is in neither place: is its disk connected?")

    def discard(self, *, gone_ok: bool = False) -> bool:
        """Put things back as before the move. False once the caller's pointer is switched, or
        when a source is not there to fall back on. With `gone_ok` the caller knows the old place
        is connected: a source that is not there was removed, and its copies are kept."""
        with self._working():
            if not _is_open(self._journal):
                return False
            if refusal := self.discard_refusal(gone_ok=gone_ok):
                self._set(error=refusal)
                return False
            try:
                if self._journal["phase"] == "switching":
                    # A crash while undoing must not resume into the switch.
                    self._phase("renaming" if self._moving else "verifying")
                self._undo()
            except (OSError, MoveRefused) as exc:
                self._set(error=str(exc))
                self._save()
                return False
            self._phase("cancelled", rolled_back=True)
        return True

    # Giving up on a disk, after the switch

    def abandon(self, missing: Sequence[Path], *, discardable: bool = False, **said) -> dict:
        """Close a move that cannot finish for want of a disk, deleting nothing, with a record of
        what was not removed and of what is only on the disks in `missing`. Before the switch
        that is only when it cannot be discarded either."""
        with self._working():
            if not _is_open(self._journal):
                raise MoveRefused("this move is over")
            switched = self._journal["phase"] in _AFTER_SWITCH or self._is_switched()
            if not switched and discardable:
                raise MoveRefused("nothing has switched: discard it instead")
            more = {}
            if not switched:
                # The pointer stays on the old place: what reached the new one is spare, or all
                # there is of a file.
                more["stranded"] = sorted([i, r] for i, r in self._claims)
                more["strays"] = [*self._journal["strays"], *self._renamed_across()]
            report = self._left_behind(missing) | {"unswitched": not switched} | said
            self._phase("abandoned", abandoned=report, **more)
        return self.status()

    def _renamed_across(self) -> list[str]:
        """Where a rename cut short may have left entries in the new place."""
        return [str(self.pairs[u["pair"]].target / u["rel"]) for u in self._moving]

    def _left_behind(self, missing: Sequence[Path]) -> dict:
        def away(path: Path) -> bool:
            return any(path.is_relative_to(folder) for folder in missing)

        kept, gone, only = [0, 0], [0, 0], []
        for (index, relative), entry in sorted(self._files.items()):
            source = self.pairs[index].source / relative
            target = self.pairs[index].target / relative
            if away(source):
                # It may still be on the missing disk; it is the only one if the new is not there.
                gone = [gone[0] + 1, gone[1] + entry["size"]]
                if not away(target) and _lstat(target) is None:
                    only.append(str(source))
            elif _lstat(source) is not None:
                kept = [kept[0] + 1, kept[1] + entry["size"]]
            elif away(target):
                only.append(str(target))
        late, unlisted = self._not_taken(away)
        return {
            "at": _now(),
            "kept_old": {"files": kept[0], "bytes": kept[1]},
            "on_missing": {"files": gone[0], "bytes": gone[1]},
            "only_there": {"count": len(only), "files": only[:_LISTED]},
            "not_taken": {"count": len(late), "files": late[:_LISTED]},
            "unlisted": unlisted,
        }

    # What a closed move left, for the person to see and act on

    def old_copies(self, *, now: Callable[[Path], Path] = Path) -> list[tuple[Path, Path, dict]]:
        """(the copy not in use, its counterpart, record) of each that can be seen now: the old
        copies of an abandoned move, and what a discarded one left on a disk that was away."""
        if _is_open(self._journal) or self._journal.get("dismissed"):
            return []
        unswitched = (self._journal.get("abandoned") or {}).get("unswitched")
        if self._journal["phase"] == "abandoned" and not unswitched:
            found = [(key, self.pairs[key[0]].source, self.pairs[key[0]].target)
                     for key in sorted(self._files)]  # fmt: skip
        else:
            found = [((i, r), self.pairs[i].target, self.pairs[i].source)
                     for i, r in self._journal.get("stranded", [])]  # fmt: skip
        out = []
        for key, here, there in found:
            entry = self._files.get(key)
            seen = _lstat(now(here / key[1]))
            if entry and _is_file(seen) and seen.st_size == entry["size"]:
                out.append((here / key[1], there / key[1], entry))
        for index, relative in self._journal.get("stranded", []):
            pair = self.pairs[index]
            part = pair.target / (relative + PART)
            if _is_file(seen := _lstat(now(part))):
                entry = {"size": seen.st_size, "sha256": None, "part": True}
                out.append((part, pair.source / relative, entry))
        out = [(now(here), now(there), entry) for here, there, entry in out]
        # Moved since with the catalog's folder, or still where they were.
        return [f for f in out if not left_alone(self._journal, f[0]) and _lstat(f[0])]

    def stayed(self, *, left: bool = True, now: Callable[[Path], Path] = Path) -> list[Path]:
        """The files a closed move left where they were, or could not account for."""
        if _is_open(self._journal) or self._journal.get("dismissed"):
            return []
        named = [k["path"] for k in self._journal.get("kept", [])] + self._journal.get("strays", [])
        if left:  # what was written into the old place after the last look into it
            named += [p for p in self._journal.get("left", []) if Path(p).name not in _OWN]
        if left and self._journal["phase"] == "abandoned":
            # Given up with a disk away: what is new in the old place is seen when it is back.
            named += self._not_taken(lambda path: False)[0]
        removable = {path for path, _, _ in self.old_copies(now=now)}
        found: list[Path] = []
        for path in map(now, map(Path, dict.fromkeys(named))):
            # A project's folder renamed across is named as one: its files are what stayed.
            if path.is_dir() and not path.is_symlink():
                found += sorted(p for p in path.rglob("*") if p.is_file())[:_LISTED]
            elif _is_file(_lstat(path)):
                found.append(path)
        return [
            p
            for p in dict.fromkeys(found)
            if p not in removable and not left_alone(self._journal, p)
        ]

    def remove_old_copies(self, *, now: Callable[[Path], Path] = Path) -> dict:
        """Remove each copy not in use that is still what was copied, and whose counterpart is."""
        removed = size = kept = 0
        with self._working():
            for path, other, entry in self.old_copies(now=now):
                if entry.get("part"):
                    # Never finished: it goes while the file it was a copy of is there.
                    if _is_file(_lstat(other)):
                        path.unlink()
                        removed, size = removed + 1, size + entry["size"]
                    else:
                        kept += 1
                elif (
                    entry["sha256"]
                    and _reads_back(path, entry["sha256"])
                    and _reads_back(other, entry["sha256"])
                    and not os.path.samefile(path, other)
                ):
                    path.unlink()
                    removed, size = removed + 1, size + entry["size"]
                else:
                    kept += 1
            self._remove_empty()
        return {"removed": removed, "bytes": size, "kept": kept}

    def keep_old_copies(self, paths: Sequence[str] | None = None) -> None:
        """Stops listing what the closed move left: all of it, or only `paths`."""
        with self._working():
            if paths is None:
                self._set(dismissed=True)
            else:
                held = self._journal.get("hidden", {})
                self._set(hidden=held | {path: _signature(path) for path in paths})
            self._save()

    def forget(self) -> None:
        """Close an open move of a catalog that is gone and is taken off the list; nothing is
        touched, and nothing of it is offered as spare: which place the catalog uses is not
        known."""
        with self._working():
            if _is_open(self._journal):
                self._phase("abandoned", forgotten=True, dismissed=True)

    def rebind(self, changed: dict) -> None:
        """The catalog this move is of is listed under another id or folder now."""
        with self._working():
            self._set(subject=self._journal["subject"] | changed)
            self._save()

    def _not_taken(self, away: Callable[[Path], bool]) -> tuple[list[str], bool]:
        """The late files still in the old place, and whether there may be ones not seen."""
        listed = {self.pairs[i].source / r for i, r in self._files}
        late, unlisted = [], any(away(p.source) for p in self.pairs)
        try:
            # The listed folders too: a project's old folder is no project once its record went.
            for pair in [*self.pairs, *_resolve(self._late() if self._late else [])]:
                files: list[dict] = []
                for relative in pair.relpaths or ():
                    if _lstat(pair.source / relative) is not None:
                        _walk(pair.source, relative, [], files)
                late += [str(pair.source / f["rel"]) for f in files]
        except (OSError, MoveRefused):
            unlisted = True
        return [p for p in dict.fromkeys(late) if Path(p) not in listed], unlisted

    def _note_leftover(self, exc: Exception) -> None:
        if isinstance(exc, LeftoverError):
            self._set(leftover=str(exc.path))

    def _forward(self, *, again: bool = False) -> None:
        try:
            self._check_disks()
            self._stop_if_cancelled()
            if self._journal["mode"] == "rename":
                if not self._rename_all():
                    self._copy_all(again=True)
            else:
                self._copy_all(again=again)
            self._stop_if_cancelled()
            self._check_mounts()
            self._enter_switching()
        except _CancelledError:
            self._give_up("cancelled", None)
            return
        except Exception as exc:  # whatever it is, the old location stays the one in use
            self._note_leftover(exc)
            self._give_up("failed", str(exc) or type(exc).__name__)
            return
        self._do_switch()

    def _enter_switching(self) -> None:
        with self._lock:
            if self._cancel:
                raise _CancelledError
            self._journal["phase"] = "switching"
        self._save()
        self._step("phase")

    def _give_up(self, phase: str, error: str | None) -> None:
        """Before the switch. A failed copy keeps what it copied, for a resume; renames are
        always put back, so the old location is whole."""
        self._close_log()
        rolled_back = False
        try:
            if phase == "cancelled":
                self._undo()
                rolled_back = True
            elif self._moving:
                self._check_mounts()
                self._rename_back()
                rolled_back = not self._claims
        except Exception as exc:  # the journal stays open and says so
            phase, error = self._journal["phase"], f"{error or 'cancelled'}; then: {exc}"
        with contextlib.suppress(OSError):
            # On a full disk the journal keeps its last phase, which resumes the same way.
            self._phase(phase, error=error, rolled_back=rolled_back)
        self._set(phase=phase, error=error, rolled_back=rolled_back)

    def _check_disks(self) -> None:
        if self._journal["mode"] == "copy":
            for pair in self.pairs:
                if not pair.source.is_dir():
                    raise MoveRefused(f"the folder {pair.source} is not there")
        self._check_mounts()

    def _check_mounts(self, ends: Sequence[str] = ("source", "target")) -> None:
        """A disk that was taken out leaves a folder, or none, that must not pass for it."""
        table = mounts.mount_table()
        for pair, saved in zip(self.pairs, self._journal["pairs"], strict=True):
            for end in ends:
                folder, mount = getattr(pair, end), saved[f"{end}_mount"]
                now = _mount_point(folder, table)
                if mount is not None and now is not None and now != mount:
                    raise MoveRefused(
                        f"the disk of {folder} is not the one the move started on: "
                        f"{now} instead of {mount}"
                    )

    # Renaming

    def _rename_all(self) -> bool:
        """False when the system will not rename across: everything is then copied."""
        self._phase("renaming")
        for pair in self.pairs:
            self._make(pair.target)
        for unit in self._moving:
            self._stop_if_cancelled()
            pair = self.pairs[unit["pair"]]
            source, target = pair.source / unit["rel"], pair.target / unit["rel"]
            self._current = unit["rel"]
            self._step(f"before rename {unit['rel']}")
            if _lstat(target) is not None:
                if _lstat(source) is None:
                    continue
                raise MoveRefused(f"{target} is already there")
            self._make(target.parent)
            try:
                os.rename(source, target)
            except OSError as exc:
                if exc.errno != errno.EXDEV:
                    raise
                # Back first: a long copy must not run while the old location is half empty.
                self._rename_back()
                # The journal first: an empty list of renames would read as all of them done.
                self._set(mode="copy", phase="planned")
                self._save()
                self._moving = []
                self._write_manifest()
                _check_space(self.pairs, list(self._files.values()))
                return False
            _sync_dir(target.parent)
            _sync_dir(source.parent)
            self._step(f"after rename {unit['rel']}")
        self._set(files_done=len(self._files), bytes_done=self._journal["bytes_total"])
        return True

    def _rename_back(self) -> None:
        for unit in reversed(self._moving):
            pair = self.pairs[unit["pair"]]
            source, target = pair.source / unit["rel"], pair.target / unit["rel"]
            if _lstat(target) is None:
                if _lstat(source) is None:
                    # Read as put back, a disk that is away would close the move half done.
                    raise MoveRefused(f"{source} is in neither place: is its disk connected?")
                continue
            found = _lstat(source)
            if found is not None:
                empty = stat.S_ISDIR(found.st_mode) and not _entries(source)
                if not empty:
                    raise MoveRefused(f"both {source} and {target} are there; nothing was changed")
            self._step(f"before rename back {unit['rel']}")
            source.parent.mkdir(parents=True, exist_ok=True)
            os.rename(target, source)
            _sync_dir(source.parent)
            _sync_dir(target.parent)
            self._step(f"after rename back {unit['rel']}")
        self._remove_made()

    def _all_renamed(self) -> bool:
        return all(
            _lstat(self.pairs[u["pair"]].source / u["rel"]) is None
            and _lstat(self.pairs[u["pair"]].target / u["rel"]) is not None
            for u in self._moving
        )

    def _resume_renaming(self) -> None:
        """Every entry moved: go on. Otherwise back, so the old location is whole again."""
        try:
            self._check_mounts()
            forward = self._all_renamed()
            if not forward:
                self._rename_back()
        except (OSError, MoveRefused) as exc:
            self._set(error=str(exc))
            self._save()
            return
        if not forward:
            self._phase(
                "failed",
                error="the move was interrupted; everything is back where it was",
                rolled_back=True,
            )
            return
        self._set(files_done=len(self._files), bytes_done=self._journal["bytes_total"])
        try:
            self._enter_switching()
        except _CancelledError:
            self._give_up("cancelled", None)
            return
        self._do_switch()

    # Copying

    def _make(self, folder: Path) -> None:
        missing = []
        while _lstat(folder) is None:
            missing.append(folder)
            folder = folder.parent
        # What was there when the move began is a disk or a folder of a person's: a disk that
        # was pulled is not made again as a folder on the system's.
        anchors = {p.get(f"{end}_anchor") for p in self._journal["pairs"] for end in ENDS}
        if gone := next((path for path in missing if str(path) in anchors), None):
            raise MoveRefused(f"{gone} is gone: is its disk connected?")
        for path in reversed(missing):
            self._made.add(str(path))
            self._append({"t": "made", "path": str(path)})
            path.mkdir(exist_ok=True)
            _sync_dir(path.parent)

    def _rescan(self) -> None:
        """After an interruption the sources say what there is to move."""
        dirs, files = _scan(self.pairs)
        _check_names(self.pairs, files)
        old = self._files
        self._dirs = {(d["pair"], d["rel"]): d for d in dirs}
        self._files = {}
        for found in files:
            key = (found["pair"], found["rel"])
            before = old.get(key)
            same = before and (before["size"], before["mtime_ns"]) == (
                found["size"],
                found["mtime_ns"],
            )
            self._files[key] = before if same else {**found, "sha256": None}
        for index, relative in sorted(self._claims - set(self._files)):
            # Its source is gone, so this may be the only copy: it stays, and is named.
            target = self.pairs[index].target / relative
            if _lstat(target) is not None:
                self._note("strays", str(target))
        self._set(
            files_total=len(self._files),
            bytes_total=sum(f["size"] for f in self._files.values()),
        )
        self._write_manifest()

    def _copy_all(self, *, again: bool) -> None:
        if again:
            self._rescan()
        with self._lock:
            self._copying_since = time.monotonic()
            self._copied_now = 0
        self._phase("copying", files_done=0, bytes_done=0, damaged=[], metadata_lost=0)
        for pair in self.pairs:
            self._make(pair.target)
        for index, relative in sorted(self._dirs):
            self._make(self.pairs[index].target / relative)
        for key in sorted(self._files):
            self._stop_if_cancelled()
            self._current = key[1]
            entry = self._files[key]
            found = _lstat(self.pairs[key[0]].target / key[1])
            if key in self._claims and entry["sha256"] and _is_file(found):
                # After an interruption the source is read again: size and time can
                # stay the same while the bytes change.
                source = self.pairs[key[0]].source / key[1]
                if found.st_size == entry["size"] and (
                    not again or _hash_from_disk(source) == entry["sha256"]
                ):
                    self._count(entry["size"])
                    continue
            self._copy_one(key)
        self._verify_all()
        self._check_unchanged()
        self._verified_here = True
        for index, relative in {i: (i, r) for i, r in self._files}.values():
            _flush_drive(self.pairs[index].target / relative)

    def _count(self, size: int) -> None:
        with self._lock:
            self._journal["files_done"] += 1
            self._journal["bytes_done"] += size

    def _progress(self, size: int) -> None:
        with self._lock:
            self._journal["bytes_done"] += size
            self._copied_now += size

    def _copy_one(self, key: tuple[int, str]) -> None:
        index, relative = key
        pair, entry = self.pairs[index], self._files[key]
        source, target = pair.source / relative, pair.target / relative
        part = target.with_name(target.name + PART)
        self._step(f"before copy {relative}")
        self._make(target.parent)
        if key not in self._claims:
            for path in (target, part):
                if _lstat(path) is not None:
                    raise MoveRefused(f"{path} is already there and the move did not write it")
            self._claims.add(key)
            self._append({"t": "claim", "pair": index, "rel": relative})
        part.unlink(missing_ok=True)
        try:
            found = os.lstat(source)
            if not stat.S_ISREG(found.st_mode):
                raise MoveRefused(f"{source} is no longer a file")
            digest = _copy_bytes(source, part, self._progress)
            entry["metadata_lost"] = not _copy_metadata(source, part)
            expected = self._expected(pair.source, relative) if self._expected else None
            entry["sha256"] = digest
            entry["damaged"] = bool(expected) and expected != digest
            self._append({"t": "file", **entry})
            os.replace(part, target)
        except Exception:
            with contextlib.suppress(OSError):
                part.unlink(missing_ok=True)
            raise
        _sync_dir(target.parent)
        with self._lock:
            self._journal["files_done"] += 1
        self._step(f"after copy {relative}")

    def _verify_all(self) -> None:
        self._phase("verifying", files_done=0)
        for key in sorted(self._files):
            self._stop_if_cancelled()
            index, relative = key
            self._current = relative
            target = self.pairs[index].target / relative
            self._step(f"before verify {relative}")
            for attempt in range(_COPY_RETRIES + 1):
                if _is_file(_lstat(target)) and (
                    _hash_from_disk(target) == self._files[key]["sha256"]
                ):
                    break
                if attempt == _COPY_RETRIES:
                    raise MoveRefused(f"{target} does not read back as it was written")
                size = self._files[key]["size"]
                with self._lock:
                    self._journal["bytes_done"] -= size
                    self._journal["files_done"] -= 1
                self._copy_one(key)
            if self._files[key].get("damaged"):
                self._note("damaged", str(self.pairs[index].source / relative))
            with self._lock:
                self._journal["files_done"] += 1
                self._journal["metadata_lost"] += bool(self._files[key].get("metadata_lost"))
            self._step(f"after verify {relative}")

    def _check_unchanged(self) -> None:
        """A file written while the move ran would be out of date at the new location."""
        _, files = _scan(self.pairs)
        now = {(f["pair"], f["rel"]): (f["size"], f["mtime_ns"]) for f in files}
        before = {k: (f["size"], f["mtime_ns"]) for k, f in self._files.items()}
        changed = sorted(k for k in now.keys() | before.keys() if now.get(k) != before.get(k))
        if changed:
            index, relative = changed[0]
            raise MoveRefused(
                f"{len(changed)} files changed while they were being moved, first "
                f"{self.pairs[index].source / relative}; resume to take them as they are now"
            )

    # Undoing

    def _undo(self) -> None:
        """Remove what this journal wrote, and put back what it renamed."""
        if self._moving:
            self._check_mounts()
            self._rename_back()
        away = self._away("target")
        self._set(stranded=sorted([i, r] for i, r in self._claims if i in away))
        for key in sorted(self._claims):
            index, relative = key
            pair = self.pairs[index]
            entry = self._files.get(key)
            source = _lstat(pair.source / relative)
            # A source that is gone or no longer what was copied: this may be the good copy.
            backed = (
                entry is not None
                and _is_file(source)
                and (source.st_size, source.st_mtime_ns) == (entry["size"], entry["mtime_ns"])
            )
            target = pair.target / relative
            part = target.with_name(target.name + PART)
            for path in (part, target):
                found = _lstat(path)
                if not _is_file(found):
                    continue
                if path == part and _is_file(source):
                    path.unlink()
                    continue
                # A copy that is no longer what was written may hold work done in it.
                changed = path == target and not (backed and _reads_back(target, entry["sha256"]))
                if not backed or changed or os.path.samestat(source, found):
                    self._note("strays", str(path))
                    continue
                self._step(f"before discard {relative}")
                path.unlink()
                self._step(f"after discard {relative}")
        self._remove_made()

    def _away(self, end: str) -> set[int]:
        """The pairs whose folder at that end is not there, or not on the disk it was."""
        table = mounts.mount_table()
        out = set()
        for index, (pair, saved) in enumerate(zip(self.pairs, self._journal["pairs"], strict=True)):
            folder = getattr(pair, end)
            now = _mount_point(folder, table)
            moved = saved[f"{end}_mount"] not in (None, now) and now is not None
            if moved or not folder.is_dir():
                out.add(index)
        return out

    def _remove_made(self) -> None:
        for path in sorted(self._made, key=len, reverse=True):
            with contextlib.suppress(OSError):
                os.rmdir(path)  # only an empty one goes

    # Switching and removing

    def _resume_switching(self) -> None:
        """Unswitched, the old location was in use meanwhile: the copy may be out of date."""
        if self._journal["mode"] == "copy" and not self._is_switched():
            try:
                self._check_disks()
                self._check_unchanged()
                current = all(
                    _is_file(found := _lstat(self.pairs[i].target / r))
                    and found.st_size == entry["size"]
                    for (i, r), entry in self._files.items()
                )
            except (OSError, MoveRefused):
                current = False
            if not current:
                self._set(phase="verifying")
                self._save()
                self._forward(again=True)
                return
        try:
            self._check_mounts()
            if self._moving and not self._is_switched() and not self._all_renamed():
                raise MoveRefused("not everything is in the new place: is its disk connected?")
        except (OSError, MoveRefused) as exc:
            self._set(error=str(exc))
            self._save()
            return
        self._do_switch()

    def _do_switch(self) -> None:
        try:
            # Again while what goes with the pointer is not all there: it does no harm twice.
            if not self._is_switched() or (self._confirmed and not self._confirmed()):
                self._step("before switch")
                self._switch()
                self._step("after switch")
                if not self._is_switched():
                    raise MoveRefused("the new location was not recorded")
            self._phase("switched", error=None)
        except Exception as exc:  # whether it switched is unknown: resume asks
            self._set(error=str(exc) or type(exc).__name__)
            self._save()
            return
        self._finish()

    def _finish(self) -> None:
        try:
            if not self._is_switched():
                raise MoveRefused("the new location is not the one in use; nothing was removed")
            if self._confirmed is not None and not self._confirmed():
                raise MoveRefused(
                    "a folder of the catalog is not connected, or does not name its new place;"
                    " nothing was removed"
                )
            self._check_mounts()
            for index in sorted({i for i, _ in self._files}):
                target = self.pairs[index].target
                if not target.is_dir():
                    raise MoveRefused(f"{target} is not there; nothing was removed")
            # The switch is on the disk before the first old file goes.
            _flush_drive(self.journal_dir / f"{self.id}.json")
            self._phase("removing", kept=[], left=[])
            if self._journal["mode"] == "copy":
                table = mounts.mount_table()
                self._keeps_ctime = {
                    i
                    for i, p in enumerate(self.pairs)
                    if mounts.match_mount(os.path.realpath(p.source), table)["fs_type"]
                    in _KEEPS_CTIME
                }
                self._apply_folder_modes()
                for key in sorted(self._files):
                    self._remove_one(key)
            self._sweep()
            self._remove_empty()
            self._list_left()
            self._phase("done", message=self._summary())
        except Exception as exc:  # the new location is in use; removal can be tried again
            self._note_leftover(exc)
            self._set(error=str(exc) or type(exc).__name__)
            self._save()

    def _apply_folder_modes(self) -> None:
        for (index, relative), entry in self._dirs.items():
            with contextlib.suppress(OSError):
                os.chmod(self.pairs[index].target / relative, entry["mode"])

    def _touched(self, index: int, found: os.stat_result, entry: dict) -> bool:
        """Whether the file may have been written to though its size and time are as they were:
        only reading it again tells. The time of its last change cannot be set back, where the
        filesystem keeps one."""
        return index not in self._keeps_ctime or found.st_ctime_ns != entry.get("ctime_ns")

    def _remove_one(self, key: tuple[int, str]) -> None:
        index, relative = key
        entry, pair = self._files[key], self.pairs[index]
        source, target = pair.source / relative, pair.target / relative
        self._current = relative
        self._step(f"before remove {relative}")
        found = _lstat(source)
        if found is None:
            return
        new = _lstat(target)
        if entry.get("damaged"):
            why = "it was already damaged"
        elif not _is_file(found) or (found.st_size, found.st_mtime_ns) != (
            entry["size"],
            entry["mtime_ns"],
        ):
            why = "it changed after it was copied"
        elif self._touched(index, found, entry) and _hash_from_disk(source) != entry["sha256"]:
            why = "it changed after it was copied"
        elif not _is_file(new) or new.st_size != entry["size"]:
            why = "the new copy is not as it was written"
        elif os.path.samestat(found, new):
            why = "the old and the new are one file"
        elif not self._verified_here and not _reads_back(target, entry["sha256"]):
            why = "the new copy is damaged"
            self._note("damaged", str(source))
        else:
            source.unlink()
            self._step(f"after remove {relative}")
            return
        self._note("kept", {"path": str(source), "why": why})

    # What was made in the old place since the move began

    def _sweep(self) -> None:
        """Take it across: every file is copied and read back before any is removed, and a file
        the new place already has differently stays where it is. Nothing here is journalled;
        what is left in the old place says what is left to do."""
        self._swept = set()
        if self._late is None:
            return
        taken: list[tuple[Path, Path, str]] = []
        for database, members in self._late_files():
            if _differs(database, members):
                for source, _, _ in members:
                    why = "the new place has a different file of that name"
                    self._note("kept", {"path": str(source), "why": why})
            else:
                taken += members
        self._count_late(taken)

        def last_of_a_project(member: tuple[Path, Path, str]) -> tuple:
            return (member[0].as_posix().endswith(_PROJECT_FILE), str(member[0]))

        # Logs before their database: cut short, the database still says whose they are.
        ordered = sorted(
            taken,
            key=lambda m: (last_of_a_project(m)[0], _database_of(m[2]) == m[2], str(m[0])),
        )
        for source, target, relative in ordered:
            size = os.lstat(source).st_size
            if _lstat(target) is None:
                self._bring(source, target, relative)
            self._count(size)
        for member in ordered:
            self._remove_late(*member)

    def _remove_late(self, source: Path, target: Path, relative: str) -> None:
        if _lstat(source) is None:  # renamed across
            return
        self._current = relative
        self._step(f"before remove {relative}")
        if _same_bytes(source, target):
            # It may have been copied by a run that died before the drive had it.
            _flush_drive(target)
            source.unlink()
            self._step(f"after remove {relative}")
        else:
            self._note("kept", {"path": str(source), "why": "it changed after it was copied"})

    def _count_late(self, taken: list[tuple[Path, Path, str]]) -> None:
        """The late files into the totals, on top of what the manifest held."""
        if not taken:
            return
        files, size = len(self._files), sum(f["size"] for f in self._files.values())
        self._set(
            late_files=len(taken),
            files_total=files + len(taken),
            files_done=files,
            bytes_total=size + sum(os.lstat(source).st_size for source, _, _ in taken),
            bytes_done=size,
        )

    def _renamed(self, source: Path, target: Path) -> bool:
        """Across by rename, where the move itself renamed: no room is needed."""
        if self._journal["mode"] != "rename" or not mounts.same_device(source, target.parent):
            return False
        try:
            os.rename(source, target)
        except OSError as exc:
            if exc.errno != errno.EXDEV:
                raise
            return False
        _sync_dir(target.parent)
        _sync_dir(source.parent)
        return True

    def _late_files(self) -> list[tuple[str, list[tuple[Path, Path, str]]]]:
        """(database or file, [(source, target, path)]) of what is not in the manifest: a
        database and its logs go or stay together."""
        listed = {self.pairs[i].source / r for i, r in self._files}
        groups: dict[tuple[Path, str], list[tuple[Path, Path, str]]] = {}
        seen: set[Path] = set()
        # The listed folders too: once a project's record has gone to the new place, what was
        # made in its old folder is no longer found by looking for projects.
        for pair in [*self.pairs, *_resolve(self._late())]:
            dirs: list[dict] = []
            files: list[dict] = []
            for relative in pair.relpaths or ():
                if _lstat(pair.source / relative) is None:
                    continue
                _walk(pair.source, relative, dirs, files)
                self._swept.update(pair.source / p for p in list(Path(relative).parents)[:-1])
            for folder in dirs:
                self._make(pair.target / folder["rel"])
                self._swept.add(pair.source / folder["rel"])
            for found in files:
                relative = found["rel"]
                if pair.source / relative not in listed | seen:
                    seen.add(pair.source / relative)
                    one = (pair.source / relative, pair.target / relative, relative)
                    groups.setdefault((pair.source, _database_of(relative)), []).append(one)
        return [(database, members) for (_, database), members in groups.items()]

    def _bring(self, source: Path, target: Path, relative: str) -> None:
        self._current = relative
        self._step(f"before copy {relative}")
        part = target.with_name(target.name + PART)
        self._make(target.parent)
        part.unlink(missing_ok=True)
        if self._renamed(source, target):
            self._step(f"after copy {relative}")
            return
        try:
            digest = _copy_bytes(source, part, lambda size: None)
            _copy_metadata(source, part)
            if _hash_from_disk(part) != digest:
                raise MoveRefused(f"{target} does not read back as it was written")
            os.replace(part, target)
        except Exception:
            with contextlib.suppress(OSError):
                part.unlink(missing_ok=True)
            raise
        _sync_dir(target.parent)
        _flush_drive(target)
        self._step(f"after copy {relative}")

    def _remove_empty(self) -> None:
        folders: set[Path] = set()
        for index, relative in [*self._dirs, *self._files]:
            pair = self.pairs[index]
            if (index, relative) in self._dirs:
                folders.add(pair.source / relative)
            folders.update(pair.source / p for p in list(Path(relative).parents)[:-1])
        folders.update(p.source for p in self.pairs if p.relpaths is None)
        folders.update(self._swept)
        for folder in sorted(folders, key=lambda p: len(p.parts), reverse=True):
            self._step(f"before rmdir {folder.name}")
            with contextlib.suppress(OSError):
                os.rmdir(folder)  # only an empty one goes

    def _list_left(self) -> None:
        """What is in the old place now, under what was moved and under what was made there
        meanwhile."""
        late: list[Pair] = []
        with contextlib.suppress(OSError, MoveRefused):
            late = _resolve(self._late()) if self._late else []
        found: dict[str, None] = {}
        for pair in [*self.pairs, *late]:
            for relative in pair.relpaths if pair.relpaths is not None else ("",):
                path = pair.source / relative
                if _lstat(path) is None:
                    continue
                if not path.is_dir():
                    found[str(path)] = None
                    continue
                for folder, _, names in os.walk(path):
                    for name in sorted(names):
                        found[os.path.join(folder, name)] = None
        for path in found:
            self._note("left", path)

    def _summary(self) -> str:
        journal = self._journal
        parts = []
        if damaged := journal["damaged"]:
            named = ", ".join(damaged[:5]) + (", ..." if len(damaged) > 5 else "")
            parts.append(
                f"{len(damaged)} files were damaged, before the move or in the new copy; "
                f"their old copies were kept: {named}"
            )
        kept = {k["path"] for k in journal["kept"]}
        others = len((set(journal["left"]) | kept) - set(journal["damaged"]))
        if others:
            parts.append(f"{others} files are still in the old location")
        if not parts:
            parts.append("everything was moved")
        if journal["metadata_lost"]:
            parts.append(
                f"{journal['metadata_lost']} files were copied without some of their attributes"
            )
        return ". ".join(parts)
