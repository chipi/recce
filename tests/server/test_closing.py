"""The first closing review of the server and render nodes. The agent here talks to a live server
over a real httpx transport: with TestClient its error branches for HTTP errors never run."""

import dataclasses
import errno
import hashlib
import io
import json
import logging
import os
import socket
import sqlite3
import subprocess
import sys
import textwrap
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
import scene
import uvicorn
from fastapi.testclient import TestClient

from recon import limits
from recon.agent import Agent, runner
from recon.agent import __main__ as agent_main
from recon.agent import settings as agent_settings
from recon.server import ServerConfig, access, addresses, create_app, logs, scores
from recon.server import __main__ as server_main
from recon.server.coordinator import Coordinator
from recon.service import nodes as studio_nodes
from recon.share.bundle import build_bundle
from recon.stages import STAGES, child, memory
from recon.stages.memory import StageMemoryError

B = "/server/v1"
FUSION = ["mesh/tsdf", "mesh/textured", "datasheet/full"]
SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"


def _sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


class Live:
    """A server on a free port of this machine, and agents that reach it over the network."""

    def __init__(self, tmp_path):
        self.root = tmp_path
        cfg = ServerConfig(root=tmp_path / "server", bundles_dir=tmp_path / "bundles")
        self.app = create_app(cfg)
        self.coord = self.app.state.coordinator
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        config = uvicorn.Config(self.app, host="127.0.0.1", port=port, log_level="warning")
        self.server = uvicorn.Server(config)
        self.thread = threading.Thread(target=self.server.run, daemon=True)
        self.thread.start()
        deadline = time.monotonic() + 30
        while not self.server.started:
            assert time.monotonic() < deadline
            time.sleep(0.01)
        self.url = f"http://127.0.0.1:{port}"
        self.clients = []
        self.studio = self.client("studio", "studio")

    def client(self, name, role="node"):
        token = f"{role}-{name}"
        if self.coord.token(_sha(token)) is None:
            self.coord.add_token(_sha(token), name, role)
        client = httpx.Client(
            base_url=self.url, headers={"Authorization": f"Bearer {token}"}, timeout=30
        )
        self.clients.append(client)
        return client

    def agent(self, name):
        return Agent(self.client(name), self.root / name, name=name, in_process=True)

    def idle(self, name):
        """A node that is there and never asks by itself."""
        body = {"name": name, "stages": FUSION, "backends": ["cpu"],
                "versions": {s: STAGES[s].version for s in FUSION}}  # fmt: skip
        r = self.client(name).post(f"{B}/agents/register", json=body)
        return r.json()["agent_id"]

    def ours(self):
        """The secret `recon server pair-code` sends."""
        return {"X-Recce-Owner": (self.app.state.config.root / "owner.key").read_text()}

    def job(self):
        r = self.studio.post(f"{B}/jobs", json=scene.upload_scene(self.studio))
        assert r.status_code == 200, r.text
        return r.json()["job_id"]

    def got(self, job):
        return self.studio.get(f"{B}/jobs/{job}").json()

    def close(self):
        for client in self.clients:
            client.close()
        self.server.should_exit = True
        self.thread.join(timeout=30)


@pytest.fixture
def live(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "RETRY_DELAYS", (0,))
    server = Live(tmp_path)
    yield server
    server.close()


def _stage(monkeypatch, fn, name="mesh/tsdf"):
    monkeypatch.setitem(STAGES, name, dataclasses.replace(STAGES[name], fn=fn))


def _outputs(ran=None):
    def fn(inputs, params, folder):
        if ran is not None:
            ran.append(1)
        out = {}
        for name in ("mesh_ply", "mesh_glb"):
            (folder / name).write_bytes(name.encode() * 10)
            out[name] = folder / name
        return out

    return fn


def _raising(exc):
    def fn(inputs, params, folder):
        raise exc

    return fn


# M1: one node's fault does not end the job


@pytest.mark.parametrize(
    "fault",
    [
        OSError(errno.ENOSPC, "No space left on device"),
        ModuleNotFoundError("No module named 'open3d'"),
        RuntimeError("Cannot connect to the Docker daemon at unix:///var/run/docker.sock"),
        RuntimeError("CUDA error: no CUDA-capable device is detected"),
        RuntimeError("something nobody has seen before"),
    ],
    ids=["disk", "import", "docker", "gpu", "unsure"],
)
def test_a_fault_of_one_node_leaves_the_job_for_another(live, monkeypatch, fault):
    job = live.job()
    live.idle("healthy")
    broken = live.agent("broken")
    _stage(monkeypatch, _raising(fault))

    assert broken.run_once()

    got = live.got(job)
    assert got["state"] == "running", got.get("error")
    assert got["stages"][0]["state"] == "queued"
    assert not broken.run_once()  # it is not given the same task again


def test_a_bad_input_fails_the_job_at_once(live, monkeypatch):
    job = live.job()
    live.idle("healthy")
    _stage(monkeypatch, _raising(ValueError("the depth maps fused to an empty surface")))

    live.agent("a").run_once()

    assert live.got(job)["state"] == "failed"


def test_the_second_node_to_fail_a_task_ends_the_job(live, monkeypatch):
    job = live.job()
    a, b = live.agent("a"), live.agent("b")
    a.register()
    b.register()
    _stage(monkeypatch, _raising(RuntimeError("odd")))

    a.run_once()
    b.run_once()

    got = live.got(job)
    assert got["state"] == "failed"
    assert "a" in got["error"] and "b" in got["error"]


