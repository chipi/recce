"""A pass of cameras alone (ADR-0033), against the real Recce server with stand-in nodes: what
the Studio starts, stores, serves and adds to."""

import json

import httpx
import pytest
from fastapi.testclient import TestClient
from svc_helpers import AUTH, make_app
from test_pass_delivers import SPLAT, Failing, states
from test_points import API, PHOTOS_ONLY, finish, full, products_of, project, sheet_of, start

from recon.coach import report as coach
from recon.ruler import measure as ruler
from recon.ruler.load import Reconstruction
from recon.service import products

CAMERAS = "Makes the cameras and their points"


@pytest.fixture
def farm(tmp_path):
    farm = Failing(tmp_path)
    farm.node("x3", [*PHOTOS_ONLY, SPLAT])
    return farm


@pytest.fixture
def studio(tmp_path, farm):
    app = make_app(tmp_path / "studio", server_client_factory=farm.client, poll_interval_s=0.01)
    with TestClient(app, headers=AUTH) as c:
        yield c


def cameras_of(studio, pid):
    r = studio.get(f"{API}/projects/{pid}/full-pass/cameras")
    assert r.status_code == 200, r.text
    return r.json()["cameras"]


def without_products(studio, workflow):
    """A person's copy of `workflow` with every product off."""
    made = studio.post(f"{API}/workflows", json={"name": "Mine", "from": {"id": workflow}}).json()
    steps = made["steps"]
    for sid in ("fused", "texture", "dense", "splat"):
        steps[sid]["on"] = False
    r = studio.put(f"{API}/workflows/{made['id']}", json={"steps": steps})
    assert r.status_code == 200, r.text
    return made["id"]


def test_a_pass_of_cameras_alone_is_a_success(studio, farm):
    pid, _ = project(studio, "cameras")

    job = full(studio, farm, pid)

    assert farm.ran == ["sfm/colmap", "datasheet/full"]
    assert not job["warnings"]
    assert job["result"]["reconstruction"].startswith("rec-")
    sheet = sheet_of(studio, pid)
    assert not products_of(sheet) and "failed" not in sheet
    assert set(states(sheet).values()) == {"not asked"}
    assert sheet["outcome"] == {"state": "complete", "poor": False, "reasons": []}
    assert any("no surface was made" in line for line in sheet["limits"])
    assert not any("surfaces without texture" in line for line in sheet["limits"])
    assert len(cameras_of(studio, pid)) == 3
    (listed,) = studio.get(f"{API}/projects/{pid}/jobs").json()
    assert listed["outcome"]["state"] == "complete" and "product_states" not in listed
    (row,) = studio.get(f"{API}/projects/{pid}/passes").json()
    assert {p["state"] for p in row["products"]} == {"not asked"}


def test_the_request_may_name_no_product(studio, farm):
    pid, _ = project(studio, "camera")

    full(studio, farm, pid, products=[])

    assert farm.ran == ["sfm/colmap", "datasheet/full"]


def test_what_expects_a_mesh_says_there_is_none(studio, farm, tmp_path):
    pid, _ = project(studio, "cameras")
    full(studio, farm, pid)

    share = studio.post(f"{API}/projects/{pid}/shares", json={})
    assert share.status_code == 409 and "has no mesh to share" in share.json()["detail"]
    export = studio.get(f"{API}/projects/{pid}/model-export?formats=ply")
    assert export.status_code == 404 and "has no mesh to export" in export.json()["detail"]
    phone = studio.get(f"{API}/projects/{pid}/phone").json()
    assert phone["products"] == [] and phone["outcome"]["state"] == "complete"
    assert studio.get(f"{API}/projects/{pid}/findings").status_code in (200, 202)
    assert studio.get(f"{API}/projects/{pid}").json()["has_full_pass"] is True
    (kept,) = (tmp_path / "studio").rglob("rec-*/datasheet.json")
    folder = kept.parent
    assert Reconstruction(folder).meshes == []


@pytest.mark.parametrize(("add", "stage"), [("splat", SPLAT), ("dense", "mesh/openmvs")])
def test_a_product_added_takes_the_passs_cameras(studio, farm, add, stage):
    pid, _ = project(studio, "cameras")
    full(studio, farm, pid)
    before = cameras_of(studio, pid)
    farm.ran.clear()

    job = full(studio, farm, pid, add=[add])

    assert job["answer"]["redo"] is False
    assert farm.ran == [stage, "datasheet/full"]
    assert cameras_of(studio, pid) == before
    assert states(sheet_of(studio, pid))[add] == "made"


