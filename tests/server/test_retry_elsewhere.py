"""Where a task goes after a node died in it, and a node that says it cannot hold it (a 3 GB node
was OOM-killed in datasheet/full and could be given it again, 2026-12-25)."""

import dataclasses
import hashlib
import json

import pytest
import scene

from recon.agent import Agent
from recon.agent.capabilities import Machine
from recon.stages import RESTARTED, STAGES, external, memory

B = "/server/v1"
FUSION = ["mesh/tsdf", "mesh/textured", "datasheet/full"]


def _node(server, name, memory_gb=None):
    token = f"node-{name}"
    sha = hashlib.sha256(token.encode()).hexdigest()
    if server.app.state.coordinator.token(sha) is None:
        server.app.state.coordinator.add_token(sha, name, "node")
    headers = {"Authorization": f"Bearer {token}"}
    body = {
        "name": name,
        "stages": FUSION,
        "versions": {s: STAGES[s].version for s in FUSION},
        "memory_gb": memory_gb,
    }
    agent = server.post(f"{B}/agents/register", json=body, headers=headers).json()["agent_id"]
    return headers, agent


def _lease(server, node):
    headers, agent = node
    r = server.post(f"{B}/tasks/lease", json={"agent_id": agent}, headers=headers)
    return r.json() if r.status_code == 200 else None


def _job(server):
    return server.post(f"{B}/jobs", json=scene.upload_scene(server)).json()["job_id"]


def _first(server, job):
    return server.get(f"{B}/jobs/{job}").json()["stages"][0]


def _restart_in(server, node, task):
    headers, agent = node
    body = {"agent_id": agent, "error": RESTARTED, "retryable": True}
    url = f"{B}/tasks/{task['task_id']}/fail"
    assert server.post(url, json=body, headers=headers).status_code == 200


def test_after_a_lapse_another_node_gets_the_retry_even_when_the_first_asks_first(server, clock):
    x3, job = _node(server, "x3"), _job(server)
    mac = _node(server, "mac")
    task = _lease(server, x3)
    clock.now += 61
    assert _lease(server, x3) is None
    stage = _first(server, job)
    assert stage["state"] == "queued"
    assert stage["reason"] == "attempt 2; before: x3 stopped answering"
    assert _lease(server, mac)["task_id"] == task["task_id"]


def test_the_first_node_gets_it_back_when_no_other_asks_in_the_grace(server, clock):
    x3, job = _node(server, "x3"), _job(server)
    _node(server, "mac")
    _restart_in(server, x3, _lease(server, x3))
    clock.now += 59
    assert _lease(server, x3) is None
    clock.now += 2
    assert _lease(server, x3) is not None
    assert _first(server, job)["attempts"] == 2


def test_the_only_node_gets_the_retry(server, clock):
    x3, _ = _node(server, "x3"), _job(server)
    _restart_in(server, x3, _lease(server, x3))
    assert _lease(server, x3) is not None


def test_a_node_that_died_twice_waits_while_another_offers_the_stage(server, clock):
    x3, job = _node(server, "x3"), _job(server)
    for _ in range(2):
        _restart_in(server, x3, _lease(server, x3))
    mac = _node(server, "mac")
    clock.now += 61
    assert _lease(server, x3) is None
    assert _lease(server, mac) is not None
    assert _first(server, job)["attempts"] == 3


def test_the_datasheet_waits_for_a_node_with_the_memory(server):
    coord = server.app.state.coordinator
    spec = {"kind": "full_pass", "recipe": "e2e-1", "products": [], "counts": {"depth_maps": 0}}
    job = coord.create_job(spec, {}, {})
    small = _node(server, "dgx", memory_gb=0.3)
    assert _lease(server, small) is None
    assert (
        _first(server, job)["reason"]
        == "waiting: no node has 0.5 GB for datasheet/full; dgx has 0.3"
    )
    task = _lease(server, _node(server, "mac", memory_gb=3))
    assert task["stage"] == "datasheet/full" and task["need_gb"] == 0.5


