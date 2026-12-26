"""Moving a catalog, or one of its locations, while the Studio runs (ADR-0004, ADR-0006).

`recon.project.moves` copies, reads back, switches and removes; this module says what a move
takes, what refuses it, keeps the catalog still meanwhile and finds interrupted moves at start.
The journal lists the folders there were when the move began. After an interrupted move the old
place is used again, so a resumed move is followed by one for whatever was made there since.
"""

from __future__ import annotations

import contextlib
import errno
import json
import logging
import os
import secrets
import sqlite3
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from recon.project import (
    Project,
    ProjectStore,
    forgotten,
    inventory,
    layout,
    library,
    mounts,
    moves,
)
from recon.project.moves import Move, MoveRefused, Pair, durable_write
from recon.project.store import DamagedProjectError
from recon.safe import UnsafeNameError, safe_name
from recon.service import home, taking
from recon.service.background import Background
from recon.service.browse import NotAPlaceError, Places
from recon.service.home import Catalog, Catalogs

log = logging.getLogger("recon.service")

CATALOG = "catalog"
_SHOWN = 20
# Waited for before a move is refused because a request is still being answered.
DRAIN_WAIT_S = 20.0
# How long an answer waits for an old place to be walked, and when one that has not answered is
# said to be unreachable.
LOOK_WAIT_S = 2.0
UNREACHABLE_S = 15.0
# What a disk or a system puts in an empty folder.
_JUNK = frozenset({"lost+found", "System Volume Information", "$RECYCLE.BIN"})
_SIDECARS = ("-wal", "-shm", "-journal")
_DATABASES = (".sqlite3", ".db")
_PER_PROJECT = {
    "originals": [f"runs/*/{n}" for n in layout.ORIGINAL_FOLDERS]
    + [f".trash/photos/*/*/{n}" for n in layout.ORIGINAL_FOLDERS],
    "results": ["recce/reconstructions"],
    "caches": [f"recce/{n}" for n in layout.CACHE_FOLDERS]
    + [f".trash/photos/*/*/{n}" for n in layout.CACHE_FOLDERS],
}
_AFTER = ("switched", "removing")
_BEFORE = ("planned", "copying", "verifying", "renaming", "failed")
# Hidden entries a disk or a system puts in a folder nobody has used.
_SYSTEM_HIDDEN = frozenset(
    {".DS_Store", ".Spotlight-V100", ".fseventsd", ".Trashes", ".TemporaryItems",
     ".DocumentRevisions-V100"}
)  # fmt: skip


class MoveError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


class Quiet:
    """Which catalogs must not be touched, and the requests still being answered in each."""

    def __init__(self) -> None:
        self._cond = threading.Condition()
        self._blocked: dict[str, tuple[str, str]] = {}  # folder -> (move id, why)
        self._inside: dict[str, list[str]] = {}

    def block(self, folder: Path, move_id: str, why: str = "the catalog is moving") -> None:
        with self._cond:
            self._blocked[str(folder)] = (move_id, why)

    def release(self, folder: Path) -> None:
        with self._cond:
            self._blocked.pop(str(folder), None)

    def blocked(self, folder: Path) -> tuple[str, str] | None:
        with self._cond:
            return self._blocked.get(str(folder))

    def enter(self, folder: Path, template: str) -> tuple[str, str] | None:
        """None and counted in, or what refuses the request."""
        with self._cond:
            held = self._blocked.get(str(folder))
            if held is None:
                self._inside.setdefault(str(folder), []).append(template)
            return held

    def leave(self, folder: Path, template: str) -> None:
        with self._cond:
            found = self._inside.get(str(folder), [])
            if template in found:
                found.remove(template)
            self._cond.notify_all()

    def answering(self, folder: Path) -> list[str]:
        with self._cond:
            return list(self._inside.get(str(folder), []))

    def wait_idle(self, folder: Path, seconds: float) -> bool:
        with self._cond:
            return self._cond.wait_for(lambda: not self._inside.get(str(folder)), seconds)


@dataclass(frozen=True)
class Spec:
    """One move: `old` and `new` are the location's folders (None: inside the projects), or for
    a catalog move its folder before and after."""

    catalog: Catalog
    kind: str
    old: Path | None
    new: Path | None


@dataclass
class Host:
    """What the running Studio knows and does for a move."""

    busy: Callable[[Path], str | None]
    stop: Callable[[Path, str], None]  # closes the catalog's projects
    reopen: Callable[[str], None]
    working: Callable[[Path], str | None]  # a thread at work in the catalog's files
    close: Callable[[Path], None]  # closes the previews alone: uploads go on
    # One take-in's photographs, listed in their runs.
    adopt: Callable[[], taking.Photographs]


def _is_there(path: Path) -> bool:
    """Whether something is at the path. Unlike `Path.exists` and `glob`, a folder that cannot
    be read raises: what is in it must not look like nothing to move."""
    try:
        os.lstat(path)
    except (FileNotFoundError, NotADirectoryError):
        return False
    return True


def _names(folder: Path) -> list[str]:
    try:
        with os.scandir(folder) as found:
            return sorted(e.name for e in found)
    except (FileNotFoundError, NotADirectoryError):
        return []


def _match(root: Path, pattern: str) -> list[Path]:
    found = [root]
    for part in pattern.split("/"):
        if part == "*":
            found = [folder / name for folder in found for name in _names(folder)]
        else:
            found = [folder / part for folder in found if _is_there(folder / part)]
    return found


def _is_project(folder: Path) -> bool:
    record = folder / "recce" / "project.json"
    return folder.is_dir() and _is_there(record) and home.is_project(folder)


def _nearest(path: Path) -> Path:
    while not path.exists() and path != path.parent:
        path = path.parent
    return path


def _inside(child: Path, parent: Path) -> bool:
    child, parent = Path(os.path.realpath(child)), Path(os.path.realpath(parent))
    return any(home.same_folder(p, parent) for p in (child, *child.parents))


def _own_entries(folder: Path) -> tuple[list[Path], list[Path]]:
    """(what is Recce's in a catalog folder, what is not)."""
    own, foreign = [], []
    for entry in sorted(folder.iterdir()):
        if entry.name == ".DS_Store":
            continue
        ours = _is_project(entry) or home._deletable(entry) or entry.name in home._KEPT
        (own if ours else foreign).append(entry)
    return own, foreign


def project_folders(catalog: Path) -> list[Path]:
    """The catalog's projects, those in its trash included."""
    out = []
    for parent in (catalog, catalog / ".trash"):
        out += [
            parent / name
            for name in _names(parent)
            if not name.startswith(".") and _is_project(parent / name)
        ]
    return out


def _project_id(folder: Path, catalog: Path, seen: set[str], renumber: bool) -> str | None:
    """The id the project's files are kept under in a location. A trashed project that shares
    a live one's id gets its own, so that their files cannot meet there."""
    path = folder / "recce" / "project.json"
    try:
        meta = json.loads(path.read_bytes())
        found = safe_name(meta["id"], what="the project's id")
    except (ValueError, KeyError, TypeError) as exc:
        why = f"the record of {folder.name} is damaged: repair or delete that project first"
        raise MoveError(409, why) from exc
    if found in seen:
        if folder.parent == catalog:
            raise MoveError(409, f"two projects have the same id: {folder.name} is one of them")
        found = f"prj-{secrets.token_hex(6)}"
        if renumber:
            durable_write(path, json.dumps(meta | {"id": found}, indent=2).encode())
    seen.add(found)
    return found


def _free(source: Path, target: Path, relative: str) -> list[str]:
    """`relative`, or what is in it where the target already has that folder: an empty folder
    left there must not refuse the move, and a file must."""
    here, there = source / relative, target / relative
    if here.is_dir() and there.is_dir() and not here.is_symlink() and not there.is_symlink():
        return [
            found
            for entry in sorted(os.listdir(here))
            for found in _free(source, target, f"{relative}/{entry}")
        ]
    return [relative]


def _location_roots(spec: Spec, uid: str, renumber: bool) -> list[tuple[Path, Path, list[str]]]:
    """(source folder, target folder, what of the source is the kind's) for a location move."""
    catalog, kind = spec.catalog.path, spec.kind
    out = []

    def add(source: Path, target: Path, found: list[str]) -> None:
        free = [f for r in found for f in _free(source, target, r)]
        if free and source != target:
            out.append((source, target, free))

    seen: set[str] = set()
    for folder in project_folders(catalog):
        pid = _project_id(folder, catalog, seen, renumber)
        source = spec.old / uid / pid if spec.old else folder
        target = spec.new / uid / pid if spec.new else folder
        found = [
            p.relative_to(source).as_posix()
            for pattern in _PER_PROJECT[kind]
            for p in _match(source, pattern)
        ]
        add(source, target, found)
    if kind == "caches":
        source = spec.old / uid if spec.old else catalog
        target = spec.new / uid if spec.new else catalog
        for shared in (".uploads", ".exports"):
            if _is_there(source / shared):
                stay = ("finished", "tmp", "studio.lock")
                names = [n for n in _names(source / shared) if n not in stay]
                add(source / shared, target / shared, names)
    return out


