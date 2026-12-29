"""The findings of the version 1 release review, one test or more for each."""

import asyncio
import dataclasses
import io
import json
import stat
import threading
import time
from collections import namedtuple

import httpx
import pytest
import scene
from fastapi.testclient import TestClient
from PIL import Image
from test_members import ADDRESS, NAMES, B, _client, _join, _pair, _post_job, _sha

from recon import limits
from recon.agent import __main__ as agent_cli
from recon.agent import settings
from recon.server import ServerConfig, create_app
from recon.server import __main__ as server_main
from recon.server.coordinator import OWNER, Coordinator
from recon.share import build_bundle
from recon.stages import STAGES, memory

EVERY = {
    **NAMES,
    "sfm/colmap": ("sfm_tar", "sfm_stats", "sfm_cameras"),
    "mesh/openmvs": ("mesh_dense_glb",),
    "splat/brush": ("splat_ply",),
}


@pytest.fixture
def tls(tmp_path):
    from recon.service.tls import load_or_create

    return load_or_create(tmp_path / "tls", ["render.example.net"])


@pytest.fixture
def app(tmp_path, clock, tls):
    cfg = ServerConfig(
        root=tmp_path / "s",
        bundles_dir=tmp_path / "b",
        tls_cert=tls.cert_path,
        tls_key=tls.key_path,
    )
    return create_app(cfg, clock)


@pytest.fixture
def owner(app):
    return _pair(app, "studio")


class Worker:
    """A node that offers every stage, with a given memory."""

    def __init__(self, app, name="x3", memory_gb=None, drops=True, client=None, stages=EVERY):
        self.client = client or _pair(app, "node")
        body = {
            "name": name,
            "stages": list(stages),
            "backends": ["cpu", "cuda", "mps", "vulkan", "metal"],
            "versions": {s: STAGES[s].version for s in stages},
            "memory_gb": memory_gb,
            "machine": {"drops_members_files": True} if drops else {},
        }
        r = self.client.post(f"{B}/agents/register", json=body)
        self.agent = r.json()["agent_id"]

    def lease(self):
        r = self.client.post(f"{B}/tasks/lease", json={"agent_id": self.agent})
        assert r.status_code in (200, 204), r.text
        return None if r.status_code == 204 else r.json()

    def outputs(self, task):
        seed = json.dumps(task["inputs"], sort_keys=True)
        return {n: scene.put(self.client, f"{n}:{seed}".encode()) for n in EVERY[task["stage"]]}

    def complete(self, task, outputs=None):
        body = {"agent_id": self.agent, "outputs": outputs or self.outputs(task)}
        return self.client.post(f"{B}/tasks/{task['task_id']}/complete", json=body)

    def fail(self, task, error="ValueError: no GPU today"):
        body = {"agent_id": self.agent, "error": error}
        return self.client.post(f"{B}/tasks/{task['task_id']}/fail", json=body)

    def run(self, failing=()):
        ran = []
        while task := self.lease():
            if task["stage"] in failing:
                assert self.fail(task).status_code == 200
            else:
                assert self.complete(task).status_code == 200
            ran.append(task["stage"])
        return ran


def _job(client, params=None, n=4):
    body = scene.upload_scene(client, n=n)
    if params:
        body["params"] = params
    return client.post(f"{B}/jobs", json=body)


def _state(client, job):
    r = client.get(f"{B}/jobs/{job}")
    assert r.status_code == 200, r.text
    return r.json()


def _stage(state, name):
    return next(s for s in state["stages"] if s["stage"] == name)


Usage = namedtuple("Usage", "total used free")


def _disk(monkeypatch, free):
    import shutil

    monkeypatch.setattr(shutil, "disk_usage", lambda path: Usage(free * 2, free, free))


def _put(client, data):
    return client.put(f"{B}/blobs/{scene.sha(data)}", content=data)


# M1a: the disk and a member's share of it