def _agent(server, tmp_path, name, memory_gb):
    machine = Machine("linux", "arm64", 2, 3.0, ("cpu",), ("open3d",))
    agent = Agent(
        server,
        cache_dir=tmp_path / name,
        name=name,
        machine=machine,
        allowed=FUSION,
        in_process=True,
    )
    agent.register()
    # The limit it runs under is lower than the one it registered with.
    agent.machine = dataclasses.replace(machine, memory_gb=memory_gb)
    return agent


def test_an_agent_refuses_a_task_over_its_limit_without_spending_an_attempt(
    server, tmp_path, monkeypatch
):
    def never(inputs, params, workdir):
        raise AssertionError("the stage was started")

    monkeypatch.setitem(STAGES, "mesh/tsdf", dataclasses.replace(STAGES["mesh/tsdf"], fn=never))
    job = _job(server)
    agent = _agent(server, tmp_path, "dgx", 0.5)
    assert agent.run_once()
    need = server.app.state.coordinator.queue()[0]["need_gb"]
    stage = _first(server, job)
    assert stage["state"] == "waiting for a node" and stage["attempts"] == 0
    assert f"dgx refused mesh/tsdf: it needs {need:g} GB and the node has 0.5" in stage["reason"]
    assert not agent.run_once()  # not given to it again
    other = _node(server, "mac")
    assert _lease(server, other) is not None
    assert _first(server, job)["attempts"] == 1


def _starve_in(server, node, task):
    headers, agent = node
    body = {
        "agent_id": agent,
        "error": "StageMemoryError: the stage used 3.00 GB",
        "retryable": True,
        "not_this_node": True,
    }
    url = f"{B}/tasks/{task['task_id']}/fail"
    assert server.post(url, json=body, headers=headers).status_code == 200


def test_a_task_stopped_for_memory_goes_to_another_node_at_once(server):
    x3, job = _node(server, "x3"), _job(server)
    mac = _node(server, "mac")
    _starve_in(server, x3, _lease(server, x3))
    assert _lease(server, x3) is None
    assert "x3 failed: StageMemoryError" in _first(server, job)["reason"]
    assert _lease(server, mac) is not None
    assert _first(server, job)["attempts"] == 2


def test_the_only_node_short_of_memory_ends_the_task_at_once(server):
    x3, job = _node(server, "x3"), _job(server)
    _starve_in(server, x3, _lease(server, x3))
    assert _lease(server, x3) is None
    state = server.get(f"{B}/jobs/{job}").json()
    assert state["state"] == "failed" and "StageMemoryError" in state["error"]
    assert "no other node can run this step, which needs at least" in state["error"]
    assert _first(server, job)["attempts"] == 1


def test_nodes_all_short_of_memory_do_not_wait_for_each_other(server):
    x3, job = _node(server, "x3"), _job(server)
    mac = _node(server, "mac")
    _starve_in(server, x3, _lease(server, x3))
    _starve_in(server, mac, _lease(server, mac))
    assert _lease(server, x3) is None
    state = server.get(f"{B}/jobs/{job}").json()
    assert state["state"] == "failed" and "had also run out of memory on x3" in state["error"]


def test_a_node_short_of_memory_is_not_given_the_task_again_when_the_other_goes(server, clock):
    x3, job = _node(server, "x3"), _job(server)
    _node(server, "mac")
    _starve_in(server, x3, _lease(server, x3))
    clock.now += 200
    assert _lease(server, x3) is None
    stage = _first(server, job)
    assert stage["state"] == "waiting for a node"
    assert "ran out of memory on x3" in stage["reason"]


def _kill_in(server, node, task, limit=23.6e9, **facts):
    """A new node's report of a memory failure, with its facts."""
    headers, agent = node
    said = {
        "step": "TextureMesh",
        "limit_bytes": None if limit is None else int(limit),
        "oom_confirmed": True,
        "refused_before_start": False,
    } | facts
    body = {
        "agent_id": agent,
        "error": "StageMemoryError: the system killed it",
        "retryable": True,
        "not_this_node": True,
        "memory": said,
        "steps": [{"step": "TextureMesh", "limit_bytes": said["limit_bytes"], "ended": "oom"}],
    }
    url = f"{B}/tasks/{task['task_id']}/fail"
    assert server.post(url, json=body, headers=headers).status_code == 200


