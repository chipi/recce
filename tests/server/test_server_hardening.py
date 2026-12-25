"""Versions, lapsed leases, transient errors and token roles (review, A2-A4, A8, A10)."""

import dataclasses
import hashlib
import importlib
import importlib.metadata
import logging
import sqlite3

import httpx
import pytest
import scene
from fastapi.testclient import TestClient

import recon
from recon.agent import Agent, runner
from recon.server import ServerConfig, create_app
from recon.server.coordinator import SCHEMA_VERSION
from recon.stages import STAGES

B = "/server/v1"
ALL = ["mesh/tsdf", "mesh/textured", "datasheet/full"]


def _versions(stages):
    return {s: STAGES[s].version for s in stages}


@pytest.fixture
def app(tmp_path, clock):
    return create_app(ServerConfig(root=tmp_path / "s", bundles_dir=tmp_path / "b"), clock)


def _pair(app, role, name=None):
    c = TestClient(app, base_url="http://testserver")
    code = c.post(f"{B}/pairing/start", json={"role": role}).json()["code"]
    got = c.post(f"{B}/pair", json={"code": code, "client_name": name or role}).json()
    c.headers["Authorization"] = f"Bearer {got['token']}"
    return c


def _legacy(app):
    """A token from before roles existed."""
    bearer = "legacy-token"
    app.state.coordinator.add_token(hashlib.sha256(bearer.encode()).hexdigest(), "old")
    return TestClient(
        app, base_url="http://testserver", headers={"Authorization": f"Bearer {bearer}"}
    )


@pytest.fixture
def studio(app):
    return _pair(app, "studio")


def _register(node, name="x3", stages=ALL, versions=None):
    body = {"name": name, "stages": list(stages), "backends": ["cpu"]}
    body["versions"] = _versions(stages) if versions is None else versions
    return node.post(f"{B}/agents/register", json=body).json()["agent_id"]


def _job(studio):
    return studio.post(f"{B}/jobs", json=scene.upload_scene(studio)).json()["job_id"]


def _lease(node, agent_id):
    return node.post(f"{B}/tasks/lease", json={"agent_id": agent_id})


def _stage(studio, job, i=0):
    return studio.get(f"{B}/jobs/{job}").json()["stages"][i]


# A2: versions


def test_a_node_on_old_code_is_not_leased_a_newer_stage_and_the_job_says_why(app, studio):
    node = _pair(app, "node")
    old = _register(node, versions={**_versions(ALL), "mesh/tsdf": "1"})
    job = _job(studio)
    assert _lease(node, old).status_code == 204
    stage = _stage(studio, job)
    assert stage["state"] == "waiting for a node"
    assert stage["reason"] == (
        f"waiting: no node has mesh/tsdf at version {STAGES['mesh/tsdf'].version}; x3 has version 1"
    )
    view = studio.get(f"{B}/nodes").json()
    (x3,) = view["nodes"]
    assert x3["versions"]["mesh/tsdf"] == "1" and x3["behind"] == ["mesh/tsdf"]
    assert "mesh/tsdf" not in view["offered_stages"]
    assert view["queue"][0]["can_run"] == [] and "version" in view["queue"][0]["reason"]


def test_an_agent_that_sends_no_versions_is_behind_for_every_stage(app, studio):
    node = _pair(app, "node")
    old = _register(node, versions={})
    job = _job(studio)
    assert _lease(node, old).status_code == 204
    assert studio.get(f"{B}/nodes").json()["nodes"][0]["behind"] == sorted(ALL)
    assert "older agent" in _stage(studio, job)["reason"]


def test_a_dense_product_only_old_nodes_offer_is_refused_with_the_versions(app, studio):
    node = _pair(app, "node")
    _register(node, stages=["sfm/colmap", "splat/brush"], versions={"sfm/colmap": "1"})
    body = scene.upload_scene(studio)
    body["params"] = {"products": ["mesh_textured", "splat"]}
    refused = studio.post(f"{B}/jobs", json=body)
    assert refused.status_code == 409 and "version" in refused.json()["detail"]


