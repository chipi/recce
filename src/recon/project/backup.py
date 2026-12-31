"""A catalog as one zip, written as a stream (ADR-0040): a folder a project, each as a project's
export, then the workflows the person made and `READ ME.txt`.

Nothing is opened for writing and no project is migrated, so a read-only catalog backs up. Each
project's records are copied through SQLite's backup into memory when its turn comes, and its
files are listed after that: a photograph that arrives meanwhile cannot make a record without its
file. What is missing or damaged is named, and the archive goes on; a disk that goes away ends
it, so that what was saved does not open.
"""

import contextlib
import errno
import hashlib
import json
import os
import sqlite3
import stat
import time
import zipfile
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path
from typing import NamedTuple

from recon.project import layout
from recon.project.store import (
    BUSY_TIMEOUT_S,
    MISSING_RECORD,
    VIEW_COPIES,
    ProjectError,
    ProjectStore,
    is_record,
    is_temporary,
    needed_files,
    now_iso,
)
from recon.safe import UnsafeNameError, safe_name

EVERYTHING, LEAN = "everything", "lean"
READ_ME = "READ ME.txt"
TITLE = "Recce catalog backup"
# A space: a project's folder name has none, so these never meet.
SETTINGS = "Studio settings"
CATALOG_DB = "recce/catalog.sqlite3"
_RECONSTRUCTIONS = "recce/reconstructions/"
_CHUNK = 1 << 20
# Deflated: text and uncompressed geometry. All else is stored as it is.
_DEFLATED = (".json", ".txt", ".log", ".csv", ".obj", ".mtl", ".ply", ".sqlite3", ".db", ".xml")
_DATABASES = (".sqlite3", ".db")
_SIDECARS = ("-wal", "-shm", "-journal")
# Bytes a file costs in the zip beside its own, its name counted twice apart.
_PER_FILE = 180
NAMED = 200  # lines of each list kept for the page; `READ ME.txt` holds them all


class BackupError(Exception):
    """The catalog cannot be backed up now; the message says why."""


class _Records(NamedTuple):
    database: bytes
    needed: dict
    videos: dict
    kept: set[str]


class _Sink:
    """What zipfile writes into: it cannot seek, so sizes and checksums follow each file."""

    def __init__(self) -> None:
        self.parts: list[bytes] = []
        self.size = 0

    def write(self, data) -> int:
        self.parts.append(bytes(data))
        self.size += len(data)
        return len(data)

    def flush(self) -> None:
        pass

    def take(self) -> bytes:
        data = b"".join(self.parts)
        self.parts.clear()
        self.size = 0
        return data


def project_folders(catalog: Path) -> list[Path]:
    """The catalog's projects, those that cannot be opened among them; its trash is not."""
    if not catalog.is_dir():
        return []
    return [
        child
        for child in sorted(catalog.iterdir())
        if not child.name.startswith(".")
        and any((child / "recce" / n).is_file() for n in ("project.json", "catalog.sqlite3"))
    ]


def require_there(catalog: Path) -> None:
    """Originals are always in a backup, and a pass's results may be the only copy."""
    if not catalog.is_dir():
        raise BackupError("the catalog's folder is not there: connect the disk")
    shared = layout.of_catalog(catalog)
    try:
        for kind in ("originals", "results"):
            shared.require(kind)
    except layout.LocationError as exc:
        raise BackupError(str(exc)) from exc


def _read(database: Path) -> sqlite3.Connection:
    uri = f"{database.absolute().as_uri()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=BUSY_TIMEOUT_S)
    try:
        conn.execute("select count(*) from sqlite_master").fetchone()
    except sqlite3.OperationalError:
        conn.close()
        if Path(f"{database}-wal").exists():
            raise
        # A read-only disk: the write-ahead log's own files cannot be made, and none is there.
        conn = sqlite3.connect(f"{uri}&immutable=1", uri=True)
    return conn


def _copy(database: Path) -> sqlite3.Connection:
    """The database as it is now, in memory."""
    memory = sqlite3.connect(":memory:")
    try:
        with closing(_read(database)) as held:
            held.backup(memory)
        if memory.execute("pragma quick_check(1)").fetchone()[0] != "ok":
            raise sqlite3.DatabaseError("damaged")
    except BaseException:
        memory.close()
        raise
    return memory


