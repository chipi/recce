"""Measurements and the scale from known distances: routes, refusals, the maths, the archive."""

import json
import math

import pytest
from fastapi.testclient import TestClient
from svc_helpers import AUTH, make_app
from test_roles import phone

from recon.project import measure, scale
from recon.project.store import ProjectStore

API = "/api/v1"


def fake_full(app, pid: str, state: str = "arbitrary", **more) -> str:
    """A finished full pass as the Studio stores one: its folder, datasheet and status."""
    project = app.state.store.get(pid)
    rec, folder = project.new_reconstruction("full")
    sheet = {"datasheet": 1, "kind": "full", "scale": {"state": state} | more}
    sheet["frame"] = {"name": "model", "up": "+z"}
    (folder / "datasheet.json").write_text(json.dumps(sheet))
    project.set_reconstruction_status(rec, "done")
    return rec


@pytest.fixture
def app(tmp_path):
    return make_app(tmp_path)


@pytest.fixture
def client(app):
    with TestClient(app, headers=AUTH) as c:
        yield c


@pytest.fixture
def pid(client):
    return client.post(f"{API}/projects", json={"name": "Box"}).json()["id"]


def add(client, pid, rec, a, b, **more):
    body = {"reconstruction": rec, "a": a, "b": b} | more
    return client.post(f"{API}/projects/{pid}/measurements", json=body)


def refer(client, pid, rec, a, b, **more):
    body = {"reconstruction": rec, "a": a, "b": b} | more
    return client.put(f"{API}/projects/{pid}/scale-reference", json=body)


def got_scale(client, pid):
    return client.get(f"{API}/projects/{pid}/scale").json()


# A 2 x 1 x 0.5 box, built at half size: a model unit is 2 m.
LONG = ([0.0, 0.0, 0.0], [1.0, 0.0, 0.0])
SHORT = ([0.0, 0.0, 0.0], [0.0, 0.5, 0.0])


def test_a_measurement_on_an_unscaled_model_has_no_metres(client, app, pid):
    rec = fake_full(app, pid)
    made = add(client, pid, rec, *LONG)
    assert made.status_code == 201, made.text
    row = made.json()
    assert row["name"] == "Measurement 1" and row["visible"] is True and row["current"] is True
    assert row["frame"] == "model" and row["length_units"] == 1.0
    assert row["length_m"] is None and row["uncertainty_m"] is None
    assert add(client, pid, rec, *SHORT).json()["name"] == "Measurement 2"
    listed = client.get(f"{API}/projects/{pid}/measurements").json()
    assert [r["length_units"] for r in listed["measurements"]] == [1.0, 0.5]
    assert listed["current"]["full"] == rec


def test_a_measurement_is_renamed_hidden_and_deleted(client, app, pid):
    mid = add(client, pid, fake_full(app, pid), *LONG).json()["id"]
    url = f"{API}/projects/{pid}/measurements/{mid}"
    got = client.patch(url, json={"name": "  Long\nedge ", "visible": False}).json()
    assert got["name"] == "Long edge" and got["visible"] is False
    assert client.patch(url, json={"visible": True}).json()["name"] == "Long edge"
    assert client.patch(url, json={"name": "   "}).status_code == 422
    assert client.delete(url).json() == {"deleted": mid}
    assert client.delete(url).status_code == 404
    assert client.patch(url, json={"visible": True}).status_code == 404


@pytest.mark.parametrize(
    "spoil",
    [
        {"a": [0, 0]},
        {"a": [0, 0, 0, 0]},
        {"b": [0, 0, 0]},
        {"b": [1e9, 0, 0]},
        {"b": "1,0,0"},
        {"pixel": -1},
        {"name": "x" * 101},
        {"colour": "red"},
    ],
)
def test_a_body_that_is_no_measurement_is_refused(client, app, pid, spoil):
    rec = fake_full(app, pid)
    body = {"reconstruction": rec, "a": [0, 0, 0], "b": [1, 0, 0]} | spoil
    got = client.post(f"{API}/projects/{pid}/measurements", json=body)
    assert got.status_code == 422, got.text


