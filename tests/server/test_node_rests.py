"""A node that should not work just now says so, keeps its machine awake while it does, and
hands a task back when the battery runs low (ADR-0039)."""

import dataclasses
import time

import pytest
from test_server_hardening import B, _job, _lease, _pair, _register

from recon.agent import Agent, capabilities, conditions
from recon.agent.capabilities import Power
from recon.server import ServerConfig, create_app
from recon.stages import STAGES, external

MAINS, BATTERY, LOW = Power(True, False, 90), Power(True, True, 55), Power(True, True, 39)
DESKTOP = Power(False, False, None)


class Machine:
    """What the machine says, set by the test."""

    def __init__(self, monkeypatch, power=MAINS, free=8.0):
        self.power, self.free = power, free
        self.blocks, self.released = 0, 0
        monkeypatch.setattr(capabilities, "power", lambda: self.power)
        monkeypatch.setattr(capabilities, "available_memory_gb", lambda: self.free)
        monkeypatch.setattr(conditions, "sleep_block", self._block)

    def _block(self):
        self.blocks += 1

        def release():
            self.released += 1

        return release


@pytest.fixture
def machine(monkeypatch):
    return Machine(monkeypatch)


@pytest.fixture
def app(tmp_path, clock):
    return create_app(ServerConfig(root=tmp_path / "s", bundles_dir=tmp_path / "b"), clock)


@pytest.fixture
def studio(app):
    return _pair(app, "studio")


def _agent(app, tmp_path, name="laptop", allowed=False, **kw):
    node = _pair(app, "node", name)
    rest = conditions.Conditions(16.0, on_battery_allowed=allowed)
    agent = Agent(node, cache_dir=tmp_path / name, name=name, conditions=rest, **kw)
    agent.condition_s = 0.02
    return agent


def _nodes(studio):
    return studio.get(f"{B}/nodes").json()


def _sent(agent):
    seen = []
    agent.client.event_hooks = {"request": [lambda r: seen.append(r)]}
    return lambda: [r for r in seen if r.url.path == f"{B}/tasks/lease"]


@pytest.mark.parametrize(
    ("power", "free", "why"),
    [(BATTERY, 8.0, "on battery"), (MAINS, 1.0, "short of memory")],
)
def test_a_resting_node_is_given_no_task_and_says_why(
    app, studio, tmp_path, machine, power, free, why, monkeypatch
):
    machine.power, machine.free = power, free
    job = _job(studio)
    agent = _agent(app, tmp_path)
    assert not agent.run_once()

    found = _nodes(studio)
    assert [(n["state"], n.get("resting")) for n in found["nodes"]] == [("idle", why)]
    queued = found["queue"][0]
    assert queued["can_run"] == []
    assert queued["reason"] == f"waiting: laptop is resting ({why})"
    status = studio.get(f"{B}/jobs/{job}").json()
    assert status["state"] == "queued" and status["stages"][0]["reason"] == queued["reason"]
    assert "mesh/tsdf" in found["offered_stages"]

    machine.power, machine.free = MAINS, 8.0
    monkeypatch.setattr(conditions, "STEADY_S", 0.0)  # as a minute later
    assert agent.run_once()
    assert "resting" not in _nodes(studio)["nodes"][0]


def test_a_node_stays_live_while_it_rests(app, studio, clock, tmp_path, machine):
    machine.power = BATTERY
    agent = _agent(app, tmp_path)
    for _ in range(5):
        clock.now += 100
        assert not agent.run_once()
    assert _nodes(studio)["nodes"][0]["state"] == "idle"


def test_the_owners_commands_reach_a_resting_node(app, studio, tmp_path, machine):
    machine.power = BATTERY
    agent = _agent(app, tmp_path)
    agent.machine = capabilities.Machine("linux", "x86_64", 8, 8.0, ("cpu",))
    agent.register()
    admin = _pair(app, "studio", "admin")
    node = _nodes(admin)["nodes"][0]["id"]
    said = admin.post(f"{B}/nodes/{node}/commands", json={"kind": "clear_cache"})
    assert said.status_code == 200, said.text
    assert not agent.run_once()
    assert not agent.run_once()
    assert _nodes(admin)["nodes"][0]["commands"][0]["state"] == "done"


def test_an_owner_who_allows_battery_has_the_node_work(app, studio, tmp_path, machine):
    machine.power = LOW
    _job(studio)
    assert _agent(app, tmp_path, allowed=True).run_once()


def test_an_older_server_is_not_asked_while_the_node_rests(app, studio, tmp_path, machine):
    machine.power = BATTERY
    _job(studio)
    agent = _agent(app, tmp_path)
    agent.register()
    agent.features = frozenset()
    agent._server_features = lambda: frozenset()
    asked = _sent(agent)
    assert not agent.run_once()
    assert asked() == []


def test_a_server_updated_under_a_resting_node_is_noticed(app, studio, tmp_path, machine):
    machine.power = BATTERY
    agent = _agent(app, tmp_path)
    agent.register()
    agent.features = frozenset()
    agent._features_at = float("-inf")  # as a minute after the last look
    asked = _sent(agent)
    assert not agent.run_once()
    assert len(asked()) == 1 and "resting" in agent.features