def _state(server, job):
    return server.get(f"{B}/jobs/{job}").json()


def test_nodes_no_roomier_than_the_first_do_not_try_it(server):
    x3, job = _node(server, "x3", 24), _job(server)
    _node(server, "mac", 24), _node(server, "nuc", 24)
    _kill_in(server, x3, _lease(server, x3))
    state = _state(server, job)
    assert state["state"] == "failed" and _first(server, job)["attempts"] == 1
    for said in ("TextureMesh", "23.6 GB", "at least 29.5 GB"):
        assert said in state["error"]


@pytest.mark.parametrize("memory_gb", [29, None], ids=["under 1.25 times", "not known"])
def test_a_node_not_roomy_enough_is_passed_over(server, memory_gb):
    x3, job = _node(server, "x3", 24), _job(server)
    mac, big = _node(server, "mac", memory_gb), _node(server, "dgx", 32)
    _kill_in(server, x3, _lease(server, x3))
    assert _lease(server, x3) is None and _lease(server, mac) is None
    assert _lease(server, big) is not None
    assert _first(server, job)["attempts"] == 2


def test_the_roomiest_node_is_waited_for(server):
    x3, job = _node(server, "x3", 24), _job(server)
    big, huge = _node(server, "dgx", 32), _node(server, "farm", 128)
    _kill_in(server, x3, _lease(server, x3))
    assert _lease(server, big) is None
    assert _lease(server, huge) is not None
    assert _first(server, job)["attempts"] == 2


def test_two_kills_end_the_task(server):
    x3, job = _node(server, "x3", 24), _job(server)
    big, huge = _node(server, "dgx", 32), _node(server, "farm", 256)
    _kill_in(server, x3, _lease(server, x3))
    clock_task = _lease(server, huge)
    _kill_in(server, huge, clock_task, limit=250e9)
    assert _lease(server, big) is None
    state = _state(server, job)
    assert state["state"] == "failed" and "two nodes" in state["error"]
    assert "x3" in state["error"] and "farm" in state["error"]


def test_a_refusal_before_start_spends_nothing_and_excludes_smaller_nodes(server):
    x3, job = _node(server, "x3", 24), _job(server)
    mac, big = _node(server, "mac", 32), _node(server, "dgx", 48)
    facts = {"oom_confirmed": False, "refused_before_start": True, "need_gb": 40.0}
    _kill_in(server, x3, _lease(server, x3), limit=23e9, **facts)
    assert _first(server, job)["attempts"] == 0
    assert _lease(server, x3) is None and _lease(server, mac) is None
    task = _lease(server, big)
    assert task is not None
    # It does not count toward the two: a kill on the next node still has a roomier one to go to.
    huge = _node(server, "farm", 128)
    _kill_in(server, big, task, limit=47e9)
    assert _lease(server, huge) is not None and _state(server, job)["state"] != "failed"


def test_a_refusal_no_node_can_answer_ends_the_task(server):
    x3, job = _node(server, "x3", 24), _job(server)
    _node(server, "mac", 32)
    facts = {"oom_confirmed": False, "refused_before_start": True, "need_gb": 40.0}
    _kill_in(server, x3, _lease(server, x3), limit=23e9, **facts)
    state = _state(server, job)
    assert state["state"] == "failed" and "at least 40 GB" in state["error"]


def test_a_refusal_during_the_stage_spends_an_attempt(server):
    x3, job = _node(server, "x3", 24), _job(server)
    big = _node(server, "dgx", 48)
    facts = {"oom_confirmed": False, "refused_before_start": False, "need_gb": 30.0}
    _kill_in(server, x3, _lease(server, x3), **facts)
    assert _lease(server, big) is not None
    assert _first(server, job)["attempts"] == 2


