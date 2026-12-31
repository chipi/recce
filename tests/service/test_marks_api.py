"""The marking routes: who may ask, what is refused, photographs that stand turned, photographs
that change after they were marked, and what an archive brings back."""

import io
import json

import cv2
import marks_helpers as m
import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from test_roles import phone

ROUTES = [
    ("GET", "check-points/marks", None),
    ("GET", "check-points/marks/point?label=P1", None),
    ("PUT", "check-points/marks", m.body("P1", 0, "run-a")),
    ("DELETE", "check-points/marks?label=P1&run_id=run-a&photo_id=000000.png", None),
    ("GET", "check-points/observations.csv", None),
]
MARKS = "check-points/marks"


@pytest.fixture
def client(tmp_path):
    with TestClient(m.made(tmp_path), headers=m.AUTH) as c:
        yield c


@pytest.mark.parametrize(("method", "path", "body"), ROUTES)
def test_only_the_studios_owner_marks(client, method, path, body):
    pid = m.start(client)
    url = f"{m.API}/projects/{pid}/{path}"
    assert phone(client).request(method, url, json=body).status_code == 403
    assert TestClient(client.app).request(method, url, json=body).status_code == 401
    made = client.post(f"{m.API}/agent-logins", json={"name": "a", "scope": "act"}).json()
    agent = TestClient(client.app, headers={"Authorization": f"Bearer {made['token']}"})
    assert agent.request(method, url, json=body).status_code in (403, 404)
    shared = TestClient(client.app, headers={"Authorization": "Bearer share-link"})
    assert shared.request(method, url, json=body).status_code == 401


def put(client, pid, **change):
    body = m.body("P1", 0, m.run_of(client, pid)) | change
    return client.put(f"{m.API}/projects/{pid}/{MARKS}", json=body)


@pytest.mark.parametrize(
    ("change", "status"),
    [
        ({"x": -0.5}, 422),
        ({"y": 1200.5}, 422),
        ({"x": 1601}, 422),
        ({"label": "nope"}, 404),
        ({"run_id": "run-z"}, 404),
        ({"photo_id": "999999.png"}, 404),
        ({"photo_id": "../x"}, 404),
        ({"x": None}, 422),
        ({"z": 1}, 422),
    ],
)
def test_what_cannot_be_a_mark_is_refused(client, change, status):
    pid = m.start(client)
    assert put(client, pid, **change).status_code == status, change


@pytest.mark.parametrize("value", ["NaN", "Infinity", "-Infinity", "1e999"])
def test_a_mark_that_is_not_finite_is_refused(client, value):
    pid = m.start(client)
    said = m.body("P1", 0, m.run_of(client, pid)) | {"x": 12345}
    text = json.dumps(said).replace("12345", value)
    got = client.put(
        f"{m.API}/projects/{pid}/{MARKS}",
        content=text,
        headers={"content-type": "application/json"},
    )
    assert got.status_code == 422, got.text


def test_no_points_no_marking_and_no_mark_to_remove(client):
    bare = client.post(f"{m.API}/projects", json={"name": "Bare"}).json()["id"]
    assert client.get(f"{m.API}/projects/{bare}/{MARKS}").status_code == 404
    pid = m.start(client)
    assert m.unmark(client, pid, "P1", 0).status_code == 404


def test_the_view_says_what_the_marks_fix(client):
    pid = m.start(client)
    one = m.mark(client, pid, "P1", 0)
    assert one["quality"]["spread_units"] is None and one["quality"]["why"]
    assert {p["guide"]["kind"] for p in one["photographs"] if p["guide"]} == {"line"}
    two = m.mark(client, pid, "P1", 1)
    assert two["quality"]["photographs"] == 2 and "mark a third" in two["quality"]["warning"]
    assert two["quality"]["spread_units"] > 0 and two["quality"]["spread_m"] is None
    assert two["photographs"][0]["guide"]["kind"] == "ring"
    three = m.mark(client, pid, "P1", 2)
    assert three["quality"]["warning"] is None
    assert all(r["residual_px"] < 0.01 and not r["flagged"] for r in three["marks"])
    assert m.photo_id(0) not in [p["photo_id"] for p in three["photographs"]]
    x, y = m.at(3, "P1")
    bad = m.mark(client, pid, "P1", 3, pixel=(x + 60, y))
    assert [r["photo_id"] for r in bad["marks"] if r["flagged"]] == [m.photo_id(3)]


