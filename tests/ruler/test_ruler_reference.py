"""The reference figures are tested themselves: a reconstruction against its own cameras and its
own surface is without error, and each planted defect shows where it is and nowhere else."""

import argparse
import json
from pathlib import Path

import numpy as np
import pytest
import trimesh

from recon import cli
from recon.capture_set import YUP_TO_ZUP, matrix_to_quat
from recon.ruler import between, complete, measure, views
from recon.ruler import cli as ruler_cli
from recon.ruler.load import Camera
from recon.ruler.reference import Inputs
from recon.ruler.reference_cameras import read

pytestmark = pytest.mark.integration

# The working size, and the photograph's full size: control points are stated in the latter.
W, H, FULL = 192, 144, 3
FOCAL = 250.0
TURN = np.array([[0.36, -0.8, 0.48], [0.8, 0.0, -0.6], [0.48, 0.6, 0.64]])
SCALE, SHIFT = 2.0, np.array([455.0, 434.0, 38.0])


@pytest.fixture(autouse=True)
def small_pictures(monkeypatch):
    monkeypatch.setattr(views, "LONG_SIDE", 64)
    monkeypatch.setattr(complete, "LONG_SIDE", 64)


def _moved(points):
    """The model's frame to the reference's."""
    return SCALE * points @ TURN.T + SHIFT


def _camera(index):
    angle = 2 * np.pi * index / 12
    eye = np.array([3 * np.cos(angle), 3 * np.sin(angle), 1.5 + 0.4 * (index % 3)])
    z = -eye / np.linalg.norm(eye)
    x = np.cross(z, [0, 0, 1])
    x /= np.linalg.norm(x)
    rotation = np.column_stack([x, np.cross(z, x), z])
    name = f"{index:06d}.png"
    return Camera("run-a", name, rotation, eye, FOCAL, FOCAL, W / 2, H / 2, W, H)


def _ring():
    return [_camera(i) for i in range(12)]


def _box(levels=5):
    mesh = trimesh.creation.box((1.0, 1.0, 1.0))
    for _ in range(levels):
        mesh = mesh.subdivide()
    return trimesh.Trimesh(mesh.vertices, mesh.faces, process=False)


def _write(root, cameras=None, mesh=None):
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
    (root / "cameras.json").write_text(json.dumps({"cameras": rows}))
    sheet = {
        "reconstruction": root.name,
        "frame": {"up": "+z"},
        "sfm": {"cameras": [{"model": "PINHOLE", "params": [FOCAL, FOCAL, W / 2, H / 2]}]},
    }
    (root / "datasheet.json").write_text(json.dumps(sheet))
    return root


def _runs(folder):
    """Runs whose images.json keeps the names from before the import."""
    (folder / "run-a").mkdir(parents=True)
    records = [
        {
            "file": f"images/{i:06d}.png",
            "source_name": f"DSC{i:05d}.JPG",
            "width": W * FULL,
            "height": H * FULL,
        }
        for i in range(13)
    ]
    (folder / "run-a" / "images.json").write_text(json.dumps({"images": records}))
    return folder


def _truth(path, cameras=None):
    """The reference's cameras as JSON; the thirteenth photograph was never placed."""
    said = [
        {
            "photo": f"DSC{i:05d}.JPG",
            "position": _moved(c.position).tolist(),
            "rotation": (TURN @ c.rotation).tolist(),
        }
        for i, c in enumerate([*(cameras or _ring()), _camera(0)])
    ]
    said[-1]["photo"] = "DSC00012.JPG"
    path.write_text(json.dumps(said))
    return path


def _cloud(path, mesh=None, count=150_000):
    points, _ = trimesh.sample.sample_surface(mesh or _box(1), count, seed=1)
    trimesh.PointCloud(_moved(points)).export(path)
    return path


def _measure(tmp_path, name, *, placed=None, mesh=None, **inputs):
    rec = _write(tmp_path / f"rec-{name}", placed, mesh)
    runs = tmp_path / "runs"
    if not runs.is_dir():
        _runs(runs)
    return measure.measure(rec, tmp_path / f"out-{name}", runs_dir=runs, against=Inputs(**inputs))


