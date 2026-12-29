"""What the Studio decides about a pass: what no node can hold, how long it follows a job, what it
brings home from a job with a failed extra, when a pass is out of date, and a true-size export."""

import json

import httpx
import pytest
from fastapi.testclient import TestClient
from svc_helpers import AUTH, make_app
from test_fullpass import SERVER, FakeServer, link, wait_for
from test_points import API, PHOTOS_ONLY, Farm, full, project, sheet_of, start

from recon.project import ProjectStore
from recon.service import fullpass as fp
from recon.service import products


@pytest.fixture
def farm(tmp_path):
    return Farm(tmp_path)


@pytest.fixture
def studio(tmp_path, farm):
    app = make_app(tmp_path / "studio", server_client_factory=farm.client, poll_interval_s=0.01)
    with TestClient(app, headers=AUTH) as c:
        yield c


def _node(name, stages, memory_gb):
    return {"name": name, "state": "idle", "stages": stages, "memory_gb": memory_gb}


BOTH = ["sfm/colmap", "mesh/openmvs", "splat/brush"]


def test_an_extra_no_node_has_the_memory_for_is_left_out():
    """400 photographs with depth: the dense mesh needs 12 GB, the splat 16.5 GB."""
    view = {"nodes": [_node("x3", BOTH, 16), _node("dgx", BOTH, 16)]}
    size = (400, 1600, 1600 * 1200)
    wanted = ["mesh_textured", "mesh_dense", "splat"]
    kept, params, said = products.leave_out(wanted, {"splat_steps": 1000}, view, size)
    assert kept == ["mesh_textured", "mesh_dense"] and params == {}
    assert said == ["No splat: no render node here has the 16.5 GB it needs"]
    view["nodes"][1]["memory_gb"] = None  # unknown: not ruled out
    assert products.leave_out(wanted, {}, view, size)[0] == wanted


def test_extras_go_when_only_they_need_a_camera_model_nothing_can_hold():
    view = {"nodes": [_node("x3", ["sfm/colmap"], 8), _node("dgx", ["splat/brush"], 64)]}
    size = (1000, 1600, 1600 * 1200)
    kept, _, said = products.leave_out(["mesh_textured", "splat"], {}, view, size)
    assert kept == ["mesh_textured"]
    assert said == ["No splat: the camera model needs 13.4 GB and no render node here has it"]


def test_a_required_stage_too_large_for_every_node_is_said_with_the_numbers():
    view = {"nodes": [_node("x3", ["sfm/colmap", "mesh/openmvs"], 24)]}
    size = (500, 3200, 3200 * 2400)
    said = products.too_large(["mesh_dense"], False, {}, view, size)
    assert said == (
        "The mesh needs about 45 GB for 500 photographs; the largest node here has 24 GB. The"
        " cameras alone fit: run them with the workflow Cameras only."
    )
    assert products.too_large(["mesh_dense"], False, {}, view, (100, 3200, 3200 * 2400)) is None
    # Nothing linked that has the stage: the server says that, not this.
    assert products.too_large(["mesh_dense"], False, {}, {"nodes": []}, size) is None
    # A node the workflow does not name cannot hold it for this pass.
    view["nodes"].append(_node("dgx", ["mesh/openmvs"], 128))
    assert products.too_large(["mesh_dense"], False, {}, view, size) is None
    named = {"targets": {"mesh/openmvs": ["x3"]}}
    assert products.too_large(["mesh_dense"], False, named, view, size)


def test_a_pass_no_node_can_hold_is_refused_before_it_starts(studio, farm):
    farm.node("x3", PHOTOS_ONLY, memory_gb=2)
    pid, _ = project(studio, "camera")
    r = start(studio, pid)
    assert r.status_code == 409, r.text
    assert r.json()["detail"] == (
        "The mesh needs about 5 GB for 3 photographs; the largest node here has 2 GB. The cameras"
        " alone fit: run them with the workflow Cameras only."
    )
    assert studio.get(f"{API}/projects/{pid}/jobs").json() == []


class Silent:
    """A server that does not answer for a while, then reports the job running and then done."""

    def __init__(self, clock, silent_for):
        self.clock, self.silent_for, self.polls = clock, silent_for, 0

    def get(self, path, **kw):
        request = httpx.Request("GET", SERVER + "/" + path)
        if self.clock[0] < self.silent_for:
            raise httpx.ConnectError("down", request=request)
        self.polls += 1
        state = "done" if self.clock[0] > 2 * self.silent_for else "running"
        return httpx.Response(200, json={"state": state, "progress": 0.5}, request=request)


