"""Projects on disk: a folder per project, a SQLite catalog per project.

The layout is RC-03 section 3: originals under `runs/<run>/`, Recce's own work under `recce/`.
The catalog holds the index; `images.json` in a run folder is the capture-set record and is
rewritten from it, so a lost catalog can be rebuilt from the files.
"""

import contextlib
import errno
import hashlib
import json
import logging
import lzma
import os
import re
import secrets
import shutil
import sqlite3
import threading
import zipfile
import zlib
from collections.abc import Iterator, MutableSequence
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

from recon import limits
from recon.capture_set import sha256_file
from recon.project import imported, inventory, layout, measure, shapes
from recon.project.archive import unpack
from recon.safe import UnsafeNameError, resolve_within, safe_name

log = logging.getLogger("recon.project")
# What a hostile or damaged archive can raise while it is unpacked and read.
_ARCHIVE_FAULTS = (
    ValueError, KeyError, TypeError, AttributeError, RecursionError, EOFError, RuntimeError,
    zipfile.BadZipFile, zlib.error, lzma.LZMAError, sqlite3.Error,
)  # fmt: skip

# 2: the inventory table (RFC-0022); 3: the photograph list's columns; 4: measurements and scale;
# 5: the files a folder import has taken in, and the photographs deleted; 6: measured shapes,
# which a project says only while it holds one (ADR-0054)
PROJECT_SCHEMA = 6
BASE_SCHEMA = 5
# How long a connection waits for another one's write before it gives up.
BUSY_TIMEOUT_S = 30.0
HISTORY_LIMIT = 50
_ID_ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"

_SCHEMA = """
create table if not exists runs (
  id text primary key, folder text not null, kind text not null, device text,
  started_at text not null, ended_at text, notes text, pose_convention text, header text
);
create table if not exists photos (
  run text not null, id text not null, idx integer not null, sha256 text not null,
  format text, lossy integer, width integer, height integer, taken_at text, sensor text,
  depth_file text, confidence_file text, record text not null,
  flag text, name text, taken text, bytes integer,
  primary key (run, id)
);
create table if not exists priors (
  run text not null, photo text not null, position text, quaternion text, frame text,
  source text, sigma text, tracking_state text,
  primary key (run, photo)
);
create table if not exists reconstructions (
  id text primary key, kind text not null, recipe text, recipe_version text, parent text,
  status text not null, created_at text not null, folder text not null
);
create table if not exists jobs (
  id text primary key, kind text not null, state text not null, progress real not null,
  result text, error text, created_at text not null, server text, stages text, workflow text
);
create table if not exists shares (
  id text primary key, url text not null, kind text not null, created_at text not null,
  reconstruction text, revoked_at text, server text, expires_at text
);
create table if not exists history (
  id integer primary key autoincrement, at text not null, who text, client text, what text
);
"""

# Columns added after the first catalogs were made: table -> column -> declaration. A migration
# adds a column here and nowhere else: `_add_columns` is what survives another process adding it.
_ADDED_COLUMNS = {
    "inventory": {"source_frame": "integer", "was": "text"},
    "imported_files": {"edge_sha256": "text", "edge_version": "integer"},
    "deleted_photos": {"edge_sha256": "text", "edge_version": "integer"},
    "photos": {"flag": "text", "name": "text", "taken": "text", "bytes": "integer"},
    "jobs": {"stages": "text", "server_job": "text", "workflow": "text", "warnings": "text"},
    "shares": {"revoked_at": "text", "server": "text", "expires_at": "text"},
}
# The list's columns of a photograph stored before them, from its record alone. An import's
# capture time is in its file only and is filled later (recon.service.library_api).
_FILL_COLUMNS = (
    "update photos set name = coalesce(json_extract(record, '$.source_name'), id)"
    " where name is null",
    "update photos set bytes = json_extract(record, '$.bytes') where bytes is null",
    "update photos set taken = strftime('%Y-%m-%dT%H:%M:%SZ',"
    " json_extract(record, '$.wall_ns') / 1000000000, 'unixepoch')"
    " where taken is null and json_extract(record, '$.wall_ns') > 0",
)
# What a project made before workflows was made with.
DEFAULT_WORKFLOW = {"id": "iphone", "version": 1}
_picture_lock = threading.Lock()
# Projects whose first photograph is stored and whose workflow is about to be chosen from it: a
# project opened in that moment has photographs and no workflow, as one from an older Recce has.
_settling: set[Path] = set()


def _texts(stored: str | None) -> list[str]:
    """A column holding a list of text; one that came in with an archive may hold anything."""
    try:
        found = json.loads(stored or "[]")
    except ValueError:
        return []
    return [t for t in found if isinstance(t, str)] if isinstance(found, list) else []


_migrated: set[tuple[str, int]] = set()
_migrated_lock = threading.Lock()


class ProjectError(Exception):
    """A project, run or job is missing, or the request does not fit its state."""


def new_id(prefix: str) -> str:
    return f"{prefix}-" + "".join(secrets.choice(_ID_ALPHABET) for _ in range(6))


def now_iso() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def projects_root() -> Path:
    return Path(os.environ.get("RECCE_PROJECTS_DIR", "~/Recce")).expanduser()


_TEMPORARY = re.compile(r"\..+\.[0-9a-f]{8}\.tmp")
# The copies made only to be drawn, of the dense mesh and the splat: made again when asked for, so
# an export does not carry them.
VIEW_COPIES = ("mesh_dense_view.glb", "splat_view.ply")
# What a pass was made with, beside it (ADR-0042).
MADE_WITH_FILE = "made_with.json"


def is_temporary(name: str) -> bool:
    """A write in progress (`atomic_write`): it is renamed away meanwhile."""
    return _TEMPORARY.fullmatch(name) is not None