def _until_stopped(seconds=10.0):
    def stage(inputs, params, folder):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            external.check()
            time.sleep(0.01)
        raise AssertionError("it was not stopped")

    return stage


def _stage(monkeypatch, fn):
    monkeypatch.setitem(STAGES, "mesh/tsdf", dataclasses.replace(STAGES["mesh/tsdf"], fn=fn))


def test_a_low_battery_hands_the_task_back_for_another_node(
    app, studio, tmp_path, machine, monkeypatch
):
    def stage(inputs, params, folder):
        time.sleep(0.2)  # on mains: held awake first
        machine.power = LOW
        return _until_stopped()(inputs, params, folder)

    _stage(monkeypatch, stage)
    job = _job(studio)
    agent = _agent(app, tmp_path, in_process=True)
    assert agent.run_once()

    db = app.state.coordinator._db
    task = db.execute("SELECT state, attempts, agent_id FROM tasks WHERE seq=0").fetchone()
    assert (task["state"], task["attempts"], task["agent_id"]) == ("queued", 0, None)
    assert [r["ending"] for r in db.execute("SELECT ending FROM attempts")] == ["cancelled"]
    assert studio.get(f"{B}/jobs/{job}").json()["state"] != "failed"
    assert machine.released == machine.blocks >= 1
    assert not agent.run_once()  # now it rests
    other = _pair(app, "node", "desk")
    assert _lease(other, _register(other, "desk")).status_code == 200


def test_a_task_goes_on_above_the_limit_and_the_machine_may_sleep_on_battery(
    app, studio, tmp_path, machine, monkeypatch
):
    seen = {}

    def stage(inputs, params, folder):
        time.sleep(0.2)
        seen["awake"] = (machine.blocks, machine.released)
        machine.power = BATTERY  # 55%: it goes on
        time.sleep(0.2)
        seen["battery"] = (machine.blocks, machine.released)
        external.check()
        machine.power = MAINS
        time.sleep(0.2)
        seen["again"] = (machine.blocks, machine.released)
        raise ValueError("done looking")

    _stage(monkeypatch, stage)
    _job(studio)
    assert _agent(app, tmp_path, in_process=True).run_once()
    assert seen == {"awake": (1, 0), "battery": (1, 1), "again": (2, 1)}
    assert machine.released == 2


def test_memory_must_come_well_back_before_the_node_works_again(machine):
    rest = conditions.Conditions(16.0)
    said = []
    for free in (8.0, 2.5, 2.3, 2.5, 3.9, 4.0, 2.5):
        machine.free = free
        said.append(rest.resting())
    short = "short of memory"
    assert said == [None, None, short, short, short, None, None]
    machine.free = None  # not known: it works
    assert rest.resting() is None


def test_a_loose_plug_does_not_have_tasks_taken_and_handed_back_without_end(machine):
    now = [1000.0]
    rest = conditions.Conditions(16.0, clock=lambda: now[0])
    assert rest.resting() is None  # on mains since it started
    taken = 0
    for step in range(120):  # ten minutes: a little battery every half minute
        now[0] += 5
        machine.power = LOW if step % 6 == 0 else MAINS
        taken += rest.resting() is None
    assert taken == 0
    machine.power = MAINS
    now[0] += conditions.STEADY_S
    assert rest.resting() is None


def test_one_low_reading_alone_does_not_hand_a_task_back(machine):
    rest = conditions.Conditions(16.0)
    said = []
    for power in (LOW, MAINS, LOW, LOW):
        machine.power = power
        said.append(rest.must_hand_back())
    assert said == [False, False, False, True]


@pytest.mark.parametrize("power", [DESKTOP, Power(None, False, None)])
def test_a_machine_without_a_battery_does_not_rest_for_memory(machine, power):
    """A model server holds its memory for good: its node would never work again."""
    machine.power, machine.free = power, 0.5
    assert conditions.Conditions(128.0).resting() is None


def test_the_memory_marks_stop_growing_with_a_large_machine(machine):
    rest = conditions.Conditions(256.0)
    machine.free = 4.1
    assert rest.resting() is None
    machine.free = 3.9
    assert rest.resting() == "short of memory"
    machine.free = 6.0
    assert rest.resting() is None


def test_a_machine_without_a_battery_or_not_known_does_not_rest_for_it(machine):
    for power in (DESKTOP, Power(None, None, None)):
        machine.power = power
        assert conditions.Conditions(16.0).resting() is None
        assert conditions.Conditions(16.0).on_mains()
    machine.power = Power(True, True, None)  # charge not known: a running task goes on
    assert not conditions.Conditions(16.0).must_hand_back()