def test_against_its_own_cameras_there_is_no_error_and_the_scale_is_the_fits(tmp_path):
    truth = _truth(tmp_path / "truth.json")
    rec = _write(tmp_path / "rec-a")
    card = measure.measure(
        rec,
        tmp_path / "o",
        runs_dir=_runs(tmp_path / "runs"),
        against=Inputs(cameras=truth, kind="its own cameras"),
    )
    said = card["reference"]["cameras"]
    assert said["common"] == 12 and said["matched_photographs"] == 13
    assert [c["name"] for c in said["not_placed"]] == ["DSC00012.JPG"]
    for how in ("by_positions", "by_orientations"):
        assert said[how]["position"]["max"] < 1e-6
        assert said[how]["rotation_deg"]["max"] < 1e-4
        assert said[how]["cameras_over"] == dict.fromkeys(said[how]["cameras_over"], 0)
    assert said["reference_units_per_model_unit"] == pytest.approx(SCALE)
    assert card["reference"]["kind"] == "its own cameras"
    assert card["summary"]["reference_camera_position_max"]["value"] < 1e-6
    assert "its own cameras" in card["summary"]["reference_camera_position_max"]["note"]
    assert "not_measured" in card["reference"]["surface"]
    assert "not_measured" in card["summary"]["reference_control_rms"]


def test_a_moved_camera_shows_its_error_and_only_it(tmp_path):
    cameras = _ring()
    cameras[4] = Camera(
        **vars(cameras[4]) | {"position": cameras[4].position + np.array([0, 0, 0.5])}
    )
    rec = _write(tmp_path / "rec-b", cameras)
    card = measure.measure(
        rec,
        tmp_path / "o",
        runs_dir=_runs(tmp_path / "runs"),
        against=Inputs(cameras=_truth(tmp_path / "truth.json")),
    )
    said = card["reference"]["cameras"]
    off = {c["name"]: c["by_positions"]["position"] for c in said["per_camera"]}
    assert off["DSC00004.JPG"] == pytest.approx(0.5 * SCALE, abs=1e-6)
    assert max(v for name, v in off.items() if name != "DSC00004.JPG") < 1e-6
    assert said["by_positions"]["cameras_over"]["over_5pct"] == 1
    assert said["by_positions"]["rotation_deg"]["max"] < 1e-4


def test_a_colmap_text_model_is_read_as_camera_to_world(tmp_path):
    camera = _camera(3)
    from_world = camera.rotation.T
    x, y, z, w = matrix_to_quat(tuple(map(tuple, from_world)))
    t = -from_world @ camera.position
    line = f"1 {w} {x} {y} {z} {t[0]} {t[1]} {t[2]} 0 dslr_images/DSC_1.JPG"
    (tmp_path / "images.txt").write_text(f"# a comment\n{line}\n1.0 2.0 -1\n")
    ((name, (centre, turn)),) = read(tmp_path).items()
    assert name == "dslr_images/DSC_1.JPG"
    assert centre == pytest.approx(camera.position)
    assert turn == pytest.approx(camera.rotation)


def test_a_surface_against_itself_and_a_floating_patch_and_a_hole(tmp_path):
    inputs = {
        "cameras": _truth(tmp_path / "truth.json"),
        "surface": _cloud(tmp_path / "scan.ply"),
    }
    whole = _measure(tmp_path, "a", **inputs)["reference"]["surface"]
    assert whole["is"] == "points" and whole["aligned_by"] == "the reference cameras"
    tolerance = whole["tolerances"][1]
    mine = whole["meshes"]["mesh_dense.glb"]
    assert mine["at"]["5x"]["fscore"] > 0.999 and mine["outside_share"] == 0
    assert mine["completeness"]["median"] < whole["spacing"]

    # A patch floating 0.05 model units over the top face: accuracy moves by about that, and
    # nothing is less complete.
    patch = trimesh.creation.box((0.8, 0.8, 0.0001)).subdivide().subdivide()
    patch.apply_translation([0, 0, 0.55])
    floating = trimesh.util.concatenate([_box(), patch])
    more = _measure(tmp_path, "b", mesh=floating, **inputs)["reference"]["surface"]
    theirs = more["meshes"]["mesh_dense.glb"]
    assert theirs["accuracy"]["p90"] == pytest.approx(0.05 * SCALE, abs=tolerance / 2)
    assert theirs["completeness"] == mine["completeness"]
    assert theirs["at"]["2x"]["accuracy_share"] < mine["at"]["2x"]["accuracy_share"] - 0.1

    holed = _box()
    holed.update_faces(np.linalg.norm(holed.triangles_center - [0.5, 0, 0], axis=1) > 0.3)
    less = _measure(tmp_path, "c", mesh=holed, **inputs)["reference"]["surface"]
    theirs = less["meshes"]["mesh_dense.glb"]
    assert theirs["at"]["5x"]["completeness_share"] < 0.97
    assert theirs["at"]["5x"]["accuracy_share"] == pytest.approx(1.0, abs=1e-3)