@pytest.mark.parametrize("number", ["NaN", "Infinity", "-Infinity"])
def test_a_number_that_is_not_finite_is_refused(client, app, pid, number):
    rec = fake_full(app, pid)
    raw = f'{{"reconstruction": "{rec}", "a": [0, 0, {number}], "b": [1, 0, 0]}}'
    got = client.post(
        f"{API}/projects/{pid}/measurements",
        content=raw,
        headers={"Content-Type": "application/json"},
    )
    assert got.status_code == 422, got.text
    assert client.get(f"{API}/projects/{pid}/measurements").json()["measurements"] == []


def test_an_unknown_project_reconstruction_or_reference_is_404(client, app, pid):
    assert client.get(f"{API}/projects/prj-nope/measurements").status_code == 404
    assert add(client, pid, "rec-nope", *LONG).status_code == 404
    assert refer(client, pid, "../../x", *LONG, distance_m=2).status_code == 404
    assert client.get(f"{API}/projects/{pid}/scale?reconstruction=rec-x").status_code == 404
    assert client.delete(f"{API}/projects/{pid}/scale-references/ref-x").status_code == 404


def test_one_distance_sizes_every_length_and_says_it_is_unchecked(client, app, pid):
    rec = fake_full(app, pid)
    add(client, pid, rec, *SHORT)
    assert got_scale(client, pid)["state"] == "arbitrary"
    got = refer(client, pid, rec, *LONG, distance="2.00", unit="m", note="tape")
    assert got.status_code == 200, got.text
    s = got_scale(client, pid)
    assert s["state"] == "from-reference" and s["factor"] == pytest.approx(2.0)
    assert s["references"] == 1 and s["checked"] is False
    assert s["statement"] == "From one distance you gave: unchecked."
    # 0.5% per end unpicked, both ends, and 5 mm on the typed 2.00 m.
    expected = math.hypot(math.sqrt(2) * 0.005, 0.005 / 2.0)
    assert s["uncertainty"] == pytest.approx(expected)
    (row,) = client.get(f"{API}/projects/{pid}/measurements").json()["measurements"]
    assert row["length_m"] == pytest.approx(1.0)
    # The size's own, and the two picks of this length.
    assert row["uncertainty_m"] == pytest.approx(math.hypot(expected, math.sqrt(2) * 0.005))
    assert client.get(f"{API}/projects/{pid}").json()["scale"]["factor"] == pytest.approx(2.0)
    (ref,) = client.get(f"{API}/projects/{pid}/scale-references").json()["references"]
    assert ref["typed"] == "2.00 m" and ref["note"] == "tape" and ref["current"] is True
    assert client.delete(f"{API}/projects/{pid}/scale-references/{ref['id']}").status_code == 200
    assert got_scale(client, pid)["state"] == "arbitrary"


def test_references_that_agree_are_a_check_and_ones_that_disagree_are_said(client, app, pid):
    rec = fake_full(app, pid)
    refer(client, pid, rec, *LONG, distance_m=2.0)
    refer(client, pid, rec, *SHORT, distance_m=1.004)
    s = got_scale(client, pid)
    assert s["references"] == 2 and s["checked"] is True
    assert "2 references agree within 0." in s["statement"], s["statement"]
    # The same two points again, either way round, correct the figure.
    refer(client, pid, rec, SHORT[1], SHORT[0], distance_m=1.2)
    s = got_scale(client, pid)
    assert s["references"] == 2 and s["checked"] is False
    assert "disagree" in s["statement"] and s["agreement"] > 0.05
    one = scale.estimate(1.0, 2.0, scale.of_metres(2.0), None, None)
    assert s["uncertainty"] > one.relative * 3  # the disagreement widens it