def test_the_agent_sends_its_stage_versions(app, studio, tmp_path):
    node = _pair(app, "node")
    Agent(node, cache_dir=tmp_path / "a", name="x3").register()
    (x3,) = studio.get(f"{B}/nodes").json()["nodes"]
    assert x3["versions"] == _versions(STAGES) and x3["behind"] == []


def test_the_agent_refuses_a_task_of_another_version_and_it_is_requeued(
    app, studio, tmp_path, monkeypatch
):
    node = _pair(app, "node")
    job = _job(studio)
    agent = Agent(node, cache_dir=tmp_path / "a")
    agent.register()
    real = node.post

    def post(url, *a, **kw):
        r = real(url, *a, **kw)
        if url.endswith("/tasks/lease") and r.status_code == 200:
            return httpx.Response(200, json={**r.json(), "version": "999"}, request=r.request)
        return r

    monkeypatch.setattr(node, "post", post)
    assert agent.run_once()
    state = studio.get(f"{B}/jobs/{job}").json()
    assert state["state"] == "running" and state["stages"][0]["state"] == "queued"


def test_a_result_records_who_made_it_and_the_cache_can_be_cleared(app, studio, tmp_path):
    from recon.server.__main__ import main

    node = _pair(app, "node")
    agent = Agent(node, cache_dir=tmp_path / "a", name="x3")
    _job(studio)
    while agent.run_once():
        pass
    db = sqlite3.connect(app.state.config.root / "server.sqlite")
    made = db.execute("SELECT produced_by FROM tasks WHERE stage='mesh/tsdf'").fetchone()[0]
    assert STAGES["mesh/tsdf"].version in made and "x3" in made

    assert main(["cache", "--clear", "--stage", "mesh/textured", "--dir",
                 str(app.state.config.root)]) == 0  # fmt: skip
    again = _job(studio)
    states = [s["state"] for s in studio.get(f"{B}/jobs/{again}").json()["stages"]]
    assert states[:2] == ["done", "queued"]

    assert main(["cache", "--clear", "--dir", str(app.state.config.root)]) == 0
    third = _job(studio)
    assert _stage(studio, third)["state"] == "queued"


# A3: a node that dies


def test_a_dead_nodes_task_is_requeued_without_another_node_asking(app, studio, clock):
    node = _pair(app, "node")
    a = _register(node)
    job = _job(studio)
    assert _lease(node, a).status_code == 200
    clock.now += 5 * 3600
    stage = _stage(studio, job)
    assert stage["state"] == "waiting for a node" and stage["attempts"] == 1
    assert "offline" in stage["reason"]
    assert studio.get(f"{B}/nodes").json()["queue"][0]["stage"] == "mesh/tsdf"


def test_a_lease_lapsed_at_the_last_attempt_fails_the_job_when_it_is_read(app, studio, clock):
    node = _pair(app, "node")
    a = _register(node)
    job = _job(studio)
    for _ in range(3):
        assert _lease(node, a).status_code == 200
        clock.now += 61
    state = studio.get(f"{B}/jobs/{job}").json()
    assert state["state"] == "failed" and "lapsed" in state["error"]


# A4: transient errors


def test_a_late_heartbeat_and_result_are_accepted_until_the_task_is_given_away(app, studio, clock):
    node, other = _pair(app, "node", "x3"), _pair(app, "node", "dgx")
    a = _register(node)
    job = _job(studio)
    task = _lease(node, a).json()["task_id"]
    who = {"agent_id": a}
    clock.now += 90
    assert studio.get(f"{B}/jobs/{job}").status_code == 200  # the reaper has run
    assert node.post(f"{B}/tasks/{task}/heartbeat", json=who).status_code == 200
    assert _stage(studio, job)["state"] == "running"
    clock.now += 90
    assert (
        node.post(f"{B}/tasks/{task}/complete", json=who | {"outputs": _fused(node)}).status_code
        == 200
    )

    second = _lease(node, a).json()["task_id"]
    clock.now += 90
    b = _register(other, "dgx")
    assert _lease(other, b).json()["task_id"] == second
    assert node.post(f"{B}/tasks/{second}/heartbeat", json=who).status_code == 409
    late = who | {"outputs": {}}
    assert node.post(f"{B}/tasks/{second}/complete", json=late).status_code == 409


