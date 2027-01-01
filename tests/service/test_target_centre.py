"""The route that finds a printed target's centre (ADR-0053): the frame of `region`, the
photograph alone, the Studio's owner alone."""

import inspect
import json

import bars_helpers as b
import cv2
import marks_helpers as m
import numpy as np
import pytest
import seen_scene as scene
from fastapi.testclient import TestClient
from PIL import Image
from svc_helpers import AUTH, HEADER, make_app
from test_catalog_routes import phone

from recon.service import bar_marks, hand_marks, photo_views

API = scene.API
AT = (700, 500)  # where the drawn quarters meet, upright


def picture() -> np.ndarray:
    img = np.full((scene.FULL_H, scene.FULL_W), 128, np.uint8)
    x, y = AT
    img[y - 30 : y, x - 30 : x] = img[y : y + 30, x : x + 30] = 30
    img[y - 30 : y, x : x + 30] = img[y : y + 30, x - 30 : x] = 225
    return cv2.GaussianBlur(img, (0, 0), 0.7)


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    app = make_app(tmp_path_factory.mktemp("target"))
    with TestClient(app, headers=AUTH) as client:
        pid = client.post(f"{API}/projects", json={"name": "Seen"}).json()["id"]
        body = {"kind": "capture_set", "device": "test", "manifest": HEADER}
        run = client.post(f"{API}/projects/{pid}/runs", json=body).json()["run_id"]
        scene.build(app, client, pid, run)
        project = app.state.store.get(pid)
        photo = project.photos(run)[0]["id"]
        path = project.run_file(run, f"images/{photo}")
        Image.fromarray(picture()).save(path, "PNG")
        yield app, client, pid, run, photo, path


def ask(client, pid, run, photo, x, y, **params):
    url = f"{API}/projects/{pid}/photos/{run}/{photo}/target-centre"
    return client.get(url, params={"x": x, "y": y, **params})


def test_the_centre_is_found_from_a_click_beside_it(built):
    _, client, pid, run, photo, _ = built
    got = ask(client, pid, run, photo, 709.5, 493)
    assert got.status_code == 200, got.text
    assert set(got.json()) == {"found"} and set(got.json()["found"]) == {"x", "y"}
    assert (got.json()["found"]["x"], got.json()["found"]["y"]) == pytest.approx(AT, abs=0.1)
    assert got.headers["cache-control"] == "private, no-cache"


def test_where_there_is_no_target_it_says_nothing(built):
    _, client, pid, run, photo, _ = built
    assert ask(client, pid, run, photo, 200, 900).json() == {"found": None}


@pytest.mark.parametrize("x, y", [(-1, 5), (5, -1), (1601, 5), (5, 1201), ("nan", 5), ("a", 5)])
def test_a_place_outside_the_photograph_is_refused(built, x, y):
    _, client, pid, run, photo, _ = built
    assert ask(client, pid, run, photo, x, y).status_code == 422


def test_only_the_studios_owner_may_ask(built):
    app, client, pid, run, photo, _ = built
    assert ask(phone(client), pid, run, photo, 700, 500).status_code == 403
    assert ask(TestClient(app), pid, run, photo, 700, 500).status_code == 401
    assert ask(client, pid, run, "nope.png", 700, 500).status_code == 404


def test_the_route_takes_a_photograph_and_a_pixel_and_nothing_of_a_survey(built):
    app, *_ = built
    path = "/projects/{project_id}/photos/{run_id}/{photo_id}/target-centre"
    assert list(inspect.signature(photo_views.find_centre).parameters) == [
        "source", "full", "upright", "x", "y",
    ]  # fmt: skip
    (params,) = [
        spec["get"]["parameters"]
        for name, spec in app.openapi()["paths"].items()
        if name.endswith(path)
    ]
    asked = sorted(p["name"] for p in params if p["in"] == "query")
    assert asked == ["reconstruction", "x", "y"]


def test_a_photograph_stored_sideways_is_read_as_it_is_seen(tmp_path):
    """The stored file lies on its side and its EXIF says to turn it: the pixel asked and
    answered is of the upright photograph, as `region`'s is."""
    upright = Image.fromarray(picture())
    exif = Image.Exif()
    exif[0x0112] = 6  # shown turned a quarter clockwise
    path = tmp_path / "turned.jpg"
    upright.transpose(Image.Transpose.ROTATE_90).save(path, "JPEG", quality=95, exif=exif)
    found = photo_views.find_centre(str(path), (1600, 1200), True, 690.0, 510.0)
    assert found == pytest.approx(AT, abs=0.2)
    assert photo_views.find_centre(str(path), (1200, 1600), True, 690.0, 510.0) == found