def test_a_phones_scale_is_checked_and_kept_until_the_person_trusts_theirs(client, app, pid):
    rec = fake_full(app, pid, "metric-from-priors")
    add(client, pid, rec, *LONG)
    s = got_scale(client, pid)
    assert s["state"] == "metric-from-priors" and s["factor"] == 1.0 and s["uncertainty"] is None
    refer(client, pid, rec, *LONG, distance_m=1.024)
    s = got_scale(client, pid)
    assert s["state"] == "metric-from-priors" and s["factor"] == 1.0
    assert s["disagreement"] == pytest.approx(0.024) and s["trust"] == "model"
    assert "your distance says 2.4% longer than the phone's positions" in s["statement"]
    got = client.put(
        f"{API}/projects/{pid}/scale", json={"reconstruction": rec, "trust": "reference"}
    ).json()
    assert got["state"] == "from-reference" and got["factor"] == pytest.approx(1.024)
    (row,) = client.get(f"{API}/projects/{pid}/measurements").json()["measurements"]
    assert row["length_m"] == pytest.approx(1.024)
    back = client.put(f"{API}/projects/{pid}/scale", json={"reconstruction": rec, "trust": "model"})
    assert back.json()["factor"] == 1.0


def test_markers_keep_their_scale_and_uncertainty(client, app, pid):
    rec = fake_full(app, pid, "scaled-by-markers", markers={"check": 0.004, "markers": 2})
    add(client, pid, rec, *LONG)
    s = got_scale(client, pid)
    assert s["state"] == "from-markers" and s["uncertainty"] == 0.004 and s["checked"] is True
    (row,) = client.get(f"{API}/projects/{pid}/measurements").json()["measurements"]
    assert row["length_m"] == 1.0 and row["uncertainty_m"] == pytest.approx(
        math.hypot(0.004, math.sqrt(2) * 0.005)
    )


def test_a_small_length_carries_its_own_clicks(client, app, pid):
    rec = fake_full(app, pid, "scaled-by-markers", markers={"check": 0.001, "markers": 2})
    near = {"pixel": 0.01, "detail": 0.0}  # two pixels at each end are 0.02 of the model
    add(client, pid, rec, *SHORT, **near)
    add(client, pid, rec, *LONG, **near)
    rows = client.get(f"{API}/projects/{pid}/measurements").json()["measurements"]
    for row in rows:
        assert row["uncertainty_m"] == pytest.approx(math.sqrt(2) * 0.02, rel=0.01)


def test_gps_gives_a_length_no_uncertainty(client, app, pid):
    gps = {"usable": True, "uncertainty_rel": 0.003}
    rec = fake_full(app, pid, "metric-from-priors", gps=gps)
    add(client, pid, rec, *LONG)
    assert got_scale(client, pid)["gps"] is True
    (row,) = client.get(f"{API}/projects/{pid}/measurements").json()["measurements"]
    assert row["length_m"] == 1.0 and row["uncertainty_m"] is None


def test_the_phones_preview_is_one_frame_under_its_own_name(client, app, pid):
    project = app.state.store.get(pid)
    for _ in range(2):  # two sessions of the preview, as after a restart
        _, folder = project.new_reconstruction("preview")
        (folder / "preview.json").write_text(json.dumps({"scale_state": "metric-from-priors"}))
    made = add(client, pid, measure.PREVIEW, *LONG).json()
    assert made["current"] is True and made["length_m"] == 1.0
    # Project detail makes no runtime: it reads the kept preview.
    found = client.get(f"{API}/projects/{pid}").json()["scale"]
    assert found["factor"] == 1.0 and found["current"]["preview"] == measure.PREVIEW


def test_a_new_full_pass_keeps_the_old_measurements_and_offers_the_distance_again(client, app, pid):
    old = fake_full(app, pid)
    add(client, pid, old, *LONG)
    refer(client, pid, old, *LONG, distance="2", unit="m", note="the table")
    assert got_scale(client, pid)["earlier"] is None
    new = fake_full(app, pid)
    s = got_scale(client, pid)
    assert s["reconstruction"] == new and s["state"] == "arbitrary" and s["references"] == 0
    assert s["earlier"] == {"distance_m": 2.0, "typed": "2 m", "note": "the table"}
    (row,) = client.get(f"{API}/projects/{pid}/measurements").json()["measurements"]
    assert row["current"] is False and row["length_m"] == pytest.approx(2.0)


