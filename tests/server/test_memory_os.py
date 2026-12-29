"""A memory limit hit by one system's measure of memory says nothing of another's (ADR-0031)."""

from test_retry_elsewhere import _kill_in, _lease, _node, _state

from recon.stages import STAGES

B = "/server/v1"
STAGE = "mesh/openmvs"
KILLED_AT = 23.9e9


def _on(server, name, memory_gb, os=None):
    headers, _ = _node(server, name)
    body = {
        "name": name,
        "stages": [STAGE],
        "versions": {STAGE: STAGES[STAGE].version},
        "backends": ["cpu"],
        "memory_gb": memory_gb,
        "machine": {"os": os} if os else {},
    }
    agent = server.post(f"{B}/agents/register", json=body, headers=headers).json()["agent_id"]
    return headers, agent


def _task(server):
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
    coord._add_task(job, 0, STAGE, {}, {})
    coord._db.commit()
    return job


def _spent(server, job):
    db = server.app.state.coordinator._db
    return db.execute("SELECT attempts FROM tasks WHERE job_id=?", (job,)).fetchone()[0]


def test_a_node_of_another_system_and_the_same_allowance_takes_it(server):
    mac = _on(server, "mac", 24, "darwin")
    job = _task(server)
    linux = _on(server, "linux", 24, "linux")
    _kill_in(server, mac, _lease(server, mac), limit=KILLED_AT)

    assert _state(server, job)["state"] != "failed"
    assert _lease(server, mac) is None
    assert "tighter_plan" not in _lease(server, linux)["params"]
    assert _spent(server, job) == 2


def test_a_node_of_the_same_system_needs_to_be_roomier(server):
    mac = _on(server, "mac", 24, "darwin")
    job = _task(server)
    _on(server, "mac-2", 24, "darwin")
    other = _on(server, "old", 24)  # says no system: the rule for the same one
    _kill_in(server, mac, _lease(server, mac), limit=KILLED_AT)

    assert _lease(server, other) is None
    assert _lease(server, mac)["params"]["tighter_plan"] is True
    assert _spent(server, job) == 2


def test_a_record_without_a_system_goes_by_the_allowance(server):
    mac = _on(server, "mac", 24)
    job = _task(server)
    linux = _on(server, "linux", 24, "linux")
    _kill_in(server, mac, _lease(server, mac), limit=KILLED_AT)

    assert _lease(server, linux) is None
    assert _state(server, job)["state"] != "failed"  # the tighter plan, on the node it was


def _need(server, job):
    db = server.app.state.coordinator._db
    return db.execute("SELECT need_gb FROM tasks WHERE job_id=?", (job,)).fetchone()[0]


def test_a_job_that_ends_says_the_need_on_either_system(server):
    mac = _on(server, "mac", 24, "darwin")
    job = _task(server)
    need = _need(server, job)
    db = server.app.state.coordinator._db
    db.execute("UPDATE tasks SET attempts=2 WHERE job_id=?", (job,))  # this is the last
    _kill_in(server, mac, _lease(server, mac), limit=KILLED_AT)

    error = _state(server, job)["error"]
    assert "at least 29.9 GB on a Mac" in error
    assert f"at least {need:g} GB on a node of another system" in error


def _killed_twice_on_the_mac(server):
    mac = _on(server, "mac", 24, "darwin")
    job = _task(server)
    for _ in range(2):
        _kill_in(server, mac, _lease(server, mac), limit=KILLED_AT)
    assert _state(server, job)["state"] == "failed"
    return mac


def test_a_remembered_failure_names_another_system_as_a_way_on(server):
    mac = _killed_twice_on_the_mac(server)
    job = _task(server)

    assert _lease(server, mac) is None
    assert "or one of another system" in _state(server, job)["error"]


def test_a_remembered_failure_waits_for_a_node_of_another_system_that_is_off(server, clock):
    _on(server, "linux", 24, "linux")
    clock.now += server.app.state.coordinator.LIVE_S + 1
    mac = _killed_twice_on_the_mac(server)
    job = _task(server)

    assert _lease(server, mac) is None
    assert _state(server, job)["state"] != "failed"
