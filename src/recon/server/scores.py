"""Which node runs a task (ADR-0008): how fast each machine has been at each stage, when each
could finish the task, and when a node that asks is told to leave it to another.

Fair shares (`fairness`) still decide whose task is next; nothing here changes that order.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
from collections.abc import Callable, Iterable
from datetime import datetime
from statistics import geometric_mean, median
from typing import Any, NamedTuple

from ..stages import STAGES
from . import faults
from .members import OWNER

log = logging.getLogger("recon.server")

# Another node takes a task from the one asking only when it would finish it this much sooner,
# by both measures: equal nodes never trade tasks, and a small gain is not worth a wait.
MARGIN_FRACTION = 0.15
MARGIN_S = 60.0
# The longest a task is kept for a faster node, from the first node told to leave it: fifteen
# polls of an idle agent (2 s).
HOLD_CAP_S = 30.0
# An idle node asks every 2 s: one not heard from for this long is not waited for.
IDLE_SEEN_S = 10.0
# How long a node's own failure counts against it; the penalty falls to nothing over it.
DOWN_S = 3600.0
# The newest finished runs a rate is the median of: one run on a loaded machine moves it little.
RATE_RUNS = 8
# What a stage takes whatever its size: starting, reading and writing.
_OVERHEAD_S = {
    "datasheet/full": 2.0,
    "mesh/tsdf": 5.0,
    "mesh/textured": 5.0,
    "sfm/colmap": 10.0,
    "mesh/openmvs": 30.0,
    "splat/brush": 30.0,
}
# Stages whose time follows the pixels as well as the number of photographs.
_BY_PIXELS = ("sfm/colmap",)
# A node whose stages fail in this many jobs, none finishing between, is marked down.
FAILED_JOBS = 3
_WHY_DOWN = {"lapsed": "stopped answering", "memory": "ran out of memory"}
_STEP_WORDS = {
    "sfm/colmap": "camera positions",
    "mesh/tsdf": "surface from depth",
    "mesh/textured": "texture",
    "mesh/openmvs": "dense mesh",
    "splat/brush": "splat",
    "datasheet/full": "datasheet",
}


def units(stage: str, photos: int | None, long_side: int | None) -> float:
    """The size of a task, in what the stage's time grows with."""
    n = max(photos or 0, 1)
    if stage in _BY_PIXELS and long_side:
        return n * (long_side / 1000) ** 2
    return float(n)


def overhead(stage: str) -> float:
    return _OVERHEAD_S.get(stage, 5.0)


def rate_of(stage: str, wall_s: float, size: float) -> float:
    """Seconds a unit of one finished run; a run shorter than the overhead still counts."""
    return max(wall_s - overhead(stage), 0.2 * wall_s) / size


def capability(cores: int | None, backends: Iterable[str], stage: str) -> float:
    """How fast a machine is expected to be at a stage it has never run, from what it says of
    itself; only ratios of this mean anything. CUDA counts where the stage can use it; a Mac's
    GPU does not, as the stages that can use both run on the processor there."""
    gpu = "cuda" in backends and stage in STAGES and "cuda" in STAGES[stage].backends
    return (cores or 8) ** 0.5 * (2.0 if gpu else 1.0)


def predicted_s(stage: str, size: float, rate: float, penalty: float = 1.0) -> float:
    return (overhead(stage) + rate * size) * penalty


def penalty(age_s: float) -> float:
    """What a node's own failure `age_s` ago multiplies its predicted times by."""
    return 1.0 + max(0.0, 1.0 - age_s / DOWN_S)


def clearly_sooner(asker_s: float, other_s: float) -> bool:
    return asker_s - other_s > max(MARGIN_S, MARGIN_FRACTION * asker_s)


class Candidate(NamedTuple):
    name: str
    free_s: float  # until it can start
    run_s: float | None  # the task on it; None: nothing to predict it from


def better_node(run_s: float | None, others: list[Candidate], budget_s: float) -> Candidate | None:
    """The node to leave a task to: free within what is left of the hold, and clearly sooner done
    than the asking node (`run_s`, free now)."""
    if run_s is None or budget_s <= 0:
        return None
    found = [
        o for o in others
        if o.run_s is not None and o.free_s <= budget_s
        and clearly_sooner(run_s, o.free_s + o.run_s)
    ]  # fmt: skip
    return min(found, key=lambda o: o.free_s + o.run_s, default=None)


