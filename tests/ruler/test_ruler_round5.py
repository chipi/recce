"""What the review of the first baseline asked for: figures of a set's pairs are one number,
absolute bands stand beside the relative list, cameras moved together are one line, a phone's
poses place nothing, a scorecard says what ran, a group with no spread is one sample, a camera
can be looked at by name, and a cluster floating apart is counted."""

import json

import numpy as np
import pytest
import trimesh
from PIL import Image

from recon import cli
from recon.capture_set import YUP_TO_ZUP
from recon.ruler import (
    RULER_VERSION,
    between,
    complete,
    measure,
    repeat,
    topology,
    views,
)
from recon.ruler.blocks import blocks
from recon.ruler.load import Camera
from recon.ruler.render import Scene

pytestmark = pytest.mark.integration

W, H = 192, 144


@pytest.fixture(autouse=True)
def small_pictures(monkeypatch):
    monkeypatch.setattr(views, "LONG_SIDE", 64)
    monkeypatch.setattr(views, "NAMED_LONG_SIDE", 128)
    monkeypatch.setattr(complete, "LONG_SIDE", 64)


def _camera(index, count=12):
    angle = 2 * np.pi * index / count
    eye = np.array([3 * np.cos(angle), 3 * np.sin(angle), 1.5 + 0.2 * (index % 3)])
    z = -eye / np.linalg.norm(eye)
    x = np.cross(z, [0, 0, 1])
    x /= np.linalg.norm(x)
    rotation = np.column_stack([x, np.cross(z, x), z])
    name = f"{index:06d}.png"
    return Camera("run-a", name, rotation, eye, 400.0, 400.0, W / 2, H / 2, W, H)


def _box():
    mesh = trimesh.creation.box((1.0, 1.0, 1.0))
    for _ in range(4):
        mesh = mesh.subdivide()
    colours = np.clip((mesh.vertices + 0.5) * 200 + 40, 0, 255).astype(np.uint8)
    return trimesh.Trimesh(mesh.vertices, mesh.faces, vertex_colors=colours, process=False)


def _points():
    grid = np.linspace(-0.4, 0.4, 7)
    u, v = (a.ravel() for a in np.meshgrid(grid, grid))
    half = np.full_like(u, 0.5)
    faces = [(u, v, half), (half, u, v), (-half, u, v), (u, half, v), (u, -half, v)]
    return np.concatenate([np.column_stack(f) for f in faces])


def _write(root, cameras=None, meshes=None, sheet=None, solved=True):
    (root / "products").mkdir(parents=True)
    for name, mesh in (meshes or {"mesh_dense.glb": _box()}).items():
        upright = mesh.copy()
        upright.vertices = mesh.vertices @ np.array(YUP_TO_ZUP)
        upright.export(root / "products" / name)
    said = {"reconstruction": root.name, "frame": {"up": "+z"}} | (sheet or {})
    (root / "datasheet.json").write_text(json.dumps(said))
    if solved:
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
            for c in cameras or [_camera(i) for i in range(12)]
        ]
        points = [[*p, 9, 9, 9] for p in _points().tolist()]
        (root / "cameras.json").write_text(json.dumps({"cameras": rows, "points": points}))
    return root


def _moved(index, offset, count=40):
    camera = _camera(index, count)
    return Camera(**vars(camera) | {"position": camera.position + offset})


def test_bands_count_the_cameras_over_fixed_shares(tmp_path):
    centres = [_camera(i, 40).position for i in range(40)]
    size = 2 * np.median(np.linalg.norm(centres - np.mean(centres, axis=0), axis=1))
    small, large = (np.array([0, 0, share * size]) for share in (0.03, 0.2))
    other = [_camera(i, 40) for i in range(40)]
    other[5], other[20] = _moved(5, small), _moved(20, large)
    a = _write(tmp_path / "rec-a", [_camera(i, 40) for i in range(40)])
    b = _write(tmp_path / "rec-b", other)
    card = measure.measure(a, tmp_path / "out", repeat=[b])
    over = card["repeatability"]["pairs"][0]["cameras_over"]
    assert over == {"over_1pct": 2, "over_5pct": 1, "over_2deg": 0, "over_10deg": 0}
    assert card["repeatability"]["cameras_over"] == over | {"pairs": 1}
    assert card["summary"]["repeat_cameras_over_1pct"]["value"] == 2
    assert card["summary"]["repeat_cameras_over_5pct"]["value"] == 1
    assert repeat.POSITION_BANDS == {"over_1pct": 0.01, "over_5pct": 0.05}