def test_a_disk_at_its_reserve_takes_no_upload_no_share_and_no_output(app, owner, monkeypatch):
    node = Worker(app)
    bundle = scene.put(owner, build_bundle(b"glTF", {}))
    assert _job(owner).status_code == 200
    task = node.lease()
    _disk(monkeypatch, limits.FREE_RESERVE_BYTES)
    for refused in (
        _put(owner, b"more"),
        _put(node.client, b"an output"),
        owner.post(f"{B}/shares", json={"bundle": bundle}),
    ):
        assert refused.status_code == 507, refused.text
        assert "disk" in refused.json()["detail"]
    assert task["stage"] == "mesh/tsdf"
    assert owner.get(f"{B}/health").status_code == 200
    assert not app.state.store.has(scene.sha(b"more"))


def test_a_member_is_held_to_its_stored_bytes(app, owner):
    alice = _join(app, owner, "alice")
    r = owner.patch(f"{B}/members/{alice.id}", json={"max_stored_gb": 2000 / 1024**3})
    assert r.status_code == 200, r.text
    assert _put(alice, b"a" * 1500).status_code == 201
    assert _put(alice, b"a" * 1500).status_code == 201  # held already: nothing new is stored
    refused = _put(alice, b"b" * 1000)
    assert refused.status_code == 507 and "stored" in refused.json()["detail"]
    assert not app.state.store.has(scene.sha(b"b" * 1000))
    mine = next(m for m in owner.get(f"{B}/members").json() if m["member_id"] == alice.id)
    assert mine["stored_bytes"] == 1500
    assert _put(owner, b"b" * 5000).status_code == 201


def test_a_members_shares_count_as_stored(app, owner):
    alice = _join(app, owner, "alice")
    bundle = scene.put(alice, build_bundle(b"glTF" * 1000, {}))
    assert alice.post(f"{B}/shares", json={"bundle": bundle}).status_code == 200
    stored = owner.get(f"{B}/members").json()[1]["stored_bytes"]
    assert stored > 4000
    owner.patch(f"{B}/members/{alice.id}", json={"max_stored_gb": stored / 1024**3})
    r = alice.post(f"{B}/shares", json={"bundle": bundle})
    assert r.status_code == 507, r.text


def test_a_member_is_held_to_its_unfinished_jobs(app, owner):
    alice = _join(app, owner, "alice")
    listed = owner.get(f"{B}/members").json()[1]
    assert listed["limits"] == {"max_stored_gb": 100, "max_open_jobs": 20}
    assert owner.get(f"{B}/members").json()[0]["limits"] == {
        "max_stored_gb": None,
        "max_open_jobs": None,
    }
    r = owner.put(f"{B}/settings/limits", json={"max_stored_gb": 50, "max_open_jobs": 1})
    assert r.status_code == 200, r.text
    assert owner.get(f"{B}/settings/limits").json() == {"max_stored_gb": 50, "max_open_jobs": 1}
    assert _job(alice).status_code == 200
    refused = _job(alice, n=5)
    assert refused.status_code == 429 and "unfinished" in refused.json()["detail"]
    owner.patch(f"{B}/members/{alice.id}", json={"max_open_jobs": 2})
    assert _job(alice, n=5).status_code == 200
    assert _job(owner).status_code == 200 and _job(owner, n=5).status_code == 200
    assert alice.put(f"{B}/settings/limits", json={}).status_code == 403


# M1b: the queue's cost


def test_a_job_aimed_at_no_node_of_the_server_is_refused(app, owner):
    Worker(app)
    r = _job(owner, {"targets": {"mesh/tsdf": ["nobody"]}})
    assert r.status_code == 409 and "nobody" in r.json()["detail"]
    assert _job(owner, {"targets": {"mesh/tsdf": ["nobody", "x3"]}}).status_code == 200


def test_the_lease_and_the_reads_do_not_slow_with_the_queue(app, owner):
    coord = app.state.coordinator
    node = Worker(app)
    spec = {
        "kind": "full_pass",
        "recipe": "e2e-1",
        "counts": {"photos": 1000, "depth_maps": 1000},
        "targets": {"mesh/tsdf": ["absent"]},
        "looks": {f"look/{i:06d}.png": "0" * 64 for i in range(1000)},
    }
    for i in range(5000):
        job = coord.create_job(spec, {"depth/000001.png": f"{i:064x}"}, {})
    for said, bound, ask in (
        ("lease", 0.5, node.lease),
        ("job", 0.5, lambda: owner.get(f"{B}/jobs/{job}")),
        ("nodes", 2.0, lambda: owner.get(f"{B}/nodes")),
    ):
        began = time.monotonic()
        ask()
        took = time.monotonic() - began
        assert took < bound, f"{said} took {took:.2f} s with 5000 tasks queued"