def _fused(node):
    return {name: scene.put(node, name.encode()) for name in ("mesh_ply", "mesh_glb")}


def test_completing_twice_with_the_same_outputs_is_not_an_error(app, studio):
    node = _pair(app, "node")
    a = _register(node)
    job = _job(studio)
    task = _lease(node, a).json()["task_id"]
    body = {"agent_id": a, "outputs": _fused(node)}
    assert node.post(f"{B}/tasks/{task}/complete", json=body).status_code == 200
    assert node.post(f"{B}/tasks/{task}/complete", json=body).status_code == 200
    assert len(studio.get(f"{B}/jobs/{job}").json()["stages"]) == 3
    other = {"agent_id": a, "outputs": {}}
    assert node.post(f"{B}/tasks/{task}/complete", json=other).status_code == 409


def test_a_retryable_failure_is_requeued_until_the_attempts_are_spent(app, studio):
    node = _pair(app, "node")
    a = _register(node)
    job = _job(studio)
    for attempt in (1, 2, 3):
        task = _lease(node, a).json()["task_id"]
        body = {"agent_id": a, "error": "ReadError: reset", "retryable": True}
        assert node.post(f"{B}/tasks/{task}/fail", json=body).status_code == 200
        state = studio.get(f"{B}/jobs/{job}").json()
        assert state["state"] == ("failed" if attempt == 3 else "running")
    assert "reset" in state["error"]


def test_the_server_restarts_between_lease_and_result(tmp_path, clock):
    cfg = ServerConfig(root=tmp_path / "s", bundles_dir=tmp_path / "b")
    first = create_app(cfg, clock)
    studio, node = _pair(first, "studio"), _pair(first, "node")
    a = _register(node)
    job = _job(studio)
    task = _lease(node, a).json()["task_id"]
    clock.now += 120
    second = create_app(cfg, clock)
    studio2 = TestClient(second, headers=studio.headers)
    node2 = TestClient(second, headers=node.headers)
    assert studio2.get(f"{B}/jobs/{job}").status_code == 200
    body = {"agent_id": a, "outputs": _fused(node2)}
    assert node2.post(f"{B}/tasks/{task}/complete", json=body).status_code == 200
    assert _stage(studio2, job)["state"] == "done"


@pytest.fixture
def no_wait(monkeypatch):
    monkeypatch.setattr(runner, "RETRY_DELAYS", (0, 0, 0), raising=False)


def _flaky(client, match, times, when="request"):
    """The first `times` requests that `match` die on the wire, before or after the server."""
    left = [times]

    def hook(obj):
        request = obj if when == "request" else obj.request
        if left[0] and match(request):
            left[0] -= 1
            raise (httpx.ConnectError if when == "request" else httpx.ReadError)("dropped")

    client.event_hooks = {when: [hook]}
    return left


@pytest.mark.parametrize(
    ("what", "when"),
    [
        (("GET", "/blobs/"), "request"),
        (("PUT", "/blobs/"), "request"),
        (("POST", "/complete"), "request"),
        (("POST", "/complete"), "response"),
    ],
)
def test_the_agent_rides_out_a_dropped_connection(app, studio, tmp_path, no_wait, what, when):
    node = _pair(app, "node")
    job = _job(studio)
    agent = Agent(node, cache_dir=tmp_path / "a")
    agent.register()
    method, part = what
    left = _flaky(node, lambda r: r.method == method and part in r.url.path, 2, when)
    assert agent.run_once()
    assert left[0] == 0
    assert _stage(studio, job)["state"] == "done"


def test_an_outage_longer_than_the_retries_requeues_instead_of_failing(
    app, studio, tmp_path, no_wait
):
    node = _pair(app, "node")
    job = _job(studio)
    agent = Agent(node, cache_dir=tmp_path / "a")
    agent.register()
    _flaky(node, lambda r: r.method == "GET" and "/blobs/" in r.url.path, 4)
    assert agent.run_once()
    state = studio.get(f"{B}/jobs/{job}").json()
    assert state["state"] == "running" and state["stages"][0]["state"] == "queued"


