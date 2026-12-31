"""Control points that place a model (ADR-0049): the figures, the one scale, what is kept, who
may see where the survey is, and that nothing of a pass is rewritten but its record."""

import hashlib
import io
import json
import zipfile

import numpy as np
import pytest
import test_check_points as ring
import trimesh
from fastapi.testclient import TestClient
from test_check_points import API, SCALE, SHIFT, TURN, UNCHECKED, limits, read, solved_pass
from test_roles import phone

from recon.capture_set import YUP_TO_ZUP
from recon.service import check_points, pass_record, share

# The ring's fixtures, under their own names.
app, client, pid = ring.app, ring.client, ring.pid

# Twelve points over the model, labelled row by row: eight control and four check.
GRID = np.array(
    [
        [-0.45 + 0.3 * c, -0.35 + 0.35 * r, 0.1 * ((c + 2 * r) % 3)]
        for r in range(3)
        for c in range(4)
    ]
)  # fmt: skip


@pytest.fixture(autouse=True)
def twelve(monkeypatch):
    monkeypatch.setattr(ring, "ON_MODEL", GRID)


def survey(points=None):
    return ring.surveyed(ring.ON_MODEL if points is None else points)


def give(client, pid, points=None, observations=None, unit="m"):
    points = ring.points_csv(survey() if points is None else points)
    body = {"unit": unit, "points": points}
    body["observations"] = observations or ring.observations_csv()
    got = client.put(f"{API}/projects/{pid}/check-points", json=body)
    assert got.status_code == 200, got.text
    return got.json()


def roles(client, pid, placed=True, **more):
    got = client.put(f"{API}/projects/{pid}/check-points/roles", json={"placed": placed} | more)
    assert got.status_code == 200, got.text
    return got.json()


def of(said, role):
    return sorted((n for n, r in said["roles"].items() if r == role), key=lambda n: int(n[1:]))


def rows(said):
    return {r["label"]: r for r in said["result"]["points"]}


def scale_of(client, pid):
    return client.get(f"{API}/projects/{pid}/scale").json()


def test_files_given_place_the_model_at_once_and_hold_a_third(client, app, pid):
    solved_pass(app, pid)
    said = give(client, pid)
    placement = said["placement"]
    assert placement["state"] == "placed" and placement["checked"]
    assert placement["controls"] == {"given": 8, "used": 8}
    assert placement["checks"] == {"given": 4, "used": 4}
    assert said["result"]["error"]["points"] == 4 and said["result"]["error"]["max"] < 1e-5
    fit, origin = placement["fit"], np.array(placement["origin"])
    assert fit["scale"] == pytest.approx(SCALE)
    there = origin + fit["scale"] * GRID @ np.array(fit["rotation"]).T + fit["translation"]
    assert np.allclose(there, survey(), atol=1e-6)
    assert np.allclose(placement["up"], TURN.T @ [0, 0, 1], atol=1e-6)


def test_the_first_figure_is_at_check_points_alone(client, app, pid):
    solved_pass(app, pid)
    said = give(client, pid)
    control = of(said, "control")[0]
    moved = survey()
    moved[int(control[1:])] += [0, 0, 0.1]
    said = give(client, pid, moved)
    line = said["placement"]["line"]
    checks = [rows(said)[n]["error"] for n in of(said, "check")]
    assert line.startswith("At 4 check points: ") and line.endswith("Placed on 8 control points.")
    assert said["result"]["error"] == {
        "median": pytest.approx(float(np.median(checks))),
        "max": pytest.approx(max(checks)),
        "points": 4,
    }
    assert line.count("typical") == 1
    quiet = [n for n in of(said, "control") if not rows(said)[n]["far"]]
    assert all(rows(said)[n]["error"] is None for n in quiet)
    assert said["limit"].startswith("At 4 check points: ") and said["limit"] in limits(client, pid)