def test_a_kill_from_outside_is_retried_on_the_same_node(server):
    x3, job = _node(server, "x3", 24), _job(server)
    _node(server, "mac", 24)
    headers, agent = x3
    task = _lease(server, x3)
    body = {
        "agent_id": agent,
        "error": "StageKilledError: the container was killed from outside",
        "retryable": True,
    }
    url = f"{B}/tasks/{task['task_id']}/fail"
    assert server.post(url, json=body, headers=headers).status_code == 200
    assert _lease(server, x3)["task_id"] == task["task_id"]
    assert _first(server, job)["attempts"] == 2


def test_the_attempt_keeps_the_facts_and_the_steps(server):
    x3, _ = _node(server, "x3", 24), _job(server)
    _node(server, "dgx", 48)
    _kill_in(server, x3, _lease(server, x3))
    db = server.app.state.coordinator._db
    detail = json.loads(db.execute("SELECT detail FROM attempts").fetchone()["detail"])
    assert detail["memory"]["limit_bytes"] == int(23.6e9)
    assert detail["memory"]["allowance_gb"] == 24
    assert detail["steps"] == [{"step": "TextureMesh", "limit_bytes": int(23.6e9), "ended": "oom"}]


# what a node of this build sends


@pytest.mark.parametrize("how", ["oom", "killed"])
def test_the_agent_sends_what_its_stage_said(server, tmp_path, monkeypatch, how):
    def fails(inputs, params, workdir):
        external.write_steps(workdir, [{"step": "TextureMesh", "ended": "running"}])
        if how == "killed":
            raise external.StageKilledError("the container was killed from outside")
        raise memory.StageMemoryError("it ran out", limit_bytes=2e9, oom_confirmed=True)

    monkeypatch.setitem(STAGES, "mesh/tsdf", dataclasses.replace(STAGES["mesh/tsdf"], fn=fails))
    job = _job(server)
    agent = _agent(server, tmp_path, "x3", 3.0)
    assert agent.run_once()
    db = server.app.state.coordinator._db
    row = db.execute("SELECT ending, detail FROM attempts").fetchone()
    detail = json.loads(row["detail"])
    ended = "oom" if how == "oom" else "killed"
    assert detail["steps"] == [{"step": "TextureMesh", "ended": ended}]
    if how == "killed":
        assert row["ending"].startswith("failed: StageKilledError: the container")
        assert "memory" not in detail
        assert _first(server, job)["state"] == "queued" and agent.run_once()
    else:
        assert detail["memory"]["step"] == "TextureMesh"
        assert detail["memory"]["limit_bytes"] == 2_000_000_000
        assert detail["memory"]["oom_confirmed"] is True
        assert _first(server, job)["state"] == "failed"


# the retry on the same node, with a tighter plan (the owner's decision, 2026-12-28)


def _key(server):
    return server.app.state.coordinator._db.execute("SELECT cache_key FROM tasks").fetchone()[0]


def _attempts(server):
    return server.app.state.coordinator._db.execute("SELECT attempts FROM tasks").fetchone()[0]


def test_the_only_node_gets_a_killed_dense_mesh_again_with_a_tighter_plan(server):
    x3 = _dense_node(server, "x3", 24)
    job = _dense_task(server)
    first = _lease(server, x3)
    assert "tighter_plan" not in first["params"] and _key(server)
    _kill_in(server, x3, first)
    again = _lease(server, x3)
    assert again["params"]["tighter_plan"] is True
    # A reduced result is never reused as the asked one.
    assert again["cache_key"] is None and _key(server) is None
    assert _attempts(server) == 2
    _kill_in(server, x3, again)
    assert _lease(server, x3) is None
    state = _state(server, job)
    assert state["state"] == "failed" and _attempts(server) == 2
    assert "ran out of memory there twice" in state["error"]