def test_a_lone_broken_node_says_that_no_other_can_run_the_step(live, monkeypatch):
    job = live.job()
    _stage(monkeypatch, _raising(OSError(errno.ENOSPC, "No space left on device")))

    live.agent("only").run_once()

    error = live.got(job)["error"]
    assert "failed on only: " in error
    assert error.endswith("; no other node can run this step")


def test_a_node_that_fails_several_jobs_is_marked_down(live, monkeypatch):
    live.idle("healthy")
    broken = live.agent("broken")
    for _ in range(3):
        live.job()
    _stage(monkeypatch, _raising(RuntimeError("odd")))

    while broken.run_once():
        pass

    nodes = {n["name"]: n for n in live.studio.get(f"{B}/nodes").json()["nodes"]}
    assert nodes["broken"]["marked_down"]["why"] == "failed tasks of 3 jobs"
    assert "marked_down" not in nodes["healthy"]


# M2: a node with a full disk


def test_a_node_without_room_refuses_before_it_fetches(live, monkeypatch):
    job = live.job()
    live.idle("healthy")
    full = live.agent("full")
    monkeypatch.setattr(runner, "free_bytes", lambda path: 0)
    fetched = []
    monkeypatch.setattr(full, "fetch", lambda sha: fetched.append(sha))

    assert full.run_once()

    got = live.got(job)
    assert (got["state"], fetched) == ("running", [])
    assert got["stages"][0]["attempts"] == 0
    assert not full.run_once()


def test_a_fetch_that_fails_sends_the_task_elsewhere_next(live, monkeypatch):
    job = live.job()
    live.idle("healthy")
    full = live.agent("full")

    def boom(sha):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(full, "fetch", boom)
    runs = 0
    while full.run_once():
        runs += 1

    assert (runs, live.got(job)["state"]) == (1, "running")


# M3: finished work is not thrown away


def _results(tmp_path, name):
    return sorted((tmp_path / name / "results").glob("*/result.json"))


def test_a_full_server_disk_spends_no_attempt_and_runs_the_stage_once(live, monkeypatch, tmp_path):
    job = live.job()
    node = live.agent("n")
    ran = []

    def fn(inputs, params, folder):
        monkeypatch.setattr(limits, "FREE_RESERVE_BYTES", 2**62)
        return _outputs(ran)(inputs, params, folder)

    _stage(monkeypatch, fn)

    node.run_once()
    node.run_once()

    got = live.got(job)
    assert (len(ran), got["state"]) == (1, "running")
    assert got["stages"][0]["attempts"] == 1
    assert len(_results(tmp_path, "n")) == 1
    monkeypatch.setattr(limits, "FREE_RESERVE_BYTES", 0)
    node.deliver()
    assert live.got(job)["stages"][0]["state"] == "done"
    assert _results(tmp_path, "n") == [] and len(ran) == 1


def test_a_server_without_room_for_the_results_gives_no_task(live, monkeypatch):
    job = live.job()
    node = live.agent("n")
    monkeypatch.setattr(limits, "FREE_RESERVE_BYTES", 2**62)

    assert not node.run_once()

    queue = live.studio.get(f"{B}/nodes").json()["queue"]
    assert queue[0]["reason"] == "waiting: the server's disk has no room for this step's results"
    assert live.got(job)["stages"][0]["attempts"] == 0


def test_a_result_outlives_a_restart_and_is_accepted_hours_later(live, monkeypatch, tmp_path):
    job = live.job()
    node = live.agent("n")
    ran = []
    _stage(monkeypatch, _outputs(ran))
    real = node.client.put

    def down(*a, **k):
        raise httpx.ConnectError("server restarting")

    monkeypatch.setattr(node.client, "put", down)
    node.run_once()
    assert len(_results(tmp_path, "n")) == 1
    monkeypatch.setattr(node.client, "put", real)
    with live.coord._db:  # the lease lapsed long ago, and another registration was given it
        live.coord._db.execute(
            "UPDATE tasks SET state='queued', agent_id=NULL, lease_expires=NULL"
            " WHERE stage='mesh/tsdf'"
        )

    again = live.agent("n")  # the service restarted
    again.deliver()

    assert live.got(job)["stages"][0]["state"] == "done"
    assert len(ran) == 1 and _results(tmp_path, "n") == []


def test_a_result_nobody_wants_any_more_is_dropped(live, monkeypatch, tmp_path):
    job = live.job()
    node = live.agent("n")
    _stage(monkeypatch, _outputs())

    def down(*a, **k):
        raise httpx.ConnectError("server restarting")

    with monkeypatch.context() as away:
        away.setattr(node.client, "put", down)
        node.run_once()
    live.studio.post(f"{B}/jobs/{job}/cancel")

    node.deliver()

    assert _results(tmp_path, "n") == []


# B1: the installed server serves its own shares, at an address that reaches it


def _share(live, **more):
    data = build_bundle(b"glTF" + b"0" * 16, {})
    sha = hashlib.sha256(data).hexdigest()
    assert live.studio.put(f"{B}/blobs/{sha}", content=data).status_code == 201
    return live.studio.post(f"{B}/shares", json={"bundle": sha, **more})


def test_a_share_link_is_served_by_the_server_at_the_address_it_was_asked_at(live):
    made = _share(live).json()

    assert made["url"].startswith(f"{live.url}/s/")
    page = httpx.get(made["url"])
    assert page.status_code == 200 and "text/html" in page.headers["content-type"]
    assert httpx.get(made["url"] + "mesh.glb").content.startswith(b"glTF")
    assert made["reach"] == "computer"
    assert made["reach_words"] == "Only this computer can open this link."