@pytest.mark.parametrize(
    "text, unit, metres",
    [
        ("2", "m", 2.0),
        ("2,5", "m", 2.5),
        ("250", "cm", 2.5),
        ("412", "mm", 0.412),
        ("10", "in", 0.254),
        ("6.5", "ft", 1.9812),
        (".5", "m", 0.5),
    ],
)
def test_units_are_converted(client, app, pid, text, unit, metres):
    rec = fake_full(app, pid)
    assert refer(client, pid, rec, *LONG, distance=text, unit=unit).status_code == 200
    assert got_scale(client, pid)["factor"] == pytest.approx(metres)


def test_the_typed_distance_is_as_good_as_its_last_digit_at_most_one_percent():
    assert scale.typed("2", "m")[1] == pytest.approx(0.02)  # not half a metre
    assert scale.typed("2.00", "m")[1] == pytest.approx(0.005)
    assert scale.typed("412", "mm")[1] == pytest.approx(0.0005)
    assert scale.of_metres(2.0) == pytest.approx(0.02)
    assert scale.of_metres(1.234) == pytest.approx(0.0005)


def test_the_pick_is_judged_by_the_screen_and_the_mesh():
    assert scale.end_sigma(1.0, None, None) == pytest.approx(0.005)
    assert scale.end_sigma(1.0, 0.0, 0.0) == pytest.approx(0.002)  # never perfect
    assert scale.end_sigma(1.0, 0.004, 0.0) == pytest.approx(0.008)
    assert scale.end_sigma(1.0, 0.0, 2.0) == pytest.approx(0.01)  # a flat face's big triangle
    assert scale.end_sigma(1.0, 0.004, 0.012) == pytest.approx(math.hypot(0.008, 0.006))


@pytest.mark.parametrize(
    "more",
    [
        {},
        {"distance_m": 0},
        {"distance_m": -2},
        {"distance_m": 2, "distance": "2", "unit": "m"},
        {"distance": "2"},
        {"unit": "m"},
        {"distance": "two", "unit": "m"},
        {"distance": "0", "unit": "m"},
        {"distance": "1e3", "unit": "m"},
        {"distance": "nan", "unit": "m"},
        {"distance": "2", "unit": "yd"},
        {"distance_m": 2, "sigma": -1},
        {"distance_m": 2, "note": "x" * 501},
    ],
)
def test_a_distance_that_is_none_is_refused(client, app, pid, more):
    rec = fake_full(app, pid)
    got = refer(client, pid, rec, *LONG, **more)
    assert got.status_code == 422, got.text


def test_a_stated_tolerance_is_used(client, app, pid):
    rec = fake_full(app, pid)
    refer(client, pid, rec, *LONG, distance="200", unit="cm", sigma=10)
    (ref,) = client.get(f"{API}/projects/{pid}/scale-references").json()["references"]
    assert ref["sigma_m"] == pytest.approx(0.1)


def test_a_paired_phone_reads_and_does_not_change(client, app, pid):
    rec = fake_full(app, pid)
    mid = add(client, pid, rec, *LONG).json()["id"]
    device = phone(client)
    base = f"{API}/projects/{pid}"
    for path in ("measurements", "scale", "scale-references"):
        assert device.get(f"{base}/{path}").status_code == 200, path
    body = {"reconstruction": rec, "a": [0, 0, 0], "b": [1, 0, 0]}
    for method, path, sent in (
        ("POST", "measurements", body),
        ("PATCH", f"measurements/{mid}", {"name": "Mine"}),
        ("DELETE", f"measurements/{mid}", None),
        ("PUT", "scale", {"reconstruction": rec, "trust": "model"}),
        ("PUT", "scale-reference", body | {"distance_m": 2}),
        ("DELETE", "scale-references/ref-x", None),
    ):
        got = device.request(method, f"{base}/{path}", json=sent)
        assert got.status_code == 403, (method, path, got.text)
    nobody = TestClient(client.app)
    assert nobody.get(f"{base}/measurements").status_code == 401