def test_a_job_is_followed_however_long_it_runs_and_through_silence(tmp_path, monkeypatch):
    clock = [0.0]

    def sleep(seconds):
        clock[0] += max(seconds, 600)

    monkeypatch.setattr(fp, "_store_outputs", lambda *a: {"reconstruction": "rec-1"})
    notes, states = [], []
    project_ = ProjectStore(tmp_path).create("Long")
    got = fp.follow_job(
        project_,
        Silent(clock, 30 * 3600),
        "sj-1",
        lambda state, *a: states.append(state),
        clock=lambda: clock[0],
        sleep=sleep,
        on_silent=notes.append,
    )
    assert got == {"reconstruction": "rec-1"} and clock[0] > 60 * 3600
    assert notes == [fp.NOT_FOLLOWED, None] and set(states) == {"running"}


@pytest.fixture
def fake():
    return FakeServer()


@pytest.fixture
def fclient(tmp_path, fake):
    app = make_app(tmp_path / "f", server_client_factory=fake.client, poll_interval_s=0.01)
    with TestClient(app, headers=AUTH) as c:
        yield c


def _filled(client, depth=True):
    pid, _ = project(client, "iphone", depth=depth)
    return pid


def test_a_job_the_studio_gives_up_on_is_cancelled_on_the_server(fclient, fake):
    fake.job_state = "lost"
    real = fake.handle

    def handle(request):
        if request.url.path.endswith("/jobs/sj-1"):
            return httpx.Response(400, json={"detail": "no"})
        return real(request)

    fake.handle = handle
    pid = _filled(fclient)
    link(fclient)
    job_id = fclient.post(f"{API}/projects/{pid}/full-pass", json={}).json()["job_id"]
    assert wait_for(fclient, pid, job_id)["state"] == "failed"
    assert fake.cancels == 1


def test_extras_are_named_only_to_a_server_that_takes_them(fclient, fake):
    features: list = []
    real = fake.handle

    def handle(request):
        if request.url.path.endswith("/health"):
            body = {"ok": True, "features": features}
            return httpx.Response(200, json=body)
        return real(request)

    fake.handle = handle
    pid = _filled(fclient)
    link(fclient)
    for said in ([], ["extras"]):
        features[:] = said
        fake.polls = 0
        body = {"products": ["mesh_textured", "mesh_dense", "splat"]}
        job_id = fclient.post(f"{API}/projects/{pid}/full-pass", json=body).json()["job_id"]
        wait_for(fclient, pid, job_id)
    assert "extras" not in fake.jobs[0]["params"]
    assert fake.jobs[1]["params"]["extras"] == ["mesh/openmvs", "splat/brush"]


def test_a_failed_extra_comes_home_named_with_its_error(fclient, fake):
    real = fake.handle

    def handle(request):
        answer = real(request)
        if request.url.path.endswith("/jobs/sj-1") and request.method == "GET":
            job = json.loads(answer.content)
            if job["state"] == "done":
                stages = [{"stage": "splat/brush", "state": "failed", "error": "Brush failed (1)"}]
                return httpx.Response(200, json=job | {"stages": stages})
        return answer

    fake.handle = handle
    pid = _filled(fclient)
    link(fclient)
    body = {"products": ["mesh_textured", "splat"]}
    job_id = fclient.post(f"{API}/projects/{pid}/full-pass", json=body).json()["job_id"]
    job = wait_for(fclient, pid, job_id)
    assert job["state"] == "done", job
    assert job["warnings"] == ["No splat: it failed: Brush failed (1)"]
    sheet = sheet_of(fclient, pid)
    assert sheet["failed"] == [{"step": "splat", "error": "Brush failed (1)"}]
    assert "No splat: it failed: Brush failed (1)." in sheet["limits"]