def test_a_housing_and_a_lens_are_the_same_for_the_cameras_and_what_is_added(studio, farm):
    """What the solve is told does not depend on which products are on."""
    pid, _ = project(studio, without_products(studio, "uw-action"))
    full(studio, farm, pid)
    farm.ran.clear()

    job = full(studio, farm, pid, add=["dense"])

    assert job["answer"]["redo"] is False
    assert farm.ran == ["mesh/openmvs", "datasheet/full"]


def test_a_crop_that_shapes_no_camera_does_not_solve_them_again(studio, farm):
    mine = without_products(studio, "camera")
    steps = studio.get(f"{API}/workflows/{mine}").json()["steps"]
    steps["dense"]["settings"]["crop_to_subject"] = "on"
    assert studio.put(f"{API}/workflows/{mine}", json={"steps": steps}).status_code == 200
    pid, _ = project(studio, mine)
    full(studio, farm, pid)
    farm.ran.clear()

    job = full(studio, farm, pid, add=["dense"])

    assert job["answer"]["redo"] is False
    assert farm.ran == ["mesh/openmvs", "datasheet/full"]


def test_cameras_solved_again_are_said_to_differ(studio, farm, monkeypatch):
    pid, _ = project(studio, "cameras")
    full(studio, farm, pid)
    farm.coord.clear_cache("sfm/colmap")
    made = farm._outputs

    def moved(task):
        outputs = made(task)
        if "sfm_cameras" in outputs:
            said = json.loads(outputs["sfm_cameras"])
            said["cameras"][0]["position"][2] += 1.0
            outputs["sfm_cameras"] = json.dumps(said).encode()
        return outputs

    monkeypatch.setattr(farm, "_outputs", moved)
    farm.ran.clear()

    full(studio, farm, pid, add=["splat"])

    assert farm.ran == ["sfm/colmap", SPLAT, "datasheet/full"]
    assert any("solved again and differ" in line for line in sheet_of(studio, pid)["limits"])


def test_an_added_product_that_fails_leaves_the_cameras(studio, farm):
    pid, _ = project(studio, "cameras")
    full(studio, farm, pid)
    before = sheet_of(studio, pid)
    farm.failing = frozenset([SPLAT])

    job = finish(studio, farm, pid, start(studio, pid, add=["splat"]).json()["job_id"])

    assert job["state"] == "failed" and "The pass is as it was." in job["error"]
    assert sheet_of(studio, pid) == before


def test_a_server_from_before_is_not_sent_the_job(tmp_path, farm):
    real = farm.client

    def older(server, token):
        client = real(server, token)
        answer = client.get

        def get(url, *args, **kwargs):
            r = answer(url, *args, **kwargs)
            if url != "health":
                return r
            said = r.json()
            said["features"] = [f for f in said["features"] if f != "cameras_only"]
            return httpx.Response(200, json=said)

        client.get = get
        return client

    app = make_app(tmp_path / "old", server_client_factory=older, poll_interval_s=0.01)
    with TestClient(app, headers=AUTH) as studio:
        pid, _ = project(studio, "cameras")

        r = start(studio, pid)

        assert r.status_code == 409, r.text
        assert "older than a pass of cameras alone" in r.json()["detail"]
        assert studio.get(f"{API}/projects/{pid}/jobs").json() == []


def node(name, memory_gb, stages=PHOTOS_ONLY):
    return {"name": name, "state": "idle", "stages": list(stages), "memory_gb": memory_gb}


@pytest.mark.parametrize(("wanted", "stage"), [("mesh_dense", "mesh/openmvs"), ("splat", SPLAT)])
def test_a_product_too_large_for_every_node_suggests_the_cameras_alone(wanted, stage):
    size = (2000, 3200, 3200 * 2400)
    solve = products.need_gb("sfm/colmap", size, {})
    view = {"nodes": [node("x3", solve + 0.1, ["sfm/colmap"]), node("tiny", 0.1, [stage])]}

    said = products.too_large([wanted], False, {}, view, size)

    assert said.endswith("The cameras alone fit: run them with the workflow Cameras only.")
    assert "Cameras only" not in products.too_large([wanted], False, {}, view, size, adding=True)
    assert "Cameras only" not in products.too_large([wanted], True, {}, view, size)