def test_a_chain_moved_as_one_is_one_line(tmp_path):
    chain = range(10, 18)
    offset = np.array([0.5, 0.2, 0.1])
    base = [_camera(i, 40) for i in range(40)]
    # Cameras 13 and 14 stay: a gap of two does not break the block; 30 is a block of its own.
    moved = [
        _moved(i, offset) if (i in chain and i not in (13, 14)) or i == 30 else base[i]
        for i in range(40)
    ]
    runs = [
        _write(tmp_path / f"rec-{n}", c) for n, c in zip("abc", (base, base, moved), strict=True)
    ]
    card = measure.measure(runs[0], tmp_path / "out", repeat=runs[1:])
    found = card["repeatability"]["cameras_across_runs"]["blocks"]
    assert [(b["from"], b["to"], b["count"], b["pattern"]) for b in found] == [
        ("000010.png", "000017.png", 6, "placed differently in rec-c"),
        ("000030.png", "000030.png", 1, "placed differently in rec-c"),
    ]
    assert found[0]["position_median"] == pytest.approx(found[0]["position_max"], rel=0.3)
    assert "000010.png to 000017.png (6)" in found[0]["line"]


def test_a_block_does_not_cross_runs_and_a_gap_of_three_breaks_it():
    order = [("r1", f"{i}") for i in range(8)] + [("r2", "0")]
    cameras = [{"run_id": r, "photo_id": p} for r, p in (order[0], order[4], order[7], order[8])]
    differences = {key: [(0.1, 1.0, ("a", "b"))] for key in order}
    found = blocks([("no pattern", cameras)], order, differences)
    assert [(b["run_id"], b["from"], b["to"]) for b in found] == [
        ("r1", "0", "0"),
        ("r1", "4", "7"),
        ("r2", "0", "0"),
    ]


def _phone_run(runs, cameras):
    """A run as a phone leaves it: poses in OpenGL axes in a y-up world."""
    folder = runs / "run-a"
    (folder / "images").mkdir(parents=True)
    scene = Scene([_box()])
    records = []
    zup = np.array(YUP_TO_ZUP, float)
    for camera in cameras:
        Image.fromarray(scene.colour(scene.cast(camera))).save(folder / "images" / camera.photo_id)
        rotation = zup.T @ camera.rotation @ np.diag([1.0, -1.0, -1.0])
        matrix = np.eye(4)
        matrix[:3, :3] = rotation
        w, x, y, z = trimesh.transformations.quaternion_from_matrix(matrix)
        position = zup.T @ camera.position
        records.append(
            {
                "file": f"images/{camera.photo_id}",
                "width": W,
                "height": H,
                "intrinsics": {"fx": camera.fx, "fy": camera.fy, "cx": camera.cx, "cy": camera.cy},
                "pose": {
                    "position": dict(zip("xyz", map(float, position), strict=True)),
                    "orientation": {"x": float(x), "y": float(y), "z": float(z), "w": float(w)},
                },
            }
        )
    (folder / "images.json").write_text(json.dumps({"images": records}))
    convention = {"camera_axes": "opengl", "world_up": "+y", "direction": "camera_to_world"}
    (folder / "manifest.json").write_text(json.dumps({"pose_convention": convention}))
    return runs


def test_at_a_phones_poses_photographs_are_posed_and_not_placed(tmp_path):
    cameras = [_camera(i) for i in range(12)]
    runs = _phone_run(tmp_path / "runs", cameras)
    sheet = {"mesh": {"poses": "prior"}, "registration": {"photos": 16, "registered": 16}}
    rec = _write(tmp_path / "rec-a", sheet=sheet, solved=False)
    card = measure.measure(rec, tmp_path / "out", runs_dir=runs)
    assert "the phone did" in card["summary"]["placed_share"]["not_measured"]
    assert card["summary"]["posed_share"]["value"] == 12 / 16
    assert "not_measured" in card["summary"]["confirmed_by_pictures"]

    preview = tmp_path / "rec-preview"
    preview.mkdir()
    said = [
        {"run_id": "run-a", "photo_id": c.photo_id, "confirmed": i < 9}
        for i, c in enumerate(cameras)
    ]
    (preview / "preview.json").write_text(json.dumps({"cameras": said}))
    card = measure.measure(rec, tmp_path / "out2", runs_dir=runs)
    assert card["summary"]["confirmed_by_pictures"]["value"] == 9
    confirmed = card["placement"]["confirmed_by_pictures"]
    assert confirmed["field"].startswith("rec-preview/preview.json") and confirmed["of"] == 12