def atomic_write(path: Path, data: bytes, mode: int = 0o666) -> None:
    """`data` under `path`, whole or not at all, after a power cut too: the bytes are on the
    drive before they take the name, and the name before this returns."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
        with os.fdopen(fd, "wb") as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    flush(path.parent)


def flush(path: Path) -> None:
    """A file's bytes, or a folder's entries, out of this process's caches to the drive. macOS
    leaves them in the drive's own cache: the durable catalog commit that follows empties it
    (F_FULLFSYNC), once for all of them."""
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        if path.is_dir():  # a system that does not open folders
            return
        raise
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def write_original(path: Path, data: bytes) -> None:
    """A file that is the only copy once its sender deletes theirs."""
    atomic_write(path, data)
    flush(path)


PROTECTED = "Protected: switch protection off first"


class ProtectedError(ProjectError):
    """The project is protected: what would lose its data by one action is refused."""


class CopyMismatchError(Exception):
    """A copy read back from disk is not what was written; it has been removed."""


def _import_summary(header: str | None) -> dict:
    """What an import recorded in its run's header, and the capture times that made its run;
    empty for any other run."""
    said = json.loads(header or "{}")
    found = said.get("import")
    if not isinstance(found, dict):
        return {}
    return {"import": found} | {k: said[k] for k in ("captured", "undated") if k in said}


def _taken(record: dict) -> str | None:
    """A new photograph's capture time: the import's reading of the file, else the phone's clock.
    Empty when the sender knows none; None leaves it to be read from the file."""
    if isinstance(record.get("taken"), str):
        return record["taken"]
    for key in ("wall_ns", "timestamp_ns"):
        ns = record.get(key)
        # Below this it is a clock that counts from a boot, not from 1970.
        if type(ns) is int and ns > 10**18:
            with contextlib.suppress(OverflowError, ValueError, OSError):
                return datetime.fromtimestamp(ns / 1e9, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    return ""


def workflow_ref(found: object) -> dict:
    if (
        isinstance(found, dict)
        and isinstance(found.get("id"), str)
        and type(found.get("version")) is int
    ):
        return {"id": found["id"], "version": found["version"]}
    return dict(DEFAULT_WORKFLOW)


def workflow_of(meta: dict) -> dict | None:
    """The workflow a project's record says; None while its first photographs are still to choose
    it. That is written as a null, which an older Recce reads as the default: a record without the
    key is a project from before workflows."""
    if "workflow" in meta and meta["workflow"] is None:
        return None
    return workflow_ref(meta.get("workflow"))


class DamagedProjectError(ProjectError):
    """A project that cannot be opened: the message says why, in words a person can act on.
    Nothing is written into it."""

    def __init__(self, reason: str, path: Path, name: str = "", project_id: str = "") -> None:
        self.reason, self.path = reason, path
        self.name = name or path.name
        self.id = project_id or "damaged-" + re.sub(r"[^A-Za-z0-9._-]+", "-", path.name)
        super().__init__(f"the project {self.name} cannot be opened: {reason}")


_RESTORE = "restore its folder from a backup, or import an export of it"
_SQLITE_HEADER = b"SQLite format 3\x00"


def _header_fault(database: Path) -> str | None:
    """What the first bytes say; cheap enough to ask at every open."""
    try:
        with database.open("rb") as held:
            head = held.read(len(_SQLITE_HEADER))
    except FileNotFoundError:
        return None
    except OSError as exc:
        return f"its catalog cannot be read ({exc.strerror})"
    if head == _SQLITE_HEADER:
        return None
    return f"its catalog is damaged: {_RESTORE}"


def _integrity_fault(database: Path) -> str | None:
    """SQLite's own check, on a connection that can write nothing."""
    uri = f"{database.absolute().as_uri()}?mode=ro"
    if not Path(f"{database}-wal").exists():
        uri += "&immutable=1"  # nothing to replay: not even the log's own files are made
    try:
        with closing(sqlite3.connect(uri, uri=True, timeout=BUSY_TIMEOUT_S)) as conn:
            if conn.execute("pragma quick_check(1)").fetchone()[0] != "ok":
                return f"its catalog is damaged: {_RESTORE}"
            tables = {r[0] for r in conn.execute("select name from sqlite_master")}
    except sqlite3.OperationalError:
        return None  # busy, or a read-only folder: nothing is known to be wrong
    except sqlite3.DatabaseError:
        return f"its catalog is damaged: {_RESTORE}"
    return None if {"runs", "photos"} <= tables else f"its catalog is damaged: {_RESTORE}"


class MissingCatalogError(ProjectError):
    """The projects folder is not there; nothing is made in its place."""


def _add_columns(conn: sqlite3.Connection) -> None:
    for table, columns in _ADDED_COLUMNS.items():
        have = {r["name"] for r in conn.execute(f"pragma table_info({table})")}
        for name, decl in columns.items():
            if name in have:
                continue
            try:
                conn.execute(f"alter table {table} add column {name} {decl}")
            except sqlite3.OperationalError as exc:
                # Another process opened the same catalog and added it first.
                if "duplicate column" not in str(exc):
                    raise


