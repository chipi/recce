"""The ruler on what a real set brings: the fixed views when a camera is missing, views taken
from another run, cost from the server's usage rows, a phone's set without cameras of its own,
portrait pictures, developed RAW photographs, openings and several meshes."""

import json
import shutil

import numpy as np
import pytest
import trimesh
from PIL import Image

from recon.capture_set import YUP_TO_ZUP
from recon.ruler import complete, measure, panel, photo, views, views_fixed
from recon.ruler.load import Camera, Reconstruction, Runs, cameras_of
from recon.ruler.render import BACKGROUND, HOLE, Scene

pytestmark = pytest.mark.integration

W, H = 192, 144
# 64 x 48, made with macOS `sips`: the HEIF library here reads and cannot write.
HEIC = bytes.fromhex(
    "000000246674797068656963000000006d6966314d6950726d6961664d69484268656963000001866d657461"
    "000000000000002168646c72000000000000000070696374000000000000000000000000000000002464696e"
    "660000001c6472656600000000000000010000000c75726c20000000010000000e7069746d00000000000100"
    "00002369696e6600000000000100000015696e666502000000000100006876633100000000e6697072700000"
    "00c56970636f00000013636f6c726e636c78000200020006800000000c636c6c6900cb004000000014697370"
    "650000000000000040000000300000000969726f740000000010706978690000000003080808000000716876"
    "6343010370000000b000000000001ef000fcfdf8f800000b03a00001001740010c01ffff037000000300b000"
    "0003000003001e7024a100010023420101037000000300b0000003000003001ea0142041c18c4e21ee45954d"
    "c080818020a2000100094401c06172c84453640000001969706d610000000000000001000106810203058684"
    "0000001e696c6f630000000044000001000100000001000001ba0000002d000000016d646174000000000000"
    "003d000000292801afa2ee468b2ffff54b7f5f69fffd2c1f6133b44fcdbefff31d6f7e13fa7ff43e6e07099a"
    "9b547e"
)


@pytest.fixture(autouse=True)
def small_pictures(monkeypatch):
    monkeypatch.setattr(views, "LONG_SIDE", 64)
    monkeypatch.setattr(complete, "LONG_SIDE", 64)


def _camera(index, eye, target=(0, 0, 0)):
    eye = np.array(eye, float)
    z = np.array(target, float) - eye
    z /= np.linalg.norm(z)
    x = np.cross(z, [0, 0, 1])
    x /= np.linalg.norm(x)
    rotation = np.column_stack([x, np.cross(z, x), z])
    name = f"{index:06d}.png"
    return Camera("run-a", name, rotation, eye, 400.0, 400.0, W / 2, H / 2, W, H)


def _walk():
    """A walk past the box: long in one direction, uneven."""
    return [_camera(i, (-3 + 0.05 * i * i, -3 - 0.2 * np.sin(i), 1.5)) for i in range(12)]


def _box():
    mesh = trimesh.creation.box((1.0, 1.0, 1.0))
    for _ in range(3):
        mesh = mesh.subdivide()
    colours = np.clip((mesh.vertices + 0.5) * 200 + 40, 0, 255).astype(np.uint8)
    return trimesh.Trimesh(mesh.vertices, mesh.faces, vertex_colors=colours, process=False)


def _glb(path, mesh):
    upright = mesh.copy()
    upright.vertices = mesh.vertices @ np.array(YUP_TO_ZUP)
    upright.export(path)


def _write(root, cameras=None, meshes=None, sheet=None):
    (root / "products").mkdir(parents=True)
    for name, mesh in (meshes or {"mesh_dense.glb": _box()}).items():
        _glb(root / "products" / name, mesh)
    said = {"reconstruction": "rec-0a1b", "frame": {"up": "+z"}} | (sheet or {})
    (root / "datasheet.json").write_text(json.dumps(said))
    if cameras:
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
            for c in cameras
        ]
        (root / "cameras.json").write_text(json.dumps({"cameras": rows}))
    return root


def _angle(a, b):
    return np.degrees(np.arccos(np.clip(a @ b, -1, 1)))


def test_a_missing_first_camera_turns_no_view():
    up = np.array([0, 0, 1.0])
    all_of_them, _, ratio = views_fixed.azimuth_zero(up, _walk())
    without, _, _ = views_fixed.azimuth_zero(up, _walk()[1:])
    assert ratio > views_fixed.NO_MAIN_AXIS
    assert _angle(all_of_them, without) < 2


