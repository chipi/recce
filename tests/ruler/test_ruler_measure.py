"""The ruler is tested itself: a reconstruction against itself scores perfect, and a planted
defect moves the part it is in and leaves the others. The scene is a coloured box in a ring of
cameras, written in the shape a project keeps."""

import json
import shutil
from pathlib import Path

import numpy as np
import pytest
import trimesh
from PIL import Image

from recon import cli
from recon.capture_set import YUP_TO_ZUP
from recon.ruler import complete, measure, views, views_fixed
from recon.ruler.load import Camera
from recon.ruler.render import Scene

pytestmark = pytest.mark.integration

LONG = 64
SIZE = (LONG * views.SUPERSAMPLE, 48 * views.SUPERSAMPLE)
FOCAL = 260.0
EDGE = (-0.5, -0.5, 0.5), (0.5, -0.5, 0.5)  # two corners of the box, 1 metre apart
NO_TURN = np.eye(3), 1.0, np.zeros(3)
MESH = "mesh_dense.glb"


@pytest.fixture(autouse=True)
def small_pictures(monkeypatch):
    monkeypatch.setattr(views, "LONG_SIDE", LONG)
    monkeypatch.setattr(complete, "LONG_SIDE", LONG)


def _box():
    mesh = trimesh.creation.box((1.0, 1.0, 1.0))
    for _ in range(4):
        mesh = mesh.subdivide()
    v = mesh.vertices
    checker = (np.floor((v + 0.5) * 8).sum(axis=1) % 2) * 80
    colours = np.clip((v + 0.5) * 120 + 30 + checker[:, None], 0, 255).astype(np.uint8)
    return trimesh.Trimesh(v, mesh.faces, vertex_colors=colours, process=False)


def _camera(index, count=12):
    angle = 2 * np.pi * index / count
    eye = np.array([3 * np.cos(angle), 3 * np.sin(angle), 1.5 + 0.2 * (index % 3)])
    z = -eye / np.linalg.norm(eye)
    x = np.cross(z, [0, 0, 1])
    x /= np.linalg.norm(x)
    rotation = np.column_stack([x, np.cross(z, x), z])
    w, h = SIZE
    name = f"{index:06d}.png"
    return Camera("run-a", name, rotation, eye, FOCAL, FOCAL, w / 2, h / 2, w, h)


def _write(root: Path, mesh=None, cameras=None, turn=NO_TURN) -> Path:
    """A reconstruction folder; `turn` (rotation, scale, shift) lays it elsewhere in space."""
    rotation, scale, shift = turn
    mesh = (mesh or _box()).copy()
    mesh.vertices = scale * mesh.vertices @ rotation.T + shift
    cameras = cameras or [_camera(i) for i in range(12)]
    (root / "products").mkdir(parents=True)
    said = [
        {
            "run_id": c.run_id,
            "photo_id": c.photo_id,
            "position": (scale * rotation @ c.position + shift).tolist(),
            "rotation": (rotation @ c.rotation).tolist(),
            "fx": c.fx,
            "fy": c.fy,
            "cx": c.cx,
            "cy": c.cy,
            "width": c.width,
            "height": c.height,
            "model": "PINHOLE",
        }
        for c in cameras
    ]
    (root / "cameras.json").write_text(json.dumps({"cameras": said, "points": []}))
    w, h = SIZE
    sheet = {
        "reconstruction": root.name,
        "made_at": "2026-01-01T00:00:00Z",
        "frame": {"name": "model", "up": "+z"},
        "registration": {"photos": 12, "registered": len(cameras), "pieces": 1},
        "sfm": {
            "reprojection_px": 0.5,
            "cameras": [{"model": "PINHOLE", "params": [FOCAL, FOCAL, w / 2, h / 2]}],
        },
        "scale": {"state": "arbitrary"},
    }
    (root / "datasheet.json").write_text(json.dumps(sheet))
    upright = mesh.copy()
    upright.vertices = mesh.vertices @ np.array(YUP_TO_ZUP)  # a GLB is y-up
    upright.export(root / "products" / "mesh_dense.glb")
    trimesh.PointCloud(mesh.vertices, colors=mesh.visual.vertex_colors).export(
        root / "products" / "points.ply"
    )
    return root


def _photographs(runs: Path, change=None) -> Path:
    """The box as each camera sees it: the photographs the renders are then compared with."""
    scene = Scene([_box()])
    folder = runs / "run-a" / "images"
    folder.mkdir(parents=True)
    for i in range(12):
        camera = _camera(i)
        picture = scene.colour(scene.cast(camera))
        if change:
            picture = change(picture)
        Image.fromarray(picture).save(folder / camera.photo_id)
    return runs