def test_a_working_copy_at_half_the_size_answers_in_full_size_pixels(tmp_path):
    path = tmp_path / "half.png"
    Image.fromarray(picture()).resize((800, 600), Image.Resampling.BOX).save(path)
    found = photo_views.find_centre(str(path), (1600, 1200), True, 690.0, 510.0)
    assert found == pytest.approx(AT, abs=0.5)


def test_a_changed_file_is_decoded_again(tmp_path):
    path = tmp_path / "a.png"
    Image.fromarray(picture()).save(path)
    assert photo_views.find_centre(str(path), (1600, 1200), True, 700.0, 500.0)
    Image.new("L", (1600, 1200), 128).save(path)
    assert photo_views.find_centre(str(path), (1600, 1200), True, 700.0, 500.0) is None


# The record of a mark whose centre the program found.


@pytest.fixture
def client(tmp_path):
    with TestClient(m.made(tmp_path), headers=AUTH) as c:
        yield c


def kept(client, pid, path):
    return json.loads((client.app.state.store.get(pid).path / "references" / path).read_text())


def centred_note(client, pid):
    return [n for n in m.report(client, pid)["placement"]["notes"] if "centred" in n]


def test_a_mark_is_centred_only_at_the_place_the_program_finds_itself(built):
    app, _, pid, run, photo, _ = built
    project = app.state.store.get(pid)
    at = photo_views.is_centred(project, None, (run, photo), AT)
    assert at, "the drawn target's own centre"
    assert not photo_views.is_centred(project, None, (run, photo), (AT[0] + 1, AT[1]))
    assert not photo_views.is_centred(project, None, (run, photo), (200.0, 900.0))
    assert not photo_views.is_centred(project, None, (run, "nope.png"), AT)


@pytest.fixture
def found(monkeypatch):
    """The made scene's photographs hold no target: the program is taken to find one wherever a
    mark says."""
    monkeypatch.setattr(photo_views, "is_centred", lambda *a: True)


def test_a_centred_mark_is_kept_as_such_and_counted(client, found):
    pid = m.start(client)
    plain = m.mark(client, pid, "P1", 0)
    assert "centred" not in kept(client, pid, "check_points/marks.json")["marks"][0]
    assert plain["marks"][0]["centred"] is False and centred_note(client, pid) == []
    body = m.body("P1", 1, m.run_of(client, pid)) | {"centred": True}
    got = client.put(f"{API}/projects/{pid}/check-points/marks", json=body)
    assert got.status_code == 200, got.text
    assert sorted(r["centred"] for r in got.json()["marks"]) == [False, True]
    said = kept(client, pid, "check_points/marks.json")
    assert said["format"] == 1
    assert sorted(r.get("centred", False) for r in said["marks"]) == [False, True]
    assert centred_note(client, pid) == ["1 mark was centred on a printed target."]
    # Moved by hand, it is no longer the program's.
    x, y = m.at(1, "P1")
    m.mark(client, pid, "P1", 1, pixel=(x + 1, y))
    assert all("centred" not in r for r in kept(client, pid, "check_points/marks.json")["marks"])
    assert centred_note(client, pid) == []


def test_two_centred_marks_are_counted(client, found):
    pid = m.start(client)
    for index in (0, 1):
        body = m.body("P1", index, m.run_of(client, pid)) | {"centred": True}
        assert client.put(f"{API}/projects/{pid}/check-points/marks", json=body).status_code == 200
    assert centred_note(client, pid) == ["2 marks were centred on a printed target."]


def test_a_bar_ends_centred_mark_is_kept_as_such(client, found):
    pid = b.start(client)
    bar = b.add(client, pid)
    b.mark(client, pid, bar, "Red", "a", 0)
    x, y = b.at("Red", "a", 1)
    body = {"run_id": m.run_of(client, pid), "photo_id": m.photo_id(1), "x": x, "y": y}
    got = client.put(b.url(pid, bar, "a"), json=body | {"centred": True})
    assert got.status_code == 200, got.text
    assert sorted(r["centred"] for r in got.json()["marks"]) == [False, True]
    (said,) = kept(client, pid, "bars/bars.json")["bars"]
    assert sorted(r.get("centred", False) for r in said["marks"]) == [False, True]
    assert bar_marks.parse(bar_marks.text_of([said])) == [said]


@pytest.mark.parametrize("value", [False, 1, "yes", None])
def test_the_files_hold_centred_only_as_true(value):
    mark = {
        "label": "P1", "run_id": "run-a", "photo_id": "0.png", "sha256": "0" * 64, "x": 1, "y": 1,
        "width": 10, "height": 10, "at": "2026-12-31", "shown": "none", "after_figure": False,
    }  # fmt: skip
    said = json.dumps({"format": 1, "marks": [mark | {"centred": value}]})
    with pytest.raises(ValueError, match="not a file of hand marks"):
        hand_marks.parse(said)
    good = json.dumps({"format": 1, "marks": [mark | {"centred": True}]})
    assert hand_marks.parse(good)[0][0]["centred"] is True
