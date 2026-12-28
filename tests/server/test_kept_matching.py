"""A node keeps a camera solve's matching database for a later solve (ADR-0025). The stage is
faked: it takes and leaves a database as the solve does."""

import dataclasses
import json
import os
import threading
import time

import pytest

from recon import sfm_matching
from recon.agent import Agent, housekeeping
from recon.agent.capabilities import Machine
from recon.stages import STAGES

KEY = "c" * 64
CACHE_KEY = "a" * 64
MACHINE = Machine("linux", "arm64", 2, 3.0, ("cpu",), ("pycolmap",))


class Solve:
    """Matches, unless the node holds the database; fails after that while `fails`."""

    def __init__(self):
        self.fails, self.size, self.found = False, 10, []

    def __call__(self, inputs, params, workdir):
        kept = sfm_matching.Kept.of(workdir)
        database = workdir / "database.db"
        matched = kept.take(KEY, database) if kept else None
        self.found.append(matched)
        if matched:
            kept.reused()
        else:
            database.write_bytes(b"x" * self.size)
            if kept:
                kept.keep(database, {"strategy": "exhaustive", "guided": True})
        if self.fails:
            raise ValueError("placing failed")
        outputs = {}
        for name in ("sfm_tar", "sfm_stats", "sfm_cameras"):
            (workdir / name).write_bytes(b"out")
            outputs[name] = workdir / name
        return outputs


@pytest.fixture
def solve(monkeypatch):
    solve = Solve()
    stage = dataclasses.replace(STAGES["sfm/colmap"], fn=solve)
    monkeypatch.setitem(STAGES, "sfm/colmap", stage)
    return solve


@pytest.fixture
def agent(tmp_path):
    return Agent(None, cache_dir=tmp_path / "data", name="x3", machine=MACHINE, in_process=True)


def _execute(agent, number=1, **more):
    task = {
        "task_id": f"tsk-{number}",
        "stage": "sfm/colmap",
        "inputs": {},
        "params": {},
        "cache_key": CACHE_KEY,
        "resume_key": CACHE_KEY,
        "keep": True,
    } | more
    try:
        return agent._execute(task, threading.Event())
    except ValueError:
        return None


def _root(agent):
    return agent.cache.parent / housekeeping.RESUME_DIR


def _age(path, hours):
    past = time.time() - hours * 3600
    os.utime(path, (past, past))


@pytest.mark.parametrize("fails", [False, True])
def test_it_is_kept_however_the_solve_ends_and_given_to_the_next(agent, solve, fails):
    solve.fails = fails
    _execute(agent)

    assert (_root(agent) / KEY / "database.db").read_bytes() == b"x" * 10
    said = agent.holds()
    assert said["resume"] == 1 and said["resume_bytes"] >= 10
    _execute(agent, number=2)
    assert solve.found == [None, {"strategy": "exhaustive", "guided": True}]
    assert (_root(agent) / KEY / "database.db").is_file()


def test_a_members_solve_neither_keeps_nor_takes(agent, solve):
    _execute(agent, keep=False)
    assert not (_root(agent) / KEY).exists()
    _execute(agent)
    _execute(agent, keep=False)
    assert solve.found == [None, None, None] and (_root(agent) / KEY).is_dir()


def test_using_it_starts_its_time_anew(agent, solve):
    _execute(agent)
    _age(_root(agent) / KEY, housekeeping.MATCHING_KEPT_H - 1)
    _execute(agent, number=2)
    assert time.time() - (_root(agent) / KEY).stat().st_mtime < 60


def test_it_outlives_the_steps_time_and_has_its_own(agent, solve):
    _execute(agent)
    _age(_root(agent) / KEY, housekeeping.RESUME_KEPT_H + 1)
    assert agent.holds()["resume"] == 1
    _age(_root(agent) / KEY, housekeeping.MATCHING_KEPT_H + 1)
    agent._measured_at = float("-inf")
    assert agent.holds()["resume"] == 0 and not (_root(agent) / KEY).exists()


def test_the_steps_cap_does_not_count_it_nor_its_cap_the_steps(agent, solve, monkeypatch):
    _execute(agent)
    step = _root(agent) / CACHE_KEY / "work"
    step.mkdir(parents=True)
    (step / "dense.ply").write_bytes(b"x" * 50)
    monkeypatch.setattr(housekeeping, "RESUME_MAX_BYTES", 100)
    monkeypatch.setattr(housekeeping, "MATCHING_MAX_BYTES", 1000)
    solve.size = 500
    (_root(agent) / KEY / "database.db").write_bytes(b"x" * 500)

    housekeeping.prune_work(agent.cache.parent)

    assert sorted(p.name for p in _root(agent).iterdir()) == [CACHE_KEY, KEY]


def test_a_database_over_the_cap_is_not_kept(agent, solve, monkeypatch):
    monkeypatch.setattr(housekeeping, "MATCHING_MAX_BYTES", 100)
    solve.size = 200
    _execute(agent)
    assert not (_root(agent) / KEY).exists()


def test_a_pass_from_scratch_replaces_it(agent, solve):
    _execute(agent)
    solve.size = 20
    _execute(agent, number=2, from_scratch=True)
    assert solve.found == [None, None]
    assert (_root(agent) / KEY / "database.db").stat().st_size == 20


def test_a_pass_from_scratch_that_makes_none_removes_it(agent, solve, monkeypatch):
    _execute(agent)

    def stops_while_matching(inputs, params, workdir):
        assert sfm_matching.Kept.of(workdir).take(KEY, workdir / "database.db") is None
        raise ValueError("killed while matching")

    monkeypatch.setitem(
        STAGES, "sfm/colmap", dataclasses.replace(STAGES["sfm/colmap"], fn=stops_while_matching)
    )
    _execute(agent, number=2, from_scratch=True)

    assert not (_root(agent) / KEY).exists()


def test_what_an_agent_that_died_left_is_kept(agent, solve):
    folder = agent.cache.parent / "recce-task-999999999-x"
    outbox = folder / sfm_matching.OUTBOX
    outbox.mkdir(parents=True)
    (folder / "recce-task-id").write_text("tsk-1")
    (outbox / "record.json").write_text(
        json.dumps({"key": KEY, "task": "tsk-1", "matched": {"guided": True}, "reused": False})
    )
    (outbox / "database.db").write_bytes(b"d")

    agent._remove_leftovers()
    _execute(agent)

    assert solve.found == [{"guided": True}]


def test_a_reset_removes_it(agent, solve):
    solve.fails = True  # a kept result would have the reset look for a server
    _execute(agent)
    agent._reset()
    assert not (_root(agent) / KEY).exists()


def test_a_full_disk_spares_the_database_of_the_tasks_own_photographs(agent, solve):
    _execute(agent, inputs={})
    wanted = {"image/r/1": "1" * 64}
    record = _root(agent) / KEY / "record.json"
    said = json.loads(record.read_text())
    said["pictures"] = sfm_matching.pictures_hash(wanted)
    record.write_text(json.dumps(said))

    agent._prune_work(room=0, but=agent._spared(wanted, CACHE_KEY))
    assert (_root(agent) / KEY).is_dir()
    agent._prune_work(room=0, but=agent._spared({"image/r/2": "2" * 64}, CACHE_KEY))
    assert not (_root(agent) / KEY).exists()


def test_only_the_camera_solve_is_told_of_the_store():
    assert [n for n, s in STAGES.items() if s.keeps_matching] == ["sfm/colmap"]
