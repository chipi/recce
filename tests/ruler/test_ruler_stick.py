"""Where the stick must not bend: a surface in the wrong place counts against a mesh, a pair of
runs reads the same in every scorecard, one bridging triangle hardly moves the pieces, and two
sets of runs are compared by their ranges."""

import json

import numpy as np
import pytest
import trimesh

from recon import cli
from recon.capture_set import YUP_TO_ZUP
from recon.ruler import RULER_VERSION, between, complete, gauges, measure, topology, views
from recon.ruler.load import Camera

pytestmark = pytest.mark.integration

W, H = 192, 144


@pytest.fixture(autouse=True)
def small_pictures(monkeypatch):
    monkeypatch.setattr(views, "LONG_SIDE", 64)
    monkeypatch.setattr(complete, "LONG_SIDE", 64)


def _camera(index, eye=None):
    angle = 2 * np.pi * index / 12
    if eye is None:
        eye = (3 * np.cos(angle), 3 * np.sin(angle), 1.5 + 0.2 * (index % 3))
    eye = np.array(eye, float)
    z = -eye / np.linalg.norm(eye)
    x = np.cross(z, [0, 0, 1])
    x /= np.linalg.norm(x)
    rotation = np.column_stack([x, np.cross(z, x), z])
    name = f"{index:06d}.png"
    return Camera("run-a", name, rotation, eye, 250.0, 250.0, W / 2, H / 2, W, H)


def _ring():
    return [_camera(i) for i in range(12)]


def _box():
    mesh = trimesh.creation.box((1.0, 1.0, 1.0))
    for _ in range(5):
        mesh = mesh.subdivide()
    return trimesh.Trimesh(mesh.vertices, mesh.faces, process=False)


def _points():
    """A grid on the top and the four sides of the box: what the ring can see."""
    grid = np.linspace(-0.4, 0.4, 9)
    u, v = (a.ravel() for a in np.meshgrid(grid, grid))
    half = np.full_like(u, 0.5)
    faces = [(u, v, half), (half, u, v), (-half, u, v), (u, half, v), (u, -half, v)]
    return np.concatenate([np.column_stack(f) for f in faces])


def _write(root, mesh=None, cameras=None, points=None, versions=None):
    mesh = mesh or _box()
    (root / "products").mkdir(parents=True)
    upright = mesh.copy()
    upright.vertices = mesh.vertices @ np.array(YUP_TO_ZUP)
    upright.export(root / "products" / "mesh_dense.glb")
    rows = [
        {
            "run_id": c.run_id,
            "photo_id": c.photo_id,
            "position": c.position.tolist(),
            "rotation": c.rotation.tolist(),
            "fx": c.fx,
            "fy": c.fy,
            "cx": c.cx,
            "cy": c.cy,
            "width": c.width,
            "height": c.height,
            "model": "PINHOLE",
        }
        for c in cameras or _ring()
    ]
    said = [[*p, 100, 100, 100] for p in (_points() if points is None else points).tolist()]
    (root / "cameras.json").write_text(json.dumps({"cameras": rows, "points": said}))
    sheet = {
        "reconstruction": root.name,
        "frame": {"up": "+z"},
        "inputs": {"photos": [{"run_id": "run-a", "photo_id": "1", "sha256": "ab"}]},
    }
    (root / "datasheet.json").write_text(json.dumps(sheet))
    if versions:
        (root / "made_with.json").write_text(json.dumps({"versions": versions}))
    return root


def _card(tmp_path, name, **written):
    rec = _write(tmp_path / f"rec-{name}", **written)
    return measure.measure(rec, tmp_path / f"out-{name}")


def _surface(card):
    return card["surface_agreement"]["mesh_dense.glb"]


def _covered(card):
    return card["completeness"]["mesh_dense.glb"]["covered"]["median"]


def test_a_patch_moved_by_a_known_distance_moves_the_figure_by_about_that(tmp_path):
    bumped = _box()
    v = bumped.vertices.copy()
    top = np.isclose(v[:, 2], 0.5) & (np.abs(v[:, :2]).max(axis=1) < 0.45)
    v[top, 2] += 0.06
    bumped.vertices = v
    a, b = _card(tmp_path, "a"), _card(tmp_path, "b", mesh=bumped)
    size = b["gauges"]["scene_size"]
    assert _surface(a)["of_scene_size"]["p90"] < 1e-4
    assert _surface(a)["hidden"]["share"] == 0
    assert _surface(b)["of_scene_size"]["p90"] * size == pytest.approx(0.06, abs=0.005)
    assert _surface(b)["within_of_scene_size"]["0.005"] < 0.85
    assert _covered(b) == pytest.approx(_covered(a), abs=0.01)
    one, two = (c["completeness"]["mesh_dense.glb"]["mesh"] for c in (a, b))
    for name in ("boundary_loops", "connected_components", "area_share_in_large_pieces"):
        assert one[name] == two[name]


