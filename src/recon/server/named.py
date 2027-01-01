"""A job that names a render node (ADR-0059). The node is kept by what stays the same when it is
updated or paired again (`scores.machine_of`). The stages it can run when the job is made are
its own (`tasks.named`); the others go as they always do."""

from __future__ import annotations

import json
import sqlite3
import threading
from typing import Any

from ..stages import STAGES
from . import faults
from .members import OWNER
from .scores import machine_of


class NamingError(ValueError):
    """The node cannot be named for this job."""


def key_of(agent: sqlite3.Row) -> str:
    return machine_of(agent["name"], json.loads(agent["machine"] or "{}"))


def takes_members_work(agent: sqlite3.Row) -> bool:
    return agent["role"] == "node" and bool(
        json.loads(agent["machine"] or "{}").get("drops_members_files")
    )


def _free(task: sqlite3.Row) -> dict[str, Any]:
    return dict(task) | {"named": None}


class Naming:
    """The coordinator's side."""

    _db: sqlite3.Connection
    _lock: threading.RLock

    def _named_rows(self, key: str, agents: list[sqlite3.Row]) -> list[sqlite3.Row]:
        """The latest registration of each pairing of the named node."""
        latest: dict[str, sqlite3.Row] = {}
        for row in agents:
            if key_of(row) == key:
                latest.setdefault(row["token_sha256"], row)
        return list(latest.values())

    def _resolve_node(self, spec: dict, params: dict, member_id: str) -> dict[str, Any]:
        """The job's `node` in full: its name, and the stages it is to run."""
        key = spec["node"]
        rows = sorted(
            self._named_rows(key, self._node_rows()),
            key=lambda r: r["last_seen"] or r["registered_at"],
            reverse=True,
        )
        if not rows:
            raise NamingError("params.node: no node of this server is that one")
        name = rows[0]["name"]
        if member_id != OWNER:
            rows = [r for r in rows if takes_members_work(r)]
            if not rows:
                raise NamingError(f"params.node: {name} does not take your work")
        able = []
        for stage in self._recipe(spec):
            own = {k: v for k, v in params.items() if k in STAGES[stage].params}
            need, targets = self._placement(spec, stage, own)[:2]
            if any(
                stage in json.loads(r["stages"])
                and stage not in self._behind(r)
                and set(json.loads(r["backends"])) & set(STAGES[stage].backends)
                and (targets is None or r["name"] in json.loads(targets))
                and (r["memory_gb"] is None or need <= r["memory_gb"])
                for r in rows
            ):
                able.append(stage)
        return {"key": key, "name": name, "stages": able}

    def _node_name(self, job_id: str) -> str:
        return (self._spec(job_id).get("node") or {}).get("name") or "the chosen computer"

    def _why_waits(self, task: sqlite3.Row, agents: list[sqlite3.Row]) -> str | None:
        """Why the named node cannot be given the task now; None when it can, busy or not."""
        stage = task["stage"]
        said = f"waiting for {self._node_name(task['job_id'])}: "
        rows = self._named_rows(task["named"], agents)
        if not rows:
            return said + "it was removed from this server"
        if not (rows := [r for r in rows if not r["paused"]]):
            return said + "it is paused"
        if not (rows := [r for r in rows if self._live(r)]):
            return said + "it is offline"
        if task["member_id"] != OWNER and not (rows := [r for r in rows if takes_members_work(r)]):
            return said + "it has to be updated to take your work"
        rows = [
            r
            for r in rows
            if stage in json.loads(r["stages"])
            and stage not in self._behind(r)
            and set(json.loads(r["backends"])) & set(STAGES[stage].backends)
            and self._targeted(task, r["name"], key_of(r))
        ]
        if not rows:
            return said + "it has to be updated before it can make this step"
        if all(self._declines(task, r) for r in rows):
            return said + f"it is resting ({rows[0]['resting']})"
        if why := self._unfit(task, rows):
            return said + why.removeprefix("waiting: ")
        # Whatever else `_takes` refuses for, now or later, is not passed over in silence.
        tried = self._tried()
        if not any(self._takes(task, self._info(r), tried) for r in rows):
            return said + "it does not take this step as it is now"
        return None

    def _follow_key(self, name: str, old: str, new: str) -> None:
        """The node of `name` is known as `new` from now on: what unfinished jobs named as `old`
        goes with it."""
        # Another older node that still answers to the old key keeps the jobs of its name.
        still = {r["name"] for r in self._paired_agents() if key_of(r) == old} - {name}
        jobs = self._db.execute(
            "SELECT job_id, spec FROM jobs WHERE state IN ('queued', 'running')"
        ).fetchall()
        for job in jobs:
            spec = json.loads(job["spec"])
            wanted = spec.get("node")
            if not wanted or wanted["key"] != old or wanted["name"] in still:
                continue
            wanted["key"] = new
            self._db.execute(
                "UPDATE jobs SET spec=? WHERE job_id=?", (json.dumps(spec), job["job_id"])
            )
            self._db.execute(
                "UPDATE tasks SET named=? WHERE job_id=? AND named=?"
                " AND state IN ('queued', 'leased')",
                (new, job["job_id"], old),
            )

    def _named_busy(self, task: sqlite3.Row) -> str | None:
        """For a task that waits only for its node to finish another."""
        rows = self._db.execute(
            "SELECT a.name, a.machine FROM tasks t JOIN agents a ON a.agent_id = t.agent_id"
            " WHERE t.state='leased'"
        )
        if any(key_of(r) == task["named"] for r in rows):
            return f"waiting for {self._node_name(task['job_id'])}: it is busy"
        return None

    def _let_go(self, task_id: str, why: str) -> None:
        """Let one task go to any node, and say why under its stage."""
        self._db.execute(
            "UPDATE tasks SET named=NULL, note=COALESCE(note || '; ', '') || ?,"
            " stranded_since=NULL WHERE task_id=?",
            (why, task_id),
        )

    def _release_if_starved(self, task: sqlite3.Row) -> bool:
        """The named node cannot run the task for want of memory and another can: the step goes
        to that one, as a step the node never could run does."""
        if task["named"] is None:
            return False
        nodes = self._node_rows()
        named = self._named_rows(task["named"], nodes)
        # Judged as for any node: one with more room takes the step before a tighter plan here.
        free = _free(task)
        if not named or not all(self._bars(free, a) for a in named):
            return False
        if not any(self._could_take(free, a) for a in nodes):
            return False
        name = self._node_name(task["job_id"])
        self._let_go(task["task_id"], f"{name} ran out of memory, so another computer tries it")
        return True

    def _release_failed(self, task: sqlite3.Row, agent_id: str, error: str) -> bool:
        """The stage failed on the named node in a way that may be the node's doing."""
        if task["named"] is None or faults.classify(error) == "input":
            return False
        sql = "SELECT name FROM agents WHERE agent_id=?"
        name = self._db.execute(sql, (agent_id,)).fetchone()["name"]
        if not self._another_takes(_free(task), {name}):
            return False
        self._let_go(task["task_id"], f"it failed on {name}, so another computer tries it")
        return True

    def _released(self, task: sqlite3.Row, agent_id: str, error: str, judged: bool) -> sqlite3.Row:
        """The task after its node's failure: let go of the named node where it has to be, and
        an attempt is left for another. `judged`: the stage itself failed, which was not for want
        of memory."""
        spent = task["attempts"] >= self.max_attempts
        if judged and not spent:
            self._release_failed(task, agent_id, error)
        elif error.startswith("StageMemoryError"):
            failed = self._memory_failures(task["task_id"])
            # A refusal before the start gives its attempt back (`_after_starving`).
            if not spent or (failed and failed[-1].refused_before_start):
                self._release_if_starved(task)
        sql = "SELECT * FROM tasks WHERE task_id=?"
        return self._db.execute(sql, (task["task_id"],)).fetchone()

    def _say_node(
        self, out: dict, spec: dict, queued: list[sqlite3.Row], why: dict[str, str]
    ) -> None:
        """On an unfinished job that names a node: its name, and what waits for it."""
        if (wanted := spec.get("node")) is None or out["state"] not in ("queued", "running"):
            return
        waits = {t["stage"]: why[t["stage"]] for t in queued if t["named"] and t["stage"] in why}
        for stage in out["stages"]:
            if stage["stage"] in waits:
                stage["waits_for_node"] = wanted["name"]
        out["node"] = {"name": wanted["name"], "waiting": next(iter(waits.values()), None)}

    def run_anywhere(self, job_id: str) -> bool:
        """The job's unfinished steps go to any node from now on; False when it named none."""
        with self._lock, self._db:
            spec = self._spec(job_id)
            if "node" not in spec:
                return False
            del spec["node"]
            self._db.execute("UPDATE jobs SET spec=? WHERE job_id=?", (json.dumps(spec), job_id))
            self._db.execute(
                "UPDATE tasks SET named=NULL, stranded_since=NULL, held_since=NULL,"
                " held_for=NULL WHERE job_id=? AND state IN ('queued', 'leased')",
                (job_id,),
            )
        return True