def test_a_public_address_set_on_the_server_is_the_links_base(live):
    set_ = live.studio.put(f"{B}/settings/public-url", json={"url": "https://recce.example.org/"})
    assert set_.json() == {"url": "https://recce.example.org"}

    made = _share(live).json()

    assert made["url"].startswith("https://recce.example.org/s/")
    assert made["reach"] == "public"
    bad = live.studio.put(f"{B}/settings/public-url", json={"url": "javascript:alert(1)"})
    assert bad.status_code == 422


@pytest.mark.parametrize(
    ("host", "reach"),
    [
        ("192.168.1.20:8711", "network"),
        ("100.101.102.103:8711", "network"),
        ("box.tail1234.ts.net", "network"),
        ("mini.local:8711", "network"),
        ("recce.example.org", "public"),
        ("[::1]:8711", "computer"),
    ],
)
def test_the_reach_of_a_link_is_said(host, reach):
    assert addresses.reach(f"https://{host}") == reach


def test_a_share_is_refused_while_no_address_reaches_the_server(live):
    data = build_bundle(b"glTF" + b"0" * 16, {})
    sha = hashlib.sha256(data).hexdigest()
    live.studio.put(f"{B}/blobs/{sha}", content=data)

    r = live.studio.post(f"{B}/shares", json={"bundle": sha}, headers={"Host": "0.0.0.0:8711"})

    assert r.status_code == 409
    assert r.json()["detail"].startswith("This server has no public address for share links yet")
    assert live.studio.get(f"{B}/shares").json() == []


def test_the_password_form_takes_no_large_body_and_no_frame(live):
    said = "a long password"
    url = _share(live, kind="protected", password=said).json()["url"]

    form = httpx.get(url)
    assert "frame-ancestors 'none'" in form.headers["content-security-policy"]
    assert httpx.post(url, content=b"password=" + b"x" * 100_000).status_code == 413


# M5: a member's cap covers the documents sent inside a job


def _member(live):
    code, _ = live.coord.invite("friend")
    token = httpx.post(f"{live.url}{B}/invitations/redeem", json={"code": code}).json()["token"]
    client = httpx.Client(base_url=live.url, headers={"Authorization": f"Bearer {token}"})
    live.clients.append(client)
    return client, live.coord.token(_sha(token))["member_id"]


def test_inline_documents_count_against_the_members_cap(live):
    friend, member = _member(live)
    live.coord.set_member_limits(member, {"max_stored_gb": 0.0})
    body = scene.upload_scene(live.studio)
    body["inputs"] = {"preview": {"pad": "x" * 100_000}, "depth": [{"photo_id": "a"}]}
    body["inputs"]["depth"][0]["sha256"] = "0" * 64

    r = friend.post(f"{B}/jobs", json=body)

    assert r.status_code in (400, 507), r.text
    assert live.coord.stored_bytes(member) == 0


def test_a_job_that_is_refused_stores_nothing(live):
    friend, member = _member(live)
    for body_inputs in (
        {"preview": {"pad": "x" * 100_000}, "depth": [{"photo_id": "a", "sha256": "0" * 64}]},
        {"preview": {"pad": "y" * 100_000}},
    ):
        r = friend.post(
            f"{B}/jobs", json={"kind": "full_pass", "recipe": "e2e-1", "inputs": body_inputs}
        )
        assert r.status_code >= 400, r.text

    assert live.coord.stored_bytes(member) == 0


# M10: nothing in the server process opens an image a member supplied


def test_the_server_reads_no_photograph_itself(live, monkeypatch):
    from PIL import Image

    def forbidden(*args, **kwargs):
        raise AssertionError("the server process opened a photograph")

    body = scene.upload_scene(live.studio)
    jpeg = io.BytesIO()
    Image.new("RGB", (320, 200)).save(jpeg, "JPEG")
    sha = scene.put(live.studio, jpeg.getvalue())
    body["inputs"]["working_images"] = [{"photo_id": "p0001", "sha256": sha}]
    monkeypatch.setattr(Image, "open", forbidden)

    r = live.studio.post(f"{B}/jobs", json=body)

    assert r.status_code == 200, r.text
    assert live.coord._spec(r.json()["job_id"])["long_side"] == 320


# M8: what counts against the memory limit


_HOLDS = """
    import os, time

    def holds(inputs, params, workdir):
        held = bytearray(os.urandom(params["mb"] * 1_000_000))
        time.sleep(120)
        return {"out": held}
"""


def _run_holding(tmp_path, monkeypatch, mb, limit_gb, **more):
    (tmp_path / "holds_stage.py").write_text(textwrap.dedent(_HOLDS))
    monkeypatch.setenv("PYTHONPATH", str(tmp_path))
    return child.run(
        "test", {}, {"mb": mb}, tmp_path, memory_gb=limit_gb, time_s=90,
        entry="holds_stage:holds", **more,
    )  # fmt: skip


def test_a_stage_that_holds_memory_and_idles_is_stopped(tmp_path, monkeypatch):
    seen = []
    with pytest.raises(StageMemoryError):
        _run_holding(tmp_path, monkeypatch, 400, 0.25, measured=seen.append)
    assert max(seen) > 250_000_000


@pytest.mark.skipif(sys.platform != "darwin", reason="the footprint is macOS's measure")
def test_on_a_mac_the_footprint_counts_not_the_resident_size(tmp_path, monkeypatch):
    """Compressed and swapped pages leave the resident size, and stay in the footprint."""
    assert child.footprint(os.getpid()) > 1_000_000
    monkeypatch.setattr(child, "footprint", lambda pid: 3 * 10**9)

    with pytest.raises(StageMemoryError, match=r"3\.00 GB"):
        _run_holding(tmp_path, monkeypatch, 1, 1.0)


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS's own signal")
def test_on_a_mac_critical_memory_pressure_stops_a_stage_that_holds_much(tmp_path, monkeypatch):
    assert child.pressure_level() in (1, 2, 4)
    monkeypatch.setattr(child, "pressure_level", lambda: 4)

    with pytest.raises(StageMemoryError, match="critically short of memory"):
        _run_holding(tmp_path, monkeypatch, 400, 100.0)