def test_moving_a_check_point_changes_its_error_and_not_the_placement(client, app, pid):
    solved_pass(app, pid)
    first = give(client, pid)
    check = of(first, "check")[0]
    moved = survey()
    moved[int(check[1:])] += [0.2, 0, 0]
    second = give(client, pid, moved)
    assert second["placement"]["fit"] == first["placement"]["fit"]
    assert rows(second)[check]["error"] == pytest.approx(0.2, abs=1e-6)
    assert second["placement"]["changed"] == [check]
    assert f"The coordinates of point {check} changed" in " ".join(second["placement"]["notes"])


def test_no_check_points_says_placed_not_checked(client, app, pid):
    solved_pass(app, pid)
    first = give(client, pid)
    said = roles(client, pid, roles=dict.fromkeys(of(first, "check"), "control"))
    placement = said["placement"]
    assert not placement["checked"] and placement["chosen"] == "person"
    assert placement["line"].startswith(
        "Placed, not checked. 12 points place the model and none is held back. Left out one at a"
        " time, each is off by "
    )
    assert any(n.startswith("The choice of roles was changed by hand") for n in placement["notes"])
    assert said["limit"].startswith("No accuracy check. Placed, not checked.")
    assert scale_of(client, pid)["uncertainty"] is None
    back = roles(client, pid, roles=None)
    assert back["placement"]["chosen"] == "default" and len(of(back, "check")) == 4


def test_three_control_points_place_and_give_no_figure(client, app, pid):
    solved_pass(app, pid)
    give(client, pid)
    three = {f"P{i}": "control" if i in (0, 3, 8) else "aside" for i in range(12)}
    said = roles(client, pid, roles=three)
    assert said["placement"]["state"] == "placed" and said["result"]["error"] is None
    assert "there is no figure for them" in said["placement"]["line"]
    assert any(n.startswith("Set aside, used for nothing: ") for n in said["placement"]["notes"])


def test_held_points_no_pass_can_use_leave_it_not_checked(client, app, pid):
    solved_pass(app, pid)
    first = give(client, pid)
    held = {int(n[1:]) for n in of(first, "check")}
    seen = ring.observations_csv()
    lines = [
        x
        for x in seen.splitlines()
        if int(x.split(",")[1][1:]) not in held or x.startswith(("DSC00000,", "other"))
    ]
    said = give(client, pid, observations="\n".join(lines) + "\n")
    assert of(said, "check") == of(first, "check")  # no control takes a held point's place
    assert said["placement"]["line"] == (
        "Placed, not checked: none of the 4 check points could be used in this pass."
    )


def test_too_few_control_points_place_nothing(client, app, pid):
    solved_pass(app, pid)
    give(client, pid)
    two = {f"P{i}": "control" if i < 2 else "aside" for i in range(12)}
    said = roles(client, pid, roles=two)
    assert said["placement"]["line"] == (
        "Not placed: 2 of 2 control points could be used, and it takes 3."
    )
    assert said["placement"]["fit"] is None and scale_of(client, pid)["state"] == "arbitrary"


def test_a_survey_that_does_not_fit_places_nothing(client, app, pid):
    solved_pass(app, pid)
    wrong = survey()
    wrong[:, 0] += 8 * np.sin(np.arange(12) * 2.0)
    said = give(client, pid, wrong)
    assert said["placement"]["state"] == "not-placed"
    line = said["placement"]["line"]
    assert line.startswith("The model does not fit these points: ")
    assert line.endswith("The model is not placed.")


def test_a_bad_control_point_is_named_and_still_used(client, app, pid):
    solved_pass(app, pid)
    first = give(client, pid)
    bad = of(first, "control")[1]
    moved = survey()
    moved[int(bad[1:])] += [0, 0, 0.1]
    said = give(client, pid, moved)
    assert rows(said)[bad]["far"] and said["placement"]["controls"] == {"given": 8, "used": 8}
    (note,) = [n for n in said["placement"]["notes"] if "stands out" in n]
    assert note.startswith(f"Point {bad} stands out: off by ")
    assert note.endswith("It is used. Set it aside, or check its height and where it is marked.")
    assert said["placement"]["fit"] != first["placement"]["fit"]
    assert "1 point stands out." in said["limit"] and bad not in said["limit"]


