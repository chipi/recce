"""What a measured shape may claim, serve and read back (ADR-0054, ADR-0050)."""

import json
import math
import threading

import numpy as np
import pytest
import test_check_points as ring
from shape_helpers import (
    API,
    FLOOR,
    RIM,
    add,
    fake_pass,
    figures,
    listed,
    made,
    notes,
    spots,
    write_glb,
)
from test_control_points import GRID, give

from recon.project import shapes
from recon.ruler import control_points
from recon.service import check_points, photo_views
from recon.stages.datasheet import UP_NOT_CHECKED
from test_shapes_bodies import grid, join


@pytest.fixture
def pid(client):
    return client.post(f"{API}/projects", json={"name": "Box"}).json()["id"]


def floor_with_holes(*squares, n=200):
    """A floor 0..1 with square holes, each (x, y, side)."""
    from recon.shapes.mesh import mesh_of

    mesh = grid(0, 1, 0, 1, n)
    c = mesh.vertices[mesh.triangles].mean(axis=1)
    cut = np.zeros(len(c), bool)
    for x, y, side in squares:
        cut |= (abs(c[:, 0] - x) < side / 2) & (abs(c[:, 1] - y) < side / 2)
    return mesh_of(mesh.vertices, mesh.triangles[~cut])


def text_of(row, code):
    (said,) = [n["text"] for n in row["notes"] if n["code"] == code]
    return said


# The holes


def test_a_range_says_what_the_fill_does_not_cover(client, app, pid):
    rec = fake_pass(app, pid, floor_with_holes((0.5, 0.5, 0.15)))
    row = made(client, pid, rec, "volume", {"corners": FLOOR})
    said = text_of(row, "holes_range")
    assert "filled level with the surface round it" in said
    assert "a deeper pit or a higher peak inside a hole is not covered" in said
    assert "covers the holes" not in said


def test_one_hole_wide_against_the_outline_gives_no_range(client, app, pid):
    rec = fake_pass(app, pid, floor_with_holes((0.5, 0.5, 0.33)))
    row = made(client, pid, rec, "volume", {"corners": FLOOR})
    assert (row["state"], row["figures"], row["reason"]["code"]) == ("refused", [], "big_hole")
    # As much missing in small holes is still a range.
    many = [(x, y, 0.11) for x in (0.3, 0.5, 0.7) for y in (0.3, 0.7)]
    rec = fake_pass(app, pid, floor_with_holes(*many))
    row = made(client, pid, rec, "volume", {"corners": FLOOR})
    assert row["state"] == "done" and row["figures"][0]["range"]


def test_a_roof_over_unreconstructed_ground_gives_no_figure(client, app, pid):
    roof = grid(0.5, 1.2, -0.2, 1.2, 40, height=lambda x, y: 0 * x + 0.2)
    rec = fake_pass(app, pid, join(floor_with_holes((0.75, 0.5, 0.5)), roof))
    row = made(client, pid, rec, "volume", {"corners": FLOOR})
    assert (row["state"], row["reason"]["code"]) == ("refused", "not_joined")


# The rough surface


def test_a_rough_surface_gives_both_areas_in_words(client, app, pid):
    noisy = grid(0, 1, 0, 1, 300, lambda x, y: np.random.default_rng(1).normal(0, 0.004, x.shape))
    rec = fake_pass(app, pid, noisy)
    row = made(client, pid, rec, "area", {"corners": FLOOR})
    said = text_of(row, "rough_surface")
    smooth = figures(row)["surface"]["value"]
    assert "The model's own surface measures " in said and " square units" in said
    assert f"this is {smooth}" in said and said.endswith("of a smoothed copy.")


# Floor spots and a mesh whose up was not checked


def test_floor_spots_give_level_on_a_mesh_whose_up_was_not_checked(client, app, pid):
    rec = fake_pass(app, pid, limits=[UP_NOT_CHECKED])
    point, below = spots([[2, 2, 1]])[0], spots([[0.5, 0.5, 0]])[0]
    bare = add(client, pid, rec, "height", {"point": point, "below": below})
    assert bare.status_code == 422 and bare.json()["detail"]["code"] == "floor_needed"
    assert "three spots of floor" in bare.json()["detail"]["text"]
    row = made(client, pid, rec, "height", {"point": point, "below": below, "floor": FLOOR})
    assert figures(row)["height"]["value"] == pytest.approx(1.0, rel=0.02)
    assert "side_unknown" in notes(row)
    wall = spots([[0, 0, 0], [1, 0, 0], [0, 0, 1]])
    row = made(client, pid, rec, "angle", {"plane": wall, "floor": FLOOR})
    assert figures(row)["angle"]["value"] == 90.0


# What the plus-or-minus covers