def test_views_taken_from_one_run_are_the_same_for_both(tmp_path):
    reference = _write(tmp_path / "rec-a", _walk())
    c, s = np.cos(1.1), np.sin(1.1)
    turn = np.array([[c, -s, 0], [s, c, 0], [0, 0, 1.0]])
    shift = np.array([2.0, 1.0, -1.0])
    elsewhere = [
        Camera(
            **vars(k) | {"position": 2 * turn @ k.position + shift, "rotation": turn @ k.rotation}
        )
        for k in _walk()[1:]
    ]
    moved = _box()
    moved.vertices = 2 * moved.vertices @ turn.T + shift
    other = _write(tmp_path / "rec-b", elsewhere, {"mesh_dense.glb": moved})
    a = measure.measure(reference, tmp_path / "out-a", frame_of=reference)
    b = measure.measure(other, tmp_path / "out-b", frame_of=reference)
    assert a["panel"]["views"] == b["panel"]["views"]
    assert b["panel"]["frame_of"] == "rec-a"
    one, two = (np.array(Image.open(tmp_path / f"out-{n}" / "panel.png"), float) for n in "ab")
    # The same pictures, up to the float32 of a GLB.
    assert np.abs(one - two)[:1200].mean() < 1.0


def _row(job, stage, outcome="done", wall=10.0, peak=2_000_000_000, started=1.0):
    return {
        "job_id": job,
        "stage": stage,
        "node": "n1",
        "wall_s": wall,
        "peak_bytes": peak,
        "attempts": 1,
        "outcome": outcome,
        "started_at": started,
    }


def test_cost_is_read_from_the_rows_of_the_reconstructions_own_job(tmp_path):
    usage = tmp_path / "usage.json"
    usage.write_text(
        json.dumps(
            [
                _row("job-0a1b", "sfm/colmap", "lapsed", wall=99.0, peak=None, started=1),
                _row("job-0a1b", "sfm/colmap", wall=20.0, peak=3_000_000_000, started=2),
                _row("job-0a1b", "mesh/openmvs", wall=5.0, started=3),
                _row("job-ffff", "sfm/colmap", wall=1000.0),
            ]
        )
    )
    rec = _write(tmp_path / "rec-a")
    card = measure.measure(rec, tmp_path / "out", usage=usage)
    cost = card["cost"]
    assert cost["job_id"] == "job-0a1b"
    assert [s["stage"] for s in cost["stages"]] == ["sfm/colmap", "mesh/openmvs"]
    assert cost["total_seconds"] == 25.0 and cost["failed_seconds"] == 99.0
    assert cost["peak_memory_gb"] == 3.0
    assert [a["outcome"] for a in cost["failed_attempts"]] == ["lapsed"]
    assert card["summary"]["total_seconds"] == {"value": 25.0, "unit": "s"}
    assert card["summary"]["stage_seconds"]["per_stage"] == {
        "sfm/colmap": {"node": "n1", "seconds": 20.0},
        "mesh/openmvs": {"node": "n1", "seconds": 5.0},
    }
    named = measure.measure(rec, tmp_path / "out2", usage=usage, job_id="job-ffff")
    assert named["cost"]["total_seconds"] == 1000.0
    none = measure.measure(rec, tmp_path / "out3", usage=usage, job_id="job-1234")
    assert "no row of job-1234" in none["cost"]["not_measured"]


def _phone_run(runs, cameras, scene):
    """A run as a phone leaves it: poses in OpenGL axes in a y-up world, intrinsics per
    photograph (PNG here: the HEIF library reads and cannot write)."""
    folder = runs / "run-a"
    (folder / "images").mkdir(parents=True)
    records = []
    flip = np.diag([1.0, -1.0, -1.0])  # OpenCV camera axes to OpenGL's
    zup = np.array(YUP_TO_ZUP, float)
    for camera in cameras:
        name = camera.photo_id
        Image.fromarray(scene.colour(scene.cast(camera))).save(folder / "images" / name)
        rotation = zup.T @ camera.rotation @ flip
        x, y, z, w = trimesh.transformations.quaternion_from_matrix(
            np.block([[rotation, np.zeros((3, 1))], [np.zeros((1, 3)), np.ones((1, 1))]])
        )[[1, 2, 3, 0]]
        position = zup.T @ camera.position
        records.append(
            {
                "file": f"images/{name}",
                "width": W,
                "height": H,
                "intrinsics": {"fx": camera.fx, "fy": camera.fy, "cx": camera.cx, "cy": camera.cy},
                "pose": {
                    "position": dict(zip("xyz", map(float, position), strict=True)),
                    "orientation": dict(zip("xyzw", map(float, (x, y, z, w)), strict=True)),
                },
            }
        )
    (folder / "images.json").write_text(json.dumps({"images": records}))
    convention = {"camera_axes": "opengl", "world_up": "+y", "direction": "camera_to_world"}
    (folder / "manifest.json").write_text(json.dumps({"pose_convention": convention}))
    return runs


