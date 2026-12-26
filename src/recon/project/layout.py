"""Where a catalog's and its projects' files are (ADR-0004).

Stored strings, API addresses and the databases name a file by its path in the project (or in the
catalog, for `.uploads` and `.exports`): the logical path. A catalog's originals, results and
caches may each lie in another folder, at `<location>/<uid>/<project id>/<logical path>`;
`<catalog>/catalog.json` says where. A location is used only while its marker is in it: a folder
made at an empty mount point would fill the system's disk.
"""

from __future__ import annotations

import contextlib
import json
import os
import posixpath
import secrets
import threading
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from recon.project.moves import durable_write
from recon.safe import UnsafeNameError, resolve_within, safe_name

KINDS = ("originals", "results", "caches")
CONFIG = "catalog.json"
MARKER = ".recce-location.json"
VERSION = 1  # of catalog.json
# `unreadable` is what an import could not read: it may be the only copy.
ORIGINAL_FOLDERS = ("images", "depth", "confidence", "video", "unreadable")
CACHE_FOLDERS = ("renditions", "thumbs")
_NOUN = {"originals": "photographs", "results": "results", "caches": "caches", "catalog": "files"}


class LocationError(Exception):
    """A location cannot be used; the message names what it holds and where it is."""

    def __init__(self, kind: str, path: Path, message: str) -> None:
        super().__init__(message)
        self.kind, self.path = kind, path


class LocationMissingError(LocationError):
    pass


class LocationReadOnlyError(LocationError):
    pass


def local_required(kind: str) -> bool:
    """Whether the kind holds SQLite databases, which corrupt on a network share."""
    return kind in ("catalog", "results")


def _normal(relative: str | os.PathLike) -> str:
    text = os.fspath(relative)
    if "\x00" in text or posixpath.isabs(text):
        raise UnsafeNameError(f"not a path inside the project: {text[:200]!r}")
    found = posixpath.normpath(text)
    if found == ".." or found.startswith("../"):
        raise UnsafeNameError(f"leaves the project: {text[:200]!r}")
    return found


def kind_of(relative: str | os.PathLike) -> str:
    """Which kind a logical path is: "originals", "results", "caches" or "catalog"."""
    parts = PurePosixPath(_normal(relative)).parts
    if parts[:2] == (".trash", "photos") and len(parts) > 4:
        # A trashed file stays in the location it was in: <batch>/<run>/<folder>/...
        folder = parts[4]
        if folder in ORIGINAL_FOLDERS:
            return "originals"
        return "caches" if folder in CACHE_FOLDERS else "catalog"
    if parts[:1] == ("runs",) and len(parts) > 2 and parts[2] in ORIGINAL_FOLDERS:
        return "originals"
    if parts[:2] == ("recce", "reconstructions"):
        return "results"
    if parts[:1] == ("recce",) and len(parts) > 1 and parts[1] in CACHE_FOLDERS:
        return "caches"
    # The receipts of finished uploads cannot be made again, and the Studio's lock is taken in
    # the catalog's own folder.
    kept = (("finished",), ("studio.lock",))
    if parts[:1] == (".exports",) or (parts[:1] == (".uploads",) and parts[1:2] not in kept):
        return "caches"
    return "catalog"


@dataclass(frozen=True)
class Config:
    uid: str | None
    locations: dict[str, Path]  # the kinds that are not inside their projects


_read: dict[Path, tuple[tuple[int, int, int], Config]] = {}
_read_lock = threading.Lock()


def read_config(catalog: Path) -> Config:
    """`catalog.json`; all locations at their defaults when there is none. One that cannot be
    read is refused: taken for the defaults, it would scatter files into the projects."""
    path = catalog / CONFIG
    try:
        found = path.stat()
    except FileNotFoundError:
        return Config(None, {})
    except NotADirectoryError:
        return Config(None, {})
    stamp = (found.st_mtime_ns, found.st_size, found.st_ino)
    with _read_lock:
        held = _read.get(path)
    if held and held[0] == stamp:
        return held[1]
    try:
        data = json.loads(path.read_bytes())
        if int(data.get("version", VERSION)) > VERSION:
            raise ValueError("it was made by a newer Recce: update the Studio")
        locations = {}
        for kind, named in (data.get("locations") or {}).items():
            if named is None:
                continue
            if kind not in KINDS or not os.path.isabs(named):
                raise ValueError(f"not a location: {kind}")
            locations[kind] = Path(named)
        uid = data.get("uid")
        if locations or uid is not None:
            safe_name(uid, what="the catalog's uid")
    except (OSError, ValueError, TypeError, AttributeError) as exc:
        message = f"{path} cannot be read, so where the catalog's files are is unknown: {exc}"
        raise LocationError("catalog", path, message) from exc
    config = Config(uid, locations)
    with _read_lock:
        _read[path] = (stamp, config)
    return config


