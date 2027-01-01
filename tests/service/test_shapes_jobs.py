"""Area, volume and section in a child: each way it can end ends in a stated reason (ADR-0054)."""

import math
import os
import time
from pathlib import Path

import pytest
import test_check_points as ring
from fastapi.testclient import TestClient
from shape_helpers import (
    API,
    FLOOR,
    RIM,
    add,
    fake_pass,
    figures,
    listed,
    made,
    spots,
    waited,
    write_ply,
)
from svc_helpers import AUTH, make_app
from test_control_points import GRID, give

from recon.project import shapes
from recon.service import shape_jobs
from test_shapes_bodies import grid


@pytest.fixture
def pid(client):
    return client.post(f"{API}/projects", json={"name": "Box"}).json()["id"]


@pytest.fixture
def child(monkeypatch):
    """The child's entry becomes one of tests/service/shape_children.py."""

    def use(name):
        monkeypatch.setenv("PYTHONPATH", str(Path(__file__).parent))
        monkeypatch.setattr(shape_jobs, "ENTRY", f"shape_children:{name}")

    return use


VOLUME = ("volume", {"corners": RIM})


def until(said, seconds=60):
    end = time.monotonic() + seconds
    while not said():
        assert time.monotonic() < end
        time.sleep(0.05)


@pytest.mark.parametrize("name,code", [("killed", "stopped"), ("refused_memory", "out_of_memory")])
def test_a_child_that_dies_says_why_and_stays_said(client, app, pid, child, name, code):
    rec = fake_pass(app, pid)
    child(name)
    row = made(client, pid, rec, *VOLUME)
    assert (row["state"], row["reason"]["code"], row["figures"]) == ("failed", code, [])
    assert listed(client, pid)[0]["reason"]["code"] == code  # not tried again on its own


def test_a_mesh_that_does_not_fit_in_memory_says_so(client, app, pid, child, monkeypatch):
    rec = fake_pass(app, pid)
    child("hungry")
    monkeypatch.setattr(shape_jobs, "MEMORY_GB", 0.3)
    row = made(client, pid, rec, *VOLUME)
    assert (row["state"], row["reason"]["code"]) == ("failed", "out_of_memory")


def test_a_child_that_takes_too_long_is_stopped(client, app, pid, child, monkeypatch):
    rec = fake_pass(app, pid)
    child("asleep")
    monkeypatch.setattr(shape_jobs, "TIME_S", 1.0)
    assert made(client, pid, rec, *VOLUME)["reason"]["code"] == "timed_out"


def test_working_then_cancelled_and_one_at_a_time(client, app, pid, child, monkeypatch):
    rec = fake_pass(app, pid)
    child("asleep")
    first = add(client, pid, rec, *VOLUME).json()
    second = add(client, pid, rec, *VOLUME).json()
    assert first["state"] == second["state"] == "working" and first["reason"] is None
    got = client.post(f"{API}/projects/{pid}/shapes/{second['id']}/cancel").json()
    assert (got["state"], got["reason"]["code"]) == ("failed", "cancelled")
    got = client.post(f"{API}/projects/{pid}/shapes/{first['id']}/cancel").json()
    assert got["reason"]["code"] == "cancelled"
    assert client.delete(f"{API}/projects/{pid}/shapes/{first['id']}").status_code == 200
    # The queue goes on after what was cancelled, and a retry works it out.
    monkeypatch.setattr(shape_jobs, "ENTRY", "recon.shapes.runner:make")
    client.post(f"{API}/projects/{pid}/shapes/{second['id']}/retry")
    row = waited(client, pid, second["id"])
    assert row["state"] == "done", row
    assert figures(row)["above"]["value"] == pytest.approx(4.0, rel=0.02)


def test_only_one_child_of_a_project_runs_at_a_time(client, app, pid, monkeypatch):
    rec = fake_pass(app, pid)
    running, most = [], []
    real = shape_jobs.child.run

    def run(stage, *args, **kwargs):
        # The Studio's phone copies start their children through the same function.
        if stage != "shapes":
            return real(stage, *args, **kwargs)
        running.append(1)
        most.append(len(running))
        time.sleep(0.2)
        running.pop()
        raise RuntimeError("enough")

    monkeypatch.setattr(shape_jobs.child, "run", run)
    ids = [add(client, pid, rec, *VOLUME).json()["id"] for _ in range(3)]
    for sid in ids:
        assert waited(client, pid, sid)["reason"]["code"] == "failed"
    assert max(most) == 1 and len(most) == 3