def test_a_roomier_node_is_preferred_to_the_tighter_retry(server):
    x3, big = _dense_node(server, "x3", 24), _dense_node(server, "dgx", 128)
    _dense_task(server)
    coord = server.app.state.coordinator
    coord._db.execute("UPDATE tasks SET targets=?", (json.dumps(["x3"]),))
    task = _lease(server, x3)
    coord._db.execute("UPDATE tasks SET targets=NULL")
    _kill_in(server, x3, task)
    assert _lease(server, x3) is None
    assert "tighter_plan" not in _lease(server, big)["params"]


def test_a_refusal_of_the_floor_is_not_retried_with_a_tighter_plan(server):
    x3 = _dense_node(server, "x3", 24)
    job = _dense_task(server)
    facts = {"oom_confirmed": False, "refused_before_start": True, "need_gb": 40.0}
    _kill_in(server, x3, _lease(server, x3), **facts)
    assert _lease(server, x3) is None and _state(server, job)["state"] == "failed"


def _dense_node(server, name, memory_gb):
    headers, _ = _node(server, name)
    stages = ["mesh/openmvs"]
    body = {
        "name": name,
        "stages": stages,
        "versions": {s: STAGES[s].version for s in stages},
        "backends": ["cpu"],
        "memory_gb": memory_gb,
    }
    agent = server.post(f"{B}/agents/register", json=body, headers=headers).json()["agent_id"]
    return headers, agent


def _dense_task(server):
    coord = server.app.state.coordinator
    spec = {
        "kind": "full_pass",
        "recipe": "e2e-1",
        "products": [],
        "counts": {"photos": 226, "depth_maps": 0},
        "long_side": 2421,
    }
    job = coord.create_job(spec, {}, {})
    coord._db.execute("DELETE FROM tasks WHERE job_id=?", (job,))
    coord._add_task(job, 0, "mesh/openmvs", {}, {})
    coord._db.commit()
    return job


def test_a_dense_mesh_waits_for_the_node_that_holds_its_asked_size(server, clock):
    small, big = _dense_node(server, "x3", 24), _dense_node(server, "dgx", 128)
    _dense_task(server)
    assert _lease(server, small) is None
    assert _lease(server, big)["stage"] == "mesh/openmvs"


def test_a_dense_mesh_goes_to_the_smaller_node_when_the_roomier_one_is_away(server, clock):
    small = _dense_node(server, "x3", 24)
    _dense_node(server, "dgx", 128)
    clock.now += 200
    _dense_task(server)
    task = _lease(server, small)
    assert task["stage"] == "mesh/openmvs" and task["need_gb"] < 24


def test_a_node_that_holds_no_size_is_not_given_the_dense_mesh(server):
    small = _dense_node(server, "nuc", 4)
    _dense_task(server)
    assert _lease(server, small) is None


def test_a_failed_dense_mesh_goes_to_the_smaller_node_when_the_roomier_one_failed_it(server, clock):
    small, big = _dense_node(server, "x3", 24), _dense_node(server, "dgx", 128)
    _dense_task(server)
    assert _lease(server, small) is None
    headers, agent = big
    task = _lease(server, big)
    body = {"agent_id": agent, "error": "RuntimeError: OpenMVS TextureMesh failed (1): boom"}
    r = server.post(f"{B}/tasks/{task['task_id']}/fail", json=body, headers=headers)
    assert r.status_code == 200
    assert _lease(server, big) is None
    assert _lease(server, small)["task_id"] == task["task_id"]


def test_a_dense_mesh_two_deaths_on_the_roomier_node_leave_to_the_smaller_one(server, clock):
    small, big = _dense_node(server, "x3", 24), _dense_node(server, "dgx", 128)
    _dense_task(server)
    _restart_in(server, big, _lease(server, big))
    clock.now += 61
    assert _lease(server, small) is None  # one death: the roomier node is still waited for
    task = _lease(server, big)
    _restart_in(server, big, task)
    clock.now += 61
    assert _lease(server, big) is None
    assert _lease(server, small)["task_id"] == task["task_id"]