@pytest.mark.parametrize(
    ("system", "want"),
    [
        ("darwin", ["/usr/bin/caffeinate", "-i", "-w", "PID"]),
        (
            "linux",
            ["/bin/systemd-inhibit", "--what=idle", "--who=Recce", "--why=a render task",
             "--mode=block", "cat"],
        ),
        ("win32", None),
    ],
)  # fmt: skip
def test_the_sleep_block_is_tied_to_the_agent_and_leaves_the_screen_alone(
    monkeypatch, system, want
):
    started = []

    class Process:
        def __init__(self, cmd, **kw):
            started.append((cmd, kw))
            self.stdin = None
            self.ended = False

        def terminate(self):
            self.ended = True

        def wait(self, timeout=None):
            return 0

    monkeypatch.setattr(conditions.sys, "platform", system)
    found = {"caffeinate": "/usr/bin/caffeinate", "systemd-inhibit": "/bin/systemd-inhibit"}
    monkeypatch.setattr(conditions.shutil, "which", found.get)
    monkeypatch.setattr(conditions.os, "getpid", lambda: "PID")
    monkeypatch.setattr(conditions.subprocess, "Popen", Process)
    release = conditions.sleep_block()
    if want is None:
        assert release is None and started == []
        return
    cmd, kw = started[0]
    assert cmd == want
    if system == "linux":  # the pipe closes when the agent dies, which ends the block
        assert kw["stdin"] == conditions.subprocess.PIPE
    release()


def test_no_sleep_block_where_the_program_is_missing(monkeypatch):
    monkeypatch.setattr(conditions.shutil, "which", lambda name: None)
    assert conditions.sleep_block() is None


# a lid closed during a task: the node is silent for hours, the server's clocks both go on


def _asleep_for(app, studio, clock, seconds, other_asks):
    app.state.coordinator.monotonic = clock  # else it reads as a jump of the server's own clock
    node, other = _pair(app, "node", "laptop"), _pair(app, "node", "desk")
    agent, second = _register(node, "laptop"), _register(other, "desk")
    _job(studio)
    task = _lease(node, agent).json()["task_id"]
    clock.now += seconds
    taken = None
    if other_asks:
        # The holder is waited for first (ADR-0029): at most five minutes.
        assert _lease(other, second).status_code == 204
        clock.now += 301
        taken = _lease(other, second)
    beat = node.post(f"{B}/tasks/{task}/heartbeat", json={"agent_id": agent})
    return taken, beat


def test_after_hours_asleep_the_node_has_its_task_back_if_nobody_took_it(app, studio, clock):
    _, beat = _asleep_for(app, studio, clock, 8 * 3600, other_asks=False)
    assert beat.status_code == 200
    db = app.state.coordinator._db
    assert [r["ending"] for r in db.execute("SELECT ending FROM attempts")] == [None]
    assert db.execute("SELECT attempts FROM tasks WHERE seq=0").fetchone()[0] == 1


def test_after_hours_asleep_a_task_another_node_took_is_stopped(app, studio, clock):
    taken, beat = _asleep_for(app, studio, clock, 8 * 3600, other_asks=True)
    assert taken.status_code == 200 and beat.status_code == 409


def test_a_late_result_of_a_node_that_slept_is_taken_when_nobody_else_has_the_task(
    app, studio, clock, tmp_path, machine, monkeypatch
):
    app.state.coordinator.monotonic = clock

    def stage(inputs, params, folder):
        clock.now += 8 * 3600  # the lid was closed here
        for name in ("mesh.ply", "mesh.glb"):
            (folder / name).write_bytes(b"x")
        return {"mesh_ply": folder / "mesh.ply", "mesh_glb": folder / "mesh.glb"}

    _stage(monkeypatch, stage)
    _job(studio)
    assert _agent(app, tmp_path, in_process=True).run_once()
    db = app.state.coordinator._db
    task = db.execute("SELECT state, attempts FROM tasks WHERE seq=0").fetchone()
    assert (task["state"], task["attempts"]) == ("done", 1)


def test_a_smaller_node_does_not_wait_for_a_roomier_one_that_rests(app, studio):
    coord = app.state.coordinator
    small, big = _pair(app, "node", "small"), _pair(app, "node", "big")
    for node, name in ((small, "small"), (big, "big")):
        _register(node, name)
    rows = {r["name"]: r for r in coord._node_rows()}
    assert not rows["big"]["resting"]
    coord.note_resting(rows["big"]["agent_id"], None, "on battery")
    _job(studio)
    reason = _nodes(studio)["queue"][0]
    assert reason["can_run"] == ["small"]
    _register(big, "big")  # started again: it says so anew if it still rests
    assert [n.get("resting") for n in _nodes(studio)["nodes"]] == [None, None]


def test_a_resting_node_that_could_not_take_it_anyway_is_not_the_reason(app, studio):
    node = _pair(app, "node", "small")
    body = {"name": "small", "stages": ["mesh/tsdf"], "backends": ["cpu"], "memory_gb": 0.1}
    body["versions"] = {"mesh/tsdf": STAGES["mesh/tsdf"].version}
    agent = node.post(f"{B}/agents/register", json=body).json()["agent_id"]
    app.state.coordinator.note_resting(agent, None, "on battery")
    _job(studio)
    assert "GB" in _nodes(studio)["queue"][0]["reason"]
