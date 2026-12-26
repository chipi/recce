"""Whose task a node takes next (RFC-0021 section 3): the member who used the least wall time in
a rolling window, per weight; within a member the oldest. A member's cap on running jobs and the
owner's hours hold tasks back."""

from __future__ import annotations

import json
import sqlite3
import threading
from collections import Counter, deque
from collections.abc import Callable
from datetime import datetime
from typing import Any

from .members import OWNER

DEFAULT_WINDOW_HOURS = 24.0
# A running attempt has used something from its first instant: two nodes asking in the same
# moment do not both serve one member.
_STARTED_S = 0.001
# What a stage is taken to last, for a member's place in line, before any has finished.
_TYPICAL_S = 60.0
# About what a stage's results take on the server, a flat part and a part per photograph, in MB.
# The model's tar holds every photograph twice; meshes and splats do not grow without bound.
_RESULT_MB = {
    "sfm/colmap": (50, 12),
    "mesh/tsdf": (300, 0.5),
    "mesh/textured": (300, 0.5),
    "mesh/openmvs": (500, 1),
    "splat/brush": (600, 0.5),
    "datasheet/full": (5, 0.05),
}


def results_bytes(stage: str, photos: int | None) -> int:
    flat, each = _RESULT_MB.get(stage, (100, 1))
    return int((flat + each * max(photos or 0, 0)) * 1e6)


class Queueing:
    _db: sqlite3.Connection
    _lock: threading.RLock
    _clock: Callable[[], float]

    def queue_settings(self) -> dict[str, Any]:
        with self._lock:
            row = self._db.execute("SELECT value FROM meta WHERE key='queue'").fetchone()
        stored = json.loads(row["value"]) if row else {}
        return {"window_hours": DEFAULT_WINDOW_HOURS, "owner_hours": None} | stored

    def set_queue_settings(self, window_hours: float, owner_hours: dict | None) -> None:
        said = json.dumps({"window_hours": window_hours, "owner_hours": owner_hours})
        with self._lock, self._db:
            self._db.execute("INSERT OR REPLACE INTO meta VALUES ('queue', ?)", (said,))

    def set_member_limits(self, member_id: str, changes: dict[str, Any]) -> bool:
        """`weight`, `max_running_jobs` (None: no cap), `max_stored_gb` and `max_open_jobs` (None:
        the server's default), those given; False for no member."""
        with self._lock, self._db:
            found = self._db.execute(
                "SELECT 1 FROM members WHERE member_id=? AND removed_at IS NULL", (member_id,)
            ).fetchone()
            if found is None:
                return False
            for column in ("weight", "max_running_jobs", "max_stored_gb", "max_open_jobs"):
                if column in changes:
                    self._db.execute(
                        f"UPDATE members SET {column}=? WHERE member_id=?",  # noqa: S608
                        (changes[column], member_id),
                    )
        return True

    def _owners_hours_until(self) -> str | None:
        """When the owner's hours end, in the server's local time; None outside them."""
        hours = self.queue_settings()["owner_hours"]
        if not hours:
            return None
        now = datetime.fromtimestamp(self._clock()).strftime("%H:%M")
        start, end = hours["from"], hours["to"]
        inside = start <= now < end if start < end else now >= start or now < end
        return end if inside else None

    def _running_jobs(self) -> dict[str, set[str]]:
        found: dict[str, set[str]] = {}
        for row in self._db.execute("SELECT member_id, job_id FROM tasks WHERE state='leased'"):
            found.setdefault(row["member_id"], set()).add(row["job_id"])
        return found

    def _limits(self) -> dict[str, sqlite3.Row]:
        rows = self._db.execute("SELECT member_id, weight, max_running_jobs FROM members")
        return {r["member_id"]: r for r in rows}

    # The server's disk, as the app knows it: whether it has room for this many bytes more.
    room: Callable[[int], bool] | None = None

    def _room_for(self) -> Callable[[sqlite3.Row], bool]:
        """Whether there is room for a task's results beside those of the tasks already out."""
        if self.room is None:
            return lambda task: True
        out = sum(
            results_bytes(r["stage"], r["photos"])
            for r in self._db.execute("SELECT stage, photos FROM tasks WHERE state='leased'")
        )
        return lambda task: self.room(out + results_bytes(task["stage"], task["photos"]))

    def _holds(self, viewer: str | None = None) -> Callable[[sqlite3.Row], str | None]:
        """For one look at the queue: why a queued task is held back now, as `viewer` is told;
        None when it is not."""
        until, running, limits = self._owners_hours_until(), self._running_jobs(), self._limits()
        room = self._room_for()

        def held(task: sqlite3.Row) -> str | None:
            member = task["member_id"]
            if until and member != OWNER:
                return f"waiting: the owner's hours until {until}"
            cap = limits[member]["max_running_jobs"] if member in limits else None
            jobs = running.get(member, set())
            if cap is not None and task["job_id"] not in jobs and len(jobs) >= cap:
                whose = "your" if viewer == member else "the member's"
                return f"waiting: {whose} limit of {cap} running job{'' if cap == 1 else 's'}"
            if not room(task):
                return "waiting: the server's disk has no room for this step's results"
            return None

        return held

    def _used(self) -> Counter:
        """The wall seconds each member used within the window, running attempts included."""
        now = self._clock()
        since = now - self.queue_settings()["window_hours"] * 3600
        used: Counter = Counter()
        for row in self._db.execute(
            "SELECT member_id, started_at, ended_at FROM usage"
            " WHERE ended_at>? AND attempt_id IS NOT NULL",
            (since,),
        ):
            used[row["member_id"]] += row["ended_at"] - max(row["started_at"], since)
        for row in self._db.execute(
            "SELECT t.member_id, a.started_at FROM attempts a JOIN tasks t USING (task_id)"
            " WHERE a.ending IS NULL AND t.state='leased'"
        ):
            used[row["member_id"]] += max(now - max(row["started_at"], since), _STARTED_S)
        return used

    def _share(self, used: Counter, limits: dict, member_id: str) -> float:
        weight = limits[member_id]["weight"] if member_id in limits else None
        return used[member_id] / (weight or 1.0)

    def _turn(self, heads: list[sqlite3.Row]) -> sqlite3.Row:
        """Of each member's oldest takeable task, oldest first, the one to lease."""
        if len(heads) == 1:
            return heads[0]
        used, limits = self._used(), self._limits()
        return min(heads, key=lambda r: self._share(used, limits, r["member_id"]))

    def _ahead(self, mine: sqlite3.Row, takeable: list[sqlite3.Row]) -> int:
        """How many of other members' tasks among `takeable` (oldest first) a node would serve
        before `mine`, were each to last what its stage usually does."""
        typical = dict(
            self._db.execute(
                "SELECT stage, AVG(wall_s) FROM usage WHERE outcome='done' AND attempt_id"
                " IS NOT NULL GROUP BY stage"
            ).fetchall()
        )
        used, limits = self._used(), self._limits()
        waiting: dict[str, deque] = {}
        for row in takeable:
            waiting.setdefault(row["member_id"], deque()).append(row)
        ahead = 0
        while waiting:
            member = min(
                waiting,
                key=lambda m: (self._share(used, limits, m), waiting[m][0]["created_at"]),
            )
            task = waiting[member].popleft()
            if task["task_id"] == mine["task_id"]:
                break
            ahead += member != mine["member_id"]
            used[member] += typical.get(task["stage"]) or _TYPICAL_S
            if not waiting[member]:
                del waiting[member]
        return ahead