def _turn():
    c, s = np.cos(0.7), np.sin(0.7)
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1.0]]), 2.5, np.array([4.0, -1.0, 2.0])


def _walking(index):
    """A camera on an ellipse three times as long as it is wide, looking at the box."""
    angle = 2 * np.pi * index / 12 + 0.2
    eye = np.array([6 * np.cos(angle) + 0.3 * np.cos(2 * angle), 2 * np.sin(angle), 1.5])
    z = -eye / np.linalg.norm(eye)
    x = np.cross(z, [0, 0, 1])
    x /= np.linalg.norm(x)
    camera = _camera(index)
    return Camera(
        **{**vars(camera), "position": eye, "rotation": np.column_stack([x, np.cross(z, x), z])}
    )


def test_a_reconstruction_against_itself_is_perfect(tmp_path):
    rec = _write(tmp_path / "rec-a")
    runs = _photographs(tmp_path / "runs")
    other = _write(tmp_path / "rec-b", turn=_turn())  # the same, in another frame
    card = measure.measure(rec, tmp_path / "out", runs_dir=runs, repeat=[rec, other])

    for pair in card["repeatability"]["pairs"]:
        assert pair["common"] == 12
        assert pair["position"]["max"] < 1e-9
        assert pair["rotation_deg"]["max"] < 1e-5
        assert pair["position"]["relative_over_10x_median"] == []
        assert pair["rotation_deg"]["relative_over_10x_median"] == []
    seen = card["seen_views"][MESH]
    assert seen["compared"] == 12 and seen["skipped"] == []
    assert seen["median"]["ssim_raw"] == pytest.approx(1.0, abs=1e-9)
    assert seen["p10"]["psnr_raw_db"] == 100.0
    mesh = card["completeness"][MESH]["mesh"]
    assert mesh["boundary_loops"] == 0 and mesh["connected_components"] == 1
    assert card["placement"]["photographs_placed"]["value"] == 12
    assert "not_measured" in card["placement"]["guarded"]
    assert card["ruler_version"] == "0.4"
    assert (tmp_path / "out" / "panel.png").is_file()
    assert (tmp_path / "out" / seen["views"][0]["file"]).is_file()
    assert json.loads((tmp_path / "out" / "scorecard.json").read_text()) == card
    assert [v["name"] for v in card["panel"]["views"]][5:] == ["best covered", "typical"]


def test_a_group_moved_together_is_listed_and_no_one_else(tmp_path):
    cameras = [_camera(i) for i in range(12)]
    moved = [
        Camera(**{**vars(c), "position": c.position + np.array([0.8, 0.3, 0.0])})
        if i in (3, 4, 5)
        else c
        for i, c in enumerate(cameras)
    ]
    rec = _write(tmp_path / "rec-a")
    other = _write(tmp_path / "rec-b", cameras=moved, turn=_turn())
    card = measure.measure(rec, tmp_path / "out", repeat=[other])
    (pair,) = card["repeatability"]["pairs"]
    listed = [c["photo_id"] for c in pair["position"]["relative_over_10x_median"]]
    assert listed == ["000003.png", "000004.png", "000005.png"]
    assert pair["rotation_deg"]["relative_over_10x_median"] == []
    assert card["completeness"][MESH]["mesh"]["boundary_loops"] == 0


def test_a_piece_taken_out_lowers_the_cover_and_opens_a_boundary(tmp_path):
    holed = _box()
    holed.update_faces(np.linalg.norm(holed.triangles_center - [0.5, 0, 0], axis=1) > 0.3)
    whole = measure.measure(_write(tmp_path / "rec-a"), tmp_path / "out-a")
    less = measure.measure(_write(tmp_path / "rec-b", mesh=holed), tmp_path / "out-b")
    was, now = (c["completeness"][MESH]["covered"]["per_camera"][0] for c in (whole, less))
    # The first camera faces the hole, and sees the inside of the far wall through it.
    assert now["covered_share"] < was["covered_share"] - 0.02
    assert was["behind_share"] == 0 and now["behind_share"] > 0.02
    mesh = less["completeness"][MESH]["mesh"]
    assert mesh["boundary_loops"] == 1
    assert mesh["longest_loop_of_diagonal"] > 0.5
    assert mesh["triangles"] < whole["completeness"][MESH]["mesh"]["triangles"]