def test_a_hole_filled_in_the_wrong_place_covers_more_and_agrees_less(tmp_path):
    holed = _box()
    holed.update_faces(np.linalg.norm(holed.triangles_center - [0.5, 0, 0], axis=1) > 0.3)
    wall = trimesh.Trimesh(
        [[0.7, -1, -1], [0.7, 1, -1], [0.7, 1, 1], [0.7, -1, 1]],
        [[0, 1, 2], [0, 2, 3]],
        process=False,
    )
    filled = trimesh.util.concatenate([holed, wall])
    a, b = _card(tmp_path, "a", mesh=holed), _card(tmp_path, "b", mesh=filled)
    assert _covered(b) > _covered(a)
    assert _surface(a)["hidden"]["share"] == 0
    assert _surface(b)["hidden"]["share"] > 0.1
    # Why the distances alone would not do: added surface can only bring a point nearer.
    assert _surface(b)["of_scene_size"]["p90"] <= _surface(a)["of_scene_size"]["p90"]


def test_a_reconstruction_without_sparse_points_is_not_given_the_figure(tmp_path):
    card = _card(tmp_path, "a", points=np.zeros((0, 3)))
    assert "keeps no sparse points" in _surface(card)["not_measured"]
    assert "keeps no sparse points" in card["gauges"]["working_distance"]["not_measured"]
    assert (
        "not_measured" in card["summary"]["surface_distance_median"]["per_mesh"]["mesh_dense.glb"]
    )


def test_a_misplaced_camera_does_not_set_the_scenes_size():
    centres = np.array([c.position for c in _ring()])
    far = centres.copy()
    far[0] *= 20
    assert gauges.scene_size(far) == pytest.approx(gauges.scene_size(centres), rel=0.05)
    assert gauges.camera_extent_max(far) > 5 * gauges.camera_extent_max(centres)


def _moved(index, offset):
    camera = _camera(index)
    return Camera(**vars(camera) | {"position": camera.position + offset})


def _three_runs(tmp_path, versions=("1", "1", "1")):
    off = np.array([0.6, 0.2, 0.0])
    runs = {
        "a": _ring(),
        "b": [_moved(7, off) if i == 7 else _camera(i) for i in range(12)],
        "c": [
            _moved(7, -off) if i == 7 else _moved(3, off) if i == 3 else _camera(i)
            for i in range(12)
        ],
    }
    return [
        _write(tmp_path / f"rec-{n}", cameras=cameras, versions={"sfm": v})
        for (n, cameras), v in zip(runs.items(), versions, strict=True)
    ]


def test_a_pair_reads_the_same_in_every_scorecard(tmp_path):
    a, b, c = _three_runs(tmp_path)
    one = measure.measure(a, tmp_path / "out-a", repeat=[b, c])["repeatability"]
    two = measure.measure(c, tmp_path / "out-c", repeat=[a, b])["repeatability"]
    by_names = lambda r: {(p["a"], p["b"]): p for p in r["pairs"]}  # noqa: E731
    assert by_names(one) == by_names(two)
    assert set(by_names(one)) == {("rec-a", "rec-b"), ("rec-a", "rec-c"), ("rec-b", "rec-c")}
    pair = by_names(one)["rec-a", "rec-b"]
    assert pair["fit"]["inliers"] == 11 and pair["comparable"] is True
    assert pair["fit"]["scale"] == pytest.approx(1.0)
    assert pair["position_of_working_distance"]["max"] > 0
    across = one["cameras_across_runs"]
    assert [c["photo_id"] for c in across["unstable_in_every_run"]] == ["000007.png"]
    assert {k: [c["photo_id"] for c in v] for k, v in across["placed_differently_in"].items()} == {
        "rec-c": ["000003.png"]
    }


def test_runs_of_other_versions_are_not_presented_as_repeats(tmp_path):
    a, b, c = _three_runs(tmp_path, versions=("1", "1", "2"))
    card = measure.measure(a, tmp_path / "out", repeat=[b, c])
    comparable = {(p["a"], p["b"]): p["comparable"] for p in card["repeatability"]["pairs"]}
    assert comparable == {
        ("rec-a", "rec-b"): True,
        ("rec-a", "rec-c"): False,
        ("rec-b", "rec-c"): False,
    }
    note = card["summary"]["repeat_position_median"]["note"]
    assert "rec-a/rec-c" in note and "rec-a/rec-b" not in note
    same = measure.measure(a, tmp_path / "out2", repeat=[b])
    assert "note" not in same["summary"]["repeat_position_median"]


