"""A capture with depth and photographs without poses: one frame, the phone's, and each product
stating what it was built in."""

import json
import sys
from pathlib import Path

import numpy as np
import pycolmap
import pytest
import trimesh
from PIL import Image

from recon import sfm
from recon.stages import STAGES

sys.path.insert(0, str(Path(__file__).parent / "preview"))
import synthetic_scene as sc

PHONE = [f"000000000000-{i:04d}" for i in range(4)]
CAMERA = [f"000000000001-{i:04d}" for i in range(6)]
POSE = {
    "position": {"x": 0.0, "y": 0.0, "z": 0.0},
    "orientation": {"x": 0.0, "y": 0.0, "z": 0.0, "w": 1.0},
    "direction": "camera_to_world",
}
SNAPSHOT = {
    "scale_state": "metric-from-priors",
    "working": {"long_side": 1600, "jpeg_quality": 90, "depth": True},
    "cameras": [],
}


def _inputs(folder: Path, posed: list[str], loose: list[str]) -> dict[str, Path]:
    folder.mkdir()
    (folder / "preview").write_text(json.dumps(SNAPSHOT))
    (folder / "poses").write_text(json.dumps({p: POSE for p in posed}))
    intr = {"width": 64, "height": 48, "fx": 50.0, "fy": 50.0, "cx": 32.0, "cy": 24.0}
    (folder / "intrinsics").write_text(json.dumps({p: intr for p in posed}))
    files = {n: folder / n for n in ("preview", "poses", "intrinsics")}
    for pid in [*posed, *loose]:
        path = folder / f"i-{pid}"
        Image.new("RGB", (64, 48), (200, 30, 30)).save(path, "JPEG")
        files[f"image/{pid}"] = path
    return files


def _fake_model(out: Path) -> None:
    und = out / "undistorted"
    (und / "images").mkdir(parents=True)
    (und / "sparse").mkdir()
    pycolmap.Reconstruction().write(und / "sparse")
    Image.new("RGB", (64, 48)).save(und / "images" / "000000.jpg", "JPEG")


def _solve(tmp_path, monkeypatch, posed, loose) -> tuple[dict, dict]:
    """sfm/colmap's stats and what the solver was handed; the solvers themselves are stand-ins."""
    given: dict = {}

    def build(shots, out, loose=(), **kw):
        given.update(shots=len(shots), loose=len(loose))
        _fake_model(out)
        names = [name for name, _, _ in loose]
        return {
            "images": len(shots) + len(names) - 1,
            "without_poses": len(names),
            "without_poses_placed": len(names) - 1,
        }

    def build_from_images(*a, **k):
        raise AssertionError("a second frame: the photographs solved on their own")

    monkeypatch.setattr(sfm, "build", build)
    monkeypatch.setattr(sfm, "build_from_images", build_from_images)
    (tmp_path / "out").mkdir()
    out = STAGES["sfm/colmap"].fn(_inputs(tmp_path / "in", posed, loose), {}, tmp_path / "out")
    return json.loads(out["sfm_stats"].read_text()), given


def test_mostly_pose_less_photographs_with_depth_are_solved_in_the_phones_frame(
    tmp_path, monkeypatch
):
    stats, given = _solve(tmp_path, monkeypatch, PHONE, CAMERA)
    assert given == {"shots": 4, "loose": 6}
    assert stats["without_poses"] == 6 and stats["without_poses_placed"] == 5


def test_depth_with_too_few_poses_fails_with_a_sentence(tmp_path):
    (tmp_path / "out").mkdir()
    inputs = _inputs(tmp_path / "in", PHONE[:2], CAMERA)
    with pytest.raises(ValueError, match=r"at least 3 photographs with the phone's poses; .* 2"):
        STAGES["sfm/colmap"].fn(inputs, {}, tmp_path / "out")


def _sheet(tmp_path: Path, sfm_stats: dict) -> dict:
    folder = tmp_path / "sheet"
    folder.mkdir()
    box = trimesh.creation.box()
    box.export(folder / "mesh.ply")
    (folder / "mesh.glb").write_bytes(trimesh.Scene(box).export(file_type="glb"))
    (folder / "dense.glb").write_bytes((folder / "mesh.glb").read_bytes())
    (folder / "splat.ply").write_bytes(b"splat")
    (folder / "preview").write_text(json.dumps(SNAPSHOT))
    (folder / "stats.json").write_text(json.dumps(sfm_stats))
    (folder / "work").mkdir()
    made = STAGES["datasheet/full"].fn(
        {
            "mesh_ply": folder / "mesh.ply",
            "mesh_glb": folder / "mesh.glb",
            "mesh_dense_glb": folder / "dense.glb",
            "splat_ply": folder / "splat.ply",
            "sfm_stats": folder / "stats.json",
            "preview": folder / "preview",
        },
        {"job_id": "job-x", "counts": {"photos": 10}},
        folder / "work",
    )
    return json.loads(made["datasheet"].read_text())


