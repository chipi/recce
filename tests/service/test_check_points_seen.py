"""Seeing check points and the scale sheet on the photographs (ADR-0048): a point projected back
through a distorted lens, the sightings the Studio serves, the region of a photograph, and the
fresh look for the sheet."""

import io
import json

import numpy as np
import pycolmap
import pytest
import seen_scene as scene
from fastapi.testclient import TestClient
from PIL import Image
from test_roles import phone

from recon.ruler.control_points import View, triangulate
from recon.ruler.load import Camera
from recon.service import sheet_look

API = "/api/v1"


def views(lens: pycolmap.Camera, full: tuple[int, int], point: np.ndarray) -> list[View]:
    found = []
    for index in range(scene.CAMERAS):
        rotation, eye = scene.camera(index)
        camera = Camera("run", f"{index}", rotation, eye, 1, 1, 0, 0, lens.width, lens.height)
        local = (point - eye) @ rotation
        pixel = np.asarray(lens.img_from_cam(local.reshape(1, 3)))[0]
        pixel = pixel * [full[0] / lens.width, full[1] / lens.height]
        found.append(View(camera, lens, full, pixel))
    return found


@pytest.mark.parametrize(
    ("model", "params"),
    [
        ("PINHOLE", [700, 700, 400, 300]),
        ("SIMPLE_RADIAL", [700, 400, 300, -0.12]),
        ("OPENCV", [700, 710, 405, 296, -0.2, 0.05, 0.002, -0.001]),
    ],
)
def test_the_triangulated_point_projects_back_onto_its_observations(model, params):
    lens = pycolmap.Camera(model=model, params=params, width=800, height=600)
    seen = views(lens, (2400, 1800), np.array([0.3, -0.2, 0.05]))
    point, _ = triangulate(seen)
    for view in seen:
        in_front, pixel = view.projected(point)
        assert in_front and np.linalg.norm(pixel - view.pixel) < 0.01


def test_a_point_behind_a_camera_has_no_pixel_and_one_outside_the_picture_has_its_own():
    lens = scene.lens()
    view = views(lens, (1600, 1200), np.zeros(3))[0]
    rotation, eye = scene.camera(0)
    assert view.projected(eye - rotation[:, 2]) == (False, None)
    in_front, pixel = view.projected(eye + rotation @ np.array([0.7, 0.0, 1.0]))
    assert in_front and pixel[0] > 1600


def test_a_point_so_far_off_the_axis_that_distortion_folds_it_back_has_no_pixel():
    lens = pycolmap.Camera(
        model="SIMPLE_RADIAL", params=[700, 400, 300, -0.3], width=800, height=600
    )
    view = views(lens, (800, 600), np.zeros(3))[0]
    rotation, eye = scene.camera(0)
    assert view.projected(eye + rotation @ np.array([2.0, 0.0, 1.0])) == (True, None)


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    """One project with the scene's photographs: drawing them takes seconds."""
    from svc_helpers import AUTH, HEADER, make_app

    app = make_app(tmp_path_factory.mktemp("seen"))
    with TestClient(app, headers=AUTH) as client:
        pid = client.post(f"{API}/projects", json={"name": "Seen"}).json()["id"]
        body = {"kind": "capture_set", "device": "test", "manifest": HEADER}
        run = client.post(f"{API}/projects/{pid}/runs", json=body).json()["run_id"]
        rec = scene.build(app, client, pid, run)
        yield app, client, pid, run, rec


def give(client, pid, points=None, observations=None):
    body = {"unit": "m", "points": points or scene.points_csv()}
    body["observations"] = observations or scene.observations_csv()
    got = client.put(f"{API}/projects/{pid}/check-points", json=body)
    assert got.status_code == 200, got.text
    # These are of check points alone, as a project that had them before ADR-0049 has them.
    got = client.put(f"{API}/projects/{pid}/check-points/roles", json={"placed": False})
    assert got.status_code == 200, got.text
    return got.json()


def sightings(client, pid, label, **params):
    url = f"{API}/projects/{pid}/check-points/photographs"
    return client.get(url, params={"point": label, **params})