def test_what_lies_far_from_the_reference_is_outside_it_and_not_an_error(tmp_path):
    far = trimesh.creation.box((0.5, 0.5, 0.5))
    far.apply_translation([4, 0, 0])
    card = _measure(
        tmp_path,
        "b",
        mesh=trimesh.util.concatenate([_box(), far]),
        surface=_cloud(tmp_path / "scan.ply"),
        transform=_transform(tmp_path / "t.json"),
    )
    said = card["reference"]["surface"]
    assert said["aligned_by"] == "--reference-transform"
    mine = said["meshes"]["mesh_dense.glb"]
    assert mine["outside_share"] == pytest.approx(0.2, abs=0.02)
    assert mine["at"]["5x"]["accuracy_share"] > 0.999


def _transform(path):
    said = {"scale": SCALE, "rotation": TURN.tolist(), "translation": SHIFT.tolist()}
    path.write_text(json.dumps(said))
    return path


def test_a_reference_mesh_and_a_meshlab_project_are_read(tmp_path):
    scan = _box(3)
    scan.vertices = _moved(scan.vertices) - SHIFT
    scan.export(tmp_path / "part.ply")
    shift = np.eye(4)
    shift[:3, 3] = SHIFT
    matrix = "\n".join(" ".join(map(str, row)) for row in shift)
    (tmp_path / "scan_alignment.mlp").write_text(
        f'<MLMesh filename="part.ply" label="x"><MLMatrix44>\n{matrix}\n</MLMatrix44></MLMesh>'
    )
    card = _measure(
        tmp_path,
        "a",
        surface=tmp_path / "scan_alignment.mlp",
        transform=_transform(tmp_path / "t.json"),
    )
    said = card["reference"]["surface"]
    assert said["is"] == "a mesh"
    assert said["meshes"]["mesh_dense.glb"]["accuracy"]["p90"] < 1e-4


def _survey(tmp_path, wrong=None):
    """Six points on the box as surveyed and as the photographs see them."""
    on_box = np.array(
        [[0.3, 0.2, 0.5], [-0.3, 0.3, 0.5], [0.2, -0.4, 0.5], [-0.4, -0.2, 0.5],
         [0.5, 0.1, -0.2], [0.1, 0.5, 0.2]]
    )  # fmt: skip
    surveyed = _moved(on_box)
    if wrong is not None:
        surveyed = surveyed.copy()
        surveyed[wrong] += [0, 0, 0.2]
    rows = ["GCP_label,X,Y,Z"]
    rows += [f"P{i},{p[0]},{p[1]},{p[2]}" for i, p in enumerate(surveyed)]
    (tmp_path / "object.csv").write_text("\n".join(rows) + "\n")
    seen = []
    for index, camera in enumerate(_ring()):
        local = (on_box - camera.position) @ camera.rotation
        u = FULL * (FOCAL * local[:, 0] / local[:, 2] + W / 2)
        v = FULL * (FOCAL * local[:, 1] / local[:, 2] + H / 2)
        seen += [f"DSC{index:05d},P{i},{a},{b}" for i, (a, b) in enumerate(zip(u, v, strict=True))]
    (tmp_path / "image.csv").write_text("\n".join(seen) + "\n")
    return {
        "control_points": tmp_path / "object.csv",
        "control_observations": tmp_path / "image.csv",
    }


def test_control_points_that_are_right_leave_nothing_over(tmp_path):
    card = _measure(tmp_path, "a", **_survey(tmp_path))
    said = card["reference"]["control_points"]
    assert said["usable_points"] == 6 and said["observations_left_out"] == []
    assert said["residual"]["max"] < 1e-5
    assert said["leave_one_out"]["max"] < 1e-5
    assert said["surveyed_reprojection_px"]["max"] < 1e-2
    assert said["reference_units_per_model_unit"] == pytest.approx(SCALE)
    assert said["to_mesh"]["mesh_dense.glb"]["max"] < 1e-5
    assert card["summary"]["reference_control_rms"]["value"] < 1e-5


def test_a_corrupted_surveyed_point_shows_in_leave_one_out(tmp_path):
    card = _measure(tmp_path, "a", **_survey(tmp_path, wrong=2))
    said = card["reference"]["control_points"]
    errors = said["leave_one_out"]["per_point"]
    assert errors["P2"] == pytest.approx(0.2, abs=0.01)
    assert said["per_point"]["P2"]["residual"] == pytest.approx(0.2, abs=0.01)
    assert max(v for k, v in errors.items() if k != "P2") < errors["P2"]
    assert said["per_point"]["P0"]["residual"] < 0.01


def test_too_few_points_are_not_measured(tmp_path):
    inputs = _survey(tmp_path)
    lines = inputs["control_observations"].read_text().splitlines()
    inputs["control_observations"].write_text(
        "\n".join(x for x in lines if x.split(",")[1] in ("P0", "P1")) + "\n"
    )
    said = _measure(tmp_path, "a", **inputs)["reference"]["control_points"]
    assert said["usable_points"] == 2 and "fewer than three" in said["not_measured"]


