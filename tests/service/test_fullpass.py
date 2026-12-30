import hashlib
import io
import json
import threading
import time
import zipfile
from collections.abc import Callable

import httpx
import pytest
from fastapi.testclient import TestClient
from svc_helpers import (
    AUTH,
    HEADER,
    LiveServer,
    collect_events,
    depth_png,
    make_app,
    png_bytes,
    record,
    upload,
)

from recon import SERVER_PROTOCOL

API = "/api/v1"
SERVER = "http://recce.test:9000"
SERVER_TOKEN = "server-token"  # noqa: S105

PLY = (
    b"ply\nformat ascii 1.0\nelement vertex 3\nproperty float x\nproperty float y\n"
    b"property float z\nelement face 1\nproperty list uchar int vertex_indices\nend_header\n"
    b"0 0 0\n1 0 0\n0 1 0\n3 0 1 2\n"
)
DATASHEET = {
    "datasheet": 1,
    "kind": "full",
    "scale": {"state": "metric-from-priors", "statement": "Metres, from the phone's poses."},
    "coverage": {"surface_share": {"seen_well": 0.8}},
    "limits": ["000001.png sees only the floor.", "The ceiling is not seen."],
    "provenance": {"file": "/home/someone/private/path.json"},
    "georeference": {"lat": 1, "lon": 2},
}


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class FakeServer:
    """Contract 3 in memory: blobs, one job that runs then finishes, shares."""

    def __init__(self, job_state="done", mesh=PLY, textured: bytes | None = None) -> None:
        self.blobs: dict[str, bytes] = {}
        self.puts: list[str] = []
        self.jobs: list[dict] = []
        self.shares: list[dict] = []
        self.polls = 0
        self.cancels = 0
        # What the cancel route answers instead of cancelling, when set.
        self.cancel_answer: httpx.Response | None = None
        self.job_state = job_state
        self.mesh = mesh
        self.textured = textured
        self.sheet: dict | None = None  # None: DATASHEET
        # What sfm/colmap brought home, made from the job's body; None: no such output.
        self.cameras: Callable[[dict], bytes] | None = None
        self.rough: bytes | None = None

    def client(self, server: str, token: str) -> httpx.Client:
        return httpx.Client(
            transport=httpx.MockTransport(self.handle),
            base_url=server.rstrip("/") + "/server/v1/",
            headers={"Authorization": f"Bearer {token}"},
        )

    def _cancel(self) -> httpx.Response:
        self.cancels += 1
        if self.cancel_answer is not None:
            return self.cancel_answer
        if self.job_state != "done":
            self.job_state = "cancelled"
        return httpx.Response(200, json={"job_id": "sj-1", "state": self.job_state})

    def _early_answer(self) -> httpx.Response | None:
        """The job's answer while it is not done."""
        if self.job_state == "failed":
            return httpx.Response(200, json={"state": "failed", "error": "no gpu"})
        if self.job_state in ("running", "cancelled"):
            stage = {"stage": "mesh/tsdf", "state": self.job_state, "attempts": 1}
            body = {"state": self.job_state, "progress": 0.5, "stages": [stage]}
            return httpx.Response(200, json=body)
        if self.polls < 3:
            return httpx.Response(200, json={"state": "running", "progress": 0.5})
        return None

    def _extras(self) -> dict[str, str]:
        """The outputs beyond the mesh and the datasheet."""
        made = {
            "mesh_textured": self.textured,
            "sfm_cameras": None if self.cameras is None else self.cameras(self.jobs[0]),
            "rough_ply": self.rough,
        }
        out = {name: sha(data) for name, data in made.items() if data is not None}
        self.blobs |= {sha(data): data for data in made.values() if data is not None}
        return out

    def handle(self, request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == f"Bearer {SERVER_TOKEN}"
        path = request.url.path.removeprefix("/server/v1/")
        if path == "health":
            health = {"ok": True, "name": "recce", "version": "0", "protocol": SERVER_PROTOCOL}
            return httpx.Response(200, json=health)
        if path.startswith("blobs/"):
            key = path.removeprefix("blobs/")
            if request.method == "HEAD":
                return httpx.Response(200 if key in self.blobs else 404)
            if request.method == "PUT":
                assert sha(request.content) == key, "the store refuses a different hash"
                self.blobs[key] = request.content
                self.puts.append(key)
                return httpx.Response(201)
            return httpx.Response(200, content=self.blobs[key])
        if path == "jobs" and request.method == "POST":
            self.jobs.append(json.loads(request.content))
            return httpx.Response(200, json={"job_id": "sj-1"})
        if path == "jobs/sj-1/cancel":
            return self._cancel()
        if path == "jobs/sj-1":
            self.polls += 1
            if early := self._early_answer():
                return early
            mesh_sha = sha(self.mesh)
            sheet = json.dumps(self.sheet or DATASHEET).encode()
            self.blobs[mesh_sha], self.blobs[sha(sheet)] = self.mesh, sheet
            outputs = {"mesh": mesh_sha, "datasheet": sha(sheet)}
            outputs |= self._extras()
            return httpx.Response(200, json={"state": "done", "progress": 1, "outputs": outputs})
        if path == "shares":
            self.shares.append(json.loads(request.content))
            return httpx.Response(200, json={"share_id": "s" * 22, "url": f"/s/{'s' * 22}/"})
        return httpx.Response(404)


def wait_for(client, project, job_id, want=("done", "failed", "cancelled"), timeout=30):
    # The limit is only how long to wait; it returns the moment the job settles. Under several
    # parallel `make check` runs the catalog's writes stalled for seconds on btrfs (2026-12-23),
    # and test_jobs_list_and_stages timed out at 10 s with the job at progress 1.0.
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        job = client.get(f"{API}/projects/{project}/jobs/{job_id}").json()
        if job["state"] in want:
            return job
        time.sleep(0.02)
    raise AssertionError(f"job did not settle: {job}")


@pytest.fixture
def fake():
    return FakeServer()


@pytest.fixture
def fclient(tmp_path, fake):
    app = make_app(tmp_path, server_client_factory=fake.client, poll_interval_s=0.01)
    with TestClient(app, headers=AUTH) as c:
        yield c


@pytest.fixture
def filled(fclient):
    pid = fclient.post(f"{API}/projects", json={"name": "Room"}).json()["id"]
    run = fclient.post(f"{API}/projects/{pid}/runs", json={"manifest": HEADER}).json()["run_id"]
    for i in (1, 2, 3):
        assert upload(fclient, pid, run, i).status_code == 202
    return pid


def link(client, server=SERVER, token=SERVER_TOKEN):
    """Link the Studio to the server, as a person does before a first pass."""
    got = client.post(f"{API}/server", json={"server": server, "token": token})
    assert got.status_code == 200, got.text


def start(client, pid):
    link(client)
    resp = client.post(f"{API}/projects/{pid}/full-pass", json={})
    assert resp.status_code == 200, resp.text
    return resp.json()["job_id"]


def test_full_pass_sends_depth_and_poses_never_the_photographs(fclient, filled, fake):
    job_id = start(fclient, filled)
    job = wait_for(fclient, filled, job_id)
    assert job["state"] == "done" and job["progress"] == 1.0
    assert job["result"]["scale_state"] == "metric-from-priors"

    body = fake.jobs[0]
    assert body["kind"] == "full_pass" and body["recipe"] == "e2e-1"
    assert body["params"] == {
        "min_confidence": 1,
        "products": ["mesh_textured"],
        "workflow": {"id": "iphone", "version": 1},
    }
    inputs = body["inputs"]
    assert set(inputs) == {
        "intrinsics",
        "poses",
        "depth",
        "confidence",
        "preview",
        "solve",
        "working_images",
        "items",
        "omitted",
    }
    assert len(inputs["depth"]) == 3 and len(inputs["confidence"]) == 3
    # The mesh is coloured from working copies (amendment 3): JPEGs, never the bytes as taken.
    assert len(inputs["working_images"]) == 3
    for w in inputs["working_images"]:
        assert fake.blobs[w["sha256"]][:3] == b"\xff\xd8\xff"
    intrinsics = json.loads(fake.blobs[inputs["intrinsics"]])
    assert intrinsics[0]["fx"] == 50.0 and intrinsics[0]["width"] == 64
    poses = json.loads(fake.blobs[inputs["poses"]])
    assert poses[0]["direction"] == "camera_to_world"
    assert poses[0]["position"] == {"x": 1.0, "y": 0.0, "z": 0.0}
    assert json.loads(fake.blobs[inputs["preview"]])["scale_state"] == "metric-from-priors"
    assert not any(sha(png_bytes((i * 7 % 255, 20, 30))) in fake.blobs for i in (1, 2, 3))


def test_full_pass_uploads_only_what_the_server_lacks(fclient, filled, fake):
    fake.blobs[sha(depth_png())] = depth_png()  # the server already has the depth image
    wait_for(fclient, filled, start(fclient, filled))
    assert sha(depth_png()) not in fake.puts
    assert sha(depth_png(2)) in fake.puts


def test_outputs_are_stored_in_the_project_and_served(fclient, filled, tmp_path):
    job = wait_for(fclient, filled, start(fclient, filled))
    mesh = job["result"]["mesh"]
    assert mesh.startswith("recce/reconstructions/rec-") and "/products/" in mesh
    served = fclient.get(f"{API}/projects/{filled}/files/{mesh}")
    assert served.status_code == 200 and served.content == PLY
    sheet = fclient.get(f"{API}/projects/{filled}/datasheet").json()
    assert sheet["kind"] == "full" and sheet["scale"]["state"] == "metric-from-priors"
    # A page opened later finds the mesh by the product's path.
    product = next(p for p in sheet["products"] if p["kind"] == "mesh")
    again = fclient.get(f"{API}/projects/{filled}/files/{product['path']}")
    assert again.status_code == 200 and again.content == PLY


def test_files_route_serves_only_products(fclient, filled):
    job = wait_for(fclient, filled, start(fclient, filled))
    rec = job["result"]["reconstruction"]
    base = f"{API}/projects/{filled}/files"
    refused = [
        "project.json",
        "recce/project.json",
        "recce/catalog.sqlite3",
        f"recce/reconstructions/{rec}/datasheet.json",
        f"recce/reconstructions/{rec}/products",
        "runs",
        "../../../etc/passwd",
        f"recce/reconstructions/{rec}/products/../datasheet.json",
        f"recce/reconstructions/{rec}/products/%2e%2e/datasheet.json",
        f"recce/reconstructions/{rec}/products/..%2f..%2f..%2fproject.json",
        "/etc/passwd",
    ]
    for path in refused:
        resp = fclient.get(f"{base}/{path}")
        assert resp.status_code in (404, 400), (path, resp.status_code)
    runs = list((fclient.app.state.store.get(filled).path / "runs").glob("*/images/*"))
    original = runs[0].relative_to(fclient.app.state.store.get(filled).path)
    assert fclient.get(f"{base}/{original}").status_code == 404
    assert TestClient(fclient.app).get(f"{base}/{job['result']['mesh']}").status_code == 401


def test_job_status_events_reach_the_stream(tmp_path, fake):
    app = make_app(tmp_path, server_client_factory=fake.client, poll_interval_s=0.01)
    with LiveServer(app) as live:
        # httpx's default 5 s timed out on a project create under parallel load (2026-12-23).
        http = httpx.Client(base_url=f"{live.url}{API}", headers=AUTH, timeout=30)
        pid = http.post("/projects", json={"name": "J"}).json()["id"]
        run = http.post(f"/projects/{pid}/runs", json={"manifest": HEADER}).json()["run_id"]
        http.post(
            f"/projects/{pid}/runs/{run}/photos",
            files={"image": ("1.png", png_bytes(), "image/png")},
            data={"meta": json.dumps(record(1))},
        )
        app.state.drain(pid)
        events, ready, done = collect_events(
            f"{live.url}{API}/projects/{pid}/events", 3, timeout=10
        )
        assert ready.wait(5)
        linked = {"server": SERVER, "token": SERVER_TOKEN}
        assert http.post("/server", json=linked).status_code == 200
        http.post(f"/projects/{pid}/full-pass", json={})
        assert done.wait(10) or events
        states = [e[1]["state"] for e in events if e[0] == "job_status"]
        assert states[0] == "running"
        http.close()


def test_a_failed_server_job_fails_ours_with_the_reason(tmp_path):
    fake = FakeServer(job_state="failed")
    app = make_app(tmp_path, server_client_factory=fake.client, poll_interval_s=0.01)
    with TestClient(app, headers=AUTH) as c:
        pid = c.post(f"{API}/projects", json={"name": "F"}).json()["id"]
        run = c.post(f"{API}/projects/{pid}/runs", json={"manifest": HEADER}).json()["run_id"]
        upload(c, pid, run, 1)
        job = wait_for(c, pid, start(c, pid))
        assert job["state"] == "failed" and "no gpu" in job["error"]
        # A failed job leaves the project free to try again.
        assert c.post(f"{API}/projects/{pid}/full-pass", json={}).status_code == 200


def test_full_pass_refusals(fclient):
    pid = fclient.post(f"{API}/projects", json={"name": "Empty"}).json()["id"]
    link(fclient)
    assert fclient.post(f"{API}/projects/{pid}/full-pass", json={}).status_code == 409
    bad = {"server": "ftp://x", "token": "t"}
    assert fclient.post(f"{API}/server", json=bad).status_code == 422
    assert fclient.get(f"{API}/projects/{pid}/jobs/job-nope").status_code == 404


def test_share_publishes_a_data_only_bundle(fclient, filled, fake):
    assert fclient.post(f"{API}/projects/{filled}/shares", json={}).status_code == 409
    wait_for(fclient, filled, start(fclient, filled))
    resp = fclient.post(f"{API}/projects/{filled}/shares", json={"kind": "anonymous"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["url"] == f"{SERVER}/s/{'s' * 22}/"
    posted = fake.shares[0]
    assert posted["kind"] == "anonymous"
    bundle = zipfile.ZipFile(io.BytesIO(fake.blobs[posted["bundle"]]))
    assert sorted(bundle.namelist()) == ["about.json", "mesh.glb"]
    assert bundle.read("mesh.glb")[:4] == b"glTF"  # the PLY was converted
    about = json.loads(bundle.read("about.json"))
    assert about == {
        "scale": {"statement": "Metres, from the phone's poses."},
        "coverage": {"surface_share": {"seen_well": 0.8}},
        "limits": ["photo 1 sees only the floor.", "The ceiling is not seen."],
    }
    text = json.dumps(about)
    assert "private" not in text and "georeference" not in text and ".png" not in text


def test_share_refuses_other_kinds_and_an_unusable_mesh(tmp_path):
    fake = FakeServer(mesh=b"not a mesh at all")
    app = make_app(tmp_path, server_client_factory=fake.client, poll_interval_s=0.01)
    with TestClient(app, headers=AUTH) as c:
        pid = c.post(f"{API}/projects", json={"name": "S"}).json()["id"]
        run = c.post(f"{API}/projects/{pid}/runs", json={"manifest": HEADER}).json()["run_id"]
        upload(c, pid, run, 1)
        wait_for(c, pid, start(c, pid))
        assert c.post(f"{API}/projects/{pid}/shares", json={"kind": "protected"}).status_code == 422
        assert c.post(f"{API}/projects/{pid}/shares", json={}).status_code == 422


def test_an_unexpected_error_fails_the_job_rather_than_leaving_it_running(tmp_path, monkeypatch):
    # A locked catalog raised sqlite3.OperationalError, which the job thread did not catch: the
    # thread died and the job read "running" at progress 1.0 for ever (2026-12-23).
    import sqlite3

    import recon.service.fullpass as fp

    def locked(*a, **kw):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(fp, "_store_outputs", locked)
    fake = FakeServer()
    app = make_app(tmp_path, server_client_factory=fake.client, poll_interval_s=0.01)
    with TestClient(app, headers=AUTH) as c:
        pid = c.post(f"{API}/projects", json={"name": "L"}).json()["id"]
        run = c.post(f"{API}/projects/{pid}/runs", json={"manifest": HEADER}).json()["run_id"]
        upload(c, pid, run, 1)
        job = wait_for(c, pid, start(c, pid))
        assert job["state"] == "failed" and "database is locked" in job["error"]


def test_a_textured_mesh_is_kept_as_a_product_and_shared(fclient, filled, fake):
    fake.textured = b"glTF" + b"\0" * 60  # stands in for a GLB carrying crops of the photographs
    job = wait_for(fclient, filled, start(fclient, filled))
    textured = job["result"]["mesh_textured"]
    assert textured.endswith("/products/mesh_textured.glb")
    assert fclient.get(f"{API}/projects/{filled}/files/{textured}").content == fake.textured
    sheet = fclient.get(f"{API}/projects/{filled}/datasheet").json()
    kinds = {p["kind"]: p["path"] for p in sheet["products"]}
    assert kinds["mesh_textured"] == textured and kinds["mesh"] != textured
    resp = fclient.post(f"{API}/projects/{filled}/shares", json={"kind": "anonymous"})
    assert resp.status_code == 200, resp.text
    bundle = zipfile.ZipFile(io.BytesIO(fake.blobs[fake.shares[0]["bundle"]]))
    assert bundle.read("mesh.glb") == fake.textured


def test_the_advice_route_answers_for_a_project_and_checks_the_kind(fclient, filled):
    got = fclient.get(f"{API}/projects/{filled}/advice")
    assert got.status_code == 200 and {"kind", "summary", "items"} <= set(got.json())
    assert fclient.get(f"{API}/projects/{filled}/advice?kind=drone").json()["kind"] == "drone"
    assert fclient.get(f"{API}/projects/{filled}/advice?kind=submarine").status_code == 422


def test_the_saved_server_and_its_nodes(tmp_path):
    """The default Recce server (mode 600), the node view and the actions relayed to it."""
    import os

    seen = []

    def handle(request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/server/v1/")
        seen.append((request.method, path))
        if path == "health":
            return httpx.Response(
                200, json={"ok": True, "name": "dev-server", "protocol": 2, "version": "1.2.3"}
            )
        if path == "nodes":
            node = {"id": "abc", "name": "x3", "state": "idle"}
            view = {"nodes": [node], "queue": [], "offered_stages": ["mesh/tsdf"]}
            return httpx.Response(200, json=view)
        if path in ("nodes/abc/pause", "nodes/abc/resume"):
            return httpx.Response(200, json={"node": "abc"})
        if path == "nodes/abc" and request.method == "DELETE":
            return httpx.Response(200, json={"unpaired": True})
        return httpx.Response(404)

    stand_in = "not-a-real-token"

    def factory(server, token):
        assert token == stand_in
        return httpx.Client(transport=httpx.MockTransport(handle), base_url=server + "/server/v1/")

    app = make_app(tmp_path, server_client_factory=factory)
    with TestClient(app, headers=AUTH) as c:
        assert c.get(f"{API}/server").json() == {"server": None}
        assert c.get(f"{API}/nodes").json()["servers"] == []
        body = {"server": "http://srv:8711/", "token": stand_in}
        saved = c.post(f"{API}/server", json=body).json()
        assert saved == {
            "server": "http://srv:8711",
            "reachable": True,
            "name": "dev-server",
            "version": "1.2.3",
        }
        stored = tmp_path / "home" / "server.json"
        assert oct(os.stat(stored).st_mode & 0o777) == "0o600"
        assert c.get(f"{API}/nodes").json()["servers"][0]["nodes"][0]["name"] == "x3"
        assert c.post(f"{API}/nodes/abc/pause").status_code == 200
        assert c.post(f"{API}/nodes/abc/reboot").status_code == 404
        assert c.delete(f"{API}/nodes/abc").json() == {"unpaired": True}
        assert ("POST", "nodes/abc/pause") in seen and ("DELETE", "nodes/abc") in seen


def test_a_full_pass_needs_a_linked_server(fclient, filled):
    assert fclient.post(f"{API}/projects/{filled}/full-pass", json={}).status_code == 409
    link(fclient)
    job = wait_for(
        fclient,
        filled,
        fclient.post(f"{API}/projects/{filled}/full-pass", json={}).json()["job_id"],
    )
    assert job["state"] == "done"


def test_a_restarted_studio_follows_its_running_job_again(tmp_path, fake):
    """The Studio stopped mid-pass (2026-12-24): a new one picks the job up by the server's id
    and stores its outputs; one it cannot follow fails with the reason."""
    app = make_app(tmp_path, server_client_factory=fake.client, poll_interval_s=0.01)
    with TestClient(app, headers=AUTH) as c:
        pid = c.post(f"{API}/projects", json={"name": "Room"}).json()["id"]
        c.post(f"{API}/server", json={"server": SERVER, "token": SERVER_TOKEN})
        store = app.state.store
        project = store.get(pid)
        followed = project.create_job("full_pass", SERVER)
        project.set_server_job(followed, "sj-1")
        orphan = project.create_job("full_pass", "http://elsewhere:1")
    again = make_app(tmp_path, server_client_factory=fake.client, poll_interval_s=0.01)
    with TestClient(again, headers=AUTH) as c:
        job = wait_for(c, pid, followed)
        assert job["state"] == "done" and job["result"]["mesh"].endswith("mesh.ply")
        lost = c.get(f"{API}/projects/{pid}/jobs/{orphan}").json()
        assert lost["state"] == "failed" and "restarted" in lost["error"]


def test_without_depth_the_dense_mesh_stands_in_for_the_textured_one(monkeypatch, tmp_path):
    from recon.service import fullpass as fp

    posted = {}

    def no_depth(project, client, snapshot, publish):
        return {"intrinsics": "x", "poses": "y", "depth": [], "confidence": [],
                "working_images": [{"photo_id": "a.jpg", "sha256": "z"}]}  # fmt: skip

    class Client:
        def post(self, path, json):
            posted.update(json)
            return httpx.Response(500)

    monkeypatch.setattr(fp, "job_inputs", no_depth)
    for asked, sent in ((["mesh_textured"], ["mesh_dense"]),
                        (["mesh_textured", "splat"], ["splat"])):  # fmt: skip
        with pytest.raises(fp.ServerError):
            fp.run_full_pass(None, Client(), {}, lambda *a: None, products=asked)  # type: ignore[arg-type]
        assert posted["params"]["products"] == sent


def test_a_photo_only_pass_keeps_its_dense_mesh_as_the_mesh(tmp_path):
    """Without depth there is no fused mesh: the dense mesh is the project's mesh (the no-LiDAR desk
    finished every stage and the Studio failed it, 2026-12-24)."""
    from recon.project import ProjectStore
    from recon.service import fullpass as fp

    dense, sheet = b"glTF-dense", json.dumps(DATASHEET).encode()
    blobs = {sha(dense): dense, sha(sheet): sheet}
    client = httpx.Client(
        transport=httpx.MockTransport(
            lambda r: httpx.Response(200, content=blobs[r.url.path.split("/")[-1]])
        ),
        base_url="http://s/server/v1/",
    )
    project = ProjectStore(tmp_path).create("Desk, no LiDAR")
    got = fp._store_outputs(
        project, client, {"outputs": {"mesh_dense_glb": sha(dense), "datasheet": sha(sheet)}}
    )
    assert got["mesh"].endswith("products/mesh.glb") and got["mesh_dense"].endswith(
        "products/mesh_dense.glb"
    )
    assert (project.path / got["mesh"]).read_bytes() == dense
    with pytest.raises(fp.ServerError):
        fp._store_outputs(project, client, {"outputs": {"datasheet": sha(sheet)}})


def test_a_photo_only_passs_two_mesh_names_are_one_file_and_one_product(client, project, app):
    """`mesh.glb` and `mesh_dense.glb` of a pass without depth are the same bytes: the Studio
    downloaded 303 MB twice to open one (2026-12-27)."""
    from recon.service import fullpass as fp

    dense = b"glTF" + bytes(100_000)
    listed = {"kind": "mesh_dense", "file": "products/mesh_dense.glb", "sha256": sha(dense)}
    sheet = json.dumps(DATASHEET | {"products": [listed]}).encode()
    blobs = {sha(dense): dense, sha(sheet): sheet}
    served = httpx.Client(
        transport=httpx.MockTransport(
            lambda r: httpx.Response(200, content=blobs[r.url.path.split("/")[-1]])
        ),
        base_url="http://s/server/v1/",
    )
    kept = app.state.store.get(project)
    got = fp._store_outputs(
        kept, served, {"outputs": {"mesh_dense_glb": sha(dense), "datasheet": sha(sheet)}}
    )

    shown = client.get(f"{API}/projects/{project}/datasheet").json()
    products = {p["kind"]: p for p in shown["products"]}
    assert products["mesh"]["same_as"] == "mesh_dense"
    assert "same_as" not in products["mesh_dense"]

    plain, again = (kept.path / got[k] for k in ("mesh", "mesh_dense"))
    assert plain.read_bytes() == again.read_bytes() == dense
    # Both names, the bytes of one: what is saved is the whole second copy.
    assert plain.stat().st_ino == again.stat().st_ino and plain.stat().st_nlink == 2


def test_a_dropped_connection_is_retried_not_fatal(tmp_path, monkeypatch):
    """One connection reset failed a Studio job while its server job ran on (the ETH3D kicker
    pass, 2026-12-24). Polls and blob calls retry; a job is still posted once."""
    from recon.project import ProjectStore
    from recon.service import fullpass as fp

    monkeypatch.setattr(fp, "RETRY_DELAYS", (0, 0, 0))
    fake = FakeServer()
    drops = {"jobs/sj-1": 2, "blobs": 1}

    def flaky(request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/server/v1/")
        key = "blobs" if path.startswith("blobs/") else path
        if drops.get(key):
            drops[key] -= 1
            raise httpx.ReadError("[Errno 54] Connection reset by peer", request=request)
        return fake.handle(request)

    client = httpx.Client(
        transport=httpx.MockTransport(flaky), base_url=SERVER + "/server/v1/",
        headers={"Authorization": f"Bearer {SERVER_TOKEN}"},
    )  # fmt: skip
    project = ProjectStore(tmp_path).create("Kicker")
    assert fp.put_blob(client, b"photo") == sha(b"photo")
    fake.jobs.append({})
    got = fp.follow_job(project, client, "sj-1", lambda *a: None, poll_interval_s=0)
    assert got["mesh"].endswith("mesh.ply") and drops == {"jobs/sj-1": 0, "blobs": 0}

    always = httpx.Client(
        transport=httpx.MockTransport(
            lambda r: (_ for _ in ()).throw(httpx.ReadError("down", request=r))
        ),
        base_url="http://s/",
    )
    # A server that stays away is not a failed job: the job says it is not followed, and the
    # asking goes on until a person ends it.
    said: list = []

    def enough():
        if said:
            raise fp.JobCancelledError("enough")

    with pytest.raises(fp.JobCancelledError):
        fp.follow_job(
            project, always, "sj-1", lambda *a: None, silent_s=0, sleep=lambda s: None,
            check=enough, on_silent=said.append,
        )  # fmt: skip
    assert said == [fp.NOT_FOLLOWED]


def test_the_model_export_is_a_zip_of_the_asked_formats(fclient, filled, fake):
    """After a full pass the model exports for other tools and a printer (recon.export)."""
    import io
    import zipfile

    import trimesh

    pid = filled
    url = f"{API}/projects/{pid}/model-export"
    assert fclient.get(url).status_code == 409  # no full pass yet
    fake.mesh = trimesh.creation.box(extents=(2, 1, 0.5)).export(file_type="glb")
    assert wait_for(fclient, pid, start(fclient, pid))["state"] == "done"
    assert fclient.get(url + "?formats=dwg").status_code == 422
    got = fclient.get(url + "?formats=obj,stl&size_mm=80&fill=enclosed")
    assert got.status_code == 200 and got.headers["content-type"] == "application/zip"
    report = json.loads(got.headers["x-recce-export"])
    assert report["print"]["watertight"] and max(report["print"]["size_mm"]) == 80.0
    names = zipfile.ZipFile(io.BytesIO(got.content)).namelist()
    assert any(n.endswith(".obj") for n in names) and any(n.endswith(".stl") for n in names)


def settled(job_id, timeout=30):
    """The job's thread has ended."""
    deadline = time.monotonic() + timeout
    while any(t.name == f"fullpass-{job_id}" for t in threading.enumerate()):
        assert time.monotonic() < deadline, "the job thread did not end"
        time.sleep(0.02)


def until(what, timeout=30):
    deadline = time.monotonic() + timeout
    while not what():
        assert time.monotonic() < deadline, "did not happen"
        time.sleep(0.02)


def cancel(client, pid, job_id):
    return client.post(f"{API}/projects/{pid}/jobs/{job_id}/cancel")


def notice_kinds(client):
    return [n["kind"] for n in client.app.state.notices.list(50)["notices"]]


def test_cancelling_a_running_job_cancels_it_on_the_server(fclient, filled, fake):
    fake.job_state = "running"
    job_id = start(fclient, filled)
    until(lambda: fake.polls >= 2)

    got = cancel(fclient, filled, job_id)
    assert got.status_code == 200 and got.json() == {"job_id": job_id, "state": "cancelled"}
    assert fake.cancels == 1
    settled(job_id)
    job = fclient.get(f"{API}/projects/{filled}/jobs/{job_id}").json()
    assert job["state"] == "cancelled" and job["error"] == "Cancelled on request"
    assert [st["state"] for st in job["stages"]] == ["cancelled"]
    assert "job_failed" not in notice_kinds(fclient)
    # The project is free for the next pass.
    fake.job_state = "done"
    assert wait_for(fclient, filled, start(fclient, filled))["state"] == "done"


def test_cancelling_during_the_upload_posts_no_job(fclient, filled, fake):
    uploading, release = threading.Event(), threading.Event()
    handle = fake.handle

    def slow(request):
        if request.method == "PUT":
            uploading.set()
            assert release.wait(20)
        return handle(request)

    fake.handle = slow
    job_id = start(fclient, filled)
    assert uploading.wait(20)
    assert cancel(fclient, filled, job_id).json()["state"] == "cancelled"
    release.set()
    settled(job_id)
    assert fake.jobs == [] and fake.cancels == 0
    assert fclient.get(f"{API}/projects/{filled}/jobs/{job_id}").json()["state"] == "cancelled"
    assert "job_failed" not in notice_kinds(fclient)


def test_cancelling_while_the_job_is_being_posted_cancels_it_on_the_server(fclient, filled, fake):
    fake.job_state = "running"
    posting, release = threading.Event(), threading.Event()
    handle = fake.handle

    def slow(request):
        if request.method == "POST" and request.url.path.endswith("/jobs"):
            posting.set()
            assert release.wait(20)
        return handle(request)

    fake.handle = slow
    job_id = start(fclient, filled)
    assert posting.wait(20)
    assert cancel(fclient, filled, job_id).json()["state"] == "cancelled"
    release.set()
    settled(job_id)
    assert fake.cancels == 1 and fake.polls == 0
    assert fclient.get(f"{API}/projects/{filled}/jobs/{job_id}").json()["state"] == "cancelled"


def test_a_job_cancelled_on_the_server_ends_ours_as_cancelled(fclient, filled, fake):
    fake.job_state = "cancelled"
    job_id = start(fclient, filled)
    job = wait_for(fclient, filled, job_id)
    settled(job_id)
    assert job["state"] == "cancelled" and job["error"] == "Cancelled on the Recce server"
    assert "job_failed" not in notice_kinds(fclient)


def test_a_server_that_does_not_cancel_leaves_the_job_running(fclient, filled, fake):
    fake.job_state = "running"
    job_id = start(fclient, filled)
    until(lambda: fake.polls >= 1)
    url = f"{API}/projects/{filled}/jobs/{job_id}"
    # An older server has no such route; its 404 is not "the job is gone".
    fake.cancel_answer = httpx.Response(404, json={"detail": "Not Found"})
    assert cancel(fclient, filled, job_id).status_code == 502
    assert fclient.get(url).json()["state"] == "running"
    fake.cancel_answer = httpx.Response(404, json={"detail": "no such job"})
    assert cancel(fclient, filled, job_id).json()["state"] == "cancelled"
    settled(job_id)
    assert fclient.get(url).json()["state"] == "cancelled"


def test_cancelling_a_finished_or_unknown_job(fclient, filled, fake):
    job_id = start(fclient, filled)
    wait_for(fclient, filled, job_id)
    assert cancel(fclient, filled, job_id).json() == {"job_id": job_id, "state": "done"}
    assert fake.cancels == 0
    assert cancel(fclient, filled, "job-nope").status_code == 404


def test_a_stored_pass_records_the_jobs_and_the_server_that_made_it(fclient, filled, tmp_path):
    job_id = start(fclient, filled)
    assert wait_for(fclient, filled, job_id)["state"] == "done"

    (path,) = tmp_path.rglob("reconstructions/rec-*/made_with.json")
    (servers_file,) = tmp_path.rglob("servers.json")
    (linked,) = json.loads(servers_file.read_text())["servers"]
    expected = {
        "studio_job": job_id,
        "server_job": "sj-1",
        "server": {"id": linked["id"]},
    }
    made = json.loads(path.read_text())
    assert made["job"] == expected and "versions" in made
    assert SERVER_TOKEN not in path.read_text()
    assert fclient.get(f"{API}/projects/{filled}/datasheet").json()["job"] == expected

    del made["job"]  # a pass stored before this was recorded
    path.write_text(json.dumps(made))
    got = fclient.get(f"{API}/projects/{filled}/datasheet")
    assert got.status_code == 200 and "job" not in got.json()


@pytest.mark.parametrize("named", ["its own", "another's", None])
def test_a_rough_surface_is_kept_when_it_is_the_one_the_datasheet_names(
    tmp_path, fclient, filled, fake, named
):
    """It is no product: a pass without one, or with one that is not the one named, stands."""
    surface = b"a rough surface"
    fake.rough = surface
    listed = {"its own": sha(surface), "another's": sha(b"another"), None: None}[named]
    fake.sheet = DATASHEET | ({"rough": {"file": "rough.ply", "sha256": listed}} if listed else {})
    job = wait_for(fclient, filled, start(fclient, filled))
    assert job["state"] == "done", job
    kept = list(tmp_path.rglob("products/rough.ply"))
    if named == "another's":
        assert kept == []
    else:
        assert [p.read_bytes() for p in kept] == [surface]