def _plate(x):
    plate = trimesh.creation.box((1.0, 1.0, 0.001))
    for _ in range(3):
        plate = plate.subdivide()
    plate.apply_translation([x, 0, 0])
    return trimesh.Trimesh(plate.vertices, plate.faces, process=False)


def test_one_bridging_triangle_hardly_moves_the_pieces():
    plates = [_plate(0.0), _plate(2.0)]
    apart = topology.topology(plates, 1.0)
    together = trimesh.util.concatenate(plates)
    v = together.vertices
    ends = [int(np.argmin(np.linalg.norm(v - p, axis=1))) for p in ([0.5, -0.5, 0], [1.5, -0.5, 0])]
    third = int(np.argmin(np.linalg.norm(v - [0.5, -0.375, 0], axis=1)))
    bridge = trimesh.Trimesh(v, np.vstack([together.faces, [*ends, third]]), process=False)
    joined = topology.topology([bridge], 1.0)
    assert (apart["connected_components"], joined["connected_components"]) == (2, 1)
    assert joined["area_share_in_large_pieces"] == pytest.approx(
        apart["area_share_in_large_pieces"]
    )
    assert apart["pieces_for_90_percent_area"] == 2
    assert joined["pieces_for_90_percent_area"] == 1


def _scorecard(path, covered, reprojection=1.0, version=RULER_VERSION, node="n1"):
    path.write_text(
        json.dumps(
            {
                "ruler_version": version,
                "summary": {
                    "reprojection_px": {"value": reprojection, "unit": "px"},
                    "covered_median": {"per_mesh": {"m.glb": covered}, "unit": "share"},
                    "repeat_position_max": {"value": covered / 10, "unit": "share"},
                    "stage_seconds": {
                        "per_stage": {"sfm": {"node": node, "seconds": 10.0 * covered}},
                        "unit": "s",
                    },
                    "peak_memory": {"not_measured": "no --usage given", "unit": "GB"},
                },
            }
        )
    )
    return path


def _group(tmp_path, name, values, **said):
    return [_scorecard(tmp_path / f"{name}{i}.json", v, **said) for i, v in enumerate(values)]


def test_two_groups_are_held_against_each_other_by_their_ranges(tmp_path):
    before = _group(tmp_path, "b", [0.50, 0.52, 0.54])
    after = _group(tmp_path, "a", [0.62, 0.60, 0.63], node="n2")
    found = between.between(before, after)
    rows = {r["figure"]: r for r in found["figures"]}
    covered = rows["covered_median[m.glb]"]
    assert covered["before"] == {"min": 0.50, "median": 0.52, "max": 0.54, "n": 3}
    assert covered["overlap"] is False
    assert covered["effect"] == pytest.approx((0.60 - 0.54) / 0.04)
    assert rows["reprojection_px"]["overlap"] is True and rows["reprojection_px"]["effect"] == 0
    assert "overlap" not in rows["repeat_position_max"]
    assert between.NOT_INDEPENDENT in rows["repeat_position_max"]["notes"]
    assert any("different nodes" in n for n in rows["stage_seconds[sfm]"]["notes"])
    assert "peak_memory" not in rows
    assert "10%" in found["rule"] and "half the time" in found["rule"]
    flat = between.between(
        _group(tmp_path, "c", [1, 1, 1], reprojection=1.0),
        _group(tmp_path, "d", [1, 1, 1], reprojection=0.9),
    )
    row = next(r for r in flat["figures"] if r["figure"] == "reprojection_px")
    assert row["overlap"] is False and row["effect"] == "inf"


def test_the_compare_command(tmp_path, capsys):
    runs = [str(p) for p in _group(tmp_path, "r", [0.5, 0.6, 0.7])]
    out = tmp_path / "found.json"
    assert cli.main(["ruler", "compare", "--runs", *runs, "--out", str(out)]) == 0
    said = capsys.readouterr().out
    assert "0.5 / 0.6 / 0.7 (n 3)" in said and "screen, not a proof" in said.replace("\n", " ")
    assert json.loads(out.read_text())["scorecards"] == [3]
    old = str(_scorecard(tmp_path / "old.json", 0.5, version="0"))
    assert cli.main(["ruler", "compare", "--before", old, "--after", *runs]) == 2
    assert "of ruler version 0" in capsys.readouterr().err
    assert cli.main(["ruler", "compare", "--before", *runs]) == 2