class Project:
    def __init__(self, path: Path) -> None:
        self.path = path
        try:
            meta = json.loads((path / "recce" / "project.json").read_text())
            self.id: str = str(meta["id"])
            self.name: str = str(meta["name"])
            self.created_at: str = meta["created_at"]
            schema = int(meta.get("project", 1))
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            raise DamagedProjectError(
                f"its record (recce/project.json) is damaged: {_RESTORE}", path
            ) from exc
        if schema > PROJECT_SCHEMA:
            why = "it was made by a newer Recce: update the Studio"
            raise DamagedProjectError(why, path, self.name, self.id)
        # The catalog's own fields (owner, 2026-12-24): tags to sort by, and archived to close a
        # project without deleting it.
        self.tags: list[str] = list(meta.get("tags") or [])
        self.archived: bool = bool(meta.get("archived", False))
        # The owner's switch against losing it by one action (owner, 2026-12-26).
        self.protected: bool = bool(meta.get("protected", False))
        self.workflow: dict | None = workflow_of(meta)
        # The render node its passes run on, as `{"key", "name"}`; None: Automatic (ADR-0059).
        found = meta.get("runs_on")
        self.runs_on: dict | None = (
            found if isinstance(found, dict) and found.keys() >= {"key", "name"} else None
        )
        self.picture_pinned: bool = bool(meta.get("picture_pinned", False))
        self.layout = layout.of_project(path, self.id)
        self.catalog_layout = layout.of_catalog(self.layout.catalog)
        self._lock = threading.Lock()
        self._migrate()
        if self.workflow is None:
            self._keep_default()

    def _keep_default(self) -> None:
        """A project with photographs and no workflow got them from an older Recce, which ran it
        on the default: it stays there."""
        with _picture_lock:
            if self.path.resolve() in _settling:
                return
        with contextlib.suppress(OSError, sqlite3.Error):
            if self.catalog_path.is_file() and self.photo_count():
                self.choose_workflow(DEFAULT_WORKFLOW)

    @contextmanager
    def first_photographs(self) -> Iterator[None]:
        """Held from before a first photograph is stored until its workflow is chosen, so that
        nothing that opens the project in between settles it on the default."""
        key = self.path.resolve()
        with _picture_lock:
            mine = self.workflow is None and key not in _settling
            if mine:
                _settling.add(key)
        try:
            yield
        finally:
            if mine:
                with _picture_lock:
                    _settling.discard(key)

    def choose_workflow(self, ref: dict) -> bool:
        """The workflow of a project that has none yet; False when it has one by now."""
        path = self.recce_dir / "project.json"
        with _picture_lock:
            meta = json.loads(path.read_text())
            if (found := workflow_of(meta)) is not None:
                self.workflow = found
                return False
            meta["workflow"] = self.workflow = workflow_ref(ref)
            atomic_write(path, json.dumps(meta, indent=2).encode())
        return True

    def set_runs_on(self, node: dict | None) -> None:
        path = self.recce_dir / "project.json"
        with _picture_lock:
            meta = json.loads(path.read_text())
            if node is None:
                meta.pop("runs_on", None)
            else:
                meta["runs_on"] = node
            atomic_write(path, json.dumps(meta, indent=2).encode())
            self.runs_on = node

    @property
    def runs_dir(self) -> Path:
        return self.path / "runs"

    @property
    def recce_dir(self) -> Path:
        return self.path / "recce"

    @property
    def catalog_path(self) -> Path:
        return self.recce_dir / "catalog.sqlite3"

    @contextmanager
    def db(self, durable_commit: bool = False) -> Iterator[sqlite3.Connection]:
        # One short-lived connection per use: workers and request threads never share one.
        with closing(sqlite3.connect(self.catalog_path, timeout=BUSY_TIMEOUT_S)) as conn:
            conn.row_factory = sqlite3.Row
            # Write-ahead logging: a reader never waits on a writer (the project list failed with
            # "database is locked" during a capture). It persists in the file; catalogs made
            # before it switch on first use. NORMAL syncs at checkpoints, which WAL makes safe.
            conn.execute("pragma journal_mode=wal")
            if durable_commit:  # an original's row: on disk before anyone is told it is stored
                conn.execute("pragma synchronous=full")
                conn.execute("pragma fullfsync=1")
            else:
                conn.execute("pragma synchronous=normal")
            with conn:
                yield conn

    def init_catalog(self) -> None:
        with self.db() as conn:
            conn.executescript(_SCHEMA + inventory.SCHEMA + measure.SCHEMA + imported.SCHEMA)
        with _migrated_lock:  # a new file may have the inode of one migrated before
            _migrated.difference_update({k for k in _migrated if k[0] == str(self.catalog_path)})
        self._migrate()

    def set_schema(self, holds_shapes: bool) -> None:
        """The record says the schema of what the project holds."""
        needed = PROJECT_SCHEMA if holds_shapes else BASE_SCHEMA
        path = self.recce_dir / "project.json"
        with _picture_lock:
            meta = json.loads(path.read_text())
            if meta.get("project", 1) != needed:
                atomic_write(path, json.dumps({**meta, "project": needed}, indent=2).encode())

    def _migrate(self) -> None:
        """Add the tables and columns an older catalog lacks; once per catalog file and process."""
        try:
            key = (str(self.catalog_path), self.catalog_path.stat().st_ino)
        except OSError:  # no catalog yet: init_catalog makes it whole
            return
        # Before anything opens it for writing: a failed catalog is never migrated over.
        if fault := _header_fault(self.catalog_path):
            raise DamagedProjectError(fault, self.path, self.name, self.id)
        with _migrated_lock:
            if key in _migrated:
                return
            if fault := _integrity_fault(self.catalog_path):
                raise DamagedProjectError(fault, self.path, self.name, self.id)
            with self.db() as conn:
                conn.executescript(inventory.SCHEMA + measure.SCHEMA)
                imported.migrate(conn)
                _add_columns(conn)  # after the tables it adds to are there
                for fill in _FILL_COLUMNS:
                    conn.execute(fill)
            if self._repair():  # else a location is not connected: tried again at the next open
                _migrated.add(key)

    def _repair(self) -> bool:
        from recon.project import library  # it is built on this module

        repaired = library.repair(self)
        # A marker only: a project that cannot be written to still opens.
        with contextlib.suppress(OSError):
            self.set_schema(shapes.held(self))
        return repaired

    def summary(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "created_at": self.created_at,
            "photo_count": self.photo_count(),
            "rejected": self.rejected_count(),
            "latest_photo": self.latest_photo(),
            "tags": self.tags,
            "archived": self.archived,
            "protected": self.protected,
            "updated_at": self.updated_at(),
            "has_full_pass": self.latest_reconstruction("full", status="done") is not None,
            "placed_share": self.placed_share(),
            "outcome": self.full_pass_outcome(),
            "thumbnail": self.thumbnail_at(),
            "picture_pinned": self.picture_pinned,
            # The names are the workflow store's to give; the project holds only the reference.
            "workflow": None
            if self.workflow is None
            else {**self.workflow, "name": None, "latest_version": None},
        }

    def placed_share(self) -> float | None:
        from recon.project import placement  # it is built on this module

        return placement.share(self)

    def full_pass_outcome(self) -> dict | None:
        from recon.project import placement  # it is built on this module

        return placement.outcome(self.latest_reconstruction("full", status="done"))

    @property
    def thumbnail_path(self) -> Path:
        return self.recce_dir / "thumbnail.jpg"

    @property
    def card_path(self) -> Path:
        """The picture the project's card shows: a pass without a product does not take the
        place of one with a product, unless a person pinned theirs."""
        from recon.project import placement  # it is built on this module

        kept = None if self.picture_pinned else placement.kept_picture(self)
        return kept or self.thumbnail_path

    def thumbnail_at(self) -> str | None:
        """When the card's picture was taken; None if there is none."""
        try:
            stamp = self.card_path.stat().st_mtime
        except OSError:
            return None
        return datetime.fromtimestamp(stamp, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

    def set_thumbnail(self, jpeg: bytes, pinned: bool = False) -> None:
        """A picture a person chose is pinned; the 3D view's own then does not replace it."""
        path = self.recce_dir / "project.json"
        with _picture_lock:
            meta = json.loads(path.read_text())
            if meta.get("picture_pinned") and not pinned:
                raise ProjectError("the project's picture is pinned")
            atomic_write(self.thumbnail_path, jpeg)
            if pinned:
                atomic_write(path, json.dumps({**meta, "picture_pinned": True}, indent=2).encode())
                self.picture_pinned = True

    def clear_thumbnail(self) -> None:
        path = self.recce_dir / "project.json"
        with _picture_lock:
            meta = json.loads(path.read_text())
            meta.pop("picture_pinned", None)
            atomic_write(path, json.dumps(meta, indent=2).encode())
            self.thumbnail_path.unlink(missing_ok=True)
            self.picture_pinned = False

    def updated_at(self) -> str:
        """When the project last changed: its catalog's last write."""
        try:
            stamp = self.catalog_path.stat().st_mtime
        except OSError:
            return self.created_at
        return datetime.fromtimestamp(stamp, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

    def update_meta(
        self,
        name: str | None = None,
        tags: list[str] | None = None,
        archived: bool | None = None,
        workflow: dict | None = None,
        protected: bool | None = None,
    ) -> None:
        """Rename, retag, archive, reopen or protect; written whole, so a reader never sees half."""
        # The picture's writes share the file: neither may undo the other.
        with _picture_lock:
            path = self.recce_dir / "project.json"
            meta = json.loads(path.read_text())
            if name is not None:
                name = name.strip()
                if not name or len(name) > limits.PROJECT_NAME_CHARS:
                    raise ProjectError(f"name must be 1 to {limits.PROJECT_NAME_CHARS} characters")
                meta["name"] = self.name = name
            if tags is not None:
                # One tag whatever its case: the first spelling given is kept.
                seen: dict[str, str] = {}
                for t in (t.strip() for t in tags):
                    if t:
                        seen.setdefault(t.lower(), t)
                clean = sorted(seen.values(), key=str.lower)
                if any(len(t) > 40 for t in clean) or len(clean) > 30:
                    raise ProjectError("tags: at most 30, each at most 40 characters")
                meta["tags"] = self.tags = clean
            if archived is not None:
                meta["archived"] = self.archived = archived
            if workflow is not None:
                meta["workflow"] = self.workflow = workflow_ref(workflow)
                self.log(f"workflow: {workflow['id']} version {workflow['version']}")
            if protected is not None:
                meta["protected"] = self.protected = protected
            atomic_write(path, json.dumps(meta, indent=2).encode())
        self.log(
            f"catalog: name={self.name!r} tags={self.tags} archived={self.archived}"
            f" protected={self.protected}"
        )

    def latest_photo(self) -> dict | None:
        with self.db() as conn:
            row = conn.execute("select run, id from photos order by rowid desc limit 1").fetchone()
        return {"run_id": row["run"], "photo_id": row["id"]} if row else None

    def detail(self) -> dict:
        with self.db() as conn:
            runs = conn.execute(
                "select r.id, r.kind, r.device, r.started_at, r.ended_at,"
                " (select count(*) from photos p where p.run = r.id) as photos,"
                " (select count(*) from photos p where p.run = r.id and p.flag = 'rejected')"
                " as rejected, r.header"
                " from runs r order by r.rowid"
            ).fetchall()
            history = conn.execute(
                "select at, who, what from history order by id desc limit ?", (HISTORY_LIMIT,)
            ).fetchall()
        return {
            **self.summary(),
            "runs": [
                {
                    "run_id": r["id"],
                    "kind": r["kind"],
                    "device": r["device"],
                    "started_at": r["started_at"],
                    "ended_at": r["ended_at"],
                    "photos": r["photos"],
                    "rejected": r["rejected"],
                    **_import_summary(r["header"]),
                }
                for r in runs
            ],
            "history": [dict(h) for h in history],
        }

    def photo_count(self) -> int:
        with self.db() as conn:
            return conn.execute("select count(*) from photos").fetchone()[0]

    def rejected_count(self) -> int:
        with self.db() as conn:
            sql = "select count(*) from photos where flag = 'rejected'"
            return conn.execute(sql).fetchone()[0]

    def has_photo(self, run_id: str, photo_id: str) -> bool:
        with self.db() as conn:
            sql = "select 1 from photos where run = ? and id = ?"
            return conn.execute(sql, (run_id, photo_id)).fetchone() is not None

    def photo(self, run_id: str, photo_id: str) -> dict | None:
        with self.db() as conn:
            sql = "select * from photos where run = ? and id = ?"
            row = conn.execute(sql, (run_id, photo_id)).fetchone()
        return None if row is None else dict(row) | {"record": json.loads(row["record"])}

    def log(self, what: str, who: str = "studio", client: str | None = None) -> None:
        with self.db() as conn:
            conn.execute(
                "insert into history (at, who, client, what) values (?, ?, ?, ?)",
                (now_iso(), who, client, what),
            )

    # runs

    def create_run(
        self, kind: str, device: str | None, header: dict, run_id: str | None = None
    ) -> str:
        """`header` is the run's manifest header; its `pose_convention` is already normalised.
        `run_id` is one a caller has written down before the run exists."""
        planned, run_id = run_id, run_id or new_id("run")
        self.layout.require("originals", write=True)
        images = self.originals_dir(run_id) / "images"
        images.mkdir(parents=True, exist_ok=planned is not None)
        self.run_dir(run_id).mkdir(parents=True, exist_ok=True)
        with self.db() as conn:
            conn.execute(
                "insert into runs (id, folder, kind, device, started_at, pose_convention, header)"
                " values (?, ?, ?, ?, ?, ?, ?)",
                (
                    run_id,
                    f"runs/{run_id}",
                    kind,
                    device,
                    now_iso(),
                    json.dumps(header.get("pose_convention")),
                    json.dumps(header),
                ),
            )
        return run_id

    def run_ids(self) -> list[str]:
        """Every run, in the order they were started."""
        with self.db() as conn:
            return [r[0] for r in conn.execute("select id from runs order by rowid")]

    def run(self, run_id: str) -> dict:
        with self.db() as conn:
            row = conn.execute("select * from runs where id = ?", (run_id,)).fetchone()
        if row is None:
            raise ProjectError(f"no run {run_id}")
        out = dict(row)
        out["pose_convention"] = json.loads(out["pose_convention"] or "null")
        out["header"] = json.loads(out["header"] or "{}")
        return out

    def update_run_header(self, run_id: str, fields: dict) -> None:
        """Add fields to a run's header, such as what an import found."""
        with self._lock, self.db() as conn:
            row = conn.execute("select header from runs where id = ?", (run_id,)).fetchone()
            if row is None:
                raise ProjectError(f"no run {run_id}")
            header = {**json.loads(row["header"] or "{}"), **fields}
            conn.execute("update runs set header = ? where id = ?", (json.dumps(header), run_id))

    def held_photos(self) -> list[dict]:
        """Photographs stored with a reason they were never sent to the preview, as the live
        view's held list takes them: {"photo_id", "run_id", "reason"}."""
        with self.db() as conn:
            rows = conn.execute(
                "select run, id, json_extract(record, '$.held') as reason from photos"
                " where json_extract(record, '$.held') is not null order by run, idx"
            ).fetchall()
        return [{"photo_id": r["id"], "run_id": r["run"], "reason": r["reason"]} for r in rows]

    def hold_photo(self, run_id: str, photo_id: str, reason: str) -> None:
        """Records why a stored photograph is not in the preview, so a fresh snapshot lists it."""
        with self.db() as conn:
            conn.execute(
                "update photos set record = json_set(record, '$.held', ?) where run = ? and id = ?",
                (reason, run_id, photo_id),
            )

    def set_left_out(self, run_id: str, photo_id: str, value: str) -> None:
        """Records whether a full pass leaves a photograph out (recon.project.library.LEFT_OUT)."""
        with self.db(durable_commit=True) as conn:
            conn.execute(
                "update photos set record = json_set(record, '$.left_out', ?)"
                " where run = ? and id = ?",
                (value, run_id, photo_id),
            )

    def run_dir(self, run_id: str) -> Path:
        return self.runs_dir / safe_name(run_id, what="run id")

    def originals_dir(self, run_id: str) -> Path:
        """The run's folder where its photographs, maps and video are; `run_dir` holds its
        records."""
        name = safe_name(run_id, what="run id")
        return self.layout.root("originals") / "runs" / name

    def run_file(self, run_id: str, relative: str, write: bool = False) -> Path:
        """A file a run's records name; UnsafeNameError when it is not inside the run's folder,
        LocationError when its disk is not there."""
        run = f"runs/{safe_name(run_id, what='run id')}"
        kind = "catalog"
        with contextlib.suppress(UnsafeNameError):  # refused below, by the same rule as ever
            kind = layout.kind_of(f"{run}/{relative}")
        self.layout.require(kind, write)
        return resolve_within(self.layout.root(kind) / run, relative)

    def stored(self, run_id: str, relative: str) -> Path | None:
        """A file a run's records name, ready to open; None, and a line in the log, when it is
        not inside the run's folder: whoever asks takes it for missing. LocationError when its
        disk is not there, which is not the same as a missing file."""
        try:
            return self.run_file(run_id, relative)
        except UnsafeNameError as exc:
            log.warning("%s run %r: a stored file is taken for missing: %s", self.id, run_id, exc)
            return None

    def photos(self, run_id: str | None = None) -> list[dict]:
        with self.db() as conn:
            if run_id is None:
                rows = conn.execute("select * from photos order by run, idx").fetchall()
            else:
                rows = conn.execute(
                    "select * from photos where run = ? order by idx", (run_id,)
                ).fetchall()
        out = []
        for row in rows:
            d = dict(row)
            d["record"] = json.loads(d["record"])
            out.append(d)
        return out

    def photo_keys(self, run_id: str) -> list[tuple[int, str, str]]:
        """(idx, sha256, id) of a run's photographs: the duplicate and index checks of an upload."""
        with self.db() as conn:
            rows = conn.execute(
                "select idx, sha256, id from photos where run = ?", (run_id,)
            ).fetchall()
        return [(r["idx"], r["sha256"], r["id"]) for r in rows]

    def known_hashes(self) -> set[str]:
        with self.db() as conn:
            return {r[0] for r in conn.execute("select sha256 from photos")}

    def store_photo(
        self,
        run_id: str,
        idx: int,
        ext: str,
        image: bytes,
        sha256: str,
        record: dict,
        width: int,
        height: int,
        depth: bytes | None = None,
        confidence: bytes | None = None,
        scope: str = "run",
        statuses: dict[str, str] | None = None,
        read_back: bool = False,
        source: tuple[str, int] | None = None,
    ) -> dict:
        """Write one original, its catalog rows and its inventory items, all on disk when this
        returns; the caller has checked for duplicates. `statuses` says by role what the sender's
        hash showed; `read_back` compares the copy with `sha256` before it counts. `source` is the
        video's sha256 and the frame's index of a photograph taken from a video."""
        name = f"{idx:06d}.{ext}"
        self.layout.require("originals", write=True)
        rdir = self.originals_dir(run_id)
        files = {"image": (f"images/{name}", image)}
        for role, data in (("depth", depth), ("confidence", confidence)):
            if data is not None:
                files[role] = (f"{role}/{idx:06d}.png", data)
        hashes = {role: hashlib.sha256(data).hexdigest() for role, (_, data) in files.items()}
        hashes["image"] = sha256
        for relative, data in files.values():
            write_original(rdir / relative, data)
        if read_back:
            self._read_back(rdir, files, hashes)
        self._flush_folders(run_id, [relative for relative, _ in files.values()])
        depth_file = files["depth"][0] if "depth" in files else None
        conf_file = files["confidence"][0] if "confidence" in files else None
        ours = (
            "file", "sha256", "bytes", "index", "depth", "confidence", "depth_sha256",
            "depth_bytes", "confidence_sha256", "confidence_bytes",
        )  # fmt: skip
        rec = {k: v for k, v in record.items() if k not in ours}
        rec.update(index=idx, file=f"images/{name}", sha256=sha256, bytes=len(image))
        for role in ("depth", "confidence"):
            if role in files:
                relative, data = files[role]
                rec.update(
                    {role: relative, f"{role}_sha256": hashes[role], f"{role}_bytes": len(data)}
                )
        pose = rec.get("pose") or {}
        stored = [
            inventory.row(
                name,
                role,
                (statuses or {}).get(role, "unverified"),
                hashes[role],
                bytes=len(data),
            )
            for role, (_, data) in files.items()
        ]
        if source:
            stored[0] |= {"source_sha256": source[0], "source_frame": source[1]}
        with self.db(durable_commit=True) as conn:
            inventory.settle(conn, run_id, stored)
            inventory.put(conn, scope, run_id, stored)
            imported.forget_deleted(conn, [sha256])
            conn.execute(
                "insert into photos (run, id, idx, sha256, format, lossy, width, height,"
                " taken_at, sensor, depth_file, confidence_file, record, name, taken, bytes)"
                " values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    run_id,
                    name,
                    idx,
                    sha256,
                    ext,
                    int(ext in ("jpeg", "heic")),
                    width,
                    height,
                    now_iso(),
                    rec.get("sensor", "cam0"),
                    depth_file,
                    conf_file,
                    json.dumps(rec),
                    str(rec.get("source_name") or name),
                    _taken(rec),
                    len(image),
                ),
            )
            if pose:
                conn.execute(
                    "insert into priors (run, photo, position, quaternion, frame, source, sigma,"
                    " tracking_state) values (?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        run_id,
                        name,
                        json.dumps(pose.get("position")),
                        json.dumps(pose.get("orientation")),
                        pose.get("frame"),
                        pose.get("source"),
                        json.dumps(rec.get("pose_sigma")),
                        rec.get("tracking_state"),
                    ),
                )
        self.write_images_json(run_id)
        return {"photo_id": name, "path": rdir / "images" / name, "record": rec}

    def unstore_photo(self, run_id: str, photo_id: str) -> None:
        """Takes back a photograph just stored from a source that turned out to be still
        changing: its row, its inventory item and its file. Not a delete: nothing is kept."""
        with self.db(durable_commit=True) as conn:
            conn.execute("delete from photos where run = ? and id = ?", (run_id, photo_id))
            conn.execute(
                "delete from inventory where scope_id = ? and item_id = ?"
                " and scope in ('run', 'import')",
                (run_id, photo_id),
            )
        (self.originals_dir(run_id) / "images" / photo_id).unlink(missing_ok=True)
        self.write_images_json(run_id)

    def _flush_folders(self, run_id: str, relatives: list[str]) -> None:
        """The folders too: a new name is not on disk until its folder is."""
        rdir, records = self.originals_dir(run_id), self.run_dir(run_id)
        made = [(rdir / relative).parent for relative in relatives]
        above = rdir.parents[1:3] if rdir != records else []  # the project's and the catalog's
        for folder in dict.fromkeys((*made, rdir, rdir.parent, records, self.runs_dir, *above)):
            flush(folder)

    @staticmethod
    def _read_back(rdir: Path, files: dict, hashes: dict[str, str]) -> None:
        wrong = [r for r, (path, _) in files.items() if sha256_file(rdir / path) != hashes[r]]
        if wrong:
            for relative, _ in files.values():
                (rdir / relative).unlink(missing_ok=True)
            raise CopyMismatchError(f"the copy of the {', '.join(wrong)} reads back differently")

    def write_images_json(self, run_id: str) -> None:
        with self._lock:
            images = [p["record"] for p in self.photos(run_id)]
            atomic_write(
                self.run_dir(run_id) / "images.json",
                json.dumps({"images": images}, indent=1).encode(),
            )

    def end_run(self, run_id: str, manifest: dict, cameras: dict) -> None:
        rdir = self.run_dir(run_id)
        atomic_write(rdir / "manifest.json", json.dumps(manifest, indent=1).encode())
        atomic_write(rdir / "cameras.json", json.dumps(cameras, indent=1).encode())
        with self.db() as conn:
            conn.execute("update runs set ended_at = ? where id = ?", (now_iso(), run_id))

    # reconstructions

    def new_reconstruction(self, kind: str, recipe: str | None = None) -> tuple[str, Path]:
        rec_id = new_id("rec")
        self.layout.require("results", write=True)
        folder = self.layout.where(f"recce/reconstructions/{rec_id}")
        folder.mkdir(parents=True)
        with self.db() as conn:
            conn.execute(
                "insert into reconstructions (id, kind, recipe, status, created_at, folder)"
                " values (?, ?, ?, 'running', ?, ?)",
                (rec_id, kind, recipe, now_iso(), f"recce/reconstructions/{rec_id}"),
            )
        return rec_id, folder

    def set_reconstruction_status(self, rec_id: str, status: str) -> None:
        with self.db() as conn:
            conn.execute("update reconstructions set status = ? where id = ?", (status, rec_id))

    def latest_reconstruction(self, kind: str, status: str | None = None) -> Path | None:
        sql = "select folder from reconstructions where kind = ?"
        args: list = [kind]
        if status:
            sql += " and status = ?"
            args.append(status)
        else:
            sql += " and status is not 'lost'"
        with self.db() as conn:
            row = conn.execute(sql + " order by rowid desc limit 1", args).fetchone()
        return self._reconstruction_folder(kind, row)

    def reconstruction(self, rec_id: str) -> Path | None:
        """The folder of a finished reconstruction; None where there is none to read."""
        sql = "select folder from reconstructions where id = ? and status = 'done'"
        with self.db() as conn:
            row = conn.execute(sql, (rec_id,)).fetchone()
        return self._reconstruction_folder(rec_id, row)

    def _reconstruction_folder(self, what: str, row: sqlite3.Row | None) -> Path | None:
        if row is None:
            return None
        try:
            root = self.layout.root(layout.kind_of(row["folder"]))
            resolve_within(root, row["folder"])
        except UnsafeNameError as exc:
            log.warning("%s: a %s reconstruction is taken for missing: %s", self.id, what, exc)
            return None
        return root / row["folder"]

    # jobs and shares

    def create_job(self, kind: str, server: str, workflow: dict | None = None) -> str:
        job_id = new_id("job")
        with self.db() as conn:
            conn.execute(
                "insert into jobs (id, kind, state, progress, created_at, server, workflow)"
                " values (?, ?, 'queued', 0, ?, ?, ?)",
                (job_id, kind, now_iso(), server, json.dumps(workflow) if workflow else None),
            )
        return job_id

    def update_job(
        self,
        job_id: str,
        state: str,
        progress: float,
        result: dict | None = None,
        error: str | None = None,
        stages: list[dict] | None = None,
    ) -> None:
        """`stages` None leaves the stored list as it is. A cancelled job stays cancelled, whatever
        its thread reports while winding down."""
        with self.db() as conn:
            conn.execute(
                "update jobs set state = ?, progress = ?, result = ?, error = ?,"
                " stages = coalesce(?, stages)"
                " where id = ? and (state != 'cancelled' or ? = 'cancelled')",
                (
                    state,
                    progress,
                    json.dumps(result) if result else None,
                    error,
                    None if stages is None else json.dumps(stages),
                    job_id,
                    state,
                ),
            )

    @staticmethod
    def _job_row(row: sqlite3.Row) -> dict:
        return {
            "job_id": row["id"],
            "kind": row["kind"],
            "state": row["state"],
            "progress": row["progress"],
            "created_at": row["created_at"],
            "server": row["server"],
            "error": row["error"],
            "stages": json.loads(row["stages"]) if row["stages"] else [],
            "warnings": _texts(row["warnings"]),
        }

    def job(self, job_id: str) -> dict:
        with self.db() as conn:
            row = conn.execute("select * from jobs where id = ?", (job_id,)).fetchone()
        if row is None:
            raise ProjectError(f"no job {job_id}")
        out = self._job_row(row)
        out["result"] = json.loads(row["result"]) if row["result"] else {}
        return out

    def jobs(self) -> list[dict]:
        with self.db() as conn:
            rows = conn.execute("select * from jobs order by rowid desc").fetchall()
        return [self._job_row(r) for r in rows]

    def set_job_warnings(self, job_id: str, warnings: list[str]) -> None:
        with self.db() as conn:
            said = json.dumps(warnings)
            conn.execute("update jobs set warnings = ? where id = ?", (said, job_id))

    def job_workflow(self, job_id: str) -> dict:
        """What the job was recorded to run with: the workflow, and the develop recipes."""
        with self.db() as conn:
            row = conn.execute("select workflow from jobs where id = ?", (job_id,)).fetchone()
        return json.loads(row["workflow"]) if row and row["workflow"] else {}

    def set_server_job(self, job_id: str, server_job: str) -> None:
        """The server's id for a job, so a restarted Studio can follow it again."""
        with self.db() as conn:
            conn.execute("update jobs set server_job = ? where id = ?", (server_job, job_id))

    def server_job(self, job_id: str) -> str | None:
        with self.db() as conn:
            row = conn.execute("select server_job from jobs where id = ?", (job_id,)).fetchone()
        return row["server_job"] if row else None

    def unfinished_jobs(self) -> list[dict]:
        """Jobs left queued or running, with the server's id where it was recorded."""
        with self.db() as conn:
            rows = conn.execute(
                "select * from jobs where state in ('queued', 'running')"
            ).fetchall()
        return [{**self._job_row(r), "server_job": r["server_job"]} for r in rows]

    def open_runs(self) -> list[str]:
        with self.db() as conn:
            rows = conn.execute("select id from runs where ended_at is null").fetchall()
        return [r["id"] for r in rows]

    def running_job(self) -> str | None:
        with self.db() as conn:
            row = conn.execute(
                "select id from jobs where state in ('queued', 'running') limit 1"
            ).fetchone()
        return row["id"] if row else None

    def add_share(
        self,
        share_id: str,
        url: str,
        kind: str,
        rec_id: str | None,
        server: str | None = None,
        expires_at: str | None = None,
    ) -> None:
        with self.db() as conn:
            conn.execute(
                "insert into shares (id, url, kind, created_at, reconstruction, server, expires_at)"
                " values (?, ?, ?, ?, ?, ?, ?)",
                (share_id, url, kind, now_iso(), rec_id, server, expires_at),
            )

    def shares(self) -> list[dict]:
        with self.db() as conn:
            rows = conn.execute("select * from shares order by rowid desc").fetchall()
        now = now_iso()
        return [
            {
                "share_id": r["id"],
                "url": r["url"],
                "kind": r["kind"],
                "created_at": r["created_at"],
                "reconstruction": r["reconstruction"],
                "revoked_at": r["revoked_at"],
                "server": r["server"],
                "expires_at": r["expires_at"],
                "expired": (
                    r["revoked_at"] is None
                    and r["expires_at"] is not None
                    and r["expires_at"] <= now
                ),
            }
            for r in rows
        ]

    def revoke_share(self, share_id: str) -> str | None:
        """Mark a share removed; returns the time, or None for an unknown share."""
        at = now_iso()
        with self.db() as conn:
            done = conn.execute(
                "update shares set revoked_at = coalesce(revoked_at, ?) where id = ?",
                (at, share_id),
            )
            if done.rowcount == 0:
                return None
            return conn.execute(
                "select revoked_at from shares where id = ?", (share_id,)
            ).fetchone()[0]