def test_a_scorecard_says_what_ran_and_what_has_no_version(tmp_path):
    made_by = {"stages": [{"stage": "sfm/colmap", "node": "n"}, {"stage": "mesh/x", "node": "n"}]}
    a = _write(tmp_path / "rec-a", sheet={"provenance": {"made_by": made_by}})
    fewer = {"stages": made_by["stages"][:1]}
    b = _write(tmp_path / "rec-b", sheet={"provenance": {"made_by": fewer}})
    for folder in (a, b):
        (folder / "made_with.json").write_text(json.dumps({"versions": {"sfm/colmap": "12"}}))
    card = measure.measure(a, tmp_path / "out", repeat=[b])
    measured = card["measured"]
    assert measured["from_scratch"] == "not recorded"
    assert measured["stages"] == [
        "mesh/x ran; its version is not recorded",
        "sfm/colmap ran; version 12 recorded",
    ]
    (pair,) = card["repeatability"]["pairs"]
    assert pair["same_stage_versions"] is True and pair["same_stages_ran"] is False
    assert pair["comparable"] is False
    scratch = made_by | {"from_scratch": True}
    c = _write(tmp_path / "rec-c", sheet={"provenance": {"made_by": scratch}})
    assert measure.measure(c, tmp_path / "out3")["measured"]["from_scratch"] is True


def test_triangle_counts_that_differ_are_noted_and_look_images_too(tmp_path):
    coarse = _box()
    coarse.update_faces(coarse.triangles_center[:, 2] < 0.3)
    sheet = {
        "provenance": {"working": {"look_images": {"texture": 12}}},
        "sfm": {"cameras": [{"model": "PINHOLE", "params": [400, 400, W / 2, H / 2]}]},
    }
    cameras = [_camera(i) for i in range(12)]
    runs = _phone_run(tmp_path / "runs", cameras)
    meshes = {"mesh_textured.glb": coarse, "mesh.glb": _box()}
    rec = _write(tmp_path / "rec-a", meshes=meshes, sheet=sheet)
    card = measure.measure(rec, tmp_path / "out", runs_dir=runs)
    said = card["summary"]["triangles"]
    assert said["per_mesh"]["mesh_textured.glb"] < said["per_mesh"]["mesh.glb"]
    assert "not the same geometry" in said["note"]
    assert "look" in card["seen_views"]["mesh_textured.glb"]["look_note"]
    assert "look_note" not in card["seen_views"]["mesh.glb"]