def test_a_sized_model_says_the_fix_in_metres(client):
    pid = client.post(f"{m.API}/projects", json={"name": "Sized"}).json()["id"]
    rec = m.scene.build(client.app, client, pid, m.new_run(client, pid))
    sheet = client.app.state.store.get(pid).reconstruction(rec) / "datasheet.json"
    said = json.loads(sheet.read_text())
    said["scale"] = {"state": "metric", "statement": "Size from the device."}
    del said["sfm"]["upright"]  # one frame: a fused surface of its own has no size here
    sheet.write_text(json.dumps(said))
    m.give(client, pid)
    m.mark(client, pid, "P1", 0)
    quality = m.mark(client, pid, "P1", 3)["quality"]
    assert quality["spread_m"] == pytest.approx(quality["spread_units"])


def test_before_a_pass_every_photograph_is_offered_with_no_guide(client):
    pid = m.start(client)
    project = client.app.state.store.get(pid)
    with project.db() as conn:
        conn.execute("delete from reconstructions")
    view = m.mark(client, pid, "P1", 0)
    assert view["reconstruction"] is None and len(view["photographs"]) == 7
    assert all(p["guide"] is None and p["width"] == 1600 for p in view["photographs"])
    (mark,) = view["marks"]
    assert mark["shown"] == "none" and mark["unused"] is None


TURNS = {3: 2, 6: 1, 8: -1}  # EXIF orientation: the quarter turns that store it so


def turned(monkeypatch, orientation):
    """The scene's photographs stored turned, with the EXIF that stands them up."""

    def upload(client, project, run, index, picture):
        stored = np.ascontiguousarray(np.rot90(picture, TURNS[orientation]))
        exif = Image.Exif()
        exif[0x0112] = orientation
        buf = io.BytesIO()
        Image.fromarray(stored).save(buf, "JPEG", quality=92, exif=exif)
        meta = {
            "index": index,
            "sensor": "cam0",
            "intrinsics": {
                "fx": 1400.0, "fy": 1400.0, "cx": stored.shape[1] / 2,
                "cy": stored.shape[0] / 2, "width": stored.shape[1], "height": stored.shape[0],
            },
        }  # fmt: skip
        got = client.post(
            f"{m.API}/projects/{project}/runs/{run}/photos",
            files={"image": (f"{index}.jpg", buf.getvalue(), "image/jpeg")},
            data={"meta": json.dumps(meta)},
        )
        assert got.status_code == 202, got.text

    monkeypatch.setattr(m.scene, "_upload", upload)


def crop(client, pid, photo, x, y):
    got = client.get(
        f"{m.API}/projects/{pid}/photos/{m.run_of(client, pid)}/{photo}/region",
        params={"x": int(x) - 20, "y": int(y) - 20, "w": 40, "h": 40},
    )
    assert got.status_code == 200, got.text
    return np.asarray(Image.open(io.BytesIO(got.content)), float)


def centre_of(cut, x, y):
    """The centre of the quartered target in a 40 px crop about (x, y), in the photograph's
    pixels, the first pixel's centre at 0.5."""
    corner = np.array([[[20.0, 20.0]]], np.float32)
    until = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 50, 0.001)
    cv2.cornerSubPix(cut.astype(np.float32), corner, (6, 6), (-1, -1), until)
    return corner[0, 0].astype(float) + 0.5 + [int(x) - 20, int(y) - 20]


@pytest.mark.parametrize("orientation", [3, 6, 8])
def test_a_mark_on_a_turned_photograph_lands_where_it_was_seen(client, monkeypatch, orientation):
    turned(monkeypatch, orientation)
    pid = m.start(client)
    listed = client.app.state.store.get(pid).photos(m.run_of(client, pid))
    name = listed[0]["id"]
    for label in m.LABELS:
        for index in (0, 1, 2):
            if m.inside(index, label):
                view = m.mark(client, pid, label, index, photo=listed[index]["id"])
    assert all((p["width"], p["height"]) == (1600, 1200) for p in view["photographs"])
    said = m.report(client, pid)
    assert said["placement"]["state"] == "placed"
    assert said["result"]["error"]["max"] < 1e-6  # the same positions as on upright copies
    # What the page is shown at the mark is the target: black and white quarters about it.
    x, y = m.at(0, "P5")
    seen = crop(client, pid, name, x, y).mean(axis=2)
    assert np.ptp(seen) > 180
    upright = m.scene.photograph(0, m.scene.ground()).mean(axis=2)
    there = centre_of(upright[int(y) - 20 : int(y) + 20, int(x) - 20 : int(x) + 20], x, y)
    view = m.mark(client, pid, "P5", 0, photo=name, pixel=tuple(there.tolist()))
    (mark,) = [r for r in view["marks"] if r["photo_id"] == name]
    x, y = mark["x"], mark["y"]
    shown = centre_of(crop(client, pid, name, x, y).mean(axis=2), x, y)
    assert np.linalg.norm(shown - [x, y]) < 0.5, shown - [x, y]


