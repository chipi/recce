"""A laptop that is the only computer that can do the work does it on battery too (ADR-0045).
Power and memory are stand-ins."""

import time

import pytest
from test_node_rests import BATTERY, LOW, MAINS, Machine, _agent, _nodes, _sent, _stage
from test_server_hardening import ALL, B, _job, _lease, _pair, _register

from recon.server import ServerConfig, create_app

WORKING = "Working on battery"
WAITING = "Waiting for power"
SHORT = "Waiting: this computer is short of memory"


@pytest.fixture
def machine(monkeypatch):
    return Machine(monkeypatch, power=BATTERY)


@pytest.fixture
def app(tmp_path, clock):
    cfg = ServerConfig(root=tmp_path / "s", bundles_dir=tmp_path / "b")
    return create_app(cfg, clock)


@pytest.fixture
def studio(app):
    return _pair(app, "studio")


def _task(app):
    db = app.state.coordinator._db
    return db.execute("SELECT state, attempts, on_battery FROM tasks WHERE seq=0").fetchone()


def _first(studio, job):
    return studio.get(f"{B}/jobs/{job}").json()["stages"][0]


def _mesh(seen, during):
    def stage(inputs, params, folder):
        time.sleep(0.2)
        during(seen)
        for name in ("mesh.ply", "mesh.glb"):
            (folder / name).write_bytes(b"x")
        return {"mesh_ply": folder / "mesh.ply", "mesh_glb": folder / "mesh.glb"}

    return stage


def test_the_only_computer_does_the_work_on_battery_and_says_so(
    app, studio, tmp_path, machine, monkeypatch
):
    job = _job(studio)
    seen = {}

    def during(seen):
        seen["stage"] = _first(studio, job)
        seen["held"] = machine.blocks - machine.released

    _stage(monkeypatch, _mesh(seen, during))
    agent = _agent(app, tmp_path, in_process=True)
    asked = _sent(agent)
    assert agent.run_once()

    assert b'"battery_if_alone":true' in asked()[0].content.replace(b" ", b"")
    assert (seen["stage"]["state"], seen["stage"]["condition"]) == ("running", WORKING)
    assert seen["held"] == 1 and machine.released == machine.blocks
    assert _task(app)["state"] == "done"
    assert "condition" not in _first(studio, job)


@pytest.mark.parametrize("other", ["free", "busy"])
def test_it_waits_while_another_computer_can_do_the_work(app, studio, tmp_path, machine, other):
    desk = _pair(app, "node", "desk")
    second = _register(desk, "desk")
    if other == "busy":
        _job(studio)
        assert _lease(desk, second).status_code == 200
    job = _job(studio)
    agent = _agent(app, tmp_path)
    while agent.run_once():  # the busy one's later stages are not the laptop's either
        pass
    stage = _first(studio, job)
    assert stage["state"] == "queued" and "condition" not in stage
    db = app.state.coordinator._db
    names = db.execute("SELECT DISTINCT node FROM attempts").fetchall()
    assert [r["node"] for r in names] == (["desk"] if other == "busy" else [])


@pytest.mark.parametrize("other", ["paused", "offline", "resting", "other stages"])
def test_it_takes_the_work_when_the_other_cannot(app, studio, clock, tmp_path, machine, other):
    desk = _pair(app, "node", "desk")
    stages = ["datasheet/full"] if other == "other stages" else ALL
    second = _register(desk, "desk", stages)
    if other == "paused":
        admin = _pair(app, "studio", "admin")
        node = _nodes(admin)["nodes"][0]["id"]
        assert admin.post(f"{B}/nodes/{node}/pause").status_code == 200
    elif other == "offline":
        clock.now += app.state.coordinator.LIVE_S + 1
    elif other == "resting":
        app.state.coordinator.note_resting(second, None, "on battery")
    _job(studio)
    assert _agent(app, tmp_path).run_once()


def test_under_the_floor_it_waits_for_power_and_takes_nothing(app, studio, tmp_path, machine):
    machine.power = LOW
    job = _job(studio)
    agent = _agent(app, tmp_path)
    asked = _sent(agent)
    assert not agent.run_once()
    assert not agent.run_once()

    assert all(b"battery_if_alone" not in r.content for r in asked())
    assert _first(studio, job)["condition"] == WAITING
    assert _first(studio, job)["state"] == "waiting for a node"
    assert _task(app)["attempts"] == 0


def test_short_of_memory_is_named_and_not_taken_for_battery(app, studio, tmp_path, machine):
    machine.free = 1.0
    job = _job(studio)
    assert not _agent(app, tmp_path).run_once()
    assert _first(studio, job)["condition"] == SHORT
    assert _nodes(studio)["nodes"][0]["resting"] == "short of memory"


def test_the_setting_keeps_the_old_behaviour(app, studio, tmp_path, machine):
    job = _job(studio)
    agent = _agent(app, tmp_path)
    agent.conditions.battery_when_alone = False
    assert not agent.run_once()
    assert _first(studio, job)["condition"] == WAITING


