"""A node that comes back after its task failed by lapses hands in the result."""

import hashlib

import pytest
from test_release_review import DENSE, EVERY, Worker, _stage, _state
from test_release_review import _job as _dense_job
from test_server_hardening import B, _job, _lease, _pair, _register

from recon.server import ServerConfig, create_app
from recon.stages import STAGES


@pytest.fixture
def app(tmp_path, clock):
    return create_app(ServerConfig(root=tmp_path / "s", bundles_dir=tmp_path / "b"), clock)


@pytest.fixture
def studio(app):
    return _pair(app, "studio")


def _lapsed_out(app, studio, clock):
    node = _pair(app, "node")
    agent = _register(node)
    job = _job(studio)
    for _ in range(3):
        task = _lease(node, agent).json()["task_id"]
        clock.now += 61
    assert studio.get(f"{B}/jobs/{job}").json()["state"] == "failed"
    return node, agent, job, task


def _send(node, task, agent):
    outputs = {}
    for name in STAGES["mesh/tsdf"].outputs:
        data = f"late {name}".encode()
        sha = hashlib.sha256(data).hexdigest()
        put = node.put(f"{B}/blobs/{sha}", content=data)
        assert put.status_code == 201, put.text
        outputs[name] = sha
    return node.post(f"{B}/tasks/{task}/complete", json={"agent_id": agent, "outputs": outputs})


@pytest.mark.parametrize("first", ["send", "heartbeat", "claim"])
def test_a_late_result_of_a_task_only_lapses_failed_is_accepted(app, studio, clock, first):
    node, agent, job, task = _lapsed_out(app, studio, clock)

    if first != "send":
        said = node.post(f"{B}/tasks/{task}/{first}", json={"agent_id": agent})
        assert said.status_code == 200, said.text
        assert studio.get(f"{B}/jobs/{job}").json()["state"] == "running"
    done = _send(node, task, agent)

    assert done.status_code == 200, done.text
    state = studio.get(f"{B}/jobs/{job}").json()
    assert state["state"] == "running" and "error" not in state
    assert state["stages"][0]["state"] == "done"
    assert state["stages"][1]["state"] != "cancelled"


def test_a_late_result_is_refused_after_the_time_a_node_keeps_one(app, studio, clock):
    node, agent, job, task = _lapsed_out(app, studio, clock)
    clock.now += 25 * 3600

    said = node.post(f"{B}/tasks/{task}/heartbeat", json={"agent_id": agent})

    assert said.status_code == 409
    assert studio.get(f"{B}/jobs/{job}").json()["state"] == "failed"


def test_a_task_its_stage_failed_stays_failed(app, studio, clock):
    node = _pair(app, "node")
    agent = _register(node)
    job = _job(studio)
    task = _lease(node, agent).json()["task_id"]
    body = {"agent_id": agent, "error": "ValueError: lease lapsed 3 times"}
    assert node.post(f"{B}/tasks/{task}/fail", json=body).status_code == 200

    said = node.post(f"{B}/tasks/{task}/heartbeat", json={"agent_id": agent})

    assert said.status_code == 409
    assert studio.get(f"{B}/jobs/{job}").json()["state"] == "failed"


def test_a_deleted_job_takes_no_late_result(app, studio, clock):
    node, agent, job, task = _lapsed_out(app, studio, clock)
    assert studio.delete(f"{B}/jobs/{job}").status_code == 200

    said = node.post(f"{B}/tasks/{task}/heartbeat", json={"agent_id": agent})

    assert said.status_code == 409


def _lease_until(node, stage):
    while (task := node.lease())["stage"] != stage:
        assert node.complete(task).status_code == 200
    return task


def _lapse_out(node, task, studio, job, clock):
    for attempt in range(3):
        clock.now += 61
        _state(studio, job)
        if attempt < 2:
            assert node.lease()["task_id"] == task["task_id"]


def test_a_lapsed_dense_mesh_is_taken_late_while_the_datasheet_is_not_begun(app, studio, clock):
    node = Worker(app)
    job = _dense_job(studio, {"products": DENSE, "extras": ["splat/brush"]}).json()["job_id"]
    task = _lease_until(node, "mesh/openmvs")
    _lapse_out(node, task, studio, job, clock)
    assert _state(studio, job)["state"] == "running"

    assert node.complete(task).status_code == 200
    node.run()

    state = _state(studio, job)
    assert state["state"] == "done", state
    assert {"mesh_dense_glb", "splat_ply", "datasheet"} <= set(state["outputs"])


