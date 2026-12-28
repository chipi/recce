"""What the second closing review of the server, the agent and the share gateway found."""

import hashlib
import json
import os
import time
from types import SimpleNamespace

import httpx
import pytest
import uvicorn
from fastapi.testclient import TestClient
from test_late_results import _lapse_out, _lease_until, _send
from test_release_review import DENSE, Worker, _state
from test_release_review import _job as _dense_job
from test_server_hardening import B, _job, _lease, _pair, _register

from recon.agent import Agent, runner
from recon.server import ServerConfig, create_app
from recon.server import __main__ as server_cli
from recon.server.cleanup import UNNAMED_GRANT_GRACE_S
from recon.share import __main__ as share_cli
from recon.share import create_gateway
from recon.share.access import meta_path, read_views, write_json_atomic


@pytest.fixture
def app(tmp_path, clock):
    return create_app(ServerConfig(root=tmp_path / "s", bundles_dir=tmp_path / "b"), clock)


@pytest.fixture
def studio(app):
    return _pair(app, "studio")


# 1: a node that pairs again keeps what it holds


def _pair_again(app, old, role="node", replaces=True):
    client = TestClient(app, base_url="http://testserver")
    code = client.post(f"{B}/pairing/start", json={"role": role}).json()["code"]
    body = {"code": code, "client_name": "node"}
    if replaces:
        body["replaces"] = old.headers["Authorization"].removeprefix("Bearer ")
    token = client.post(f"{B}/pair", json=body).json()["token"]
    client.headers["Authorization"] = f"Bearer {token}"
    return client


def _hand_in(node, task):
    """As a restarted agent does: it registers, asks for the task back and sends the result."""
    agent = _register(node)
    said = node.post(f"{B}/tasks/{task}/claim", json={"agent_id": agent})
    return said, agent


@pytest.mark.parametrize("lapsed", [False, True])
def test_a_node_that_paired_again_hands_in_the_result_it_kept(app, studio, clock, lapsed):
    node = _pair(app, "node")
    agent = _register(node)
    job = _job(studio)
    task = _lease(node, agent).json()["task_id"]
    if lapsed:
        clock.now += 61
        studio.get(f"{B}/jobs/{job}")

    again = _pair_again(app, node)
    said, new_agent = _hand_in(again, task)

    assert said.status_code == 200, said.text
    assert _send(again, task, new_agent).status_code == 200
    assert studio.get(f"{B}/jobs/{job}").json()["stages"][0]["state"] == "done"
    assert node.post(f"{B}/tasks/{task}/claim", json={"agent_id": agent}).status_code == 401


def test_a_node_that_only_says_it_is_that_node_claims_nothing(app, studio):
    node = _pair(app, "node")
    agent = _register(node)
    _job(studio)
    task = _lease(node, agent).json()["task_id"]

    other = _pair_again(app, node, replaces=False)  # the same name, without the old token
    said, _ = _hand_in(other, task)

    assert said.status_code == 403


def test_a_studios_code_cannot_replace_a_nodes_token(app, studio):
    node = _pair(app, "node")
    agent = _register(node)
    _job(studio)
    _lease(node, agent)
    client = TestClient(app, base_url="http://testserver")
    code = client.post(f"{B}/pairing/start", json={"role": "studio"}).json()["code"]
    old = node.headers["Authorization"].removeprefix("Bearer ")

    said = client.post(f"{B}/pair", json={"code": code, "client_name": "s", "replaces": old})

    assert said.status_code == 409
    assert node.post(f"{B}/tasks/lease", json={"agent_id": agent}).status_code == 204


# 2: a job that lapses failed before the upgrade lost what its later stages need


