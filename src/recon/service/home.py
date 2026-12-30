"""The Studio's home and its list of catalogs (ADR-0004).

The home holds what belongs to the install: the certificate (`tls/`), phone pairings, the Recce
server links, workflows, develop presets, notices, the marker-sheet counter and `catalogs.json`.
A catalog is a folder of projects; one is open at a time.

A `catalogs.json` that cannot be read is kept aside under a dated name, and the list is made
anew with the projects folder; what else looks like a catalog beside it is named, not added.

A home without `catalogs.json` is a first start: the projects folder becomes the catalog
"Default" and the Studio's files under its `.studio/` are copied here. The list is written last,
so an interrupted move runs again.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import os
import re
import secrets
import shutil
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import IO

from recon.project import forgotten, layout
from recon.project.moves import durable_write
from recon.project.store import atomic_write, projects_root, workflow_of

log = logging.getLogger("recon.service")

MAX_NAME_CHARS = 200
# Beside the projects folder, what is not looked into for catalogs: the system asks the person
# before an app reads these.
_PRIVATE = frozenset(
    {"Applications", "Desktop", "Documents", "Downloads", "Library", "Movies", "Music",
     "Pictures", "Public"}
)  # fmt: skip
_OWN_FILES = ("tokens.json", "server.json", "servers.json", "notices.jsonl", "marker-sheets")
_OWN_FOLDERS = ("tls", "workflows", "develop-presets")
# What a catalog folder holds beside its projects. `imports` is where `recon studio` keeps card
# copies when the catalog is ~/Recce; it is never deleted with the catalog.
_DELETABLE = (
    ".trash", ".exports", ".uploads", ".studio", ".DS_Store", layout.CONFIG, forgotten.FILE,
)  # fmt: skip
_STAGING = (".creating-", ".importing-")
_KEPT = ("imports",)
VERSION = 1  # of catalogs.json


class CatalogError(Exception):
    """A catalog's folder or state does not allow what was asked."""


class UnknownCatalogError(CatalogError):
    pass


class InvalidCatalogError(CatalogError):
    pass


class DamagedListError(CatalogError):
    """`catalogs.json` was read and is not a list of catalogs."""


@dataclass(frozen=True)
class Catalog:
    id: str
    name: str
    path: Path


def studio_home() -> Path:
    return Path(os.environ.get("RECCE_STUDIO_HOME") or "~/.local/share/recce/studio").expanduser()


# Windows locks bytes, and a locked one cannot be read by others: far past what is written.
_LOCK_AT = 1 << 30


def _lock_file(held: IO[str]) -> None:
    """Held until the file is closed or the process ends; OSError when another holds it."""
    try:
        import fcntl
    except ImportError:  # Windows
        import msvcrt

        held.seek(_LOCK_AT)
        try:
            msvcrt.locking(held.fileno(), msvcrt.LK_NBLCK, 1)
        finally:
            held.seek(0)
    else:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)


def lock_home(home: Path, port: int) -> IO[str]:
    """One Studio per home: held until the answer is closed or the process ends."""
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    held = os.fdopen(os.open(home / "lock", os.O_RDWR | os.O_CREAT, 0o600), "r+")
    try:
        _lock_file(held)
    except OSError as exc:
        try:
            holder = json.loads(held.read())
            who = f"process {holder['pid']}, port {holder['port']}"
        except (ValueError, KeyError, TypeError):
            who = "another process"
        held.close()
        raise CatalogError(
            f"another Studio ({who}) is using {home}; a second Studio needs its own --home"
        ) from exc
    held.truncate(0)
    json.dump({"pid": os.getpid(), "port": port}, held)
    held.flush()
    return held


def _write(path: Path, data: bytes, mode: int) -> None:
    # Owner-only from the first byte: keys and tokens pass through here.
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as out:
        out.write(data)
        out.flush()
        os.fsync(out.fileno())
    os.chmod(path, mode)