def test_before_a_pass_a_turned_photograph_is_marked_upright(client, monkeypatch):
    turned(monkeypatch, 6)
    pid = m.start(client)
    project = client.app.state.store.get(pid)
    photo = project.photos(m.run_of(client, pid))[0]["id"]
    with project.db() as conn:
        conn.execute("delete from reconstructions")
    view = m.mark(client, pid, "P1", 0, photo=photo, pixel=(1500.0, 100.0))
    assert {(p["width"], p["height"]) for p in view["photographs"]} == {(1600, 1200)}
    got = put(client, pid, photo_id=photo, x=100.0, y=1500.0)
    assert got.status_code == 422


def why_of(client, pid):
    return [r["why"] for r in m.overview(client, pid)["unused"]]


def flag(client, pid, index):
    photo = {"run_id": m.run_of(client, pid), "photo_id": m.photo_id(index)}
    body = {"photos": [photo], "flag": "rejected"}
    assert client.patch(f"{m.API}/projects/{pid}/photos", json=body).status_code == 200


def test_a_rejected_then_deleted_photograph_keeps_its_mark_unused(client):
    pid = m.start(client)
    m.mark_all(client, pid, ["P1"], [0, 1, 2])
    flag(client, pid, 2)
    assert why_of(client, pid) == ["the photograph is rejected"]
    assert m.report(client, pid)["result"]["points"][0]["photographs"] == 2
    assert m.point(client, pid, "P1")["quality"]["photographs"] == 2
    got = client.post(f"{m.API}/projects/{pid}/photos/delete-rejected", json={})
    assert got.status_code == 200, got.text
    assert why_of(client, pid) == ["the photograph is no longer in the project"]
    assert m.point(client, pid, "P1")["quality"]["photographs"] == 2


def test_other_bytes_or_another_size_under_the_same_id_are_not_used(client):
    pid = m.start(client)
    m.mark_all(client, pid, ["P1"], [0, 1, 2])
    project = client.app.state.store.get(pid)
    with project.db() as conn:
        conn.execute("update photos set sha256 = ? where id = ?", ("f" * 64, m.photo_id(0)))
        conn.execute("update photos set width = 800 where id = ?", (m.photo_id(1),))
    assert why_of(client, pid) == [
        "the photograph's file has changed since it was marked",
        "the photograph's size has changed since it was marked",
    ]
    view = m.point(client, pid, "P1")
    assert view["quality"]["photographs"] == 1
    assert m.photo_id(0) in [p["photo_id"] for p in view["photographs"]]
    assert m.report(client, pid)["result"]["points"][0]["usable"] is False
    again = m.mark(client, pid, "P1", 0)
    assert again["quality"]["photographs"] == 2


def test_a_photograph_the_pass_did_not_place_is_not_used(client):
    pid = m.start(client)
    m.mark_all(client, pid, ["P1"], [0, 1, 2])
    project = client.app.state.store.get(pid)
    cameras = project.latest_reconstruction("full", status="done") / "cameras.json"
    said = json.loads(cameras.read_text())
    said["cameras"] = said["cameras"][1:]
    cameras.write_text(json.dumps(said))
    unused = [r["unused"] for r in m.point(client, pid, "P1")["marks"] if r["unused"]]
    assert unused == ["not placed in this pass"]