class Fleet:
    """What the finished runs and the nodes' own words say: the rate of any machine at any stage."""

    def __init__(
        self,
        runs: dict[tuple[str, str], list[tuple[float, float, int | None]]],
        machines: dict[str, tuple[int | None, frozenset[str]]],
    ) -> None:
        """`runs`: (machine, stage) to its newest (wall_s, size, long_side), newest first."""
        self.runs = runs
        self.machines = machines

    def measured(self, machine: str, stage: str) -> tuple[float, int, int | None] | None:
        """(seconds a unit, from how many runs, the newest run's long side)."""
        found = self.runs.get((machine, stage))
        if not found:
            return None
        newest = found[:RATE_RUNS]
        return (
            median(rate_of(stage, wall, size) for wall, size, _ in newest),
            len(newest),
            newest[0][2],
        )

    def rate(self, machine: str, stage: str) -> float | None:
        """Measured, else the other machines' scaled by what this one declares; None when no
        machine has run the stage."""
        if own := self.measured(machine, stage):
            return own[0]
        scaled = [
            self.measured(other, stage)[0] * self._capability(other, stage)
            for other, ran in self.runs
            if ran == stage
        ]
        return median(scaled) / self._capability(machine, stage) if scaled else None

    def _capability(self, machine: str, stage: str) -> float:
        cores, backends = self.machines.get(machine, (None, frozenset()))
        return capability(cores, backends, stage)

    def speed(self, machine: str) -> dict[str, Any] | None:
        """What the Render nodes page says of one machine."""
        stages, against = [], []
        for stage in STAGES:
            if not (own := self.measured(machine, stage)):
                continue
            rate, runs, long_side = own
            by_pixels = stage in _BY_PIXELS and long_side
            per_photo = rate * (long_side / 1000) ** 2 if by_pixels else rate
            said = (
                "under 0.1" if per_photo < 0.1
                else f"about {per_photo:.1f}" if per_photo < 10
                else f"about {per_photo:.0f}"
            )  # fmt: skip
            at = f" at {long_side} px" if by_pixels else ""
            stages.append({
                "stage": stage,
                "seconds_per_photo": round(per_photo, 2),
                "long_side": long_side if by_pixels else None,
                "runs": runs,
                "words": f"{_STEP_WORDS.get(stage, stage)}: {said} s a photograph{at}, from"
                         f" {runs} run{'' if runs == 1 else 's'}",
            })  # fmt: skip
            others = [self.measured(m, s)[0] for m, s in self.runs if s == stage and m != machine]
            # The datasheet takes seconds whatever the machine: it would decide the rating.
            if others and stage != "datasheet/full":
                against.append(median(others) / rate)
        if not stages:
            return None
        rating = None
        if against:
            ratio = geometric_mean(against)
            rating = (
                "faster than the other nodes" if ratio >= 1.25
                else "slower than the other nodes" if ratio <= 0.8
                else "about as fast as the other nodes"
            )  # fmt: skip
        return {"rating": rating, "stages": stages}


def machine_of(name: str, machine: dict) -> str:
    """A machine keeps its history when it pairs again: the id the node keeps, else (an older
    agent) its host name or the node's name."""
    if isinstance(own := machine.get("node_id"), str) and own:
        return own[:64]
    host = machine.get("host")
    return host if isinstance(host, str) and host else name


def _cores(machine: dict) -> int | None:
    cores = machine.get("cores")
    return cores if isinstance(cores, int) and cores > 0 else None


class _Other(NamedTuple):
    row: sqlite3.Row
    info: Any  # coordinator._Node
    machine: str
    free_s: float