def _uid_at(catalog: Path) -> str | None:
    try:
        return read_config(catalog).uid
    except LocationError:
        return None


def _marker_bytes(uid: str, catalog: Path) -> bytes:
    return json.dumps({"uid": uid, "catalog": str(catalog.resolve())}).encode()


def _owner(uid: str, location: Path) -> Path | None:
    """The catalog the location's marker names; None when the marker is not there."""
    try:
        said = json.loads((location / uid / MARKER).read_bytes())
        return Path(said["catalog"]) if said["uid"] == uid else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _state(catalog: Path, uid: str, location: Path) -> tuple[str, Path | None]:
    """Whether the location is "ok", "missing" (not connected), "copy" (this catalog is a copy of
    the one the location belongs to) or "moved" (it belongs to a catalog at a path where there is
    none now), with the path its marker names. Only `adopt` rewrites a marker: the catalog at
    another path may be a copy whose original's disk is away."""
    owner = _owner(uid, location)
    if owner is None:
        return "missing", None
    if str(owner) == str(catalog.resolve()):
        return "ok", owner
    with contextlib.suppress(OSError):
        if os.path.samefile(owner, catalog):
            return "ok", owner
    return ("copy" if owner.is_dir() and _uid_at(owner) == uid else "moved"), owner


def _missing(kind: str, location: Path) -> LocationMissingError:
    message = f"the {_NOUN[kind]}' disk is not connected: {location}"
    return LocationMissingError(kind, location, message)


def _read_only(kind: str, location: Path, state: str, owner: Path | None) -> LocationReadOnlyError:
    if state == "copy":
        message = (
            f"this catalog is a copy of another one, so the {_NOUN[kind]}' folder"
            f" {location} is only read"
        )
    else:
        message = (
            f"the {_NOUN[kind]}' folder {location} belongs to a catalog that was at {owner}:"
            " confirm that this is that catalog"
        )
    return LocationReadOnlyError(kind, location, message)


def configure(catalog: Path, locations: dict[str, str | os.PathLike | None]) -> Config:
    """Record where the kinds named are kept (None: inside the projects) and mark each new
    folder. Moves nothing; a marker that is there is never rewritten."""
    before = read_config(catalog)
    merged = dict(before.locations)
    uid = before.uid or secrets.token_hex(8)
    new: dict[Path, str] = {}
    for kind, named in locations.items():
        if kind not in KINDS:
            raise ValueError(f"a location is one of {KINDS}")
        if named is None:
            merged.pop(kind, None)
            continue
        folder = Path(named)
        if not folder.is_absolute() or not folder.is_dir():
            message = f"the {_NOUN[kind]}' folder is not there: {folder}"
            raise LocationMissingError(kind, folder, message)
        state, owner = _state(catalog, uid, folder)
        if state in ("copy", "moved"):
            raise _read_only(kind, folder, state, owner)
        if state == "missing":
            # Recorded already and no marker: an empty mount point, not a new folder.
            if folder in before.locations.values():
                raise _missing(kind, folder)
            new[folder] = kind
        merged[kind] = folder
    for folder in new:
        (folder / uid).mkdir(exist_ok=True)
        durable_write(folder / uid / MARKER, _marker_bytes(uid, catalog))
    said = {kind: str(merged[kind]) if kind in merged else None for kind in KINDS}
    text = json.dumps({"version": VERSION, "uid": uid, "locations": said}, indent=2)
    durable_write(catalog / CONFIG, text.encode())
    return read_config(catalog)


def adopt(catalog: Path, kind: str) -> None:
    """The person's "it is here now", or a confirmed move: the kind's location takes this
    catalog's path. Refused while the catalog the marker names is still there."""
    config = read_config(catalog)
    location = config.locations.get(kind)
    if location is None:
        return
    state, owner = _state(catalog, config.uid, location)
    if state == "missing":
        raise _missing(kind, location)
    if state == "copy":
        raise _read_only(kind, location, state, owner)
    durable_write(location / config.uid / MARKER, _marker_bytes(config.uid, catalog))


@dataclass(frozen=True)
class Tree:
    """A catalog's folder in one location: `<location>/<uid>`."""

    path: Path
    kinds: tuple[str, ...]
    state: str  # "ok", "missing", "copy" or "moved"
    owner: Path | None  # the catalog the marker names