# M1c: a slow coordinator does not freeze the server


@pytest.mark.parametrize("slow", ["granted", "holds_a_task", "accept_upload"])
def test_a_slow_coordinator_call_in_an_upload_does_not_stall_other_requests(
    app, owner, monkeypatch, slow
):
    client = _pair(app, "node") if slow == "holds_a_task" else owner
    if slow == "holds_a_task":
        Worker(app, client=client)
    coord = app.state.coordinator
    real = getattr(coord, slow)
    entered = threading.Event()

    def stuck(*args):
        entered.set()
        time.sleep(1.5)
        return real(*args)

    monkeypatch.setattr(coord, slow, stuck)

    with TestClient(app) as shared:

        def upload():
            shared.put(f"{B}/blobs/{scene.sha(b'x')}", content=b"x", headers=client.headers)

        t = threading.Thread(target=upload)
        t.start()
        assert entered.wait(5)
        began = time.monotonic()
        assert shared.get(f"{B}/health").status_code == 200
        took = time.monotonic() - began
        t.join()
    assert took < 1.0, f"health waited {took:.2f} s for another request's {slow}"


# M2: logins from before TLS and before roles


def _plain_server(root):
    return create_app(ServerConfig(root=root))


def test_enabling_tls_retires_every_login_and_gives_an_owner_code(tmp_path, capsys):
    root = tmp_path / "data"
    app = _plain_server(root)
    owner, node = _pair(app, "studio"), _pair(app, "node")
    assert owner.get(f"{B}/jobs").status_code == 200
    assert server_main.main(["tls", "--enable", "--dir", str(root)]) == 0
    said = capsys.readouterr().out
    assert "retired 2" in said and "pairing code" in said
    code = said.split("pairing code ")[1].split()[0]
    app = _plain_server(root)
    for old in (owner, node):
        assert _client(app, old.headers["Authorization"][7:]).get(f"{B}/jobs").status_code == 401
    got = _client(app).post(f"{B}/pair", json={"code": code, "client_name": "studio"})
    assert got.status_code == 200 and got.json()["role"] == "studio"
    assert _client(app, got.json()["token"]).get(f"{B}/members").status_code == 200
    assert _client(app).post(f"{B}/pair", json={"code": code}).status_code == 403


def _serve(monkeypatch, root, *flags):
    """`recon server` up to where it would listen."""
    monkeypatch.setattr(server_main.uvicorn, "run", lambda app, **kw: None)
    assert server_main.main(["--dir", str(root), *flags]) == 0


def _enable(root):
    assert server_main.main(["tls", "--enable", "--dir", str(root)]) == 0


def _logged_in(root):
    """A Studio and a node paired with the server of `root`; their tokens' status now."""
    app = _plain_server(root)
    tokens = [_pair(app, role).headers["Authorization"][7:] for role in ("studio", "node")]

    def status():
        app = _plain_server(root)
        return [app.state.coordinator.token(_sha(t)) is not None for t in tokens]

    return status


@pytest.mark.parametrize("change", ["start", "enable"])
def test_from_http_to_https_with_a_certificate_there_every_login_ends(
    tmp_path, monkeypatch, capsys, change
):
    root = tmp_path / "data"
    _serve(monkeypatch, root)  # makes the certificate
    _serve(monkeypatch, root, "--no-tls")
    alive = _logged_in(root)
    capsys.readouterr()
    if change == "start":
        _serve(monkeypatch, root)
    else:
        _enable(root)
    said = capsys.readouterr().out
    assert alive() == [False, False]
    assert "retired 2" in said and said.count("pairing code ") == 1
    code = said.split("pairing code ")[1].split()[0]
    assert _plain_server(root).state.coordinator.spend_stored_code(code) == "studio"


def test_from_http_to_https_making_the_certificate_every_login_ends_once(
    tmp_path, monkeypatch, capsys
):
    root = tmp_path / "data"
    _serve(monkeypatch, root, "--no-tls")
    alive = _logged_in(root)
    _enable(root)
    assert alive() == [False, False]
    in_between = _logged_in(root)  # paired with the server still up on plain HTTP
    capsys.readouterr()
    _serve(monkeypatch, root)
    said = capsys.readouterr().out
    assert in_between() == [False, False]
    assert said.count("pairing code ") == 1
    after = _logged_in(root)
    _serve(monkeypatch, root)
    assert after() == [True, True]