def test_marks_go_with_an_export_and_are_used_after_the_import(client, tmp_path):
    pid = m.start(client)
    m.mark_all(client, pid)
    before = m.report(client, pid)
    got = client.get(f"{m.API}/projects/{pid}/export")
    assert got.status_code == 200, got.text
    (tmp_path / "other").mkdir()
    with TestClient(m.made(tmp_path / "other"), headers=m.AUTH) as into:
        files = {"file": ("p.zip", got.content, "application/zip")}
        made = into.post(f"{m.API}/projects/import-archive", files=files)
        assert made.status_code == 200, made.text
        new = into.get(f"{m.API}/projects").json()[0]["id"]
        assert m.overview(into, new)["unused"] == []
        after = m.report(into, new)
        assert after["result"]["error"] == before["result"]["error"]
        assert after["placement"]["line"] == before["placement"]["line"]


def test_a_phone_gets_counts_and_words_and_no_pixel_of_a_hand_mark(client):
    pid = m.start(client, m.csv_of([("P1", 0)]))
    m.mark_all(client, pid, m.LABELS, [1, 2, 3])
    other = phone(client)
    got = other.get(f"{m.API}/projects/{pid}/check-points/photographs", params={"point": "P1"})
    assert got.status_code == 200, got.text
    assert [s["photo_id"] for s in got.json()["photographs"]] == [m.photo_id(0)]
    shown = other.get(f"{m.API}/projects/{pid}/check-points").json()
    assert "All marked by hand." not in json.dumps(shown["result"])
    assert "marked by hand" in shown["limit"]
    assert not {"hand_sightings", "marked"} & set(shown["result"])


def test_the_mark_of_a_label_that_is_gone_can_be_removed(client):
    pid = m.start(client)
    m.mark(client, pid, "P6", 0)
    m.give(client, pid, points=m.scene.points_csv(m.scene.surveyed()[:5]))
    got = m.unmark(client, pid, "P6", 0)
    assert got.status_code == 200, got.text
    assert got.json()["unused"] == [] and m.overview(client, pid)["unused"] == []
    assert m.unmark(client, pid, "P6", 0).status_code == 404


def test_a_phone_gets_no_position_and_no_photograph_of_a_hand_mark(client):
    pid = m.start(client, m.csv_of([("P1", 0), ("P1", 1), ("P1", 2)]))
    m.mark_all(client, pid, m.LABELS[1:], [0, 1, 2, 3])
    x, y = m.at(3, "P1")
    m.mark(client, pid, "P1", 3, pixel=(x + 1, y))
    m.mark(client, pid, "P1", 0)  # replaces the file's row
    project = client.app.state.store.get(pid)
    cameras = project.latest_reconstruction("full", status="done") / "cameras.json"
    said = json.loads(cameras.read_text())
    said["cameras"] = said["cameras"][:3] + said["cameras"][4:]  # hand marks now unfit
    cameras.write_text(json.dumps(said))
    mine = m.report(client, pid)["result"]
    assert any(o["why"] != "replaced by a hand mark" for o in mine["left_out"]["first"])
    assert any(r["at"] for r in mine["points"])
    theirs = phone(client).get(f"{m.API}/projects/{pid}/check-points").json()["result"]
    assert [(r["at"], r["survey_at"]) for r in theirs["points"]] == [(None, None)] * 6
    assert theirs["left_out"] == {"total": mine["left_out"]["total"], "first": []}
    url = f"{m.API}/projects/{pid}/check-points/photographs"
    for sighting in phone(client).get(url, params={"point": "P1"}).json()["photographs"]:
        assert (sighting["model"], sighting["survey"], sighting["offset_px"]) == (None,) * 3


def test_the_note_says_how_the_points_of_the_figure_were_marked(client):
    seen = [(label, i) for label in m.LABELS[:3] for i in (0, 1, 2)]
    pid = m.start(client, m.csv_of(seen))
    m.mark(client, pid, "P1", 3)
    m.mark_all(client, pid, m.LABELS[3:], [0, 1, 2])

    def notes(checks):
        roles = {n: "check" if n in checks else "control" for n in m.LABELS}
        url = f"{m.API}/projects/{pid}/check-points/roles"
        assert client.put(url, json={"placed": True, "roles": roles}).status_code == 200
        return m.report(client, pid)["placement"]["notes"]

    said = "Of the 3 check points: 1 marked by hand, 1 from the file, 1 both."
    assert said in notes({"P1", "P2", "P4"})
    assert "Of the 2 check points: all marked by hand." in notes({"P4", "P5"})
    assert "Of the 6 points: 3 marked by hand, 2 from the file, 1 both." in notes(set())