def test_controls_on_a_line_size_and_do_not_turn(client, app, pid, monkeypatch):
    along = np.array([[-0.45 + 0.08 * i, 0.004 * (i % 2), 0.2] for i in range(10)])
    monkeypatch.setattr(ring, "ON_MODEL", along)
    solved_pass(app, pid)
    said = give(client, pid)
    placement = said["placement"]
    assert placement["state"] == "size-only" and placement["up"] is None
    assert placement["line"] == (
        "Sized from the points, not turned or placed: the control points lie nearly on a line."
    )
    assert placement["fit"]["rotation"] is None and placement["origin"] is None
    scale = scale_of(client, pid)
    assert scale["state"] == "from-points" and scale["factor"] == pytest.approx(SCALE, rel=1e-3)
    assert scale["uncertainty"] is None and not scale["checked"]


def test_a_mirrored_survey_is_said_and_does_not_turn_the_model_over(client, app, pid, monkeypatch):
    flat = GRID * [1, 1, 0]
    monkeypatch.setattr(ring, "ON_MODEL", flat)
    solved_pass(app, pid)
    said = give(client, pid, SCALE * (flat * [1, -1, 1]) + SHIFT)
    placement = said["placement"]
    assert placement["state"] == "size-only" and placement["up"] is None
    assert placement["line"] == (
        "Not turned or placed: the surveyed points fit only as a mirror image. Check the order of"
        " the columns."
    )
    assert placement["fit"]["rotation"] is None and placement["origin"] is None
    assert scale_of(client, pid)["factor"] == pytest.approx(SCALE)
    assert any(n.startswith("The survey's up points the opposite way") for n in placement["notes"])
    assert "points the opposite way" in said["limit"]


def test_map_coordinates_keep_millimetres(client, app, pid):
    solved_pass(app, pid)
    there = SCALE * GRID @ TURN.T + [512_345.0, 4_649_734.0, 210.0]
    there[5] += [0, 0, 0.004]
    said = give(client, pid, there)
    check = [rows(said)[n]["error"] for n in of(said, "check")]
    assert max(check) < 0.005
    fit, origin = said["placement"]["fit"], np.array(said["placement"]["origin"])
    assert max(map(abs, fit["translation"])) < 10
    mine = origin + fit["scale"] * GRID @ np.array(fit["rotation"]).T + fit["translation"]
    assert np.abs(np.delete(mine - there, 5, axis=0)).max() < 0.002


def test_the_size_is_compared_without_the_points_own_factor(client, app, pid):
    rec = solved_pass(app, pid, state="metric-from-priors")  # a model unit is shown as 1 m
    said = give(client, pid)
    assert scale_of(client, pid)["factor"] == pytest.approx(SCALE)
    assert said["result"]["size"]["percent"] == pytest.approx(-50)
    assert said["result"]["size"]["words"] == (
        "The size comes from the control points. The phone's positions say 50.0% shorter. The"
        " points' size differs from the phone's positions by 2 times: check the unit of the points."
    )
    # And for check points alone a typed distance is not taken for the model's own size.
    off = roles(client, pid, placed=False)
    reference(client, pid, rec, metres=7.0)
    off = read(client, pid)
    assert off["result"]["size"]["percent"] == pytest.approx(-50)


def reference(client, pid, rec, metres):
    body = {"reconstruction": rec, "a": [0, 0, 0], "b": [1, 0, 0], "distance_m": metres}
    got = client.put(f"{API}/projects/{pid}/scale-reference", json=body)
    assert got.status_code == 200, got.text
    return got.json()