# What an export could not include, as the archive records it.
MISSING_RECORD = "recce/missing.json"


def _incomplete(relative: str) -> str:
    return (
        f"{relative} is not there, moved or deleted: the export would not be whole. Export"
        " again; if it stays, check the project's files"
    )


def _gone_already(project: "Project", needed: dict[str, dict]) -> list[dict]:
    """Of the files the rows name, those that were not there when the export began."""
    return [
        entry
        for relative, entry in sorted(needed.items())
        if not project.layout.where(relative).is_file()
    ]


def _record_missing(
    z: zipfile.ZipFile, project: "Project", lost: list[dict], told: MutableSequence | None
) -> None:
    if lost:
        record = json.dumps({"files": lost}, indent=1)
        z.writestr(f"{project.path.name}/{MISSING_RECORD}", record)
    if told is not None:
        told.extend(lost)


def _snapshot(project: "Project", out: Path) -> dict[str, dict]:
    """The catalog as it is now, copied to `out`, and `needed_files` of the copy."""
    with closing(sqlite3.connect(out)) as copy:
        with project.db() as conn:
            conn.backup(copy)
        return needed_files(copy)


def needed_files(conn: sqlite3.Connection) -> dict[str, dict]:
    """The files the photographs' rows name, each with what the row records of it."""
    rows = conn.execute(
        "select run, id, sha256, bytes, record, depth_file, confidence_file from photos"
    )
    needed = {}
    for run, photo, sha, size, record, depth, confidence in rows:
        try:
            said = json.loads(record)
            image = said.get("file")
        except (ValueError, AttributeError):
            said, image = {}, None
        for role, name, was, long in (
            ("image", image, sha, size),
            ("depth", depth, said.get("depth_sha256"), said.get("depth_bytes")),
            (
                "confidence",
                confidence,
                said.get("confidence_sha256"),
                said.get("confidence_bytes"),
            ),
        ):
            relative = f"runs/{run}/{name}"
            # A row that names no file of its run is for an import to refuse, not to seek.
            parts = relative.split("/")
            if name and len(parts) == 4 and not {"", ".", ".."} & set(parts):
                entry = {"run_id": run, "photo_id": photo, "role": role, "file": relative}
                needed[relative] = entry | {"sha256": was, "bytes": long}
    return needed