# M4: the disk does not only grow


def _age(live, seconds=7200):
    then = time.time() - seconds
    for sha in list(live.app.state.store.hashes()):
        os.utime(live.app.state.store.path(sha), (then, then))


def _finished(live, monkeypatch, client):
    job = client.post(f"{B}/jobs", json=scene.upload_scene(client)).json()["job_id"]
    node = live.agent("n")
    _stage(monkeypatch, _outputs())
    for name in ("mesh/textured", "datasheet/full"):
        _stage(monkeypatch, _named(name), name)
    while node.run_once():
        pass
    assert client.get(f"{B}/jobs/{job}").json()["state"] == "done"
    return job


def _named(stage):
    def fn(inputs, params, folder):
        out = {}
        for name in STAGES[stage].outputs:
            (folder / name).write_bytes(f"{stage} {name}".encode())
            out[name] = folder / name
        return out

    return fn


def test_deleting_a_job_frees_what_only_it_used(live, monkeypatch):
    friend, member = _member(live)
    live.coord.add_token(_sha("node-n"), "n", "node")
    job = _finished(live, monkeypatch, friend)
    held = live.coord.stored_bytes(member)
    other, _ = _member(live)

    assert other.delete(f"{B}/jobs/{job}").status_code == 404
    said = friend.delete(f"{B}/jobs/{job}")

    assert said.status_code == 200, said.text
    assert said.json()["freed_bytes"] == held > 0
    assert live.coord.stored_bytes(member) == 0
    assert friend.get(f"{B}/jobs/{job}").status_code == 404
    _age(live)
    live.coord.collect_garbage()
    assert list(live.app.state.store.hashes()) == []


def test_deleting_one_job_keeps_what_another_uses(live):
    first, second = live.job(), live.job()
    held = set(live.app.state.store.hashes())

    assert live.studio.delete(f"{B}/jobs/{first}").status_code == 200
    _age(live)
    live.coord.collect_garbage()

    assert set(live.app.state.store.hashes()) == held
    assert live.got(second)["state"] == "queued"


def test_a_fresh_blob_and_a_part_file_left_by_a_killed_server(live, tmp_path):
    data = b"uploaded, its job not yet sent"
    sha = hashlib.sha256(data).hexdigest()
    store = live.app.state.store
    store.put(sha, data)
    part = store.path(sha).parent / ".part-killed"
    part.write_bytes(b"half")

    live.coord.collect_garbage()
    assert store.has(sha)
    create_app(ServerConfig(root=store.root.parent, bundles_dir=tmp_path / "b2"))

    assert not part.exists()


# M6: one row a node, whatever it registers


def _rows(coord):
    return coord._db.execute("SELECT COUNT(*) FROM agents").fetchone()[0]


def test_a_node_that_registers_thousands_of_times_is_one_row(live):
    coord = live.coord
    live.client("n")
    ids = {
        coord.register_agent("n", ["cpu"], None, FUSION, {}, _sha("node-n"), {})
        for _ in range(4000)
    }

    assert (len(ids), _rows(coord)) == (1, 1)
    plan = " ".join(
        r["detail"]
        for r in coord._db.execute(
            "EXPLAIN QUERY PLAN SELECT MAX(registered_at) FROM agents WHERE token_sha256='x'"
        )
    )
    assert "agents_token" in plan


def test_superseded_rows_collapse_and_keep_their_tasks(live, tmp_path):
    coord = live.coord
    live.client("n")
    first = coord.register_agent("n", ["cpu"], None, FUSION, {}, _sha("node-n"),
                                 {s: STAGES[s].version for s in FUSION})  # fmt: skip
    live.job()
    task = coord.lease(first, _sha("node-n"))
    with coord._db:  # as a server of schema 9 left it: a row for every start
        for n in range(50):
            coord._db.execute(
                "INSERT INTO agents SELECT ?, name, backends, memory_gb, stages, registered_at+?,"
                " last_seen, token_sha256, machine, versions, holds, resting, last_resort"
                " FROM agents"
                " WHERE agent_id=?",
                (f"agt-{n}", n + 1, first),
            )
        coord._db.execute("UPDATE meta SET value='9' WHERE key='schema'")

    again = create_app(live.app.state.config).state.coordinator

    assert _rows(again) == 1
    kept = again._db.execute("SELECT agent_id FROM agents").fetchone()[0]
    again.heartbeat(task["task_id"], kept, _sha("node-n"))


def test_an_agent_keeps_its_registration_over_a_server_error(live, monkeypatch):
    node = live.agent("n")
    node.register()
    registered = []
    monkeypatch.setattr(node, "register", lambda: registered.append(1))
    answers = [httpx.Response(500, request=httpx.Request("POST", live.url))]

    def post(*args, **kwargs):
        if answers:
            return answers.pop()
        raise KeyboardInterrupt

    monkeypatch.setattr(node.client, "post", post)
    node.poll_s = 0.01
    with pytest.raises(KeyboardInterrupt):
        node.loop()

    assert registered == []


# M7: the log says what happened, and holds no secret


