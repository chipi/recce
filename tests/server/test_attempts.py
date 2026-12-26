"""Why a task was tried again: each attempt's node and how it ended (2026-12-24, a stage that
showed only `attempts: 3`)."""

import dataclasses
import hashlib
import shutil
import subprocess
import sys

import scene

from recon.agent import Agent
from recon.stages import STAGES

B = "/server/v1"
FUSION = ["mesh/tsdf", "mesh/textured", "datasheet/full"]


def _node(server, name="x3"):
    """A node-role pairing and its headers."""
    token = f"node-{name}"
    sha = hashlib.sha256(token.encode()).hexdigest()
    if server.app.state.coordinator.token(sha) is None:
        server.app.state.coordinator.add_token(sha, name, "node")
    return {"Authorization": f"Bearer {token}"}


def _register(server, headers, name="x3"):
    body = {"name": name, "stages": FUSION, "versions": {s: STAGES[s].version for s in FUSION}}
    return server.post(f"{B}/agents/register", json=body, headers=headers).json()["agent_id"]


def _lease(server, headers, agent):
    return server.post(f"{B}/tasks/lease", json={"agent_id": agent}, headers=headers)


def _job(server):
    return server.post(f"{B}/jobs", json=scene.upload_scene(server)).json()["job_id"]


def _first(server, job):
    return server.get(f"{B}/jobs/{job}").json()["stages"][0]


def test_two_lapses_are_said_while_it_waits_and_runs(server, clock):
    headers = _node(server)
    agent, job = _register(server, headers), _job(server)
    for _ in range(2):
        assert _lease(server, headers, agent).status_code == 200
        clock.now += 61
    want = "attempt 3; before: x3 stopped answering, twice"
    assert _first(server, job)["reason"] == want
    assert _lease(server, headers, agent).status_code == 200
    assert _first(server, job) == {
        "stage": "mesh/tsdf",
        "state": "running",
        "attempts": 3,
        "reason": want,
        "assigned_because": "only node that can run it",
    }


def test_a_retryable_failure_says_its_message(server):
    headers = _node(server)
    agent, job = _register(server, headers), _job(server)
    task = _lease(server, headers, agent).json()
    body = {"agent_id": agent, "error": "TransferError: reset", "retryable": True}
    server.post(f"{B}/tasks/{task['task_id']}/fail", json=body, headers=headers)
    assert _first(server, job)["reason"] == "attempt 2; before: x3 failed: TransferError: reset"


def test_the_same_node_registered_again_may_fail_its_old_task(server):
    headers, other = _node(server), _node(server, "mac")
    old, job = _register(server, headers), _job(server)
    task = _lease(server, headers, old).json()
    url = f"{B}/tasks/{task['task_id']}/fail"
    said = "restarted while running; if this repeats the node is short of memory for this stage"

    stranger = _register(server, other, "mac")
    body = {"agent_id": stranger, "error": said, "retryable": True}
    assert server.post(url, json=body, headers=other).status_code in (403, 409)

    again = _register(server, headers)
    body = {"agent_id": again, "error": "x", "retryable": False}
    assert server.post(url, json=body, headers=headers).status_code in (403, 409)
    body = {"agent_id": again, "error": said, "retryable": True}
    assert server.post(url, json=body, headers=headers).status_code == 200
    assert _first(server, job)["reason"] == f"attempt 2; before: x3 {said}"


def test_an_agent_that_died_in_a_task_reports_it_when_it_starts_again(
    server, tmp_path, monkeypatch
):
    ended = subprocess.Popen([sys.executable, "-c", ""])
    ended.wait()

    def killed(inputs, params, workdir):
        # What a killed process leaves: its task folder, under a process id nobody has.
        shutil.copytree(workdir, workdir.parent / f"recce-task-{ended.pid}-x")
        raise KeyboardInterrupt

    monkeypatch.setitem(STAGES, "mesh/tsdf", dataclasses.replace(STAGES["mesh/tsdf"], fn=killed))
    job = _job(server)
    first = Agent(server, cache_dir=tmp_path / "agent", name="x3", in_process=True)
    try:
        first.run_once()
    except KeyboardInterrupt:
        pass
    assert _first(server, job)["state"] == "running"

    second = Agent(server, cache_dir=tmp_path / "agent", name="x3", allowed=["datasheet/full"])
    second.loop(max_idle_s=0)
    stage = _first(server, job)
    assert stage["state"] != "running"
    assert "attempt 2; before: x3 restarted while running" in stage["reason"]
    assert not list((tmp_path / "agent").glob("recce-task-*"))