def is_record(relative: str) -> bool:
    """Whether a logical path is the record of a pass (ADR-0042): it goes into an export and a
    backup also where the results do not, as by it they can be made again."""
    parts = relative.split("/")
    return parts[:2] == ["recce", "reconstructions"] and parts[3:] == [MADE_WITH_FILE]


def _skipped(relative: str, skip: list[str]) -> bool:
    return any(relative.startswith(f"{s}/") for s in skip) and not is_record(relative)


def _held(project: "Project", kinds: list[str]) -> dict[str, Path]:
    """The files an export of these kinds takes, the passes' records whatever they are."""
    held = dict(project.layout.walk(kinds=kinds, optional=("caches",)))
    return held if "results" in kinds else held | _records(project)


def _records(project: "Project") -> dict[str, Path]:
    try:
        root = project.layout.root("results")
        found = sorted(root.glob(f"recce/reconstructions/*/{MADE_WITH_FILE}"))
    except layout.LocationError:  # a lean export is for when the results' disk is not there
        return {}
    return {path.relative_to(root).as_posix(): path for path in found}


def _record_wrong(project: "Project", lost: list[dict]) -> None:
    """What an imported archive says it lacks, or holds damaged, is never shown as whole."""
    gone, damaged = [], []
    for entry in lost:
        there = project.layout.where(entry["file"]).is_file()
        if there and "found_sha256" not in entry:
            continue
        place = (entry["run_id"], entry["photo_id"], entry["role"], entry["sha256"])
        (damaged if there else gone).append(place)
    if gone:
        inventory.mark_gone(project, gone, "lost before the project was exported")
        project.log(f"{len(gone)} files were already missing when this export was made")
    if damaged:
        inventory.mark_damaged(project, damaged, "damaged before the backup was made")
        project.log(f"{len(damaged)} files were already damaged when this backup was made")