def test_the_log_says_what_happened_and_holds_no_secret(live, monkeypatch, caplog, capsys):
    caplog.set_level(logging.INFO, logger="recon.server")
    live.coord.add_token(_sha("node-n"), "n", "node")
    friend, _member_id = _member(live)
    token = friend.headers["authorization"].split()[1]
    job = _finished(live, monkeypatch, live.studio)
    live.coord.clear_cache()
    _stage(monkeypatch, _raising(ValueError("cannot read /Users/someone/private/IMG_1.jpg")))
    failing = live.job()
    live.agent("n").run_once()
    start = httpx.post(f"{live.url}{B}/pairing/start", json={}, headers=live.ours()).json()
    httpx.post(f"{live.url}{B}/pair", json={"code": "000000", "client_name": "x"})
    paired = httpx.post(
        f"{live.url}{B}/pair", json={"code": start["code"], "client_name": "box"}
    ).json()
    words = "a long password"
    share = _share(live, kind="protected", password=words).json()
    live.studio.delete(f"{B}/shares/{share['share_id']}")

    # The server's own lines: the agent's log, in this process too, has its traceback.
    said = "\n".join(r.getMessage() for r in caplog.records if r.name == "recon.server")
    for line in (
        "lease: ", "given to n: ", " done on n", f"job {job} done", f"job {failing} failed",
        " failed on n: ValueError: cannot read <path>", "pairing started (node)",
        "pairing refused", "paired: box as node", "invitation made", "invitation redeemed",
        "share made", "share removed",
    ):  # fmt: skip
        assert line in said, line
    out = said + capsys.readouterr().out
    for secret in (start["code"], paired["token"], token, share["share_id"], "IMG_1", "node-n"):
        assert secret not in out, secret


def test_the_server_log_is_rotated_by_size_and_polls_are_not_logged(tmp_path):
    log = tmp_path / "server.log"
    log.write_bytes(b"x" * 200)

    logs.rotate(log, max_bytes=100)

    assert (tmp_path / "server.log.1").stat().st_size == 200 and log.stat().st_size == 0
    quiet = logs.QuietPolls()
    for path, shown in (
        ("/server/v1/tasks/lease", False),
        ("/server/v1/tasks/tsk-1/heartbeat", False),
        ("/server/v1/health", False),
        ("/s/0123456789abcdef0123456789abcdef/", False),
        ("/server/v1/jobs", True),
    ):
        record = logging.LogRecord(
            "uvicorn.access", 20, "", 0, '%s - "%s %s HTTP/%s" %d',
            ("1.2.3.4", "GET", path, "1.1", 200), None,
        )  # fmt: skip
        assert quiet.filter(record) is shown, path


# M9 and m6: a node's install does not outlive its code, or break the node it replaces


def test_a_reserved_code_outlives_the_download(tmp_path, clock):
    app = create_app(ServerConfig(root=tmp_path / "s", bundles_dir=tmp_path / "b"), clock)
    client = TestClient(app, base_url="http://testserver", client=("127.0.0.1", 5))
    local = {"Host": "127.0.0.1", "X-Recce-Owner": (tmp_path / "s" / "owner.key").read_text()}
    code = client.post(f"{B}/pairing/start", json={}, headers=local).json()["code"]

    assert client.post(f"{B}/pair/reserve", json={"code": "nope"}).status_code == 403
    assert client.post(f"{B}/pair/reserve", json={"code": code}).status_code == 200
    clock.now += 3000
    assert client.post(f"{B}/pair/reserve", json={"code": code}).status_code == 200
    clock.now += 700  # over an hour after it was made: a reservation does not renew for ever

    assert client.post(f"{B}/pair", json={"code": code, "client_name": "n"}).status_code == 403


def _install(tmp_path, pairs=True, args=(), extra_env=None, busy=None):
    """The node installer against a fake build: curl serves files, tar lays out a python that
    records what it is asked."""
    home, served, bin_ = tmp_path / "home", tmp_path / "served", tmp_path / "bin"
    for folder in (home, served, bin_):
        folder.mkdir(exist_ok=True)
    platform_name = {"Linux": "linux-x86_64", "Darwin": "macos-arm64"}[os.uname().sysname]
    files = {"recon-1.whl": b"wheel", "python.tar.gz": b"py", "wheels.tar": b"w", "req.txt": b"r"}
    for name, data in files.items():
        (served / name).write_bytes(data)
    digest = {n: hashlib.sha256(d).hexdigest() for n, d in files.items()}
    env_file = "\n".join(
        f"{key}={value}\n{key}_SHA256={digest[value]}"
        for key, value in (("PYTHON", "python.tar.gz"), ("WHEELS", "wheels.tar"),
                           ("REQUIREMENTS", "req.txt"))
    )  # fmt: skip
    (served / f"platform-{platform_name}.env").write_text(env_file + "\n")
    (served / "manifest.json").write_text(
        f'{{"build": "b1",\n"wheel": "recon-1.whl",\n"wheel_sha256": "{digest["recon-1.whl"]}",\n'
        f'"platform-{platform_name}.env": '
        f'"{hashlib.sha256((env_file + chr(10)).encode()).hexdigest()}"}}'
    )
    (bin_ / "curl").write_text(
        '#!/bin/sh\necho "$*" >> "$HOME/curled"\n'
        'case "$*" in *pair/reserve*) echo 200; exit 0 ;; esac\n'
        "while [ $# -gt 1 ]; do case $1 in -o) out=$2 ;; http*) url=$1 ;; esac; shift; done\n"
        f'cp "{served}/$(basename "$url")" "$out"\n'
    )
    busy = busy or '[ ! -f "$HOME/busy" ] || exit 3'
    python = (
        '#!/bin/sh\\necho "$*" >> "$HOME/ran"\\ncase "$*" in *"agent pair"*) exit %d ;; '
        '*"agent busy"*) BUSY ;; esac\\n'
    )
    fake = python.replace("BUSY", busy) % (0 if pairs else 3)
    (bin_ / "tar").write_text(
        '#!/bin/sh\ncase "$*" in *python.tar.gz*)\n'
        '  while [ $# -gt 1 ]; do [ "$1" = -C ] && to=$2; shift; done\n'
        '  mkdir -p "$to/python/bin"\n'
        f"  printf '{fake}' > \"$to/python/bin/python3\"\n"
        '  chmod +x "$to/python/bin/python3" ;;\nesac\n'
    )
    for tool in ("curl", "tar"):
        (bin_ / tool).chmod(0o755)
    script = SCRIPTS / "install-agent.sh"
    text = script.read_text().replace('STUDIO="__STUDIO__"', 'STUDIO="https://studio:8710"')
    (tmp_path / "agent.sh").write_text(text.replace('PIN="__PIN__"', 'PIN=""'))
    env = os.environ | {"HOME": str(home), "PATH": f"{bin_}:{os.environ['PATH']}"}
    env |= extra_env or {}
    ran = subprocess.run(  # noqa: S603 -- the script under test, fake tools first on PATH
        ["/bin/sh", str(tmp_path / "agent.sh"), "https://server:8711", "123456", *args],
        env=env, capture_output=True, text=True,
    )  # fmt: skip
    return ran, home


