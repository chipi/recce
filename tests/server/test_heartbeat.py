"""The node's heartbeat depends on nothing slow (ADR-0029)."""

import dataclasses
import hashlib
import logging
import threading
import time

import httpx
import pytest
import scene
from fastapi.testclient import TestClient

from recon.agent import Agent, runner
from recon.server import ServerConfig, create_app
from recon.stages import STAGES

B = "/server/v1"
LEASE_S = 1.2


@pytest.fixture
def server(tmp_path, clock):
    app = create_app(ServerConfig(root=tmp_path / "server", lease_s=LEASE_S), clock)
    client = TestClient(app, base_url="http://testserver")
    bearer = "a-token-from-before-roles"
    app.state.coordinator.add_token(hashlib.sha256(bearer.encode()).hexdigest(), "t")
    client.headers["Authorization"] = f"Bearer {bearer}"
    return client


def _run_while_beating(server, tmp_path, monkeypatch, agent, beats=3):
    """One task whose stage lasts until `beats` heartbeats are in, at most 5 s."""
    seen = []
    server.event_hooks = {
        "request": [lambda r: seen.append(r.url.path) if "heartbeat" in r.url.path else None]
    }
    server.post(f"{B}/jobs", json=scene.upload_scene(server))
    during = []

    def stage(inputs, params, workdir):
        deadline = time.monotonic() + 5
        while len(seen) < beats and time.monotonic() < deadline:
            time.sleep(0.02)
        during.append(len(seen))
        made = {name: workdir / name for name in ("mesh_ply", "mesh_glb")}
        for path in made.values():
            path.write_bytes(b"mesh")
        return made

    monkeypatch.setitem(STAGES, "mesh/tsdf", dataclasses.replace(STAGES["mesh/tsdf"], fn=stage))
    assert agent.run_once()
    return during[0]


def test_a_slow_measurement_of_the_disk_does_not_hold_up_the_heartbeat(
    server, tmp_path, monkeypatch
):
    agent = Agent(server, cache_dir=tmp_path / "agent", in_process=True)
    stuck = threading.Event()
    holds = agent.holds

    def slow():
        if agent._running:
            stuck.wait(8)
        else:
            agent._measured_at = float("-inf")  # due again at the first look of the task
        return holds()

    monkeypatch.setattr(runner, "MEASURE_EVERY_S", 0.0)
    monkeypatch.setattr(agent, "holds", slow)
    try:
        assert _run_while_beating(server, tmp_path, monkeypatch, agent) >= 3
    finally:
        stuck.set()


def test_a_slow_command_does_not_hold_up_the_heartbeat(server, tmp_path, monkeypatch):
    agent = Agent(server, cache_dir=tmp_path / "agent", in_process=True)
    stuck = threading.Event()
    monkeypatch.setattr(agent, "_clear_cache", lambda: stuck.wait(8) and 0)

    def beat(handler_request):
        commands = [{"id": "c1", "kind": "clear_cache", "params": {}}]
        return httpx.Response(200, json={"lease_s": LEASE_S, "commands": commands})

    beats = []
    agent.beat_client = lambda: _mock(lambda r: (beats.append(1), beat(r))[1])
    stop, lost = threading.Event(), threading.Event()
    threads = agent._start_beating("tsk-1", LEASE_S, stop, lost)
    try:
        _until(lambda: len(beats) >= 3)
        assert len(beats) >= 3
    finally:
        stop.set()
        stuck.set()
        for thread in threads:
            thread.join(timeout=5)


def _mock(handler):
    return httpx.Client(transport=httpx.MockTransport(handler), base_url="http://server")


def _until(done, within=5.0):
    deadline = time.monotonic() + within
    while not done() and time.monotonic() < deadline:
        time.sleep(0.01)


def _beating(tmp_path, handler, lease_s, until):
    """The heartbeat alone against `handler`, until `until` holds; whether the lease was lost."""
    agent = Agent(_mock(lambda r: httpx.Response(500)), cache_dir=tmp_path / "agent")
    agent.beat_client = lambda: _mock(handler)
    agent._measured_at = time.monotonic()
    stop, lost = threading.Event(), threading.Event()
    threads = agent._start_beating("tsk-1", lease_s, stop, lost)
    try:
        _until(until)
    finally:
        stop.set()
        for thread in threads:
            thread.join(timeout=5)
    return lost.is_set()


@pytest.mark.parametrize("failure", ["timeout", "500"])
def test_a_failed_beat_is_tried_again_at_once_with_a_timeout_under_the_lease(
    tmp_path, caplog, failure
):
    asked, lease_s = [], 12

    def handler(request):
        asked.append((time.monotonic(), request.extensions["timeout"]))
        if len(asked) == 1:
            if failure == "500":
                return httpx.Response(500)
            raise httpx.ReadTimeout("too slow", request=request)
        return httpx.Response(200, json={"lease_s": lease_s})

    with caplog.at_level(logging.WARNING, logger="recon.agent"):
        _beating(tmp_path, handler, lease_s, lambda: len(asked) >= 2)

    assert asked[1][0] - asked[0][0] < lease_s / 3 / 2
    assert asked[0][1]["read"] == asked[0][1]["connect"] == lease_s * runner.BEAT_TIMEOUT_SHARE
    assert "heartbeat for tsk-1 failed after" in caplog.text


def test_a_beat_that_took_long_is_logged_with_how_long(tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(runner, "SLOW_BEAT_S", 0.05)
    asked = []

    def handler(request):
        time.sleep(0.1)
        asked.append(1)
        return httpx.Response(200, json={"lease_s": LEASE_S})

    with caplog.at_level(logging.WARNING, logger="recon.agent"):
        _beating(tmp_path, handler, LEASE_S, lambda: len(asked) >= 1)

    assert "heartbeat for tsk-1 took 0." in caplog.text


def test_a_refused_beat_stops_the_task(tmp_path):
    assert _beating(tmp_path, lambda r: httpx.Response(409), LEASE_S, lambda: False) is True


@pytest.mark.parametrize("status", [401, 403, 404])
def test_a_server_that_forgot_the_task_ends_it(tmp_path, status):
    asked = []

    def handler(request):
        asked.append(time.monotonic())
        return httpx.Response(status)

    assert _beating(tmp_path, handler, LEASE_S, lambda: False) is True
    assert len(asked) >= runner.BEATS_REFUSED_END_TASK
    assert asked[-1] - asked[0] >= (runner.REFUSED_FOR_LEASES - 1) * LEASE_S


def test_many_refusals_in_a_short_time_do_not_end_the_task(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "REFUSED_FOR_LEASES", 1000)
    asked = []

    def handler(request):
        asked.append(1)
        return httpx.Response(404)

    many = runner.BEATS_REFUSED_END_TASK + 5
    assert _beating(tmp_path, handler, LEASE_S, lambda: len(asked) >= many) is False


def test_refusals_that_are_not_in_a_row_do_not_end_the_task(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "BEATS_REFUSED_END_TASK", 3, raising=False)
    asked = []

    def handler(request):
        asked.append(1)
        status = {1: 404, 2: 403, 0: 500}[len(asked) % 3]
        return httpx.Response(status)

    assert _beating(tmp_path, handler, LEASE_S, lambda: len(asked) >= 9) is False