def _copy_checked(source: Path, target: Path) -> None:
    found = source.stat()
    # A file the home holds that is as new or newer is the one in use.
    if target.is_file() and target.stat().st_mtime_ns >= found.st_mtime_ns:
        return
    data = source.read_bytes()
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f".{target.name}.{secrets.token_hex(4)}.tmp")
    try:
        _write(tmp, data, found.st_mode & 0o777)
        written = tmp.read_bytes()
        if (
            len(written) != found.st_size
            or hashlib.sha256(written).digest() != hashlib.sha256(data).digest()
        ):
            raise CatalogError(f"the copy of {source} does not match the original")
        os.utime(tmp, ns=(found.st_atime_ns, found.st_mtime_ns))
        tmp.replace(target)
    finally:
        tmp.unlink(missing_ok=True)


def _copy_studio_files(state: Path, home: Path) -> None:
    sources = [state / name for name in _OWN_FILES]
    for folder in _OWN_FOLDERS:
        sources += sorted((state / folder).rglob("*"))
    for source in sources:
        if source.is_file() and source.suffix != ".tmp":
            _copy_checked(source, home / source.relative_to(state))


def same_folder(a: Path, b: Path) -> bool:
    if a.resolve() == b.resolve():
        return True
    # A file system that ignores case spells one folder two ways.
    return a.exists() and b.exists() and os.path.samefile(a, b)


def _within(child: Path, parent: Path) -> bool:
    return any(same_folder(p, parent) for p in (child, *child.parents))


def is_project(folder: Path) -> bool:
    return (folder / "recce" / "project.json").is_file()


def _deletable(entry: Path) -> bool:
    return entry.name in _DELETABLE or entry.name.startswith(_STAGING) or is_project(entry)


def recorded_workflows(folder: Path) -> list[tuple[str, str]]:
    """(project name, workflow id) of each project in a catalog, read from the records alone:
    nothing is opened or migrated. One that has not chosen a workflow yet is left out."""
    out = []
    for child in sorted(folder.iterdir()):
        if child.name.startswith(".") or not is_project(child):
            continue
        try:
            meta = json.loads((child / "recce" / "project.json").read_text())
            if workflow := workflow_of(meta):
                out.append((meta["name"], workflow["id"]))
        except (OSError, ValueError, KeyError, TypeError):
            continue  # as the project list does
    return out


def protection(folder: Path) -> tuple[list[str], list[str]]:
    """The names of the protected projects in a catalog folder, and the folders of those whose
    record cannot be read. Read from the records alone: nothing is opened."""
    protected, unknown = [], []
    for child in sorted(folder.iterdir()) if folder.is_dir() else []:
        # A project whose record is gone still has its database (ProjectStore.survey).
        if child.name.startswith(".") or not (
            is_project(child) or (child / "recce" / "catalog.sqlite3").is_file()
        ):
            continue
        try:
            meta = json.loads((child / "recce" / "project.json").read_text())
            if meta.get("protected"):
                protected.append(str(meta.get("name") or child.name))
        except (OSError, ValueError, AttributeError):
            unknown.append(child.name)
    return protected, unknown


def _refuse_protected(folder: Path) -> None:
    """Deleting a catalog's files takes its projects with it: none may be protected, and one
    whose record cannot be read may be."""
    protected, unknown = protection(folder)
    if protected:
        raise CatalogError(
            f"Protected projects in this catalog: {', '.join(protected)}:"
            " switch protection off first"
        )
    if unknown:
        raise CatalogError(
            f"whether {', '.join(unknown)} in {folder} is protected cannot be read: restore its"
            " record, or move its folder out, first"
        )


def _check_list(data: dict) -> None:
    entries = data["catalogs"]
    if not isinstance(entries, list) or not entries:
        raise ValueError("it lists no catalogs")
    for entry in entries:
        for key in ("id", "name", "path"):
            if not isinstance(entry[key], str):
                raise TypeError(f"a catalog's {key} is not text")
    if not isinstance(data["open"], str) or not isinstance(data.get("moved_from", {}), dict):
        raise TypeError("not the shape of a list of catalogs")


def _holds_projects(folder: Path) -> bool:
    try:
        return any(is_project(child) for child in folder.iterdir())
    except OSError:
        return False


def _catalogs_beside(folder: Path, home: Path) -> list[Path]:
    """The folders beside the projects folder that look like catalogs: a catalog is made there
    when no path is given, and so is what a move left or a person copied by hand."""
    try:
        found = sorted(folder.parent.iterdir())
    except OSError:
        return []
    return [
        other
        for other in found
        if other != folder
        and not other.name.startswith(".")
        and other.name not in _PRIVATE
        and not other.is_symlink()
        and not _within(home, other)
        and _holds_projects(other)
    ]