def test_the_floor_is_named_where_the_figure_rests_on_it(client, app, pid):
    rec = fake_pass(app, pid)
    point, below = spots([[2, 2, 1]])[0], spots([[0.5, 0.5, 0]])[0]
    row = made(client, pid, rec, "height", {"point": point, "below": below, "floor": FLOOR})
    assert "how level the floor is" in row["covers"]
    one = spots([[0, 0, 0], [1, 0, 0], [0, 0, 1]])
    other = spots([[0, 0, 0], [0, 1, 0], [0, 0, 1]])
    row = made(client, pid, rec, "angle", {"plane": one, "other": other})
    assert "floor" not in row["covers"]
    row = made(client, pid, rec, "height", {"point": point, "plane": FLOOR})
    assert "floor" not in (row["covers"] or "")


# The page's frame


def test_a_shape_of_a_pass_with_two_frames_says_which_it_is_in(client, app, pid):
    entries = [
        {"kind": "mesh", "file": "products/mesh.glb", "frame": "the device's"},
        {"kind": "mesh_dense", "file": "products/mesh_dense.glb", "frame": "the model's own"},
        {"kind": "mesh_ply", "file": "products/mesh.ply", "frame": "the device's"},
    ]
    two = {"sfm": {"scale": "arbitrary", "upright": {}}, "products": entries}
    rec = fake_pass(app, pid, files=("mesh_dense", "mesh_ply"), **two)
    path = {"spots": spots([[0, 0, 0], [1, 0, 0]])}
    assert add(client, pid, rec, "path", path).json()["frame"] == "dense"
    assert add(client, pid, rec, "path", path, on="mesh_textured").json()["frame"] == "fused"
    rec = fake_pass(app, pid)
    assert add(client, pid, rec, "path", path).json()["frame"] is None


# A stored result from elsewhere


def tampered(app, pid, sid, change):
    project = app.state.store.get(pid)
    result = shapes.get(project, sid)["result"]
    change(result["found"])
    shapes.set_result(project, sid, result)


def put(*path):
    def change(found, value=path[-1]):
        for key in path[:-2]:
            found = found[key]
        found[path[-2]] = value

    return change


@pytest.mark.parametrize(
    "kind,change",
    [
        ("volume", put("drawn", "empty", [[0, 0, 10**9]])),
        ("volume", put("drawn", "counted", [[0, 0, [0.0] * 5000]])),
        ("volume", put("drawn", "nx", 10**9)),
        ("volume", put("drawn", "cell", "wide")),
        ("volume", put("drawn", "origin", [0, 0])),
        ("volume", put("above", "raw", "much")),
        ("volume", put("above_range", [0, None])),
        ("volume", put("reasons", [["a"]])),
        ("section", put("polylines", [[[0, 0, 0]] * 30_000])),
        ("section", put("polylines", [[[0, 0, "x"]]])),
        ("section", put("closed", [])),
    ],
)
def test_a_stored_result_out_of_bounds_is_not_believed(client, app, pid, kind, change):
    rec = fake_pass(app, pid)
    given = {"corners": RIM} if kind == "volume" else {"ends": spots([[0, 2, 0], [4, 2, 0]])}
    row = made(client, pid, rec, kind, given)
    tampered(app, pid, row["id"], change)
    (again,) = listed(client, pid)
    assert (again["state"], again["figures"], again["reason"]["code"]) == ("failed", [], "failed")
    got = client.get(f"{API}/projects/{pid}/shapes/{row['id']}/outline").json()
    assert got["surface"] is None and got["polylines"] is None


# The surveyed points' errors are served with a figure that rests on them, and not before


@pytest.fixture
def twelve(monkeypatch):
    """Twelve surveyed points, so that some are held to check the fit."""
    monkeypatch.setattr(ring, "ON_MODEL", GRID)


def placed_pass(client, app, pid):
    """The ring's pass, placed on surveyed points, with a mesh that is mostly holes inside
    FLOOR; and nothing yet recorded as served."""
    rec = ring.solved_pass(app, pid)
    project = app.state.store.get(pid)
    give(client, pid)
    folder = project.reconstruction(rec)
    (folder / "products").mkdir(exist_ok=True)
    write_glb(folder / "products" / "mesh_dense.glb", floor_with_holes((0.5, 0.5, 0.5)))
    sheet = json.loads((folder / "datasheet.json").read_text())
    sheet["products"] = [{"kind": "mesh_dense", "file": "products/mesh_dense.glb"}]
    (folder / "datasheet.json").write_text(json.dumps(sheet))
    check_points.wait_for_records()
    forget_served(project)
    return rec


def forget_served(project):
    (project.path / "references" / "check_points" / "marks.json").unlink(missing_ok=True)


def served(app, pid):
    return check_points.read_marks(app.state.store.get(pid))[1]


def test_a_shape_with_no_figure_serves_nothing_of_the_survey(client, app, pid, twelve):
    rec = placed_pass(client, app, pid)
    row = made(client, pid, rec, "volume", {"corners": FLOOR})
    assert row["state"] == "refused"
    listed(client, pid)
    assert served(app, pid) == []
    path = {"spots": spots([[0, 0, 0], [0.1, 0, 0]])}
    got = add(client, pid, rec, "path", path).json()
    assert got["figures"][0]["plus_minus"] is not None
    assert served(app, pid) != []