def test_a_start_that_stays_https_retires_nothing(tmp_path, monkeypatch, capsys):
    root = tmp_path / "data"
    _serve(monkeypatch, root)
    alive = _logged_in(root)
    capsys.readouterr()
    _serve(monkeypatch, root)
    _enable(root)
    _serve(monkeypatch, root)
    said = capsys.readouterr().out
    assert alive() == [True, True]
    assert "retired" not in said and "pairing code" not in said


def test_a_folder_with_a_certificate_and_no_record_is_taken_to_serve_https(tmp_path, monkeypatch):
    """A server from before the record, already on TLS: an update ends nobody's login."""
    root = tmp_path / "data"
    root.mkdir()
    server_main._identity(root, "127.0.0.1")
    alive = _logged_in(root)
    _serve(monkeypatch, root)
    assert alive() == [True, True]


def test_a_token_without_a_role_is_given_one_at_the_next_start(tmp_path):
    root = tmp_path / "data"
    app = _plain_server(root)
    coord = app.state.coordinator
    coord.add_token(_sha("a-node"), "old-node")
    coord.register_agent("x3", ["cpu"], None, ["mesh/tsdf"], token_sha256=_sha("a-node"))
    coord.add_token(_sha("a-studio"), "old-studio")
    app = _plain_server(root)
    node, studio = _client(app, "a-node"), _client(app, "a-studio")
    assert node.get(f"{B}/jobs").status_code == 403
    assert studio.get(f"{B}/members").status_code == 200
    register = {"name": "s", "stages": ["mesh/tsdf"]}
    assert studio.post(f"{B}/agents/register", json=register).status_code == 403
    assert studio.post(f"{B}/tasks/lease", json={"agent_id": "agt-x"}).status_code == 403
    assert node.post(f"{B}/agents/register", json=register).status_code == 200


def test_a_members_task_is_leased_to_a_node_token_only(app, owner):
    alice = _join(app, owner, "alice")
    app.state.coordinator.add_token(_sha("no-role"), "old")
    old = Worker(app, client=_client(app, "no-role"))
    assert _job(alice).status_code == 200
    assert old.lease() is None
    assert Worker(app, name="new").lease()["stage"] == "mesh/tsdf"


# M3: DNS rebinding and cross-origin requests against the loopback routes


@pytest.mark.parametrize(
    "host", ["evil.example:8711", "127.0.0.1.evil.example", "localhost.evil.example:8711", ""]
)
def test_an_owner_route_refuses_another_host(app, host):
    c = TestClient(app, base_url="http://127.0.0.1:8711", client=("127.0.0.1", 5000))
    for method, path in (("POST", "pairing/start"), ("GET", "local/logins")):
        r = c.request(method, f"{B}/{path}", headers={"Host": host})
        assert r.status_code == 403, (path, r.text)


@pytest.mark.parametrize("host", ["127.0.0.1:8711", "localhost:8711", "[::1]:8711", "localhost"])
def test_an_owner_route_takes_the_loopback_names(app, host):
    c = TestClient(app, base_url="http://127.0.0.1:8711", client=("127.0.0.1", 5000))
    ours = {"X-Recce-Owner": (app.state.config.root / "owner.key").read_text()}
    assert c.post(f"{B}/pairing/start", headers={"Host": host} | ours).status_code == 200


def test_the_test_clients_host_is_no_name_for_a_real_caller(app):
    c = TestClient(app, base_url="http://testserver", client=("127.0.0.1", 5000))
    assert c.post(f"{B}/pairing/start").status_code == 403


@pytest.mark.parametrize("origin", ["http://evil.example", "null", "http://127.0.0.1:8711"])
def test_an_owner_route_refuses_a_browsers_origin(app, origin):
    c = TestClient(app, base_url="http://127.0.0.1:8711", client=("127.0.0.1", 5000))
    r = c.post(f"{B}/pairing/start", headers={"Origin": origin})
    assert r.status_code == 403
    assert app.state.pairing["code"] is None