def _journal_ids(home: Path, folder: Path) -> list[str]:
    """The ids the move journals give the catalog in `folder`, the latest move's first. The
    folder records none itself: `catalog.json` has a uid of its own, which journals note too."""
    journals = []
    for path in (home / "moves").glob("*.json"):
        try:
            found = json.loads(path.read_bytes())
            subject = found["subject"]
            ends = [subject["catalog_path"]]
            if subject["kind"] == "catalog":
                done = found["phase"] == "done"
                ends = [subject["new"]] if done else [*ends, subject["new"]]
            journals.append((str(found["started"]), str(subject["catalog"]), ends, subject))
        except (OSError, ValueError, KeyError, TypeError):
            continue
    journals.sort(key=lambda j: j[0], reverse=True)
    # One that was moved away from here is not the catalog that is here now.
    gone = {i for _, i, ends, subject in journals if _left(subject, ends, folder)}
    uid = _uid_at(folder)
    named = [i for _, i, ends, _ in journals if str(folder) in ends] + [
        i for _, i, _, subject in journals if uid and subject.get("uid") == uid
    ]
    return [i for i in named if i not in gone]


def _left(subject: dict, ends: list, folder: Path) -> bool:
    """Whether the journal is of a finished move of the catalog away from `folder`."""
    return ends == [subject.get("new")] and subject["catalog_path"] == str(folder)


