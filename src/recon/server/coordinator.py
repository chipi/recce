"""Jobs, tasks, agents and leases, in one SQLite file.

The server is the only writer, so one connection under one lock is enough (RC-04 §2.4: no
Postgres to run). Expiry is judged on the injected clock, never by a background timer: lapsed
leases are collected (`_reap`) whenever anything reads jobs or nodes or asks for work.
"""

from __future__ import annotations

import json
import logging
import secrets
import sqlite3
import threading
import time
from collections import Counter
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any, NamedTuple

from ..limits import (
    ON_BATTERY,
    SHORT_OF_MEMORY,
    WAITING_FOR_MEMORY,
    WAITING_FOR_POWER,
    WORKING_ON_BATTERY,
)
from ..stages import RESTARTED, STAGES, Stage, memory
from . import faults, logs
from .accounting import Accounting
from .cleanup import Cleanup
from .fairness import Queueing
from .holdings import Holdings
from .housekeeping import Housekeeping
from .late import LAPSE_ERROR, LAPSED, OPEN_TO_LATE_RESULT, STILL_HELD
from .members import OWNER, Claims, Ownership, new_login_id
from .named import Naming, NamingError, key_of, takes_members_work
from .scores import Placing, Scoring, machine_of

log = logging.getLogger("recon.server")

SCHEMA = """
CREATE TABLE IF NOT EXISTS agents (
    agent_id TEXT PRIMARY KEY, name TEXT, backends TEXT, memory_gb REAL, stages TEXT,
    registered_at REAL
);
CREATE TABLE IF NOT EXISTS jobs (
    job_id TEXT PRIMARY KEY, kind TEXT, recipe TEXT, spec TEXT, state TEXT,
    outputs TEXT, error TEXT, created_at REAL
);
CREATE TABLE IF NOT EXISTS tasks (
    task_id TEXT PRIMARY KEY, job_id TEXT, seq INTEGER, stage TEXT, inputs TEXT, params TEXT,
    state TEXT, agent_id TEXT, lease_expires REAL, attempts INTEGER DEFAULT 0,
    outputs TEXT, error TEXT, created_at REAL, cache_key TEXT
);
CREATE TABLE IF NOT EXISTS tokens (
    token_sha256 TEXT PRIMARY KEY, client_name TEXT, created_at REAL
);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS attempts (
    task_id TEXT, attempt INTEGER, node TEXT, started_at REAL, ended_at REAL, ending TEXT
);
CREATE TABLE IF NOT EXISTS members (
    member_id TEXT PRIMARY KEY, name TEXT, role TEXT, created_at REAL, last_used REAL,
    removed_at REAL, allows_owner_access INTEGER DEFAULT 0,
    removed_jobs INTEGER, removed_shares INTEGER, removed_blobs INTEGER, removed_bytes INTEGER
);
CREATE TABLE IF NOT EXISTS blob_grants (
    member_id TEXT, sha256 TEXT, PRIMARY KEY (member_id, sha256)
);
CREATE INDEX IF NOT EXISTS blob_grants_sha ON blob_grants (sha256);
CREATE TABLE IF NOT EXISTS shares (share_id TEXT PRIMARY KEY, member_id TEXT);
CREATE TABLE IF NOT EXISTS invitations (
    code_sha256 TEXT PRIMARY KEY, name TEXT, created_at REAL, expires_at REAL, used_at REAL,
    member_id TEXT
);
CREATE TABLE IF NOT EXISTS node_uploads (
    task_id TEXT, sha256 TEXT, PRIMARY KEY (task_id, sha256)
);
CREATE INDEX IF NOT EXISTS node_uploads_sha ON node_uploads (sha256);
CREATE TABLE IF NOT EXISTS usage (
    attempt_id INTEGER, member_id TEXT, job_id TEXT, task_id TEXT, stage TEXT, node TEXT,
    started_at REAL, ended_at REAL, wall_s REAL, outcome TEXT, input_bytes INTEGER,
    output_bytes INTEGER, peak_bytes INTEGER, attempts INTEGER, jobs INTEGER
);
CREATE INDEX IF NOT EXISTS usage_attempt ON usage (attempt_id);
CREATE INDEX IF NOT EXISTS usage_ended ON usage (ended_at);
CREATE TABLE IF NOT EXISTS node_commands (
    command_id TEXT PRIMARY KEY, token_sha256 TEXT, kind TEXT, params TEXT, created_at REAL,
    finished_at REAL, ok INTEGER, freed_bytes INTEGER, reason TEXT
);
CREATE INDEX IF NOT EXISTS node_commands_node ON node_commands (token_sha256);
CREATE TABLE IF NOT EXISTS deletions (
    at REAL, by_member TEXT, of_member TEXT, what TEXT, count INTEGER, bytes INTEGER
);
"""

# Raise it with every change of the tables: an older server then refuses the database instead of
# writing to tables it does not understand. 1 is every database from before the number existed.
SCHEMA_VERSION = 13

# A Studio's login, over the row `t` of tokens. One from before roles is a Studio's until it
# registers an agent.
STUDIO_LOGIN = (
    "(t.role='studio' OR (t.role IS NULL AND NOT EXISTS"
    "(SELECT 1 FROM agents a WHERE a.token_sha256=t.token_sha256)))"
)

# mesh/tsdf fuses the phone's own poses when the job names none (recon.stages.mesh_tsdf).
FUSION_POSES_DEFAULT = "prior"
FUSION_MIN_CONFIDENCE_DEFAULT = 2
# The job's parameters that reach sfm/colmap, which else takes what the server sets.
SFM_JOB_PARAMS = ("match_minutes", "sift", "port", "lens", "guided")
# Said on the stage where the server chose the faster matching: no node can do the other, or none
# that can is reachable.
_UNGUIDED = (
    "No node has the memory for the thorough matching: a faster, less complete matching is used"
)
_UNREACHABLE = (
    "The node with the memory for the thorough matching is not reachable: a faster, less complete"
    " matching is used"
)
# How long a task waits for a node that can match guided once none is reachable.
GUIDED_WAIT_S = 300.0
_MAX_STATS_BYTES = 16 * 1024**2
# The output in which a stage says what a person should know of its result.
_STATS_OUTPUT = {"sfm/colmap": "sfm_stats", "mesh/openmvs": "mesh_dense_stats"}
RECIPE_E2E1_STAGES = ("mesh/tsdf", "mesh/textured", "datasheet/full")
# Products a full pass can make beyond the textured mesh, and the stage that renders each; both
# start from the shared COLMAP model (plan-products-and-nodes-2026-12-24).
DENSE_PRODUCTS = {"mesh_dense": "mesh/openmvs", "splat": "splat/brush"}
# "mesh" is the fused mesh without its texture; "mesh_textured" is both.
PRODUCTS = ("mesh_textured", "mesh", *DENSE_PRODUCTS)
_TERMINAL = ("done", "failed", "cancelled")
# What a look at the queue reads of a task. All of it is in the index `tasks_queue`: a row's inputs
# and its job's spec run to megabytes, and neither is touched for a task that only waits.
_QUEUE_COLUMNS = (
    "task_id, job_id, stage, member_id, need_gb, targets, photos, long_side, created_at, seq,"
    " extra, named"
)
_QUEUE_INDEX = (
    "state",
    "created_at",
    "seq",
    "agent_id",
    *(c for c in _QUEUE_COLUMNS.split(", ") if c not in ("created_at", "seq")),
)
_INDEXES = f"""
CREATE INDEX IF NOT EXISTS tasks_queue ON tasks ({", ".join(_QUEUE_INDEX)});
CREATE INDEX IF NOT EXISTS tasks_job ON tasks (job_id);
CREATE INDEX IF NOT EXISTS tasks_cache ON tasks (cache_key, member_id);
CREATE INDEX IF NOT EXISTS jobs_state ON jobs (job_id, state);
CREATE INDEX IF NOT EXISTS attempts_task ON attempts (task_id);
CREATE INDEX IF NOT EXISTS agents_token ON agents (token_sha256, registered_at);
"""
# Why a node from before members' files were dropped is given no member's task.
_KEEPS_FILES = "waiting: the nodes here must be updated before they take members' work"
# How much of a failure's message the history repeats.
_ENDING_CHARS = 200
# The endings that mean the node died in the task: it restarted, or its lease lapsed.
_DIED = (RESTARTED, LAPSED)
# The ending of a task its node would not start; it is no attempt.
_REFUSED = "refused it: "
# How an attempt ended that the node stopped for memory: recon.stages.child.StageMemoryError.
_STARVED = "failed: StageMemoryError: "
# After a kill for memory another node is tried only with this many times the limit the step died
# under (ADR-0020). A choice, not a measurement: above the 1/0.85 planning margin and the 8%
# run-to-run spread seen on 2026-12-28.
ROOMIER = 1.25
# How long a memory failure is remembered for later tasks with its cache key (ADR-0023). Not
# for ever: the OpenMVS image, a driver or the machine's other load changes without the stage's
# version changing, and a kill may have had a passing cause.
STARVED_KEPT_S = 14 * 86400.0
# The `meta` rows that hold them: this, then the member and the cache key.
_STARVED_META = "starved:"
# The statistics of a dense mesh made smaller than asked (ADR-0019) hold one of these.
_REDUCED_KEYS = ("depth_side", "min_point_distance", "faces")
_REUSED_FASTER = (
    "An earlier camera solve of these photographs is reused: it was made with the faster, less"
    " complete matching, and no reachable node can do the thorough one"
)
_KEPT_CAMERAS = (
    "The cameras of the pass added to are used as they are: they were made with the faster, less"
    " complete matching"
)
# The most of a node's own record of its steps that is kept with an attempt.
_MAX_DETAIL_BYTES = 64 * 1024
# The refusal of a node whose disk was full, and how long it is remembered: a disk is freed.
_NO_ROOM = "no room on its disk"
_NO_ROOM_S = 600.0
# The wall clock and the steady one may differ by this much between two looks.
_JUMP_S = 5.0
# What a node says of a task it gives back because it is being stopped: no attempt, no death.
HANDED_BACK = "handed back: the node is being stopped"
# How long a task its node died in is kept for another node before that one may have it again.
RETRY_GRACE_S = 60.0
# A task whose lease lapsed is kept for its holder, whose beat may only be late, before another
# node may have it (ADR-0029): for this share of what the attempt had run beyond
# LAPSE_GRACE_AFTER_S, at most LAPSE_GRACE_MAX_S. Choices, not measurements.
LAPSE_GRACE_AFTER_S = 600.0
LAPSE_GRACE_SHARE = 0.1
LAPSE_GRACE_MAX_S = 300.0


def recipe_stages(spec: dict) -> tuple[str, ...]:
    """The stages a job runs, in order, from the products it asked for."""
    dense = [DENSE_PRODUCTS[p] for p in spec.get("products", ()) if p in DENSE_PRODUCTS]
    sfm = ("sfm/colmap",) if dense or spec.get("cameras_only") else ()
    # Without depth there is no surface to fuse: the photographs alone, then the dense products.
    has_depth = (spec.get("counts") or {}).get("depth_maps", 1)
    # With depth, the fusion and its texture run only when asked for (a job that names no
    # products is the textured mesh, as before products existed).
    products = spec.get("products", ("mesh_textured",))
    lidar: tuple[str, ...] = ()
    if has_depth and "mesh_textured" in products:
        lidar = ("mesh/tsdf", "mesh/textured")
    elif has_depth and "mesh" in products:
        lidar = ("mesh/tsdf",)
    return (*lidar, *sfm, *dense, "datasheet/full")


_STAGE_STATE = {
    "queued": "queued",
    "leased": "running",
    "done": "done",
    "failed": "failed",
    "cancelled": "cancelled",
}


class JobError(ValueError):
    """The job request is not one this server can run."""


class LeaseError(Exception):
    """The caller does not hold the lease it acts on."""


class ForbiddenError(Exception):
    """The caller's token does not own what it acts on."""


class OutputError(ValueError):
    """A task completed with other outputs than its stage declares."""


class LoginError(Exception):
    """A login that is not to be removed this way; the message says why."""


class SchemaError(RuntimeError):
    """The database was written by a newer server than this one."""


def _new_id(prefix: str) -> str:
    return f"{prefix}-{secrets.token_hex(6)}"


def _outcome_of(ending: str | None) -> str | None:
    """An attempt's ending as usage counts it; None for one that goes on or never was."""
    if ending is None or ending.startswith(_REFUSED):
        return None
    if ending.startswith(_STARVED):
        return "memory"
    if ending in _DIED:
        return "lapsed"
    return ending if ending in ("done", "cancelled") else "failed"


def _login(row: sqlite3.Row, current_sha256: str | None) -> dict[str, Any]:
    return {
        "login_id": row["login_id"],
        "client_name": row["client_name"],
        "role": "studio" if row["studio"] else "node",
        "member_id": row["member_id"],
        "created_at": row["created_at"],
        "last_used": row["last_used"],
        "current": row["token_sha256"] == current_sha256,
    }


class _MemoryFailure(NamedTuple):
    """One attempt that ran out of memory, or was refused for it. What an older node did not say
    is None, and it is then taken to have been a kill."""

    node: str
    step: str | None
    limit_bytes: int | None
    oom_confirmed: bool | None
    refused_before_start: bool | None
    need_gb: float | None
    allowance_gb: float | None  # what the node was allowed when it failed
    tight: bool | None = None  # it ran under the tighter plan
    os: str | None = None  # the failed node's system

    @property
    def kill(self) -> bool:
        return not self.refused_before_start and self.oom_confirmed is not False

    def answered_by(self, memory_gb: float | None, os: str | None) -> bool:
        """Whether a node of this allowance and system may be given the task after this failure."""
        if not self.kill:
            return self.need_gb is None or memory_gb is None or memory_gb >= self.need_gb
        if self.limit_bytes is None:  # one other node may try; a second kill ends the task
            return True
        # Systems measure a stage's memory differently (ADR-0031): a limit reached by one measure
        # says nothing of another. The task's own need still holds, as for every node.
        if self.os and os and self.os != os:
            return True
        return (
            memory_gb is not None
            and memory_gb * 1e9 >= ROOMIER * self.limit_bytes
            and (self.allowance_gb is None or memory_gb > self.allowance_gb)
        )

    def needed_gb(self) -> float | None:
        """The allowance a node would need."""
        found = [self.need_gb] if self.need_gb else []
        if self.kill and self.limit_bytes:
            found.append(ROOMIER * self.limit_bytes / 1e9)
        return round(max(found), 1) if found else None


def _os_of(machine: str | None) -> str | None:
    """The system a registration's `machine` names; None for a node that says none."""
    said = json.loads(machine or "{}").get("os")
    return said if isinstance(said, str) and said else None


_ON_A = {"darwin": "a Mac", "linux": "a Linux node", "windows": "a Windows node"}


def _what_it_needs(last: _MemoryFailure, stage: str, need: float | None) -> str:
    """The end of the message of a task no node can take after `last`: the memory one would need,
    on the failed node's system and, where that differs, on another."""
    if not (needed := last.needed_gb()):
        return f", which needs at least {need:g} GB" if need else ""
    measured = last.kill and last.limit_bytes and last.os
    said = f", which needs at least {needed:g} GB"
    if measured:
        said += f" on {_ON_A.get(last.os, 'a node of the same system')}"
    if last.kill and last.limit_bytes:
        said += (
            f" ({last.step or stage} was killed for memory under a limit of"
            f" {last.limit_bytes / 1e9:.1f} GB)"
        )
    if measured and need:
        said += f", or at least {need:g} GB on a node of another system"
    return said


class _Node(NamedTuple):
    """What placing a task asks of a registration, parsed once a look."""

    name: str
    stages: frozenset[str]
    behind: frozenset[str]
    backends: frozenset[str]
    memory_gb: float | None
    registered_at: float
    drops: bool  # it deletes what a member's task brought to it
    os: str | None
    machine: str = ""  # what a job names it by (`scores.machine_of`)