def _records_of(database: Path, lean: bool) -> tuple[bytes, dict, dict, set[str], int, bool]:
    """A project's catalog for the archive: its bytes, the photographs' files with what is
    recorded of each, its videos, the reconstructions whose files go in, the photographs, and
    whether a pass was running. What names a share or a paired phone is taken out, and what was
    under way is closed: nothing of it goes on where the backup is brought back."""
    with closing(_copy(database)) as conn:
        passing = conn.execute(
            "select 1 from reconstructions where kind = 'full' and status = 'running'"
        ).fetchone()
        conn.execute("delete from shares")
        conn.execute("update runs set notes = null where notes like 'pairing:%'")
        conn.execute("update history set client = null where who = 'phone'")
        conn.execute("update runs set ended_at = ? where ended_at is null", (now_iso(),))
        conn.execute(
            "update jobs set state = 'failed', error = 'not finished when the backup was made'"
            " where state in ('queued', 'running')"
        )
        kept = {
            r[0]
            for r in conn.execute("select id from reconstructions where status is not 'running'")
        }
        if lean:
            conn.execute("update reconstructions set status = 'lost'")
        else:
            conn.execute("update reconstructions set status = 'lost' where status = 'running'")
        conn.commit()
        conn.execute("vacuum")  # what was deleted must not stay in the file's free pages
        needed = needed_files(conn)
        videos = {}
        for run, header in conn.execute("select id, header from runs"):
            try:
                video = json.loads(header or "{}").get("video")
                videos[f"runs/{run}/{video['file']}"] = video["sha256"]
            except (ValueError, TypeError, KeyError, AttributeError):
                continue
        photographs = conn.execute("select count(*) from photos").fetchone()[0]
        return conn.serialize(), needed, videos, kept, photographs, passing is not None


def _roots(lay: layout.Layout) -> dict[str, Path]:
    return {kind: lay.root(kind) for kind in (*layout.KINDS, "catalog")}


def _walk(lay: layout.Layout, errors: list[OSError]) -> Iterator[tuple[str, Path]]:
    """(logical path, path) of every file of a project, wherever its parts lie."""
    roots = _roots(lay)
    for root in dict.fromkeys(roots.values()):
        if not root.is_dir():
            continue
        for where, _, names in os.walk(root, onerror=errors.append):
            for name in names:
                path = Path(where) / name
                found = path.relative_to(root).as_posix()
                if roots[layout.kind_of(found)] == root:
                    yield found, path


def _never(relative: str) -> bool:
    """Trash, what the Studio makes again on demand, and what is being written."""
    name = relative.rpartition("/")[2]
    return (
        relative.startswith((".trash/", "recce/renditions/"))
        or relative == MISSING_RECORD
        or name == ".DS_Store"
        or name.endswith(_SIDECARS)
        or is_temporary(name)
        or (name in VIEW_COPIES and relative.startswith(_RECONSTRUCTIONS))
    )


def _lean_skips(relative: str) -> bool:
    if is_record(relative):  # by it a result can be made again (ADR-0042)
        return False
    return relative.startswith((_RECONSTRUCTIONS, "recce/thumbs/"))


def contents(catalog: Path) -> dict:
    """What a backup of the catalog holds and about how large each choice is."""
    require_there(catalog)
    sizes = {EVERYTHING: 0, LEAN: 0}
    projects, photographs = 0, 0
    for folder in project_folders(catalog):
        projects += 1
        try:
            meta = json.loads((folder / "recce" / "project.json").read_bytes())
            lay = layout.of_project(folder, safe_name(meta["id"], what="the project's id"))
            with closing(_read(folder / CATALOG_DB)) as conn:
                photographs += conn.execute("select count(*) from photos").fetchone()[0]
        except (OSError, ValueError, KeyError, TypeError, sqlite3.Error):
            lay = layout.Layout(catalog, folder)
        for relative, path in _walk(lay, []):
            if _never(relative):
                continue
            try:
                size = path.stat().st_size
            except OSError:
                continue
            size += _PER_FILE + 2 * len(f"{folder.name}/{relative}".encode())
            sizes[EVERYTHING] += size
            if not _lean_skips(relative):
                sizes[LEAN] += size
    return {
        "projects": projects,
        "photographs": photographs,
        EVERYTHING: {"bytes": sizes[EVERYTHING]},
        LEAN: {"bytes": sizes[LEAN]},
    }