def _keep_aside(file: Path, data: bytes) -> Path:
    """A copy under a dated name that no file has yet."""
    stamp = time.strftime("%Y%m%dT%H%M%S", time.gmtime())
    kept = file.with_name(f"{file.name}.damaged-{stamp}-{secrets.token_hex(4)}")
    with os.fdopen(os.open(kept, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as out:
        out.write(data)
        out.flush()
        os.fsync(out.fileno())
    return kept


def _name(name: str) -> str:
    name = name.strip()
    if not name or len(name) > MAX_NAME_CHARS:
        raise InvalidCatalogError(f"name must be 1 to {MAX_NAME_CHARS} characters")
    return name


class Catalogs:
    """`catalogs.json`, read anew for each use, and which catalog this process has open."""

    def __init__(self, home: Path) -> None:
        self.home = home
        self.file = home / "catalogs.json"
        self.open_id = ""
        # What the last start() has to tell the person who started the Studio.
        self.warnings: list[str] = []
        self._lock = threading.RLock()

    def _load(self) -> dict:
        try:
            text = self.file.read_bytes()
        except OSError as exc:  # not the file's content: it is left where it is
            raise CatalogError(f"{self.file} cannot be read: {exc}") from exc
        try:
            data = json.loads(text)
            newer = int(data.get("version", VERSION)) > VERSION
            if not newer:
                _check_list(data)
        except (ValueError, KeyError, TypeError, AttributeError, RecursionError) as exc:
            raise DamagedListError(f"{self.file} cannot be read: {exc}") from exc
        if newer:
            raise CatalogError(f"{self.file} was made by a newer Recce: update the Studio")
        return data

    def _save(self, data: dict) -> None:
        atomic_write(self.file, json.dumps(data, indent=2).encode())

    @staticmethod
    def _catalog(entry: dict) -> Catalog:
        return Catalog(entry["id"], entry["name"], Path(entry["path"]))

    def _entry(self, data: dict, name: str, path: Path) -> dict:
        # After a damaged list the moves still name the old ids.
        known = _journal_ids(self.home, path) if data.get("damaged") else []
        taken = {e["id"] for e in data["catalogs"]}
        new = f"cat-{secrets.token_hex(4)}"
        entry = {"id": next((i for i in known if i not in taken), new), "name": name}
        entry["path"] = str(path)
        data["catalogs"].append(entry)
        return entry

    def _find(self, data: dict, catalog_id: str) -> dict:
        for entry in data["catalogs"]:
            if entry["id"] == catalog_id:
                return entry
        raise UnknownCatalogError(f"no catalog {catalog_id}")

    def all(self) -> list[Catalog]:
        return [self._catalog(e) for e in self._load()["catalogs"]]

    def get(self, catalog_id: str) -> Catalog:
        return self._catalog(self._find(self._load(), catalog_id))

    @property
    def open(self) -> Catalog:
        return self.get(self.open_id)

    def repair(self, projects_dir: Path | None = None) -> None:
        """Keeps a damaged list aside and makes one of the catalogs at their default places.
        The copy is on disk before the list is replaced; no file of the home is taken up
        again, as a first start does."""
        with self._lock:
            if not self.file.is_file():
                return
            try:
                self._load()
                return
            except DamagedListError as exc:
                log.warning("%s", exc)
            folder = (projects_dir or projects_root()).expanduser().absolute()
            self._check_home(folder)
            folder.mkdir(parents=True, exist_ok=True)
            kept = _keep_aside(self.file, self.file.read_bytes())
            data = {"catalogs": [], "migrated_from": str(folder), "damaged": str(kept)}
            data["open"] = self._entry(data, "Default", folder)["id"]
            data["found"] = [str(p) for p in _catalogs_beside(folder, self.home)]
            durable_write(self.file, json.dumps(data, indent=2).encode())
            log.warning("the list of catalogs was damaged: it is kept as %s", kept)

    def damaged(self) -> dict | None:
        """What is said of a damaged list, for as long as the copy of it is kept."""
        data = self._load()
        kept = data.get("damaged")
        if not isinstance(kept, str) or not Path(kept).is_file():
            return None
        message = (
            "The list of catalogs was damaged and is made anew: add what it lacks."
            f" The damaged file is kept at {kept}."
        )
        listed = {e["path"] for e in data["catalogs"]}
        found = [p for p in data.get("found", []) if p not in listed and Path(p).is_dir()]
        if found:
            message += f" Found beside it and not added: {', '.join(found)}."
        return {"kept": kept, "message": message, "found": found}

    def start(self, projects_dir: Path | None = None) -> Catalog:
        """The catalog to open: the one last open. A folder named is added to the list when new.
        The first start of a home takes that folder as the default and moves the Studio's files
        in."""
        with self._lock:
            self.warnings = []
            self.home.mkdir(mode=0o700, parents=True, exist_ok=True)
            self.repair(projects_dir)
            if not self.file.is_file():
                folder = (projects_dir or projects_root()).expanduser().absolute()
                self._check_home(folder)
                folder.mkdir(parents=True, exist_ok=True)
                _copy_studio_files(folder / ".studio", self.home)
                data = {"catalogs": [], "migrated_from": str(folder)}
                entry = self._entry(data, "Default", folder)
                data["open"] = entry["id"]
                self._save(data)
            else:
                if projects_dir is not None:
                    self._seed(projects_dir.expanduser().absolute())
                entry = self._last()
            self.open_id = entry["id"]
            if damaged := self.damaged():
                self.warnings.append(damaged["message"])
            return self._catalog(entry)

    def _seed(self, folder: Path) -> None:
        """Adds a folder named at a later start. Which catalog is open stays as it was."""
        data = self._load()
        entries = data["catalogs"]
        moved = data.get("migrated_from") or (entries[0]["path"] if entries else "")
        state = folder / ".studio"
        if any((state / n).is_file() for n in ("tokens.json", "tls/key.pem")) and not same_folder(
            Path(moved), folder
        ):
            self.warnings.append(
                f"the pairings and certificate in {state} are not used by the home {self.home}"
            )
        if any(same_folder(Path(e["path"]), folder) for e in entries):
            return
        # The start command still names a folder a catalog was moved from: it is not a new one.
        if str(folder) in data.get("moved_from", {}):
            now = data["moved_from"][str(folder)]
            self.warnings.append(
                f"the catalog in {folder} was moved to {now}: start with --projects-dir {now}"
            )
            return
        self._check_home(folder)
        if not folder.is_dir():
            self.warnings.append(f"{folder} is not there: it is not added to the catalogs")
            return
        self._entry(data, folder.name[:MAX_NAME_CHARS] or "Catalog", folder)
        self._save(data)

    def _check_home(self, folder: Path) -> None:
        if _within(self.home, folder):
            raise CatalogError(f"{folder} holds the Studio's home: it cannot be a catalog")

    def _last(self) -> dict:
        data = self._load()
        entries = sorted(data["catalogs"], key=lambda e: e["id"] != data["open"])
        # A missing folder may be a disk not mounted: nothing is made in its place, and it stays
        # the one to return to.
        return next((e for e in entries if Path(e["path"]).is_dir()), entries[0])

    def set_open(self, catalog_id: str) -> Catalog:
        with self._lock:
            data = self._load()
            entry = self._find(data, catalog_id)
            data["open"] = catalog_id
            self._save(data)
            self.open_id = catalog_id
            return self._catalog(entry)

    def rename(self, catalog_id: str, name: str) -> Catalog:
        with self._lock:
            data = self._load()
            entry = self._find(data, catalog_id)
            entry["name"] = _name(name)
            self._save(data)
            return self._catalog(entry)

    def relocate(self, catalog_id: str, old: Path, new: Path) -> None:
        """A moved catalog's folder, recorded durably: the move removes the old one next."""
        with self._lock:
            data = self._load()
            self._find(data, catalog_id)["path"] = str(new)
            moved = data.setdefault("moved_from", {})
            moved.pop(str(new), None)
            moved.update({was: str(new) for was, now in moved.items() if now == str(old)})
            moved[str(old)] = str(new)
            if data.get("migrated_from") == str(old):
                data["migrated_from"] = str(new)
            durable_write(self.file, json.dumps(data, indent=2).encode())

    def create(self, name: str, path: str | None = None, existing: bool = False) -> Catalog:
        """A new, empty catalog, or a catalog folder taken into the list. With `existing`, only
        a folder that holds projects: nothing is made where one is gone."""
        name = _name(name)
        with self._lock:
            data = self._load()
            if path is None:
                # As the Studio UI previews it.
                slug = re.sub(r"[\W_]+", "-", name.lower()).strip("-") or "catalog"
                folder = Path(data["catalogs"][0]["path"]).parent / slug[:80]
            else:
                folder = Path(path).expanduser()
                if not folder.is_absolute():
                    raise InvalidCatalogError("path must be absolute")
            try:
                self._check_free(data, folder)
                if existing and not _holds_projects(folder):
                    raise CatalogError(f"{folder} is not there, or holds no projects any more")
                folder.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                raise CatalogError(f"{folder} cannot be used: {exc.strerror}") from exc
            data.get("moved_from", {}).pop(str(folder), None)
            entry = self._entry(data, name, folder)
            self._save(data)
            return self._catalog(entry)

    def _check_free(self, data: dict, folder: Path) -> None:
        for other in data["catalogs"]:
            taken = Path(other["path"])
            if same_folder(folder, taken):
                raise CatalogError(f"the catalog {other['name']} is already there")
            if _within(folder, taken):
                raise CatalogError(f"{folder} is inside the catalog {other['name']}")
            if _within(taken, folder):
                raise CatalogError(f"{folder} holds the catalog {other['name']}")
        if _within(folder, self.home):
            raise CatalogError(f"{folder} is in the Studio's home")
        self._check_home(folder)
        if folder.exists():
            if not folder.is_dir():
                raise CatalogError(f"{folder} is not a folder")
            if any(e.name not in _KEPT and not _deletable(e) for e in folder.iterdir()):
                raise CatalogError(f"{folder} is not empty and not a catalog")

    def remove(self, catalog_id: str, delete_files: bool = False, confirm: str = "") -> dict:
        """Takes a catalog off the list; with `delete_files`, also deletes what is the
        catalog's in its folder, and the folder when nothing else is left there, and its trees
        in other locations. Answers with what was deleted there and what was left behind."""
        gone: dict[str, list[dict]] = {"deleted": [], "left_behind": []}
        with self._lock:
            data = self._load()
            entry = self._find(data, catalog_id)
            if catalog_id == self.open_id:
                raise CatalogError("this catalog is open: open another one first")
            if delete_files:
                if confirm != entry["name"]:
                    raise CatalogError("confirm with the catalog's exact name")
                folder = Path(entry["path"])
                if _within(self.home, folder):
                    raise CatalogError(f"{folder} holds the Studio's home")
                if any(
                    e is not entry and _within(Path(e["path"]), folder) for e in data["catalogs"]
                ):
                    raise CatalogError(f"{folder} holds another catalog")
                _refuse_protected(folder)
                trees = self._trees(data, entry, folder, gone)
                try:
                    for tree in trees:
                        shutil.rmtree(tree)
                    _delete(folder)
                except OSError as exc:
                    raise CatalogError(f"{folder} could not be deleted: {exc}") from exc
            data["catalogs"].remove(entry)
            self._save(data)
        return gone

    def delete_preview(self, catalog_id: str) -> dict:
        """What deleting the catalog with its files would delete, and what it would leave."""
        with self._lock:
            data = self._load()
            entry = self._find(data, catalog_id)
            folder = Path(entry["path"])
            gone: dict[str, list[dict]] = {"deleted": [], "left_behind": []}
            folders = []
            if folder.is_dir():
                size = 0
                for found in sorted(folder.iterdir()):
                    if _deletable(found):
                        size += _size(found)
                    else:
                        gone["left_behind"].append(
                            {"path": str(found), "why": "not Recce's: it stays"}
                        )
                folders.append({"path": str(folder), "bytes": size, "state": "ok"})
                for tree in self._trees(data, entry, folder, gone):
                    size = next(d["bytes"] for d in gone["deleted"] if d["path"] == str(tree))
                    folders.append({"path": str(tree), "bytes": size, "state": "ok"})
            else:
                folders.append({"path": str(folder), "bytes": None, "state": "missing"})
            said = {"folders": folders, "left_behind": gone["left_behind"]}
            if names := protection(folder)[0]:
                said["protected"] = names
            return said

    @staticmethod
    def _forgotten(folder: Path, gone: dict) -> set[Path]:
        """The catalog's folders on disks it stopped using: said, and never deleted, though
        another kind still lives in one."""
        try:
            entries = forgotten.entries(folder)
        except OSError as exc:
            raise CatalogError(str(exc)) from exc
        out = {}
        for entry in entries:
            out[Path(entry["path"]) / entry["uid"]] = (
                "on a disk this catalog stopped using: not deleted, at"
                f" {entry['path']} if it returns"
            )
        gone["left_behind"] += [{"path": str(p), "why": why} for p, why in out.items()]
        return set(out)

    def _trees(self, data: dict, entry: dict, folder: Path, gone: dict) -> list[Path]:
        """The catalog's own folders in other locations, listed with their sizes before any
        goes. One that is another catalog's, or whose disk is away, is left and said so."""
        try:
            found = layout.trees(folder)
            uid = layout.read_config(folder).uid
        except layout.LocationError as exc:
            raise CatalogError(str(exc)) from exc
        others = [Path(e["path"]) for e in data["catalogs"] if e is not entry]
        shared = any(_uid_at(other) == uid for other in others) if uid else False
        out = []
        dropped = self._forgotten(folder, gone)
        for tree in found:
            if tree.path in dropped:
                continue
            why = None
            if tree.state == "missing":
                why = "not connected"
            elif tree.state == "copy" or shared:
                why = "another copy of this catalog uses it"
            elif tree.state == "moved":
                why = f"it belongs to a catalog that was at {tree.owner}"
            elif any(_within(p, tree.path) for p in (self.home, folder, *others)):
                why = "it holds a catalog or the Studio's home"
            if why:
                gone["left_behind"].append({"path": str(tree.path), "why": why})
                continue
            gone["deleted"].append({"path": str(tree.path), "bytes": _bytes(tree.path)})
            out.append(tree.path)
        return out


def _uid_at(catalog: Path) -> str | None:
    try:
        return layout.read_config(catalog).uid
    except layout.LocationError:
        return None


def _bytes(folder: Path) -> int:
    total = 0
    for where, _, files in os.walk(folder):
        for name in files:
            with contextlib.suppress(OSError):
                total += os.lstat(os.path.join(where, name)).st_size
    return total


def _size(entry: Path) -> int:
    if entry.is_dir() and not entry.is_symlink():
        return _bytes(entry)
    try:
        return entry.lstat().st_size
    except OSError:
        return 0


def _delete(folder: Path) -> None:
    if not folder.is_dir():
        return
    for entry in list(folder.iterdir()):
        if not _deletable(entry):
            continue
        if entry.is_symlink() or not entry.is_dir():
            entry.unlink()
        else:
            shutil.rmtree(entry)
    # A link to a catalog is the person's own arrangement: it and its target stay.
    if not folder.is_symlink() and not any(folder.iterdir()):
        folder.rmdir()
