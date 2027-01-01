"""Where scale bars stand among the other sources of a model's size, and the passes they give
nothing to."""

import bars_helpers as b
import marks_helpers as m
import pytest
from fastapi.testclient import TestClient

from recon.service import measure_api


@pytest.fixture
def client(tmp_path):
    with TestClient(m.made(tmp_path), headers=m.AUTH) as c:
        yield c


def rec_of(client, pid):
    return b.scale(client, pid)["reconstruction"]


OWN = {
    "exact poses": {"state": "metric", "statement": "Exact."},
    "the phone's positions": {"state": "metric-from-priors"},
    "the GPS in the photographs' files": {
        "state": "metric-from-priors",
        "gps": {"usable": True, "uncertainty_rel": 0.05},
    },
    "the printed markers": {
        "state": "scaled-by-markers",
        "statement": "Sized from 2 printed markers.",
        "markers": {"check": 0.001},
    },
}


@pytest.mark.parametrize(("named", "sheet"), OWN.items())
def test_a_model_with_its_own_metres_keeps_them_and_bars_check_it(client, named, sheet):
    pid = b.start(client, sheet)
    own = b.scale(client, pid)
    b.give(client, pid)
    found = b.scale(client, pid)
    assert (found["state"], found["factor"]) == (own["state"], 1.0)
    assert found["trust"] == "model" and found["disagreement"] == pytest.approx(1.0, rel=1e-4)
    assert f"But your bar says 100.0% longer than {named}." in found["statement"]
    body = {"reconstruction": rec_of(client, pid), "trust": "reference"}
    trusted = client.put(f"{b.API}/projects/{pid}/scale", json=body).json()
    assert trusted["state"] == "from-bars"
    assert trusted["factor"] == pytest.approx(b.TIMES, rel=1e-5)
    assert f"It differs from {named} by 100.0%." in trusted["statement"]
    history = client.get(f"{b.API}/projects/{pid}").json()["history"]
    assert any(h["what"].endswith(": the lengths given") for h in history), history[:3]


def test_bars_that_match_the_models_own_metres_are_a_check_of_it(client):
    pid = b.start(client, OWN["the phone's positions"])
    b.give(client, pid, length=b.said("Red", 1))
    b.give(client, pid, "Blue", length=b.said("Blue", 1))
    found = b.scale(client, pid)
    assert found["state"] == "metric-from-priors" and found["checked"] is True
    assert "Checked: your bars say 0.0% " in found["statement"]
    assert "not checked against a reference" not in found["statement"]


def typed(client, pid, times):
    a, c = m.scene.TARGETS[4], m.scene.TARGETS[1]
    body = {
        "reconstruction": rec_of(client, pid),
        "a": a.tolist(),
        "b": c.tolist(),
        "distance_m": float(((a - c) ** 2).sum() ** 0.5 * times),
    }
    got = client.put(f"{b.API}/projects/{pid}/scale-reference", json=body)
    assert got.status_code == 200, got.text


def test_bars_and_typed_distances_are_combined_and_each_is_named(client):
    pid = b.start(client)
    typed(client, pid, b.TIMES * 1.001)
    assert b.scale(client, pid)["state"] == "from-reference"
    b.give(client, pid)
    found = b.scale(client, pid)
    assert found["state"] == "from-bars" and found["references"] == 1 and found["checked"]
    assert b.TIMES < found["factor"] < b.TIMES * 1.001
    assert found["statement"].startswith("Size from 1 bar and 1 distance you gave, within ")
    assert "Your distance says 0.1% longer than your bar." in found["statement"]


def survey(client, pid):
    m.give(client, pid, m.scene.observations_csv())


def test_control_points_come_first_and_bars_are_stated_against_them(client):
    pid = b.start(client)
    b.give(client, pid)
    survey(client, pid)
    found = b.scale(client, pid)
    assert found["state"] == "from-points" and found["factor"] == pytest.approx(1.0, rel=1e-4)
    assert "Your bar says 100.0% longer." in found["statement"]
    assert "differs from your bar by 2 times: check the unit of the points." in found["statement"]
    assert found["disagreement"] == pytest.approx(1.0, rel=1e-3)


def test_a_bar_end_is_no_surveyed_point(client):
    pid = b.start(client)
    survey(client, pid)
    before = client.get(f"{b.API}/projects/{pid}/check-points").json()["result"]
    overview = m.overview(client, pid)
    b.give(client, pid, length=b.said("Red", 1))
    assert m.overview(client, pid) == overview
    after = client.get(f"{b.API}/projects/{pid}/check-points").json()["result"]
    # The size's sentence names the bar as it names a typed distance; no figure changes.
    assert "Your bar says the same within 0.1%." in after["size"].pop("words")
    before["size"].pop("words")
    assert after == before
    project = client.app.state.store.get(pid)
    marks = project.layout.file("references/check_points/marks.json")
    assert not marks.exists() or '"marks":[]' in marks.read_text()


def test_a_pass_in_two_frames_gets_no_size_from_bars(client):
    pid = b.start(client, frames=2)
    b.give(client, pid)
    found = b.scale(client, pid)
    assert found["state"] == "arbitrary" and found["factor"] is None
    why = "Scale bars give this pass no size: its fused surface and its cameras are in different"
    assert why in found["statement"] and found["bars"]["used"] == 0
    listed = b.listing(client, pid)
    assert listed["bars"][0]["sized"] is None


def test_bars_size_a_full_pass_and_not_the_preview(client):
    pid = b.start(client)
    b.give(client, pid)
    project = client.app.state.store.get(pid)
    found = measure_api.Scales(project).effective("preview")
    assert found["state"] == "arbitrary"
    assert "Scale bars size a full pass, not the preview." in found["statement"]


def test_before_a_pass_bars_are_marked_and_wait(client):
    pid = b.start(client)
    project = client.app.state.store.get(pid)
    with project.db() as conn:
        conn.execute("delete from reconstructions")
    b.give(client, pid)
    listed = b.listing(client, pid)
    assert listed["reconstruction"] is None and listed["bars"][0]["ends"]["a"]["marks"] == 4
    assert listed["bars"][0]["why"] == "no full pass has placed the photographs yet"


def test_each_kind_is_stated_where_they_only_check_the_models_metres(client):
    pid = b.start(client, OWN["the phone's positions"])
    typed(client, pid, 1.001)
    b.give(client, pid, length=b.said("Red", 1))
    found = b.scale(client, pid)
    assert found["state"] == "metric-from-priors"
    assert "Your distance says 0.1% longer than your bar." in found["statement"]