def test_each_sighting_says_where_given_model_and_survey_are(built):
    _, client, pid, run, rec = built
    answer = give(client, pid)
    row = next(r for r in answer["result"]["points"] if r["label"] == "P1")
    assert np.allclose(row["at"], scene.TARGETS[0], atol=1e-4)
    assert np.allclose(row["survey_at"], scene.TARGETS[0], atol=1e-4)
    assert "sightings" not in answer["result"]
    said = sightings(client, pid, "P1").json()
    assert said["label"] == "P1" and said["reconstruction"] == rec
    assert len(said["photographs"]) == row["photographs"]
    first = said["photographs"][0]
    assert first["run_id"] == run and first["name"] == "DSC00000.JPG"
    assert (first["width"], first["height"]) == (1600, 1200)
    for seen in said["photographs"]:
        assert seen["in_front"] and seen["inside"]
        assert np.linalg.norm(np.subtract(seen["model"], seen["given"])) < 0.01
        assert np.linalg.norm(np.subtract(seen["survey"], seen["given"])) < 0.01
        assert seen["offset_px"] < 0.01


def test_a_bad_survey_moves_the_survey_mark_and_not_the_model_mark(built):
    _, client, pid, _, _ = built
    moved = scene.surveyed()
    moved[4] += [0.05, 0, 0]
    give(client, pid, scene.points_csv(moved))
    for seen in sightings(client, pid, "P5").json()["photographs"]:
        assert seen["offset_px"] < 0.01
        assert np.linalg.norm(np.subtract(seen["survey"], seen["given"])) > 20


def test_a_bad_mark_shows_its_offset(built):
    _, client, pid, _, _ = built
    lines = scene.observations_csv().splitlines()
    first = lines[0].split(",")
    first[2] = f"{float(first[2]) + 30:.3f}"
    give(client, pid, observations="\n".join([",".join(first), *lines[1:]]))
    offsets = [s["offset_px"] for s in sightings(client, pid, "P1").json()["photographs"]]
    assert offsets[0] > 20 and max(offsets[1:]) < 8


def test_an_unknown_point_and_nothing_given_are_404_and_three_points_have_no_survey_mark(built):
    _, client, pid, _, _ = built
    give(client, pid)
    assert sightings(client, pid, "nope").status_code == 404
    three = "".join(scene.points_csv().splitlines(keepends=True)[:4])
    give(client, pid, three)
    assert sightings(client, pid, "P1").json()["photographs"][0]["survey"] is None
    client.delete(f"{API}/projects/{pid}/check-points")
    assert sightings(client, pid, "P1").status_code == 404


def test_a_phone_reads_the_newest_passs_sightings_alone(built):
    app, client, pid, _, rec = built
    give(client, pid)
    other = phone(client)
    url = f"{API}/projects/{pid}/check-points/photographs"
    assert other.get(url, params={"point": "P1"}).status_code == 200
    assert other.get(url, params={"point": "P1", "reconstruction": rec}).status_code == 403
    assert TestClient(app).get(url, params={"point": "P1"}).status_code == 401


def region(client, pid, run, photo="000000.png", **params):
    query = {"x": 100, "y": 50, "w": 200, "h": 100} | params
    return client.get(f"{API}/projects/{pid}/photos/{run}/{photo}/region", params=query)


def photo_id(app, pid, run, index=0):
    return app.state.store.get(pid).photos(run)[index]["id"]


def test_a_region_is_the_photographs_own_pixels_at_its_full_size(built):
    app, client, pid, run, _ = built
    photo = photo_id(app, pid, run)
    got = region(client, pid, run, photo)
    assert got.status_code == 200 and got.headers["content-type"] == "image/jpeg"
    assert got.headers["x-recce-copy"] == "photograph" and got.headers["x-recce-copy-px"] == "1"
    served = np.asarray(Image.open(io.BytesIO(got.content)), float)
    whole = app.state.store.get(pid).run_file(run, f"images/{photo}")
    cut = np.asarray(Image.open(whole).convert("RGB").crop((100, 50, 300, 150)), float)
    assert served.shape == (100, 200, 3) and np.abs(served - cut).mean() < 3


def test_a_region_is_never_enlarged_and_is_bounded(built):
    app, client, pid, run, _ = built
    photo = photo_id(app, pid, run)
    whole = region(client, pid, run, photo, x=0, y=0, w=1600, h=1200, size=400)
    assert Image.open(io.BytesIO(whole.content)).size == (400, 300)
    small = region(client, pid, run, photo, w=40, h=20, size=2048)
    assert Image.open(io.BytesIO(small.content)).size == (40, 20)


