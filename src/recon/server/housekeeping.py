"""The owner's hand on a render node, and how long a late result is taken.

Nothing here reaches a node. A command waits in the database until the node's own poll carries it
away, and the node says what came of it in a later poll. A command is one of a fixed set and
carries no path: what a node deletes is its own to decide (recon.agent.housekeeping).
"""

from __future__ import annotations

import json
import logging
import secrets
import sqlite3
import threading
from collections.abc import Callable
from typing import Any

from .. import limits

log = logging.getLogger("recon.server")

COMMANDS = ("clear_cache", "reset", "set_limits")
# What a node may be told while it runs a task; the rest wait for its next idle poll.
WHILE_BUSY = ("clear_cache",)
MAX_WAITING = 5
OUTCOMES_KEPT = 5
# A node that does not ask for this long is not surprised by an old command when it returns.
WAITS_S = 7 * 24 * 3600


class CommandError(Exception):
    """A command that cannot be queued: why, for the owner."""


class Housekeeping:
    _db: sqlite3.Connection
    _lock: threading.RLock
    _clock: Callable[[], float]
    cancel_job: Callable[[str], str | None]
    _token_of: Callable[[str], str | None]
    _node_rows: Callable[[], list]
    _agent_of: Callable[[str, str | None], sqlite3.Row | None]

    # the late-result window

    def late_result_h(self) -> int:
        with self._lock:
            row = self._db.execute("SELECT value FROM meta WHERE key='late_result_h'").fetchone()
        return json.loads(row["value"]) if row else limits.RESULT_KEPT_H

    def set_late_result_h(self, hours: int) -> None:
        with self._lock, self._db:
            self._db.execute(
                "INSERT OR REPLACE INTO meta VALUES ('late_result_h', ?)", (json.dumps(hours),)
            )

    def _late_since(self) -> float:
        return self._clock() - self.late_result_h() * 3600

    # what a node says

    def node_said(
        self,
        agent_id: str,
        token_sha256: str | None,
        holds: dict | None,
        outcomes: list[dict],
        busy: bool,
    ) -> list[dict[str, Any]]:
        """Note what the node's poll carried; the commands its answer is to carry. KeyError for an
        unknown agent."""
        with self._lock, self._db:
            agent = self._agent_of(agent_id, token_sha256)
            if agent is None:
                raise KeyError(agent_id)
            sha, now = agent["token_sha256"], self._clock()
            self._db.execute("UPDATE agents SET last_seen=? WHERE agent_id=?", (now, agent_id))
            if holds is not None:
                self._db.execute(
                    "UPDATE agents SET holds=? WHERE agent_id=?",
                    (json.dumps(holds | {"at": now}), agent_id),
                )
            # A build that does not take commands would read one as a task.
            if sha is None or not json.loads(agent["machine"] or "{}").get("housekeeping"):
                return []
            for said in outcomes:
                self._finish(sha, said, now)
            self._expire(sha, now)
            rows = self._db.execute(
                "SELECT command_id, kind, params FROM node_commands"
                " WHERE token_sha256=? AND finished_at IS NULL ORDER BY rowid",
                (sha,),
            ).fetchall()
        return [
            {"id": r["command_id"], "kind": r["kind"], "params": json.loads(r["params"])}
            for r in rows
            if not busy or r["kind"] in WHILE_BUSY
        ]

    def _finish(self, sha: str, said: dict, now: float) -> None:
        done = self._db.execute(
            "UPDATE node_commands SET finished_at=?, ok=?, freed_bytes=?, reason=?"
            " WHERE command_id=? AND token_sha256=? AND finished_at IS NULL",
            (now, int(said["ok"]), said.get("freed_bytes"), said.get("reason"), said["id"], sha),
        ).rowcount
        if done:
            log.info("node %s: command %s %s", sha[:12], said["id"], "done" if said["ok"]
                     else "refused")  # fmt: skip
            self._db.execute(
                "DELETE FROM node_commands WHERE token_sha256=? AND finished_at IS NOT NULL"
                " AND rowid NOT IN (SELECT rowid FROM node_commands WHERE token_sha256=?"
                " AND finished_at IS NOT NULL ORDER BY finished_at DESC, rowid DESC LIMIT ?)",
                (sha, sha, OUTCOMES_KEPT),
            )

    def _expire(self, sha: str, now: float) -> None:
        self._db.execute(
            "UPDATE node_commands SET finished_at=?, ok=0, reason=? WHERE token_sha256=?"
            " AND finished_at IS NULL AND created_at<?",
            (now, "not run: the node did not ask within 7 days", sha, now - WAITS_S),
        )

    # what the owner asks

    def _latest_row(self, node_id: str) -> sqlite3.Row | None:
        sha = self._token_of(node_id)
        return next((r for r in self._node_rows() if r["token_sha256"] == sha), None)

    def queue_command(
        self, node_id: str, kind: str, params: dict, stop_task: bool = False
    ) -> dict[str, Any]:
        """Leave a command for the node. KeyError for no such node."""
        if kind not in COMMANDS:
            raise CommandError("that is not something a node can be told to do")
        with self._lock:
            row = self._latest_row(node_id)
            if row is None:
                raise KeyError(node_id)
            if not json.loads(row["machine"] or "{}").get("housekeeping"):
                raise CommandError("this node's build does not take commands: update it")
            if kind == "set_limits":
                holds = json.loads(row["holds"] or "null")
                room = holds["disk_free_bytes"] + holds["cache_bytes"] if holds else None
                if problem := limits.node_limits_problem(params, room):
                    raise CommandError(problem)
            elif params:
                raise CommandError(f"{kind} takes no settings")
            sha, now = row["token_sha256"], self._clock()
            with self._db:
                self._expire(sha, now)
                waiting = self._db.execute(
                    "SELECT COUNT(*) FROM node_commands WHERE token_sha256=?"
                    " AND finished_at IS NULL",
                    (sha,),
                ).fetchone()[0]
                if waiting >= MAX_WAITING:
                    raise CommandError("this node has as many commands waiting as it takes")
                command_id = f"cmd-{secrets.token_hex(8)}"
                self._db.execute(
                    "INSERT INTO node_commands (command_id, token_sha256, kind, params,"
                    " created_at) VALUES (?,?,?,?,?)",
                    (command_id, sha, kind, json.dumps(params), now),
                )
            running = None
            if stop_task and kind == "reset":
                running = self._db.execute(
                    "SELECT t.job_id FROM tasks t JOIN agents a ON a.agent_id = t.agent_id"
                    " WHERE t.state='leased' AND a.token_sha256=?",
                    (sha,),
                ).fetchone()
        if running:
            self.cancel_job(running["job_id"])
        log.info("node %s: %s queued as %s", node_id, kind, command_id)
        return {"id": command_id, "kind": kind, "cancelled_job": running and running["job_id"]}

    def commands_of(self, token_sha256: str) -> list[dict[str, Any]]:
        """The node's commands, the waiting ones and the last outcomes, newest first."""
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM node_commands WHERE token_sha256=? ORDER BY rowid DESC",
                (token_sha256,),
            ).fetchall()
        now = self._clock()
        return [
            {
                "id": r["command_id"],
                "kind": r["kind"],
                "asked_s": round(now - r["created_at"], 1),
                "state": "waiting" if r["finished_at"] is None
                else "done" if r["ok"] else "refused",
                "ended_s": None if r["finished_at"] is None else round(now - r["finished_at"], 1),
                "freed_bytes": r["freed_bytes"],
                "reason": r["reason"],
            }
            for r in rows
        ]  # fmt: skip
