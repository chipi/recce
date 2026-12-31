"""Control points (ADR-0049): a pass with two frames, roles after a replaced file, the record's
cost and its one lock."""

import io
import json
import threading
import time
import zipfile

import numpy as np
import pytest
import test_check_points as ring
import test_control_points as placing
from test_check_points import API, solved_pass

from recon.ruler import control_points
from recon.service import check_points, pass_record

app, client, pid, twelve = ring.app, ring.client, ring.pid, placing.twelve

APART = (
    "The placement covers the dense mesh, the point cloud and the splat, not the fused mesh or"
    " the textured mesh: they were built in another frame."
)


def two_frames(app, pid, solve: dict, state="metric-from-priors") -> str:
    """A pass as `_check_one_frame` sees it: the fused mesh in the device's frame, the cameras and
    the dense products in the solve's own."""
    rec = solved_pass(app, pid, state=state)
    folder = app.state.store.get(pid).reconstruction(rec)
    sheet = json.loads((folder / "datasheet.json").read_text())
    own = "the model's own" if "scale" in solve or "upright" in solve else "the device's"
    sheet["mesh"] = {"unit": "m"}
    sheet["sfm"] |= solve
    sheet["products"] = [
        {"kind": kind, "frame": frame, "unit": unit}
        for kinds, frame, unit in (
            (("mesh", "mesh_ply", "mesh_textured"), "the device's", "m"),
            (("mesh_dense", "points", "splat"), own, "model units"),
        )
        for kind in kinds
    ]
    (folder / "datasheet.json").write_text(json.dumps(sheet))
    (folder / "products").mkdir()
    for name in ("mesh.glb", "mesh_dense.glb"):
        (folder / "products" / name).write_bytes(placing.mesh_glb())
    return rec


def exported(client, pid, product):
    url = f"{API}/projects/{pid}/model-export?formats=ply&product={product}"
    got = client.get(url)
    assert got.status_code == 200, got.text
    with zipfile.ZipFile(io.BytesIO(got.content)) as z:
        return z.namelist()


@pytest.mark.parametrize(
    "solve", [{"scale": "arbitrary", "upright": {"determined": True}}, {"frame_from": "none"}]
)
def test_a_placement_covers_only_what_is_in_the_cameras_frame(client, app, pid, solve):
    two_frames(app, pid, solve)
    said = placing.give(client, pid)
    placement = said["placement"]
    assert placement["state"] == "placed" and placement["up"] is None
    scale = placing.scale_of(client, pid)
    assert scale["state"] == "metric-from-priors" and scale["factor"] == 1.0
    assert said["result"]["size"]["words"] == "" and said["result"]["size"]["percent"] is None
    assert APART in placement["notes"] and APART in said["limit"]
    assert "no metres" not in said["limit"]
    assert "placement.json" not in exported(client, pid, "mesh")
    assert "placement.json" in exported(client, pid, "mesh_dense")


def test_check_points_alone_compare_no_size_across_two_frames(client, app, pid):
    two_frames(app, pid, {"scale": "arbitrary"})
    placing.give(client, pid)
    said = placing.roles(client, pid, placed=False)
    assert said["result"]["size"] == {"state": "no-fit", "percent": None, "words": ""}


def many(count):
    rng = np.random.default_rng(7)
    return rng.uniform(-0.45, 0.45, (count, 3)) * [1, 1, 0.3]


def test_a_replaced_file_under_the_default_choice_holds_points_of_the_old_and_the_new(
    client, app, pid, monkeypatch
):
    everything = many(31)
    monkeypatch.setattr(ring, "ON_MODEL", everything[:10])
    solved_pass(app, pid)
    said = placing.give(client, pid)
    assert placing.of(said, "check") == []
    monkeypatch.setattr(ring, "ON_MODEL", everything)
    said = placing.give(client, pid, placing.survey(everything), ring.observations_csv())
    surveyed = dict(zip((f"P{i}" for i in range(31)), placing.survey(everything), strict=True))
    seen = control_points.parse_observations(ring.observations_csv(), "o")
    assert said["roles"] == control_points.default_roles(surveyed, seen)
    assert said["placement"]["chosen"] == "default" and said["placement"]["moved"] == {}


def test_only_what_the_person_changed_is_said_to_be_changed(client, app, pid, monkeypatch):
    everything = many(31)
    monkeypatch.setattr(ring, "ON_MODEL", everything[:10])
    solved_pass(app, pid)
    placing.give(client, pid)
    placing.roles(client, pid, roles={"P3": "aside"})
    monkeypatch.setattr(ring, "ON_MODEL", everything)
    said = placing.give(client, pid, placing.survey(everything), ring.observations_csv())
    assert said["placement"]["moved"] == {"P3": "aside"}
    assert "The choice of roles was changed by hand: P3 set aside." in said["placement"]["notes"]
    back = placing.roles(client, pid, roles={"P3": "control"})
    assert back["placement"]["moved"] == {} and back["placement"]["chosen"] == "default"


def twenty_passes(app, pid):
    project = app.state.store.get(pid)
    recs = [solved_pass(app, pid) for _ in range(20)]
    for rec in recs:
        record = project.reconstruction(rec) / pass_record.NAME
        record.write_text('{"format": 1, "scale": {}}')
    return project, recs


def test_a_role_change_answers_before_the_other_passes_records(client, app, pid, monkeypatch):
    placing.give(client, pid)
    project, recs = twenty_passes(app, pid)
    shown = project.latest_reconstruction("full", status="done").name
    held = threading.Event()
    real = check_points.record_points

    def record(project, rec):
        if rec != shown:
            held.wait(30)
        real(project, rec)

    monkeypatch.setattr(check_points, "record_points", record)
    said = placing.roles(client, pid, roles={"P0": "aside"})
    of = {rec: pass_record.read(project.reconstruction(rec))["scale"].get("points") for rec in recs}
    assert of[shown]["roles"] == said["roles"]
    assert [rec for rec, points in of.items() if points] == [shown]
    held.set()
    check_points.wait_for_records()
    for rec in recs:
        record = pass_record.read(project.reconstruction(rec))["scale"]["points"]
        assert record["roles"] == said["roles"]


def test_the_shown_pass_is_not_computed_again_after_its_siblings(client, app, pid, monkeypatch):
    placing.give(client, pid)
    twenty_passes(app, pid)
    placing.roles(client, pid, roles={"P0": "aside"})
    check_points.wait_for_records()
    computed = []
    real = check_points._computed
    monkeypatch.setattr(
        check_points, "_computed", lambda *a, **k: computed.append(a[0]) or real(*a, **k)
    )
    ring.read(client, pid)
    assert computed == []


def test_two_notes_of_one_record_do_not_undo_each_other(app, pid, monkeypatch, client):
    rec = solved_pass(app, pid)
    project = app.state.store.get(pid)
    path = project.reconstruction(rec) / pass_record.NAME
    path.write_text('{"format": 1, "scale": {}}')
    real = pass_record.atomic_write

    def slow(*args):
        time.sleep(0.2)
        real(*args)

    monkeypatch.setattr(pass_record, "atomic_write", slow)
    first = threading.Thread(target=pass_record.note_scale, args=(project, rec))
    first.start()
    time.sleep(0.05)
    pass_record.note_points(project, rec, {"state": "placed"})
    first.join()
    said = json.loads(path.read_text())["scale"]
    assert said["points"] == {"state": "placed"} and said["trust"] == "model"