class ProjectStore:
    def __init__(self, root: Path | None = None, create: bool = True) -> None:
        self.root = root or projects_root()
        if create:
            self.root.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def survey(self) -> tuple[list[Project], list[DamagedProjectError]]:
        """The projects, and those that cannot be opened: one costs only itself."""
        projects, damaged = [], []
        if not self.root.is_dir():  # a catalog's disk taken out while it is open
            return projects, damaged
        for child in sorted(self.root.iterdir()):
            record = child / "recce"
            if child.name.startswith(".") or not (
                (record / "project.json").is_file() or (record / "catalog.sqlite3").is_file()
            ):
                continue
            try:
                if not (record / "project.json").is_file():
                    why = f"its record (recce/project.json) is missing: {_RESTORE}"
                    raise DamagedProjectError(why, child)
                project = Project(child)
                if not project.catalog_path.is_file():
                    why = f"its catalog is missing (recce/catalog.sqlite3): {_RESTORE}"
                    raise DamagedProjectError(why, child, project.name, project.id)
                projects.append(project)
            except DamagedProjectError as exc:
                damaged.append(exc)
            except OSError as exc:
                why = f"it cannot be read ({exc.strerror})"
                damaged.append(DamagedProjectError(why, child))
            except sqlite3.DatabaseError:
                why = f"its catalog is damaged: {_RESTORE}"
                damaged.append(DamagedProjectError(why, child))
        return projects, damaged

    def list(self) -> list[Project]:
        return self.survey()[0]

    def get(self, project_id: str) -> Project:
        projects, damaged = self.survey()
        for p in projects:
            if p.id == project_id:
                return p
        for fault in damaged:
            if fault.id == project_id:
                raise fault
        raise ProjectError(f"no project {project_id}")

    def remove(self, project_id: str) -> Path:
        """Moves a project to `.trash` under the projects folder (list() skips it): deleted from
        the Studio, recoverable by hand until the folder is emptied."""
        project = self.get(project_id)
        if project.protected:
            raise ProtectedError(PROTECTED)
        trash = self.root / ".trash"
        trash.mkdir(exist_ok=True)
        target = trash / f"{project.path.name}-{datetime.now(UTC).strftime('%Y%m%dT%H%M%S')}"
        with self._lock:
            project.path.rename(target)
        return target

    def export(
        self,
        project_id: str,
        out: Path,
        results: bool = True,
        missing: MutableSequence | None = None,
    ) -> Path:
        """The project as one zip: photographs, catalog, thumbnails and, with `results`, its
        reconstructions (which a full pass can make again). Paths inside start at the project's
        folder name.

        The catalog is copied first and the files listed after it, so a photograph that arrives
        meanwhile cannot make a row without its file; a capture is never made to wait. A file
        that was gone already does not stop the export: what is left can be backed up, the
        archive records each (`recce/missing.json`), and `missing` is filled with them. A file
        that goes while the export runs fails it."""
        project = self.get(project_id)
        kinds = ["originals", "caches"] + (["results"] if results else [])
        # Renditions are caches the recipes make again; viewing copies are skipped below.
        skip = ["recce/renditions", ".trash"] + ([] if results else ["recce/reconstructions"])
        snapshot = out.with_name(f"{out.name}.catalog")
        try:
            needed = _snapshot(project, snapshot)
            lost = _gone_already(project, needed)
            held = _held(project, kinds)
            held.pop(MISSING_RECORD, None)
            expected = needed.keys() - {entry["file"] for entry in lost}
            if gone := sorted(expected - held.keys()):
                raise ProjectError(_incomplete(gone[0]))
            with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_STORED, allowZip64=True) as z:
                for relative in sorted(held, key=PurePosixPath):
                    path = held[relative]
                    if _skipped(relative, skip):
                        continue
                    if path.name.endswith(("-wal", "-shm")):
                        continue
                    if is_temporary(path.name):
                        continue
                    if path.name in VIEW_COPIES and relative.startswith("recce/reconstructions/"):
                        continue
                    kind = layout.kind_of(relative)
                    home = project.layout.root(kind).resolve()
                    if home not in path.resolve().parents:
                        log.warning("not exported, it links out of the project: %s", path)
                        continue
                    source = snapshot if path == project.catalog_path else path
                    try:
                        z.write(source, f"{project.path.name}/{relative}")
                    except FileNotFoundError as exc:
                        if kind == "caches":
                            continue  # made again
                        raise ProjectError(_incomplete(relative)) from exc
                _record_missing(z, project, lost, missing)
        finally:
            snapshot.unlink(missing_ok=True)
        return out

    def _check_there(self) -> None:
        if not self.root.is_dir():
            raise MissingCatalogError(f"{self.root} is not there")

    def import_archive(self, archive: Path | zipfile.ZipFile, top: str | None = None) -> Project:
        """A project exported by a Studio, as a new project here: a fresh id if this Studio has
        that one already; the folder name gets a suffix if it is taken. Checked before it is
        installed (recon.project.archive): a failing one leaves nothing behind. `top` names one
        project's folder in an archive that holds several, such as a backup."""
        self._check_there()
        shared = layout.of_catalog(self.root)
        for kind in layout.KINDS:
            shared.require(kind, write=True)
        staging = self.root / f".importing-{new_id('imp')}"
        # Each location's files are unpacked there, so nothing crosses disks afterwards.
        apart = {kind: root / staging.name for kind, root in shared.external().items()}
        staging.mkdir()
        lost: list[dict] = []
        try:
            folder = unpack(archive, staging, apart, top)
            record = folder / MISSING_RECORD
            if record.is_file():
                lost = json.loads(record.read_bytes())["files"]
                record.unlink()
            # No export holds a trash; its listings would be carried out when the project opens.
            for held in (folder, *apart.values()):
                shutil.rmtree(held / ".trash", ignore_errors=True)
            meta_path = folder / "recce" / "project.json"
            meta = json.loads(meta_path.read_text())
            # A project in the trash still has its files in the locations, under its id.
            if any(p.id == meta["id"] for p in self.list()) or any(
                (root / meta["id"]).exists() for root in shared.external().values()
            ):
                meta["id"] = new_id("prj")
            meta_path.write_text(json.dumps(meta, indent=2))
            target = self._install(folder, apart, meta["id"])
        except OSError as exc:
            if exc.errno == errno.ENOSPC:
                raise
            raise ProjectError(f"the archive cannot be unpacked: {exc.strerror or exc}") from exc
        except _ARCHIVE_FAULTS as exc:
            raise ProjectError(f"the archive is refused: {exc}") from exc
        finally:
            for held in (staging, *apart.values()):
                shutil.rmtree(held, ignore_errors=True)
        project = Project(target)
        project.log(f"imported from an export as {project.id}")
        _record_wrong(project, lost)
        return project

    def _install(self, folder: Path, apart: dict[str, Path], project_id: str) -> Path:
        """An unpacked project into place, its files in other locations first: list() never
        sees a project whose files have not arrived."""
        with self._lock:
            target = self.root / folder.name
            if target.exists():
                target = self.root / f"{folder.name}-{project_id[4:]}"
            moved: list[Path] = []
            try:
                for held in dict.fromkeys(apart.values()):
                    if held.is_dir():
                        moved.append(held.rename(held.parent / project_id))
                folder.rename(target)
            except OSError:
                for held in moved:
                    shutil.rmtree(held, ignore_errors=True)
                raise
        return target

    def create(self, name: str, workflow: dict | None = None) -> Project:
        name = name.strip()
        if not name or len(name) > limits.PROJECT_NAME_CHARS:
            raise ProjectError(f"name must be 1 to {limits.PROJECT_NAME_CHARS} characters")
        self._check_there()
        pid = new_id("prj")
        slug = re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip("-.") or "project"
        # Made whole in a hidden folder, which list() skips, then renamed into place: a request
        # listing the projects meanwhile must not open a project.json beside an empty catalog.
        staging = self.root / f".creating-{pid}"
        (staging / "runs").mkdir(parents=True)
        (staging / "references").mkdir()
        (staging / "recce").mkdir()
        meta = {
            "project": BASE_SCHEMA,
            "id": pid,
            "name": name,
            "created_at": now_iso(),
            "purpose": "measurement",
            "stays_home": True,
            "default_workflow": None,
            "workflow": None if workflow is None else workflow_ref(workflow),
            "frame": {"id": None, "georeference": None},
        }
        (staging / "recce" / "project.json").write_text(json.dumps(meta, indent=2))
        Project(staging).init_catalog()
        with self._lock:
            folder = self.root / slug
            if folder.exists():
                folder = self.root / f"{slug}-{pid[4:]}"
            staging.rename(folder)
        project = Project(folder)
        project.log(f"created project {pid}")
        return project