class Backup:
    """One backup being written. `missing`, `damaged` and `left_out` fill as it goes."""

    def __init__(
        self, catalog: Path, name: str, lean: bool, settings: list[tuple[str, bytes]] = ()
    ) -> None:
        self.catalog, self.name, self.lean = catalog, name, lean
        self.settings = list(settings)
        self.projects = self.photographs = self.sent = 0
        self.missing: list[str] = []
        self.damaged: list[str] = []
        self.left_out: list[str] = []
        self.complete = False
        self._sink = _Sink()

    def chunks(self) -> Iterator[bytes]:
        require_there(self.catalog)
        sink = self._sink
        with zipfile.ZipFile(sink, "w", allowZip64=True) as z:
            taken = {SETTINGS.casefold(), READ_ME.casefold()}
            for folder in project_folders(self.catalog):
                top, n = folder.name, 2
                # macOS and Windows would merge two folders that differ in case alone.
                while top.casefold() in taken:
                    top, n = f"{folder.name}-{n}", n + 1
                taken.add(top.casefold())
                yield from self._project(z, top, folder)
                require_there(self.catalog)  # gone meanwhile: a broken download, not a backup
            for name, data in self.settings:
                z.writestr(f"{SETTINGS}/{name}", data)
            z.writestr(READ_ME, self._read_me().encode())
        yield self._take()
        self.complete = True

    def _take(self) -> bytes:
        data = self._sink.take()
        self.sent += len(data)
        return data

    def _flush(self) -> Iterator[bytes]:
        if self._sink.size >= _CHUNK:
            yield self._take()

    def _project(self, z: zipfile.ZipFile, top: str, folder: Path) -> Iterator[bytes]:
        try:
            meta = json.loads((folder / "recce" / "project.json").read_bytes())
            project_id = safe_name(meta["id"], what="the project's id")
            label = str(meta.get("name") or top)
            lay = layout.of_project(folder, project_id)
            database, needed, videos, kept, photographs, passing = _records_of(
                folder / CATALOG_DB, self.lean
            )
        except (OSError, ValueError, KeyError, TypeError, sqlite3.Error) as exc:
            yield from self._as_it_is(z, top, folder, exc)
            return
        self.projects += 1
        self.photographs += photographs
        if passing:
            self.left_out.append(f"{label}: a pass was running; what it was making is not in here")
        records = _Records(database, needed, videos, kept)
        yield from self._held(z, top, folder, lay, label, records)
        if not folder.is_dir():
            self.left_out.append(f"{label}: it was deleted while the backup was made")

    def _held(self, z, top: str, folder: Path, lay, label: str, records) -> Iterator[bytes]:
        """The project's files, then what is wrong with any of them."""
        errors: list[OSError] = []
        held = dict(_walk(lay, errors))
        held[CATALOG_DB] = folder / CATALOG_DB
        needed, videos = records.needed, records.videos
        wrong: list[dict] = []
        written: set[str] = set()
        for relative in sorted(held):
            if not self._goes_in(relative, records.kept):
                continue
            member = f"{top}/{relative}"
            if relative == CATALOG_DB:
                yield from self._bytes(z, member, records.database)
                continue
            expected = needed.get(relative, {}).get("sha256") or videos.get(relative)
            found = yield from self._file(z, member, held[relative], lay, relative, label)
            if found is None:
                continue
            written.add(relative)
            if expected and found != expected:
                self.damaged.append(f"{label}: {relative} is not what was recorded (damaged)")
                if relative in needed:
                    wrong.append(needed[relative] | {"found_sha256": found})
        wrong += self._gone(label, records, written)
        for error in errors:
            self.left_out.append(f"{label}: a folder cannot be read: {error.strerror}")
        if wrong:
            said = json.dumps({"files": wrong}, indent=1).encode()
            yield from self._bytes(z, f"{top}/{MISSING_RECORD}", said)

    def _gone(self, label: str, records, written: set[str]) -> list[dict]:
        lacking = sorted((records.needed.keys() | records.videos.keys()) - written)
        self.missing.extend(f"{label}: {relative} is missing" for relative in lacking)
        return [records.needed[r] for r in lacking if r in records.needed]

    def _goes_in(self, relative: str, kept: set[str]) -> bool:
        if _never(relative) or (self.lean and _lean_skips(relative)):
            return False
        return not relative.startswith(_RECONSTRUCTIONS) or relative.split("/")[2] in kept

    def _as_it_is(self, z, top: str, folder: Path, why: Exception) -> Iterator[bytes]:
        """A project whose records cannot be read: its files, so that no original is lost."""
        self.left_out.append(
            f"{top}: its records cannot be read ({type(why).__name__}); its files are in here as"
            " they are, and it cannot be imported as a project"
        )
        self.projects += 1
        try:
            meta = json.loads((folder / "recce" / "project.json").read_bytes())
            lay = layout.of_project(folder, safe_name(meta["id"], what="the project's id"))
        except (OSError, ValueError, KeyError, TypeError):
            lay = layout.Layout(self.catalog, folder)
        errors: list[OSError] = []
        for relative, path in sorted(_walk(lay, errors)):
            name = relative.rpartition("/")[2]
            if relative.startswith(".trash/") or is_temporary(name):
                continue
            yield from self._file(z, f"{top}/{relative}", path, lay, relative, top)

    def _member(self, name: str, mtime: float) -> zipfile.ZipInfo:
        when = time.localtime(mtime)[:6]
        info = zipfile.ZipInfo(name, when if 1980 <= when[0] <= 2107 else (1980, 1, 1, 0, 0, 0))
        info.external_attr = (stat.S_IFREG | 0o644) << 16
        if name.lower().endswith(_DEFLATED):
            info.compress_type = zipfile.ZIP_DEFLATED
            # The fastest level: geometry gains little from more, and a disk waits for it.
            level = "compress_level" if hasattr(info, "compress_level") else "_compresslevel"
            setattr(info, level, 1)
        return info

    def _bytes(self, z, name: str, data: bytes) -> Iterator[bytes]:
        with z.open(self._member(name, time.time()), "w", force_zip64=True) as member:
            for at in range(0, len(data), _CHUNK):
                member.write(data[at : at + _CHUNK])
                yield from self._flush()
        yield from self._flush()

    def _file(self, z, name: str, path: Path, lay, relative: str, label: str):
        """One file into the archive; its sha256 as it was written, None when it was not."""
        try:
            kind = layout.kind_of(relative)
            if path.is_symlink() and lay.root(kind).resolve() not in path.resolve().parents:
                self.left_out.append(f"{label}: {relative} is a link out of the project")
                return None
            if path.name.endswith(_DATABASES) and any(
                Path(f"{path}{s}").exists() for s in _SIDECARS
            ):
                with closing(_copy(path)) as copied:
                    data = copied.serialize()
                yield from self._bytes(z, name, data)
                return hashlib.sha256(data).hexdigest()
            found = path.stat()
            if not stat.S_ISREG(found.st_mode):
                return None
            source = path.open("rb")
        except FileNotFoundError:
            require_there(self.catalog)  # a disk that went away is no missing file
            return None
        except (OSError, sqlite3.Error, UnsafeNameError) as exc:
            require_there(self.catalog)
            self.left_out.append(f"{label}: {relative} cannot be read ({type(exc).__name__})")
            return None
        digest = hashlib.sha256()
        with source, z.open(self._member(name, found.st_mtime), "w", force_zip64=True) as member:
            while True:
                try:
                    chunk = source.read(_CHUNK)
                except OSError as exc:
                    require_there(self.catalog)
                    self.damaged.append(f"{label}: {relative} broke off: {exc.strerror}")
                    break
                if not chunk:
                    break
                member.write(chunk)
                digest.update(chunk)
                yield from self._flush()
        yield from self._flush()
        return digest.hexdigest()

    def _read_me(self) -> str:
        def listed(title: str, lines: list[str]) -> list[str]:
            return [title, *(f"- {line}" for line in lines), ""] if lines else []

        results = (
            "- not the results of passes (models, point clouds, splats): a new pass makes them"
            " again, and measurements made on a model show again only on its pass. What each"
            " pass was made with is in here (made_with.json)"
            if self.lean
            else "- the results of passes, with their models and measurements"
        )
        holds = "without what can be made again" if self.lean else "everything"
        lines = [
            TITLE,
            "",
            f"Catalog: {self.name}",
            f"Made: {now_iso()}",
            f"Holds: {holds}; {self.projects} projects, {self.photographs} photographs",
            "",
            "What this is",
            "A copy of one Recce catalog. Each folder here is one project.",
            "",
            "What is in it",
            "- every original: photographs, depth maps, videos",
            "- each project's records: passes, settings, measurements and scale",
            results,
            f'- the workflows you made that a project uses, under "{SETTINGS}"',
            "",
            "What is not in it",
            "- projects and photographs in the trash",
            "- viewing copies and previews: the Studio makes them again",
            "- uploads that have not finished",
            "- share links",
            "- tokens, keys, paired phones, linked servers and render nodes: set these up again",
            "",
            "How to bring it back",
            '1. In the Studio, open Settings, "Catalogs and storage".',
            '2. On the catalog that takes the projects, choose "Import a backup".',
            "3. Choose this zip file as it is. Do not unpack it first.",
            "A project that the catalog has already is left as it is.",
            "For one project alone: unpack the zip, compress that one folder, and use",
            '"Import" on the Projects page.',
            "",
            "Keep this file safe: photographs can say where they were taken.",
            "",
            *listed("Missing: these files were not there", self.missing),
            *listed("Damaged: these files differ from what was recorded", self.damaged),
            *listed("Left out", self.left_out),
        ]
        return "\r\n".join(lines)