def trees(catalog: Path) -> list[Tree]:
    config = read_config(catalog)
    kinds: dict[Path, list[str]] = {}
    for kind, location in config.locations.items():
        kinds.setdefault(location, []).append(kind)
    return [
        Tree(location / config.uid, tuple(held), *_state(catalog, config.uid, location))
        for location, held in kinds.items()
    ]


class Layout:
    """The files of one project (`sub` its id), or of a catalog's own shared folders (`sub`
    empty). `base` is where the defaults are."""

    def __init__(self, catalog: Path, base: Path, sub: str = "") -> None:
        self.catalog, self.base, self.sub = catalog, base, sub

    def location(self, kind: str) -> Path | None:
        return read_config(self.catalog).locations.get(kind)

    def root(self, kind: str) -> Path:
        """The folder the kind's logical paths start in; nothing is checked."""
        config = read_config(self.catalog)
        location = config.locations.get(kind)
        if location is None:
            return self.base
        tree = location / config.uid
        return tree / safe_name(self.sub, what="the project's id") if self.sub else tree

    def require(self, kind: str, write: bool = False) -> None:
        """LocationError unless the kind's files can be read, or with `write` written."""
        config = read_config(self.catalog)
        location = config.locations.get(kind)
        if location is None:
            return
        state, owner = _state(self.catalog, config.uid, location)
        if state == "missing":
            raise _missing(kind, location)
        if state != "ok" and write:
            raise _read_only(kind, location, state, owner)

    def available(self, kind: str, write: bool = False) -> bool:
        try:
            self.require(kind, write)
        except LocationError:
            return False
        return True

    def where(self, relative: str | os.PathLike) -> Path:
        """The physical path of a logical one. Nothing is checked: `require` before writing."""
        found = _normal(relative)
        return self.root(kind_of(found)) / found

    def file(self, relative: str | os.PathLike, write: bool = False) -> Path:
        """`where`, with the location required and every link resolved inside its root."""
        found = _normal(relative)
        kind = kind_of(found)
        self.require(kind, write)
        return resolve_within(self.root(kind), found)

    def external(self) -> dict[str, Path]:
        return {kind: self.root(kind) for kind in KINDS if self.location(kind) is not None}

    def logical(self, path: Path) -> str:
        roots = [*dict.fromkeys(self.external().values()), self.base]
        for resolved in (False, True):  # as given, then with links resolved on both sides
            found = path.resolve() if resolved else path
            for root in roots:
                start = root.resolve() if resolved else root
                if found.is_relative_to(start):
                    return found.relative_to(start).as_posix()
        raise UnsafeNameError(f"not a file of the project: {str(path)[:200]!r}")

    def walk(
        self,
        relative: str = "",
        kinds: Iterable[str] = KINDS,
        optional: Iterable[str] = (),
    ) -> Iterator[tuple[str, Path]]:
        """(logical path, physical path) of every file under `relative`, in every root that holds
        it. `kinds` are the locations to look in besides the base; one of them that is not
        connected raises, or is passed over when `optional`."""
        roots = [self.base]
        for kind in kinds:
            if self.location(kind) is None:
                continue
            try:
                self.require(kind)
            except LocationError:
                if kind in optional:
                    continue
                raise
            roots.append(self.root(kind))
        start = _normal(relative) if relative else "."
        for root in dict.fromkeys(roots):
            for where, _, names in os.walk(root / start):
                for name in names:
                    path = Path(where) / name
                    found = path.relative_to(root).as_posix()
                    # A file left where its kind no longer lives is not the project's.
                    if self.root(kind_of(found)) == root and path.is_file():
                        yield found, path


def catalog_of(project_dir: Path) -> Path:
    """The catalog a project's folder is in, the trash and an import's staging included."""
    parent = project_dir.parent
    if parent.name == ".trash" or parent.name.startswith(".importing-"):
        return parent.parent
    return parent


def of_project(project_dir: Path, project_id: str) -> Layout:
    return Layout(catalog_of(project_dir), project_dir, project_id)


def of_catalog(catalog: Path) -> Layout:
    return Layout(catalog, catalog)


__all__ = [
    "CACHE_FOLDERS",
    "CONFIG",
    "KINDS",
    "ORIGINAL_FOLDERS",
    "Config",
    "Layout",
    "LocationError",
    "LocationMissingError",
    "LocationReadOnlyError",
    "Tree",
    "adopt",
    "catalog_of",
    "configure",
    "kind_of",
    "local_required",
    "of_catalog",
    "of_project",
    "read_config",
    "trees",
]