def test_a_phones_set_is_measured_from_its_own_poses(tmp_path):
    cameras = _walk()
    runs = _phone_run(tmp_path / "runs", cameras, Scene([_box()]))
    meshes = {"mesh_dense.glb": _box(), "mesh.glb": _box()}
    smaller = _box()
    smaller.update_faces(smaller.triangles_center[:, 2] < 0.4)
    meshes["mesh_textured.glb"] = smaller
    rec = _write(tmp_path / "rec-a", meshes=meshes, sheet={"mesh": {"poses": "prior"}})
    shutil.copy(rec / "products" / "mesh_dense.glb", rec / "products" / "mesh.glb")
    card = measure.measure(rec, tmp_path / "out", runs_dir=runs, repeat=[rec])

    assert card["cameras"]["source"].startswith("the runs' images.json")
    found, _ = cameras_of(Reconstruction(rec), Runs(runs))
    assert np.allclose(found[3].position, cameras[3].position)
    assert np.allclose(found[3].rotation, cameras[3].rotation)
    seen = card["seen_views"]
    assert set(seen) == {"mesh_dense.glb", "mesh_textured.glb"}
    assert seen["mesh_dense.glb"]["median"]["ssim_raw"] > 0.99
    assert seen["mesh_dense.glb"]["lens_from"] == [photo.FROM_PHONE]
    assert "camera error" in seen["mesh_dense.glb"]["camera_caveat"]
    assert card["meshes"]["mesh.glb"]["not_measured"] == "the same file as mesh_dense.glb"
    covered = card["summary"]["covered_median"]["per_mesh"]
    assert covered["mesh_textured.glb"] < covered["mesh_dense.glb"]
    assert (tmp_path / "out" / "panel_mesh_textured.png").is_file()
    # The same phone poses in every run: comparing them would say nothing.
    assert "phone's poses" in card["repeatability"]["pairs"][0]["not_measured"]


def test_without_cameras_a_pass_not_at_the_phones_poses_is_not_guessed_at(tmp_path):
    runs = _phone_run(tmp_path / "runs", _walk()[:3], Scene([_box()]))
    rec = _write(tmp_path / "rec-a", sheet={"mesh": {"poses": "preview"}})
    card = measure.measure(rec, tmp_path / "out", runs_dir=runs)
    assert "not 'prior'" in card["cameras"]["not_measured"]


def test_a_developed_raw_photograph_is_read_from_the_projects_copy(tmp_path):
    cameras = _walk()[:3]
    scene = Scene([_box()])
    images = tmp_path / "runs" / "run-a" / "images"
    images.mkdir(parents=True)
    copies = tmp_path / "recce" / "renditions" / "abc123-1600" / "run-a"
    copies.mkdir(parents=True)
    used, records = [], []
    for index, camera in enumerate(cameras):
        name = f"{index:06d}.nef"
        (images / name).write_bytes(b"not read")
        picture = Image.fromarray(scene.colour(scene.cast(camera)))
        picture.save(copies / f"{index:06d}.jpg", quality=100, subsampling=0)
        used.append({"run_id": "run-a", "photo_id": name, "recipe": "abc123"})
        records.append({"file": f"images/{name}"})
        cameras[index] = Camera(**{**vars(camera), "photo_id": name})
    (tmp_path / "runs" / "run-a" / "images.json").write_text(json.dumps({"images": records}))
    sheet = {
        "inputs": {"photos": used},
        "provenance": {"working": {"long_side": 1600}},
        "sfm": {"cameras": [{"model": "PINHOLE", "params": [400, 400, W / 2, H / 2]}]},
    }
    rec = _write(tmp_path / "rec-a", cameras, sheet=sheet)
    seen = measure.measure(rec, tmp_path / "out", runs_dir=tmp_path / "runs")["seen_views"]
    assert seen["mesh_dense.glb"]["compared"] == 3
    assert seen["mesh_dense.glb"]["median"]["ssim_raw"] > 0.98

    shutil.rmtree(tmp_path / "recce")
    seen = measure.measure(rec, tmp_path / "out2", runs_dir=tmp_path / "runs")["seen_views"]
    assert "developed copy is not in" in seen["mesh_dense.glb"]["not_measured"]