# m1 to m5


def test_a_nodes_code_does_not_end_a_members_studio_login(app, owner):
    alice = _join(app, owner, "alice")
    code = _client(app).post(f"{B}/pairing/start", json={"role": "node"}).json()["code"]
    token = alice.headers["Authorization"][7:]
    r = _client(app).post(f"{B}/pair", json={"code": code, "replaces": token})
    assert r.status_code == 200
    assert alice.get(f"{B}/members/me").status_code == 200


def test_a_node_cannot_hand_a_member_a_blob_it_did_not_send(app, owner):
    secret = scene.put(owner, b"the owner's photograph")
    alice = _join(app, owner, "alice")
    node = Worker(app)
    assert _job(alice).status_code == 200
    task = node.lease()
    outputs = node.outputs(task) | {"mesh_glb": secret}
    r = node.complete(task, outputs)
    assert r.status_code == 400 and "not uploaded" in r.json()["detail"]
    assert alice.get(f"{B}/blobs/{secret}").status_code == 404
    assert node.complete(task).status_code == 200


def test_a_finished_task_tells_nothing_about_other_blobs(app, owner):
    held = scene.put(owner, b"the server holds this")
    node = Worker(app)
    assert _job(owner).status_code == 200
    task = node.lease()
    outputs = node.outputs(task)
    assert node.complete(task, outputs).status_code == 200
    assert node.complete(task, outputs).status_code == 200  # the first answer was lost
    for sha in (held, scene.sha(b"the server does not hold this")):
        r = node.complete(task, {"mesh_glb": sha, "mesh_ply": sha})
        assert r.status_code == 409, r.text
        assert sha not in r.text


def test_an_invitation_for_a_member_replaces_its_logins_and_keeps_its_data(app, owner):
    alice = _join(app, owner, "alice")
    job = _post_job(alice)
    r = owner.post(f"{B}/invitations", json={"member_id": alice.id, "address": ADDRESS})
    assert r.status_code == 200, r.text
    assert alice.get(f"{B}/members/me").status_code == 200  # until it is used
    code = r.json()["line"].rsplit(":", 2)[1]
    got = _client(app).post(f"{B}/invitations/redeem", json={"code": code}).json()
    assert got["member_id"] == alice.id
    assert alice.get(f"{B}/members/me").status_code == 401
    again = _client(app, got["token"])
    assert again.get(f"{B}/members/me").json()["name"] == "alice"
    assert again.get(f"{B}/jobs/{job}").status_code == 200
    assert len(owner.get(f"{B}/members").json()) == 2


def test_only_a_member_can_be_invited_again(app, owner):
    for member_id in (OWNER, "mbr-nobody"):
        r = owner.post(f"{B}/invitations", json={"member_id": member_id, "address": ADDRESS})
        assert r.status_code == 404, r.text
    assert owner.post(f"{B}/invitations", json={"address": ADDRESS}).status_code == 422


def test_a_members_task_waits_for_a_node_that_drops_members_files(app, owner):
    alice = _join(app, owner, "alice")
    older = Worker(app, drops=False)
    job = _job(alice).json()["job_id"]
    assert older.lease() is None
    said = _stage(_state(alice, job), "mesh/tsdf")
    assert said["reason"] == (
        "waiting: the nodes here must be updated before they take members' work"
    )
    card = owner.get(f"{B}/nodes").json()
    assert "takes no member's work" in card["nodes"][0]["warning"]
    assert card["queue"][0]["can_run"] == []
    mine = _job(owner).json()["job_id"]
    assert older.lease()["stage"] == "mesh/tsdf"
    assert _state(owner, mine)["state"] == "running"
    assert Worker(app, name="new").lease()["stage"] == "mesh/tsdf"


# p1: a failed extra


DENSE = ["mesh_textured", "mesh_dense", "splat"]


def test_a_failed_extra_leaves_the_job_done_with_a_warning(app, owner):
    node = Worker(app)
    params = {"products": DENSE, "extras": ["splat/brush", "mesh/openmvs"]}
    job = _job(owner, params).json()["job_id"]
    node.run(failing={"splat/brush"})
    state = _state(owner, job)
    assert state["state"] == "done" and state["progress"] == 1.0, state
    assert _stage(state, "splat/brush")["state"] == "failed"
    assert "no GPU today" in _stage(state, "splat/brush")["error"]
    assert any("splat/brush" in w and "no GPU today" in w for w in state["warnings"])
    assert {"mesh", "mesh_dense_glb", "datasheet"} <= set(state["outputs"])
    assert "splat_ply" not in state["outputs"]