def test_known_lengths_show_the_scale(tmp_path):
    lengths = tmp_path / "lengths.json"
    a, b = (list(1.1 * np.array(end)) for end in EDGE)
    said = [{"name": name, "a": a, "b": b, "metres": 1.0} for name in ("one", "two")]
    lengths.write_text(json.dumps(said))
    rec = _write(tmp_path / "rec-a", turn=(np.eye(3), 1.1, np.zeros(3)))
    card = measure.measure(rec, tmp_path / "out", lengths=lengths)
    assert card["scale"]["ratio_median"] == pytest.approx(1.1)
    assert card["scale"]["ratio_spread"]["range_of_median"] == pytest.approx(0.0, abs=1e-9)
    assert card["scale"]["datasheet_claims"] == {"state": "arbitrary"}


def test_a_colour_shift_is_mostly_taken_out_by_the_fit(tmp_path):
    rec = _write(tmp_path / "rec-a")
    runs = _photographs(tmp_path / "runs", lambda p: np.rint(p * 0.7 + 25).astype(np.uint8))
    card = measure.measure(rec, tmp_path / "out", runs_dir=runs)
    seen = card["seen_views"][MESH]["median"]
    assert seen["psnr_raw_db"] < 25
    assert seen["psnr_fitted_db"] > 45
    assert seen["ssim_fitted"] > 0.99 > seen["ssim_raw"]


def test_the_fixed_views_follow_the_model_into_another_frame(tmp_path):
    rotation, scale, shift = _turn()
    walk = [_walking(i) for i in range(12)]
    a = measure.measure(_write(tmp_path / "rec-a", cameras=walk), tmp_path / "out-a")
    rec_b = _write(tmp_path / "rec-b", cameras=walk, turn=_turn())
    b = measure.measure(rec_b, tmp_path / "out-b")
    assert a["panel"]["azimuth_zero_from"].startswith("the main axis")
    for one, two in zip(a["panel"]["views"], b["panel"]["views"], strict=True):
        assert one["name"] == two["name"]
        expected = scale * rotation @ np.array(one["position"]) + shift
        assert two["position"] == pytest.approx(list(expected), abs=1e-4)
    assert b["completeness"][MESH]["mesh"]["diagonal"] == pytest.approx(
        scale * a["completeness"][MESH]["mesh"]["diagonal"], rel=1e-5
    )
    assert views_fixed.PERCENTILES == (0.5, 99.5)


def test_what_is_not_there_is_said_and_nothing_is_made_up(tmp_path):
    rec = _write(tmp_path / "rec-a")
    card = measure.measure(rec, tmp_path / "out")
    assert card["repeatability"] == {"not_measured": "no --repeat given"}
    assert card["seen_views"] == {"not_measured": "no --runs-dir given"}
    assert card["scale"]["not_measured"] == "no --lengths given"
    assert "no --usage given" in card["cost"]["not_measured"]
    assert "no --usage given" in card["summary"]["total_seconds"]["not_measured"]

    (rec / "cameras.json").unlink()
    shutil.rmtree(rec / "products")
    card = measure.measure(rec, tmp_path / "out2", runs_dir=tmp_path, repeat=[rec])
    assert "no cameras.json" in card["cameras"]["not_measured"]
    assert card["completeness"] == {"not_measured": "no mesh in products"}
    assert card["panel"] == {"not_measured": "no mesh in products"}
    assert "no cameras.json" in card["repeatability"]["pairs"][0]["not_measured"]


def test_photographs_that_are_not_there_are_named(tmp_path):
    rec = _write(tmp_path / "rec-a")
    card = measure.measure(rec, tmp_path / "out", runs_dir=tmp_path / "nowhere")
    assert "not in the runs folder" in card["seen_views"][MESH]["not_measured"]


def test_the_command(tmp_path, capsys):
    rec = _write(tmp_path / "rec-a")
    out = tmp_path / "out"
    assert cli.main(["ruler", "measure", "--reconstruction", str(rec), "--out", str(out)]) == 0
    assert "placed_share" in capsys.readouterr().out
    assert (out / "scorecard.json").is_file()
    assert cli.main(["ruler", "measure", "--reconstruction", str(out), "--out", str(out)]) == 2
    inside = ["ruler", "measure", "--reconstruction", str(rec), "--out", str(rec / "ruler")]
    assert cli.main(inside) == 2
    assert not (rec / "ruler").exists()
