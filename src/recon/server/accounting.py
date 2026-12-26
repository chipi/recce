"""What members' tasks used (RFC-0021 section 5): one row per finished attempt, and the totals."""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

DIMENSIONS = ("member", "month", "stage", "node")
_SUMS = ("attempts", "jobs", "wall_s", "input_bytes", "output_bytes")


def month_of(ts: float) -> str:
    return datetime.fromtimestamp(ts, UTC).strftime("%Y-%m")


def month_start(ts: float) -> float:
    return datetime.fromtimestamp(ts, UTC).replace(
        day=1, hour=0, minute=0, second=0, microsecond=0
    ).timestamp()  # fmt: skip


class _Total:
    def __init__(self) -> None:
        self.sums = dict.fromkeys(_SUMS, 0)
        self.jobs: set[str] = set()
        self.peak: int | None = None
        self.outcomes: dict[str, int] = {}

    def add(self, row: sqlite3.Row) -> None:
        for name in ("attempts", "wall_s", "input_bytes", "output_bytes"):
            self.sums[name] += row[name] or 0
        if row["job_id"]:
            self.jobs.add(row["job_id"])
        self.sums["jobs"] += row["jobs"] or 0
        if row["peak_bytes"]:
            self.peak = max(self.peak or 0, row["peak_bytes"])
        self.outcomes[row["outcome"]] = self.outcomes.get(row["outcome"], 0) + row["attempts"]

    def shown(self) -> dict[str, Any]:
        return self.sums | {
            "jobs": self.sums["jobs"] + len(self.jobs),
            "wall_s": round(self.sums["wall_s"], 1),
            "peak_bytes": self.peak,
            "outcomes": self.outcomes,
        }


class Accounting:
    _db: sqlite3.Connection
    _lock: threading.RLock
    _clock: Callable[[], float]
    _blob_size: Callable[[str], int | None] | None

    def _bytes(self, shas: set[str]) -> int:
        if self._blob_size is None:
            return 0
        return sum(self._blob_size(sha) or 0 for sha in shas)

    def _account(
        self, attempt: sqlite3.Row, outcome: str | None, ended: float, peak: int | None
    ) -> None:
        """Write, replace or (None: the attempt goes on, or was none) drop the attempt's row."""
        found = self._db.execute(
            "SELECT outcome FROM usage WHERE attempt_id=?", (attempt["rowid"],)
        ).fetchone()
        # A node back from a restart says again what the lapse said: the time stays the lapse's.
        if found and found["outcome"] == outcome == "lapsed":
            return
        self._db.execute("DELETE FROM usage WHERE attempt_id=?", (attempt["rowid"],))
        if outcome is None:
            return
        task = self._db.execute(
            "SELECT * FROM tasks WHERE task_id=?", (attempt["task_id"],)
        ).fetchone()
        output = 0
        if outcome == "done":
            output = sum(v or 0 for v in json.loads(task["sizes"] or "{}").values())
        self._db.execute(
            "INSERT INTO usage (attempt_id, member_id, job_id, task_id, stage, node, started_at,"
            " ended_at, wall_s, outcome, input_bytes, output_bytes, peak_bytes, attempts,"
            " machine, photos, long_side) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,1,?,?,?)",
            (attempt["rowid"], task["member_id"], task["job_id"], task["task_id"], task["stage"],
             attempt["node"], attempt["started_at"], ended,
             max(ended - attempt["started_at"], 0.0), outcome,
             self._bytes(set(json.loads(task["inputs"]).values())), output, peak,
             attempt["machine"], task["photos"], task["long_side"]),
        )  # fmt: skip

    def _retire_usage(self, member_id: str) -> None:
        """A removed member's rows become counts and seconds by month, stage and outcome: no job,
        task or node is named any more. A job is counted once, with its first stage."""
        rows = self._db.execute(
            "SELECT * FROM usage WHERE member_id=? ORDER BY started_at", (member_id,)
        ).fetchall()
        sums: dict[tuple, dict] = {}
        counted: set[str] = set()
        for row in rows:
            key = (month_of(row["started_at"]), row["stage"], row["outcome"])
            into = sums.setdefault(
                key, {"at": row["started_at"], "attempts": 0, "wall_s": 0.0, "jobs": 0}
            )
            into["attempts"] += row["attempts"]
            into["wall_s"] += row["wall_s"]
            into["jobs"] += row["jobs"] or 0
            if row["job_id"] and row["job_id"] not in counted:
                counted.add(row["job_id"])
                into["jobs"] += 1
        self._db.execute("DELETE FROM usage WHERE member_id=?", (member_id,))
        self._db.executemany(
            "INSERT INTO usage (member_id, stage, outcome, started_at, ended_at, attempts,"
            " wall_s, jobs) VALUES (?,?,?,?,?,?,?,?)",
            [
                (member_id, stage, outcome, s["at"], s["at"], s["attempts"], s["wall_s"], s["jobs"])
                for (_, stage, outcome), s in sums.items()
            ],
        )

    def usage(
        self,
        since: float | None = None,
        until: float | None = None,
        by: tuple[str, ...] = ("member",),
        member_id: str | None = None,
    ) -> dict[str, Any]:
        """The finished attempts that started in [since, until), summed per member and per each
        of `by`; with `member_id`, that member's alone."""
        keys = [d for d in DIMENSIONS if d in by and d != "member"]
        with self._lock:
            rows = self._db.execute(
                "SELECT u.*, m.name AS member FROM usage u"
                " LEFT JOIN members m ON m.member_id = u.member_id"
                " WHERE (? IS NULL OR u.member_id=?) AND (? IS NULL OR u.started_at>=?)"
                " AND (? IS NULL OR u.started_at<?) ORDER BY u.started_at",
                (member_id, member_id, since, since, until, until),
            ).fetchall()
        total, groups = _Total(), {}
        for row in rows:
            values = {"month": month_of(row["started_at"]), "stage": row["stage"],
                      "node": row["node"]}  # fmt: skip
            key = (row["member_id"], *(values[k] for k in keys))
            if key not in groups:
                named = {"member_id": row["member_id"], "member": row["member"]}
                groups[key] = (named | {k: values[k] for k in keys}, _Total())
            groups[key][1].add(row)
            total.add(row)
        return {
            "totals": total.shown(),
            "rows": [named | sums.shown() for named, sums in groups.values()],
        }