def test_the_node_installer_reserves_its_code_before_it_downloads(tmp_path):
    ran, home = _install(tmp_path)

    assert ran.returncode == 0, ran.stderr + ran.stdout
    curled = (home / "curled").read_text().splitlines()
    assert "pair/reserve" in curled[0] and len(curled) > 3


def test_a_second_run_downloads_no_verified_file_again(tmp_path):
    _install(tmp_path)
    _, home = _install(tmp_path)

    curled = (home / "curled").read_text()
    for name in ("python.tar.gz", "wheels.tar", "recon-1.whl", "req.txt"):
        assert curled.count(f"/install/agent/{name}") == 1, name


def test_a_failed_pairing_leaves_the_old_node_as_it_was(tmp_path):
    old = tmp_path / "home" / ".local" / "share" / "recce-agent"
    old.mkdir(parents=True)
    (old / "old-build").write_text("here")

    ran, home = _install(tmp_path, pairs=False)

    assert ran.returncode != 0
    assert (old / "old-build").read_text() == "here"
    assert "agent install" not in (home / "ran").read_text()


# The minors


def test_m1_a_deeply_nested_stats_document_does_not_break_the_job(live):
    data = b"[" * 200_000 + b"]" * 200_000
    coord = live.coord
    coord._blob_read, coord._blob_size = (lambda sha: data), (lambda sha: len(data))
    task = {"stage": "sfm/colmap", "state": "done", "outputs": json.dumps({"sfm_stats": "x"})}

    assert coord._stage_warnings([task]) == {}


def test_m3_a_clock_that_jumps_lapses_no_lease(tmp_path, clock):
    coord = Coordinator(tmp_path / "c.sqlite", clock)
    mono = SimpleNamespace(now=50.0)
    coord.monotonic = lambda: mono.now
    node = coord.register_agent("n", ["cpu"], None, FUSION, {}, None, {})
    with coord._db:
        coord._db.execute("INSERT INTO jobs VALUES ('j','full_pass','e2e-1','{}','running','{}',"
                          " NULL, 0, NULL, 'owner', NULL)")  # fmt: skip
        coord._db.execute(
            "INSERT INTO tasks (task_id, job_id, stage, inputs, params, state, agent_id,"
            " lease_expires, attempts, member_id) VALUES ('t','j','mesh/tsdf','{}','{}','leased',"
            " ?, ?, 1, 'owner')",
            (node, clock() + 60),
        )
    coord.nodes()
    for jump in (7200, -7200):  # the server slept, or its clock was set
        clock.now += jump
        mono.now += 2
        coord.nodes()
        row = coord._db.execute("SELECT state, lease_expires FROM tasks").fetchone()
        assert row["state"] == "leased"
        assert 0 < row["lease_expires"] - clock() <= 60


def test_m3_a_restarted_server_gives_a_lease_its_length_again(tmp_path, clock):
    live_ = Coordinator(tmp_path / "c.sqlite", clock)
    with live_._db:
        live_._db.execute("INSERT INTO jobs VALUES ('j','full_pass','e2e-1','{}','running','{}',"
                          " NULL, 0, NULL, 'owner', NULL)")  # fmt: skip
        live_._db.execute(
            "INSERT INTO tasks (task_id, job_id, stage, inputs, params, state, lease_expires,"
            " attempts, member_id) VALUES ('t','j','mesh/tsdf','{}','{}','leased', ?, 1, 'owner')",
            (clock() + 60,),
        )
    clock.now += 600  # down for ten minutes

    again = Coordinator(tmp_path / "c.sqlite", clock)

    row = again._db.execute("SELECT lease_expires FROM tasks").fetchone()
    assert row["lease_expires"] == clock() + again.lease_s


def test_m4_a_studio_code_needs_the_servers_own_secret(live):
    url = f"{live.url}{B}/pairing/start"

    assert httpx.post(url, json={"role": "studio"}).status_code == 403
    assert httpx.get(f"{live.url}{B}/local/logins").status_code == 403
    key = live.app.state.config.root / access.OWNER_KEY
    assert key.stat().st_mode & 0o077 == 0
    ours = {access.OWNER_HEADER: key.read_text().strip()}
    assert httpx.post(url, json={"role": "studio"}, headers=ours).status_code == 200
    assert httpx.post(url, json={}).status_code == 403  # a node gets the owner's photographs
    assert httpx.post(url, json={}, headers=ours).status_code == 200