def test_the_summary_says_only_why_a_figure_is_missing(tmp_path):
    scan = _cloud(tmp_path / "scan.ply", count=2000)
    summary = _measure(tmp_path, "a", surface=scan)["summary"]
    said = summary["reference_surface_fscore"]
    assert set(said) == {"not_measured", "unit"} and "nothing aligns" in said["not_measured"]


def test_a_model_in_another_scale_shows_it_in_the_fit_not_in_the_residuals(tmp_path):
    bigger = [Camera(**vars(c) | {"position": 1.1 * c.position}) for c in _ring()]
    inputs = _survey(tmp_path) | {"cameras": _truth(tmp_path / "truth.json")}
    mesh = _box()
    mesh.vertices = 1.1 * mesh.vertices
    rec = _write(tmp_path / "rec-b", bigger, mesh)
    card = measure.measure(
        rec, tmp_path / "o", runs_dir=_runs(tmp_path / "runs"), against=Inputs(**inputs)
    )
    for part in ("cameras", "control_points"):
        assert card["reference"][part]["reference_units_per_model_unit"] == pytest.approx(
            SCALE / 1.1
        )
    assert card["reference"]["cameras"]["by_positions"]["position"]["max"] < 1e-6
    assert card["reference"]["control_points"]["residual"]["max"] < 1e-5


def test_the_command_and_compare_of_two_references(tmp_path, capsys):
    rec = _write(tmp_path / "rec-a")
    runs = _runs(tmp_path / "runs")
    truth = _truth(tmp_path / "truth.json")
    args = ["ruler", "measure", "--reconstruction", str(rec), "--runs-dir", str(runs)]
    args += ["--reference-cameras", str(truth), "--reference-kind"]
    assert cli.main([*args, "kind one", "--out", str(tmp_path / "one")]) == 0
    assert "reference_camera_position_median" in capsys.readouterr().out
    assert cli.main([*args, "kind two", "--out", str(tmp_path / "two")]) == 0
    found = between.between([tmp_path / "one"], [tmp_path / "two"])
    row = next(r for r in found["figures"] if r["figure"] == "reference_camera_position_median")
    assert any("different references" in n for n in row["notes"])
    half = ["ruler", "measure", "--reconstruction", str(rec), "--out", str(tmp_path / "x")]
    assert cli.main([*half, "--check-points", str(truth)]) == 2


@pytest.mark.parametrize("kind", ["points", "observations"])
def test_no_option_named_for_control_points_means_check_points(kind):
    parser = argparse.ArgumentParser()
    ruler_cli.configure(parser)
    base = ["measure", "--reconstruction", "r", "--out", "o"]
    said = parser.parse_args([*base, f"--check-{kind}", "a.csv", "--point-roles", "default"])
    assert getattr(said, f"control_{kind}") == Path("a.csv") and said.point_roles == Path("default")
    with pytest.raises(SystemExit):
        parser.parse_args([*base, f"--control-{kind}", "a.csv"])


def test_roles_given_to_the_ruler_reproduce_the_placement(tmp_path):
    inputs = _survey(tmp_path, wrong=2)
    split = _measure(tmp_path, "a", **inputs, point_roles=Path("default"))
    said = split["reference"]["control_points"]["placement"]
    assert said["state"] == "placed" and said["given"] == {"control": 6, "check": 0, "aside": 0}
    assert said["left_out"]["P2"] == pytest.approx(0.2, abs=0.01)
    roles = {f"P{i}": "check" if i == 2 else "control" for i in range(6)}
    path = tmp_path / "roles.json"
    path.write_text(json.dumps({"format": 1, "placed": True, "roles": roles}))
    held = _measure(tmp_path, "b", **inputs, point_roles=path)
    said = held["reference"]["control_points"]["placement"]
    assert said["checked"] and said["errors"]["P2"] == pytest.approx(0.2, abs=1e-6)
    assert said["error"]["points"] == 1


def test_with_roles_no_figure_of_a_fit_to_every_point_stands_beside_the_placement(tmp_path):
    inputs = _survey(tmp_path, wrong=2)
    roles = {f"P{i}": "check" if i == 2 else "control" for i in range(6)}
    path = tmp_path / "roles.json"
    path.write_text(json.dumps({"format": 1, "placed": True, "roles": roles}))
    said = _measure(tmp_path, "a", **inputs, point_roles=path)["reference"]["control_points"]
    for key in ("residual", "leave_one_out", "surveyed_reprojection_px"):
        assert key not in said
    assert all("residual" not in found for found in said["per_point"].values())
    assert said["fit"]["scale"] == said["placement"]["fit"]["scale"]
    assert all(len(found["per_point"]) == 6 for found in said["to_mesh"].values())
