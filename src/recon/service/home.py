"""The Studio's home and its list of catalogs (ADR-0004).

The home holds what belongs to the install: the certificate (`tls/`), phone pairings, the Recce
server links, workflows, develop presets, notices, the marker-sheet counter and `catalogs.json`.
A catalog is a folder of projects; one is open at a time.

A home without `catalogs.json` is a first start: the projects folder becomes the catalog
"Default" and the Studio's files under its `.studio/` are copied here. The list is written last,
so an interrupted move runs again.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import secrets
import shutil
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import IO

from recon.project import forgotten, layout
from recon.project.moves import durable_write
from recon.project.store import atomic_write, projects_root, workflow_ref

MAX_NAME_CHARS = 200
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
    nothing is opened or migrated."""
    out = []
    for child in sorted(folder.iterdir()):
        if child.name.startswith(".") or not is_project(child):
            continue
        try:
            meta = json.loads((child / "recce" / "project.json").read_text())
            out.append((meta["name"], workflow_ref(meta.get("workflow"))["id"]))
        except (OSError, ValueError, KeyError, TypeError):
            continue  # as the project list does
    return out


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
            data = json.loads(self.file.read_text())
            for entry in data["catalogs"]:
                str(entry["id"]), str(entry["name"]), str(entry["path"])
            str(data["open"])
            newer = int(data.get("version", VERSION)) > VERSION
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            raise CatalogError(f"{self.file} cannot be read; repair or remove it: {exc}") from exc
        if newer:
            raise CatalogError(f"{self.file} was made by a newer Recce: update the Studio")
        return data

    def _save(self, data: dict) -> None:
        atomic_write(self.file, json.dumps(data, indent=2).encode())

    @staticmethod
    def _catalog(entry: dict) -> Catalog:
        return Catalog(entry["id"], entry["name"], Path(entry["path"]))

    @staticmethod
    def _entry(data: dict, name: str, path: Path) -> dict:
        entry = {"id": f"cat-{secrets.token_hex(4)}", "name": name, "path": str(path)}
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

    def start(self, projects_dir: Path | None = None) -> Catalog:
        """The catalog to open: the one last open. A folder named is added to the list when new.
        The first start of a home takes that folder as the default and moves the Studio's files
        in."""
        with self._lock:
            self.warnings = []
            self.home.mkdir(mode=0o700, parents=True, exist_ok=True)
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

    def create(self, name: str, path: str | None = None) -> Catalog:
        """A new, empty catalog, or a catalog folder taken into the list."""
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
            return {"folders": folders, "left_behind": gone["left_behind"]}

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