class Placing:
    """One node's ask for work: which queued tasks it leaves to others, and why it is given the
    one it gets. Built inside the coordinator's lock and transaction."""

    def __init__(self, coord: Scoring, agent: sqlite3.Row, tried: set[str], now: float) -> None:
        self.coord, self.tried, self.now = coord, tried, now
        self.name = agent["name"]
        self.node = coord._info(agent)
        self.machine = machine_of(agent["name"], json.loads(agent["machine"] or "{}"))
        self.fleet = coord._fleet()
        self.down = coord._down(now)
        self.others = [
            o for o in coord._node_rows()
            if o["token_sha256"] != agent["token_sha256"] and not o["paused"] and not o["resting"]
        ]  # fmt: skip
        self.others = [o for o in (self._other(row) for row in self.others) if o is not None]
        self.reserved: dict[str, float] = {}
        self._only_here: list[sqlite3.Row] | None = None

    def _run_s(self, machine: str, stage: str, photos: int | None, long_side: int | None):
        rate = self.fleet.rate(machine, stage)
        if rate is None:
            return None
        down = self.down.get(machine)
        factor = penalty(self.now - down[0]) if down else 1.0
        return predicted_s(stage, units(stage, photos, long_side), rate, factor)

    def _other(self, row: sqlite3.Row) -> _Other | None:
        """Another node as it stands; None for one that is not heard from."""
        machine = machine_of(row["name"], json.loads(row["machine"] or "{}"))
        running = self.coord._running(row["token_sha256"], self.now)
        if running is None:
            if self.now - (row["last_seen"] or row["registered_at"]) > IDLE_SEEN_S:
                return None
            return _Other(row, self.coord._info(row), machine, 0.0)
        whole = self._run_s(machine, running["stage"], running["photos"], running["long_side"])
        left = None if whole is None else whole - (self.now - running["started_at"])
        # Unpredicted, or long past its prediction: no sooner than its lease could end. A little
        # past it: any moment now, and the hold's cap bounds what that guess can cost.
        if left is None or left < -HOLD_CAP_S:
            left = running["lease_expires"] - self.now
        return _Other(row, self.coord._info(row), machine, max(left, 0.0))

    def _takers(self, task: sqlite3.Row) -> list[_Other]:
        """The other nodes that could be given the task: the rules that hold for a node that asks
        (stage, version, backend, targets, memory, members' work, retries) hold here too."""
        return [
            o for o in self.others
            if self.coord._takes(task, o.info, self.tried)
            and (task["member_id"] == OWNER or o.row["role"] == "node")
        ]  # fmt: skip

    def _candidates(self, task: sqlite3.Row, takers: list[_Other]) -> list[Candidate]:
        return [
            Candidate(
                o.info.name,
                o.free_s + self.reserved.get(o.row["token_sha256"], 0.0),
                self._run_s(o.machine, task["stage"], task["photos"], task["long_side"]),
            )
            for o in takers
        ]

    def _own_run(self, task: sqlite3.Row) -> float | None:
        return self._run_s(self.machine, task["stage"], task["photos"], task["long_side"])

    def _waits_for_this_node(self, task: sqlite3.Row, queued: list[sqlite3.Row]) -> bool:
        """Whether a task needing more memory than `task` waits that no other node can run."""
        if self._only_here is None:
            self._only_here = [
                r for r in queued
                if self.coord._takes(r, self.node, self.tried) and not self._takers(r)
            ]  # fmt: skip
        return any(r["need_gb"] > task["need_gb"] for r in self._only_here)

    def leaves(
        self, task: sqlite3.Row, queued: list[sqlite3.Row], held: Callable[[sqlite3.Row], Any]
    ) -> bool:
        """Whether the asking node is not to be given the task now. A task is left to another for
        `HOLD_CAP_S` at most, counted from the first time, whoever asks."""
        takers = self._takers(task)
        if not takers:
            return False
        since = self.coord._held_since(task["task_id"])
        budget = HOLD_CAP_S if since is None else HOLD_CAP_S - (self.now - since[0])
        if budget <= 0:
            return False
        candidates = self._candidates(task, takers)
        best = better_node(self._own_run(task), candidates, budget)
        if best is None and self._waits_for_this_node(task, [r for r in queued if not held(r)]):
            soon = [c for c in candidates if c.free_s <= budget]
            best = min(soon, key=lambda c: c.free_s, default=None)
        if best is None:
            return False
        # The next task sees that node busy with this one first.
        for o in takers:
            if o.info.name == best.name:
                sha = o.row["token_sha256"]
                self.reserved[sha] = self.reserved.get(sha, 0.0) + (best.run_s or HOLD_CAP_S)
        if since is None:
            log.info("held: %s %s is left for %s", task["task_id"], task["stage"], best.name)
        self.coord._hold(task["task_id"], self.now, best.name)
        return True

    def because(self, task: sqlite3.Row) -> str:
        """Why the asking node is given the task, in words."""
        since = self.coord._held_since(task["task_id"])
        if since and since[1] == self.name:
            return f"held {self.now - since[0]:.0f} s for {self.name}"
        if since and self.now - since[0] >= HOLD_CAP_S:
            return f"{since[1]} did not take it within {HOLD_CAP_S:.0f} s"
        takers = self._takers(task)
        if not takers:
            return "only node that can run it"
        mine = self._own_run(task)
        if mine is None:
            return "first to ask: no history yet"
        others = self._candidates(task, takers)
        if all(c.run_s is None or mine <= c.free_s + c.run_s for c in others):
            return "fastest free node for this step"
        return "free now; no other node would finish it clearly sooner"