def test_points_win_over_markers_and_distances_which_are_stated(client, app, pid):
    rec = solved_pass(app, pid, state="scaled-by-markers")
    give(client, pid)
    reference(client, pid, rec, metres=2.1)
    client.put(f"{API}/projects/{pid}/scale", json={"reconstruction": rec, "trust": "reference"})
    said = scale_of(client, pid)
    assert said["state"] == "from-points" and said["factor"] == pytest.approx(SCALE)
    assert said["statement"] == (
        "The size comes from the control points. The printed markers say 50.0% shorter. Your"
        " distance says 5.0% longer. The points' size differs from the printed markers by 2 times:"
        " check the unit of the points."
    )
    sheet = client.get(f"{API}/projects/{pid}/datasheet").json()
    assert (sheet["scale"]["state"], sheet["scale"]["source"]) == ("from-points", "points")
    assert sheet["scale"]["statement"] == said["statement"] and UNCHECKED not in sheet["limits"]
    rec_points = {"reconstruction": rec, "a": [0, 0, 0], "b": [1, 0, 0]}
    row = client.post(f"{API}/projects/{pid}/measurements", json=rec_points).json()
    assert row["length_m"] == pytest.approx(SCALE) and row["uncertainty_m"] is not None


def test_a_measurement_has_no_plus_minus_where_nothing_is_checked(client, app, pid):
    rec = solved_pass(app, pid)
    first = give(client, pid)
    roles(client, pid, roles=dict.fromkeys(of(first, "check"), "control"))
    body = {"reconstruction": rec, "a": [0, 0, 0], "b": [1, 0, 0]}
    row = client.post(f"{API}/projects/{pid}/measurements", json=body).json()
    assert row["length_m"] == pytest.approx(SCALE) and row["uncertainty_m"] is None


def test_an_unknown_unit_places_and_gives_no_metres(client, app, pid):
    solved_pass(app, pid)
    said = give(client, pid, unit="unknown")
    assert said["placement"]["state"] == "placed" and said["placement"]["fit"]
    assert scale_of(client, pid)["state"] == "arbitrary"
    assert any("no metres" in n for n in said["placement"]["notes"])
    assert "units of the points" in said["placement"]["line"]