def pairs_of(spec: Spec, uid: str, renumber: bool = False) -> list[Pair]:
    if spec.kind == CATALOG:
        own, _ = _own_entries(spec.old)
        return [Pair(spec.old, spec.new, tuple(e.name for e in own))]
    found = [Pair(s, t, tuple(r)) for s, t, r in _location_roots(spec, uid, renumber)]
    if found:
        return found
    # Nothing to copy: the pointer still switches, through the same journal.
    source = spec.old / uid if spec.old else spec.catalog.path
    target = spec.new / uid if spec.new else spec.catalog.path
    return [Pair(source, target, ())]


def _stays(spec: Spec, uid: str) -> list[dict]:
    """What a move leaves in the old place, known before it starts."""
    if spec.kind == CATALOG:
        _, foreign = _own_entries(spec.old)
        return [{"path": str(p), "why": "not Recce's: it stays"} for p in foreign]
    if spec.old is None or not (spec.old / uid).is_dir():
        return []
    ids = set()
    for folder in project_folders(spec.catalog.path):
        with contextlib.suppress(OSError, ValueError, KeyError):
            ids.add(json.loads((folder / "recce" / "project.json").read_bytes())["id"])
    return [
        {"path": str(p), "why": "no project of this catalog has these files"}
        for p in sorted((spec.old / uid).iterdir())
        if p.is_dir() and not p.name.startswith(".") and p.name not in ids
    ]


def _late(spec: Spec) -> list[Pair]:
    """Everything of the kind that is in the old place now."""
    if spec.kind == CATALOG:
        if not _is_there(spec.old):
            return []
        own, _ = _own_entries(spec.old)
        return [Pair(spec.old, spec.new, tuple(e.name for e in own))]
    uid = layout.read_config(spec.catalog.path).uid
    if uid is None:
        raise MoveRefused(f"the catalog's folder is not there: {spec.catalog.path}")
    return [
        Pair(source, target, tuple(found))
        for source, target, found in _location_roots(spec, uid, renumber=True)
    ]


def _expected_hashes(catalog: Path) -> dict[str, str]:
    """The inventory's recorded hash of each stored original, by where the file is."""
    out: dict[str, str] = {}
    for folder in project_folders(catalog):
        try:
            project = Project(folder)
            rows = [
                (p["run"], relative, sha)
                for p in project.photos()
                for _, relative, sha in inventory.photo_files(p)
            ]
            rows += [(v["run"], v["file"], v["sha256"]) for v in inventory.video_files(project)]
            for run, relative, sha in rows:
                if sha:
                    out[str(project.layout.where(f"runs/{run}/{relative}"))] = sha
        except (OSError, ValueError, KeyError, sqlite3.Error, DamagedProjectError):
            log.warning("no recorded hashes of %s for the move", folder, exc_info=True)
    return out


def _checkpoint_databases(catalog: Path, roots: list[Path]) -> None:
    """Every write-ahead log into its database before the files are listed."""
    found = {folder / "recce" / "catalog.sqlite3" for folder in project_folders(catalog)}
    # Nothing is written into a catalog that does not open: it moves as it is, its log beside it.
    damaged = {
        fault.path / "recce" / "catalog.sqlite3"
        for root in (catalog, catalog / ".trash")
        for fault in ProjectStore(root, create=False).survey()[1]
    }
    for root in roots:
        for where, _, names in os.walk(root):
            found.update(Path(where) / n for n in names if n.endswith(_DATABASES))
    for path in sorted(found - damaged):
        if not path.is_file():
            continue
        try:
            with closing(sqlite3.connect(path, timeout=5)) as conn:
                busy = conn.execute("pragma wal_checkpoint(truncate)").fetchone()
        except sqlite3.DatabaseError as exc:
            if "not a database" in str(exc):
                continue
            raise MoveError(409, f"{path} cannot be closed for the move: {exc}") from exc
        if busy and busy[0]:
            raise MoveError(409, f"{path} is still in use")


def _drop_stale_sidecars(journal: dict) -> None:
    """A log copied before an interruption must not be replayed into a newer database."""
    for pair in journal["pairs"]:
        source, target = Path(pair["source"]), Path(pair["target"])
        if not target.is_dir() or not source.is_dir():
            continue
        for where, _, names in os.walk(target):
            for name in names:
                suffix = next((s for s in _SIDECARS if name.endswith(s)), None)
                if suffix is None:
                    continue
                relative = (Path(where) / name).relative_to(target)
                database = relative.with_name(name.removesuffix(suffix))
                if (
                    database.name.endswith(_DATABASES)
                    and (source / database).is_file()
                    and not (source / relative).exists()
                ):
                    (target / relative).unlink()


def _markers_point_at(catalog: Path) -> bool:
    config = layout.read_config(catalog)
    return all(
        layout._owner(config.uid, location) == catalog.resolve()
        for location in set(config.locations.values())
    )


def _write_markers(at: Path, catalog: Path, *, every: bool = True) -> None:
    """A confirmed move gives the catalog's locations its new path (ADR-0006). `layout.adopt`
    cannot: the old folder still holds catalog.json until the removal."""
    config = layout.read_config(at)
    locations = sorted(set(config.locations.values()))
    away = [at for at in locations if layout._owner(config.uid, at) is None]
    if away and every:
        raise MoveRefused(f"the folder {away[0]} is not connected: no marker was changed")
    for location in [at for at in locations if at not in away]:
        durable_write(
            location / config.uid / layout.MARKER, layout._marker_bytes(config.uid, catalog)
        )


def _remove_if_empty(folder: Path) -> None:
    with contextlib.suppress(OSError):
        if [e.name for e in folder.iterdir()] == [".DS_Store"]:
            (folder / ".DS_Store").unlink()
        folder.rmdir()


def _moved_off(journal: dict) -> set[Path]:
    """The ends of a move that are no longer on the disk it started on."""
    table = mounts.mount_table()
    out = set()
    for pair in journal["pairs"]:
        for end in ("source", "target"):
            saved = pair[f"{end}_mount"]
            here = mounts.match_mount(os.path.realpath(_nearest(Path(pair[end]))), table)
            if saved is not None and here["mount_point"] not in (None, saved):
                out.add(Path(pair[end]))
    return out


_PROJECT_RECORD = "recce/project.json"
# Never taken in: a database or its log beside a live one corrupts it, and a record of one
# place says nothing true of another.
_NOT_TAKEN = (*_DATABASES, *_SIDECARS, moves.PART)


def _takeable(path: Path) -> bool:
    return not path.name.endswith(_NOT_TAKEN) and path.name not in (
        "project.json",
        "catalog.json",
        "batch.json",
    )


def _files_in(root: Path) -> Iterator[tuple[str, Path]]:
    """(path under `root`, path) of every file in it, `root` itself when it is one."""
    if root.is_file():
        yield "", root
        return
    for where, _, names in os.walk(root):
        for name in sorted(names):
            path = Path(where) / name
            locks = ("studio.lock", "capture.lock")
            if name not in (*locks, ".DS_Store", layout.MARKER) and not path.is_symlink():
                yield path.relative_to(root).as_posix(), path


@dataclass(frozen=True)
class _Look:
    """What one closed move's places hold, as last looked at."""

    removable: list[tuple[str, int]]  # (path, bytes)
    stayed: list[tuple[str, int, bool]]  # (path, bytes, may be taken in)
    arrived: set[str]  # those of `stayed` found in an old place
    cause: str  # of the removable ones


def _lines(item: dict, look: _Look, theirs: set[str]) -> Iterator[dict]:
    """The list's lines of one move, without the files in `theirs`."""
    if look.removable:
        yield item | {
            "cause": look.cause,
            "removable": True,
            "files": len(look.removable),
            "bytes": sum(size for _, size in look.removable),
            "paths": [p for p, _ in look.removable[:_SHOWN]],
        }
    if stayed := [f for f in look.stayed if f[0] not in theirs]:
        yield item | {
            "cause": "kept",
            "removable": False,
            "files": len(stayed),
            "bytes": sum(size for _, size, _ in stayed),
            "paths": [p for p, _, _ in stayed[:_SHOWN]],
            "takeable": sum(may for _, _, may in stayed),
        }


def _leaves(path: Path, place: Path) -> bool:
    """Whether the path is a link, or lies outside `place` once links are followed."""
    return path.is_symlink() or not Path(os.path.realpath(path)).is_relative_to(
        os.path.realpath(place)
    )