class Scoring:
    """The coordinator's side: what placing reads from and writes to the database."""

    _db: sqlite3.Connection
    _lock: threading.RLock
    _clock: Callable[[], float]
    # False: started with `--no-scores`, whatever is stored.
    scores_allowed = True

    def scores_on(self) -> bool:
        with self._lock:
            row = self._db.execute("SELECT value FROM meta WHERE key='scores'").fetchone()
        return self.scores_allowed and (json.loads(row["value"]) if row else True)

    def set_scores(self, on: bool) -> None:
        with self._lock, self._db:
            self._db.execute("INSERT OR REPLACE INTO meta VALUES ('scores', ?)", (json.dumps(on),))

    def _fleet(self) -> Fleet:
        # A run served from the cache has no attempt and so no usage row.
        rows = self._db.execute(
            "SELECT machine, stage, wall_s, photos, long_side FROM usage WHERE outcome='done'"
            " AND attempt_id IS NOT NULL AND machine IS NOT NULL ORDER BY ended_at DESC"
            " LIMIT 2000"
        )
        runs: dict[tuple[str, str], list] = {}
        for r in rows:
            found = runs.setdefault((r["machine"], r["stage"]), [])
            if len(found) < RATE_RUNS:
                size = units(r["stage"], r["photos"], r["long_side"])
                found.append((r["wall_s"], size, r["long_side"]))
        machines = {}
        for agent in self._db.execute(
            "SELECT name, machine, backends FROM agents ORDER BY registered_at"
        ):
            said = json.loads(agent["machine"] or "{}")
            machines[machine_of(agent["name"], said)] = (
                _cores(said),
                frozenset(json.loads(agent["backends"])),
            )
        return Fleet(runs, machines)

    def _down(self, now: float) -> dict[str, tuple[float, str]]:
        """By machine marked down: when its own failure ended, and what it was. A run that
        finishes after it clears it."""
        rows = self._db.execute(
            "SELECT u.machine, u.ended_at, u.outcome, u.job_id, a.ending FROM usage u"
            " LEFT JOIN attempts a ON a.rowid = u.attempt_id"
            " WHERE u.ended_at>? AND u.attempt_id IS NOT NULL AND u.machine IS NOT NULL"
            " ORDER BY u.ended_at",
            (now - DOWN_S,),
        )
        down: dict[str, tuple[float, str]] = {}
        failed: dict[str, set[str]] = {}
        for r in rows:
            machine = r["machine"]
            if r["outcome"] == "done":
                down.pop(machine, None)
                failed.pop(machine, None)
            elif why := _WHY_DOWN.get(r["outcome"]):
                down[machine] = (r["ended_at"], why)
            elif said := faults.blames_the_stage(r["ending"] or ""):
                jobs = failed.setdefault(machine, set())
                jobs.add(r["job_id"])
                if len(jobs) >= FAILED_JOBS:
                    down[machine] = (r["ended_at"], f"failed tasks of {len(jobs)} jobs")
                elif faults.classify(said) == "node":
                    down[machine] = (r["ended_at"], said)
        return down

    def marked_down(self, down: dict, machine: str) -> dict[str, Any] | None:
        if machine not in down:
            return None
        ended, why = down[machine]
        until = ended + DOWN_S
        return {
            "until": until,
            "why": why,
            # In the server's own local time, as the owner's hours are.
            "words": f"marked down until {datetime.fromtimestamp(until):%H:%M}: {why}",
        }

    def _running(self, token_sha256: str, now: float) -> sqlite3.Row | None:
        return self._db.execute(
            "SELECT t.stage, t.photos, t.long_side, t.lease_expires, a.started_at FROM tasks t"
            " JOIN agents g ON g.agent_id = t.agent_id"
            " JOIN attempts a ON a.task_id = t.task_id AND a.ending IS NULL"
            " WHERE t.state='leased' AND t.lease_expires>=? AND g.token_sha256=?",
            (now, token_sha256),
        ).fetchone()

    def _held_since(self, task_id: str) -> tuple[float, str] | None:
        row = self._db.execute(
            "SELECT held_since, held_for FROM tasks WHERE task_id=?", (task_id,)
        ).fetchone()
        return (row["held_since"], row["held_for"]) if row["held_since"] is not None else None

    def _hold(self, task_id: str, now: float, name: str) -> None:
        self._db.execute(
            "UPDATE tasks SET held_since=COALESCE(held_since, ?), held_for=? WHERE task_id=?",
            (now, name, task_id),
        )