def test_an_extra_is_taken_late_while_the_datasheet_is_not_begun(app, studio, clock):
    node = Worker(app, stages=[s for s in EVERY if s != "mesh/openmvs"])
    other = Worker(app, name="dgx", stages=["mesh/openmvs"])
    job = _dense_job(studio, {"products": DENSE, "extras": ["splat/brush"]}).json()["job_id"]
    task = _lease_until(node, "splat/brush")
    _lapse_out(node, task, studio, job, clock)
    assert _state(studio, job)["warnings"]

    assert node.complete(task).status_code == 200
    other.run()
    node.run()

    state = _state(studio, job)
    assert state["state"] == "done" and "splat_ply" in state["outputs"], state
    assert not state.get("warnings")
    assert _stage(state, "splat/brush")["state"] == "done"


@pytest.mark.parametrize("begun", [False, True])
def test_a_late_extra_replaces_a_datasheet_only_one_not_begun(app, studio, clock, begun):
    node = Worker(app)
    params = {"products": ["mesh_textured", "splat"], "extras": ["splat/brush"]}
    job = _dense_job(studio, params).json()["job_id"]
    task = _lease_until(node, "splat/brush")
    _lapse_out(node, task, studio, job, clock)
    if begun:
        assert node.lease()["stage"] == "datasheet/full"

    said = node.complete(task)

    assert said.status_code == (409 if begun else 200), said.text
    if not begun:
        assert node.run() == ["datasheet/full"]
        assert "splat_ply" in _state(studio, job)["outputs"]


# a cancel closes what a late result would open


def test_cancelling_a_job_only_lapses_failed_cancels_it_for_good(app, studio, clock):
    node, agent, job, task = _lapsed_out(app, studio, clock)

    said = studio.post(f"{B}/jobs/{job}/cancel")

    assert said.status_code == 200 and said.json()["state"] == "cancelled", said.text
    state = studio.get(f"{B}/jobs/{job}").json()
    assert state["state"] == "cancelled" and "error" not in state
    assert state["stages"][0]["state"] == "cancelled"
    who = {"agent_id": agent}
    assert node.post(f"{B}/tasks/{task}/heartbeat", json=who).status_code == 409
    assert node.post(f"{B}/tasks/{task}/claim", json=who).status_code == 410
    body = {**who, "outputs": {}}
    assert node.post(f"{B}/tasks/{task}/complete", json=body).status_code == 409
    assert studio.get(f"{B}/jobs/{job}").json()["state"] == "cancelled"


def test_cancelling_a_job_its_stage_failed_changes_nothing(app, studio):
    node = _pair(app, "node")
    agent = _register(node)
    job = _job(studio)
    task = _lease(node, agent).json()["task_id"]
    body = {"agent_id": agent, "error": "ValueError: broken"}
    assert node.post(f"{B}/tasks/{task}/fail", json=body).status_code == 200

    assert studio.post(f"{B}/jobs/{job}/cancel").json()["state"] == "failed"
    assert studio.get(f"{B}/jobs/{job}").json()["state"] == "failed"


def test_cancelling_after_the_late_result_time_changes_nothing(app, studio, clock):
    _node, _agent, job, _task = _lapsed_out(app, studio, clock)
    clock.now += 25 * 3600

    assert studio.post(f"{B}/jobs/{job}/cancel").json()["state"] == "failed"


def test_a_late_camera_solve_keeps_the_failures_that_are_not_made_from_it(app, studio, clock):
    node = Worker(app)
    job = _dense_job(studio, {"products": DENSE}).json()["job_id"]
    while (task := node.lease())["stage"] != "sfm/colmap":
        step = node.fail if task["stage"] == "mesh/textured" else node.complete
        assert step(task).status_code == 200
    for _ in range(2):
        clock.now += 61
        task = node.lease()
    clock.now += 61
    assert _stage(_state(studio, job), "sfm/colmap")["state"] == "failed"

    assert node.complete(task).status_code == 200

    state = _state(studio, job)
    assert "no GPU today" in _stage(state, "mesh/textured")["error"]
    assert _stage(state, "mesh/openmvs")["state"] in ("queued", "running")