def test_named_cameras_are_looked_at_and_change_no_other_figure(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(views, "MAX_VIEWS", 3)  # every fourth camera is in the sample
    cameras = [_camera(i) for i in range(12)]
    runs = _phone_run(tmp_path / "runs", cameras)
    rec = _write(
        tmp_path / "rec-a",
        sheet={"sfm": {"cameras": [{"model": "PINHOLE", "params": [400, 400, W / 2, H / 2]}]}},
    )
    plain = measure.measure(rec, tmp_path / "out", runs_dir=runs)
    args = ["ruler", "measure", "--reconstruction", str(rec), "--runs-dir", str(runs)]
    args += ["--out", str(tmp_path / "named"), "--views", "000001,run-a/000002.png,000099"]
    assert cli.main(args) == 0
    said = capsys.readouterr().out
    card = json.loads((tmp_path / "named" / "scorecard.json").read_text())
    named = card["seen_views"]["mesh_dense.glb"]["named"]
    assert [n.get("photo_id") for n in named] == ["000001.png", "000002.png", None]
    assert "no placed camera" in named[2]["not_measured"]
    assert named[0]["covered_share"] > 0
    assert named[0]["sparse_points_in_picture"]["median_distance_of_scene_size"] < 1e-4
    assert named[0]["seen"]["ssim_raw"] > 0.99
    assert Image.open(tmp_path / "named" / named[0]["seen"]["file"]).size == (256, 96)
    assert card["summary"] == plain["summary"]
    assert "run-a/000001.png: covered" in said
    without = measure.measure(rec, tmp_path / "out3", named=["000001"])
    assert without["seen_views"]["mesh_dense.glb"]["named"][0]["covered_share"] > 0


def test_a_cluster_floating_apart_is_counted():
    box = _box()
    near, far = trimesh.creation.box((0.1,) * 3), trimesh.creation.box((0.2,) * 3)
    near.apply_translation([0.58, 0, 0])
    far.apply_translation([3, 0, 0])
    found = topology.topology([box, near, far], 1.0, size=4.0)["detached"]
    assert found["pieces"] == 1
    assert found["area_share"] == pytest.approx(far.area / (box.area + near.area + far.area))
    whole = topology.topology([box], 1.0, size=4.0)
    assert whole["detached"] == {"area_share": 0.0, "pieces": 0}
    assert whole["area_share_in_largest_piece"] == 1.0
    assert "not_measured" in topology.topology([box], 1.0)["detached"]


def test_the_hidden_share_is_given_at_three_standoffs(tmp_path):
    wall = trimesh.Trimesh(
        [[0.56, -2, -2], [0.56, 2, -2], [0.56, 2, 2], [0.56, -2, 2]],
        [[0, 1, 2], [0, 2, 3]],
        process=False,
    )
    both = trimesh.util.concatenate([_box(), wall])
    card = measure.measure(
        _write(tmp_path / "rec-a", meshes={"mesh_dense.glb": both}), tmp_path / "o"
    )
    hidden = card["surface_agreement"]["mesh_dense.glb"]["hidden"]
    at = hidden["at_standoff"]
    assert list(at) == ["0.005", "0.01", "0.02"]
    assert at["0.005"] >= at["0.01"] >= at["0.02"] == hidden["share"]
    assert at["0.005"] > at["0.02"]


def test_the_summary_keeps_what_tells_runs_apart(tmp_path):
    summary = measure.measure(_write(tmp_path / "rec-a"), tmp_path / "out")["summary"]
    assert "seen_compared_share" not in summary and "surface_distance_median" not in summary
    assert "pieces_for_90_percent_area" not in summary
    for name in ("surface_distance_p90", "surface_points_within_2pct", "detached_area_share"):
        assert name in summary
    assert "not_measured" in summary["mesh_seconds"]


def test_mesh_seconds_are_those_of_the_mesh_stages(tmp_path):
    usage = tmp_path / "usage.json"
    rows = [
        {"job_id": "job-0a", "stage": s, "node": "n", "wall_s": w, "outcome": "done"}
        for s, w in (("sfm/colmap", 100.0), ("mesh/tsdf", 5.0), ("mesh/textured", 7.0))
    ]
    usage.write_text(json.dumps(rows))
    rec = _write(tmp_path / "rec-a", sheet={"reconstruction": "rec-0a"})
    summary = measure.measure(rec, tmp_path / "out", usage=usage)["summary"]
    assert summary["mesh_seconds"]["value"] == 12.0 and summary["total_seconds"]["value"] == 112.0


def _scorecard(path, covered, spread_max=0.7):
    said = {
        "covered_median": {"value": covered, "unit": "share"},
        "repeat_position_max": {"value": spread_max, "pairs": 3, "unit": "share"},
    }
    path.write_text(json.dumps({"ruler_version": RULER_VERSION, "summary": said}))
    return path


def _group(tmp_path, name, values, **said):
    return [_scorecard(tmp_path / f"{name}{i}.json", v, **said) for i, v in enumerate(values)]


def test_a_figure_of_a_sets_pairs_is_one_number_and_never_a_range(tmp_path):
    runs = _group(tmp_path, "r", [0.5, 0.6, 0.7])
    found = between.between(runs)
    row = next(r for r in found["figures"] if r["figure"] == "repeat_position_max")
    assert row["runs"] == {"values": [0.7], "pairs": 3}
    said = between.table(found)
    assert "0.7 (1 value from 3 pairs)" in said and "not one of each run" in said
    two = between.between(runs, _group(tmp_path, "s", [0.5, 0.6, 0.7], spread_max=0.2))
    said = between.table(two)
    assert "0.7 (1 value from 3 pairs) | 0.2 (1 value from 3 pairs)" in said
    assert "1 rows are held to the range rule" in said and "apart by chance" in said


def test_a_group_with_no_spread_is_one_sample_against_one(tmp_path):
    flat = between.between(
        _group(tmp_path, "a", [0.9232, 0.9232, 0.92321]),
        _group(tmp_path, "b", [0.93, 0.93, 0.93]),
    )
    row = flat["figures"][0]
    assert row["no_spread"] == ["before", "after"]
    assert "overlap" not in row and "effect" not in row
    assert row["difference"] == pytest.approx(0.93 - 0.9232)
    assert row["relative"] == pytest.approx((0.93 - 0.9232) / 0.9232)
    said = between.table(flat)
    assert "one sample against one sample" in said and "inf" not in said
    assert "0 rows are held to the range rule" in said
    one = between.between(_group(tmp_path, "c", [0.5, 0.6, 0.7]), _group(tmp_path, "d", [0.9]))
    assert one["figures"][0]["one_sample"] == "against a range"
    assert "no spread" in between.table(between.between(_group(tmp_path, "e", [1, 1, 1])))
