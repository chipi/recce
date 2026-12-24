"""Jobs, tasks, agents and leases, in one SQLite file.

The server is the only writer, so one connection under one lock is enough (RC-04 §2.4: no
Postgres to run). Expiry is judged on the injected clock, never by a background timer: a lapsed
lease is simply offered again the next time an agent asks.
"""

from __future__ import annotations

import json
import secrets
import sqlite3
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ..stages import STAGES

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
"""

# mesh/tsdf fuses the phone's own poses when the job names none (recon.stages.mesh_tsdf).
FUSION_POSES_DEFAULT = "prior"
FUSION_MIN_CONFIDENCE_DEFAULT = 2
RECIPE_E2E1_STAGES = ("mesh/tsdf", "mesh/textured", "datasheet/full")
# Products a full pass can make beyond the textured mesh, and the stage that renders each; both
# start from the shared COLMAP model (plan-products-and-nodes-2026-12-24).
DENSE_PRODUCTS = {"mesh_dense": "mesh/openmvs", "splat": "splat/brush"}
# "mesh" is the fused mesh without its texture; "mesh_textured" is both.
PRODUCTS = ("mesh_textured", "mesh", *DENSE_PRODUCTS)
_TERMINAL = ("done", "failed", "cancelled")


def recipe_stages(spec: dict) -> tuple[str, ...]:
    """The stages a job runs, in order, from the products it asked for."""
    dense = [DENSE_PRODUCTS[p] for p in spec.get("products", ()) if p in DENSE_PRODUCTS]
    sfm = ("sfm/colmap",) if dense else ()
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


def _new_id(prefix: str) -> str:
    return f"{prefix}-{secrets.token_hex(6)}"


class Coordinator:
    def __init__(
        self,
        db_path: Path,
        clock: Callable[[], float],
        lease_s: int = 60,
        max_attempts: int = 3,
    ) -> None:
        self._clock = clock
        self.lease_s = lease_s
        self.max_attempts = max_attempts
        self._lock = threading.RLock()
        self._db = sqlite3.connect(db_path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.executescript(SCHEMA)
        # Added 2026-12-24: when an agent last asked for work, so a refusal counts only live ones.
        columns = {r["name"] for r in self._db.execute("PRAGMA table_info(agents)")}
        if "last_seen" not in columns:
            self._db.execute("ALTER TABLE agents ADD COLUMN last_seen REAL")
        # Added 2026-12-24 for the Studio's node view: which pairing an agent runs under (a node is
        # one pairing; its agent registers again on every start) and what the machine reported.
        for column in ("token_sha256 TEXT", "machine TEXT"):
            if column.split()[0] not in columns:
                self._db.execute(f"ALTER TABLE agents ADD COLUMN {column}")
        token_columns = {r["name"] for r in self._db.execute("PRAGMA table_info(tokens)")}
        if "paused" not in token_columns:
            self._db.execute("ALTER TABLE tokens ADD COLUMN paused INTEGER DEFAULT 0")

    # tokens

    def add_token(self, token_sha256: str, client_name: str) -> None:
        with self._lock, self._db:
            self._db.execute(
                "INSERT INTO tokens (token_sha256, client_name, created_at) VALUES (?,?,?)",
                (token_sha256, client_name, self._clock()),
            )

    def has_token(self, token_sha256: str) -> bool:
        with self._lock:
            row = self._db.execute(
                "SELECT 1 FROM tokens WHERE token_sha256=?", (token_sha256,)
            ).fetchone()
        return row is not None

    # agents

    def register_agent(
        self,
        name: str,
        backends: list[str],
        memory_gb: float | None,
        stages: list[str],
        machine: dict | None = None,
        token_sha256: str | None = None,
    ) -> str:
        agent_id = _new_id("agt")
        with self._lock, self._db:
            self._db.execute(
                "INSERT INTO agents (agent_id, name, backends, memory_gb, stages, registered_at,"
                " last_seen, token_sha256, machine) VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    agent_id,
                    name,
                    json.dumps(backends),
                    memory_gb,
                    json.dumps(stages),
                    self._clock(),
                    self._clock(),
                    token_sha256,
                    json.dumps(machine or {}),
                ),
            )
        return agent_id

    # nodes: a node is one pairing (token); the Studio shows and steers them (RFC-0020)

    def _node_rows(self) -> list[sqlite3.Row]:
        """Each pairing's latest agent registration."""
        return self._db.execute(
            "SELECT a.*, t.client_name, t.paused, t.created_at AS paired_at FROM agents a"
            " JOIN tokens t ON t.token_sha256 = a.token_sha256"
            " WHERE a.registered_at = (SELECT MAX(b.registered_at) FROM agents b"
            "   WHERE b.token_sha256 = a.token_sha256)"
            " ORDER BY t.created_at"
        ).fetchall()

    def nodes(self) -> list[dict[str, Any]]:
        now = self._clock()
        out = []
        with self._lock:
            for row in self._node_rows():
                sha = row["token_sha256"]
                ids = [r["agent_id"] for r in self._db.execute(
                    "SELECT agent_id FROM agents WHERE token_sha256=?", (sha,))]  # fmt: skip
                marks = ",".join("?" * len(ids))
                running = self._db.execute(
                    f"SELECT task_id, job_id, stage, created_at, attempts FROM tasks"  # noqa: S608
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
                out.append({
                    "id": sha[:12],
                    "name": row["name"],
                    "paired_as": row["client_name"],
                    "state": state,
                    "last_seen_s": round(now - seen, 1),
                    "paired_at": row["paired_at"],
                    "started_at": row["registered_at"],
                    "stages": json.loads(row["stages"]),
                    "backends": json.loads(row["backends"]),
                    "memory_gb": row["memory_gb"],
                    "machine": json.loads(row["machine"] or "{}"),
                    "task": dict(running) if running else None,
                    "done": counts.get("done", 0),
                    "failed": counts.get("failed", 0),
                })  # fmt: skip
        return out

    def queue(self) -> list[dict[str, Any]]:
        """Tasks waiting, oldest first, with the nodes that could take each now."""
        nodes = [n for n in self.nodes() if n["state"] in ("idle", "busy")]
        with self._lock:
            rows = self._db.execute(
                "SELECT t.* FROM tasks t JOIN jobs j ON j.job_id = t.job_id"
                " WHERE t.state='queued' AND j.state != 'failed' ORDER BY t.created_at, t.seq"
            ).fetchall()
            out = []
            for row in rows:
                need = self._need_gb(row)
                able = [
                    n["name"] for n in nodes
                    if row["stage"] in n["stages"]
                    and self._targeted(row, n["name"])
                    and (n["memory_gb"] is None or need <= n["memory_gb"])
                ]  # fmt: skip
                out.append({"job_id": row["job_id"], "stage": row["stage"],
                            "waiting_s": round(self._clock() - row["created_at"], 1),
                            "need_gb": need, "can_run": able})  # fmt: skip
        return out

    def _token_of(self, node_id: str) -> str | None:
        rows = self._db.execute(
            "SELECT token_sha256 FROM tokens WHERE substr(token_sha256, 1, 12) = ?", (node_id,)
        ).fetchall()
        return rows[0]["token_sha256"] if len(rows) == 1 else None

    def set_paused(self, node_id: str, paused: bool) -> bool:
        """A paused node finishes the task it holds and takes no new one."""
        with self._lock, self._db:
            sha = self._token_of(node_id)
            if sha is None:
                return False
            self._db.execute("UPDATE tokens SET paused=? WHERE token_sha256=?", (int(paused), sha))
            return True

    def replace_token(self, old_sha256: str, new_sha256: str) -> bool:
        """The old pairing gives way to the new one: its pause carries over and its token stops."""
        with self._lock, self._db:
            row = self._db.execute(
                "SELECT paused FROM tokens WHERE token_sha256=?", (old_sha256,)
            ).fetchone()
            if row is None:
                return False
            self._db.execute(
                "UPDATE tokens SET paused=? WHERE token_sha256=?", (row["paused"], new_sha256)
            )
            self._db.execute("DELETE FROM tokens WHERE token_sha256=?", (old_sha256,))
            return True

    def unpair(self, node_id: str) -> bool:
        """The node's token stops working; it shows as offline and then drops from the list."""
        with self._lock, self._db:
            sha = self._token_of(node_id)
            if sha is None:
                return False
            self._db.execute("DELETE FROM tokens WHERE token_sha256=?", (sha,))
            return True

    # jobs

    # An agent seen within this long counts as available (agents poll at most every 60 s).
    LIVE_S = 180.0

    def offered_stages(self) -> set[str]:
        """Every stage some live agent offers: one that registered or asked for work recently."""
        since = self._clock() - self.LIVE_S
        with self._lock:
            rows = self._db.execute(
                "SELECT stages FROM agents WHERE COALESCE(last_seen, registered_at) >= ?", (since,)
            ).fetchall()
        return {s for r in rows for s in json.loads(r["stages"])}

    def create_job(self, spec: dict[str, Any], mesh_inputs: dict[str, str], params: dict) -> str:
        """Queue a full_pass job; `mesh_inputs` is the first task's input name -> sha256."""
        # A dense product nobody can render is refused now rather than left waiting; the textured
        # mesh's stages run anywhere and may wait for the first agent to pair.
        heavy = [s for s in recipe_stages(spec) if s not in RECIPE_E2E1_STAGES]
        # A stage aimed at named nodes waits for them: they may be off now.
        offered = self.offered_stages() | set(spec.get("targets", ()))
        missing = [s for s in heavy if s not in offered]
        if missing:
            raise JobError(f"no paired render agent can run {', '.join(missing)}")
        job_id = _new_id("job")
        now = self._clock()
        with self._lock, self._db:
            self._db.execute(
                "INSERT INTO jobs VALUES (?,?,?,?,?,?,?,?)",
                (job_id, spec["kind"], spec["recipe"], json.dumps(spec), "queued", "{}", None, now),
            )
            first = recipe_stages(spec)[0]
            if first == "sfm/colmap":
                sfm_inputs = {
                    k: v
                    for k, v in mesh_inputs.items()
                    if k.startswith("image/") or k in ("poses", "intrinsics", "preview")
                }
                # The datasheet's base: no surface, the preview's snapshot if there is one.
                base = {"inputs": {k: v for k, v in sfm_inputs.items() if k == "preview"},
                        "params": {"job_id": job_id, "counts": spec.get("counts", {}),
                                   "fusion": None}}  # fmt: skip
                self._db.execute(
                    "UPDATE jobs SET outputs=? WHERE job_id=?",
                    (json.dumps({"_datasheet": base}), job_id),
                )
                self._add_task(job_id, 0, "sfm/colmap", sfm_inputs, {"poses": "prior"})
            else:
                self._add_task(job_id, 0, first, mesh_inputs, params)
        return job_id

    def _add_task(self, job_id: str, seq: int, stage: str, inputs: dict, params: dict) -> None:
        """Queue a task, or take its outputs from an earlier task with the same cache key."""
        task_id = _new_id("tsk")
        key = STAGES[stage].cache_key(inputs, params)
        hit = self._db.execute(
            "SELECT outputs FROM tasks WHERE cache_key=? AND state='done' LIMIT 1", (key,)
        ).fetchone()
        self._db.execute(
            "INSERT INTO tasks (task_id, job_id, seq, stage, inputs, params, state, outputs,"
            " created_at, cache_key) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (task_id, job_id, seq, stage, json.dumps(inputs), json.dumps(params),
             "done" if hit else "queued", hit["outputs"] if hit else None, self._clock(), key),
        )  # fmt: skip
        if hit:
            row = self._db.execute("SELECT * FROM tasks WHERE task_id=?", (task_id,)).fetchone()
            self._advance(row, json.loads(hit["outputs"]))

    def cancel_job(self, job_id: str) -> str | None:
        """Stop an unfinished job; returns the state it is in afterwards, None for no such job."""
        with self._lock, self._db:
            job = self._db.execute(
                "SELECT state, outputs FROM jobs WHERE job_id=?", (job_id,)
            ).fetchone()
            if job is None:
                return None
            if job["state"] in _TERMINAL:
                return job["state"]
            merged = json.loads(job["outputs"])
            merged.pop("_datasheet", None)
            self._db.execute(
                "UPDATE jobs SET state='cancelled', outputs=? WHERE job_id=?",
                (json.dumps(merged), job_id),
            )
            # A leased task too: its holder's next heartbeat or result is refused.
            self._db.execute(
                "UPDATE tasks SET state='cancelled', lease_expires=NULL"
                " WHERE job_id=? AND state IN ('queued', 'leased')",
                (job_id,),
            )
        return "cancelled"

    def job(self, job_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._db.execute("SELECT * FROM jobs WHERE job_id=?", (job_id,)).fetchone()
            if row is None:
                return None
            done, total = self._db.execute(
                "SELECT SUM(state='done'), COUNT(*) FROM tasks WHERE job_id=?", (job_id,)
            ).fetchone()
            tasks = self._db.execute(
                "SELECT stage, state, attempts FROM tasks WHERE job_id=? ORDER BY seq", (job_id,)
            ).fetchall()
        spec = json.loads(row["spec"])
        total_tasks = len(recipe_stages(spec)) if row["recipe"] == "e2e-1" else total
        out: dict[str, Any] = {
            "state": row["state"],
            "progress": min(1.0, (done or 0) / max(total_tasks, 1)),
            "outputs": {k: v for k, v in json.loads(row["outputs"]).items() if k != "_datasheet"},
            "stages": self._stages(
                recipe_stages(spec) if row["recipe"] == "e2e-1" else (),
                tasks,
                "cancelled" if row["state"] == "cancelled" else "waiting",
            ),
        }
        if row["error"]:
            out["error"] = row["error"]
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

    # leases

    def _need_gb(self, row: sqlite3.Row) -> float:
        """The task's memory need: its stage's base plus a share per photograph of its job."""
        job = self._db.execute("SELECT spec FROM jobs WHERE job_id=?", (row["job_id"],)).fetchone()
        photos = (json.loads(job["spec"]).get("counts") or {}).get("photos", 0) if job else 0
        return STAGES[row["stage"]].memory_gb(photos)

    def _targeted(self, row: sqlite3.Row, agent_name: str) -> bool:
        """Whether the task's job lets the node of this name run its stage."""
        job = self._db.execute("SELECT spec FROM jobs WHERE job_id=?", (row["job_id"],)).fetchone()
        names = json.loads(job["spec"]).get("targets", {}).get(row["stage"]) if job else None
        return names is None or agent_name in names

    def lease(self, agent_id: str) -> dict[str, Any] | None:
        with self._lock, self._db:
            agent = self._db.execute(
                "SELECT * FROM agents WHERE agent_id=?", (agent_id,)
            ).fetchone()
            if agent is None:
                raise KeyError(agent_id)
            stages = set(json.loads(agent["stages"]))
            backends = set(json.loads(agent["backends"]))
            now = self._clock()
            self._db.execute("UPDATE agents SET last_seen=? WHERE agent_id=?", (now, agent_id))
            if agent["token_sha256"]:
                paused = self._db.execute(
                    "SELECT paused FROM tokens WHERE token_sha256=?", (agent["token_sha256"],)
                ).fetchone()
                if paused is not None and paused["paused"]:
                    return None
            rows = self._db.execute(
                "SELECT t.* FROM tasks t JOIN jobs j ON j.job_id = t.job_id"
                " WHERE j.state NOT IN ('failed', 'cancelled')"
                " AND (t.state='queued' OR (t.state='leased' AND t.lease_expires<?))"
                " ORDER BY t.created_at, t.seq",
                (now,),
            ).fetchall()
            memory = agent["memory_gb"]
            for row in rows:
                if row["stage"] not in stages or not backends & set(STAGES[row["stage"]].backends):
                    continue
                if not self._targeted(row, agent["name"]):
                    continue
                if memory is not None and self._need_gb(row) > memory:
                    continue  # RFC-0020: never more than the agent's owner allows
                if row["attempts"] >= self.max_attempts:
                    self._fail(row, f"lease lapsed {row['attempts']} times")
                    continue
                self._db.execute(
                    "UPDATE tasks SET state='leased', agent_id=?, lease_expires=?,"
                    " attempts=attempts+1"
                    " WHERE task_id=?",
                    (agent_id, now + self.lease_s, row["task_id"]),
                )
                self._db.execute(
                    "UPDATE jobs SET state='running' WHERE job_id=? AND state='queued'",
                    (row["job_id"],),
                )
                return {
                    "task_id": row["task_id"],
                    "stage": row["stage"],
                    "inputs": json.loads(row["inputs"]),
                    "params": json.loads(row["params"]),
                    "lease_s": self.lease_s,
                    "cache_key": row["cache_key"],
                    "version": STAGES[row["stage"]].version,
                }
        return None

    def _held(self, task_id: str, agent_id: str | None) -> sqlite3.Row:
        row = self._db.execute("SELECT * FROM tasks WHERE task_id=?", (task_id,)).fetchone()
        if row is None:
            raise KeyError(task_id)
        if row["state"] != "leased" or row["lease_expires"] < self._clock():
            raise LeaseError("lease is not held (lapsed, completed, failed or cancelled)")
        if agent_id is not None and row["agent_id"] != agent_id:
            raise LeaseError("lease is held by another agent")
        return row

    def heartbeat(self, task_id: str, agent_id: str | None = None) -> int:
        with self._lock, self._db:
            row = self._held(task_id, agent_id)
            now = self._clock()
            self._db.execute(
                "UPDATE tasks SET lease_expires=? WHERE task_id=?", (now + self.lease_s, task_id)
            )
            # A node at work asks for nothing new; its heartbeat is what says it is alive.
            self._db.execute(
                "UPDATE agents SET last_seen=? WHERE agent_id=?", (now, row["agent_id"])
            )
        return self.lease_s

    def complete(self, task_id: str, outputs: dict[str, str], agent_id: str | None = None) -> None:
        with self._lock, self._db:
            row = self._held(task_id, agent_id)
            self._db.execute(
                "UPDATE tasks SET state='done', outputs=?, lease_expires=NULL WHERE task_id=?",
                (json.dumps(outputs), task_id),
            )
            self._advance(row, outputs)

    def fail(self, task_id: str, error: str, agent_id: str | None = None) -> None:
        with self._lock, self._db:
            row = self._held(task_id, agent_id)
            self._fail(row, error)

    def _fail(self, row: sqlite3.Row, error: str) -> None:
        self._db.execute(
            "UPDATE tasks SET state='failed', error=? WHERE task_id=?", (error, row["task_id"])
        )
        job = self._db.execute(
            "SELECT outputs FROM jobs WHERE job_id=?", (row["job_id"],)
        ).fetchone()
        merged = json.loads(job["outputs"]) if job else {}
        merged.pop("_datasheet", None)
        self._db.execute(
            "UPDATE jobs SET state='failed', error=?, outputs=? WHERE job_id=?",
            (f"{row['stage']}: {error}", json.dumps(merged), row["job_id"]),
        )
        # A sibling product still queued would run for a job nobody will collect.
        self._db.execute(
            "UPDATE tasks SET state='cancelled' WHERE job_id=? AND state='queued'",
            (row["job_id"],),
        )

    def _advance(self, row: sqlite3.Row, outputs: dict[str, str]) -> None:
        """The recipe's next step: mesh/tsdf feeds mesh/textured, which feeds datasheet/full, which
        closes the job. The texture works from the inputs and the poses the mesh was fused with."""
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
            merged["sfm_stats"] = outputs["sfm_stats"]
            self._db.execute(
                "UPDATE jobs SET outputs=? WHERE job_id=?", (json.dumps(merged), row["job_id"])
            )
            stages = recipe_stages(spec)
            for stage in (s for s in stages if s in DENSE_PRODUCTS.values()):
                seq = stages.index(stage)
                self._add_task(row["job_id"], seq, stage, {"sfm_tar": outputs["sfm_tar"]}, {})
        elif row["stage"] in DENSE_PRODUCTS.values():
            merged |= {k: v for k, v in outputs.items()}
            self._db.execute(
                "UPDATE jobs SET outputs=? WHERE job_id=?", (json.dumps(merged), row["job_id"])
            )
            wanted = [s for s in recipe_stages(spec) if s in DENSE_PRODUCTS.values()]
            finished = {
                r["stage"]
                for r in self._db.execute(
                    "SELECT stage FROM tasks WHERE job_id=? AND state='done'", (row["job_id"],)
                )
            }
            if set(wanted) <= finished:
                self._add_datasheet(row["job_id"])
        else:
            merged["datasheet"] = outputs["datasheet"]
            merged.pop("_datasheet", None)
            self._db.execute(
                "UPDATE jobs SET state='done', outputs=? WHERE job_id=?",
                (json.dumps(merged), row["job_id"]),
            )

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
        self._add_task(row["job_id"], 1, "mesh/textured", inputs, params)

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
            sfm_inputs = {
                k: v
                for k, v in source_inputs.items()
                if k.startswith("image/") or k in ("poses", "intrinsics", "preview")
            }
            seq = stages.index("sfm/colmap")
            self._add_task(job_id, seq, "sfm/colmap", sfm_inputs, {"poses": poses})
        else:
            self._add_datasheet(job_id)

    def _add_datasheet(self, job_id: str) -> None:
        """The last task: the datasheet, with every product the job made."""
        job = self._db.execute("SELECT * FROM jobs WHERE job_id=?", (job_id,)).fetchone()
        merged = json.loads(job["outputs"])
        base = merged["_datasheet"]
        inputs = dict(base["inputs"])
        for name in ("mesh_dense_glb", "splat_ply", "sfm_stats"):
            if name in merged:
                inputs[name] = merged[name]
        spec = json.loads(job["spec"])
        params = dict(base["params"])
        if "workflow" in spec:
            params["workflow"] = spec["workflow"]
        seq = len(recipe_stages(spec)) - 1
        self._add_task(job_id, seq, "datasheet/full", inputs, params)