def hashes(folder):
    return {
        str(p.relative_to(folder)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(folder.rglob("*"))
        if p.is_file() and p.name != pass_record.NAME
    }


def test_placing_changes_no_file_of_the_pass_but_its_record(client, app, pid):
    rec = solved_pass(app, pid)
    folder = app.state.store.get(pid).reconstruction(rec)
    (folder / "products").mkdir()
    (folder / "products" / "mesh.glb").write_bytes(b"glTF-as-made")
    (folder / pass_record.NAME).write_text(json.dumps({"format": 1, "scale": {"state": "x"}}))
    before = hashes(folder)
    said = give(client, pid)
    client.get(f"{API}/projects/{pid}/datasheet")
    record = pass_record.read(folder)["scale"]
    assert hashes(folder) == before and record["state"] == "x"
    points = record["points"]
    assert points["roles"] == said["roles"] and points["unit"] == "m"
    assert points["origin"] == said["placement"]["origin"]
    assert points["similarity"] == said["placement"]["fit"]
    assert set(points["files"]) == {"points", "observations"}
    assert points["figures"]["checks"] == {"given": 4, "used": 4}
    roles(client, pid, placed=False)
    assert pass_record.read(folder)["scale"] == {"state": "x"}
    roles(client, pid)
    assert "points" in pass_record.read(folder)["scale"]
    client.delete(f"{API}/projects/{pid}/check-points")
    assert pass_record.read(folder)["scale"] == {"state": "x"}


def test_a_pass_that_finishes_with_points_given_has_them_in_its_record(client, app, pid):
    give(client, pid)
    rec = solved_pass(app, pid)
    project = app.state.store.get(pid)
    (project.reconstruction(rec) / pass_record.NAME).write_text('{"format": 1, "scale": {}}')
    check_points.record_points(project, rec)  # what the full pass calls when it is done
    assert pass_record.read(project.reconstruction(rec))["scale"]["points"]["state"] == "placed"


def test_turning_placement_off_restores_the_scale(client, app, pid):
    solved_pass(app, pid, state="metric-from-priors")
    before = scale_of(client, pid)
    sheet = client.get(f"{API}/projects/{pid}/datasheet").json()["scale"]
    give(client, pid)
    assert scale_of(client, pid)["state"] == "from-points"
    said = roles(client, pid, placed=False)
    assert said["placement"]["state"] == "off" and said["placement"]["fit"] is None
    assert scale_of(client, pid) == before
    assert client.get(f"{API}/projects/{pid}/datasheet").json()["scale"] == sheet
    assert said["limit"].startswith("Checked at 12 of 12 surveyed points")
    roles(client, pid)
    client.delete(f"{API}/projects/{pid}/check-points")
    assert scale_of(client, pid) == before


def test_an_existing_check_only_project_is_not_moved(client, app, pid):
    solved_pass(app, pid)
    give(client, pid)
    folder = app.state.store.get(pid).path / "references" / "check_points"
    (folder / "roles.json").unlink()  # as a project has it from before roles were kept
    said = read(client, pid)
    assert said["placement"]["state"] == "off" and len(of(said, "check")) == 4
    assert said["result"]["error"]["points"] == 12
    assert scale_of(client, pid)["state"] == "arbitrary"
    give(client, pid, unit="mm")  # replacing the files does not place it either
    assert read(client, pid)["placement"]["state"] == "off"
    assert not (folder / "roles.json").exists()
    placed = roles(client, pid)
    assert placed["placement"]["state"] == "placed" and len(of(placed, "check")) == 4


def test_a_replaced_file_keeps_roles_and_places_only_new_labels(client, app, pid, monkeypatch):
    solved_pass(app, pid)
    give(client, pid)
    said = roles(client, pid, roles={"P0": "aside"})
    kept = said["roles"]
    more = np.vstack([GRID, [[0.0, 0.0, 0.4], [0.1, 0.1, 0.5], [-0.2, 0.0, 0.3]]])
    monkeypatch.setattr(ring, "ON_MODEL", more)
    said = give(client, pid, survey(more), ring.observations_csv())
    assert {n: said["roles"][n] for n in kept} == kept
    assert set(said["roles"]) - set(kept) == {"P12", "P13", "P14"}
    assert said["placement"]["state"] == "placed"


def test_the_roles_route_refuses_what_it_cannot_set(client, app, pid):
    url = f"{API}/projects/{pid}/check-points/roles"
    assert client.put(url, json={"placed": True}).status_code == 404
    solved_pass(app, pid)
    give(client, pid)
    for body in (
        {},
        {"placed": "yes please"},
        {"placed": True, "roles": {"nobody": "check"}},
        {"placed": True, "roles": {"P1": "pilot"}},
        {"placed": True, "roles": {"P1": 3}},
        {"placed": True, "roles": ["P1"]},
        {"placed": True, "roles": {f"x{i}": "check" for i in range(201)}},
        {"placed": True, "other": 1},
    ):
        assert client.put(url, json=body).status_code == 422, body
    assert read(client, pid)["placement"]["chosen"] == "default"
    other = phone(client)
    assert other.put(url, json={"placed": False}).status_code == 403
    assert TestClient(app).put(url, json={"placed": False}).status_code == 401


@pytest.mark.parametrize(
    "broken",
    [b"not json", b"[" * 100_000, b"\xff\xfe\x00", b'{"format": 1}', b" " * (2 << 20)],
)
def test_a_broken_roles_file_places_nothing_and_breaks_nothing(client, app, pid, broken):
    solved_pass(app, pid)
    give(client, pid)
    path = app.state.store.get(pid).path / "references" / "check_points" / "roles.json"
    path.write_bytes(broken)
    said = read(client, pid)
    assert said["placement"]["state"] == "off" and said["placement"]["notes"]
    assert scale_of(client, pid)["state"] == "arbitrary"
    assert client.get(f"{API}/projects/{pid}/datasheet").status_code == 200
    assert roles(client, pid)["placement"]["state"] == "placed"


def test_every_point_has_a_role_when_the_points_are_given_alone(client, app, pid):
    solved_pass(app, pid)
    body = {"unit": "m", "points": ring.points_csv(survey())}
    got = client.put(f"{API}/projects/{pid}/check-points", json=body)
    assert got.status_code == 200, got.text
    alone = got.json()["roles"]
    assert len(of(got.json(), "check")) == 4 and len(alone) == 12
    # The observations that come later change no role, and place the model.
    said = client.put(
        f"{API}/projects/{pid}/check-points",
        json={"unit": "m", "observations": ring.observations_csv()},
    ).json()
    assert said["roles"] == alone and said["placement"]["state"] == "placed"


def test_a_file_that_sees_some_points_once_is_read_as_before(client, app, pid):
    """Roles are of the points seen twice alone, however many labels there are."""
    solved_pass(app, pid)
    seen = ring.observations_csv(only=lambda camera, label: label < 8 or camera == 0)
    said = give(client, pid, observations=seen)
    assert said["roles"] == {f"P{i}": "control" for i in range(8)}
    assert said["placement"]["controls"] == {"given": 8, "used": 8}
    assert said["placement"]["checks"] == {"given": 0, "used": 0}
    assert said["placement"]["line"].startswith(
        "Placed, not checked. 8 points place the model and none is held back. Left out one at a"
        " time, each is off by "
    )


def test_the_backup_carries_the_roles(client, app, pid):
    give(client, pid)
    catalog = client.get(f"{API}/catalogs").json()["open"]
    got = client.get(f"{API}/catalogs/{catalog}/backup/file?what=lean")
    with zipfile.ZipFile(io.BytesIO(got.content)) as z:
        assert any(n.endswith("references/check_points/roles.json") for n in z.namelist())


def test_phone_share_and_agent_get_no_origin(client, app, pid):
    rec = solved_pass(app, pid)
    said = give(client, pid)
    origin = said["placement"]["origin"]
    assert origin[0] > 400
    other = phone(client)
    seen = other.get(f"{API}/projects/{pid}/check-points").json()
    assert seen["placement"]["fit"] is None and seen["placement"]["origin"] is None
    assert seen["placement"]["line"] == said["placement"]["line"]
    project = app.state.store.get(pid)
    elsewhere = [
        seen,
        other.get(f"{API}/projects/{pid}/datasheet").json(),
        other.get(f"{API}/projects/{pid}/scale").json(),
        client.get(f"{API}/agent-view/projects/{pid}/quality").json(),
        check_points.in_sheet(project, project.reconstruction(rec), {"limits": [UNCHECKED]}),
        share.scale_sentence({"state": "from-points", "uncertainty": 0.001, "references": 0}, ""),
    ]
    text = json.dumps(elsewhere)
    for value in (*origin, *survey()[0]):
        assert str(int(value)) + "." not in text
    assert "origin" not in json.dumps(elsewhere[1:])


def mesh_glb():
    box = trimesh.creation.box((0.4, 0.3, 0.2))
    return trimesh.Scene(box).export(file_type="glb")


def test_an_export_of_a_placed_pass_carries_the_way_to_the_survey(client, app, pid):
    rec = solved_pass(app, pid)
    folder = app.state.store.get(pid).reconstruction(rec)
    (folder / "products").mkdir()
    (folder / "products" / "mesh.glb").write_bytes(mesh_glb())
    said = give(client, pid)
    url = f"{API}/projects/{pid}/model-export?formats=ply"
    got = client.get(url)
    assert got.status_code == 200, got.text
    with zipfile.ZipFile(io.BytesIO(got.content)) as z:
        placement = json.loads(z.read("placement.json"))
    assert placement["origin"] == said["placement"]["origin"] and placement["unit"] == "m"
    assert "y up" in placement["frame"]
    point = np.array([0.1, 0.2, 0.3])  # in the files' own axes
    matrix = np.array(placement["matrix"])
    there = np.array(placement["origin"]) + (matrix @ [*point, 1])[:3]
    model = np.array(YUP_TO_ZUP) @ point
    assert np.allclose(there, SCALE * model @ TURN.T + SHIFT, atol=1e-5)
    with zipfile.ZipFile(io.BytesIO(phone(client).get(url).content)) as z:
        assert "placement.json" not in z.namelist()
    roles(client, pid, placed=False)
    with zipfile.ZipFile(io.BytesIO(client.get(url).content)) as z:
        assert "placement.json" not in z.namelist()