def test_nothing_is_suggested_where_the_solve_does_not_fit_either():
    size = (2000, 3200, 3200 * 2400)
    view = {"nodes": [node("x3", 1.0)]}

    for wanted in (["mesh_dense"], []):
        said = products.too_large(wanted, False, {}, view, size)
        assert said.startswith("The camera solve needs") and "Cameras only" not in said


def test_cameras_alone_need_only_the_solve_to_fit():
    size = (2000, 3200, 3200 * 2400)
    view = {"nodes": [node("x3", 64, ["sfm/colmap"]), node("tiny", 0.1, [SPLAT])]}

    assert products.too_large([], False, {}, view, size) is None


def test_the_coach_and_the_ruler_say_there_is_no_mesh(studio, farm, tmp_path):
    pid, _ = project(studio, "cameras")
    full(studio, farm, pid)
    (sheet,) = (tmp_path / "studio").rglob("rec-*/datasheet.json")

    coached = coach.analyse(sheet.parent)
    card = ruler.measure(sheet.parent, tmp_path / "ruled")

    assert "no mesh" in json.dumps(coached["not_assessed"])
    assert card["surface_agreement"] == {"not_measured": "no mesh in products"}


MESH_VIEW, POINTS_VIEW = b"\xff\xd8 the mesh", b"\xff\xd8 scattered points"


def put_picture(studio, pid, jpeg, **params):
    return studio.put(f"{API}/projects/{pid}/thumbnail", content=jpeg, params=params)


def card(studio, pid) -> bytes:
    r = studio.get(f"{API}/projects/{pid}/thumbnail")
    assert r.status_code == 200, r.text
    return r.content


def pictured(studio, farm, pid, jpeg, **body) -> str:
    """A finished pass whose model was on screen: the pass and the card have the view."""
    rec = full(studio, farm, pid, **body)["result"]["reconstruction"]
    r = studio.put(f"{API}/projects/{pid}/passes/{rec}/picture", content=jpeg)
    assert r.status_code == 200, r.text
    assert put_picture(studio, pid, jpeg).status_code == 200
    return rec


def test_the_card_keeps_the_mesh_after_a_pass_of_cameras_alone(studio, farm):
    pid, _ = project(studio, "camera")
    pictured(studio, farm, pid, MESH_VIEW)
    full(studio, farm, pid, products=[])

    r = put_picture(studio, pid, POINTS_VIEW, of="preview")

    assert r.status_code == 409, r.text
    assert card(studio, pid) == MESH_VIEW


def test_a_card_that_already_shows_points_gets_the_meshs_picture_back(studio, farm):
    pid, _ = project(studio, "camera")
    pictured(studio, farm, pid, MESH_VIEW)
    full(studio, farm, pid, products=[])
    # As a Studio from before stored it: not said to be of the preview.
    assert put_picture(studio, pid, POINTS_VIEW).status_code == 200

    assert card(studio, pid) == MESH_VIEW
    detail = studio.get(f"{API}/projects/{pid}").json()
    (row,) = [p for p in studio.get(f"{API}/projects").json() if p["id"] == pid]
    passes = studio.get(f"{API}/projects/{pid}/passes").json()
    assert detail["thumbnail"] == row["thumbnail"] == passes[1]["picture"]


def test_a_pinned_picture_stays_after_a_pass_of_cameras_alone(studio, farm):
    pid, _ = project(studio, "camera")
    pictured(studio, farm, pid, MESH_VIEW)
    assert put_picture(studio, pid, b"\xff\xd8 chosen", pinned=True).status_code == 200
    full(studio, farm, pid, products=[])

    assert card(studio, pid) == b"\xff\xd8 chosen"


def test_a_project_of_cameras_alone_keeps_its_picture(studio, farm):
    pid, _ = project(studio, "cameras")
    pictured(studio, farm, pid, POINTS_VIEW)

    assert put_picture(studio, pid, b"\xff\xd8 more points", of="preview").status_code == 200
    assert card(studio, pid) == b"\xff\xd8 more points"


def test_a_preview_gives_a_first_picture_where_the_mesh_has_none(studio, farm):
    pid, _ = project(studio, "camera")
    full(studio, farm, pid)

    assert put_picture(studio, pid, POINTS_VIEW, of="preview").status_code == 200
    assert card(studio, pid) == POINTS_VIEW