def test_a_low_battery_hands_it_back_once_and_it_is_not_taken_again(
    app, studio, tmp_path, machine, monkeypatch
):
    def during(seen):
        machine.power = LOW
        deadline = time.monotonic() + 10
        from recon.stages import external

        while time.monotonic() < deadline:
            external.check()
            time.sleep(0.01)

    _stage(monkeypatch, _mesh({}, during))
    _job(studio)
    agent = _agent(app, tmp_path, in_process=True)
    assert agent.run_once()
    assert not agent.run_once()
    assert (_task(app)["state"], _task(app)["attempts"]) == ("queued", 0)


def test_a_computer_that_becomes_free_does_not_take_the_task_over(
    app, studio, tmp_path, machine, monkeypatch
):
    job = _job(studio)
    seen = {}

    def during(seen):
        desk = _pair(app, "node", "desk")
        seen["lease"] = _lease(desk, _register(desk, "desk")).status_code
        machine.power = MAINS

    _stage(monkeypatch, _mesh(seen, during))
    assert _agent(app, tmp_path, in_process=True).run_once()
    assert seen["lease"] == 204 and _task(app)["state"] == "done"
    assert _first(studio, job)["state"] == "done"


def _taken(app, studio, resting):
    node = _pair(app, "node", "laptop")
    agent = _register(node, "laptop")
    job = _job(studio)
    body = {"agent_id": agent}
    if resting:
        body |= {"resting": "on battery", "battery_if_alone": True}
    got = node.post(f"{B}/tasks/lease", json=body)
    assert got.status_code == 200, got.text

    def beat(**said):
        r = node.post(f"{B}/tasks/{got.json()['task_id']}/heartbeat",
                      json={"agent_id": agent} | said)  # fmt: skip
        assert r.status_code == 200, r.text
        return r.json()

    return job, got.json(), beat


def test_the_answer_says_that_the_task_is_given_on_battery(app, studio):
    job, task, beat = _taken(app, studio, resting=True)
    assert task["on_battery"] is True
    assert _first(studio, job)["condition"] == WORKING
    beat(on_battery=False)  # mains is back
    assert "condition" not in _first(studio, job)


def test_a_task_taken_on_mains_says_nothing_until_the_charger_goes(app, studio):
    job, task, beat = _taken(app, studio, resting=False)
    assert "on_battery" not in task
    assert "on_battery" not in beat()  # a node from before this says nothing
    assert "condition" not in _first(studio, job)
    assert beat(on_battery=True)["on_battery"] is True  # the only computer: stay awake
    assert _first(studio, job)["condition"] == WORKING


def test_a_node_beside_a_free_one_is_not_told_to_stay_awake(app, studio):
    _, _, beat = _taken(app, studio, resting=False)
    desk = _pair(app, "node", "desk")
    _register(desk, "desk")
    assert "on_battery" not in beat(on_battery=True)


def test_an_older_node_that_rests_is_given_nothing(app, studio):
    node = _pair(app, "node", "laptop")
    agent = _register(node, "laptop")
    _job(studio)
    body = {"agent_id": agent, "resting": "on battery"}
    assert node.post(f"{B}/tasks/lease", json=body).status_code == 204


def test_a_server_without_the_rule_leaves_the_node_resting(
    app, studio, tmp_path, machine, monkeypatch
):
    coord = app.state.coordinator
    note = coord.note_resting
    monkeypatch.setattr(coord, "note_resting", lambda a, t, why, *_: note(a, t, why))
    _job(studio)
    assert not _agent(app, tmp_path).run_once()
    assert _task(app)["attempts"] == 0


def test_the_only_computer_stays_awake_when_the_charger_goes_mid_task(
    tmp_path, clock, machine, monkeypatch
):
    cfg = ServerConfig(root=tmp_path / "s2", bundles_dir=tmp_path / "b2", lease_s=1)
    app = create_app(cfg, clock)
    studio = _pair(app, "studio")
    machine.power = MAINS
    seen = {}

    def during(seen):
        machine.power = BATTERY
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            time.sleep(0.05)
            held = machine.blocks - machine.released
            if held and machine.blocks > 1:
                break
        seen["held"] = machine.blocks - machine.released

    _stage(monkeypatch, _mesh(seen, during))
    _job(studio)
    assert _agent(app, tmp_path, in_process=True).run_once()
    assert seen["held"] == 1 and machine.released == machine.blocks


def test_the_next_stage_of_a_running_pass_is_not_said_to_wait(app, studio):
    job, _, _ = _taken(app, studio, resting=True)
    later = studio.get(f"{B}/jobs/{job}").json()["stages"][1:]
    assert all("reason" not in s and "condition" not in s for s in later)


@pytest.mark.parametrize("desk", [False, True])
def test_the_list_of_nodes_calls_it_resting_only_beside_a_free_one(app, studio, desk):
    node = _pair(app, "node", "laptop")
    agent = _register(node, "laptop")
    if desk:
        _register(_pair(app, "node", "desk"), "desk")
    app.state.coordinator.note_resting(agent, None, "on battery", True)
    _job(studio)
    found = _nodes(studio)
    laptop = found["nodes"][0]
    assert (laptop.get("resting"), laptop.get("on_battery")) == (
        ("on battery", None) if desk else (None, True)
    )
    assert found["queue"][0]["can_run"] == (["desk"] if desk else ["laptop"])