def _stated(sheet: dict) -> dict:
    return {p["kind"]: (p["scale"], p["unit"], p["frame"]) for p in sheet["products"]}


def test_each_product_states_the_frame_it_was_built_in(tmp_path):
    sheet = _sheet(tmp_path, {"images": 9, "without_poses": 6, "without_poses_placed": 5})
    device = ("metric-from-priors", "m", "the device's")
    assert _stated(sheet) == {k: device for k in ("mesh", "mesh_ply", "mesh_dense", "splat")}
    assert sheet["registration"] == {"photos": 10, "registered": 9}
    said = "6 photographs came without phone poses: 5 were placed against the posed ones, 1 not."
    assert said in sheet["limits"]


def test_a_dense_model_solved_on_its_own_is_never_labelled_with_the_meshes_metres(tmp_path):
    sheet = _sheet(tmp_path, {"images": 9, "scale": "arbitrary", "upright": {"determined": True}})
    stated = _stated(sheet)
    assert stated["mesh"] == ("metric-from-priors", "m", "the device's")
    assert stated["mesh_dense"] == ("arbitrary", "model units", "the model's own")
    assert stated["splat"] == ("arbitrary", "model units", "the model's own")


def test_pose_less_photographs_are_placed_in_the_posed_ones_frame(tmp_path):
    """Real COLMAP: eight photographs with poses, three without."""
    shots, loose, centres = [], [], {}
    for i, az in enumerate(range(0, 80, 10)):
        centre = sc.arc_centre(az)
        rot, trans = sc.look_at(centre)
        image = sc.write_jpeg(tmp_path / f"in{i}.jpg", sc.render(centre))
        k = (sc.FOCAL, sc.FOCAL, sc.W / 2, sc.H / 2)
        shots.append(sfm.Shot(f"{i:06d}.jpg", image, k, rot, trans))
        centres[f"{i:06d}.jpg"] = centre
    for i, az in enumerate((15, 35, 55), 8):
        centre = sc.arc_centre(az, radius=3.9)
        image = sc.write_jpeg(tmp_path / f"in{i}.jpg", sc.render(centre))
        loose.append((f"{i:06d}.jpg", image, None))
        centres[f"{i:06d}.jpg"] = centre

    stats = sfm.build(shots, tmp_path / "model", features=2000, partners=6, loose=loose)
    assert stats["without_poses"] == 3 and stats["without_poses_placed"] == 3
    assert stats["images"] == 11 and stats["unplaced"] == []
    rec = pycolmap.Reconstruction(tmp_path / "model" / "undistorted" / "sparse")
    found = {img.name: img.projection_center() for img in rec.images.values()}
    assert set(found) == set(centres)
    for name, centre in centres.items():
        assert np.linalg.norm(found[name] - centre) < 0.1, name  # metres, on a 4 m arc


def test_a_full_pass_counts_the_placed_photographs_from_its_own_cameras(tmp_path):
    """No preview ran: it places none, and the pass placed what the Studio sent with a pose."""
    (tmp_path / "work").mkdir()
    box = trimesh.creation.box()
    box.export(tmp_path / "mesh.ply")
    (tmp_path / "mesh.glb").write_bytes(trimesh.Scene(box).export(file_type="glb"))
    photos = [{"run_id": "r", "photo_id": str(i)} for i in range(10)]
    said = SNAPSHOT | {"inputs": {"photos": photos, "omitted": [], "posed": 8}}
    (tmp_path / "preview").write_text(json.dumps(said))
    made = STAGES["datasheet/full"].fn(
        {
            "mesh_ply": tmp_path / "mesh.ply",
            "mesh_glb": tmp_path / "mesh.glb",
            "preview": tmp_path / "preview",
        },
        {"job_id": "job-x", "counts": {"photos": 10}},
        tmp_path / "work",
    )
    sheet = json.loads(made["datasheet"].read_text())
    assert sheet["registration"] == {"photos": 10, "registered": 8}