def test_every_extra_may_fail(app, owner):
    node = Worker(app)
    params = {"products": DENSE, "extras": ["splat/brush", "mesh/openmvs"]}
    job = _job(owner, params).json()["job_id"]
    node.run(failing={"splat/brush", "mesh/openmvs"})
    state = _state(owner, job)
    assert state["state"] == "done" and "datasheet" in state["outputs"], state


def test_a_camera_model_needed_by_extras_only_is_an_extra(app, owner):
    node = Worker(app)
    params = {"products": ["mesh_textured", "splat"], "extras": ["splat/brush"]}
    job = _job(owner, params).json()["job_id"]
    node.run(failing={"sfm/colmap"})
    state = _state(owner, job)
    assert state["state"] == "done", state
    assert _stage(state, "sfm/colmap")["state"] == "failed"
    assert _stage(state, "splat/brush")["state"] == "failed"
    assert "datasheet" in state["outputs"]


@pytest.mark.parametrize("failing", ["datasheet/full"])
def test_a_failed_required_stage_still_fails_the_job(app, owner, failing):
    node = Worker(app)
    job = _job(owner, {"products": DENSE, "extras": ["splat/brush"]}).json()["job_id"]
    node.run(failing={failing})
    state = _state(owner, job)
    assert state["state"] == "failed" and "no GPU today" in state["error"], state


def test_a_jobs_only_product_is_never_an_extra_and_may_fail(app, owner):
    node = Worker(app)
    body = scene.upload_scene(owner)
    body["params"] = {"products": ["splat"], "extras": ["splat/brush"]}
    r = owner.post(f"{B}/jobs", json=body)
    assert r.status_code == 200, r.text
    assert any("only product" in w for w in r.json()["warnings"])
    node.run(failing={"splat/brush"})
    assert _state(owner, r.json()["job_id"])["state"] == "done"


@pytest.mark.parametrize("extras", ["splat/brush", ["splat"], ["mesh/tsdf"], [1]])
def test_extras_name_dense_stages(app, owner, extras):
    Worker(app)
    r = _job(owner, {"products": DENSE, "extras": extras})
    assert r.status_code == 422 and "extras" in r.json()["detail"], r.text


# p2 and p3


def test_a_failed_product_leaves_the_task_still_leased(app, owner):
    first, second = Worker(app, name="a"), Worker(app, name="b")
    job = _job(owner, {"products": DENSE}).json()["job_id"]
    for _ in range(3):
        assert first.complete(first.lease()).status_code == 200
    one, other = first.lease(), second.lease()
    assert {one["stage"], other["stage"]} == {"mesh/openmvs", "splat/brush"}
    # An input's fault: it would fail on the other node too, so the job ends at once.
    assert first.fail(one, "ValueError: the model is empty").status_code == 200
    assert _state(owner, job)["state"] == "running"
    beat = second.client.post(
        f"{B}/tasks/{other['task_id']}/heartbeat", json={"agent_id": second.agent}
    )
    assert beat.status_code == 200, beat.text
    assert second.complete(other).status_code == 200


def _hungry_splat(monkeypatch):
    """The splat needs more than any node here has."""
    stage = dataclasses.replace(STAGES["splat/brush"], memory=lambda *a: 100.0)
    monkeypatch.setitem(STAGES, "splat/brush", stage)


def test_an_extra_no_node_has_the_memory_for_is_skipped(app, owner, monkeypatch):
    _hungry_splat(monkeypatch)
    node = Worker(app, memory_gb=8)
    params = {"products": DENSE, "extras": ["splat/brush"]}
    job = _job(owner, params).json()["job_id"]
    node.run()
    state = _state(owner, job)
    assert state["state"] == "done", state
    assert "needs 100 GB" in _stage(state, "splat/brush")["error"]
    assert any("splat/brush" in w for w in state["warnings"])


