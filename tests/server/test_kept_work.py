"""A node keeps what a failed task had done and hands it to the retry (ADR-0023). The stage is
faked: it writes a completion mark as a step would."""

import dataclasses
import json
import os
import threading
import time

import pytest

from recon.agent import Agent, housekeeping
from recon.agent.capabilities import Machine
from recon.stages import STAGES, external

KEY = "a" * 64
KEEPS = "undistorted/mvs"
MACHINE = Machine("linux", "arm64", 2, 3.0, ("cpu",), ("open3d",))


class Work:
    """A stage of one step that leaves its output and mark, and fails while `fails`."""

    def __init__(self):
        self.fails, self.marked, self.size, self.found = True, True, 10, []

    def __call__(self, inputs, params, workdir):
        resumed = workdir / external.RESUME_DIR
        self.found.append(
            sorted(p.name for p in resumed.iterdir()) if resumed.is_dir() else None
        )  # fmt: skip
        out = workdir / KEEPS
        out.mkdir(parents=True)
        (out / "dense.ply").write_bytes(b"x" * self.size)
        (out / "depth.dmap").write_bytes(b"d")
        if self.marked:
            (out / f"{external.DONE_PREFIX}1-Densify.json").write_text("{}")
        if self.fails:
            raise RuntimeError("it failed")
        for name in ("mesh_ply", "mesh_glb"):
            (workdir / name).write_bytes(b"mesh")
        return {name: workdir / name for name in ("mesh_ply", "mesh_glb")}


@pytest.fixture
def work(monkeypatch):
    work = Work()
    stage = dataclasses.replace(STAGES["mesh/tsdf"], fn=work, keeps=KEEPS)
    monkeypatch.setitem(STAGES, "mesh/tsdf", stage)
    return work


@pytest.fixture
def agent(tmp_path):
    return Agent(None, cache_dir=tmp_path / "data", name="x3", machine=MACHINE, in_process=True)


def _task(number=1, **more):
    return {
        "task_id": f"tsk-{number}",
        "stage": "mesh/tsdf",
        "inputs": {},
        "params": {},
        "cache_key": KEY,
        "resume_key": KEY,
        "keep": True,
    } | more


def _execute(agent, **task):
    try:
        return agent._execute(_task(**task), threading.Event())
    except RuntimeError:
        return None


def _kept(agent):
    return agent.cache.parent / housekeeping.RESUME_DIR / KEY


def test_a_failed_tasks_work_is_kept_and_given_to_the_retry(agent, work):
    _execute(agent)
    assert sorted(p.name for p in (_kept(agent) / "work").iterdir()) == [
        "dense.ply",
        f"{external.DONE_PREFIX}1-Densify.json",
    ]
    said = agent.holds()
    assert said["resume"] == 1 and said["resume_bytes"] >= 10
    work.fails = False
    assert _execute(agent) is not None
    assert work.found == [None, ["dense.ply", f"{external.DONE_PREFIX}1-Densify.json"]]
    assert not _kept(agent).exists()


def test_the_tighter_retry_finds_it_by_the_resume_key(agent, work):
    _execute(agent)
    _execute(agent, cache_key=None)
    assert work.found[1] is not None


def test_a_server_that_sends_no_resume_key_is_followed_by_its_cache_key(agent, work):
    task = _task()
    del task["resume_key"]
    for _ in range(2):
        with pytest.raises(RuntimeError):
            agent._execute(task, threading.Event())
    assert work.found[1] is not None


def test_a_members_work_is_never_kept_nor_given_the_owners(agent, work):
    _execute(agent, keep=False)
    assert not _kept(agent).exists()
    _execute(agent)
    _execute(agent, keep=False)
    assert work.found[2] is None and _kept(agent).is_dir()


@pytest.mark.parametrize("changed", ["inputs", "version"])
def test_work_made_of_something_else_is_discarded(agent, work, changed):
    _execute(agent)
    record = _kept(agent) / "record.json"
    said = json.loads(record.read_text())
    said[changed] = {"image/0": "b" * 64} if changed == "inputs" else "0"
    record.write_text(json.dumps(said))
    work.marked = False
    _execute(agent)
    assert work.found[1] is None and not _kept(agent).exists()


def test_a_pass_from_scratch_takes_nothing_an_earlier_task_kept_and_removes_it(agent, work):
    _execute(agent)
    work.marked = False
    _execute(agent, number=2, from_scratch=True)
    assert work.found[1] is None and not _kept(agent).exists()


def test_a_pass_from_scratch_resumes_its_own_task(agent, work):
    _execute(agent, from_scratch=True)
    _execute(agent, from_scratch=True)
    assert work.found[1] is not None


def test_work_with_no_step_done_is_not_kept(agent, work):
    work.marked = False
    _execute(agent)
    assert not _kept(agent).exists()


def test_what_an_agent_that_died_left_is_kept(agent, work, monkeypatch):
    folder = agent.cache.parent / "recce-task-999999999-x"
    out = folder / KEEPS
    out.mkdir(parents=True)
    (folder / "recce-task-id").write_text("tsk-1")
    (folder / housekeeping.WORK_NOTE).write_text(
        json.dumps(
            {"key": KEY, "inputs": {}, "keeps": KEEPS, "stage": "mesh/tsdf",
             "version": STAGES["mesh/tsdf"].version, "task": "tsk-1"}
        )
    )  # fmt: skip
    (out / f"{external.DONE_PREFIX}1-Densify.json").write_text("{}")
    agent._remove_leftovers()
    work.fails = False
    _execute(agent)
    assert work.found == [[f"{external.DONE_PREFIX}1-Densify.json"]]


def test_work_over_the_size_cap_is_not_kept(agent, work, monkeypatch):
    monkeypatch.setattr(housekeeping, "RESUME_MAX_BYTES", 100)
    work.size = 200
    _execute(agent)
    assert not _kept(agent).exists()


def test_old_work_is_removed(agent, work):
    _execute(agent)
    past = time.time() - (housekeeping.RESUME_KEPT_H * 3600 + 1)
    os.utime(_kept(agent), (past, past))
    assert agent.holds()["resume"] == 0 and not _kept(agent).exists()


def test_a_reset_removes_it(agent, work):
    _execute(agent)
    agent._reset()
    assert not _kept(agent).exists()