# Bringing one back


def _top_folders(z: zipfile.ZipFile) -> list[str]:
    found = {}
    for info in z.infolist():
        top, _, rest = info.filename.partition("/")
        if rest in (CATALOG_DB, "recce/project.json"):
            found[top] = None
    return list(found)


def read_small(z: zipfile.ZipFile, name: str) -> bytes:
    """A member that is read whole: refused above 4 MB."""
    info = z.getinfo(name)
    if info.file_size > 4 << 20:
        raise BackupError(f"{name[:100]} is too large")
    with z.open(info) as member:
        return member.read(4 << 20)


def settings_of(z: zipfile.ZipFile, kind: str) -> Iterator[dict]:
    """The workflows or develop presets the backup holds; a damaged one is passed over."""
    for name in z.namelist():
        if name.startswith(f"{SETTINGS}/{kind}/") and name.endswith(".json"):
            try:
                yield json.loads(read_small(z, name))
            except (BackupError, ValueError, OSError, zipfile.BadZipFile, RuntimeError):
                continue


@contextlib.contextmanager
def opened(archive: Path) -> Iterator[zipfile.ZipFile]:
    """The zip, checked to be a backup of a catalog."""
    try:
        z = zipfile.ZipFile(archive)
    except (zipfile.BadZipFile, ValueError, NotImplementedError) as exc:
        raise BackupError(
            "this is not a whole zip file: a download that was cut off does not open"
        ) from exc
    with z:
        try:
            said = read_small(z, READ_ME)
        except (KeyError, zipfile.BadZipFile, RuntimeError) as exc:
            raise BackupError(_NOT_ONE) from exc
        if not said.startswith(TITLE.encode()):
            raise BackupError(_NOT_ONE)
        yield z