def test_a_stage_that_raises_still_fails_the_job(app, studio, tmp_path, monkeypatch):
    def boom(inputs, params, workdir):
        raise ValueError("no surface")

    monkeypatch.setitem(STAGES, "mesh/tsdf", dataclasses.replace(STAGES["mesh/tsdf"], fn=boom))
    node = _pair(app, "node")
    job = _job(studio)
    assert Agent(node, cache_dir=tmp_path / "a", in_process=True).run_once()
    state = studio.get(f"{B}/jobs/{job}").json()
    assert state["state"] == "failed" and "no surface" in state["error"]


# A8: roles


def test_a_node_token_cannot_touch_jobs_nodes_or_shares(app, studio):
    node = _pair(app, "node")
    _register(node)
    job = _job(studio)
    body = scene.upload_scene(studio)
    node_id = studio.get(f"{B}/nodes").json()["nodes"][0]["id"]
    refused = [
        node.post(f"{B}/jobs", json=body),
        node.get(f"{B}/jobs/{job}"),
        node.post(f"{B}/jobs/{job}/cancel"),
        node.get(f"{B}/nodes"),
        node.post(f"{B}/nodes/{node_id}/pause"),
        node.post(f"{B}/nodes/{node_id}/resume"),
        node.delete(f"{B}/nodes/{node_id}"),
        node.post(f"{B}/shares", json={"bundle": "0" * 64}),
        node.get(f"{B}/shares"),
        node.delete(f"{B}/shares/{'0' * 32}"),
    ]
    assert [r.status_code for r in refused] == [403] * len(refused)


def test_a_studio_token_cannot_act_as_a_node(studio):
    who = {"agent_id": "agt-x"}
    refused = [
        studio.post(f"{B}/agents/register", json={"name": "s", "stages": []}),
        studio.post(f"{B}/tasks/lease", json=who),
        studio.post(f"{B}/tasks/tsk-x/heartbeat", json=who),
        studio.post(f"{B}/tasks/tsk-x/complete", json=who | {"outputs": {}}),
        studio.post(f"{B}/tasks/tsk-x/fail", json=who | {"error": "x"}),
    ]
    assert [r.status_code for r in refused] == [403] * len(refused)


def test_a_node_cannot_act_on_anothers_task_or_agent(app, studio):
    node, other = _pair(app, "node", "x3"), _pair(app, "node", "dgx")
    a, b = _register(node), _register(other, "dgx")
    job = _job(studio)
    task = _lease(node, a).json()["task_id"]
    for agent_id in (a, b):  # the holder's agent, or its own on a task it never held
        who = {"agent_id": agent_id}
        assert other.post(f"{B}/tasks/{task}/heartbeat", json=who).status_code == 403
        done = who | {"outputs": {}}
        assert other.post(f"{B}/tasks/{task}/complete", json=done).status_code == 403
        failed = who | {"error": "poisoned"}
        assert other.post(f"{B}/tasks/{task}/fail", json=failed).status_code == 403
    assert other.post(f"{B}/tasks/lease", json={"agent_id": a}).status_code == 403
    assert studio.get(f"{B}/jobs/{job}").json()["state"] == "running"


def test_agent_id_is_required(app, studio):
    node = _pair(app, "node")
    a = _register(node)
    _job(studio)
    task = _lease(node, a).json()["task_id"]
    assert node.post(f"{B}/tasks/{task}/heartbeat").status_code == 422
    assert node.post(f"{B}/tasks/{task}/complete", json={"outputs": {}}).status_code == 422
    assert node.post(f"{B}/tasks/{task}/fail", json={"error": "x"}).status_code == 422


def test_a_node_reads_only_the_inputs_of_the_task_it_holds(app, studio):
    node, other = _pair(app, "node", "x3"), _pair(app, "node", "dgx")
    a, _ = _register(node), _register(other, "dgx")
    _job(studio)
    secret = scene.put(studio, b"another project's product")
    assert (
        node.put(f"{B}/blobs/{hashlib.sha256(b'x').hexdigest()}", content=b"x").status_code == 403
    )
    task = _lease(node, a).json()
    mine = next(iter(task["inputs"].values()))
    assert node.head(f"{B}/blobs/{mine}").status_code == 200
    assert node.get(f"{B}/blobs/{mine}").status_code == 200
    assert (
        node.put(f"{B}/blobs/{hashlib.sha256(b'x').hexdigest()}", content=b"x").status_code == 201
    )
    for client, sha in ((node, secret), (other, mine)):
        assert client.get(f"{B}/blobs/{sha}").status_code == 403
        assert client.head(f"{B}/blobs/{sha}").status_code == 403