@pytest.mark.parametrize("stage", ["sfm/colmap", "mesh/openmvs", "splat/brush"])
def test_a_job_without_its_datasheets_base_is_not_reopened(app, studio, clock, stage):
    node = Worker(app)
    job = _dense_job(studio, {"products": DENSE}).json()["job_id"]
    task = _lease_until(node, stage)
    _lapse_out(node, task, studio, job, clock)
    db = app.state.coordinator._db
    with db:  # as the server before the upgrade left it: the job failed, the rest cancelled
        db.execute("UPDATE jobs SET state='failed', error=?", (f"{stage}: lease lapsed 3 times",))
        db.execute("DELETE FROM tasks WHERE stage='datasheet/full'")
        db.execute("UPDATE tasks SET state='cancelled' WHERE state IN ('queued', 'leased')")
    outputs = json.loads(db.execute("SELECT outputs FROM jobs").fetchone()["outputs"])
    del outputs["_datasheet"]
    with db:
        db.execute("UPDATE jobs SET outputs=?", (json.dumps(outputs),))
    who = {"agent_id": node.agent}
    url = f"{B}/tasks/{task['task_id']}"

    assert node.client.post(f"{url}/claim", json=who).status_code == 410
    assert node.client.post(f"{url}/heartbeat", json=who).status_code == 409
    assert node.complete(task).status_code == 409
    assert _state(studio, job)["state"] == "failed"


# 3: a clock that jumps


def test_a_clock_that_jumps_withdraws_no_upload(server, clock):
    coord, store = server.app.state.coordinator, server.app.state.store
    steady = SimpleNamespace(now=50.0)
    coord.monotonic = lambda: steady.now
    coord.nodes()  # looked at once, before the jump
    data = b"sent under the stale clock"
    sha = hashlib.sha256(data).hexdigest()
    assert server.put(f"{B}/blobs/{sha}", content=data).status_code == 201
    # The wall clock is set forward two days: the file now looks that old.
    then = time.time() - 2 * UNNAMED_GRANT_GRACE_S
    os.utime(store.path(sha), (then, then))
    clock.now += 2 * UNNAMED_GRANT_GRACE_S
    steady.now += 2

    coord.collect_garbage()

    assert store.has(sha) and coord.granted("owner", [sha]) == {sha}


def test_after_a_jump_an_upload_is_given_its_full_day_and_then_withdrawn(server, clock):
    coord, store = server.app.state.coordinator, server.app.state.store
    steady = SimpleNamespace(now=50.0)
    coord.monotonic = lambda: steady.now
    coord.nodes()
    data = b"never named by a job"
    sha = hashlib.sha256(data).hexdigest()
    server.put(f"{B}/blobs/{sha}", content=data)
    then = time.time() - 3 * UNNAMED_GRANT_GRACE_S
    os.utime(store.path(sha), (then, then))
    clock.now += 2 * UNNAMED_GRANT_GRACE_S
    steady.now += 2
    coord.nodes()
    coord._jumped_at -= UNNAMED_GRANT_GRACE_S + 60  # a day has passed since the jump

    coord.collect_garbage()

    assert not store.has(sha)


# 4: a lease request in flight


def _agent(tmp_path, monkeypatch, lease):
    def answer(request):
        if request.url.path.endswith("/tasks/lease"):
            return lease()
        return httpx.Response(200, json={"protocol": 2, "agent_id": "agt-1"})

    client = httpx.Client(transport=httpx.MockTransport(answer), base_url="http://server")
    return Agent(client, tmp_path / "cache", "n", drain=tmp_path / "agent.drain")


def test_a_node_is_busy_while_it_asks_for_work(tmp_path, monkeypatch):
    seen = []

    def lease():
        seen.append(runner.busy_with(tmp_path / "cache"))
        return httpx.Response(204)

    agent = _agent(tmp_path, monkeypatch, lease)

    assert agent.run_once() is False

    assert seen == ["asking for work"]
    assert runner.busy_with(tmp_path / "cache") is None


def test_a_drain_asked_as_the_node_was_about_to_ask_stops_it(tmp_path, monkeypatch):
    asked = []
    agent = _agent(tmp_path, monkeypatch, lambda: asked.append(1) or httpx.Response(204))
    looks = iter([False, True])  # the installer writes its marker between the two looks
    monkeypatch.setattr(agent, "_draining", lambda: next(looks))

    assert agent.run_once() is False

    assert asked == [] and runner.busy_with(tmp_path / "cache") is None