@pytest.mark.parametrize(
    "bad",
    [
        {"x": -1},
        {"x": 1500, "w": 200},
        {"y": 1150, "h": 100},
        {"w": 0},
        {"w": 8},
        {"w": 10**9},
        {"size": 4096},
        {"size": 0},
        {"x": "a"},
    ],
)
def test_a_region_outside_the_bounds_is_refused(built, bad):
    app, client, pid, run, _ = built
    assert region(client, pid, run, photo_id(app, pid, run), **bad).status_code == 422


@pytest.mark.parametrize("photo", ["nope.png", "..%2F..%2Fproject.db", "%2E%2E", "a%00b"])
def test_only_a_photograph_the_catalog_holds_is_cut(built, photo):
    _, client, pid, run, _ = built
    assert region(client, pid, run, photo).status_code == 404


def test_a_region_asks_for_a_login_and_a_phone_may_not_name_a_pass(built):
    app, client, pid, run, rec = built
    photo = photo_id(app, pid, run)
    url = f"{API}/projects/{pid}/photos/{run}/{photo}/region?x=0&y=0&w=64&h=64"
    assert TestClient(app).get(url).status_code == 401
    other = phone(client)
    assert other.get(url).status_code == 200
    assert other.get(f"{url}&reconstruction={rec}").status_code == 403


def test_the_look_finds_the_sheet_and_says_each_length(built):
    app, client, pid, _, _ = built
    said = client.get(f"{API}/projects/{pid}/marker-sheet").json()
    assert said["state"] == "looked" and said["sized_by_markers"]
    assert said["looked_in"] == said["could_look_in"] == scene.CAMERAS
    assert [m["id"] for m in said["markers"]] == [0, 1]
    for marker in said["markers"]:
        assert marker["why"] is None and len(marker["photographs"]) >= 6
        assert all(p["off_px"] < 1.5 and len(p["corners"]) == 4 for p in marker["photographs"])
    lengths = {x["what"]: x["model_units"] * 1000 for x in said["lengths"]}
    assert lengths["the bar between markers 0 and 1"] == pytest.approx(150, abs=1)
    assert lengths["marker 0"] == pytest.approx(50, abs=1)
    other = phone(client)
    assert other.get(f"{API}/projects/{pid}/marker-sheet").status_code == 403
    assert TestClient(app).get(f"{API}/projects/{pid}/marker-sheet").status_code == 401
    assert client.get(f"{API}/projects/{pid}/marker-sheet?reconstruction=x").status_code == 404


def test_a_pass_that_found_no_sheet_is_not_looked_through():
    assert sheet_look.said_by({"scale": {"state": "arbitrary"}, "sfm": {}}) is None
    refused = {"refused": True, "disagreeing": ["marker 0"]}
    assert sheet_look.said_by({"sfm": {"marker_check": refused}}) == refused


def test_a_developed_pass_is_cut_from_its_working_copy_and_a_pixel_of_it_is_said(built):
    app, client, pid, run, _ = built
    photo = photo_id(app, pid, run)
    project = app.state.store.get(pid)
    copy = project.layout.where(f"recce/renditions/abc-800/{run}/{photo[:-4]}.jpg")
    copy.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (800, 600), (200, 30, 30)).save(copy)
    sheet = {"inputs": {"photos": [{"run_id": run, "photo_id": photo, "recipe": "abc"}]}}
    sheet["provenance"] = {"working": {"long_side": 800}}
    rec, folder = project.new_reconstruction("full")
    (folder / "datasheet.json").write_text(json.dumps(sheet))
    project.set_reconstruction_status(rec, "done")
    try:
        got = region(client, pid, run, photo)
        assert got.headers["x-recce-copy"] == "developed"
        assert got.headers["x-recce-copy-px"] == "2"
        assert Image.open(io.BytesIO(got.content)).size == (100, 50)
        copy.unlink()
        gone = region(client, pid, run, photo)
        assert gone.status_code == 404 and "working copy" in gone.json()["detail"]
    finally:
        project.set_reconstruction_status(rec, "failed")