def test_the_role_is_the_codes_not_the_clients_to_choose(app):
    c = TestClient(app, base_url="http://testserver")
    code = c.post(f"{B}/pairing/start").json()["code"]
    got = c.post(f"{B}/pair", json={"code": code, "role": "studio"}).json()
    assert got["role"] == "node" and got["protocol"] == 2
    assert c.post(f"{B}/pairing/start", json={"role": "admin"}).status_code == 422


def test_a_token_from_before_roles_keeps_working_as_studio_and_as_node(app, tmp_path):
    old = _legacy(app)
    job = _job(old)
    agent = Agent(old, cache_dir=tmp_path / "a")
    while agent.run_once():
        pass
    assert old.get(f"{B}/jobs/{job}").json()["state"] == "done"
    assert old.get(f"{B}/nodes").json()["nodes"][0]["role"] is None


# A8 (ii) and A10: versions of the protocol, the program and the database


def test_health_names_the_version_and_the_protocol(app):
    health = TestClient(app).get(f"{B}/health").json()
    assert health["version"] == recon.__version__ and health["protocol"] == 2


@pytest.mark.parametrize(("protocol", "word"), [(None, "older"), (3, "newer")])
def test_the_agent_says_plainly_when_the_server_does_not_fit(
    tmp_path, caplog, monkeypatch, protocol, word
):
    asked = []

    def answer(request):
        asked.append(request.url.path)
        return httpx.Response(200, json={"ok": True} | ({"protocol": protocol} if protocol else {}))

    client = httpx.Client(transport=httpx.MockTransport(answer), base_url="http://s")
    monkeypatch.setattr(runner.time, "sleep", lambda s: None)
    clock = iter(range(100))
    monkeypatch.setattr(runner.time, "monotonic", lambda: next(clock))
    with caplog.at_level(logging.WARNING, logger="recon.agent"):
        Agent(client, cache_dir=tmp_path / "a").loop(max_idle_s=3)
    said = [r.getMessage() for r in caplog.records]
    assert len(said) == 1 and word in said[0]
    assert set(asked) == {f"{B}/health"}


def test_the_version_is_the_installed_packages(monkeypatch):
    monkeypatch.setattr(importlib.metadata, "version", lambda name: "9.8.7")
    try:
        assert importlib.reload(recon).__version__ == "9.8.7"
    finally:
        monkeypatch.undo()
        importlib.reload(recon)


def test_a_database_from_a_newer_server_is_refused_plainly(tmp_path, capsys):
    from recon.server.__main__ import main

    cfg = ServerConfig(root=tmp_path / "s")
    create_app(cfg)
    db = sqlite3.connect(cfg.root / "server.sqlite")
    with db:
        db.execute("UPDATE meta SET value='99' WHERE key='schema'")
    with pytest.raises(RuntimeError, match="newer"):
        create_app(cfg)
    assert main(["cache", "--clear", "--dir", str(cfg.root)]) == 1
    assert "newer" in capsys.readouterr().err


def test_a_database_from_before_the_schema_number_is_migrated(tmp_path):
    cfg = ServerConfig(root=tmp_path / "s")
    cfg.root.mkdir()
    db = sqlite3.connect(cfg.root / "server.sqlite")
    with db:
        db.execute("CREATE TABLE tokens (token_sha256 TEXT PRIMARY KEY, client_name TEXT,"
                   " created_at REAL)")  # fmt: skip
        db.execute("INSERT INTO tokens VALUES (?, 'old', 1.0)", ("0" * 64,))
    create_app(cfg)
    stored = db.execute("SELECT value FROM meta WHERE key='schema'").fetchone()[0]
    assert stored == str(SCHEMA_VERSION)
    assert db.execute("SELECT role FROM tokens").fetchone()[0] == "studio"