def test_a_phone_held_portrait_is_shown_upright():
    up = np.array([0, 0, 1.0])
    level = _camera(0, (-3, 0, 0))
    assert panel.turns(level, up) == 0
    for quarter in (1, 2, 3):
        a = quarter * np.pi / 2
        roll = np.array([[np.cos(a), -np.sin(a), 0], [np.sin(a), np.cos(a), 0], [0, 0, 1]])
        rolled = Camera(**{**vars(level), "rotation": level.rotation @ roll})
        turned = panel.turns(rolled, up)
        # Where up points in the picture, after the turns: to the top.
        x, y, _ = rolled.rotation.T @ up
        for _ in range(turned):
            x, y = y, -x
        assert (round(x), round(y)) == (0, -1)


def test_only_an_opening_is_painted_as_a_hole():
    holed = _box()
    holed.update_faces(np.linalg.norm(holed.triangles_center - [-0.5, 0, 0], axis=1) > 0.3)
    facing_the_hole = _camera(0, (-3, 0, 0))
    whole = Scene([_box()]).shown(facing_the_hole)
    shown = Scene([holed]).shown(facing_the_hole)
    assert not (whole == HOLE).all(axis=2).any()
    assert tuple(shown[H // 2, W // 2]) == HOLE
    assert tuple(shown[2, 2]) == BACKGROUND and tuple(whole[2, 2]) == BACKGROUND


def test_the_box_fills_most_of_its_picture():
    cameras = _walk()
    frame = views_fixed.frame({"frame": {"up": "+z"}}, [_box()], cameras)
    for view in views_fixed.views(frame):
        local = (frame.corners() - view.position) @ view.rotation
        u = view.fx * local[:, 0] / local[:, 2] + view.cx
        v = view.fy * local[:, 1] / local[:, 2] + view.cy
        share = max(np.ptp(u) / view.width, np.ptp(v) / view.height)
        assert share == pytest.approx(views_fixed.FILL)


def test_the_panels_cameras_are_the_best_covered_and_the_typical_one():
    cameras = [_camera(i, (-3, i, 1)) for i in range(5)]
    said = [0.2, 0.9, 0.5, 0.9, 0.1]
    shares = [
        {"run_id": c.run_id, "photo_id": c.photo_id, "covered_share": s}
        for c, s in zip(cameras, said, strict=True)
    ]
    chosen = views_fixed.camera_views(cameras[::-1], shares)
    assert chosen["best covered"][0].photo_id == "000001.png"  # ties with 000003
    assert chosen["typical"][0].photo_id == "000002.png"
    assert chosen["typical"][1] == 0.5


def test_a_portrait_picture_fits_its_cell_whole():
    picture = np.full((800, 600, 3), 255, np.uint8)
    cell = panel._cell(picture, "portrait")
    rows, columns = np.nonzero((cell[panel._LABEL :] == 255).all(axis=2))
    width, height = views_fixed.CELL
    assert cell.shape == (height + panel._LABEL, width, 3)
    assert (np.ptp(rows) + 1, np.ptp(columns) + 1) == (height, 450)


def test_a_heic_photograph_is_read(tmp_path):
    path = tmp_path / "a.heic"
    path.write_bytes(HEIC)
    for upright in (False, True):
        assert photo.read(path, upright=upright).shape == (48, 64, 3)


def test_cost_takes_the_server_job_the_pass_recorded(tmp_path):
    usage = tmp_path / "usage.json"
    usage.write_text(json.dumps([_row("job-ffff", "sfm/colmap", wall=7.0)]))
    rec = _write(tmp_path / "rec-a")
    (rec / "made_with.json").write_text(json.dumps({"job": {"server_job": "job-ffff"}}))
    cost = measure.measure(rec, tmp_path / "out", usage=usage)["cost"]
    assert cost["job_id"] == "job-ffff" and cost["total_seconds"] == 7.0
    assert cost["job_id_from"] == "made_with.job.server_job"
    named = measure.measure(rec, tmp_path / "out2", usage=usage, job_id="job-1234")["cost"]
    assert (named["job_id"], named["job_id_from"]) == ("job-1234", "--job-id")