def test_a_pass_is_out_of_date_when_what_feeds_its_stages_changed(studio, farm, monkeypatch):
    farm.node("x3", [*PHOTOS_ONLY, "splat/brush"])
    pid, _ = project(studio, "camera")
    full(studio, farm, pid, add=["splat"])
    assert farm.coord.unpair(farm.coord.nodes()[0]["id"])
    farm.nodes.clear()
    farm.node("x3b", PHOTOS_ONLY)
    # The same photographs, but a stage has a new version since.
    monkeypatch.setattr(products, "_versions", lambda: {"sfm/colmap": "99"})
    job = full(studio, farm, pid, add=["dense"])
    assert job["answer"]["redo"] is True
    said = (
        "The splat of the last pass is not kept: the engine's stages were updated, so the pass"
        " is made again, and no render node here can train a splat"
    )
    assert said in job["warnings"]


def test_a_true_size_export_refuses_a_product_built_in_another_frame(studio, farm, tmp_path):
    farm.node("x3", PHOTOS_ONLY)
    pid, _ = project(studio, "camera")
    full(studio, farm, pid)
    made = (tmp_path / "studio" / "projects").glob("*/recce/reconstructions/rec-*/datasheet.json")
    (folder,) = [p.parent for p in made if json.loads(p.read_text()).get("kind") == "full"]
    sheet_file = folder / "datasheet.json"
    sheet = json.loads(sheet_file.read_text())
    sheet["mesh"]["unit"] = "m"
    for entry in sheet["products"]:
        if entry["kind"] == "points":
            entry["unit"] = "model units"
    sheet_file.write_text(json.dumps(sheet))
    url = f"{API}/projects/{pid}/model-export"
    asked = {"formats": "obj,points", "product": "mesh_dense"}
    r = studio.get(url, params=asked | {"scale_ratio": 10})
    assert r.status_code == 409 and "not built in the mesh's frame" in r.json()["detail"], r.text
    assert studio.get(url, params=asked).is_success


def test_a_splat_that_fails_on_the_node_leaves_the_pass_done(studio, farm, monkeypatch):
    """The real server: the Studio names the splat an extra, the node fails it for good."""
    farm.node("x3", PHOTOS_ONLY)
    farm.node("mbp", ["splat/brush"])
    real = farm.work

    def work() -> bool:
        agent, http = farm.nodes[1]
        r = http.post("tasks/lease", json={"agent_id": agent})
        if r.status_code != 200:
            return real()
        body = {"agent_id": agent, "error": "RuntimeError: Brush failed (1)", "retryable": False}
        assert http.post(f"tasks/{r.json()['task_id']}/fail", json=body).status_code == 200
        return True

    monkeypatch.setattr(farm, "work", work)
    pid, _ = project(studio)
    job = full(studio, farm, pid)
    assert "No splat: it failed: RuntimeError: Brush failed (1)" in job["warnings"]
    sheet = sheet_of(studio, pid)
    assert sheet["failed"] == [{"step": "splat", "error": "RuntimeError: Brush failed (1)"}]
    kinds = {p["kind"] for p in sheet["products"]}
    assert {"mesh_dense", "points"} <= kinds and "splat" not in kinds


@pytest.mark.parametrize("path, status", [("/blobs/", 507), ("/jobs", 429)])
def test_a_limit_of_the_server_is_said_in_its_own_words(fclient, fake, path, status):
    said = "your storage on this server is full: delete a job or ask its owner"
    real = fake.handle

    def handle(request):
        refused = request.method in ("PUT", "POST") and path in request.url.path
        return httpx.Response(status, json={"detail": said}) if refused else real(request)

    fake.handle = handle
    pid = _filled(fclient)
    link(fclient)
    job_id = fclient.post(f"{API}/projects/{pid}/full-pass", json={}).json()["job_id"]
    job = wait_for(fclient, pid, job_id)
    assert job["state"] == "failed" and said in job["error"], job["error"]


def test_a_camera_solve_no_node_can_hold_is_said_in_its_own_words():
    view = {"nodes": [_node("x3", ["sfm/colmap", "mesh/openmvs"], 8) | {"state": "offline"}]}
    size = (2000, 3200, 3200 * 2400)
    assert products.too_large(["mesh_dense"], False, {}, view, size) == (
        "The camera solve needs about 26 GB for 2000 photographs; the largest node here has 8 GB"
    )
    # A node that holds it on one thread is enough, however slowly, and switched off counts too.
    view["nodes"].append(_node("dgx", ["sfm/colmap", "mesh/openmvs"], 1000) | {"state": "offline"})
    assert products.too_large(["mesh_dense"], False, {}, view, size) is None