def test_a_required_stage_no_node_has_the_memory_for_says_blocked(app, owner, monkeypatch):
    _hungry_splat(monkeypatch)
    node = Worker(app, memory_gb=8)
    job = _job(owner, {"products": DENSE}).json()["job_id"]
    node.run()
    state = _state(owner, job)
    assert state["state"] == "running" and state["blocked"] is True, state
    assert "GB" in state["blocked_reason"]
    assert _stage(state, "splat/brush")["blocked"] is True


def test_a_job_that_only_waits_is_not_blocked(app, owner):
    Worker(app)
    job = _job(owner).json()["job_id"]
    assert "blocked" not in _state(owner, job)


# m7: the old token goes to the old key only


@pytest.mark.parametrize(
    "old_pin,new_pin,sent",
    [("", "A", True), ("A", "A", True), ("A", "B", False), ("A", "", False), ("", "", True)],
)
def test_an_agent_sends_its_old_token_to_the_same_key_only(
    tmp_path, monkeypatch, old_pin, new_pin, sent
):
    pin = {k: f"sha256/{k * 43}=" for k in "AB"} | {"": ""}
    asked = []

    class Server:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return None

        def get(self, url):
            from recon import SERVER_PROTOCOL

            return namedtuple("R", "status_code json")(200, lambda: {"protocol": SERVER_PROTOCOL})

        def post(self, url, json):
            asked.append(json)
            return namedtuple("R", "status_code json")(200, lambda: {"token": "new"})

    monkeypatch.setattr(agent_cli, "server_client", lambda *a, **kw: Server())
    monkeypatch.setenv("RECCE_AGENT_CONFIG", str(tmp_path / "agent.toml"))
    stored = settings.Settings(server="https://s:8711", token="old", pin=pin[old_pin])  # noqa: S106
    settings.save(stored)
    args = ["pair", "https://s:8711", "123456"] + (["--pin", pin[new_pin]] if new_pin else [])
    agent_cli.main(args)
    assert ("replaces" in asked[0]) is sent


# m8


def _guess(app, code, host="10.0.0.9"):
    c = TestClient(app, base_url="http://testserver", client=(host, 1))
    return c.post(f"{B}/pair", json={"code": code, "client_name": "x"})


def _start(app):
    return _client(app).post(f"{B}/pairing/start", json={"role": "node"}).json()["code"]


def _wrong(code):
    return f"{(int(code) + 1) % 10**6:06d}"


def test_wrong_guesses_from_one_address_do_not_burn_the_code(app):
    code = _start(app)
    said = [_guess(app, _wrong(code)).status_code for _ in range(8)]
    assert said == [403] * 5 + [429] * 3
    assert _guess(app, code).status_code == 429  # the guesser learns nothing more
    assert _guess(app, code, host="10.0.0.2").status_code == 200


def test_a_code_dies_after_a_hundred_wrong_guesses(app):
    code = _start(app)
    for i in range(100):
        assert _guess(app, _wrong(code), host=f"10.1.{i // 5}.1").status_code == 403
    assert _guess(app, code, host="10.0.0.2").status_code == 403


def test_one_code_is_spent_once_by_requests_at_once(app, monkeypatch):
    """Each request waits between finding the code right and spending it."""
    studio = _pair(app, "studio").headers["Authorization"][7:]
    code = _client(app).post(f"{B}/pairing/start", json={"role": "studio"}).json()["code"]
    coord = app.state.coordinator
    real = coord.is_studio_login

    def slow(*args):
        time.sleep(0.2)
        return real(*args)

    monkeypatch.setattr(coord, "is_studio_login", slow)
    said = []

    def pair():
        body = {"code": code, "replaces": studio}
        said.append(_client(app).post(f"{B}/pair", json=body).status_code)

    threads = [threading.Thread(target=pair) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(said) == [200, 403, 403, 403]


def _asgi(app, path, receive, host="203.0.113.5"):
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "root_path": "",
        "query_string": b"",
        "headers": [(b"host", b"x"), (b"content-type", b"application/json")],
        "client": (host, 1),
        "server": ("x", 80),
    }
    sent = []

    async def send(message):
        sent.append(message)

    async def run():
        await app(scope, receive, send)
        return next(m["status"] for m in sent if m["type"] == "http.response.start")

    return run()


async def _never():
    await asyncio.sleep(3600)