def _spare(journal: dict) -> str:
    """Where a closed move's spare copies are: "abandoned" in the old place, else in the new one,
    as after a discard."""
    unswitched = (journal.get("abandoned") or {}).get("unswitched")
    return "abandoned" if journal["phase"] == "abandoned" and not unswitched else "cancelled"


class Moves:
    def __init__(
        self,
        catalogs: Catalogs,
        places: Places,
        quiet: Quiet,
        projects_dir: Path | None = None,
        checkpoint: Callable[[str, str], None] | None = None,
    ) -> None:
        self.catalogs, self.places, self.quiet = catalogs, places, quiet
        self.journals = catalogs.home / "moves"
        self.projects_dir = projects_dir.expanduser().absolute() if projects_dir else None
        self.checkpoint = checkpoint
        self.host: Host | None = None
        self.looks = Background("old-place")
        # Held while a move is prepared: one starts at a time.
        self._lock = threading.Lock()
        self._running: dict[str, Move] = {}
        self._threads: dict[str, threading.Thread] = {}
        self._beside: list[threading.Thread] = []
        self._of: dict[str, str] = {}  # running move id -> catalog id
        self._preparing: set[str] = set()  # catalogs a move is being made ready for
        self._returning: set[str] = set()  # catalogs files are being brought back into

    # What a person asks

    def target(self, root: str, rel: str, new_folder: str | None) -> Path:
        try:
            folder = self.places.resolve(root, rel)[1]
        except NotAPlaceError as exc:
            raise MoveError(422, str(exc)) from exc
        if not folder.is_dir():
            raise MoveError(422, f"that folder is not there: {folder}")
        if new_folder is None:
            return folder
        name = new_folder.strip()
        try:
            safe_name(name, what="the folder's name")
        except UnsafeNameError as exc:
            raise MoveError(422, str(exc)) from exc
        if name.startswith("."):
            raise MoveError(422, "a folder's name cannot begin with a dot")
        folder = folder / name
        if folder.is_symlink() or (folder.exists() and not folder.is_dir()):
            raise MoveError(422, f"{folder} is not a folder")
        return folder

    def spec(self, catalog_id: str, kind: str, to: Path | None) -> Spec:
        catalog = self.catalogs.get(catalog_id)
        if kind == CATALOG:
            return Spec(catalog, kind, catalog.path, to)
        if kind not in layout.KINDS:
            raise MoveError(422, "a location is originals, results or caches")
        return Spec(catalog, kind, layout.read_config(catalog.path).locations.get(kind), to)

    def _refusal(self, spec: Spec) -> str | None:
        """Why the two ends of a move will not do."""
        catalog, kind = spec.catalog.path, spec.kind
        if not catalog.is_dir():
            return f"the catalog's folder is not there: {catalog}"
        config = layout.read_config(catalog)
        if spec.new == spec.old:
            return "it is there already"
        for tree in layout.trees(catalog):
            moved = kind == CATALOG or kind in tree.kinds
            if moved and tree.state != "ok":
                why = {
                    "missing": f"its disk is not connected: {tree.path.parent}",
                    "copy": "this catalog is a copy, and only reads that folder",
                    "moved": f"confirm first that this is the catalog that was at {tree.owner}",
                }
                return why[tree.state]
        return None if spec.new is None else self._overlap(spec, config)

    def _overlap(self, spec: Spec, config: layout.Config) -> str | None:
        catalog, new = spec.catalog.path, spec.new
        if _inside(new, catalog):
            return f"{new} is inside the catalog's folder"
        if _inside(catalog, new):
            return f"{new} holds the catalog's folder"
        trees = [t.path for t in layout.trees(catalog)]
        if any(_inside(new, t) for t in trees):
            return f"{new} is inside one of the catalog's own locations"
        if _inside(new, self.catalogs.home) or _inside(self.catalogs.home, new):
            return f"{new} is, holds or is inside the Studio's home"
        for other in self.catalogs.all():
            if other.id == spec.catalog.id:
                continue
            if _inside(new, other.path) or _inside(other.path, new):
                return f"{new} holds or is inside the catalog {other.name}"
            try:
                theirs = layout.read_config(other.path).locations.values()
            except layout.LocationError:
                continue
            if any(_inside(new, at) or _inside(at, new) for at in theirs):
                return f"{new} holds or is inside a folder of the catalog {other.name}"
        return self._unfit(spec, config.uid)

    def _unfit(self, spec: Spec, uid: str | None) -> str | None:
        new = spec.new
        if new.is_dir():
            found = [e for e in os.listdir(new) if e not in _JUNK | _SYSTEM_HIDDEN]
            names = [e for e in found if not e.startswith(".")]
            # A catalog's own hidden folders (its trash, its uploads) are not an empty folder.
            if spec.kind == CATALOG and found:
                return f"{new} is not empty"
            if spec.kind != CATALOG and any(n != uid for n in names):
                return f"{new} is not empty: choose an empty folder, or make a new one"
            if any(str(new) == e["path"] for e in forgotten.waiting(spec.catalog.path)):
                return (
                    f"{new} holds files from before it was forgotten: bring them back or leave"
                    " them first"
                )
            if uid and (new / uid).exists():
                owner = layout._owner(uid, new)
                if owner is not None and not home.same_folder(owner, spec.catalog.path):
                    return f"{new} belongs to a catalog at {owner}"
        here = _nearest(new)
        if not os.access(here, os.W_OK | os.X_OK):
            return f"the Studio may not write in {here}"
        if layout.local_required(spec.kind) and mounts.mount_of(here)["local"] is False:
            return (
                f"{new} is on a network share: the "
                + ("catalog's databases" if spec.kind == CATALOG else "results")
                + " must stay on a local disk"
            )
        return None

    def _busy(self, spec: Spec) -> str | None:
        if any(t.is_alive() for t in self._threads.values()):
            return "another move is running"
        if self.open_of(spec.catalog.id):
            return "a move of this catalog was interrupted: resume or discard it first"
        if spec.catalog.id in self._returning:
            return "files are being brought back into this catalog"
        return self.host.busy(spec.catalog.path)

    def check(self, spec: Spec) -> dict:
        answer = {
            "mode": None,
            "bytes": 0,
            "files": 0,
            "free_bytes": None,
            "refused": self._refusal(spec),
            "note": None,
            "leftover": None,
        }
        if answer["refused"] is None:
            config = layout.read_config(spec.catalog.path)
            try:
                pairs = pairs_of(spec, config.uid or "new")
            except OSError as exc:
                return answer | {"refused": f"cannot read {exc.filename}: {exc.strerror}"}
            found = moves.plan(pairs, self.journals)
            answer |= {k: found[k] for k in ("mode", "bytes", "files", "free_bytes")}
            answer["leftover"] = found.get("leftover")
            answer["refused"] = found["refusal"] or self._busy(spec)
            if spec.new is not None and layout.local_required(spec.kind):
                if mounts.mount_of(_nearest(spec.new))["local"] is None:
                    answer["note"] = (
                        "The Studio cannot tell whether that disk is in this computer."
                        " Databases on a network share get damaged."
                    )
        return answer

    def start(self, spec: Spec) -> dict:
        with self._lock, self._readying(spec.catalog.id):
            self.catalogs.get(spec.catalog.id)  # removed meanwhile: 404
            if why := self._refusal(spec):
                raise MoveError(422, why)
            if why := self._busy(spec):
                raise MoveError(409, why)
            folder = spec.catalog.path
            self._still([folder], "starting", folder)
            try:
                move = self._create(spec)
            except BaseException:
                self.quiet.release(folder)
                raise
            for held in self._folders(move.status()["subject"]):
                self.quiet.block(held, move.id)
            self._go(move, move.run)
        return self.get(move.id)

    @contextlib.contextmanager
    def _readying(self, catalog_id: str) -> Iterator[None]:
        self._preparing.add(catalog_id)
        try:
            yield
        finally:
            self._preparing.discard(catalog_id)

    def _live(self, subject: dict) -> Path:
        if subject["kind"] == CATALOG:
            return self.catalogs.get(subject["catalog"]).path
        return Path(subject["catalog_path"])

    @staticmethod
    def _folders(subject: dict) -> list[Path]:
        """The catalog's folders a move holds still: a moved catalog has two."""
        folders = [Path(subject["catalog_path"])]
        if subject["kind"] == CATALOG:
            folders.append(Path(subject["new"]))
        return folders

    def _still(self, folders: list[Path], move_id: str, live: Path) -> None:
        """No request in the catalog, nothing running, its projects closed. Only `live`, the
        folder in use, is looked into: opening a half-copied project would write to it."""
        for folder in folders:
            self.quiet.block(folder, move_id)
        try:
            for folder in folders:
                if not self.quiet.wait_idle(folder, DRAIN_WAIT_S):
                    why = "a request is still being answered in this catalog: try again"
                    raise MoveError(409, why)
                if folder == live and folder.is_dir() and (why := self.host.busy(folder)):
                    raise MoveError(409, why)
            for folder in folders:
                self.host.stop(folder, move_id)
        except BaseException:
            for folder in folders:
                self.quiet.release(folder)
            raise

    def _create(self, spec: Spec) -> Move:
        catalog = spec.catalog.path
        uid = layout.configure(catalog, {}).uid
        if spec.kind in (CATALOG, "originals"):
            for folder in project_folders(catalog):
                with contextlib.suppress(DamagedProjectError):  # its files move as they are
                    library.gather_set_aside(Project(folder))
        roots = [p.source for p in pairs_of(spec, uid)] if spec.kind != CATALOG else [catalog]
        _checkpoint_databases(catalog, roots)
        pairs = pairs_of(spec, uid, renumber=True)
        where = "inside each project"
        subject = {
            "catalog": spec.catalog.id,
            "kind": spec.kind,
            "catalog_path": str(catalog),
            "uid": uid,
            "old": None if spec.old is None else str(spec.old),
            "new": None if spec.new is None else str(spec.new),
            "source": str(spec.old or where),
            "target": str(spec.new or where),
            "stays": _stays(spec, uid),
            "note": self._flag_note(spec),
        }
        try:
            return Move.create(
                pairs, self.journals, kind=spec.kind, subject=subject, **self._callbacks(subject)
            )
        except MoveRefused as exc:
            raise MoveError(507 if "not enough room" in str(exc) else 409, str(exc)) from exc

    def _flag_note(self, spec: Spec) -> str | None:
        if spec.kind != CATALOG or self.projects_dir is None:
            return None
        if not home.same_folder(self.projects_dir, spec.old):
            return None
        return (
            "The service's start command still names the old folder: change it to"
            f" --projects-dir {spec.new}"
        )

    def _callbacks(self, subject: dict, hashed: bool = True) -> dict:
        catalog = Path(subject["catalog_path"])
        kind, catalog_id = subject["kind"], subject["catalog"]
        old = None if subject["old"] is None else Path(subject["old"])
        new = None if subject["new"] is None else Path(subject["new"])

        def switch_catalog() -> None:
            # An absent catalog.json reads as "no locations": nothing would be marked.
            if not (new / layout.CONFIG).is_file():
                raise MoveRefused(f"the catalog's new folder is not there: {new}")
            _write_markers(new, new)
            self.catalogs.relocate(catalog_id, old, new)

        def catalog_switched() -> bool:
            # The pointer alone: from here the new folder is in use, whatever else is away.
            return self.catalogs.get(catalog_id).path == new

        def catalog_confirmed() -> bool:
            return _markers_point_at(new)

        def pointer() -> layout.Config:
            # With the catalog's folder away every location reads as the default, and a move
            # back into the projects would read as done.
            if not (catalog / layout.CONFIG).is_file():
                raise MoveRefused(f"the catalog's folder is not there: {catalog}")
            return layout.read_config(catalog)

        def switch_location() -> None:
            pointer()
            layout.configure(catalog, {kind: new})

        def location_switched() -> bool:
            return pointer().locations.get(kind) == new

        def location_confirmed() -> bool:
            config = pointer()
            return new is None or layout._owner(config.uid, new) == catalog.resolve()

        # Read before the files are listed: opening a project's database can write to it.
        hashes = _expected_hashes(catalog) if hashed and catalog.is_dir() else {}
        whole = kind == CATALOG
        return {
            "switch": switch_catalog if whole else switch_location,
            "is_switched": catalog_switched if whole else location_switched,
            "confirmed": catalog_confirmed if whole else location_confirmed,
            "late": lambda: _late(self._spec_of(subject)),
            "expected_sha256": lambda source, relative: hashes.get(str(source / relative)),
            "checkpoint": self.checkpoint,
        }

    def _go(self, move: Move, work: Callable[[], dict]) -> None:
        subject = move.status()["subject"]
        first = move.id
        self._running[first] = move
        self._of[first] = subject["catalog"]
        thread = threading.Thread(
            target=self._work, args=(move, work), name=f"move-{first[:8]}", daemon=True
        )
        self._threads[first] = thread
        thread.start()

    def _work(self, move: Move, work: Callable[[], dict]) -> None:
        subject = move.status()["subject"]
        try:
            self._run_through(move, work)
        except Exception:
            log.exception("the move %s failed", move.id)
        finally:
            half = self._half(move.status())
            for folder in self._folders(subject):
                if half:
                    why = "a move was interrupted: resume or discard it"
                    self.quiet.block(folder, move.id, why)
                else:
                    self.quiet.release(folder)
            # Said to run until the Studio is ready for the next press.
            try:
                self.host.reopen(subject["catalog"])
            finally:
                self._running.pop(move.id, None)

    @staticmethod
    def _half(status: dict) -> bool:
        """Files renamed away and the pointer not switched: the old place is not whole."""
        return status["mode"] == "rename" and status["phase"] in ("renaming", "switching")

    def _run_through(self, move: Move, work: Callable[[], dict]) -> None:
        status = work()
        if status["phase"] == "done":
            self._tidy(status["subject"])

    def _spec_of(self, subject: dict) -> Spec:
        catalog = self.catalogs.get(subject["catalog"])
        old = None if subject["old"] is None else Path(subject["old"])
        new = None if subject["new"] is None else Path(subject["new"])
        if subject["kind"] != CATALOG:
            catalog = Catalog(catalog.id, catalog.name, Path(subject["catalog_path"]))
        return Spec(catalog, subject["kind"], old, new)

    def _tidy(self, subject: dict) -> None:
        """The empty folders a finished move leaves; nothing with a file in it goes."""
        if subject["old"] is None:
            return
        old = Path(subject["old"])
        if subject["kind"] == CATALOG:
            _remove_if_empty(old)
            return
        catalog = Path(subject["catalog_path"])
        config = layout.read_config(catalog)
        if config.uid is None or old in config.locations.values():
            return
        tree = old / config.uid
        if layout._owner(config.uid, old) != catalog.resolve():
            return
        for where, _, _ in sorted(os.walk(tree), key=lambda w: len(w[0]), reverse=True):
            if Path(where) != tree:
                _remove_if_empty(Path(where))
        with contextlib.suppress(OSError):
            if set(os.listdir(tree)) <= {layout.MARKER, ".DS_Store"}:
                for name in os.listdir(tree):
                    (tree / name).unlink()
                tree.rmdir()

    # Journals

    def _journal(self, move_id: str) -> dict:
        try:
            safe_name(move_id, what="the move's id")
            return json.loads((self.journals / f"{move_id}.json").read_bytes())
        except (OSError, ValueError) as exc:
            raise MoveError(404, "no such move") from exc

    def get(self, move_id: str) -> dict:
        move = self._running.get(move_id)
        status = move.status() if move else self._journal(move_id)
        return self._full(move_id, status, running=move is not None)

    def _full(self, move_id: str, status: dict, running: bool) -> dict:
        """`_said`, with what only a move that stands still has to say."""
        switched = status["phase"] in _AFTER
        missing: list[str] = []
        actions = ["cancel"] if running and status["phase"] in _BEFORE else []
        over = status["phase"] in ("done", "cancelled", "abandoned") or (
            status["phase"] == "failed" and status["rolled_back"]
        )
        if not running and not over:
            try:
                missing = [str(shown) for shown, _ in self._missing(status)]
                switched = switched or self._switched(status["subject"])
                actions = self._actions(status, switched, missing)
            except (
                MoveError,
                MoveRefused,
                home.CatalogError,
                layout.LocationError,
                OSError,
            ):
                log.warning("cannot look at what the move %s stands on", move_id, exc_info=True)
        return self._said(move_id, status, running) | {
            "actions": actions,
            "switched": switched,
            "missing": missing,
            "leftover": status.get("leftover"),
            "late_files": status.get("late_files", 0),
            "abandoned": status.get("abandoned"),
        }

    @staticmethod
    def _said(move_id: str, status: dict, running: bool) -> dict:
        subject = status["subject"]
        left = status.get("seconds_left")
        message = status["message"]
        if message and subject.get("note"):
            message = f"{message}. {subject['note']}"
        keys = ("mode", "phase", "bytes_done", "bytes_total", "files_done", "files_total")
        return {
            "id": move_id,
            "catalog": subject["catalog"],
            "kind": status["kind"],
            "source": subject["source"],
            "target": subject["target"],
            **{k: status[k] for k in keys},
            "current": status.get("current"),
            "seconds_left": None if left is None else round(left),
            "error": status["error"],
            "message": message,
            "damaged": status["damaged"],
            "kept": [*status["kept"], *subject.get("stays", [])],
            "running": running,
            "rolled_back": status["rolled_back"],
        }

    def _actions(self, journal: dict, switched: bool, missing: list[str]) -> list[str]:
        """What would be accepted now of a move that stands still."""
        # Its own thread, winding down, does not stand in its way.
        others = any(
            t.is_alive() for move_id, t in list(self._threads.items()) if move_id != journal["id"]
        )
        out = [] if others else ["resume"]
        if not switched and self._discard_refusal(journal) is None:
            return [*out, "discard"]
        return out + (["abandon"] if missing else [])

    def _discard_refusal(self, journal: dict) -> str | None:
        subject = journal["subject"]
        move = Move.open(self.journals, journal["id"], **self._callbacks(subject, hashed=False))
        return move.discard_refusal(gone_ok=self._old_place_there(subject))

    def half_done(self, catalog_id: str) -> bool:
        """Whether a move of the catalog left files renamed away from where it looks."""
        return any(
            journal["subject"]["catalog"] == catalog_id and self._half(journal)
            for journal in moves.open_moves(self.journals)
        )

    def forget(self, catalog_id: str) -> None:
        """For a catalog that left the list with its folder gone. A half-renamed move stays
        open, for `adopt_moves` when the folder is added again; the others are closed, with
        nothing of theirs offered as spare."""
        with self._lock:
            for journal in moves.open_moves(self.journals):
                if journal["subject"]["catalog"] != catalog_id:
                    continue
                if not self._half(journal):
                    callbacks = self._callbacks(journal["subject"], hashed=False)
                    Move.open(self.journals, journal["id"], **callbacks).forget()
                for folder in self._folders(journal["subject"]):
                    self.quiet.release(folder)

    def adopt_moves(self) -> None:
        """Gives the open moves of catalogs no longer listed to the same catalog, listed again
        under a new id: known by its uid, or by its folder."""
        with self._lock:
            listed = self.catalogs.all()
            ids = {c.id for c in listed}
            for journal in self._all_journals():
                subject = journal["subject"]
                if subject["catalog"] in ids:
                    continue
                for catalog in listed:
                    path = str(catalog.path)
                    # A folder that catalog was moved away from is another catalog now.
                    if any(
                        later["subject"].get("catalog") == subject["catalog"]
                        and later["subject"].get("catalog_path") == path
                        and (later["subject"].get("kind"), later["phase"]) == (CATALOG, "done")
                        for later in self._all_journals()
                    ):
                        continue
                    ends = {subject["catalog_path"]}
                    if subject["kind"] == CATALOG:
                        ends.add(subject["new"])
                    same = path in ends
                    if not same and subject.get("uid") and subject["kind"] != CATALOG:
                        same = layout._uid_at(catalog.path) == subject["uid"]
                    if not same:
                        continue
                    moved = {"catalog": catalog.id}
                    if subject["kind"] != CATALOG:
                        moved["catalog_path"] = path
                    callbacks = self._callbacks(subject | moved, hashed=False)
                    Move.open(self.journals, journal["id"], **callbacks).rebind(moved)
                    break

    def open_of(self, catalog_id: str) -> dict | None:
        """The catalog's running or unfinished move."""
        for move_id, move in list(self._running.items()):
            if self._of.get(move_id) == catalog_id:
                return self._full(move_id, move.status(), running=True)
        for journal in moves.open_moves(self.journals):
            if journal.get("subject", {}).get("catalog") == catalog_id:
                return self._full(journal["id"], journal, running=False)
        return None

    def open_folders(self) -> list[Path]:
        """What moves of listed catalogs use; one waiting for its catalog holds no folder."""
        listed = {c.id for c in self.catalogs.all()}
        return [
            Path(pair[end])
            for journal in moves.open_moves(self.journals)
            if journal.get("subject", {}).get("catalog") in listed
            for pair in journal["pairs"]
            for end in ("source", "target")
        ]

    def running(self, *catalog_ids: str) -> bool:
        """Whether a move of one of them runs or is being made ready."""
        held = [*self._preparing, *self._returning]
        return any(c in catalog_ids for c in held) or any(
            self._of.get(move_id) in catalog_ids for move_id in list(self._running)
        )

    def unfinished_in(self, folder: Path) -> tuple[str, str] | None:
        """(id, sentence) of the move of this catalog that is not over and not running."""
        for journal in moves.open_moves(self.journals):
            subject = journal.get("subject", {})
            ends = {subject.get("catalog_path")}
            if subject.get("kind") == CATALOG:
                ends.add(subject.get("new"))
            if str(folder) in ends and journal["id"] not in self._running:
                what = "the catalog" if journal["kind"] == CATALOG else f"the {journal['kind']}"
                return journal["id"], (
                    f"the move of {what} to {subject['target']} is not over: resume or discard"
                    " it in Settings first"
                )
        return None

    def _unfinished(self, move_id: str) -> dict:
        journal = self._journal(move_id)
        if move_id not in {j["id"] for j in moves.open_moves(self.journals)}:
            raise MoveError(409, "this move is over")
        return journal

    def cancel(self, move_id: str) -> dict:
        move = self._running.get(move_id)
        if move is None:
            self._journal(move_id)
            raise MoveError(409, "this move is not running: discard it instead")
        if not move.cancel():
            raise MoveError(409, "too late to cancel: the new place is being switched to")
        return self.get(move_id)

    def resume(self, move_id: str) -> dict:
        with self._lock:
            if move_id not in self._running and (own := self._threads.get(move_id)):
                own.join(5)
            if any(t.is_alive() for t in self._threads.values()):
                raise MoveError(409, "a move is running")
            journal = self._unfinished(move_id)
            subject = journal["subject"]
            folder = Path(subject["catalog_path"])
            was = self.quiet.blocked(folder)
            folders = self._folders(subject)
            try:
                self._still(folders, move_id, self._live(subject))
                # The journal can lag the pointer: once it has switched, the target is live
                # and nothing in it is stale.
                unswitched = journal["phase"] not in (*_AFTER, "renaming") and not (
                    self._switched(subject)
                )
                if unswitched:
                    if folder.is_dir():
                        roots = [Path(p["source"]) for p in journal["pairs"]]
                        _checkpoint_databases(folder, roots)
                    _drop_stale_sidecars(journal)
                move = Move.open(self.journals, move_id, **self._callbacks(subject))
            except MoveRefused as exc:
                self._hold_again(folders, was)
                raise MoveError(409, str(exc)) from exc
            except BaseException:
                self._hold_again(folders, was)
                raise
            self._go(move, move.resume)
        return self.get(move_id)

    def discard(self, move_id: str) -> dict:
        with self._lock:
            if move_id in self._running:
                raise MoveError(409, "this move is running: cancel it")
            journal = self._unfinished(move_id)
            subject = journal["subject"]
            folder = Path(subject["catalog_path"])
            was = self.quiet.blocked(folder)
            folders = self._folders(subject)
            done = False
            try:
                self._still(folders, move_id, self._live(subject))
                hashed = journal["phase"] != "renaming"
                move = Move.open(self.journals, move_id, **self._callbacks(subject, hashed))
                done = move.discard(gone_ok=self._old_place_there(subject))
                if done and subject["kind"] == CATALOG and folder.is_dir():
                    with contextlib.suppress(OSError):
                        # Back to the folder that stays, on every disk that is there.
                        _write_markers(folder, folder, every=False)
            finally:
                for held in folders:
                    self.quiet.release(held)
                if not done:
                    self._hold_again(folders, was)
                self.host.reopen(subject["catalog"])
            if not done:
                why = move.status()["error"] or "the new place is already in use: resume it"
                raise MoveError(409, why)
        return self.get(move_id)

    def _hold_again(self, folders: list[Path], was: tuple[str, str] | None) -> None:
        """What was held before a refused action is held after it."""
        if was:
            for held in folders:
                self.quiet.block(held, *was)

    def _old_place_there(self, subject: dict) -> bool:
        """Whether what the move started from is connected, so that a source missing from it was
        removed and not unplugged."""
        if subject["kind"] == CATALOG:
            return _is_there(Path(subject["catalog_path"]))
        if subject["old"] is None:
            return _is_there(Path(subject["catalog_path"]))
        config = layout.read_config(Path(subject["catalog_path"]))
        old = Path(subject["old"])
        return config.uid is not None and layout._owner(config.uid, old) is not None

    # A disk that is gone for good

    def projects_of(self, catalog: Path) -> list[tuple[Project, bool]]:
        """Every project of a catalog, with whether it is in the trash."""
        out = []
        for folder in project_folders(catalog):
            with contextlib.suppress(DamagedProjectError):
                out.append((Project(folder), folder.parent != catalog))
        return out

    def forget_location(self, catalog_id: str, kind: str, confirm: str, check: bool) -> dict:
        """Stops using a location whose disk is not there: nothing is moved."""
        if kind not in layout.KINDS:
            raise MoveError(422, "a location is originals, results or caches")
        with self._lock, self._readying(catalog_id):
            folder = self.catalogs.get(catalog_id).path
            if self.open_of(catalog_id):
                raise MoveError(409, "a move of this catalog is not over: resume or discard it")
            if catalog_id in self._returning:
                raise MoveError(409, "files are being brought back into this catalog")
            tree = next((t for t in layout.trees(folder) if kind in t.kinds), None)
            if tree is None or tree.state != "missing":
                raise MoveError(409, "only a folder that is not connected can be forgotten")
            if tree.path.is_dir():
                why = f"{tree.path} is there and only its marker is not: nothing is forgotten"
                raise MoveError(409, why)
            if check:
                return forgotten.preview(self.projects_of(folder), kind, tree.path.parent)
            if confirm != self.catalogs.get(catalog_id).name:
                raise MoveError(409, "type the catalog's name, as it is shown")
            self.quiet.block(folder, "forget", "the catalog's storage is being changed")
            try:
                if not self.quiet.wait_idle(folder, DRAIN_WAIT_S):
                    why = "a request is still being answered in this catalog: try again"
                    raise MoveError(409, why)
                if why := self.host.working(folder):
                    raise MoveError(409, why)
                self.host.close(folder)
                said = forgotten.forget(folder, kind, self.projects_of(folder))
            finally:
                self.quiet.release(folder)
        self.host.reopen(catalog_id)
        return said

    @contextlib.contextmanager
    def returning(self, catalog_id: str) -> Iterator[Path]:
        """Held while files are brought back: no move, removal or second copy starts."""
        with self._lock:
            catalog = self.catalogs.get(catalog_id)
            if self.open_of(catalog_id) or catalog_id in self._returning:
                raise MoveError(409, "a move or another copy is running in this catalog")
            self._returning.add(catalog_id)
        try:
            yield catalog.path
        finally:
            self._returning.discard(catalog_id)

    def _switched(self, subject: dict) -> bool:
        return self._callbacks(subject, hashed=False)["is_switched"]()

    def _switched_or_409(self, subject: dict) -> bool:
        try:
            return self._switched(subject)
        except MoveRefused as exc:
            raise MoveError(409, str(exc)) from exc

    def _missing(self, journal: dict) -> list[tuple[Path, Path]]:
        """(the folder as a person knows it, the folder the files are in) of each place the move
        stands on that is not connected."""
        subject = journal["subject"]
        catalog = Path(subject["catalog_path"])
        moved_off = _moved_off(journal)

        def gone(root: Path) -> bool:
            return not root.is_dir() or any(p.is_relative_to(root) for p in moved_off)

        out: list[tuple[Path, Path]] = []
        if subject["kind"] == CATALOG:
            old, new = catalog, Path(subject["new"])
            out += [(root, root) for root in (old, new) if gone(root)]
            at = new if new.is_dir() else old
            if at.is_dir():
                config = layout.read_config(at)
                out += [
                    (location, location / config.uid)
                    for location in sorted(set(config.locations.values()))
                    if layout._owner(config.uid, location) is None
                ]
            return out
        if not (catalog / layout.CONFIG).is_file():
            # Without it no location can be asked for: the folder is what is missing.
            return [(catalog, catalog)]
        uid = layout.read_config(catalog).uid
        for end in (subject["old"], subject["new"]):
            if end is None:
                if gone(catalog):
                    out.append((catalog, catalog))
            elif uid is None or layout._owner(uid, Path(end)) is None or gone(Path(end) / uid):
                out.append((Path(end), Path(end) / (uid or "")))
        return out

    def abandon(self, move_id: str, confirm: str, disk: str) -> dict:
        """Close a switched move that a missing disk keeps from finishing. Nothing is deleted."""
        with self._lock:
            if move_id in self._running:
                raise MoveError(409, "this move is running")
            journal = self._unfinished(move_id)
            subject = journal["subject"]
            if confirm != self.catalogs.get(subject["catalog"]).name:
                raise MoveError(409, "type the catalog's name, as it is shown")
            switched = journal["phase"] in _AFTER or self._switched_or_409(subject)
            discardable = not switched and self._discard_refusal(journal) is None
            if discardable and not self._missing(journal):
                why = "nothing has switched yet: Discard puts things back as before"
                raise MoveError(409, why)
            missing = self._missing(journal)
            if not missing:
                raise MoveError(409, "no disk is missing: Resume finishes the move")
            if discardable:
                why = "nothing has switched yet: Discard puts things back as before"
                raise MoveError(409, why)
            if disk not in [str(shown) for shown, _ in missing]:
                raise MoveError(409, "that is not the disk that is missing")
            move = Move.open(self.journals, move_id, **self._callbacks(subject, hashed=False))
            move.abandon(
                [root for _, root in missing],
                disk=disk,
                unconfirmed=[str(shown) for shown, _ in missing],
            )
            for folder in self._folders(subject):
                self.quiet.release(folder)
        self.host.reopen(subject["catalog"])
        return self.get(move_id)

    def _closed(self, move_id: str) -> tuple[Move, dict]:
        journal = self._journal(move_id)
        if any(j["id"] == move_id for j in moves.open_moves(self.journals)):
            raise MoveError(409, "this move is not over")
        subject = journal["subject"]
        move = Move.open(self.journals, move_id, **self._callbacks(subject, hashed=False))
        return move, subject

    def _in_use_again(self, subject: dict, phase: str) -> bool:
        """Whether the folder a closed move's spare copies are in (the old place of an abandoned
        one, the new of a discarded one) is where the Studio looks now: nothing there is spare."""
        end = "old" if phase == "abandoned" else "new"  # "cancelled": the new place
        if subject["kind"] == CATALOG:
            spare = Path(subject["catalog_path"] if end == "old" else subject["new"])
            return any(
                _inside(catalog.path, spare) or _inside(spare, catalog.path)
                for catalog in self.catalogs.all()
            )
        catalog = self.catalogs.get(subject["catalog"]).path
        # An absent catalog.json reads as "every location is inside the projects".
        if not (catalog / layout.CONFIG).is_file():
            return True
        config = layout.read_config(catalog)
        spare = None if subject[end] is None else Path(subject[end])
        # What waits on a forgotten disk is wanted back, not spare.
        if any(subject[end] == e["path"] for e in forgotten.waiting(catalog)):
            return True
        return config.locations.get(subject["kind"]) == spare

    def _all_journals(self) -> list[dict]:
        out = []
        for path in sorted(self.journals.glob("*.json")):
            try:
                journal = json.loads(path.read_bytes())
                if isinstance(journal.get("subject"), dict) and journal.get("phase"):
                    out.append(journal)
            except (OSError, ValueError, AttributeError):
                continue
        return out

    def _carried(self, journal: dict) -> Callable[[Path], Path]:
        """Where a path in a closed journal is now: what lay in the catalog's folder went
        with it through every move since, or by hand."""
        subject = journal["subject"]
        catalog = self.catalogs.get(subject["catalog"])
        current = catalog.path
        folders = [Path(subject["catalog_path"])]
        if subject["kind"] == CATALOG:
            folders.append(Path(subject["new"]))
        folders += [
            Path(later["subject"]["old"])
            for later in self._all_journals()
            if later["subject"].get("catalog") == catalog.id
            and (later["subject"].get("kind"), later["phase"]) == (CATALOG, "done")
            and later["started"] > journal["started"]
        ]
        others = [c.path for c in self.catalogs.all() if c.id != catalog.id]

        def now(path: Path) -> Path:
            for folder in folders:
                if folder == current or not path.is_relative_to(folder):
                    continue
                there = current / path.relative_to(folder)
                # Another catalog in the old folder has files of its own there.
                if any(_inside(path, other) for other in others) or (
                    not os.path.lexists(path) and os.path.lexists(there)
                ):
                    return there
            return path

        return now

    # What was written into a place a move had left

    def _old_roots(  # noqa: C901 - one case per kind of old place
        self, journal: dict
    ) -> Iterator[tuple[Path, Callable[[str], Path | None]]]:
        """(a folder of the old place, where its file of a path belongs now; None for one that
        is not the move's to speak of) of a move that switched, while the old place is not in
        use again."""
        subject = journal["subject"]
        catalog = self.catalogs.get(subject["catalog"]).path
        if not (catalog / layout.CONFIG).is_file():
            return
        config = layout.read_config(catalog)
        ids = {}
        for folder in project_folders(catalog):
            with contextlib.suppress(OSError, ValueError, KeyError):
                record = json.loads((folder / _PROJECT_RECORD).read_bytes())
                ids[record["id"]] = folder
        kind = subject["kind"]
        if kind == CATALOG:
            yield from self._old_catalog_roots(journal, catalog, ids)
            return
        was = None if subject["old"] is None else Path(subject["old"])
        if config.locations.get(kind) == was:
            return

        def project_file(folder: Path, key: str) -> Callable[[str], Path | None]:
            def target(relative: str) -> Path | None:
                if layout.kind_of(relative) != kind:
                    return None
                return layout.of_project(folder, key).where(relative)

            return target

        def shared_file(name: str) -> Callable[[str], Path | None]:
            def target(relative: str) -> Path | None:
                whole = f"{name}/{relative}"
                if layout.kind_of(whole) != kind or relative.startswith(".senders/"):
                    return None
                return layout.of_catalog(catalog).where(whole)

            return target

        if was is None:
            for key, folder in ids.items():
                yield folder, project_file(folder, key)
            if kind == "caches":
                for name in (".uploads", ".exports"):
                    yield catalog / name, shared_file(name)
            return
        others = [c.path for c in self.catalogs.all() if c.path != catalog]
        if config.uid is None or any(layout._uid_at(c) == config.uid for c in others):
            return
        tree = was / config.uid
        for child in _names(tree):
            if child in (".uploads", ".exports"):
                yield tree / child, shared_file(child)
            elif child in ids:
                yield tree / child, project_file(ids[child], child)

    def _old_catalog_roots(
        self, journal: dict, catalog: Path, ids: dict[str, Path]
    ) -> Iterator[tuple[Path, Callable[[str], Path | None]]]:
        """As `_old_roots`, for a move of the catalog itself."""
        old = Path(journal["subject"]["catalog_path"])
        listed = [c.path for c in self.catalogs.all()]
        if not old.is_dir() or any(_inside(old, c) or _inside(c, old) for c in listed):
            return
        names = {r.split("/")[0] for pair in journal["pairs"] for r in pair["relpaths"] or ()}
        names |= {entry.name for entry in _own_entries(old)[0]}
        by_name = {folder.name: (key, folder) for key, folder in ids.items()}

        def moved(relative: str, name: str) -> Path | None:
            if name in by_name:
                key, folder = by_name[name]
                rest = relative.partition("/")[2]
                if rest:
                    return layout.of_project(folder, key).where(rest)
            return catalog / relative

        for name in sorted(names):
            yield old / name, lambda rel, name=name: moved(f"{name}/{rel}" if rel else name, name)

    def _new_projects(self, journal: dict, catalog: Path) -> dict[Path, Path]:
        """By folder in the old place of a moved catalog, where a project made there goes: one
        the catalog does not hold is taken whole, its records and database with it."""
        old = Path(journal["subject"]["catalog_path"])
        listed = [c.path for c in self.catalogs.all()]
        if not old.is_dir() or any(_inside(old, c) or _inside(c, old) for c in listed):
            return {}
        held = {taking.record_id(folder) for folder in project_folders(catalog)}
        out: dict[Path, Path] = {}
        for parent, into in ((old, catalog), (old / ".trash", catalog / ".trash")):
            for name in _names(parent):
                folder = parent / name
                # A link is not followed out of the old place.
                if name.startswith(".") or _leaves(folder, old) or not _is_project(folder):
                    continue
                key = taking.record_id(folder)
                there = into / name
                # One whose record here cannot be read may be this very project.
                if key is None or key in held or (there.is_dir() and not taking.record_id(there)):
                    continue
                number = 1
                while os.path.lexists(there) or there in out.values():
                    number += 1
                    there = into / f"{name}-{number}"
                out[folder] = there
        return out

    def _arrived_in(
        self, journal: dict, held: bool, seen: set[Path], roots: set[tuple[Path, str]]
    ) -> list[tuple[Path, Path, bool]]:
        """(the file, its place now, whether it may be taken in) of what is in the old places of
        one move."""
        report = journal.get("abandoned") or {}
        switched = journal["phase"] == "done" or (
            journal["phase"] == "abandoned" and not report.get("unswitched")
        )
        if not switched or journal.get("forgotten"):
            return []
        catalog = self.catalogs.get(journal["subject"]["catalog"]).path
        new: dict[Path, Path] = {}
        if journal["kind"] == CATALOG and (catalog / layout.CONFIG).is_file():
            new = self._new_projects(journal, catalog)
        found = []
        # The folder a location or a catalog was in; None: inside the projects.
        left = journal["subject"]["catalog_path" if journal["kind"] == CATALOG else "old"]
        for root, place in self._old_roots(journal):
            if (root, journal["kind"]) in roots:
                continue
            roots.add((root, journal["kind"]))
            for relative, path in _files_in(root):
                target = place(relative)
                whole = next((f for f in new if path.is_relative_to(f)), None)
                if whole is not None:
                    target = new[whole] / path.relative_to(whole)
                if target is None or path in seen or target == path:
                    continue
                seen.add(path)
                outside = left is not None and (root.is_symlink() or _leaves(path, Path(left)))
                may = not outside and (whole is not None or _takeable(path))
                found.append((path, target, not held and may and not os.path.lexists(target)))
        return found

    def arrivals(self, catalog_id: str) -> dict[str, list[tuple[Path, Path, bool]]]:
        """By move, (the file, its place now, whether it may be taken in) of what is in an old
        place now: looked for anew each time, so that nothing written there later goes
        unseen."""
        found: dict[str, list[tuple[Path, Path, bool]]] = {}
        seen: set[Path] = set()
        roots: set[tuple[Path, str]] = set()  # one folder is the old place of several kinds
        # A move not over may be using an old place again: listed, not taken.
        held = self.open_of(catalog_id) is not None
        journals = sorted(self._all_journals(), key=lambda j: j["started"], reverse=True)
        for journal in journals:
            if journal["subject"].get("catalog") != catalog_id:
                continue
            try:
                if files := self._arrived_in(journal, held, seen, roots):
                    found[journal["id"]] = files
            except (OSError, ValueError, KeyError, layout.LocationError, UnsafeNameError):
                log.warning("the old place of %s cannot be looked at", journal["id"], exc_info=True)
        return found

    def _look(self, journal: dict) -> _Look | bool:
        """Walks what one closed move left; False when there is nothing to say of it. OSError:
        its place cannot be reached."""
        catalog_id = journal["subject"]["catalog"]
        held = self.open_of(catalog_id) is not None
        try:
            found = self._arrived_in(journal, held, set(), set())
            if not (
                journal["phase"] == "abandoned"
                or journal.get("stranded")
                or journal.get("kept")
                or journal.get("strays")
                or journal.get("left")
                or found
            ):
                return False
            arrived = {journal["id"]: found}
            _move, _subject, removable, stayed = self._left_of(journal["id"], arrived)
        except (MoveError, ValueError, KeyError, layout.LocationError, UnsafeNameError):
            log.warning("the old place of %s cannot be looked at", journal["id"], exc_info=True)
            return False
        takeable = {path for path, _, may in found if may}
        return _Look(
            removable=[(str(p), entry["size"]) for p, _, entry in removable],
            stayed=[(str(p), p.stat().st_size, p in takeable) for p in stayed],
            arrived={str(path) for path, _, _ in found},
            cause="abandoned" if _spare(journal) == "abandoned" else "discarded",
        )

    def old_copies(self, catalog_id: str) -> dict:
        """What closed moves of the catalog left that can be seen now and was not acted on:
        {"items"}, with "measuring" and "unreachable" naming the moves whose places have not
        answered yet, or do not. Each is walked on its own thread and waited for only so long."""
        self.catalogs.get(catalog_id)
        unfinished = {j["id"] for j in moves.open_moves(self.journals)}
        closed = [
            j
            for j in self._all_journals()
            if j["subject"].get("catalog") == catalog_id and j["id"] not in unfinished
        ]
        looks, unknown = self._looked(catalog_id, closed)
        # A file two moves would list is the later one's.
        seen: set[str] = set()
        theirs: dict[str, set[str]] = {}
        for journal in sorted(closed, key=lambda j: j["started"], reverse=True):
            if found := looks.get(journal["id"]):
                theirs[journal["id"]] = found[1].arrived & seen
                seen |= found[1].arrived
        out = []
        for journal in closed:
            if found := looks.get(journal["id"]):
                out += _lines(*found, theirs[journal["id"]])
        return {"items": out} | {k: v for k, v in unknown.items() if v}

    def _looked(
        self, catalog_id: str, closed: list[dict]
    ) -> tuple[dict[str, tuple[dict, _Look]], dict[str, list[dict]]]:
        """By move, (what its lines say of it, what its places hold); and the moves whose places
        are not known of."""
        deadline = time.monotonic() + LOOK_WAIT_S
        begun = [
            (j, self.looks.begin((catalog_id, j["id"]), lambda j=j: self._look(j))) for j in closed
        ]
        looks: dict[str, tuple[dict, _Look]] = {}
        unknown: dict[str, list[dict]] = {"measuring": [], "unreachable": []}
        for journal, thread in begun:
            key = (catalog_id, journal["id"])
            subject = journal["subject"]
            old = journal["phase"] == "done" or _spare(journal) == "abandoned"
            disk = subject.get("old" if old else "new") or subject["catalog_path"]
            item = {"move": journal["id"], "kind": journal["kind"], "disk": disk}
            try:
                look = self.looks.result(key, thread, deadline)
            except OSError:
                unknown["unreachable"].append(item)
                continue
            if self.looks.running_for(key) > UNREACHABLE_S:
                unknown["unreachable"].append(item)
            elif look is None:  # not answered yet
                unknown["measuring"].append(item)
            elif look:
                looks[journal["id"]] = item, look
        return looks, unknown

    def _left_of(self, move_id: str, arrived: dict) -> tuple[Move, dict, list, list[Path]]:
        """A closed move's (spare copies that may be removed, files left where they are)."""
        move, subject = self._closed(move_id)
        journal = move.status()
        now = self._carried(journal)
        in_use = self._in_use_again(subject, _spare(journal))
        removable = [] if in_use else move.old_copies(now=now)
        stayed: list[Path] = []
        if not journal.get("forgotten"):
            # Once the old place is in use again its files are simply the catalog's.
            left = not self._in_use_again(subject, "abandoned")
            stayed = move.stayed(left=left, now=now)
        spare = {path for path, _, _ in removable}
        stayed += [
            path
            for path, _, _ in arrived.get(move_id, [])
            if not moves.left_alone(journal, path) and path not in spare and path not in stayed
        ]
        return move, subject, removable, stayed

    def take_in(self, move_id: str) -> dict:
        """Brings what was written into an old place to where it belongs now, and into the
        catalog's lists: a project it does not hold whole, a photograph with its row. Only what
        the new place lacks is taken, and its old copy goes once the new one reads back."""
        subject = self._closed(move_id)[1]
        kind = subject["kind"]
        old = Path(subject["catalog_path"]) if kind == CATALOG else None
        with self.returning(subject["catalog"]) as catalog:
            try:
                with taking.held(old):
                    return self._take(move_id, subject, catalog)
            except taking.HeldError as exc:
                raise MoveError(409, str(exc)) from exc
            finally:
                self.looks.clear()

    def _take(self, move_id: str, subject: dict, catalog: Path) -> dict:
        arrived = self.arrivals(subject["catalog"])
        files = arrived.get(move_id, [])
        stayed = set(self._left_of(move_id, arrived)[3])
        may = {path for path, _, takeable in files if takeable and path in stayed}
        kind = subject["kind"]
        taken = 0
        done: set[Path] = set()
        if kind == CATALOG and files:
            new = self._new_projects(self._journal(move_id), catalog)
            for source, target in new.items():
                inside = {path for path, _, _ in files if path.is_relative_to(source)}
                done |= inside
                # With a file the person kept there, it is not moved in part.
                if inside and inside <= may and taking.take_project(source, target):
                    taken += sum(not path.exists() for path in inside)
        photographs = self.host.adopt()
        try:
            for path, target, _ in files:
                if path in done or path not in may:
                    continue
                if kind != CATALOG:
                    layout.of_catalog(catalog).require(kind, write=True)
                listed = photographs.take(catalog, path, target)
                if listed is None:
                    listed = self._take_loose(path, target, photographs.why)
                taken += bool(listed)
        finally:
            photographs.close()
        said = {"taken": taken, "stayed": len(stayed) - taken}
        if photographs.why:
            said["why"] = [{"path": str(p), "why": why} for p, why in photographs.why.items()]
        return said

    @staticmethod
    def _take_loose(path: Path, target: Path, why: dict[Path, str]) -> bool:
        try:
            if not forgotten.copy_in(path, target):
                return False
            path.unlink()
        except OSError as exc:
            if exc.errno == errno.ENOSPC:  # not this file's fault: the take-in stops
                raise
            why[path] = exc.strerror or str(exc)
            return False
        return True

    def new_arrivals(self) -> list[tuple[str, str]]:
        """(catalog's name, path) of every file now in an old place of any catalog."""
        out = []
        for catalog in self.catalogs.all():
            with contextlib.suppress(OSError, layout.LocationError):
                if catalog.path.is_dir() and not self.open_of(catalog.id):
                    closed = [
                        j for j in self._all_journals() if j["subject"].get("catalog") == catalog.id
                    ]
                    out += [
                        (catalog.name, str(path))
                        for found in self.arrivals(catalog.id).values()
                        for path, _, _ in found
                        if not any(moves.left_alone(j, path) for j in closed)
                    ]
        return out

    def remove_old_copies(self, move_id: str, confirm: str) -> dict:
        with self._lock:
            move, subject = self._closed(move_id)
            if confirm != self.catalogs.get(subject["catalog"]).name:
                raise MoveError(409, "type the catalog's name, as it is shown")
            if self._in_use_again(subject, _spare(move.status())):
                raise MoveError(409, "that folder is in use again: nothing in it is a spare copy")
            said = move.remove_old_copies(now=self._carried(move.status()))
            self.looks.clear()
            return said

    def keep_old_copies(self, move_id: str, cause: str | None = None) -> None:
        """Stops listing one line of the move, the files left as they were ("kept") or its spare
        copies; without `cause`, both. What arrives later is listed."""
        with self._lock:
            subject = self._closed(move_id)[1]
            arrived = self.arrivals(subject["catalog"])
            move, _, removable, stayed = self._left_of(move_id, arrived)
            paths = [] if cause == "kept" else [path for path, _, _ in removable]
            if cause in (None, "kept"):
                paths += stayed
            move.keep_old_copies([str(p) for p in paths])
            self.looks.clear()

    # A part file no move wrote

    def remove_leftover(self, catalog_id: str, path: str, confirm: str) -> None:
        with self._lock:
            if self.running(catalog_id):
                raise MoveError(409, "a move is running")
            catalog = self.catalogs.get(catalog_id).path
            roots = [catalog] if catalog.is_dir() else []
            roots += [t.path for t in layout.trees(catalog) if t.state == "ok"]
            # After a switch the old place is no longer the catalog's: the journal still names it.
            roots += [
                Path(pair["source"])
                for journal in moves.open_moves(self.journals)
                if journal.get("subject", {}).get("catalog") == catalog_id
                for pair in journal["pairs"]
            ]
            found = Path(path)
            if (
                not found.name.endswith(moves.PART)
                or found.is_symlink()
                or not found.is_file()
                or not any(_inside(found, root) for root in roots)
            ):
                raise MoveError(422, "that is not a left-over part file of this catalog")
            if confirm != found.name:
                raise MoveError(409, "type the file's name, as it is shown")
            found.unlink()

    def recover(self) -> None:
        """Before any catalog is opened: a move caught between its renames is finished or put
        back, since neither place is whole. The others wait for the person."""
        for journal in moves.open_moves(self.journals):
            if not self._half(journal):
                continue
            subject = journal["subject"]
            try:
                callbacks = self._callbacks(subject, hashed=False)
                move = Move.open(self.journals, journal["id"], **callbacks)
                self._run_through(move, move.resume)
                status = move.status()
            except Exception:
                log.exception("the interrupted move %s cannot be taken up", journal["id"])
                status = journal
            if self._half(status):
                why = "a move was interrupted: resume or discard it"
                for folder in self._folders(subject):
                    self.quiet.block(folder, status["id"], why)

    def beside(self, work: Callable[[], None], name: str) -> None:
        """Starts work in the background that the Studio is not at rest before: `wait` joins
        it."""
        thread = threading.Thread(target=work, name=name, daemon=True)
        thread.start()
        self._beside = [*(t for t in self._beside if t.is_alive()), thread]

    def wait(self, seconds: float = 60) -> None:
        """Until the moves, and what was started beside them, are over."""
        deadline = time.monotonic() + seconds
        for thread in [*self._threads.values(), *self._beside]:
            thread.join(max(0.0, deadline - time.monotonic()))


__all__ = [
    "CATALOG",
    "DRAIN_WAIT_S",
    "Host",
    "MoveError",
    "Moves",
    "Quiet",
    "Spec",
    "pairs_of",
    "project_folders",
]
