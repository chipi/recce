"""The camera step's "Working size": from a workflow to the copies a full pass sends, the check
that a node can hold it, and what the pass records."""

import json

import pytest
from fastapi.testclient import TestClient
from svc_helpers import AUTH, make_app
from test_fullpass import API, FakeServer, link, start, wait_for
from test_points import PHOTOS_ONLY, Farm, full, project, sheet_of
from test_workflows_routes import filled, mine, save
from test_working_images import photo, project_of

from recon import workflows as wf
from recon.service import fullpass as fp
from recon.service import products
from recon.service.app import _from_workflow


def _sized(tmp_path, size, source="camera"):
    store = wf.WorkflowStore(tmp_path / "home")
    made = store.create("Sized", {"id": source})
    steps = made["steps"]
    steps.setdefault("sfm", {}).setdefault("settings", {})["working_size"] = size
    saved = store.save(made["id"], steps)
    return store, {"id": made["id"], "version": saved["version"]}


def test_the_camera_step_offers_the_working_size_and_no_shipped_workflow_sets_it():
    cat = {s["id"]: s for s in wf.catalogue()["steps"]}
    (setting,) = [x for x in cat["sfm"]["settings"] if x["key"] == "working_size"]
    assert (setting["type"], setting["choices"], setting["default"]) == (
        "choice", ["1600", "3200", "4800", "6400", "full"], None,
    )  # fmt: skip
    low, high = fp.LONG_SIDE_RANGE
    assert all(low <= int(c) <= high for c in setting["choices"] if c != "full")
    for workflow in wf.SYSTEM_WORKFLOWS:
        assert workflow["version"] == 1
        assert wf.resolve(workflow)["sfm"]["settings"]["working_size"] is None
        assert "working_size" not in workflow["steps"].get("sfm", {}).get("settings", {})


@pytest.mark.parametrize("value", ["2000", 3200, "big", "", True])
def test_a_working_size_the_step_does_not_offer_is_refused(value):
    with pytest.raises(wf.WorkflowError, match=r"sfm\.working_size"):
        wf.resolve({"steps": {"sfm": {"settings": {"working_size": value}}}})


@pytest.mark.parametrize("source", ["iphone", "camera", "dslr"])
def test_the_default_sends_no_working_size(tmp_path, source):
    store, ref = _sized(tmp_path, None, source)
    assert "working_size" not in _from_workflow(store, ref)[1]
    assert store.get(ref["id"])["steps"] == store.get(source)["steps"]


@pytest.mark.parametrize("source", ["iphone", "camera"])
def test_a_chosen_size_is_a_number_whatever_the_pass_makes(tmp_path, source):
    store, ref = _sized(tmp_path, "4800", source)
    assert _from_workflow(store, ref)[1]["working_size"] == 4800


@pytest.mark.parametrize(
    ("sizes", "full"),
    [
        ([(3000, 2000), (2000, 4000)], 4000),
        ([(9000, 6000), (4000, 3000)], fp.LONG_SIDE_RANGE[1]),
        ([(320, 240)], fp.LONG_SIDE_RANGE[0]),
    ],
)
def test_full_size_is_the_photographs_long_side_within_the_range(tmp_path, sizes, full):
    store, ref = _sized(tmp_path, "full")
    of, run = project_of(tmp_path, [])
    for i, (w, h) in enumerate(sizes, 1):
        of.store_photo(run, i, "jpeg", photo(level=i), f"{i:064x}", {}, w, h)
    first = _from_workflow(store, ref, project=of)[1]["working_size"]
    assert first == full == _from_workflow(store, ref, project=of)[1]["working_size"]


def test_the_chosen_size_is_what_the_copies_and_the_solve_are_given(tmp_path):
    fake = FakeServer()
    app = make_app(tmp_path, server_client_factory=fake.client, poll_interval_s=0.01)
    with TestClient(app, headers=AUTH) as c:
        made = mine(c)
        save(c, made["id"], {"sfm": {"settings": {"working_size": "4800"}}})
        pid = filled(c, {"id": made["id"]})
        job_id = start(c, pid)
        assert wait_for(c, pid, job_id)["state"] == "done"
        inputs = fake.jobs[0]["inputs"]
        solve = json.loads(fake.blobs[inputs["solve"]])
        assert solve["working"]["long_side"] == 4800
        assert json.loads(fake.blobs[inputs["preview"]])["working"] == solve["working"]
        # The server and its nodes are told of no new parameter.
        assert "working_size" not in fake.jobs[0]["params"]
        folder = app.state.store.get(pid).latest_reconstruction("full", status="done")
        assert products.document(folder / products.MADE_WITH)["settings"]["working_size"] == 4800


@pytest.fixture
def farm(tmp_path):
    return Farm(tmp_path)


@pytest.fixture
def studio(tmp_path, farm):
    app = make_app(tmp_path / "studio", server_client_factory=farm.client, poll_interval_s=0.01)
    with TestClient(app, headers=AUTH) as c:
        yield c


def test_two_passes_say_the_size_that_differs_and_the_datasheet_carries_it(studio, farm):
    farm.node("x3", PHOTOS_ONLY)
    pid, _ = project(studio, "camera")
    full(studio, farm, pid)
    made = mine(studio, source={"id": "camera"})
    steps = made["steps"] | {"sfm": {"settings": {"working_size": "1600"}}}
    save(studio, made["id"], steps)
    assert studio.patch(f"{API}/projects/{pid}", json={"workflow": {"id": made["id"]}}).is_success
    full(studio, farm, pid)
    assert sheet_of(studio, pid)["provenance"]["working"]["long_side"] == 1600
    said = studio.get(f"{API}/projects/{pid}/passes").json()
    sizes = [(p.get("settings") or {}).get("working_size") for p in said]
    assert sorted(sizes, key=str) == [1600, None]


def test_a_size_no_node_can_hold_is_refused_before_the_pass_starts(studio, farm):
    pid, _ = project(studio, "camera")
    of = studio.app.state.store.get(pid)
    run = of.photos()[0]["run"]
    for i in range(4, 41):  # 40 photographs of 42 megapixels: the estimate is flat for a handful
        of.store_photo(run, i, "jpeg", photo(), f"{i:064x}", {}, 7952, 5304)

    def need(side):
        size = fp.pass_size(of, side)
        return max(products.need_gb(s, size, {}) for s in ("sfm/colmap", "mesh/openmvs"))

    memory = (need(3200) + need(7952)) / 2
    assert need(3200) < memory < need(7952)
    farm.node("x3", PHOTOS_ONLY, memory_gb=memory)
    made = mine(studio, source={"id": "camera"})
    steps = made["steps"]
    steps["sfm"] = {"settings": {"working_size": "full"}}
    save(studio, made["id"], steps)
    assert studio.patch(f"{API}/projects/{pid}", json={"workflow": {"id": made["id"]}}).is_success
    link(studio, "http://recce.test:9000", "studio")
    r = studio.post(f"{API}/projects/{pid}/full-pass", json={})
    assert r.status_code == 409, r.text
    assert r.json()["detail"].startswith("The mesh needs about ")
    assert r.json()["detail"].endswith(
        f"the largest node here has {memory:g} GB. The cameras alone fit: run them with the"
        " workflow Cameras only."
    )
    assert studio.get(f"{API}/projects/{pid}/jobs").json() == []