class Coordinator(
    Ownership, Accounting, Queueing, Scoring, Naming, Housekeeping, Holdings, Cleanup
):
    guided_wait_s = GUIDED_WAIT_S

    def __init__(
        self,
        db_path: Path,
        clock: Callable[[], float],
        lease_s: int = 60,
        max_attempts: int = 3,
        blob_size: Callable[[str], int | None] | None = None,
        blob_read: Callable[[str], bytes] | None = None,
        blob_delete: Callable[[str], None] | None = None,
    ) -> None:
        # The server's name and the start of its pin, as a datasheet names it.
        self.identity: dict[str, str | None] = {"name": None, "pin": None}
        self._blob_delete = blob_delete
        self._blob_size = blob_size
        self._blob_read = blob_read
        self._clock = clock
        self.lease_s = lease_s
        self.max_attempts = max_attempts
        self._lock = threading.RLock()
        self._claims = Claims()
        # A task's cache key from its inputs and parameters, by task: read once, not every look.
        self._keys: dict[str, str] = {}
        # Whether a job is from scratch, by job: its spec is large and never changes in this.
        self._scratch: dict[str, bool] = {}
        self._db = sqlite3.connect(db_path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._refuse_a_newer_schema()
        self._write_ahead()
        self._db.executescript(SCHEMA)
        self._migrate()
        self._count_stored()
        self._place_waiting()
        # Leases run on the wall clock, which is stored; this one tells a jump of it (m3).
        self.monotonic: Callable[[], float] | None = time.monotonic if clock is time.time else None
        self._looked: tuple[float, float] | None = None
        if self.monotonic is not None:  # from the start, so that the first jump is seen
            self._looked = (self._clock(), self.monotonic())
        self._renew_leases()

    def _migrate(self) -> None:
        """Add the columns a database of an older server lacks. By date: when an agent last asked
        for work; the pairing it runs under and what the machine reported; a pairing's pause and
        role (NULL: from before roles, it keeps every right); every agent given a task and who
        made its result; the size of each output and a job's declared inputs (RFC-0022); whose a
        pairing, a job and a task are (RFC-0021); an id a login is named by that says nothing of
        its token, and when it was last used."""
        added = {
            "agents": ("last_seen REAL", "token_sha256 TEXT", "machine TEXT", "versions TEXT",
                       "holds TEXT", "resting TEXT", "last_resort INTEGER DEFAULT 0"),
            "tokens": (
                "paused INTEGER DEFAULT 0",
                "role TEXT",
                "member_id TEXT",
                "login_id TEXT",
                "last_used REAL",
            ),
            "tasks": ("holders TEXT", "produced_by TEXT", "sizes TEXT", "member_id TEXT",
                      "need_gb REAL", "targets TEXT", "photos INTEGER", "long_side INTEGER",
                      "extra INTEGER DEFAULT 0", "held_since REAL", "held_for TEXT",
                      "note TEXT", "stranded_since REAL", "on_battery INTEGER DEFAULT 0",
                      "named TEXT"),
            "attempts": ("machine TEXT", "because TEXT", "detail TEXT"),
            "usage": ("machine TEXT", "photos INTEGER", "long_side INTEGER"),
            "jobs": ("inventory TEXT", "member_id TEXT", "warnings TEXT"),
            "members": ("weight REAL DEFAULT 1", "max_running_jobs INTEGER", "max_stored_gb REAL",
                        "max_open_jobs INTEGER", "stored_bytes INTEGER DEFAULT 0"),
            "blob_grants": ("bytes INTEGER",),
            "shares": ("bytes INTEGER",),
        }  # fmt: skip
        for table, columns in added.items():
            has = {r["name"] for r in self._db.execute(f"PRAGMA table_info({table})")}
            for column in columns:
                if column.split()[0] not in has:
                    self._db.execute(f"ALTER TABLE {table} ADD COLUMN {column}")
        # An index made by an older build lacks the columns added since.
        have = [r["name"] for r in self._db.execute("PRAGMA index_info(tasks_queue)")]
        if have and have != list(_QUEUE_INDEX):
            self._db.execute("DROP INDEX tasks_queue")
        self._db.executescript(_INDEXES)
        with self._db:
            self._migrate_members()
            unnamed = self._db.execute("SELECT token_sha256 FROM tokens WHERE login_id IS NULL")
            self._db.executemany(
                "UPDATE tokens SET login_id=? WHERE token_sha256=?",
                [(new_login_id(), r["token_sha256"]) for r in unnamed.fetchall()],
            )
            self._measure_old_runs()
            self._collapse_registrations()
            self._db.execute(
                "INSERT OR REPLACE INTO meta VALUES ('schema', ?)", (str(SCHEMA_VERSION),)
            )

    def _measure_old_runs(self) -> None:
        """A run from before schema 9 gets the machine of the latest node of its name, and its
        task's size, so that the rates start from the history there is."""
        machines = {
            a["name"]: machine_of(a["name"], json.loads(a["machine"] or "{}"))
            for a in self._db.execute("SELECT name, machine FROM agents ORDER BY registered_at")
        }
        old = self._db.execute(
            "SELECT u.rowid AS id, u.node, t.photos, t.long_side FROM usage u"
            " LEFT JOIN tasks t ON t.task_id = u.task_id"
            " WHERE u.machine IS NULL AND u.node IS NOT NULL"
        ).fetchall()
        self._db.executemany(
            "UPDATE usage SET machine=?, photos=?, long_side=? WHERE rowid=?",
            [(machines.get(r["node"], r["node"]), r["photos"], r["long_side"], r["id"])
             for r in old],
        )  # fmt: skip

    def _collapse_registrations(self, token_sha256: str | None = None) -> None:
        """One row for a pairing and name: the latest, which takes over the older ones' tasks
        (schema 10; a server kept a row for every start of an agent)."""
        keep: dict[tuple, str] = {}
        old: dict[str, str] = {}
        holding: set[str] = set()
        if token_sha256:  # at a registration: not the rows that still hold a task
            rows = self._db.execute("SELECT agent_id FROM tasks WHERE state='leased'")
            holding = {r["agent_id"] for r in rows}
        for row in self._db.execute(
            "SELECT agent_id, token_sha256, name FROM agents WHERE token_sha256 IS NOT NULL"
            " AND (? IS NULL OR token_sha256=?) ORDER BY registered_at DESC, rowid DESC",
            (token_sha256, token_sha256),
        ):
            kept = keep.setdefault((row["token_sha256"], row["name"]), row["agent_id"])
            if kept != row["agent_id"] and row["agent_id"] not in holding:
                old[row["agent_id"]] = kept
        if not old:
            return
        for task in self._db.execute(
            "SELECT task_id, agent_id, holders FROM tasks WHERE holders IS NOT NULL"
            " OR agent_id IS NOT NULL"
        ).fetchall():
            holders = json.loads(task["holders"] or "[]")
            if task["agent_id"] not in old and not any(h in old for h in holders):
                continue
            self._db.execute(
                "UPDATE tasks SET agent_id=?, holders=? WHERE task_id=?",
                (old.get(task["agent_id"], task["agent_id"]),
                 json.dumps(list(dict.fromkeys(old.get(h, h) for h in holders))),
                 task["task_id"]),
            )  # fmt: skip
        self._db.executemany("DELETE FROM agents WHERE agent_id=?", [(a,) for a in old])

    def _write_ahead(self) -> None:
        """A save goes to a log, and to the disk for certain only at a checkpoint (ADR-0032)."""
        try:
            self._db.execute("PRAGMA journal_mode=wal")
        except sqlite3.OperationalError as exc:  # another program reads it: at the next start
            log.warning("the database stays without a write-ahead log for now: %s", exc)
            return
        self._db.execute("PRAGMA synchronous=normal")

    def _refuse_a_newer_schema(self) -> None:
        if not self._db.execute("SELECT 1 FROM sqlite_master WHERE name='meta'").fetchone():
            return
        row = self._db.execute("SELECT value FROM meta WHERE key='schema'").fetchone()
        if row and int(row["value"]) > SCHEMA_VERSION:
            raise SchemaError(
                f"this server's database has schema {row['value']}, written by a newer Recce;"
                f" this one knows up to {SCHEMA_VERSION}. Run the newer server."
            )

    def _place_waiting(self) -> None:
        """What a look at the queue needs of each unfinished task, taken again at a start: an
        update may have changed what a stage needs."""
        with self._lock, self._db:
            rows = self._db.execute(
                "SELECT task_id, job_id, stage, params FROM tasks"
                " WHERE state IN ('queued', 'leased')"
            ).fetchall()
            specs: dict[str, dict] = {}
            for row in rows:
                if row["stage"] not in STAGES:
                    continue
                if row["job_id"] not in specs:
                    specs[row["job_id"]] = self._spec(row["job_id"])
                placed = self._placement(specs[row["job_id"]], row["stage"],
                                         json.loads(row["params"]))  # fmt: skip
                self._db.execute(
                    "UPDATE tasks SET need_gb=?, targets=?, photos=?, long_side=?, extra=?"
                    " WHERE task_id=?",
                    (*placed, row["task_id"]),
                )

    def _spec(self, job_id: str) -> dict:
        row = self._db.execute("SELECT spec FROM jobs WHERE job_id=?", (job_id,)).fetchone()
        return json.loads(row["spec"]) if row else {}

    @staticmethod
    def _placement(spec: dict, stage: str, params: dict) -> tuple:
        """(need_gb, targets, photos, long_side, extra) of a task of the job."""
        photos = (spec.get("counts") or {}).get("photos", 0)
        long_side = spec.get("long_side", 0)
        names = spec.get("targets", {}).get(stage)
        if stage == "sfm/colmap" and spec.get("image_pixels"):
            # Asked of placement only: a task's own parameters are its cache key.
            params = params | {"image_pixels": spec["image_pixels"]}
        return (
            STAGES[stage].least_gb(photos, long_side, params),
            None if names is None else json.dumps(names),
            photos,
            long_side,
            int(stage in spec.get("extras", ())),
        )

    # tokens

    def add_token(self, token_sha256: str, client_name: str, role: str | None = None) -> None:
        """A pairing made on the server's own machine: a Studio's is the owner's."""
        with self._lock, self._db:
            self._db.execute(
                "INSERT INTO tokens (token_sha256, client_name, created_at, role, member_id,"
                " login_id) VALUES (?,?,?,?,?,?)",
                (
                    token_sha256,
                    client_name,
                    self._clock(),
                    role,
                    None if role == "node" else OWNER,
                    new_login_id(),
                ),
            )

    def is_studio_login(self, token_sha256: str, member_id: str) -> bool:
        with self._lock:
            return bool(
                self._db.execute(
                    "SELECT 1 FROM tokens t WHERE t.token_sha256=? AND t.member_id=?"  # noqa: S608
                    f" AND {STUDIO_LOGIN}",
                    (token_sha256, member_id),
                ).fetchone()
            )

    def is_any_studio_login(self, token_sha256: str) -> bool:
        with self._lock:
            return bool(
                self._db.execute(
                    f"SELECT 1 FROM tokens t WHERE t.token_sha256=? AND {STUDIO_LOGIN}",  # noqa: S608
                    (token_sha256,),
                ).fetchone()
            )

    def retire_replaced(self, old_sha256: str, new_sha256: str) -> bool:
        """End the Studio login that another of the same member stands in for."""
        with self._lock, self._durable():
            row = self._db.execute(
                "SELECT member_id FROM tokens WHERE token_sha256=?", (new_sha256,)
            ).fetchone()
            if row is None or old_sha256 == new_sha256:
                return False
            member = row["member_id"]
            if not self.is_studio_login(new_sha256, member):
                return False
            if not self.is_studio_login(old_sha256, member):
                return False
            self._db.execute("DELETE FROM tokens WHERE token_sha256=?", (old_sha256,))
            return True

    def logins(self, current_sha256: str | None = None) -> list[dict[str, Any]]:
        """The owner's Studios' logins and the nodes'. A member's are only counted."""
        with self._lock:
            rows = self._db.execute(
                f"SELECT t.*, {STUDIO_LOGIN} AS studio FROM tokens t"  # noqa: S608
                " WHERE t.member_id IS NULL OR t.member_id=? ORDER BY t.created_at, t.rowid",
                (OWNER,),
            ).fetchall()
        return [_login(r, current_sha256) for r in rows]

    def login_counts(self) -> dict[str, int]:
        """How many Studio logins each member holds."""
        with self._lock:
            return dict(
                self._db.execute(
                    "SELECT t.member_id, COUNT(*) FROM tokens t"  # noqa: S608
                    f" WHERE t.member_id IS NOT NULL AND {STUDIO_LOGIN} GROUP BY t.member_id"
                ).fetchall()
            )

    def remove_login(self, login_id: str, current_sha256: str | None = None) -> bool:
        """End one of the owner's Studio logins; False for an id the owner is not shown."""
        with self._lock, self._durable():
            row = self._db.execute(
                f"SELECT t.token_sha256, t.member_id, t.client_name, {STUDIO_LOGIN} AS studio"  # noqa: S608
                " FROM tokens t WHERE t.login_id=?",
                (login_id,),
            ).fetchone()
            if row is None or row["member_id"] not in (None, OWNER):
                return False
            if row["token_sha256"] == current_sha256:
                raise LoginError("this is the login you are using")
            if not row["studio"]:
                raise LoginError("a render node's login: unpair the node on the Render nodes page")
            if self.login_counts().get(OWNER, 0) <= 1:
                raise LoginError("the owner's last Studio login stays")
            self._db.execute("DELETE FROM tokens WHERE token_sha256=?", (row["token_sha256"],))
            log.info("login of %s retired", logs.said(row["client_name"] or "?"))
            return True

    # agents

    def register_agent(
        self,
        name: str,
        backends: list[str],
        memory_gb: float | None,
        stages: list[str],
        machine: dict | None = None,
        token_sha256: str | None = None,
        versions: dict[str, str] | None = None,
    ) -> str:
        with self._lock, self._db:
            # A paired node's login is one node's. A row that holds a task keeps its id to
            # itself, so that an earlier run of the node cannot act as this one.
            known = (
                token_sha256
                and self._db.execute(
                    "SELECT a.agent_id FROM agents a JOIN tokens t"
                    " ON t.token_sha256 = a.token_sha256"
                    " WHERE a.token_sha256=? AND a.name=? AND t.role='node' AND a.agent_id NOT IN"
                    " (SELECT agent_id FROM tasks WHERE state='leased' AND agent_id IS NOT NULL)"
                    " ORDER BY a.registered_at DESC, a.rowid DESC",
                    (token_sha256, name),
                ).fetchone()
            )
            agent_id = known["agent_id"] if known else _new_id("agt")
            said = (
                json.dumps(backends),
                memory_gb,
                json.dumps(stages),
                self._clock(),
                self._clock(),
                json.dumps(machine or {}),
                json.dumps(versions or {}),
            )
            if known:
                self._db.execute(
                    "UPDATE agents SET backends=?, memory_gb=?, stages=?, registered_at=?,"
                    " last_seen=?, machine=?, versions=?, resting=NULL, last_resort=0"
                    " WHERE agent_id=?",
                    (*said, agent_id),
                )
            else:
                self._db.execute(
                    "INSERT INTO agents (backends, memory_gb, stages, registered_at, last_seen,"
                    " machine, versions, agent_id, name, token_sha256) VALUES"
                    " (?,?,?,?,?,?,?,?,?,?)",
                    (*said, agent_id, name, token_sha256),
                )
            self._adopt_history(name, machine or {})
            self._forget_starved(name, memory_gb)
            if known:
                self._collapse_registrations(token_sha256)
        return agent_id

    def _adopt_history(self, name: str, machine: dict) -> None:
        """A node that now says its own id takes the runs kept under its host name, unless
        another node of that name has an id of its own."""
        new = machine_of(name, machine)
        old = machine_of(name, {k: v for k, v in machine.items() if k != "node_id"})
        if new == old:
            return
        others = self._db.execute("SELECT name, machine FROM agents").fetchall()
        for other in others:
            said = json.loads(other["machine"] or "{}")
            if said.get("node_id") not in (None, machine["node_id"]) and said.get("host") == old:
                return
        self._db.execute("UPDATE usage SET machine=? WHERE machine=?", (new, old))
        self._follow_key(name, old, new)

    # nodes: a node is one pairing (token); the Studio shows and steers them (RFC-0020)

    def _node_rows(self) -> list[sqlite3.Row]:
        """Each pairing's latest agent registration."""
        return self._db.execute(
            "SELECT a.*, t.client_name, t.paused, t.role, t.created_at AS paired_at"
            " FROM agents a"
            " JOIN tokens t ON t.token_sha256 = a.token_sha256"
            " WHERE a.registered_at = (SELECT MAX(b.registered_at) FROM agents b"
            "   WHERE b.token_sha256 = a.token_sha256)"
            " ORDER BY t.created_at"
        ).fetchall()

    def nodes(self, member_id: str | None = None) -> list[dict[str, Any]]:
        """Every node. For a member (`member_id`), another's task shows only as the node being
        busy, and the counts over everyone's tasks are left out."""
        now = self._clock()
        out = []
        with self._lock, self._db:
            self._reap(now)
            shared = (
                member_id is None
                and self._db.execute(
                    "SELECT 1 FROM members WHERE role='member' AND removed_at IS NULL"
                ).fetchone()
            )
            fleet, down = self._fleet(), self._down(now)
            rows = self._node_rows()
            for row in rows:
                sha = row["token_sha256"]
                ids = [r["agent_id"] for r in self._db.execute(
                    "SELECT agent_id FROM agents WHERE token_sha256=?", (sha,))]  # fmt: skip
                marks = ",".join("?" * len(ids))
                running = self._db.execute(
                    f"SELECT task_id, job_id, stage, created_at, attempts, member_id FROM tasks"  # noqa: S608
                    f" WHERE state='leased' AND lease_expires>=? AND agent_id IN ({marks})",
                    (now, *ids),
                ).fetchone()
                counts = dict(self._db.execute(
                    f"SELECT state, COUNT(*) FROM tasks WHERE agent_id IN ({marks})"  # noqa: S608
                    " GROUP BY state", ids).fetchall())  # fmt: skip
                seen = row["last_seen"] or row["registered_at"]
                online = now - seen <= self.LIVE_S
                state = (
                    "offline" if not online
                    else "paused" if row["paused"]
                    else "busy" if running
                    else "idle"
                )  # fmt: skip
                task = dict(running) if running else None
                if task and task.pop("member_id") != member_id and member_id is not None:
                    task = None
                totals = {"done": counts.get("done", 0), "failed": counts.get("failed", 0)}
                out.append({
                    "id": sha[:12],
                    "name": row["name"],
                    "paired_as": row["client_name"],
                    "state": state,
                    "last_seen_s": round(now - seen, 1),
                    "paired_at": row["paired_at"],
                    "started_at": row["registered_at"],
                    "stages": json.loads(row["stages"]),
                    "role": row["role"],
                    "versions": json.loads(row["versions"] or "{}"),
                    "behind": self._behind(row),
                    "backends": json.loads(row["backends"]),
                    "memory_gb": row["memory_gb"],
                    "machine": json.loads(row["machine"] or "{}"),
                    # What a job names the node by (ADR-0059), and whether the viewer's may.
                    "key": key_of(row),
                    "nameable": member_id is None or takes_members_work(row),
                    "task": task,
                    **(totals if member_id is None else {}),
                })  # fmt: skip
                if member_id is None:
                    machine = machine_of(row["name"], out[-1]["machine"])
                    if speed := fleet.speed(machine):
                        out[-1]["speed"] = speed
                    if marked := self.marked_down(down, machine):
                        out[-1]["marked_down"] = marked
                    out[-1] |= self._housekeeping_of(row, out[-1]["machine"])
                if state == "idle" and row["resting"]:
                    if row["last_resort"] and not set(out[-1]["stages"]) <= self._offered_by(
                        o for o in rows if o["token_sha256"] != sha and not o["resting"]
                    ):
                        out[-1]["on_battery"] = True
                    else:
                        out[-1]["resting"] = row["resting"]
                if shared and not out[-1]["machine"].get("drops_members_files"):
                    out[-1]["warning"] = (
                        "this node keeps members' files, so it takes no member's work: update it"
                    )
        return out

    def _offered_by(self, agents: Iterable[sqlite3.Row]) -> set[str]:
        """The stages these nodes offer, of those live and not paused."""
        return {
            s for a in agents if self._live(a) and not a["paused"] for s in json.loads(a["stages"])
        }

    def _rests(self, agent: sqlite3.Row) -> bool:
        """Whether the node takes nothing: one on battery still takes what no other can."""
        return bool(agent["resting"]) and not agent["last_resort"]

    def _alone(self, task: sqlite3.Row, agent: sqlite3.Row) -> bool:
        """Whether no other node that is not resting could run the task (ADR-0045)."""
        return not any(
            other["token_sha256"] != agent["token_sha256"]
            and not other["resting"]
            and self._could_take(task, other)
            and not self._passed_over(task, self._info(other))
            for other in self._node_rows()
        )

    def _declines(self, task: sqlite3.Row, agent: sqlite3.Row) -> bool:
        """Whether the node, resting, would not be given the task were it to ask."""
        return bool(agent["resting"]) and not (agent["last_resort"] and self._alone(task, agent))

    def _housekeeping_of(self, row: sqlite3.Row, machine: dict) -> dict[str, Any]:
        said: dict[str, Any] = {"takes_commands": bool(machine.get("housekeeping"))}
        if commands := self.commands_of(row["token_sha256"]):
            said["commands"] = commands
        if row["holds"]:
            holds = json.loads(row["holds"])
            said["holds"] = holds | {"age_s": round(self._clock() - holds.pop("at"), 1)}
            keep = holds.get("limits", {}).get("keep_results_h")
            if keep and keep > (window := self.late_result_h()):
                said["keep_note"] = f"results older than the server's {window} h are refused"
        return said

    def queue(
        self, member_id: str | None = None, viewer: str | None = None
    ) -> list[dict[str, Any]]:
        """Tasks waiting, oldest first, with the nodes that could take each now; a member's own
        with `member_id`. `viewer`'s tasks say their place among other members'."""
        nodes = [n for n in self.nodes() if n["state"] in ("idle", "busy")]
        with self._lock:
            held = self._holds(viewer)
            rows = [r for r in self._queued() if member_id in (None, r["member_id"])]
            latest = {a["token_sha256"][:12]: a for a in self._node_rows()}
            infos = [(latest[n["id"]], n["name"]) for n in nodes if n["id"] in latest]
            infos = [(row, name, self._info(row)) for row, name in infos]
            agents = self._paired_agents()
            tried = self._tried()
            reasons: dict[tuple, str | None] = {}
            out = []
            placed = False
            for row in rows:
                able = [
                    name
                    for agent, name, info in infos
                    if self._takes(row, info, tried) and not self._declines(row, agent)
                ]
                entry = {"job_id": row["job_id"], "stage": row["stage"],
                         "waiting_s": round(self._clock() - row["created_at"], 1),
                         "need_gb": row["need_gb"], "can_run": able}  # fmt: skip
                if not able and (reason := self._blocked(row, agents, tried, reasons)):
                    entry["reason"] = reason
                elif able and (reason := held(row)):
                    entry |= {"can_run": [], "reason": reason}
                elif row["member_id"] == viewer and not placed:
                    # The oldest waiting task's place is the member's: one look, not one a task.
                    placed = True
                    if said := self._standing(row):
                        entry["standing"] = said
                out.append(entry)
        return out

    def _info(self, agent: sqlite3.Row) -> _Node:
        return _Node(
            agent["name"],
            frozenset(json.loads(agent["stages"])),
            frozenset(self._behind(agent)),
            frozenset(json.loads(agent["backends"])),
            agent["memory_gb"],
            agent["registered_at"],
            bool(json.loads(agent["machine"] or "{}").get("drops_members_files")),
            _os_of(agent["machine"]),
            key_of(agent),
        )

    def _tried(self) -> set[str]:
        """The queued tasks that have an attempt behind them: only those can be passed over."""
        rows = self._db.execute(
            "SELECT DISTINCT a.task_id FROM tasks t JOIN attempts a ON a.task_id = t.task_id"
            " WHERE t.state='queued' AND a.ending IS NOT NULL"
        )
        return {r["task_id"] for r in rows}

    def _takes(self, task: sqlite3.Row, node: _Node, tried: set[str]) -> bool:
        """Whether the node, asking now, may be given the queued task."""
        stage = task["stage"]
        return (
            stage in node.stages
            and stage not in node.behind
            and bool(node.backends & set(STAGES[stage].backends))
            and self._targeted(task, node.name, node.machine)
            # RFC-0020: never more than the agent's owner allows
            and (node.memory_gb is None or task["need_gb"] <= node.memory_gb)
            and (node.drops or task["member_id"] == OWNER)
            and not self._left_for_roomier(task, node)
            # The holder itself asking is not at work on it, and goes by the rules below.
            and not (
                task["task_id"] in tried and self._awaited(task["task_id"]) not in (None, node.name)
            )
            and not (
                (task["task_id"] in tried or self._remembered(task))
                and (self._passed_over(task, node) or self._waits_for_roomiest(task, node))
            )
        )

    def _awaited(self, task_id: str) -> str | None:
        """The node a lapsed task is still kept for; None when any may have it."""
        row = self._db.execute(
            "SELECT g.name, a.node, a.ending, a.started_at, a.ended_at FROM tasks t"
            " JOIN agents g ON g.agent_id = t.agent_id"
            " JOIN tokens k ON k.token_sha256 = g.token_sha256"
            " JOIN attempts a ON a.task_id = t.task_id"
            " WHERE t.task_id=? AND t.state='queued' ORDER BY a.rowid DESC LIMIT 1",
            (task_id,),
        ).fetchone()
        if row is None or row["ending"] != LAPSED or row["node"] != row["name"]:
            return None
        ran = row["ended_at"] - row["started_at"]
        grace = min(max(ran - LAPSE_GRACE_AFTER_S, 0.0) * LAPSE_GRACE_SHARE, LAPSE_GRACE_MAX_S)
        return row["name"] if self._clock() - row["ended_at"] < grace else None

    @staticmethod
    def _asked_gb(spec: dict, stage: str, photos: int, long_side: int, params: dict) -> float:
        """What the asked size needs, the dense mesh with the sizes its node will give it."""
        if stage == "mesh/openmvs":
            has_depth = bool((spec.get("counts") or {}).get("depth_maps", 1))
            params = memory.dense_sizes(has_depth, long_side)["mesh_dense"] | params
        return STAGES[stage].memory_gb(photos, long_side, params)

    def _left_for_roomier(self, task: sqlite3.Row, node: _Node) -> bool:
        """Whether the stage would reduce its size on this node and another has the memory for the
        asked one. That is judged with the stage's default parameters: a queued task's own are not
        read."""
        stage = STAGES[task["stage"]]
        if stage.least is None or node.memory_gb is None or task["photos"] is None:
            return False
        asked = self._asked_gb(
            self._spec(task["job_id"]), task["stage"], task["photos"], task["long_side"] or 0, {}
        )
        if asked <= node.memory_gb:
            return False
        return any(
            a["name"] != node.name
            and a["memory_gb"] is not None
            and a["memory_gb"] >= asked
            and not a["resting"]
            and self._could_take(task, a)
            # Else each is left to the other: it may have failed there.
            and not self._passed_over(task, self._info(a))
            for a in self._node_rows()
        )

    def _queued(self) -> list[sqlite3.Row]:
        return self._db.execute(
            f"SELECT {_QUEUE_COLUMNS} FROM tasks WHERE state='queued' AND job_id NOT IN"  # noqa: S608
            " (SELECT job_id FROM jobs INDEXED BY jobs_state"
            " WHERE state IN ('failed', 'cancelled'))"
            " ORDER BY created_at, seq, rowid"
        ).fetchall()

    def _standing(self, task: sqlite3.Row) -> str | None:
        """A count of other members' tasks ahead on the node where the task's turn comes first;
        nothing that says whose or what they are."""
        rows = self._queued()
        member = task["member_id"]
        if (
            all(r["member_id"] == member for r in rows)
            and not self._db.execute(
                "SELECT 1 FROM tasks WHERE state='leased' AND member_id!=?", (member,)
            ).fetchone()
        ):
            return None
        held = self._holds()
        tried = self._tried()
        best: tuple[int, str] | None = None
        for agent in self._node_rows():
            if agent["paused"] or self._declines(task, agent) or not self._live(agent):
                continue
            node = self._info(agent)
            if not self._takes(task, node, tried):
                continue
            running = self._db.execute(
                "SELECT COUNT(*) FROM tasks t JOIN agents a ON a.agent_id = t.agent_id"
                " WHERE t.state='leased' AND a.token_sha256=? AND t.member_id!=?",
                (agent["token_sha256"], member),
            ).fetchone()[0]
            takeable = [r for r in rows if not held(r) and self._takes(r, node, tried)]
            found = (running + self._ahead(task, takeable), agent["name"])
            best = found if best is None else min(best, found)
        if best is None or not best[0]:
            return None
        return f"{best[0]} task{'' if best[0] == 1 else 's'} of other members ahead on {best[1]}"

    @staticmethod
    def _behind(agent: sqlite3.Row) -> list[str]:
        """The stages the agent offers at another version than this server's."""
        has = json.loads(agent["versions"] or "{}")
        return sorted(
            s for s in json.loads(agent["stages"])
            if s in STAGES and has.get(s) != STAGES[s].version
        )  # fmt: skip

    def _paired_agents(self) -> list[sqlite3.Row]:
        """Every registration whose pairing still exists, newest first."""
        return self._db.execute(
            "SELECT a.*, t.paused, t.role FROM agents a"
            " JOIN tokens t ON t.token_sha256 = a.token_sha256 ORDER BY a.rowid DESC"
        ).fetchall()

    def _live(self, agent: sqlite3.Row) -> bool:
        return self._clock() - (agent["last_seen"] or agent["registered_at"]) <= self.LIVE_S

    def _blocked(
        self,
        task: sqlite3.Row,
        agents: list[sqlite3.Row],
        tried: set[str],
        known: dict[tuple, str | None],
    ) -> str | None:
        """Why no live node can take the task now; None when one can, busy or not. Tasks that
        differ in nothing placement asks about share one answer in `known`."""
        key = (
            task["stage"], task["targets"], task["need_gb"], task["photos"], task["long_side"],
            task["member_id"] == OWNER,
            task["task_id"] if task["task_id"] in tried or self._remembered(task) else None,
            task["named"] and (task["named"], task["job_id"]),
        )  # fmt: skip
        if key not in known:
            why = self._why_waits if task["named"] else self._why_blocked
            known[key] = why(task, agents)
        if task["named"]:
            return known[key]
        if known[key] and task["stage"] == "sfm/colmap":
            return self._why_no_guided(task) or known[key]
        return known[key]

    def _why_no_guided(self, task: sqlite3.Row) -> str | None:
        """For a task whose Studio asked for guided matching: which nodes it waits for."""
        params = self._db.execute(
            "SELECT params FROM tasks WHERE task_id=?", (task["task_id"],)
        ).fetchone()["params"]
        if json.loads(params).get("guided") != "required":
            return None
        targets = None if task["targets"] is None else json.loads(task["targets"])
        able = self._matching_nodes(task["need_gb"], targets, task["member_id"])
        if not able or any(not a["paused"] and not self._rests(a) and self._live(a) for a in able):
            return None
        names = ", ".join(dict.fromkeys(a["name"] for a in able))
        return (
            f"waiting: the thorough matching needs {task['need_gb']:g} GB; only {names}"
            f" {'has' if len(able) == 1 else 'have'} it, and"
            f" {'it is' if len(able) == 1 else 'none is'} not reachable"
        )

    def _why_blocked(self, task: sqlite3.Row, agents: list[sqlite3.Row]) -> str | None:
        stage = task["stage"]
        offering = [a for a in agents if stage in json.loads(a["stages"])]
        if not offering:
            return f"waiting: no paired node offers {stage}"

        live = [a for a in offering if self._live(a) and not a["paused"]]
        why = self._why_none_of(task, offering, live)
        awake = [a for a in live if not self._rests(a)]
        if why or len(awake) == len(live) or not self._why_none_of(task, offering, awake):
            return why
        said = dict.fromkeys(
            f"{a['name']} is resting ({a['resting']})" for a in live if self._rests(a)
        )
        return f"waiting: {', '.join(said)}"

    def _why_none_of(
        self, task: sqlite3.Row, offering: list[sqlite3.Row], live: list[sqlite3.Row]
    ) -> str | None:
        """Why none of the `live` nodes can take the task, of those `offering` its stage."""
        stage = task["stage"]

        def names(agents: list[sqlite3.Row]) -> str:
            return ", ".join(dict.fromkeys(a["name"] for a in agents))

        if not live:
            return f"waiting: every node with {stage} is offline or paused ({names(offering)})"
        current = [a for a in live if stage not in self._behind(a)]
        if not current:
            has: dict[str, str] = {}
            for a in live:
                version = json.loads(a["versions"] or "{}").get(stage)
                has.setdefault(
                    a["name"],
                    f"{a['name']} has version {version}"
                    if version
                    else f"{a['name']} sends no version (an older agent)",
                )
            return (
                f"waiting: no node has {stage} at version {STAGES[stage].version};"
                f" {', '.join(has.values())}"
            )
        aimed = [a for a in current if self._targeted(task, a["name"], key_of(a))]
        if not aimed:
            return f"waiting: the job aims {stage} at other nodes than {names(current)}"
        backed = [a for a in aimed if set(json.loads(a["backends"])) & set(STAGES[stage].backends)]
        if not backed:
            return f"waiting: {stage} needs a backend that {names(aimed)} lacks"
        if task["member_id"] != OWNER:
            backed = [a for a in backed if self._info(a).drops]
            if not backed:
                return _KEEPS_FILES
        return self._unfit(task, backed)

    def _too_big(self, task: sqlite3.Row, nodes: list[sqlite3.Row]) -> str | None:
        """Why the task can never be taken: every node registered for it, live or not, has less
        memory than it needs. None when one has enough, or none is registered for it."""
        stage = task["stage"]
        # A task that names a node is waited for (ADR-0059).
        if task["named"] is not None:
            return None
        able = [
            a for a in nodes
            if stage in json.loads(a["stages"]) and self._targeted(task, a["name"], key_of(a))
        ]  # fmt: skip
        if not able or any(
            (a["memory_gb"] is None or task["need_gb"] <= a["memory_gb"])
            # Nor is one that an earlier task with this cache key ran out of memory on.
            and not (self._remembered(task) and self._bars(task, a))
            for a in able
        ):
            return None
        return self._unfit(task, able)

    def _unfit(self, task: sqlite3.Row, backed: list[sqlite3.Row]) -> str | None:
        """Why none of the nodes that could run the stage takes this task: its memory need, or
        each of those with room refused it; None when one can."""
        stage = task["stage"]
        need = task["need_gb"]
        roomy = [a for a in backed if a["memory_gb"] is None or need <= a["memory_gb"]]
        if roomy and (failed := self._known_failures(task)):
            short = {f.node for f in failed}
            roomy = [a for a in roomy if not self._bars(task, a)]
            if not roomy:
                return (
                    f"waiting: {stage} ran out of memory on {', '.join(sorted(short))}, and no"
                    " other node that can run it is here"
                )
        if not roomy:
            if STAGES[stage].memory is None and not STAGES[stage].memory_per_photo_gb:
                has = dict.fromkeys(f"{a['name']} has {a['memory_gb']:g}" for a in backed)
                return f"waiting: no node has {need:g} GB for {stage}; {', '.join(has)}"
            photos, long_side = task["photos"], task["long_side"]
            allowed = dict.fromkeys(f"{a['name']} allows {a['memory_gb']:g} GB" for a in backed)
            of = f"{photos} photographs" + (f" at {long_side} px" if long_side else "")
            return f"waiting: {stage} needs {need:g} GB for {of}; {', '.join(allowed)}"
        refused = {a["name"]: self._refusal(task, a["name"], a["registered_at"]) for a in roomy}
        if all(refused.values()):
            said = (f"{name} refused {stage}: {why}" for name, why in refused.items())
            return f"waiting: {', '.join(said)}"
        return None

    def _token_of(self, node_id: str) -> str | None:
        rows = self._db.execute(
            "SELECT token_sha256 FROM tokens WHERE substr(token_sha256, 1, 12) = ?", (node_id,)
        ).fetchall()
        return rows[0]["token_sha256"] if len(rows) == 1 else None

    def set_paused(self, node_id: str, paused: bool) -> bool:
        """A paused node finishes the task it holds and takes no new one."""
        with self._lock, self._durable():
            sha = self._token_of(node_id)
            if sha is None:
                return False
            self._db.execute("UPDATE tokens SET paused=? WHERE token_sha256=?", (int(paused), sha))
            return True

    def replace_token(self, old_sha256: str, new_sha256: str) -> bool:
        """The old pairing gives way to the new one: its pause carries over and its token stops.
        A node's agents go to the new token, so that what it was given is still its own: holding
        the old token is what shows it is the same node."""
        with self._lock, self._durable():
            row = self._db.execute(
                "SELECT paused, role FROM tokens WHERE token_sha256=?", (old_sha256,)
            ).fetchone()
            if row is None:
                return False
            self._db.execute(
                "UPDATE tokens SET paused=? WHERE token_sha256=?", (row["paused"], new_sha256)
            )
            new = self._db.execute(
                "SELECT role FROM tokens WHERE token_sha256=?", (new_sha256,)
            ).fetchone()
            if row["role"] in ("node", None) and new is not None and new["role"] == "node":
                self._db.execute(
                    "UPDATE agents SET token_sha256=? WHERE token_sha256=?",
                    (new_sha256, old_sha256),
                )
                self._db.execute(
                    "UPDATE node_commands SET token_sha256=? WHERE token_sha256=?",
                    (new_sha256, old_sha256),
                )
            self._db.execute("DELETE FROM tokens WHERE token_sha256=?", (old_sha256,))
            return True

    def unpair(self, node_id: str) -> bool:
        """The node's token stops working; it shows as offline and then drops from the list."""
        with self._lock, self._durable():
            sha = self._token_of(node_id)
            if sha is None:
                return False
            self._db.execute("DELETE FROM tokens WHERE token_sha256=?", (sha,))
            self._db.execute("DELETE FROM node_commands WHERE token_sha256=?", (sha,))
            log.info("node %s unpaired", node_id)
            return True

    # jobs

    # An agent seen within this long counts as available (agents poll at most every 60 s).
    LIVE_S = 180.0

    def offered_stages(self) -> set[str]:
        """Every stage some live agent offers at this server's version: one that registered or
        asked for work recently."""
        with self._lock:
            return {
                s
                for a in self._paired_agents()
                if self._live(a)
                for s in set(json.loads(a["stages"])) - set(self._behind(a))
            }

    def _versions_behind(self, stages: list[str]) -> str:
        """For a refusal: which of the stages live nodes have, but at another version."""
        said = []
        with self._lock:
            for a in self._paired_agents():
                if self._live(a):
                    has = json.loads(a["versions"] or "{}")
                    said += [
                        f"{a['name']} has {s} at version {has.get(s) or 'unknown'}, not"
                        f" {STAGES[s].version}"
                        for s in stages
                        if s in self._behind(a)
                    ]
        return "; ".join(dict.fromkeys(said))

    def create_job_of_stored(
        self,
        spec: dict[str, Any],
        mesh_inputs: dict[str, str],
        params: dict,
        inventory: dict | None,
        member_id: str,
    ) -> str:
        """`create_job` for a request: under one lock with removal, so that a job is never made
        of a blob that was removed since it was checked."""
        with self._lock:
            if self._blob_size and any(self._blob_size(s) is None for s in mesh_inputs.values()):
                raise JobError("an input was removed from the server meanwhile: send the job again")
            return self.create_job(spec, mesh_inputs, params, inventory, member_id)

    def create_job(
        self,
        spec: dict[str, Any],
        mesh_inputs: dict[str, str],
        params: dict,
        inventory: dict | None = None,
        member_id: str = OWNER,
    ) -> str:
        """Queue a full_pass job; `mesh_inputs` is the first task's input name -> sha256."""
        # A dense product nobody can render is refused now rather than left waiting; the textured
        # mesh's stages run anywhere and may wait for the first agent to pair.
        heavy = [s for s in recipe_stages(spec) if s not in RECIPE_E2E1_STAGES]
        # A stage aimed at named nodes waits for them: they may be off now.
        offered = self.offered_stages() | set(spec.get("targets", ()))
        missing = [s for s in heavy if s not in offered]
        if missing:
            why = self._versions_behind(missing)
            raise JobError(
                f"no paired render agent can run {', '.join(missing)}" + (f": {why}" if why else "")
            )
        job_id = _new_id("job")
        now = self._clock()
        spec = spec | ({"params": params} if params else {})
        # The look copies are kept on the job and handed to the stages that read colour only: the
        # fusion's cache key must not change with them.
        looks = {k: v for k, v in mesh_inputs.items() if k.startswith("look/")}
        mesh_inputs = {k: v for k, v in mesh_inputs.items() if k not in looks}
        spec = spec | ({"looks": looks} if looks else {})
        # What sfm/colmap reads in place of the preview's snapshot, kept on the job like the looks.
        if solve := mesh_inputs.pop("solve", None):
            spec = spec | {"solve": solve}
        with self._lock, self._db:
            self._require_member(member_id)
            self.check_open_jobs(member_id)
            self.check_room(member_id, 0)
            if "node" in spec:
                try:
                    spec = spec | {"node": self._resolve_node(spec, params, member_id)}
                except NamingError as exc:
                    raise JobError(str(exc)) from exc
            self._db.execute(
                "INSERT INTO jobs (job_id, kind, recipe, spec, state, outputs, error, created_at,"
                " inventory, member_id) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (job_id, spec["kind"], spec["recipe"], json.dumps(spec), "queued", "{}", None, now,
                 json.dumps(inventory) if inventory else None, member_id),
            )  # fmt: skip
            first = recipe_stages(spec)[0]
            if first == "sfm/colmap":
                sfm_inputs = self._sfm_inputs(spec, mesh_inputs)
                # The datasheet's base: no surface, the preview's snapshot if there is one.
                base = {"inputs": {k: v for k, v in mesh_inputs.items() if k == "preview"},
                        "params": {"job_id": job_id, "counts": spec.get("counts", {}),
                                   "fusion": None}}  # fmt: skip
                self._db.execute(
                    "UPDATE jobs SET outputs=? WHERE job_id=?",
                    (json.dumps({"_datasheet": base}), job_id),
                )
                own = {k: params[k] for k in SFM_JOB_PARAMS if k in params}
                self._add_task(job_id, 0, "sfm/colmap", sfm_inputs, {"poses": "prior"} | own)
            else:
                own = {k: v for k, v in params.items() if k in STAGES[first].params}
                self._add_task(job_id, 0, first, mesh_inputs, own)
        return job_id

    @staticmethod
    def _recipe(spec: dict) -> tuple[str, ...]:
        return recipe_stages(spec)

    def check_targets(self, spec: dict) -> None:
        """A stage aimed only at names no paired node has would wait for ever."""
        with self._lock:
            paired = {a["name"] for a in self._paired_agents()}
        for stage, wanted in spec.get("targets", {}).items():
            if stage in recipe_stages(spec) and not paired & set(wanted):
                raise JobError(
                    f"params.targets[{stage}]: no node of this server is called {', '.join(wanted)}"
                )

    @staticmethod
    def _sfm_inputs(spec: dict, source: dict[str, str]) -> dict[str, str]:
        """What sfm/colmap reads. Its matching uses `image/` alone, but it also undistorts the
        look copies into the model it hands to the dense stages, so they are its inputs too: a
        new look makes the model again."""
        named = {
            k: v
            for k, v in source.items()
            if k.startswith("image/") or k in ("poses", "intrinsics", "preview", "positions")
        }
        solve = {"preview": spec["solve"]} if "solve" in spec else {}
        return named | spec.get("looks", {}) | solve

    def _add_task(self, job_id: str, seq: int, stage: str, inputs: dict, params: dict) -> None:
        """Queue a task, or take its outputs from an earlier task of the same member with the same
        cache key: a hit on another's would say what they had processed. A job from scratch
        takes none; its results are stored under the same keys, so that a later job (a product
        added to that pass) takes the latest, its own."""
        job = self._db.execute(
            "SELECT member_id, spec FROM jobs WHERE job_id=?", (job_id,)
        ).fetchone()
        member_id = job["member_id"]
        spec = json.loads(job["spec"])
        note, hit = None, None
        stored = not spec.get("from_scratch")
        if stage == "sfm/colmap" and "guided" not in params:
            guided, note = self._matching(spec, member_id, params)
            # The choice follows which nodes are on, and is in the cache key: a thorough result
            # is taken whatever the choice. A faster one is a reduced result, taken only while
            # the choice is "off", that is while no reachable node can do the thorough matching.
            thorough = params | {"guided": "required"}
            if stored and (hit := self._stored(stage, inputs, thorough, member_id)[0]):
                guided, note = "required", None
            # A product added to a pass stands on the cameras the person has seen.
            elif stored and spec.get("keep_cameras"):
                faster = params | {"guided": "off"}
                if hit := self._stored(stage, inputs, faster, member_id)[0]:
                    guided, note = "off", _KEPT_CAMERAS
            params = params | {"guided": guided}
        placed = self._placement(spec, stage, params)
        task_id = _new_id("tsk")
        key = STAGES[stage].cache_key(inputs, params)
        if stored and not hit:
            hit, said = self._stored(stage, inputs, params, member_id, spec)
            # `note` is set here only where the server chose the faster matching.
            note = (_REUSED_FASTER if hit and note else said) or note
        self._db.execute(
            "INSERT INTO tasks (task_id, job_id, seq, stage, inputs, params, state, outputs,"
            " sizes, created_at, cache_key, produced_by, member_id, need_gb, targets, photos,"
            " long_side, extra) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (task_id, job_id, seq, stage, json.dumps(inputs), json.dumps(params),
             "done" if hit else "queued", hit["outputs"] if hit else None,
             hit["sizes"] if hit else None, self._clock(), key,
             hit["produced_by"] if hit else None, member_id, *placed),
        )  # fmt: skip
        if (wanted := spec.get("node")) and not hit:
            if stage in wanted["stages"]:
                self._db.execute(
                    "UPDATE tasks SET named=? WHERE task_id=?", (wanted["key"], task_id)
                )
            else:
                said = f"{wanted['name']} cannot make this step, so another computer does"
                note = "; ".join(filter(None, (note, said)))
        if note:
            self._db.execute("UPDATE tasks SET note=? WHERE task_id=?", (note, task_id))
        if hit:
            row = self._db.execute("SELECT * FROM tasks WHERE task_id=?", (task_id,)).fetchone()
            self._advance(row, json.loads(hit["outputs"]))

    def _stored(
        self, stage: str, inputs: dict, params: dict, member_id: str, spec: dict | None = None
    ) -> tuple[sqlite3.Row | None, str | None]:
        """The member's latest result for this cache key that may be served, and what the job
        says of it.

        A result made with less than was asked, to fit its node, is served only while no live
        node could make the asked one; otherwise the task runs again there, and its result, being
        later, is the one served from then on. A result made from such an input is reduced too
        and is to be marked so; no stage makes one from a dense mesh today, and the datasheet's
        key holds the mesh's statistics.

        A hit needs every blob (`_whole`): what a node keeps of a failed task's steps only saves
        time, and no stored result depends on it."""
        rows = self._db.execute(
            "SELECT outputs, sizes, produced_by FROM tasks WHERE cache_key=? AND state='done'"
            " AND member_id=? ORDER BY created_at DESC",
            (STAGES[stage].cache_key(inputs, params), member_id),
        ).fetchall()
        for row in rows:
            if not self._whole(STAGES[stage], row):
                continue
            if stage != "mesh/openmvs" or spec is None or not self._reduced(row):
                return row, None
            counts = spec.get("counts") or {}
            asked = self._asked_gb(
                spec, stage, counts.get("photos", 0), spec.get("long_side", 0), params
            )
            if not self._makes_asked(spec, stage, asked, row, member_id):
                return row, (
                    "The stored dense mesh is reused although it was reduced to fit a node: no"
                    f" live node has the {asked:g} GB the asked size needs"
                )
        return None, None

    def _reduced(self, row: sqlite3.Row) -> bool:
        """Whether the stored dense mesh's statistics say it was made smaller than asked."""
        if not self._blob_read:
            return False
        try:
            sha = json.loads(row["outputs"])["mesh_dense_stats"]
            if (self._blob_size(sha) or 0) > _MAX_STATS_BYTES:
                return False
            said = json.loads(self._blob_read(sha))
            return any(name in said for name in _REDUCED_KEYS)
        except (OSError, ValueError, KeyError, TypeError, RecursionError):
            return False

    def _makes_asked(
        self, spec: dict, stage: str, asked: float, row: sqlite3.Row, member_id: str
    ) -> bool:
        """Whether a live node holds the asked size and is roomier than the one that reduced it:
        where one that held it still reduced, the estimate was short, and it is not asked again."""
        made_on = json.loads(row["produced_by"] or "{}").get("memory_gb") or 0
        targets = spec.get("targets", {}).get(stage)
        wanted = spec.get("node")
        for agent in self._node_rows():
            node = self._info(agent)
            if wanted and stage in wanted["stages"] and node.machine != wanted["key"]:
                continue
            if (
                not agent["paused"]
                and self._live(agent)
                and stage in node.stages
                and stage not in node.behind
                and node.backends & set(STAGES[stage].backends)
                and (targets is None or node.name in targets)
                and (node.drops or member_id == OWNER)
                and node.memory_gb is not None
                and node.memory_gb >= asked
                and node.memory_gb > made_on
            ):
                return True
        return False

    def _matching(self, spec: dict, member_id: str, params: dict) -> tuple[str, str | None]:
        """Whether a model is made with guided matching, decided here and not by whichever node
        takes it: "required" when a node that could run it so is reachable now, at work or idle.
        With it what the stage says where the answer is "off". It is one of the task's
        parameters, so of its cache key."""
        need = self._placement(spec, "sfm/colmap", params | {"guided": "required"})[0]
        able = self._matching_nodes(need, spec.get("targets", {}).get("sfm/colmap"), member_id)
        wanted = spec.get("node")
        if wanted and "sfm/colmap" in wanted["stages"]:
            # The named node is waited for, off or not: its own choice is what counts.
            able = [row for row in able if key_of(row) == wanted["key"]]
            return ("required", None) if able else ("off", _UNGUIDED)
        if any(not row["paused"] and self._live(row) for row in able):
            return "required", None
        return "off", _UNREACHABLE if able else _UNGUIDED

    def _matching_nodes(
        self, need: float, targets: list[str] | None, member_id: str
    ) -> list[sqlite3.Row]:
        """The paired nodes, on or off, that could run sfm/colmap needing `need` GB."""
        found = []
        for row in self._node_rows():
            node = self._info(row)
            if (
                "sfm/colmap" in node.stages
                and node.backends & set(STAGES["sfm/colmap"].backends)
                and (targets is None or node.name in targets)
                and (node.drops or member_id == OWNER)
                and (node.memory_gb is None or need <= node.memory_gb)
            ):
                found.append(row)
        return found

    def _named_guided(self, job_id: str) -> bool:
        return "guided" in self._spec(job_id).get("params", {})

    def _reconsider_matching(self, now: float) -> None:
        """The choice is open while no node has the task: one no reachable node has been able to
        take for `guided_wait_s` is made without guided matching, unless the Studio asked."""
        rows = self._db.execute(
            "SELECT * FROM tasks WHERE state='queued' AND stage='sfm/colmap'"
        ).fetchall()
        nodes = self._node_rows() if rows else []
        for row in rows:
            params = json.loads(row["params"])
            asked = self._named_guided(row["job_id"]) or row["named"] is not None
            if params.get("guided") != "required" or asked:
                continue
            since = row["stranded_since"]
            # A silent holder that is waited for (ADR-0029) is still the task's node.
            if self._awaited(row["task_id"]) or any(self._could_take(row, a) for a in nodes):
                since = None
            elif since is None:
                since = now
            elif now - since >= self.guided_wait_s:
                self._make_unguided(row, params | {"guided": "off"})
                continue
            if since != row["stranded_since"]:
                self._db.execute(
                    "UPDATE tasks SET stranded_since=? WHERE task_id=?", (since, row["task_id"])
                )

    def _make_unguided(self, row: sqlite3.Row, params: dict) -> None:
        """Another task in all but name: its parameters, need and cache key together. A node
        that had it before has it no longer, so no guided result is taken for it."""
        placed = self._placement(self._spec(row["job_id"]), row["stage"], params)
        key = STAGES[row["stage"]].cache_key(json.loads(row["inputs"]), params)
        self._db.execute(
            "UPDATE tasks SET params=?, need_gb=?, cache_key=?, note=?, stranded_since=NULL,"
            " agent_id=NULL, holders='[]' WHERE task_id=? AND state='queued'",
            (json.dumps(params), placed[0], key, _UNREACHABLE, row["task_id"]),
        )
        self._keys.pop(row["task_id"], None)
        log.info("task %s: no reachable node for guided matching: made without", row["task_id"])

    def _whole(self, stage: Stage, row: sqlite3.Row) -> bool:
        """Whether a stored result can still be served: the outputs the stage declares, each
        blob there and of the size it was."""
        outputs = json.loads(row["outputs"])
        if stage.output_problems(set(outputs)):
            return False
        if self._blob_size is None:
            return True
        sizes = json.loads(row["sizes"] or "{}")
        for name, sha in outputs.items():
            size = self._blob_size(sha)
            if size is None or (name in sizes and sizes[name] != size):
                return False
        return True

    def _sizes(self, outputs: dict[str, str]) -> dict[str, int | None]:
        return {n: self._blob_size(h) for n, h in outputs.items()} if self._blob_size else {}

    def _inventory(self, stored: str, tasks: list[sqlite3.Row], items: bool) -> dict[str, Any]:
        declared = json.loads(stored)
        found = {"declared": declared["declared"], "verified": declared["verified"]}
        if items:
            found["items"] = declared["items"]
        listed = []
        for task in tasks:
            outputs = json.loads(task["outputs"] or "{}")
            sizes = json.loads(task["sizes"] or "null") or self._sizes(outputs)
            listed.append(
                {
                    "stage": task["stage"],
                    "inputs": len(json.loads(task["inputs"])),
                    "outputs": [
                        {"name": n, "bytes": sizes.get(n), "sha256": outputs[n]}
                        for n in sorted(outputs)
                    ],
                }
            )
        return {"inputs": found, "omitted": declared["omitted"], "tasks": listed}

    def cancel_job(self, job_id: str) -> str | None:
        """Stop an unfinished job, or close a failed one that a late result could still revive;
        returns the state it is in afterwards, None for no such job."""
        with self._lock, self._db:
            job = self._db.execute(
                "SELECT state, outputs FROM jobs WHERE job_id=?", (job_id,)
            ).fetchone()
            if job is None:
                return None
            if job["state"] == "failed" and self._close_to_late_results(job_id):
                return "cancelled"
            if job["state"] in _TERMINAL:
                return job["state"]
            merged = json.loads(job["outputs"])
            merged.pop("_datasheet", None)
            self._db.execute(
                "UPDATE jobs SET state='cancelled', outputs=? WHERE job_id=?",
                (json.dumps(merged), job_id),
            )
            self._cancel_attempts("job_id=?", job_id)
            # A leased task too: its holder's next heartbeat or result is refused.
            self._db.execute(
                "UPDATE tasks SET state='cancelled', lease_expires=NULL"
                " WHERE job_id=? AND state IN ('queued', 'leased')",
                (job_id,),
            )
        return "cancelled"

    def _close_to_late_results(self, job_id: str) -> bool:
        """Cancel a failed job a late result could still revive; False for any other."""
        row = self._db.execute(
            f"SELECT t.task_id FROM tasks t WHERE t.job_id=? AND {OPEN_TO_LATE_RESULT}",  # noqa: S608
            (job_id, self._late_since()),
        ).fetchone()
        if row is None:
            return False
        job = self._db.execute("SELECT outputs FROM jobs WHERE job_id=?", (job_id,)).fetchone()
        merged = json.loads(job["outputs"])
        merged.pop("_datasheet", None)
        self._db.execute(
            "UPDATE jobs SET state='cancelled', error=NULL, outputs=? WHERE job_id=?",
            (json.dumps(merged), job_id),
        )
        self._db.execute(
            "UPDATE tasks SET state='cancelled', error=NULL WHERE task_id=?", (row["task_id"],)
        )
        return True

    def job_member(self, job_id: str) -> str | None:
        with self._lock:
            row = self._db.execute(
                "SELECT member_id FROM jobs WHERE job_id=?", (job_id,)
            ).fetchone()
        return None if row is None else row["member_id"]

    def job_summaries(
        self, member_id: str | None = None, job_id: str | None = None
    ) -> list[dict[str, Any]]:
        """What the server's owner may know of anyone's job: who, when, how far, how big. Nothing
        that names, holds or describes a result. Newest first."""
        with self._lock, self._db:
            self._reap(self._clock())
            jobs = self._db.execute(
                "SELECT j.job_id, j.member_id, m.name, j.state, j.recipe, j.spec, j.created_at"
                " FROM jobs j LEFT JOIN members m ON m.member_id = j.member_id"
                " WHERE (? IS NULL OR j.member_id=?) AND (? IS NULL OR j.job_id=?)"
                " ORDER BY j.created_at DESC, j.rowid DESC",
                (member_id, member_id, job_id, job_id),
            ).fetchall()
            out = []
            for job in jobs:
                spec = json.loads(job["spec"])
                tasks = self._db.execute(
                    "SELECT stage, state, attempts FROM tasks WHERE job_id=? ORDER BY seq",
                    (job["job_id"],),
                ).fetchall()
                stages = self._stages(
                    recipe_stages(spec) if job["recipe"] == "e2e-1" else (),
                    tasks,
                    "cancelled" if job["state"] == "cancelled" else "waiting",
                )
                out.append(
                    {
                        "job_id": job["job_id"],
                        "member_id": job["member_id"],
                        "member": job["name"],
                        "state": job["state"],
                        "stages": [{"stage": s["stage"], "state": s["state"]} for s in stages],
                        "counts": spec.get("counts", {}),
                        "created_at": job["created_at"],
                    }
                )
        return out

    @staticmethod
    def _explain(
        stages: list[dict[str, Any]],
        blocked: dict[str, str],
        turn: dict[str, str],
        before: dict[str, str],
        assigned: dict[str, str],
        conditions: dict[str, str],
    ) -> None:
        """Say under each stage why it waits, how it has gone so far and why its node has it."""
        for stage in stages:
            # A stage back in the queue has no assignment to explain.
            if stage["state"] in ("running", "done", "failed") and stage["stage"] in assigned:
                stage["assigned_because"] = assigned[stage["stage"]]
            if condition := conditions.get(stage["stage"]):
                stage["condition"] = condition
            if reason := blocked.get(stage["stage"]):
                stage |= {"state": "waiting for a node", "reason": reason}
            if said := turn.get(stage["stage"]):
                stage["reason"] = said
            if said := before.get(stage["stage"]):
                stage["reason"] = "; ".join(filter(None, (stage.get("reason"), said)))

    @staticmethod
    def _note_matching(stages: list[dict], tasks: list[sqlite3.Row]) -> None:
        notes = {t["stage"]: t["note"] for t in tasks if t["note"]}
        for stage in stages:
            if said := notes.get(stage["stage"]):
                stage["note"] = said

    def _assigned(self, job_id: str) -> dict[str, str]:
        """By stage, what its latest attempt recorded of why that node was given it."""
        rows = self._db.execute(
            "SELECT t.stage, a.because FROM attempts a JOIN tasks t USING (task_id)"
            " WHERE t.job_id=? AND a.because IS NOT NULL ORDER BY a.rowid",
            (job_id,),
        )
        return {r["stage"]: r["because"] for r in rows}

    def _turns(
        self, tasks: list[sqlite3.Row], blocked: dict[str, str], viewer: str | None
    ) -> dict[str, str]:
        """By stage, why a queued task that a node could take waits its turn, as `viewer` is
        told."""
        held = self._holds(viewer)
        found = {}
        for task in tasks:
            if task["state"] != "queued" or task["stage"] in blocked:
                continue
            said = held(task)
            if not said and (name := self._awaited(task["task_id"])):
                said = f"waiting: for {name}, which stopped answering, to answer again"
            if not said and task["named"]:
                said = self._named_busy(task)
            if not said and task["member_id"] == viewer:
                said = self._standing(task)
            if said:
                found[task["stage"]] = said
        return found

    def job(
        self, job_id: str, items: bool = False, viewer: str | None = None
    ) -> dict[str, Any] | None:
        with self._lock, self._db:
            self._reap(self._clock())
            row = self._db.execute("SELECT * FROM jobs WHERE job_id=?", (job_id,)).fetchone()
            if row is None:
                return None
            done, total = self._db.execute(
                "SELECT SUM(state='done'), COUNT(*) FROM tasks WHERE job_id=?", (job_id,)
            ).fetchone()
            tasks = self._db.execute(
                "SELECT * FROM tasks WHERE job_id=? ORDER BY seq", (job_id,)
            ).fetchall()
            queued = [t for t in tasks if t["state"] == "queued"]
            agents, tried, known = self._paired_agents(), self._tried(), {}
            blocked = {
                t["stage"]: reason
                for t in queued
                if (reason := self._blocked(t, agents, tried, known))
            }
            nodes = self._node_rows()
            never = {t["stage"]: why for t in queued if (why := self._too_big(t, nodes))}
            blocked |= never
            before = {
                t["stage"]: said
                for t in tasks
                if t["state"] in ("queued", "leased") and (said := self._before(t))
            }
            turn = self._turns(tasks, blocked, viewer)
            assigned = self._assigned(job_id)
            conditions = {
                t["stage"]: said
                for t in queued
                if t["stage"] in blocked
                and t["stage"] not in never
                and (said := self._condition(t, agents))
            }
        conditions |= {
            t["stage"]: WORKING_ON_BATTERY
            for t in tasks
            if t["state"] == "leased" and t["on_battery"]
        }
        spec = json.loads(row["spec"])
        total_tasks = len(recipe_stages(spec)) if row["recipe"] == "e2e-1" else total
        out: dict[str, Any] = {
            "state": row["state"],
            "progress": 1.0
            if row["state"] == "done"
            else min(1.0, (done or 0) / max(total_tasks, 1)),
            "outputs": {k: v for k, v in json.loads(row["outputs"]).items() if k != "_datasheet"},
            "stages": self._stages(
                recipe_stages(spec) if row["recipe"] == "e2e-1" else (),
                tasks,
                "cancelled" if row["state"] == "cancelled" else "waiting",
            ),
        }
        self._explain(out["stages"], blocked, turn, before, assigned, conditions)
        self._say_node(out, spec, queued, blocked | turn)
        self._note_matching(out["stages"], tasks)
        errors = {t["stage"]: t["error"] for t in tasks if t["state"] == "failed"}
        warnings = self._stage_warnings(tasks)
        for stage in out["stages"]:
            if said := warnings.get(stage["stage"]):
                stage["warning"] = said
            if said := errors.get(stage["stage"]):
                stage["error"] = said
            if stage["stage"] in never:
                stage["blocked"] = True
        if said := [*json.loads(row["warnings"] or "[]"), *warnings.values()]:
            out["warnings"] = said
        if never:
            out |= {"blocked": True, "blocked_reason": "; ".join(never.values())}
        if row["error"]:
            out["error"] = row["error"]
            # For a Studio that follows a failed job: how long a node may still hand it in.
            out["late_result_h"] = self.late_result_h()
        if row["inventory"]:  # none for a job made before it was kept
            out["inventory"] = self._inventory(row["inventory"], tasks, items)
        return out

    @staticmethod
    def _stages(
        recipe: tuple[str, ...], tasks: list[sqlite3.Row], unstarted: str
    ) -> list[dict[str, Any]]:
        """Every stage of the recipe in order; one with no task yet is `unstarted`."""
        by_stage = {t["stage"]: t for t in tasks}
        names = recipe or tuple(by_stage)
        return [
            {
                "stage": name,
                "state": _STAGE_STATE.get(by_stage[name]["state"], by_stage[name]["state"])
                if name in by_stage
                else unstarted,
                "attempts": by_stage[name]["attempts"] if name in by_stage else 0,
            }
            for name in names
        ]

    # attempts

    def _end_attempt(
        self,
        task_id: str,
        ending: str | None,
        used_until: float | None = None,
        peak: int | None = None,
    ) -> None:
        """How the task's latest attempt ended; None: it goes on after all. `used_until`: when
        the node stopped working at it, where that is not now."""
        attempt = self._db.execute(
            "SELECT rowid, * FROM attempts WHERE task_id=? ORDER BY rowid DESC LIMIT 1",
            (task_id,),
        ).fetchone()
        if attempt is None:
            return
        now = self._clock()
        self._db.execute(
            "UPDATE attempts SET ending=?, ended_at=? WHERE rowid=?",
            (ending, None if ending is None else now, attempt["rowid"]),
        )
        self._account(attempt, _outcome_of(ending), used_until or now, peak)

    def _cancel_attempts(self, where: str, value: str) -> None:
        """End the attempts of the leased tasks that are about to be cancelled."""
        rows = self._db.execute(
            f"SELECT task_id FROM tasks WHERE state='leased' AND {where}",  # noqa: S608
            (value,),
        ).fetchall()
        for row in rows:
            self._end_attempt(row["task_id"], "cancelled")

    def _before(self, task: sqlite3.Row) -> str | None:
        """Why the task is being tried again: "attempt 3; before: x3 stopped answering, twice";
        and the silences its nodes went on from."""
        rows = self._db.execute(
            "SELECT node, ending, detail FROM attempts WHERE task_id=? ORDER BY rowid",
            (task["task_id"],),
        ).fetchall()
        counts = Counter(
            f"{r['node']} {r['ending']}" for r in rows if r["ending"] not in (None, "done")
        )
        silences: dict[str, list[int]] = {}
        for r in rows:
            if went := json.loads(r["detail"] or "{}").get("silent_s"):
                silences.setdefault(r["node"], []).extend(went)
        parts = []
        if counts:
            said = "; ".join(
                phrase + {1: "", 2: ", twice"}.get(n, f", {n} times")
                for phrase, n in counts.items()
            )
            attempt = task["attempts"] + (task["state"] == "queued")
            parts.append(f"attempt {attempt}; before: {said}")
        for node, went in silences.items():
            how = f"for {went[0]} s" if len(went) == 1 else f"{len(went)} times, for up to"
            how += "" if len(went) == 1 else f" {max(went)} s"
            parts.append(f"{node} stopped answering {how}, then went on")
        return "; ".join(parts) or None

    # where a task may go again

    def _refusal(self, task: sqlite3.Row, name: str, registered_at: float) -> str | None:
        """What the node said when it would not start the task; None when it did not, or has
        registered again since (its limit may be another now)."""
        row = self._db.execute(
            "SELECT ending, ended_at FROM attempts WHERE task_id=? AND node=? AND ended_at>=?"
            " AND substr(ending, 1, ?)=? ORDER BY rowid DESC",
            (task["task_id"], name, registered_at, len(_REFUSED), _REFUSED),
        ).fetchone()
        if row is None:
            return None
        said = row["ending"].removeprefix(_REFUSED)
        if said.startswith(_NO_ROOM) and self._clock() - row["ended_at"] > _NO_ROOM_S:
            return None
        return said

    def _deaths(self, task: sqlite3.Row) -> dict[str, list[float]]:
        """When each node died in the task."""
        found: dict[str, list[float]] = {}
        for row in self._db.execute(
            "SELECT node, ended_at FROM attempts"
            " WHERE task_id=? AND ending IN (?,?) ORDER BY rowid",
            (task["task_id"], *_DIED),
        ):
            found.setdefault(row["node"], []).append(row["ended_at"])
        return found

    def _could_take(self, task: sqlite3.Row, agent: sqlite3.Row) -> bool:
        """Whether the node could be given the task, were it to ask now."""
        stage = task["stage"]
        return (
            not agent["paused"]
            and self._live(agent)
            and stage in json.loads(agent["stages"])
            and stage not in self._behind(agent)
            and bool(set(json.loads(agent["backends"])) & set(STAGES[stage].backends))
            and self._targeted(task, agent["name"], key_of(agent))
            and (agent["memory_gb"] is None or task["need_gb"] <= agent["memory_gb"])
            and (task["member_id"] == OWNER or self._info(agent).drops)
            and not self._refusal(task, agent["name"], agent["registered_at"])
            and not self._bars(task, agent)
        )

    def _memory_failures(self, task_id: str) -> list[_MemoryFailure]:
        """The attempts at the task that ran out of memory, in order."""
        found = []
        for row in self._db.execute(
            "SELECT node, detail FROM attempts WHERE task_id=? AND substr(ending, 1, ?)=?"
            " ORDER BY rowid",
            (task_id, len(_STARVED), _STARVED),
        ):
            said = json.loads(row["detail"] or "{}").get("memory") or {}
            found.append(
                _MemoryFailure(row["node"], *(said.get(n) for n in _MemoryFailure._fields[1:]))
            )
        return found

    def _known_failures(self, task: sqlite3.Row) -> list[_MemoryFailure]:
        """The task's own memory failures and those of earlier tasks with its cache key."""
        return self._memory_failures(task["task_id"]) + self._remembered(task)

    def _cache_key_of(self, task_id: str) -> str:
        """The key of the task's inputs and parameters as stored: not of a tighter plan."""
        if task_id not in self._keys:
            row = self._db.execute(
                "SELECT stage, inputs, params FROM tasks WHERE task_id=?", (task_id,)
            ).fetchone()
            self._keys[task_id] = STAGES[row["stage"]].cache_key(
                json.loads(row["inputs"]), json.loads(row["params"])
            )
        return self._keys[task_id]

    def _starved_rows(self, key: str) -> list[dict]:
        """What is remembered under a `meta` key, without what has expired."""
        row = self._db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        edge = self._clock() - STARVED_KEPT_S
        return [] if row is None else [e for e in json.loads(row["value"]) if e["at"] > edge]

    def _keep_starved(self, key: str, entries: list[dict]) -> None:
        if entries:
            self._db.execute("INSERT OR REPLACE INTO meta VALUES (?,?)", (key, json.dumps(entries)))
        else:
            self._db.execute("DELETE FROM meta WHERE key=?", (key,))

    def _starved_keys(self) -> list[str]:
        # A range of the primary key: nothing else is read where nothing is remembered.
        rows = self._db.execute(
            "SELECT key FROM meta WHERE key>? AND key<?",
            (_STARVED_META, _STARVED_META[:-1] + ";"),
        )
        return [r["key"] for r in rows]

    def _starved_key(self, task: sqlite3.Row) -> str:
        """By member as a stored result is reused: one member's failure says nothing to another,
        who has made no attempt."""
        return f"{_STARVED_META}{task['member_id']}:{self._cache_key_of(task['task_id'])}"

    def _remembered(self, task: sqlite3.Row) -> list[_MemoryFailure]:
        """What ran out of memory, and where, for this member's tasks with this cache key;
        nothing for a job from scratch, which is how a new attempt is asked for."""
        if not self._starved_keys():
            return []
        entries = self._starved_rows(self._starved_key(task))
        if not entries:
            return []
        job_id = task["job_id"]
        if job_id not in self._scratch:
            self._scratch[job_id] = bool(self._spec(job_id).get("from_scratch"))
        if self._scratch[job_id]:
            return []
        return [_MemoryFailure(*(e.get(name) for name in _MemoryFailure._fields)) for e in entries]

    def _remember_starved(self, row: sqlite3.Row) -> None:
        """Keep the task's latest memory failure by its member and cache key. Not a refusal before
        start, which costs the next task seconds."""
        failure = self._memory_failures(row["task_id"])[-1]
        if failure.refused_before_start:
            return
        key = self._starved_key(row)
        tight = STAGES[row["stage"]].plans_tighter and row["cache_key"] is None
        entry = failure._asdict() | {"tight": tight, "at": self._clock(), "stage": row["stage"]}
        kept = [
            e for e in self._starved_rows(key)
            if (e["node"], e["tight"]) != (failure.node, tight)
        ]  # fmt: skip
        self._keep_starved(key, [*kept, entry])

    def _forget_starved(self, name: str, memory_gb: float | None) -> None:
        """A node that registers with a larger allowance than it failed under may try again."""
        for key in self._starved_keys():
            entries = self._starved_rows(key)
            kept = [
                e for e in entries
                if not (
                    e["node"] == name
                    and memory_gb is not None
                    and e["allowance_gb"] is not None
                    and memory_gb > e["allowance_gb"]
                )
            ]  # fmt: skip
            self._keep_starved(key, kept)

    def _bars(self, task: sqlite3.Row, agent: sqlite3.Row) -> bool:
        return self._barred(task, agent["name"], agent["memory_gb"], _os_of(agent["machine"]))

    def _barred(
        self, task: sqlite3.Row, name: str, memory_gb: float | None, os: str | None
    ) -> bool:
        """Whether memory failures keep the task from the node of this name, allowance and system
        (ADR-0020, ADR-0031).

        A memory failure is a confirmed out-of-memory kill of a step, or the stage's own refusal
        before it starts. The node it happened on is not given that task again. After a kill, the
        task goes to another node only if that node's allowance is at least `ROOMIER` times the
        limit the killed step ran under; a node of the same or a smaller allowance is passed over,
        since it plans with the same constants and would fail the same way. Both conditions hold
        only between nodes of one system: a node of another needs only the stage's own estimate
        (`answered_by`). While such a node is
        live, the roomiest one is preferred (`_waits_for_roomiest`). After the first kill, where
        no live node is roomier and the stage can plan tighter (`Stage.plans_tighter`), the task
        goes back to the same node once, to be planned tighter. A second kill, on any node and
        under any plan, ends the task whatever nodes remain: two agreeing is the stage's estimate
        being wrong, not the machine. A refusal before start costs seconds, so it spends no
        attempt and does not count toward the two; it excludes its node, with no tighter retry,
        and every node whose allowance is below the need it stated. With no eligible node the task
        fails at once and states the step, the limit it died under and the allowance a node would
        need. A node with an unknown allowance counts as not roomier. When the limit is not known
        (an older node), one other node may try, then the task ends.

        A refusal by a stage that had already started (ReconstructMesh, after the densifying) is
        not a kill: it spends its attempt, and excludes its node and those below its need.

        The failures of earlier tasks with the same cache key count here too (`_remembered`,
        ADR-0023), except toward the two kills."""
        every = self._known_failures(task)
        if not every:
            return False
        # Only this task's own two kills end it: an earlier one's leave a roomier node open.
        if sum(f.kill for f in self._memory_failures(task["task_id"])) >= 2:
            return True
        if mine := [f for f in every if f.node == name]:
            return not (
                STAGES[task["stage"]].plans_tighter
                and all(f.kill and not f.tight for f in mine)
                # Not the others that failed: none takes it unchanged, and each would ask back.
                and not self._another_takes(task, {f.node for f in every})
            )
        return not all(f.answered_by(memory_gb, os) for f in every)

    def _waits_for_roomiest(self, task: sqlite3.Row, node: _Node) -> bool:
        """Whether a task that ran out of memory is kept for a live node with a larger allowance
        than this one's."""
        if not self._known_failures(task):
            return False
        mine = node.memory_gb or 0
        return any(
            a["name"] != node.name
            and (a["memory_gb"] or 0) > mine
            and not a["resting"]
            and self._could_take(task, a)
            and not self._passed_over(task, self._info(a))
            for a in self._node_rows()
        )

    def _stage_failures(self, task_id: str) -> dict[str, str]:
        """By node, what the stage failed with there, where that may be the node's doing."""
        rows = self._db.execute(
            "SELECT node, ending FROM attempts WHERE task_id=? AND ending IS NOT NULL"
            " ORDER BY rowid",
            (task_id,),
        )
        return {r["node"]: said for r in rows if (said := faults.blames_the_stage(r["ending"]))}

    def _transfer_failed(self, task_id: str, name: str) -> bool:
        """Whether the node has just failed to fetch or send the task's files."""
        row = self._db.execute(
            "SELECT ending, ended_at FROM attempts WHERE task_id=? AND node=?"
            " ORDER BY rowid DESC LIMIT 1",
            (task_id, name),
        ).fetchone()
        return bool(
            row
            and (row["ending"] or "").startswith("failed: TransferError")
            and self._clock() - row["ended_at"] < RETRY_GRACE_S
        )

    def _another_takes(self, task: sqlite3.Row, but: set[str]) -> bool:
        return any(a["name"] not in but and self._could_take(task, a) for a in self._node_rows())

    def _passed_over(self, task: sqlite3.Row, node: _Node) -> bool:
        """Whether the node is not to be given the task now: it refused it, memory failures keep
        the task from it (`_barred`), or it failed or died in it and another node can take it
        (for good after twice, else for RETRY_GRACE_S)."""
        name = node.name
        if self._refusal(task, name, node.registered_at):
            return True
        if self._barred(task, name, node.memory_gb, node.os):
            return True
        short = {f.node for f in self._memory_failures(task["task_id"])}
        failed = set(self._stage_failures(task["task_id"])) - short
        if name in failed and self._another_takes(task, failed):
            return True
        if self._transfer_failed(task["task_id"], name) and self._another_takes(task, {name}):
            return True
        deaths = self._deaths(task)
        if name not in deaths:
            return False
        others = any(
            a["name"] != name and len(deaths.get(a["name"], ())) < 2 and self._could_take(task, a)
            for a in self._node_rows()
        )
        if not others:
            return False
        return len(deaths[name]) >= 2 or self._clock() - deaths[name][-1] < RETRY_GRACE_S

    # leases

    def _targeted(self, row: sqlite3.Row, agent_name: str, key: str) -> bool:
        """Whether the task's job lets the node of this name and key run its stage."""
        if row["named"] is not None and row["named"] != key:
            return False
        return row["targets"] is None or agent_name in json.loads(row["targets"])

    def _renew_leases(self) -> None:
        """Every lease gets its full length from now: after a restart or a jump of the clock the
        holders have had no way to beat, and none has stopped answering."""
        with self._lock, self._db:
            self._db.execute(
                "UPDATE tasks SET lease_expires=? WHERE state='leased'",
                (self._clock() + self.lease_s,),
            )

    def _note_jump(self, now: float) -> None:
        if self.monotonic is None:
            return
        steady = self.monotonic()
        if self._looked is not None:
            drift = (now - self._looked[0]) - (steady - self._looked[1])
            if abs(drift) > _JUMP_S:
                log.warning("the clock jumped by %.0f s: the leases start again", drift)
                if drift > 0:  # every file now looks that much older than it is
                    self._jumped_at = time.time()
                self._renew_leases()
        self._looked = (now, steady)

    def _reap(self, now: float) -> None:
        """Lapsed leases go back to the queue, or fail at the last attempt. The holder's id stays
        on a requeued task: until another agent is given it, its late result still counts."""
        self._note_jump(now)
        lapsed = self._db.execute(
            "SELECT t.*, j.state AS job_state FROM tasks t JOIN jobs j ON j.job_id = t.job_id"
            " WHERE t.state='leased' AND t.lease_expires<?",
            (now,),
        ).fetchall()
        for row in lapsed:
            # An earlier one of these may have failed the job, which cancelled this one.
            state = self._db.execute(
                "SELECT state FROM tasks WHERE task_id=?", (row["task_id"],)
            ).fetchone()["state"]
            if state != "leased":
                continue
            until = row["lease_expires"]
            log.info("lease lapsed: %s %s of %s", row["task_id"], row["stage"], row["job_id"])
            if row["job_state"] in ("failed", "cancelled"):
                self._end_attempt(row["task_id"], "cancelled", until)
                self._db.execute(
                    "UPDATE tasks SET state='cancelled', lease_expires=NULL WHERE task_id=?",
                    (row["task_id"],),
                )
            elif row["attempts"] >= self.max_attempts:
                self._end_attempt(row["task_id"], LAPSED, until)
                self._fail(row, f"{LAPSE_ERROR} {row['attempts']} times", lapsed=True)
            else:
                self._end_attempt(row["task_id"], LAPSED, until)
                self._db.execute(
                    "UPDATE tasks SET state='queued', lease_expires=NULL WHERE task_id=?",
                    (row["task_id"],),
                )
        self._reconsider_matching(now)
        self._skip_hopeless()

    def _agent_of(self, agent_id: str, token_sha256: str | None) -> sqlite3.Row | None:
        """The agent, None for an unknown one; refused when it is another token's. Without a
        token_sha256 (a pairing from before roles) any agent will do."""
        row = self._db.execute("SELECT * FROM agents WHERE agent_id=?", (agent_id,)).fetchone()
        if token_sha256 is not None and row is not None and row["token_sha256"] != token_sha256:
            raise ForbiddenError("this agent belongs to another pairing")
        return row

    def _heads(
        self, agent: sqlite3.Row, now: float, members: bool
    ) -> tuple[dict[str, sqlite3.Row], Placing | None]:
        """Each member's oldest task the asking node may be given now; with it what placed them,
        None where scoring is off or nothing was takeable."""
        held = self._holds()
        heads: dict[str, sqlite3.Row] = {}
        node, tried = self._info(agent), self._tried()
        queued, placing, scoring = self._queued(), None, self.scores_on()
        for row in queued:
            member = row["member_id"]
            if member in heads or not (members or member == OWNER):
                continue
            if self._takes(row, node, tried) and not held(row) and not self._declines(row, agent):
                if scoring:
                    placing = placing or Placing(self, agent, tried, now)
                    if placing.leaves(row, queued, held):
                        continue
                heads[member] = row
        return heads, placing

    def note_resting(
        self,
        agent_id: str,
        token_sha256: str | None,
        why: str | None,
        battery_if_alone: bool = False,
    ) -> None:
        """What a node's ask for work says of why it takes none; None: it takes work.
        `battery_if_alone`: it rests only for its battery and takes what no other node can."""
        with self._lock, self._db:
            if self._agent_of(agent_id, token_sha256) is None:
                raise KeyError(agent_id)
            self._db.execute(
                "UPDATE agents SET resting=?, last_resort=? WHERE agent_id=?",
                (why, int(battery_if_alone and why == ON_BATTERY), agent_id),
            )

    def lease(
        self, agent_id: str, token_sha256: str | None = None, members: bool = True
    ) -> dict[str, Any] | None:
        """`members`: the caller may be given another member's task, which only a node's own
        login may."""
        with self._lock, self._db:
            agent = self._agent_of(agent_id, token_sha256)
            if agent is None:
                raise KeyError(agent_id)
            now = self._clock()
            self._db.execute("UPDATE agents SET last_seen=? WHERE agent_id=?", (now, agent_id))
            self._reap(now)
            if agent["token_sha256"]:
                paused = self._db.execute(
                    "SELECT paused FROM tokens WHERE token_sha256=?", (agent["token_sha256"],)
                ).fetchone()
                if paused is not None and paused["paused"]:
                    return None
            if self._rests(agent):
                return None
            heads, placing = self._heads(agent, now, members)
            if not heads:
                return None
            row = self._db.execute(
                "SELECT * FROM tasks WHERE task_id=?",
                (self._turn(list(heads.values()))["task_id"],),
            ).fetchone()
            stage = STAGES[row["stage"]]
            because = placing.because(row) if placing else "first to ask: scoring is off"
            if row["named"]:
                because = "chosen for this pass"
            inputs, params = json.loads(row["inputs"]), json.loads(row["params"])
            holders = [*json.loads(row["holders"] or "[]"), agent_id]
            # The key is taken again: a task queued before an update is made by the new code.
            key = stage.cache_key(inputs, params)
            # What the node keeps its finished steps under, whatever this attempt adds.
            resume_key = key
            from_scratch = bool(self._spec(row["job_id"]).get("from_scratch"))
            if stage.plans_tighter and any(
                f.kill and f.node == agent["name"] for f in self._known_failures(row)
            ):
                # Told at the lease and not stored. No key: a result made with less than was
                # asked for is never reused as the asked one.
                params, key = params | {"tighter_plan": True}, None
                because = "again, with a tighter plan: it ran out of memory here"
            self._db.execute(
                "UPDATE tasks SET state='leased', agent_id=?, lease_expires=?,"
                " attempts=attempts+1, holders=?, cache_key=?, held_since=NULL, held_for=NULL,"
                " on_battery=? WHERE task_id=?",
                (
                    agent_id,
                    now + self.lease_s,
                    json.dumps(holders),
                    key,
                    int(bool(agent["resting"])),
                    row["task_id"],
                ),
            )
            self._db.execute(
                "INSERT INTO attempts (task_id, attempt, node, started_at, machine, because)"
                " VALUES (?,?,?,?,?,?)",
                (
                    row["task_id"],
                    row["attempts"] + 1,
                    agent["name"],
                    now,
                    machine_of(agent["name"], json.loads(agent["machine"] or "{}")),
                    because,
                ),
            )
            self._db.execute(
                "UPDATE jobs SET state='running' WHERE job_id=? AND state='queued'",
                (row["job_id"],),
            )
            log.info(
                "lease: %s %s of %s given to %s: %s",
                row["task_id"], row["stage"], row["job_id"], agent["name"], because,
            )  # fmt: skip
            if row["stage"] == "datasheet/full":
                params = params | {"made_by": self._made_by(row, agent["name"])}
            return {
                "task_id": row["task_id"],
                "stage": row["stage"],
                "inputs": inputs,
                "params": params,
                "lease_s": self.lease_s,
                "cache_key": key,
                "resume_key": resume_key,
                # The node then takes no steps another task had done.
                **({"from_scratch": True} if from_scratch else {}),
                "version": stage.version,
                "need_gb": row["need_gb"],  # the agent holds it to its own limit
                # So that a node with no room for them refuses before it fetches.
                "input_sizes": self._sizes(inputs),
                "sized_outputs": True,  # this server reads `{name: {sha256, bytes}}`
                # The node asked as one resting for its battery: it is to keep the task.
                **({"on_battery": True} if agent["resting"] else {}),
                # False: the node deletes what it fetched for it once the task ends.
                "keep": row["member_id"] == OWNER,
            }

    def _made_by(self, sheet: sqlite3.Row, node: str) -> dict[str, Any]:
        """The server, and the node that made each stage of the datasheet's job. Told at the
        lease and not stored: it is no part of the cache key."""
        rows = self._db.execute(
            "SELECT stage, produced_by FROM tasks WHERE job_id=? AND state='done'"
            " AND produced_by IS NOT NULL ORDER BY seq",
            (sheet["job_id"],),
        ).fetchall()
        stages = [{"stage": r["stage"], "node": json.loads(r["produced_by"])["node"]} for r in rows]
        made = {
            "server": self.identity,
            "stages": [*stages, {"stage": sheet["stage"], "node": node}],
            # Beside the list, which older readers compare whole (ADR-0042).
            "versions": {
                r["stage"]: {
                    k: v
                    for k, v in json.loads(r["produced_by"]).items()
                    if k in ("stage_version", "recce", "build") and v
                }
                for r in rows
            },
        }
        # Inside `made_by`: a node of any version copies it, and refuses a parameter it lacks.
        if self._spec(sheet["job_id"]).get("from_scratch"):
            made["from_scratch"] = True
        return made

    # what a node token may reach

    def _held_inputs(self, token_sha256: str) -> list[dict[str, str]]:
        """The inputs of the tasks the token's agents hold (a lapsed lease nobody else took
        included, and a task only lapses failed)."""
        with self._lock:
            rows = self._db.execute(
                "SELECT t.inputs FROM tasks t JOIN agents a ON a.agent_id = t.agent_id"  # noqa: S608
                f" WHERE {STILL_HELD} AND a.token_sha256=?",
                (self._late_since(), token_sha256),
            ).fetchall()
        return [json.loads(r["inputs"]) for r in rows]

    def holds_a_task(self, token_sha256: str) -> bool:
        return bool(self._held_inputs(token_sha256))

    def holds_input(self, token_sha256: str, sha256: str) -> bool:
        return any(sha256 in inputs.values() for inputs in self._held_inputs(token_sha256))

    def _mine(self, task_id: str, agent_id: str, token_sha256: str | None) -> sqlite3.Row:
        """The task as an agent reports on it; `token_sha256` None skips the ownership check."""
        self._agent_of(agent_id, token_sha256)
        row = self._db.execute("SELECT * FROM tasks WHERE task_id=?", (task_id,)).fetchone()
        if row is None:
            raise KeyError(task_id)
        holders = json.loads(row["holders"] or "[]")
        if token_sha256 is not None and agent_id not in (*holders, row["agent_id"]):
            raise ForbiddenError("this task was never given to this agent")
        return row

    @staticmethod
    def _require_held(row: sqlite3.Row, agent_id: str) -> None:
        # A lapsed lease is still the agent's until another one is given the task.
        if row["state"] not in ("leased", "queued") or row["agent_id"] != agent_id:
            raise LeaseError("lease is not held (given away, completed, failed or cancelled)")

    # a task that only lapses failed

    def _open_to(self, row: sqlite3.Row, agent_id: str) -> bool:
        """Whether only lapses failed the task, and the agent was one of its holders."""
        return (
            row["state"] == "failed"
            and agent_id in json.loads(row["holders"] or "[]")
            and not self._lost_its_base(row)
            and self._db.execute(
                f"SELECT 1 FROM tasks t WHERE t.task_id=? AND {OPEN_TO_LATE_RESULT}",  # noqa: S608
                (row["task_id"], self._late_since()),
            ).fetchone()
            is not None
        )

    def _lost_its_base(self, row: sqlite3.Row) -> bool:
        """A job that failed by lapses before the server kept the datasheet's base for a late
        result: the stages after the surface cannot go on to a datasheet without it."""
        if row["stage"] not in ("sfm/colmap", *DENSE_PRODUCTS.values()):
            return False
        job = self._db.execute(
            "SELECT outputs FROM jobs WHERE job_id=?", (row["job_id"],)
        ).fetchone()
        return "_datasheet" not in json.loads(job["outputs"])

    def _reopen(self, row: sqlite3.Row, agent_id: str) -> sqlite3.Row:
        """Undo what the lapses did to the job, and lease the task to the agent."""
        task_id, job_id, stage = row["task_id"], row["job_id"], row["stage"]
        job = self._db.execute("SELECT * FROM jobs WHERE job_id=?", (job_id,)).fetchone()
        if job["state"] == "failed":
            self._db.execute(
                "UPDATE jobs SET state='running', error=NULL WHERE job_id=?", (job_id,)
            )
            # Cancelled by this failure only: the job itself was never cancelled.
            self._db.execute(
                "UPDATE tasks SET state='queued', agent_id=NULL, lease_expires=NULL"
                " WHERE job_id=? AND state='cancelled'",
                (job_id,),
            )
        else:  # a product the job went on without: it is waited for again
            said = [
                w
                for w in json.loads(job["warnings"] or "[]")
                if not w.startswith(f"{stage} did not run")
            ]
            self._db.execute(
                "UPDATE jobs SET warnings=? WHERE job_id=?", (json.dumps(said), job_id)
            )
            self._db.execute(
                "DELETE FROM tasks WHERE job_id=? AND stage='datasheet/full'", (job_id,)
            )
            if stage == "sfm/colmap":  # the dense tasks given up with it are made with its result
                self._db.execute(
                    "DELETE FROM tasks WHERE job_id=? AND state='failed' AND stage IN (?,?)",
                    (job_id, *DENSE_PRODUCTS.values()),
                )
        agent = self._db.execute("SELECT * FROM agents WHERE agent_id=?", (agent_id,)).fetchone()
        self._continue_attempt(row, agent, "it came back after its lease had lapsed")
        self._db.execute(
            "UPDATE tasks SET state='leased', agent_id=?, lease_expires=?, error=NULL"
            " WHERE task_id=?",
            (agent_id, self._clock() + self.lease_s, task_id),
        )
        log.info("task %s %s of %s: taken back by %s", task_id, stage, job_id, agent["name"])
        return self._db.execute("SELECT * FROM tasks WHERE task_id=?", (task_id,)).fetchone()

    def _continue_attempt(self, row: sqlite3.Row, agent: sqlite3.Row, because: str) -> None:
        """The node's own latest attempt goes on; after another node's, one of its own begins."""
        task_id = row["task_id"]
        latest = self._db.execute(
            "SELECT node FROM attempts WHERE task_id=? ORDER BY rowid DESC LIMIT 1", (task_id,)
        ).fetchone()
        if latest and latest["node"] == agent["name"]:
            self._end_attempt(task_id, None)  # it did not stop: it is the same attempt
            return
        if latest and row["state"] != "failed":  # a failed task's history stays as it was
            self._end_attempt(task_id, "cancelled")
        self._db.execute(
            "INSERT INTO attempts (task_id, attempt, node, started_at, machine, because)"
            " VALUES (?,?,?,?,?,?)",
            (task_id, row["attempts"], agent["name"], self._clock(),
             machine_of(agent["name"], json.loads(agent["machine"] or "{}")), because),
        )  # fmt: skip

    def public_url(self) -> str | None:
        with self._lock:
            row = self._db.execute("SELECT value FROM meta WHERE key='public_url'").fetchone()
        return row["value"] if row else None

    def set_public_url(self, url: str | None) -> None:
        with self._lock, self._db:
            if url is None:
                self._db.execute("DELETE FROM meta WHERE key='public_url'")
            else:
                self._db.execute("INSERT OR REPLACE INTO meta VALUES ('public_url', ?)", (url,))

    def claim(self, task_id: str, agent_id: str, token_sha256: str | None = None) -> str:
        """A node with a finished result takes its task back: "held" now its, "busy" another
        node's for now, "gone" wanted by nobody."""
        with self._lock, self._db:
            agent = self._agent_of(agent_id, token_sha256)
            row = self._db.execute("SELECT * FROM tasks WHERE task_id=?", (task_id,)).fetchone()
            if agent is None or row is None:
                return "gone"
            holders = json.loads(row["holders"] or "[]")
            marks = ",".join("?" * len(holders))
            was_given = (
                holders
                and self._db.execute(
                    f"SELECT 1 FROM agents WHERE agent_id IN ({marks}) AND token_sha256 IS ?",  # noqa: S608
                    (*holders, agent["token_sha256"]),
                ).fetchone()
            )
            if not was_given:
                raise ForbiddenError("this task was never given to this node")
            now = self._clock()
            # Any login of the node's may take back what only lapses failed.
            if row["state"] == "failed" and any(self._open_to(row, h) for h in holders):
                row = self._reopen(row, agent_id)
            if row["state"] not in ("queued", "leased"):
                return "gone"
            if row["state"] == "leased" and row["agent_id"] != agent_id:
                holder = self._agent_of(row["agent_id"], None)
                same = holder is not None and holder["token_sha256"] == agent["token_sha256"]
                if not same and row["lease_expires"] >= now:
                    return "busy"
            self._continue_attempt(row, agent, "it had already made the result")
            self._db.execute(
                "UPDATE tasks SET state='leased', agent_id=?, lease_expires=?, holders=?"
                " WHERE task_id=?",
                (agent_id, now + self.lease_s, json.dumps([*holders, agent_id]), task_id),
            )
            self._db.execute("UPDATE agents SET last_seen=? WHERE agent_id=?", (now, agent_id))
        return "held"

    def check_result(
        self,
        task_id: str,
        outputs: dict[str, str],
        agent_id: str,
        token_sha256: str | None = None,
        uploader_sha256: str | None = None,
    ) -> list[str]:
        """Refused unless the lease is held (or this is the same result again), before anything
        is said about a blob: what the server holds is not for a node to ask. With
        `uploader_sha256`, the outputs the node may not name: neither an input of the task nor
        sent by it while it held the task."""
        with self._lock:
            row = self._mine(task_id, agent_id, token_sha256)
            if row["state"] == "done" and row["agent_id"] == agent_id:
                if json.loads(row["outputs"]) == outputs:
                    return []
            if not self._open_to(row, agent_id):
                self._require_held(row, agent_id)
            if uploader_sha256 is None:
                return []
            sent = {
                r["sha256"]
                for r in self._db.execute(
                    "SELECT sha256 FROM node_uploads WHERE task_id=?", (task_id,)
                )
            }
        known = sent | set(json.loads(row["inputs"]).values())
        return sorted(set(outputs.values()) - known)

    def heartbeat(self, task_id: str, agent_id: str, token_sha256: str | None = None) -> int:
        with self._lock, self._db:
            row = self._mine(task_id, agent_id, token_sha256)
            # The result is in: a beat that raced it must not stop the node.
            if row["state"] == "done" and row["agent_id"] == agent_id:
                return self.lease_s
            silent_s = self._silent_since_lapse(task_id, agent_id)
            if self._open_to(row, agent_id):
                row = self._reopen(row, agent_id)
            self._require_held(row, agent_id)
            now = self._clock()
            if row["state"] == "queued":  # a lapse that was only a pause
                self._end_attempt(task_id, None)
            if silent_s is not None:
                self._note_silence(task_id, silent_s)
            self._db.execute(
                "UPDATE tasks SET state='leased', lease_expires=? WHERE task_id=?",
                (now + self.lease_s, task_id),
            )
            # A node at work asks for nothing new; its heartbeat is what says it is alive.
            self._db.execute("UPDATE agents SET last_seen=? WHERE agent_id=?", (now, agent_id))
        return self.lease_s

    def note_power(self, task_id: str, agent_id: str, on_battery: bool) -> bool:
        """What a heartbeat says of the node's power; whether, on battery, it is the only node
        that can do the task, and so is to stay awake."""
        with self._lock, self._db:
            self._db.execute(
                "UPDATE tasks SET on_battery=? WHERE task_id=? AND agent_id=? AND state='leased'",
                (int(on_battery), task_id, agent_id),
            )
            if not on_battery:
                return False
            task = self._db.execute(
                "SELECT * FROM tasks WHERE task_id=? AND agent_id=?", (task_id, agent_id)
            ).fetchone()
            agent = self._db.execute(
                "SELECT * FROM agents WHERE agent_id=?", (agent_id,)
            ).fetchone()
            return task is not None and self._alone(task, agent)

    def _condition(self, task: sqlite3.Row, agents: list[sqlite3.Row]) -> str | None:
        """What a person can do about a blocked task whose nodes rest: the words, or None."""
        able = [a for a in agents if self._could_take(task, a)]
        if not able or not all(self._rests(a) for a in able):
            return None
        if any(a["resting"] == ON_BATTERY for a in able):
            return WAITING_FOR_POWER
        # "This computer" only where there is one it can be.
        if len({a["name"] for a in able}) == 1 and able[0]["resting"] == SHORT_OF_MEMORY:
            return WAITING_FOR_MEMORY
        return None

    def _silent_since_lapse(self, task_id: str, agent_id: str) -> int | None:
        """How long the agent has not been heard from, when its lapse is the latest thing that
        happened to the task; read before this beat is noted."""
        row = self._db.execute(
            "SELECT a.node, a.ending, g.name, g.last_seen FROM attempts a"
            " JOIN agents g ON g.agent_id = ? WHERE a.task_id = ? ORDER BY a.rowid DESC LIMIT 1",
            (agent_id, task_id),
        ).fetchone()
        if row is None or row["ending"] != LAPSED or row["node"] != row["name"]:
            return None
        return round(self._clock() - row["last_seen"])

    def _note_silence(self, task_id: str, silent_s: int) -> None:
        row = self._db.execute(
            "SELECT rowid, node, detail FROM attempts WHERE task_id=? ORDER BY rowid DESC LIMIT 1",
            (task_id,),
        ).fetchone()
        detail = json.loads(row["detail"] or "{}")
        detail.setdefault("silent_s", []).append(silent_s)
        self._db.execute(
            "UPDATE attempts SET detail=? WHERE rowid=?", (json.dumps(detail), row["rowid"])
        )
        log.info("task %s: %s stopped answering for %d s, then went on", task_id, row["node"],
                 silent_s)  # fmt: skip

    def _stage_warnings(self, tasks: list[sqlite3.Row]) -> dict[str, str]:
        """What a finished stage says is short of its purpose: `warning` in its statistics."""
        found: dict[str, str] = {}
        for task in tasks:
            stats = _STATS_OUTPUT.get(task["stage"])
            if stats is None or task["state"] != "done" or not self._blob_read:
                continue
            try:
                sha = json.loads(task["outputs"])[stats]
                if (self._blob_size(sha) or 0) > _MAX_STATS_BYTES:
                    continue
                said = json.loads(self._blob_read(sha)).get("warning")
            except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
                continue  # the answer about the job must not fail for a node's odd output
            if isinstance(said, str) and said:
                found[task["stage"]] = "".join(c for c in said if c.isprintable())[:500]
        return found

    def complete(
        self,
        task_id: str,
        outputs: dict[str, str],
        agent_id: str,
        token_sha256: str | None = None,
        peak_bytes: int | None = None,
    ) -> None:
        with self._lock, self._db:
            row = self._mine(task_id, agent_id, token_sha256)
            # The same result again: the first answer was lost on the way back.
            if row["state"] == "done" and row["agent_id"] == agent_id:
                if json.loads(row["outputs"]) == outputs:
                    return
            if self._open_to(row, agent_id):
                row = self._reopen(row, agent_id)
            self._require_held(row, agent_id)
            # Refused before anything changes: the task stays the node's, to complete again.
            if problem := STAGES[row["stage"]].output_problems(set(outputs)):
                raise OutputError(problem)
            self._db.execute(
                "UPDATE tasks SET state='done', outputs=?, sizes=?, lease_expires=NULL,"
                " error=NULL, produced_by=? WHERE task_id=?",
                (json.dumps(outputs), json.dumps(self._sizes(outputs)),
                 self._producer(agent_id, row["stage"], json.loads(row["params"])), task_id),
            )  # fmt: skip
            self._end_attempt(task_id, "done", peak=peak_bytes)
            name = json.loads(self._producer(agent_id, row["stage"]))["node"]
            log.info("task %s %s done on %s", task_id, row["stage"], name)
            self._advance(row, outputs)

    def _producer(self, agent_id: str, stage: str, params: dict | None = None) -> str:
        """What a result was made by, to judge it by later. The device a camera solve's matching
        ran on is in its statistics."""
        agent = self._db.execute("SELECT * FROM agents WHERE agent_id=?", (agent_id,)).fetchone()
        machine = json.loads(agent["machine"] or "{}")
        made = {
            "node": agent["name"],
            "build": machine.get("build"),
            "recce": machine.get("version"),
            "stage_version": json.loads(agent["versions"] or "{}").get(stage),
            "memory_gb": agent["memory_gb"],
        }
        if params and "guided" in params:
            made["matching"] = params["guided"]
        return json.dumps(made)

    def fail(
        self,
        task_id: str,
        error: str,
        agent_id: str,
        token_sha256: str | None = None,
        retryable: bool = False,
        caller_sha256: str | None = None,
        not_this_node: bool = False,
        peak_bytes: int | None = None,
        memory: dict | None = None,
        steps: list[dict] | None = None,
    ) -> None:
        """A failure of the stage ends the job; a `retryable` one (the network, the node) puts
        the task back until its attempts are spent. A node that restarted has a new agent id:
        it may give back what `caller_sha256`'s earlier registration holds. `not_this_node`: the
        node would not start it, which spends no attempt and keeps the task from that node. A
        StageMemoryError goes by the rule of `_barred`; `memory` holds its facts and `steps` what
        the stage recorded of its steps, both kept with the attempt (an older node sends
        neither)."""
        with self._lock, self._db:
            if retryable and caller_sha256:
                agent_id = self._earlier_self(task_id, agent_id, caller_sha256)
            row = self._mine(task_id, agent_id, token_sha256)
            self._require_held(row, agent_id)
            ending = error if error == RESTARTED else f"failed: {error}"[:_ENDING_CHARS]
            starved = ending.startswith(_STARVED)
            if starved:
                not_this_node = False
            if error == HANDED_BACK:
                ending, not_this_node, retryable = "cancelled", False, True
                self._db.execute("UPDATE tasks SET attempts=attempts-1 WHERE task_id=?", (task_id,))
                row = self._mine(task_id, agent_id, token_sha256)
            if not_this_node:
                ending = f"{_REFUSED}{error}"[:_ENDING_CHARS]
                self._db.execute("UPDATE tasks SET attempts=attempts-1 WHERE task_id=?", (task_id,))
            judged = ending != "cancelled" and not (retryable or not_this_node or starved)
            row = self._released(row, agent_id, error, judged)
            if judged and (again := self._elsewhere(row, agent_id, error)):
                retryable, error = True, again[1]
                if not again[0]:
                    retryable = False
            self._end_attempt(task_id, ending, peak=peak_bytes)
            node = self._db.execute(
                "SELECT name, memory_gb, machine FROM agents WHERE agent_id=?", (agent_id,)
            ).fetchone()
            self._keep_detail(task_id, node, memory if starved else None, steps, starved)
            if starved and node:
                self._remember_starved(row)
            if starved:
                row = self._released(row, agent_id, error, judged=False)
                retryable, error = self._after_starving(row, error)
                row = self._db.execute("SELECT * FROM tasks WHERE task_id=?", (task_id,)).fetchone()
            log.info(
                "task %s %s %s on %s: %s",
                task_id, row["stage"], "refused" if not_this_node else "failed",
                node["name"] if node else "?", logs.said(error),
            )  # fmt: skip
            if not_this_node or (retryable and row["attempts"] < self.max_attempts):
                self._db.execute(
                    "UPDATE tasks SET state='queued', agent_id=NULL, lease_expires=NULL, error=?"
                    " WHERE task_id=?",
                    (error, task_id),
                )
            else:
                self._fail(row, error)

    def _keep_detail(
        self,
        task_id: str,
        node: sqlite3.Row | None,
        memory: dict | None,
        steps: list[dict] | None,
        starved: bool,
    ) -> None:
        """What a failed attempt's node said beyond its message, on the attempt."""
        detail: dict[str, Any] = {}
        if starved:
            detail["memory"] = (memory or {}) | {
                "allowance_gb": node and node["memory_gb"],
                "os": node and _os_of(node["machine"]),
            }
        if steps and len(json.dumps(steps)) <= _MAX_DETAIL_BYTES:
            detail["steps"] = steps
        if detail:
            row = self._db.execute(
                "SELECT rowid, detail FROM attempts WHERE task_id=? ORDER BY rowid DESC LIMIT 1",
                (task_id,),
            ).fetchone()
            if row:  # beside what the attempt already holds: the silences it went on from
                self._db.execute(
                    "UPDATE attempts SET detail=? WHERE rowid=?",
                    (json.dumps(json.loads(row["detail"] or "{}") | detail), row["rowid"]),
                )

    def _after_starving(self, row: sqlite3.Row, error: str) -> tuple[bool, str]:
        """Whether a task whose latest attempt ran out of memory is tried again (`_barred`), and
        what the job says should it end here. A refusal before start gives its attempt back."""
        failed = self._memory_failures(row["task_id"])
        last, kills = failed[-1], [f for f in failed if f.kill]
        attempts = row["attempts"]
        if last.refused_before_start:
            attempts -= 1
            self._db.execute(
                "UPDATE tasks SET attempts=? WHERE task_id=?", (attempts, row["task_id"])
            )
        another = any(self._could_take(row, a) for a in self._node_rows())
        if another and attempts < self.max_attempts:
            return True, error
        need = self._db.execute(
            "SELECT need_gb FROM tasks WHERE task_id=?", (row["task_id"],)
        ).fetchone()["need_gb"]
        said = f"failed on {last.node}: {error}"
        earlier = sorted({f.node for f in failed[:-1]} - {last.node})
        if last.kill and len(kills) >= 2:
            if earlier:
                said += (
                    f"; it had also run out of memory on {', '.join(earlier)}: two nodes"
                    " agreeing means the stage's estimate is wrong, not the machine"
                )
            else:
                said += (
                    "; it ran out of memory there twice, the second time with a tighter plan:"
                    " the stage's estimate is wrong, not the machine"
                )
            return False, said
        if earlier:
            said += f"; it had also run out of memory on {', '.join(earlier)}"
        said += "; no attempt is left" if another else "; no other node can run this step"
        return False, said + _what_it_needs(last, row["stage"], need)

    def _elsewhere(self, row: sqlite3.Row, agent_id: str, error: str) -> tuple[bool, str] | None:
        """For a failure of the stage that may be the node's doing: whether another node is to
        try it, and what the job says should it end here. None: it is the input's, so it ends."""
        kind = faults.classify(error)
        if kind == "input":
            return None
        name = self._db.execute("SELECT name FROM agents WHERE agent_id=?", (agent_id,)).fetchone()[
            "name"
        ]
        before = {n: e for n, e in self._stage_failures(row["task_id"]).items() if n != name}
        if before:  # the second node: the stage, not the machine
            first, said = next(iter(before.items()))
            return False, f"failed on {first}: {said}; and on {name}: {error}"
        if row["attempts"] < self.max_attempts and self._another_takes(row, {name}):
            return True, error
        if kind == "node":
            return False, f"failed on {name}: {error}; no other node can run this step"
        return False, error

    def _earlier_self(self, task_id: str, agent_id: str, token_sha256: str) -> str:
        """The agent the task is leased to when it and `agent_id` are one pairing's, else
        `agent_id`."""
        row = self._db.execute(
            "SELECT t.agent_id FROM tasks t"
            " JOIN agents held ON held.agent_id = t.agent_id"
            " JOIN agents now ON now.agent_id = ?"
            " WHERE t.task_id = ? AND held.token_sha256 = ? AND now.token_sha256 = ?",
            (agent_id, task_id, token_sha256, token_sha256),
        ).fetchone()
        return row["agent_id"] if row else agent_id

    def clear_cache(self, stage: str | None = None) -> int:
        """Forget which stored results may be reused (the jobs that made them keep them), and
        what ran out of memory where."""
        with self._lock, self._db:
            for key in self._starved_keys():
                if stage is None or any(e.get("stage") == stage for e in self._starved_rows(key)):
                    self._db.execute("DELETE FROM meta WHERE key=?", (key,))
            return self._db.execute(
                "UPDATE tasks SET cache_key=NULL WHERE state='done' AND cache_key IS NOT NULL"
                " AND (? IS NULL OR stage=?)",
                (stage, stage),
            ).rowcount

    def _fail(self, row: sqlite3.Row, error: str, lapsed: bool = False) -> None:
        self._db.execute(
            "UPDATE tasks SET state='failed', error=?, lease_expires=NULL WHERE task_id=?",
            (error, row["task_id"]),
        )
        if self._can_go_without(row["job_id"], row["stage"]):
            self._go_on_without(row["task_id"], error)
            return
        job = self._db.execute(
            "SELECT outputs FROM jobs WHERE job_id=?", (row["job_id"],)
        ).fetchone()
        merged = json.loads(job["outputs"]) if job else {}
        if not lapsed:  # a late result goes on from it
            merged.pop("_datasheet", None)
        self._db.execute(
            "UPDATE jobs SET state='failed', error=?, outputs=? WHERE job_id=?",
            (f"{row['stage']}: {error}", json.dumps(merged), row["job_id"]),
        )
        log.info("job %s failed at %s: %s", row["job_id"], row["stage"], logs.said(error))
        # A sibling would run for hours for a job nobody will collect: its holder's next beat or
        # result is refused.
        self._cancel_attempts("job_id=?", row["job_id"])
        self._db.execute(
            "UPDATE tasks SET state='cancelled', lease_expires=NULL"
            " WHERE job_id=? AND state IN ('queued', 'leased')",
            (row["job_id"],),
        )

    def _can_go_without(self, job_id: str, stage: str) -> bool:
        """Whether the job can still deliver something should this stage fail. It cannot without
        the datasheet, nor without what the job starts from when nothing else gives cameras or a
        product: the camera model of photographs alone, the fusion of a depth job that asks for
        nothing from the photographs."""
        stages = recipe_stages(self._spec(job_id))
        if stage == "datasheet/full" or stage not in stages:
            return False
        if stage != stages[0]:
            return True
        return stage == "mesh/tsdf" and "sfm/colmap" in stages

    def _go_on_without(self, task_id: str, why: str) -> None:
        """A product did not come: the job says so and goes on to what does not need it, and to
        its datasheet."""
        row = self._db.execute("SELECT * FROM tasks WHERE task_id=?", (task_id,)).fetchone()
        job_id, stage = row["job_id"], row["stage"]
        job = self._db.execute(
            "SELECT spec, outputs, warnings FROM jobs WHERE job_id=?", (job_id,)
        ).fetchone()
        said = json.loads(job["warnings"] or "[]")
        said.append(f"{stage} did not run, and the job goes on without it: {why}")
        self._db.execute("UPDATE jobs SET warnings=? WHERE job_id=?", (json.dumps(said), job_id))
        spec = json.loads(job["spec"])
        stages = recipe_stages(spec)
        if stage in ("mesh/tsdf", "mesh/textured"):
            if stage == "mesh/tsdf" and "mesh/textured" in stages:
                self._not_run(job_id, stages, "mesh/textured", "there is no fused mesh")
            self._after_failed_surface(row, spec, json.loads(job["outputs"]))
            return
        if stage == "sfm/colmap":
            for dense in (s for s in stages if s in DENSE_PRODUCTS.values()):
                self._not_run(job_id, stages, dense, "there is no camera model")
        self._settle_dense(job_id)

    def _not_run(self, job_id: str, stages: tuple[str, ...], stage: str, why: str) -> None:
        """A stage that lacks what it works from, recorded as failed."""
        self._add_task(job_id, stages.index(stage), stage, {}, {})
        self._db.execute(
            "UPDATE tasks SET state='failed', outputs=NULL, cache_key=NULL, error=?"
            " WHERE job_id=? AND stage=?",
            (f"not run: {why}", job_id, stage),
        )

    def _after_failed_surface(self, row: sqlite3.Row, spec: dict, merged: dict) -> None:
        """On from a fusion or a texture that failed, as from one that was made, without what it
        would have made."""
        task_inputs, task_params = json.loads(row["inputs"]), json.loads(row["params"])
        poses = task_params.get("poses", FUSION_POSES_DEFAULT)
        sheet_inputs = {"preview": task_inputs["preview"]} if task_inputs.get("preview") else {}
        fusion = None
        if "mesh" in merged:  # the texture failed: the fused mesh is there
            sheet_inputs |= {"mesh_ply": merged["mesh_ply"], "mesh_glb": merged["mesh"]}
            fusion = {
                "poses": poses,
                "min_confidence": task_params.get("min_confidence", FUSION_MIN_CONFIDENCE_DEFAULT),
            }
        sheet_params = {"job_id": row["job_id"], "counts": spec.get("counts", {}), "fusion": fusion}
        self._after_surface(row["job_id"], spec, merged, sheet_inputs, sheet_params,
                            task_inputs, poses)  # fmt: skip

    def _settle_dense(self, job_id: str) -> None:
        """The datasheet, once every dense product is made or has failed."""
        stages = recipe_stages(self._spec(job_id))
        found = {
            r["stage"]: r["state"]
            for r in self._db.execute("SELECT stage, state FROM tasks WHERE job_id=?", (job_id,))
        }
        wanted = [s for s in stages if s in DENSE_PRODUCTS.values()]
        over = all(found.get(s) in ("done", "failed") for s in wanted)
        if over and "datasheet/full" not in found:
            self._add_datasheet(job_id)

    def _skip_hopeless(self) -> None:
        """An extra no registered node has the memory for is not waited for. Nor is any task that
        no registered node may take because of a remembered memory failure: nothing would end its
        job."""
        if self._starved_keys():
            rows = self._queued()
        else:
            rows = self._db.execute(
                f"SELECT {_QUEUE_COLUMNS} FROM tasks WHERE state='queued' AND extra=1"  # noqa: S608
            ).fetchall()
        if not rows:
            return
        nodes = self._node_rows()
        for row in rows:
            now = self._db.execute(
                "SELECT state FROM tasks WHERE task_id=?", (row["task_id"],)
            ).fetchone()
            if now["state"] != "queued" or not (row["extra"] or self._remembered(row)):
                continue
            if self._release_if_starved(row):
                continue
            if why := self._too_big(row, nodes):
                why = why.removeprefix("waiting: ")
                self._fail(row, f"skipped: {why}" if row["extra"] else self._given_up(row, why))

    def _given_up(self, task: sqlite3.Row, why: str) -> str:
        """What a job says of a task that remembered failures keep from every node: where it ran
        out, of how much, when, and what helps."""
        ran_out, systems = {}, set()
        for entry in self._starved_rows(self._starved_key(task)):
            systems.add(entry.get("os"))
            limit = entry.get("limit_bytes")
            gb = limit / 1e9 if limit else entry.get("allowance_gb")
            of = f" with {gb:.1f} GB" if gb else ""
            day = time.strftime("%Y-%m-%d", time.gmtime(entry["at"]))
            ran_out[entry["node"]] = f"{entry['node']}{of} on {day}"
        other = " or one of another system" if len(systems - {None}) == 1 else ""
        return (
            f"{why} (it ran out on {', '.join(ran_out.values())}). Pair a node with more"
            f" memory{other}, or make the pass from scratch to try again."
        )

    def _advance(self, row: sqlite3.Row, outputs: dict[str, str]) -> None:
        """The recipe's next step: mesh/tsdf feeds mesh/textured, which feeds datasheet/full, which
        closes the job. The texture works from the inputs and the poses the mesh was fused with."""
        # Both a node's result and a cache hit come through here.
        self._grant(row["member_id"], outputs.values())
        job = self._db.execute("SELECT * FROM jobs WHERE job_id=?", (row["job_id"],)).fetchone()
        spec = json.loads(job["spec"])
        merged = json.loads(job["outputs"])
        if row["stage"] == "mesh/tsdf":
            self._after_tsdf(row, spec, merged, outputs)
        elif row["stage"] == "mesh/textured":
            texture_inputs, texture_params = json.loads(row["inputs"]), json.loads(row["params"])
            inputs = {
                "mesh_ply": merged["mesh_ply"],
                "mesh_glb": merged["mesh"],
                "texture_stats": outputs["texture_stats"],
            }
            if "mesh_textured_glb" in outputs:
                inputs["mesh_textured_glb"] = outputs["mesh_textured_glb"]
                merged["mesh_textured"] = outputs["mesh_textured_glb"]
            if texture_inputs.get("preview"):
                inputs["preview"] = texture_inputs["preview"]
            params = {
                "job_id": row["job_id"],
                "counts": spec.get("counts", {}),
                "fusion": {
                    "poses": texture_params.get("poses", FUSION_POSES_DEFAULT),
                    "min_confidence": texture_params.get(
                        "min_confidence", FUSION_MIN_CONFIDENCE_DEFAULT
                    ),
                },
            }
            merged["texture_stats"] = outputs["texture_stats"]
            self._after_surface(row["job_id"], spec, merged, inputs, params, texture_inputs,
                                texture_params["poses"])  # fmt: skip
        elif row["stage"] == "sfm/colmap":
            merged |= {
                k: outputs[k] for k in ("sfm_stats", "sfm_cameras", "rough_ply") if k in outputs
            }
            self._db.execute(
                "UPDATE jobs SET outputs=? WHERE job_id=?", (json.dumps(merged), row["job_id"])
            )
            stages = recipe_stages(spec)
            for stage in (s for s in stages if s in DENSE_PRODUCTS.values()):
                seq = stages.index(stage)
                own = self._own_params(spec, stage)
                self._add_task(row["job_id"], seq, stage, {"sfm_tar": outputs["sfm_tar"]}, own)
            if spec.get("cameras_only"):
                self._add_datasheet(row["job_id"])
            self._skip_hopeless()
        elif row["stage"] in DENSE_PRODUCTS.values():
            merged |= outputs  # only the names the stage declares (complete checks them)
            self._db.execute(
                "UPDATE jobs SET outputs=? WHERE job_id=?", (json.dumps(merged), row["job_id"])
            )
            self._settle_dense(row["job_id"])
        else:
            merged["datasheet"] = outputs["datasheet"]
            merged.pop("_datasheet", None)
            self._db.execute(
                "UPDATE jobs SET state='done', outputs=? WHERE job_id=?",
                (json.dumps(merged), row["job_id"]),
            )
            log.info("job %s done", row["job_id"])

    def _after_tsdf(self, row: sqlite3.Row, spec: dict, merged: dict, outputs: dict) -> None:
        task_params = json.loads(row["params"])
        inputs = {**json.loads(row["inputs"]), "mesh_ply": outputs["mesh_ply"]}
        # min_confidence shapes the mesh it paints; carried so the datasheet can state it.
        params = {
            "poses": task_params.get("poses", FUSION_POSES_DEFAULT),
            "min_confidence": task_params.get("min_confidence", FUSION_MIN_CONFIDENCE_DEFAULT),
        }
        merged |= {"mesh": outputs["mesh_glb"], "mesh_ply": outputs["mesh_ply"]}
        if "mesh/textured" not in recipe_stages(spec):
            # The fused mesh alone: on to the dense products or the datasheet.
            sheet_inputs = {"mesh_ply": merged["mesh_ply"], "mesh_glb": merged["mesh"]}
            if inputs.get("preview"):
                sheet_inputs["preview"] = inputs["preview"]
            sheet_params = {
                "job_id": row["job_id"], "counts": spec.get("counts", {}), "fusion": params,
            }  # fmt: skip
            self._after_surface(row["job_id"], spec, merged, sheet_inputs, sheet_params,
                                inputs, params["poses"])  # fmt: skip
            return
        # Saved before the next task: a cache hit advances it at once and reads them.
        self._db.execute(
            "UPDATE jobs SET outputs=? WHERE job_id=?", (json.dumps(merged), row["job_id"])
        )
        self._add_task(row["job_id"], 1, "mesh/textured", inputs | spec.get("looks", {}), params)

    def _after_surface(
        self, job_id: str, spec: dict, merged: dict, sheet_inputs: dict, sheet_params: dict,
        source_inputs: dict, poses: str,
    ) -> None:  # fmt: skip
        """The fused surface is done (with or without its texture): the camera model for the
        dense products comes next, or the datasheet. The datasheet waits for every product; what
        it needs so far is kept on the job."""
        merged["_datasheet"] = {"inputs": sheet_inputs, "params": sheet_params}
        self._db.execute("UPDATE jobs SET outputs=? WHERE job_id=?", (json.dumps(merged), job_id))
        stages = recipe_stages(spec)
        if "sfm/colmap" in stages:
            sfm_inputs = self._sfm_inputs(spec, source_inputs)
            seq = stages.index("sfm/colmap")
            own = {k: v for k, v in spec.get("params", {}).items() if k in SFM_JOB_PARAMS}
            self._add_task(job_id, seq, "sfm/colmap", sfm_inputs, {"poses": poses} | own)
        else:
            self._add_datasheet(job_id)

    @staticmethod
    def _own_params(spec: dict, stage: str) -> dict:
        """The job's parameters this stage declares."""
        return {k: v for k, v in spec.get("params", {}).items() if k in STAGES[stage].params}

    def _add_datasheet(self, job_id: str) -> None:
        """The last task: the datasheet, with every product the job made."""
        job = self._db.execute("SELECT * FROM jobs WHERE job_id=?", (job_id,)).fetchone()
        merged = json.loads(job["outputs"])
        base = merged["_datasheet"]
        inputs = dict(base["inputs"])
        made = ("mesh_dense_glb", "mesh_dense_stats", "splat_ply", "splat_stats")
        for name in (*made, "sfm_stats", "rough_ply"):
            if name in merged:
                inputs[name] = merged[name]
        spec = json.loads(job["spec"])
        params = dict(base["params"])
        if "workflow" in spec:
            params["workflow"] = spec["workflow"]
        given_up = {
            r["stage"]
            for r in self._db.execute(
                "SELECT stage FROM tasks WHERE job_id=? AND state='failed'", (job_id,)
            )
        }
        dense = {
            product: own
            for product, stage in DENSE_PRODUCTS.items()
            if stage in recipe_stages(spec)
            and stage not in given_up
            and (own := self._own_params(spec, stage))
        }
        if dense:
            params["dense_params"] = dense
        seq = len(recipe_stages(spec)) - 1
        self._add_task(job_id, seq, "datasheet/full", inputs, params)