def test_a_failed_lease_request_leaves_the_node_idle(tmp_path, monkeypatch):
    def lease():
        raise httpx.ReadTimeout("no answer")

    agent = _agent(tmp_path, monkeypatch, lease)

    with pytest.raises(httpx.ReadTimeout):
        agent.run_once()

    assert runner.busy_with(tmp_path / "cache") is None


@pytest.mark.parametrize(
    ("age", "busy"), [(60, "sending the result of task tsk-9"), (25 * 3600, None)]
)
def test_a_result_not_yet_sent_keeps_the_node_busy_while_it_is_kept(tmp_path, age, busy):
    folder = tmp_path / "results" / "tsk-9"
    folder.mkdir(parents=True)
    record = {"task_id": "tsk-9", "made_at": time.time() - age}
    (folder / "result.json").write_text(json.dumps(record))

    assert runner.busy_with(tmp_path) == busy


# 5: a reverse proxy on another host


def _served(app, told: dict, address: str):
    """The app as uvicorn serves it with what the command handed it."""
    kept = {k: v for k, v in told.items() if k == "forwarded_allow_ips"}
    config = uvicorn.Config(app, **kept)
    config.load()
    return TestClient(config.loaded_app, base_url="http://testserver", client=(address, 5))


def _open_shares(client, root, sid, viewers):
    for i in range(viewers):
        client.get(f"/s/{sid}/", headers={"X-Forwarded-For": f"203.0.113.{i}"})
    return read_views(root, sid)


def _bundle(root, sid):
    (root / sid).mkdir(parents=True)
    write_json_atomic(meta_path(root, sid), {"kind": "anonymous"})


@pytest.mark.parametrize(("proxy", "views"), [("10.0.0.5", 15), ("10.9.9.9", 10)])
def test_share_counts_the_viewers_behind_a_trusted_proxy(tmp_path, monkeypatch, proxy, views):
    told = {}
    monkeypatch.setattr(share_cli.uvicorn, "run", lambda app, **kw: told.update(kw))
    monkeypatch.setattr(
        "sys.argv",
        ["recon share", "--bundles", str(tmp_path), "--forwarded-allow-ips", "10.0.0.5"],
    )
    share_cli.main()
    _bundle(tmp_path, "a" * 32)
    client = _served(create_gateway(tmp_path), told, proxy)

    assert _open_shares(client, tmp_path, "a" * 32, 15) == views


def test_without_the_option_uvicorns_own_default_stands(tmp_path, monkeypatch):
    told = {}
    monkeypatch.setattr(share_cli.uvicorn, "run", lambda app, **kw: told.update(kw))
    monkeypatch.setattr("sys.argv", ["recon share", "--bundles", str(tmp_path)])

    share_cli.main()

    assert told.get("forwarded_allow_ips") is None


@pytest.mark.parametrize(("proxy", "views"), [("10.0.0.5", 15), ("10.9.9.9", 10)])
def test_the_server_counts_the_viewers_behind_a_trusted_proxy(tmp_path, monkeypatch, proxy, views):
    told = {}
    monkeypatch.setattr(server_cli.uvicorn, "run", lambda app, **kw: told.update(kw, app=app))
    argv = ["--dir", str(tmp_path / "s"), "--bundles", str(tmp_path / "b"), "--no-tls"]
    assert server_cli.main([*argv, "--forwarded-allow-ips", "10.0.0.5"]) == 0
    _bundle(tmp_path / "b", "a" * 32)
    client = _served(told["app"], told, proxy)

    assert _open_shares(client, tmp_path / "b", "a" * 32, 15) == views


def test_trusting_every_proxy_does_not_let_a_stranger_pose_as_this_machine(tmp_path, clock):
    app = create_app(ServerConfig(root=tmp_path / "s", bundles_dir=tmp_path / "b"), clock)
    client = _served(app, {"forwarded_allow_ips": "*"}, "10.9.9.9")
    for claimed in ("127.0.0.1", "testclient"):
        got = client.post(
            f"{B}/pairing/start",
            json={},
            headers={"X-Forwarded-For": claimed, "Host": "127.0.0.1"},
        )
        assert got.status_code == 403, claimed