_NOT_ONE = (
    "this is not a backup of a catalog; for one project's export use Import on the Projects page"
)


def restore(store: ProjectStore, z: zipfile.ZipFile) -> list[dict]:
    """The backup's projects into `store`, each by the project import and its checks. One that
    the catalog has already is left as it is."""
    projects, damaged = store.survey()
    there = {p.id for p in projects} | {d.id for d in damaged}
    out: list[dict] = []
    full = False
    for top in _top_folders(z):
        row = {"folder": top, "name": top, "state": "refused", "detail": ""}
        out.append(row)
        if full:
            row["detail"] = "not tried: the disk is full"
            continue
        try:
            meta = json.loads(read_small(z, f"{top}/recce/project.json"))
            row["name"] = str(meta["name"])
            if str(meta["id"]) in there:
                row["state"] = "already_there"
                continue
            store.import_archive(z, top=top)
        except (BackupError, ProjectError) as exc:
            row["detail"] = str(exc)
        except (KeyError, ValueError, TypeError, zipfile.BadZipFile, RuntimeError):
            row["detail"] = "its record (recce/project.json) cannot be read"
        except OSError as exc:
            full = exc.errno == errno.ENOSPC
            row["detail"] = "the disk is full" if full else f"it cannot be written: {exc.strerror}"
        else:
            row["state"] = "imported"
    return out