def test_m5_an_unpaired_node_says_so(live, caplog):
    node = live.agent("n")
    node.register()
    live.coord.unpair(_sha("node-n")[:12])
    node.poll_s = 0.01

    node.loop(max_idle_s=0.2)

    assert "this node was unpaired" in caplog.text


def test_m7_a_backup_holds_what_a_restore_needs(tmp_path, capsys):
    root = tmp_path / "server"
    create_app(ServerConfig(root=root)).state.coordinator.add_token("a" * 64, "kept", "node")
    (root / "tls").mkdir()
    (root / "tls" / "key.pem").write_text("key")

    assert server_main.main(["backup", "--dir", str(root), "--out", str(tmp_path / "b")]) == 0

    said = capsys.readouterr().out
    copy = tmp_path / "b"
    assert (copy / "tls" / "key.pem").read_text() == "key"
    db = sqlite3.connect(copy / "server.sqlite")
    assert db.execute("SELECT COUNT(*) FROM tokens").fetchone()[0] == 1
    db.close()
    assert "To restore" in said and str(root) in said


def test_m8_two_machines_of_one_name_keep_their_own_history(live):
    a = {"host": "box", "node_id": "aaaa", "cores": 4}
    b = {"host": "box", "node_id": "bbbb", "cores": 4}

    assert scores.machine_of("n", a) != scores.machine_of("n", b)
    assert scores.machine_of("n", {"host": "box"}) == "box"
    assert agent_settings.node_id(agent_settings.Settings()) != ""


def test_m9_the_node_service_quotes_a_path_with_a_space(monkeypatch):
    monkeypatch.setattr(sys, "executable", "/home/a b/py%/python3")

    unit = agent_settings.systemd_unit(agent_settings.Settings(), Path("/home/a b/agent.toml"))

    assert 'ExecStart="/home/a b/py%%/python3" "-m" "recon.cli" "agent" "run"' in unit
    assert 'Environment="RECCE_AGENT_CONFIG=/home/a b/agent.toml"' in unit


def test_m10_one_source_cannot_hold_every_unauthenticated_slot():
    held = access.Bodies()

    assert all(held.take("1.1.1.1") for _ in range(access.PER_SOURCE_BODIES))
    assert not held.take("1.1.1.1")
    assert held.take("2.2.2.2")
    held.give("1.1.1.1")
    assert held.take("1.1.1.1")


def test_m6_a_task_handed_back_is_no_death(live, monkeypatch):
    job = live.job()
    node = live.agent("n")

    def stopped(inputs, params, folder):
        raise SystemExit(0)

    _stage(monkeypatch, stopped)
    with pytest.raises(SystemExit):
        node.run_once()

    got = live.got(job)["stages"][0]
    assert (got["state"], got["attempts"]) == ("queued", 0)
    assert "marked_down" not in live.studio.get(f"{B}/nodes").json()["nodes"][0]


def test_m6_an_update_with_a_spent_code_keeps_the_pairing(live, tmp_path, monkeypatch):
    monkeypatch.setenv("RECCE_AGENT_CONFIG", str(tmp_path / "agent.toml"))
    live.client("n")
    ours, stale = "node-n", "gone"
    stored = agent_settings.Settings(server=live.url, token=ours, name="n")

    agent_main.pair(live.url, "000000", stored)

    assert agent_settings.load().token == ours
    with pytest.raises(SystemExit, match="pairing refused"):
        agent_main.pair(live.url, "000000", agent_settings.Settings(server=live.url, token=stale))


def test_m4_the_studio_sends_the_secret_when_it_asks_for_a_node_code(live, monkeypatch):
    monkeypatch.setenv("RECCE_SERVER_DIR", str(live.app.state.config.root))

    assert studio_nodes.pair_code(live.url)["role"] == "node"

    monkeypatch.setenv("RECCE_SERVER_DIR", str(live.root / "another"))
    with pytest.raises(studio_nodes.NoServerError, match="recon server pair-code"):
        studio_nodes.pair_code(live.url)


# Guided matching is the server's to decide, so that it does not depend on who took the task


_SFM = ["sfm/colmap", "mesh/openmvs", "datasheet/full"]
_NOTE = "No node has the memory for the thorough matching: a faster, less complete matching is used"


def _sfm_fleet(tmp_path, clock, *memories):
    coord = Coordinator(tmp_path / "g.sqlite", clock)
    ids = {}
    for gb in memories:
        sha = _sha(f"n{gb}")
        coord.add_token(sha, f"n{gb}", "node")
        ids[gb] = coord.register_agent(
            f"n{gb}", ["cpu"], gb, _SFM, {}, sha, {x: STAGES[x].version for x in _SFM}
        )
    return coord, ids


def _sfm_job(coord, photos=2000, **params):
    spec = {"kind": "full_pass", "recipe": "e2e-1", "products": ["mesh_dense"],
            "counts": {"photos": photos, "depth_maps": 0}, "long_side": 1920}  # fmt: skip
    if params:
        spec["params"] = params
    return coord.create_job(spec, {"image/0": _sha("a photograph")}, params)


def _sfm_task(coord):
    row = coord._db.execute(
        "SELECT params, need_gb FROM tasks WHERE stage='sfm/colmap' ORDER BY rowid DESC"
    ).fetchone()
    return json.loads(row["params"]), row["need_gb"]


def _sfm_note(coord, job):
    return next(x for x in coord.job(job)["stages"] if x["stage"] == "sfm/colmap").get("note")