def test_a_studio_restarted_in_the_middle_says_it_was_interrupted(tmp_path, child):
    child("asleep")
    first = make_app(tmp_path)
    with TestClient(first, headers=AUTH) as client:
        pid = client.post(f"{API}/projects", json={"name": "Box"}).json()["id"]
        rec = fake_pass(first, pid)
        sid = add(client, pid, rec, *VOLUME).json()["id"]
    project = first.state.store.get(pid)
    assert shapes.get(project, sid)["result"]["code"] == "interrupted"
    # A Studio that was killed left `working` behind: the next one says the same.
    stored = shapes.get(project, sid)["result"]
    shapes.set_result(project, sid, {"state": "working", "key": stored["key"], "owner": "gone"})
    second = make_app(tmp_path)
    with TestClient(second, headers=AUTH) as client:
        (row,) = listed(client, pid)
        assert (row["state"], row["reason"]["code"]) == ("failed", "interrupted")


def test_a_deleted_shape_ends_its_child(client, app, pid, child):
    rec = fake_pass(app, pid)
    child("asleep")
    sid = add(client, pid, rec, *VOLUME).json()["id"]
    assert client.delete(f"{API}/projects/{pid}/shapes/{sid}").status_code == 200
    assert listed(client, pid) == []


def test_no_working_folder_is_left_behind(client, app, pid):
    rec = fake_pass(app, pid)
    made(client, pid, rec, *VOLUME)
    home = Path(os.environ.get("RECCE_DATA_DIR", "/nonexistent"))
    assert not list(home.rglob("recce-phone-*/shapes.json"))


# Level from surveyed points: the only up a pass says the sureness of.


def test_points_that_place_and_are_checked_give_level(client, app, monkeypatch):
    monkeypatch.setattr(ring, "ON_MODEL", GRID)  # twelve: four are held back as check points
    pid = client.post(f"{API}/projects", json={"name": "Ring"}).json()["id"]
    rec = ring.solved_pass(app, pid)
    folder = app.state.store.get(pid).reconstruction(rec)
    (folder / "products").mkdir()
    write_ply(folder / "products" / "mesh.ply", grid(-1, 1, -1, 1, 40))
    sheet = (folder / "datasheet.json").read_text()
    sheet = sheet.replace('"sfm"', '"products": [], "sfm"')
    (folder / "datasheet.json").write_text(sheet)
    wall = spots([[0, 0, 0], [0.5, 0, 0], [0, 0, 0.5]])
    before = add(client, pid, rec, "angle", {"plane": wall}, on="mesh")
    assert before.json()["detail"]["code"] == "level_unknown"
    give(client, pid)
    after = add(client, pid, rec, "angle", {"plane": wall}, on="mesh")
    assert after.status_code == 201, after.text
    # Up is the survey's, not the model's: survey = s * TURN * model + t.
    expected = math.degrees(math.acos(abs(ring.TURN[2, 1])))
    assert after.json()["figures"][0]["value"] == pytest.approx(expected, abs=1)


def test_a_floor_works_beside_the_points(client, app, pid):
    rec = fake_pass(app, pid)
    row = made(client, pid, rec, "angle", {"plane": FLOOR, "floor": FLOOR})
    assert figures(row)["angle"]["value"] == 0


@pytest.mark.parametrize(
    "result",
    [
        {"found": {"x": 1}},
        {"found": {"above": 1, "below": None, "empty_share": "much", "reasons": 3}},
        {"found": None},
        {"state": "failed", "code": "mostly_holes"},
    ],
)
def test_a_result_that_came_in_broken_is_said_and_can_be_worked_out_again(client, app, pid, result):
    rec = fake_pass(app, pid)
    row = made(client, pid, rec, *VOLUME)
    project = app.state.store.get(pid)
    stored = shapes.get(project, row["id"])["result"]
    shapes.set_result(project, row["id"], {"state": "done", "key": stored["key"]} | result)
    (got,) = listed(client, pid)
    assert (got["state"], got["reason"]["code"], got["figures"]) == ("failed", "failed", [])
    client.post(f"{API}/projects/{pid}/shapes/{row['id']}/retry")
    assert waited(client, pid, row["id"])["state"] == "done"


def test_the_pass_is_read_once_however_many_shapes_it_has(client, app, pid, monkeypatch):
    from recon.service import shape_figures

    rec = fake_pass(app, pid)
    wall = spots([[0, 0, 0], [1, 0, 0], [1, 1, 0]])
    for _ in range(3):
        assert add(client, pid, rec, "path", {"spots": wall}).status_code == 201
    calls = []
    real = shape_figures.level_of
    monkeypatch.setattr(shape_figures, "level_of", lambda *a: calls.append(1) or real(*a))
    assert len(listed(client, pid)) == 3 and len(calls) == 1


def test_a_long_section_is_thinned_to_a_size_that_is_kept():
    import json

    line = [[1234567.123456789, -1234567.987654321, 7654321.5]] * 100_000
    found = shape_jobs._bounded({"polylines": [line], "closed": [False]})
    assert found["capped"] and len(json.dumps(found)) < shapes.MOST_RESULT_BYTES * 0.8