def test_a_body_that_does_not_arrive_is_given_up_on(app, monkeypatch):
    from recon.server import access

    monkeypatch.setattr(access, "UNAUTHENTICATED_BODY_S", 0.2)

    async def run():
        return await asyncio.wait_for(_asgi(app, f"{B}/pair", _never), 5)

    assert asyncio.run(run()) == 408


def test_only_so_many_unauthenticated_bodies_are_read_at_once(app, monkeypatch):
    from recon.server import access

    monkeypatch.setattr(access, "UNAUTHENTICATED_BODY_S", 1.0)
    monkeypatch.setattr(access, "UNAUTHENTICATED_BODIES", 2)

    async def run():
        waiting = [asyncio.create_task(_asgi(app, f"{B}/pair", _never)) for _ in range(2)]
        await asyncio.sleep(0.3)
        third = await asyncio.wait_for(_asgi(app, f"{B}/pair", _never), 5)
        await asyncio.gather(*waiting)
        fourth = await asyncio.wait_for(_asgi(app, f"{B}/pair", _never), 5)
        return third, fourth

    assert asyncio.run(run()) == (503, 408)


def test_a_server_run_by_hand_keeps_its_folder_to_itself(tmp_path, monkeypatch, capsys):
    served = []
    monkeypatch.setattr(server_main.uvicorn, "run", lambda app, **kw: served.append(app))
    fresh, wide = tmp_path / "fresh", tmp_path / "wide"
    wide.mkdir(mode=0o755)
    wide.chmod(0o755)
    for root in (fresh, wide):
        assert server_main.main(["--dir", str(root)]) == 0
        assert stat.S_IMODE(root.stat().st_mode) == 0o700
    said = capsys.readouterr()
    assert (said.out + said.err).count("readable by others") == 1
    assert server_main.main(["--dir", str(wide)]) == 0
    assert "readable by others" not in capsys.readouterr().out
    assert len(served) == 3


def test_the_owner_code_stored_for_a_restart_expires(tmp_path):
    root = tmp_path / "data"
    now = [1000.0]
    coord = Coordinator(_make(root) / "server.sqlite", lambda: now[0])
    coord.keep_pairing_code("123456", "studio", 1800)
    assert coord.spend_stored_code("000000") is None
    now[0] += 1801
    assert coord.spend_stored_code("123456") is None


def _make(root):
    root.mkdir()
    return root


def test_health_says_the_server_takes_extras(app):
    """An older server refuses `params.extras` (422): a Studio sends it only where it is named."""
    assert "extras" in _client(app).get(f"{B}/health").json()["features"]


def test_the_camera_model_of_square_photographs_needs_what_the_node_will_find(app, owner):
    """The server's `need_gb` and the node's own estimate come from the same pixels."""
    node = Worker(app)
    photos = []
    for i in range(4):
        data = io.BytesIO()
        Image.new("RGB", (3200, 3200), (i, 0, 0)).save(data, "JPEG")
        photos.append({"photo_id": f"{i:06d}.jpg", "sha256": scene.put(owner, data.getvalue())})
    # Unguided: guided matching has a need of its own, which the pixels do not move.
    params = {"products": ["mesh_dense"], "guided": "off"}
    body = {"kind": "full_pass", "recipe": "e2e-1", "params": params}
    r = owner.post(f"{B}/jobs", json=body | {"inputs": {"working_images": photos}})
    assert r.status_code == 200, r.text
    need = round(memory.sfm_gb(4, 3200 * 3200, 1), 2)
    assert need > round(memory.sfm_colmap(4, 3200, {}), 2), "a square set needs more than 4:3"
    assert owner.get(f"{B}/nodes").json()["queue"][0]["need_gb"] == need
    task = node.lease()
    assert task["stage"] == "sfm/colmap" and task["need_gb"] == need
    assert "image_pixels" not in task["params"]


def test_the_server_keeps_an_idle_connection_longer_than_its_clients_do(tmp_path, monkeypatch):
    served = []
    monkeypatch.setattr(server_main.uvicorn, "run", lambda app, **kw: served.append(kw))

    assert server_main.main(["--dir", str(tmp_path)]) == 0

    assert served[0]["timeout_keep_alive"] > 2 * httpx.Limits().keepalive_expiry