def test_looking_for_level_serves_nothing_where_no_figure_goes_out(client, app, pid, twelve):
    rec = placed_pass(client, app, pid)
    project = app.state.store.get(pid)
    _, degrees = check_points.level_up(project, project.reconstruction(rec))
    assert degrees is not None and served(app, pid) == []
    below = {"point": spots([[0.9, 0.9, 0]])[0], "below": spots([[0.1, 0.1, 0]])[0]}
    got = add(client, pid, rec, "height", below)
    assert got.status_code == 201 and got.json()["figures"][0]["plus_minus"] is not None
    assert served(app, pid) != []


# How sure level is, against a known tilt


CONTROL = np.array(
    [[3, 0, 0.2], [0, 3, -0.3], [-3, 0, 0.1], [0, -3, 0.4], [2, 2, 0.8], [-2, -2, -0.5],
     [2, -2, 0.0], [-2, 2, 0.3]], float
)  # fmt: skip
CHECK = np.array([[1, 0.5, 0.2], [-1, 1, -0.1], [0.5, -1.5, 0.3], [-1.2, -0.8, 0.0]], float)


@pytest.mark.parametrize("checks", [2, 4])
@pytest.mark.parametrize("noise", [(0.02, 0.02, 0.02), (0.01, 0.01, 0.03)])
def test_the_stated_two_sigma_of_level_holds(monkeypatch, checks, noise):
    names = [f"c{i}" for i in range(len(CONTROL))] + [f"k{i}" for i in range(checks)]
    truth = np.vstack([CONTROL, CHECK[:checks]])
    surveyed = dict(zip(names, truth, strict=True))
    roles = {n: "control" if n[0] == "c" else "check" for n in names}
    rng = np.random.default_rng(11)
    held, trials = 0, 1000
    for trial in range(trials):
        found = truth + rng.normal(0, 1, truth.shape) * noise
        positions = dict(zip(names, found, strict=True))
        placement = control_points.placed(surveyed, positions, roles)
        fit = placement["fit"]
        rows = [
            {"label": n, "role": roles[n], "usable": True, "at": positions[n].tolist(),
             "survey_at": fit.back(surveyed[n]).tolist() if roles[n] == "check" else None}
            for n in names
        ]  # fmt: skip
        said = {"state": "placed", "up": placement["up"].tolist(), "checked": True}
        found = ({"points": rows}, said)
        monkeypatch.setattr(check_points, "_placement_of", lambda *a, found=found: found)
        up, degrees = check_points.level_up(None, None)
        off = math.degrees(math.asin(up[trial % 2]))  # the tilt toward x, then toward y
        held += abs(off) <= 2 * degrees
    assert 0.93 * trials <= held <= 0.99 * trials, held / trials


# A printed target's centre


def test_a_centre_the_program_did_not_find_is_not_kept_as_centred(client, tmp_path):
    import marks_helpers as m

    pid = m.start(client)
    body = m.body("P1", 1, m.run_of(client, pid)) | {"centred": True}
    got = client.put(f"{API}/projects/{pid}/check-points/marks", json=body)
    assert got.status_code == 200, got.text
    assert [r["centred"] for r in got.json()["marks"]] == [False]


# The photographs kept in grey


def test_one_decode_a_photograph_and_no_wait_for_another(tmp_path, monkeypatch):
    for name in "abcdefg":
        (tmp_path / name).write_bytes(b"x")
    release, started, decoded = threading.Event(), threading.Event(), []

    def decode(source, upright):
        decoded.append(source[-1])
        if source.endswith("a"):
            started.set()
            assert release.wait(30)
        return np.zeros((2, 2), np.uint8)

    monkeypatch.setattr(photo_views, "grey_of", decode)
    monkeypatch.setattr(photo_views, "_greys", {})

    def ask(name):
        photo_views._grey(str(tmp_path / name), True)

    waiting = [threading.Thread(target=ask, args=("a",)) for _ in range(2)]
    for thread in waiting:
        thread.start()
    assert started.wait(10)
    other = threading.Thread(target=ask, args=("b",))
    other.start()
    other.join(5)
    held_up = other.is_alive()
    release.set()
    for thread in [*waiting, other]:
        thread.join(10)
    assert not held_up, "b waited for a's decode"
    assert decoded.count("a") == 1
    for name in "cdefg":
        ask(name)
    assert len(photo_views._greys) == 5


def test_a_decode_that_fails_is_tried_again(tmp_path, monkeypatch):
    (tmp_path / "a").write_bytes(b"x")
    calls = []

    def decode(source, upright):
        calls.append(1)
        if len(calls) == 1:
            raise OSError("cut short")
        return np.zeros((2, 2), np.uint8)

    monkeypatch.setattr(photo_views, "grey_of", decode)
    monkeypatch.setattr(photo_views, "_greys", {})
    with pytest.raises(OSError, match="cut short"):
        photo_views._grey(str(tmp_path / "a"), True)
    assert photo_views._grey(str(tmp_path / "a"), True).shape == (2, 2)