def test_one_big_node_makes_the_matching_guided_and_takes_it_alone(tmp_path, clock):
    big = 1024.0
    coord, ids = _sfm_fleet(tmp_path, clock, big, 8.0)

    job = _sfm_job(coord)

    params, need = _sfm_task(coord)
    assert params["guided"] == "required"
    assert need >= memory.sfm_guided_gb(8000) > 8.0
    assert coord.lease(ids[8.0], _sha("n8.0")) is None
    assert coord.lease(ids[big], _sha(f"n{big}"))["params"]["guided"] == "required"
    assert _sfm_note(coord, job) is None


def test_small_nodes_match_unguided_and_the_job_says_so(tmp_path, clock):
    # 500 photographs: 7.5 GB unguided, 8.9 GB guided.
    coord, ids = _sfm_fleet(tmp_path, clock, 8.0)

    job = _sfm_job(coord, photos=500)

    params, need = _sfm_task(coord)
    assert params["guided"] == "off" and need < memory.sfm_guided_gb(8000)
    assert _sfm_note(coord, job) == _NOTE
    assert coord.lease(ids[8.0], _sha("n8.0"))["params"]["guided"] == "off"


def test_a_studios_own_choice_and_the_new_parameters_reach_the_node(tmp_path, clock):
    coord, _ids = _sfm_fleet(tmp_path, clock, 1024.0)

    job = _sfm_job(coord, guided="off", port="dome", lens="wide")

    params, _ = _sfm_task(coord)
    assert (params["guided"], params["port"], params["lens"]) == ("off", "dome", "wide")
    assert _sfm_note(coord, job) is None


def test_a_job_may_name_port_lens_and_guided_over_the_wire(live):
    live.client("n")
    live.coord.register_agent(
        "n", ["cpu"], None, _SFM, {}, _sha("node-n"), {x: STAGES[x].version for x in _SFM}
    )
    body = scene.upload_scene(live.studio)
    sha = scene.put(live.studio, b"a photograph")
    body["inputs"]["working_images"] = [{"photo_id": "p0001", "sha256": sha}]
    body["params"] = {"products": ["mesh_dense"], "port": "flat", "lens": "wide",
                      "guided": "required"}  # fmt: skip

    r = live.studio.post(f"{B}/jobs", json=body)

    assert r.status_code == 200, r.text
    assert "warnings" not in r.json() or not any("guided" in w for w in r.json()["warnings"])
    body["params"]["guided"] = "maybe"
    assert live.studio.post(f"{B}/jobs", json=body).status_code == 422


# The big node must be reachable, and the choice is open until the task is taken

_GONE = (
    "The node with the memory for the thorough matching is not reachable: a faster, less complete"
    " matching is used"
)


def _key(coord):
    return coord._db.execute(
        "SELECT cache_key FROM tasks WHERE stage='sfm/colmap' ORDER BY rowid DESC"
    ).fetchone()[0]


def _ask(coord, ids, gb):
    return coord.lease(ids[gb], _sha(f"n{gb}"))


def test_a_big_node_that_is_away_makes_the_matching_unguided_at_once(tmp_path, clock):
    coord, ids = _sfm_fleet(tmp_path, clock, 1024.0, 8.0)
    clock.now += coord.LIVE_S + 1
    _ask(coord, ids, 8.0)  # the small one is here

    job = _sfm_job(coord, photos=500)

    assert _sfm_task(coord)[0]["guided"] == "off"
    assert _sfm_note(coord, job) == _GONE
    assert _ask(coord, ids, 8.0)["params"]["guided"] == "off"


def test_a_busy_big_node_is_waited_for(tmp_path, clock):
    coord, ids = _sfm_fleet(tmp_path, clock, 1024.0, 8.0)
    _sfm_job(coord, photos=500)
    first = _ask(coord, ids, 1024.0)

    job = _sfm_job(coord, photos=501)
    for _ in range(40):  # 13 minutes, the big node beating and the small one asking
        clock.now += 20
        coord.heartbeat(first["task_id"], ids[1024.0], _sha("n1024.0"))
        assert _ask(coord, ids, 8.0) is None

    assert _sfm_task(coord)[0]["guided"] == "required"
    assert _sfm_note(coord, job) is None


def test_a_big_node_that_dies_while_the_task_waits_is_given_up_after_the_bound(tmp_path, clock):
    coord, ids = _sfm_fleet(tmp_path, clock, 1024.0, 8.0)
    job = _sfm_job(coord, photos=500)
    before = _key(coord)
    clock.now += coord.LIVE_S + 1  # the big node is not heard from again
    assert _ask(coord, ids, 8.0) is None
    clock.now += coord.guided_wait_s - 1
    assert _ask(coord, ids, 8.0) is None
    assert _sfm_task(coord)[0]["guided"] == "required"

    clock.now += 2
    task = _ask(coord, ids, 8.0)

    assert task["params"]["guided"] == "off" and task["cache_key"] == _key(coord) != before
    assert task["need_gb"] <= 8.0
    assert _sfm_note(coord, job) == _GONE


def test_guided_that_the_studio_named_waits_and_names_the_node(tmp_path, clock):
    coord, ids = _sfm_fleet(tmp_path, clock, 1024.0, 8.0)
    job = _sfm_job(coord, photos=500, guided="required")
    clock.now += coord.LIVE_S + coord.guided_wait_s + 1
    assert _ask(coord, ids, 8.0) is None
    clock.now += coord.guided_wait_s + 1

    assert _ask(coord, ids, 8.0) is None
    assert _sfm_task(coord)[0]["guided"] == "required"
    stage = next(x for x in coord.job(job)["stages"] if x["stage"] == "sfm/colmap")
    assert stage["reason"].startswith("waiting: the thorough matching needs ")
    assert stage["reason"].endswith("; only n1024.0 has it, and it is not reachable")
