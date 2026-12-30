"""How the Studio runs the coach: beside itself, once, within limits, and keeping what it got."""

import logging
import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "coach"))

import coach_rig

from recon.coach import COACH_VERSION, job, report
from recon.coach.facts import ProjectRuns
from recon.service import agent_view, moving


@pytest.fixture
def made(tmp_path, monkeypatch):
    monkeypatch.setenv("RECCE_DATA_DIR", str(tmp_path / "data"))
    folder = coach_rig.write(tmp_path / "rec-a")
    runs = ProjectRuns(tmp_path / "runs", tmp_path / "runs")
    return folder, lambda: runs


def kept(folder: Path) -> list[Path]:
    return list(folder.glob(f"coach-{COACH_VERSION}-*.json"))


def settled(coaching, seconds: float = 120) -> None:
    deadline = time.monotonic() + seconds
    while coaching.busy() and time.monotonic() < deadline:
        time.sleep(0.05)
    assert not coaching.busy()


def test_the_analysis_runs_outside_the_studios_process(made, monkeypatch):
    folder, runs = made
    expected = report.analyse(folder, runs=runs())

    def here(*_, **__):
        raise AssertionError("analysed inside the Studio")

    monkeypatch.setattr(report, "analyse", here)
    found = agent_view.Coaching().of(folder, runs, [], wait=120)
    assert found["findings"] == expected["findings"] and found["state"] == expected["state"]


def test_the_result_is_written_when_it_is_done_without_being_asked_again(made):
    folder, runs = made
    coaching = agent_view.Coaching()
    assert coaching.of(folder, runs, [], wait=0) is None
    settled(coaching)
    assert len(kept(folder)) == 1


def test_a_failure_is_said_once_and_not_tried_again(made, monkeypatch, caplog):
    folder, runs = made
    calls = []

    def fails(*_):
        calls.append(1)
        raise ValueError("a damaged file")

    monkeypatch.setattr(agent_view.Coaching, "_analyse", staticmethod(fails))
    coaching = agent_view.Coaching()
    with caplog.at_level(logging.WARNING, "recon.service"):
        for _ in range(3):
            with pytest.raises(agent_view.CoachError):
                coaching.of(folder, runs, [], wait=30)
    assert len(calls) == 1
    assert len([r for r in caplog.records if "coach" in r.getMessage()]) == 1
    # Other photographs are another question.
    with pytest.raises(agent_view.CoachError):
        coaching.of(folder, runs, ["run-b/1.jpg"], wait=30)
    assert len(calls) == 2
    # A full disk passes: later it is tried once more.
    monkeypatch.setattr(agent_view, "COACH_AGAIN_S", 0.0)
    with pytest.raises(agent_view.CoachError):
        coaching.of(folder, runs, [], wait=30)
    assert len(calls) == 3


def test_an_analysis_over_its_memory_is_stopped(made, monkeypatch):
    folder, runs = made
    monkeypatch.setattr(agent_view, "COACH_MEMORY_SHARE", 1e-5)
    with pytest.raises(agent_view.CoachError, match="may use"):
        agent_view.Coaching().of(folder, runs, [], wait=120)
    assert not kept(folder)


def test_an_analysis_past_its_time_is_stopped(made, monkeypatch):
    folder, runs = made
    monkeypatch.setattr(agent_view, "COACH_TIME_S", 0.01)
    with pytest.raises(agent_view.CoachError, match="limit"):
        agent_view.Coaching().of(folder, runs, [], wait=120)


def test_closing_stops_the_analysis_and_it_may_be_asked_again(made):
    folder, runs = made
    coaching = agent_view.Coaching()
    assert coaching.of(folder, runs, [], wait=0) is None
    started = time.monotonic()
    coaching.close()
    assert not coaching.busy() and time.monotonic() - started < 30
    assert coaching.of(folder, runs, [], wait=120)["coach_version"] == COACH_VERSION


def test_nothing_is_written_into_a_catalog_that_is_moving(made, tmp_path, monkeypatch):
    folder, runs = made
    calls = []
    document = {"coach_version": COACH_VERSION}
    monkeypatch.setattr(
        agent_view.Coaching, "_analyse", staticmethod(lambda *_: calls.append(1) or document)
    )
    quiet = moving.Quiet()
    quiet.block(tmp_path, "m1")
    coaching = agent_view.Coaching(quiet)
    assert coaching.of(folder, runs, [], wait=30, catalog=tmp_path) == document
    assert not kept(folder)
    quiet.release(tmp_path)
    assert coaching.of(folder, runs, [], wait=30, catalog=tmp_path) == document
    assert len(kept(folder)) == 1 and len(calls) == 1
    assert not quiet.answering(tmp_path)


def test_an_analysis_that_a_move_overtook_is_not_written(made, tmp_path, monkeypatch):
    folder, runs = made
    release = threading.Event()

    def slow(*_):
        release.wait(30)
        return {"coach_version": COACH_VERSION}

    monkeypatch.setattr(agent_view.Coaching, "_analyse", staticmethod(slow))
    coaching = agent_view.Coaching(moving.Quiet())
    assert coaching.of(folder, runs, [], wait=0, catalog=tmp_path) is None
    coaching.moved()
    release.set()
    settled(coaching)
    assert not kept(folder)


def test_the_analysis_runs_at_low_priority(made, tmp_path, monkeypatch):
    folder, _ = made
    lowered = []
    monkeypatch.setattr(job.os, "nice", lowered.append, raising=False)
    inputs = {"reconstruction": folder, "records": tmp_path / "r", "originals": tmp_path / "r"}
    job.make(inputs, {}, tmp_path)
    assert lowered and lowered[0] > 0