def test_a_paired_phone_takes_the_scale_of_no_named_pass(client, app, pid):
    earlier, newest = fake_full(app, pid), fake_full(app, pid)
    url = f"{API}/projects/{pid}/scale"
    device = phone(client)
    assert device.get(url).json()["reconstruction"] == newest
    for name in (earlier, newest, "preview", "rec-nothing", ""):
        got = device.get(url, params={"reconstruction": name})
        assert got.status_code == 403, (name, got.text)
        assert got.json()["detail"] == "only the Studio itself opens an earlier pass"
    for name in (earlier, newest):
        assert client.get(url, params={"reconstruction": name}).json()["reconstruction"] == name


def test_the_studio_names_only_a_finished_pass_of_the_project(client, app, pid):
    other = client.post(f"{API}/projects", json={"name": "Other"}).json()["id"]
    theirs = fake_full(app, other)
    project = app.state.store.get(pid)
    running, _ = project.new_reconstruction("full")
    preview, _ = project.new_reconstruction("preview")
    project.set_reconstruction_status(preview, "done")
    for name in (theirs, running, preview, "preview", "rec-nothing", ""):
        got = client.get(f"{API}/projects/{pid}/scale", params={"reconstruction": name})
        assert got.status_code == 404, (name, got.text)
        assert got.json()["detail"] == "no such full pass of this project"


def test_an_export_carries_the_measurements_and_the_scale(client, app, pid, tmp_path):
    rec = fake_full(app, pid)
    add(client, pid, rec, *LONG, name="Edge", pixel=0.001, detail=0.01)
    refer(client, pid, rec, *LONG, distance="2", unit="m")
    client.put(f"{API}/projects/{pid}/scale", json={"reconstruction": rec, "trust": "reference"})
    out = app.state.store.export(pid, tmp_path / "box.recce.zip")
    friend = ProjectStore(tmp_path / "friend")
    friend.root.mkdir(exist_ok=True)
    got = friend.import_archive(out)
    (row,) = measure.measurements(got)
    assert (row["name"], row["reconstruction"], row["a"], row["b"]) == ("Edge", rec, *LONG)
    (ref,) = measure.references(got)
    assert ref["distance_m"] == 2.0 and ref["typed"] == "2 m"
    assert measure.trust(got, rec) == "reference"


@pytest.mark.parametrize(
    "spoil",
    [
        "update measurements set a = '[1, 2]'",
        "update measurements set a = '[1, 2, 1e99]'",
        "update measurements set reconstruction = '../../x'",
        "update scale_references set distance_m = -1",
        "update scale_references set id = '../x'",
    ],
)
def test_an_archive_with_bad_measured_rows_is_refused(client, app, pid, tmp_path, spoil):
    rec = fake_full(app, pid)
    add(client, pid, rec, *LONG)
    refer(client, pid, rec, *LONG, distance_m=2)
    with app.state.store.get(pid).db() as conn:
        conn.execute(spoil)
    out = app.state.store.export(pid, tmp_path / "bad.recce.zip")
    got = client.post(
        f"{API}/projects/import-archive",
        files={"file": ("bad.recce.zip", out.read_bytes(), "application/zip")},
    )
    assert got.status_code == 422, got.text


def test_an_older_catalog_gains_the_measurement_tables(tmp_path):
    from recon.project import store as st

    made = ProjectStore(tmp_path).create("Before measuring")
    with made.db() as conn:
        for table in ("measurements", "scale_references", "scale_trust"):
            conn.execute(f"drop table {table}")
    meta = made.recce_dir / "project.json"
    meta.write_text(json.dumps({**json.loads(meta.read_text()), "project": 3}))
    st._migrated.clear()
    project = ProjectStore(tmp_path).get(made.id)
    assert measure.measurements(project) == [] and measure.references(project) == []
    assert measure.trust(project, "rec-1") == "model"
    assert json.loads(meta.read_text())["project"] == 5