# A second set of working copies, developed for colour: `look_images`


def _run_job(studio, node, agent_id, body):
    """Run a job by hand; returns the inputs of every task that was leased, by stage. A task's
    outputs follow from its inputs, as a real stage's do."""
    job = studio.post(f"{B}/jobs", json=body).json()["job_id"]
    made = {
        "mesh/tsdf": ("mesh_ply", "mesh_glb"),
        "mesh/textured": ("texture_stats",),
        "sfm/colmap": ("sfm_tar", "sfm_stats", "sfm_cameras"),
        "splat/brush": ("splat_ply",),
        "datasheet/full": ("datasheet",),
    }
    seen = {}
    while (r := _lease(node, agent_id)).status_code == 200:
        task = r.json()
        seen[task["stage"]] = task["inputs"]
        fed = repr(sorted(task["inputs"].items()))
        outputs = {n: scene.put(node, f"{n}:{fed}".encode()) for n in made[task["stage"]]}
        body = {"agent_id": agent_id, "outputs": outputs}
        assert node.post(f"{B}/tasks/{task['task_id']}/complete", json=body).status_code == 200
    assert studio.get(f"{B}/jobs/{job}").json()["state"] == "done"
    return seen


def test_look_images_reach_the_colour_stages_and_leave_the_fusion_cached(app, studio):
    node = _pair(app, "node")
    every = ["mesh/tsdf", "mesh/textured", "sfm/colmap", "splat/brush", "datasheet/full"]
    agent_id = node.post(
        f"{B}/agents/register",
        json={"name": "all", "stages": every, "backends": ["cpu", "mps"],
              "versions": _versions(every)},
    ).json()["agent_id"]  # fmt: skip
    body = scene.upload_scene(studio)
    body["params"] = {"products": ["mesh_textured", "splat"]}
    entry = body["inputs"]["depth"][0]
    pid, run = entry["photo_id"], entry.get("run_id")
    uid = f"{run}/{pid}" if run else pid

    def with_look(colour):
        photo = {k: entry[k] for k in ("photo_id", "run_id") if k in entry}
        image = scene.put(studio, b"matching")
        look = scene.put(studio, colour)
        inputs = body["inputs"] | {
            "working_images": [photo | {"sha256": image}],
            "look_images": [photo | {"sha256": look}],
        }
        return body | {"inputs": inputs}, look

    first, warm = with_look(b"warm")
    seen = _run_job(studio, node, agent_id, first)
    assert seen["mesh/textured"][f"look/{uid}"] == warm
    assert f"look/{uid}" not in seen["mesh/tsdf"]
    # The splat reads the look from the model's tar, so sfm/colmap is what takes it.
    assert seen["sfm/colmap"][f"look/{uid}"] == warm

    second, cold = with_look(b"cold")
    again = _run_job(studio, node, agent_id, second)
    assert "mesh/tsdf" not in again  # a cache hit: the fusion does not read the look
    assert again["mesh/textured"][f"look/{uid}"] == cold
    assert again["sfm/colmap"][f"look/{uid}"] == cold
    assert again["splat/brush"]["sfm_tar"] != seen["splat/brush"]["sfm_tar"]

    same = _run_job(studio, node, agent_id, second)
    assert set(same) == {"datasheet/full"}


def test_pairing_with_an_older_server_stops_before_the_old_pairing_is_retired(
    tmp_path, monkeypatch
):
    from recon.agent import __main__ as cli
    from recon.agent import settings

    posted = []

    def answer(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            posted.append(request.url)
        return httpx.Response(200, json={"ok": True})

    old = httpx.Client(transport=httpx.MockTransport(answer))
    monkeypatch.setattr(cli, "server_client", lambda *a, **kw: old)
    monkeypatch.setenv("RECCE_AGENT_CONFIG", str(tmp_path / "agent.toml"))
    with pytest.raises(SystemExit, match="older"):
        cli.pair("http://s", "123456", settings.Settings(server="http://s", token="t"))  # noqa: S106
    assert posted == []
