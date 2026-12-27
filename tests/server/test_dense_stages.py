"""The dense stages: photographs left out, the look set, the sizes that follow the working size."""

import io
import json
import logging
import tarfile

import numpy as np
import pycolmap
import pytest
import scene
import trimesh
from PIL import Image

from recon import sfm, surface
from recon.stages import STAGES, ParamError, external, mesh_openmvs, splat_brush


def test_a_pixel_hanging_in_mid_air_is_dropped_at_high_confidence():
    depth = np.full((9, 9), 1000, np.uint16)
    depth[:, 5:] = 3000
    depth[4, 4] = 2000  # between the near and the far surface
    conf = np.full((9, 9), 2, np.uint8)
    for min_conf, c in ((2, conf), (0, conf), (2, None)):
        out = surface.masked_depth(depth, c, min_conf)
        assert out[4, 4] == 0, f"kept at min_conf {min_conf}"
        assert out[0, 0] == 1000 and out[0, 8] == 3000


def test_a_hole_in_the_depth_does_not_eat_its_surroundings():
    depth = np.full((9, 9), 1000, np.uint16)
    depth[4, 4] = 0
    out = surface.masked_depth(depth, None, 2)
    assert (out == depth).all()


def _jpeg(path, colour, size=(64, 48)):
    Image.new("RGB", size, colour).save(path, "JPEG", quality=95)
    return path


def _sfm_inputs(tmp_path, n=4, posed=3, look=False):
    d = tmp_path / "in"
    d.mkdir()
    ids = scene.photo_ids(n)
    (d / "preview").write_text(
        json.dumps({"working": {"long_side": 3200, "jpeg_quality": 90, "depth": False}})
    )
    (d / "poses").write_text(json.dumps({p: scene.pose(i) for i, p in enumerate(ids[:posed])}))
    (d / "intrinsics").write_text(json.dumps({p: scene.INTRINSICS for p in ids[:posed]}))
    files = {name: d / name for name in ("preview", "poses", "intrinsics")}
    for pid in ids:
        files[f"image/{pid}"] = _jpeg(d / f"i-{pid}", (200, 30, 30))
        if look:
            files[f"look/{pid}"] = _jpeg(d / f"l-{pid}", (30, 200, 30))
    return files


def _fake_model(out):
    und = out / "undistorted"
    (und / "images").mkdir(parents=True)
    (und / "sparse").mkdir()
    pycolmap.Reconstruction().write(und / "sparse")
    _jpeg(und / "images" / "000000.jpg", (200, 30, 30), (2000, 1500))
    return und


def test_photographs_without_poses_are_counted_and_said(tmp_path, monkeypatch, caplog):
    def build(shots, out, **kw):
        _fake_model(out)
        return {"images": len(shots)}

    monkeypatch.setattr(sfm, "build", build)
    (tmp_path / "out").mkdir()
    with caplog.at_level(logging.WARNING):
        out = STAGES["sfm/colmap"].fn(_sfm_inputs(tmp_path), {}, tmp_path / "out")
    stats = json.loads(out["sfm_stats"].read_text())
    assert stats["without_poses"] == 1
    assert "1 photographs without phone poses were not used" in caplog.text
    (tmp_path / "ds").mkdir()
    sheet_path = STAGES["datasheet/full"].fn(
        {"sfm_stats": out["sfm_stats"]}, {"job_id": "job-x"}, tmp_path / "ds"
    )
    sheet = json.loads(sheet_path["datasheet"].read_text())
    assert "1 photographs without phone poses were not used." in sheet["limits"]


@pytest.mark.parametrize("depth", [False, True])
def test_the_dense_sizes_follow_the_working_size_and_are_recorded(tmp_path, monkeypatch, depth):
    def build_from_images(images, out, **kw):
        _fake_model(out)
        return {"images": len(images)}

    monkeypatch.setattr(sfm, "build_from_images", build_from_images)
    monkeypatch.setattr(sfm, "build", lambda shots, out, **kw: build_from_images(shots, out))
    # Depth comes with the phone's poses; without them the photographs are solved on their own.
    inputs = _sfm_inputs(tmp_path, posed=4 if depth else 0)
    inputs["preview"].write_text(
        json.dumps({"working": {"long_side": 3200, "jpeg_quality": 90, "depth": depth}})
    )
    (tmp_path / "out").mkdir()
    out = STAGES["sfm/colmap"].fn(inputs, {}, tmp_path / "out")
    brush_cmd, _ = _run_brush(tmp_path, monkeypatch, out["sfm_tar"])
    openmvs_cmds, _ = _run_openmvs(tmp_path, monkeypatch, out["sfm_tar"])
    dense = next(c for c in openmvs_cmds if "DensifyPointCloud" in c[0])
    flag = brush_cmd[brush_cmd.index("--max-resolution") + 1]
    if depth:  # the splat's own size; here the photographs are 2000 px either way
        assert flag == "1920" and "--max-resolution" not in dense
    else:
        assert flag == "1920" and dense[dense.index("--max-resolution") + 1] == "2000"
    assert dense[dense.index("--resolution-level") + 1] == "1"

    splat = tmp_path / "splat.ply"
    splat.write_bytes(b"ply")
    (tmp_path / "ds").mkdir()
    sheet_path = STAGES["datasheet/full"].fn(
        {"sfm_stats": out["sfm_stats"], "preview": inputs["preview"], "splat_ply": splat},
        {"job_id": "job-x"},
        tmp_path / "ds",
    )
    working = json.loads(sheet_path["datasheet"].read_text())["provenance"]["working"]
    assert working["long_side"] == 3200 and working["jpeg_quality"] == 90
    assert working["splat"] == {"max_resolution": int(flag), "steps": 15_000}
    assert "mesh_dense" not in working


def _run_brush(tmp_path, monkeypatch, tar):
    seen: dict = {}

    def run(cmd, cwd, container=None):
        model = next(p for p in cwd.iterdir() if p.name == "undistorted")
        seen["cmd"] = cmd
        seen["images"] = {p.name: p.read_bytes() for p in (model / "images").iterdir()}
        out = cwd / "export"
        out.mkdir()
        (out / "splat.ply").write_bytes(b"ply")
        return type("Done", (), {"returncode": 0, "stdout": "", "stderr": ""})()

    monkeypatch.setattr(external, "run", run)
    monkeypatch.setattr(splat_brush, "tool_path", lambda name: "brush")
    work = tmp_path / "brush"
    work.mkdir()
    splat_brush.run({"sfm_tar": tar}, {}, work)
    return seen["cmd"], seen["images"]


def _run_openmvs(tmp_path, monkeypatch, tar):
    cmds: list = []
    images: dict = {}
    work = tmp_path / "openmvs"
    work.mkdir()

    def run(cmd, cwd, container=None):
        cmds.append(cmd)
        folder = cwd.parent / "images"
        images[cmd[0]] = {p.name: p.read_bytes() for p in folder.iterdir()}
        if cmd[0] == "TextureMesh":
            trimesh.creation.box().export(cwd / "scene_textured.glb")
        return type("Done", (), {"returncode": 0, "stdout": "", "stderr": ""})()

    monkeypatch.setattr(external, "run", run)
    monkeypatch.setattr(mesh_openmvs, "_runner", lambda model: ([], str(model)))
    # The native path copies the text model over the binary one.
    real = mesh_openmvs.unpack

    def unpack(t, into):
        model = real(t, into)
        for name in ("sparse", "sparse_txt"):
            (model / name).mkdir(exist_ok=True)
        return model

    monkeypatch.setattr(mesh_openmvs, "unpack", unpack)
    mesh_openmvs.run({"sfm_tar": tar}, {}, work)
    return cmds, images


def _look_tar(tmp_path):
    und = tmp_path / "src" / "undistorted"
    for folder, colour in (("images", (200, 30, 30)), ("images_look", (30, 200, 30))):
        (und / folder).mkdir(parents=True)
        _jpeg(und / folder / "000000.jpg", colour)
    tar = tmp_path / "sfm.tar"
    with tarfile.open(tar, "w") as t:
        t.add(und, arcname="undistorted")
    return (
        tar,
        (und / "images" / "000000.jpg").read_bytes(),
        (und / "images_look" / "000000.jpg").read_bytes(),
    )


def test_the_splat_trains_on_the_look(tmp_path, monkeypatch):
    tar, _, look = _look_tar(tmp_path)
    _, images = _run_brush(tmp_path, monkeypatch, tar)
    assert images == {"000000.jpg": look}


def test_openmvs_reconstructs_from_matching_and_textures_from_the_look(tmp_path, monkeypatch):
    tar, matching, look = _look_tar(tmp_path)
    _, images = _run_openmvs(tmp_path, monkeypatch, tar)
    for step in ("InterfaceCOLMAP", "DensifyPointCloud", "ReconstructMesh"):
        assert images[step] == {"000000.jpg": matching}, step
    assert images["TextureMesh"] == {"000000.jpg": look}


def test_the_model_keeps_the_look_beside_the_matching_photographs(tmp_path):
    """The same undistortion and names for both, so the poses apply unchanged."""
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "preview"))
    import synthetic_scene as sc

    shots, plain = [], []
    for i, az in enumerate(range(0, 80, 10)):
        centre = sc.arc_centre(az)
        rot, trans = sc.look_at(centre)
        image = sc.write_jpeg(tmp_path / f"in{i}.jpg", sc.render(centre))
        green = tmp_path / f"look{i}.jpg"
        with Image.open(image) as im:
            Image.fromarray(np.asarray(im.convert("RGB"))[..., [1, 0, 2]]).save(green, "JPEG")
        k = (sc.FOCAL, sc.FOCAL, sc.W / 2, sc.H / 2)
        shots.append(sfm.Shot(f"{i:06d}.jpg", image, k, rot, trans, look=green))
        plain.append(sfm.Shot(f"{i:06d}.jpg", image, k, rot, trans))
    got = sfm.build(shots, tmp_path / "look", features=1500, partners=6)
    sfm.build(plain, tmp_path / "plain", features=1500, partners=6)
    und = tmp_path / "look" / "undistorted"
    names = sorted(p.name for p in (und / "images").iterdir())
    assert names == sorted(p.name for p in (und / "images_look").iterdir())
    for name in names:
        with (
            Image.open(und / "images" / name) as a,
            Image.open(und / "images_look" / name) as b,
            Image.open(tmp_path / "plain" / "undistorted" / "images" / name) as c,
        ):
            assert a.size == b.size
            swapped = np.asarray(a.convert("RGB"), int)[..., [1, 0, 2]]
            assert np.abs(swapped - np.asarray(b.convert("RGB"), int)).mean() < 6
            assert np.abs(np.asarray(a, int) - np.asarray(c, int)).mean() < 1
    assert got["look_images"] == len(shots)
    assert not (tmp_path / "plain" / "undistorted" / "images_look").exists()


def test_the_texture_is_painted_from_the_look(tmp_path):
    d = tmp_path / "in"
    d.mkdir()
    ids = scene.photo_ids(4)
    (d / "preview").write_text(json.dumps(scene.snapshot(4)))
    (d / "poses").write_text(json.dumps({p: scene.pose(i) for i, p in enumerate(ids)}))
    (d / "intrinsics").write_text(json.dumps({p: scene.INTRINSICS for p in ids}))
    files = {name: d / name for name in ("preview", "poses", "intrinsics")}
    for pid in ids:
        (d / f"d-{pid}").write_bytes(scene.depth_png())
        (d / f"c-{pid}").write_bytes(scene.png(2, np.uint8))
        files[f"depth/{pid}"], files[f"confidence/{pid}"] = d / f"d-{pid}", d / f"c-{pid}"
        for prefix, colour in (("image", (200, 30, 30)), ("look", (30, 200, 30))):
            buf = io.BytesIO()
            Image.new("RGB", (scene.W, scene.H), colour).save(buf, "PNG")
            (d / f"{prefix}-{pid}").write_bytes(buf.getvalue())
            files[f"{prefix}/{pid}"] = d / f"{prefix}-{pid}"
    (tmp_path / "out").mkdir()
    fused = STAGES["mesh/tsdf"].fn(files, {}, tmp_path / "out")
    colours = np.asarray(trimesh.load(fused["mesh_ply"]).visual.vertex_colors)[:, :3]
    assert colours[:, 0].mean() > 150 > colours[:, 1].mean() + 100  # geometry: matching
    (tmp_path / "tex").mkdir()
    out = STAGES["mesh/textured"].fn({**files, "mesh_ply": fused["mesh_ply"]}, {}, tmp_path / "tex")
    textured = trimesh.load(out["mesh_textured_glb"])
    part = next(g for name, g in textured.geometry.items() if name.startswith("view_"))
    pixel = np.asarray(part.visual.material.baseColorTexture.convert("RGB"))[0, 0]
    assert pixel[1] > 150 > pixel[0] + 100
    stats = json.loads(out["texture_stats"].read_text())
    assert stats["look_images"] == 4 and stats["image_scale"] == 0.6


def test_the_versions_of_the_changed_stages_are_new():
    # At least these, so that no result of an older build is served as theirs.
    floors = {
        "mesh/tsdf": 4,
        "mesh/textured": 2,
        "sfm/colmap": 3,
        "mesh/openmvs": 2,
        "splat/brush": 2,
        "datasheet/full": 7,
    }
    assert all(int(STAGES[name].version) >= floor for name, floor in floors.items())


def test_the_datasheet_names_what_the_model_was_made_from():
    from recon.stages import datasheet

    listed = {
        "photos": [
            {"run_id": "r", "photo_id": "1.jpg", "sha256": "a" * 64, "working_sha256": "b" * 64}
        ],
        "omitted": [{"id": "r/2.jpg", "reason": "unreadable"}],
    }
    assert datasheet._made_from({"inputs": listed}) == {"inputs": listed}
    assert datasheet._made_from({}) == {}
    assert datasheet._made_from({"inputs": "nonsense"}) == {}


def test_the_datasheets_frame_follows_the_upright_the_pass_found():
    from recon.stages import datasheet

    model = {"name": "model", "up": None}
    found = {"upright": {"determined": True, "method": "level camera axes"}}
    assert datasheet._frame({"frame": model}, found) == {"frame": {"name": "model", "up": "+z"}}
    # Not determined: the model was left as it came, and the frame says so.
    unknown = {"upright": {"determined": False}}
    assert datasheet._frame({"frame": model}, unknown) == {"frame": model}
    # A phone's frame is the phone's: the pass does not turn it.
    arkit = {"name": "arkit", "up": "+z"}
    assert datasheet._frame({"frame": arkit}, {}) == {"frame": arkit}
    assert datasheet._frame({}, found) == {}


def test_the_datasheet_counts_the_cameras_of_a_model_that_names_none(tmp_path):
    stats = tmp_path / "stats"
    stats.write_text(json.dumps({"images": 7, "sim3_scale": 1.0}))
    out = STAGES["datasheet/full"].fn({"sfm_stats": stats}, {}, tmp_path)
    assert json.loads(out["datasheet"].read_text())["sfm"]["cameras"] == 7
    # A photo-only model names its cameras (make, lens): that list stays.
    stats.write_text(json.dumps({"images": 7, "cameras": [{"model": "PINHOLE"}]}))
    out = STAGES["datasheet/full"].fn({"sfm_stats": stats}, {}, tmp_path)
    assert json.loads(out["datasheet"].read_text())["sfm"]["cameras"] == [{"model": "PINHOLE"}]


def test_the_camera_stage_orders_by_capture_time_and_says_what_it_left_out(tmp_path, monkeypatch):
    from PIL import ExifTags

    seen: dict = {}

    def build_from_images(images, out, **kw):
        _fake_model(out)
        seen["images"], seen["minutes"] = images, kw["match_minutes"]
        return {
            "images": 1,
            "photos": 3,
            "registered": 1,
            "unregistered": 2,
            "models": [{"images": 1, "points": 5, "registered": ["000000.jpg"]}],
            "unplaced": [{"name": "000002.jpg", "why": "too few matches", "best_inliers": 3}],
        }

    monkeypatch.setattr(sfm, "build_from_images", build_from_images)
    inputs = {"preview": tmp_path / "preview"}
    inputs["preview"].write_text(json.dumps({"working": {"depth": False}}))
    # Named in the reverse of the order they were taken in.
    for name, second in (("a", 30), ("b", 20), ("c", 10)):
        exif = Image.Exif()
        exif[ExifTags.IFD.Exif] = {ExifTags.Base.DateTimeOriginal: f"2026:12:24 22:39:{second}"}
        path = tmp_path / f"{name}.jpg"
        Image.new("RGB", (64, 48)).save(path, exif=exif)
        inputs[f"image/r/{name}"] = path
    (tmp_path / "out").mkdir()
    out = STAGES["sfm/colmap"].fn(inputs, {"match_minutes": 5}, tmp_path / "out")
    assert [p.stem for p in seen["images"]] == ["c", "b", "a"] and seen["minutes"] == 5
    stats = json.loads(out["sfm_stats"].read_text())
    assert stats["models"][0]["registered"] == ["r/c"]
    assert stats["unplaced"] == [{"photo": "r/a", "why": "too few matches", "best_inliers": 3}]
    assert stats["warning"] == (
        "A poor result: 1 of 3 photographs placed (33%); 2 are not in the model."
    )
    # Every photograph given is measured, placed or not.
    assert set(stats["measures"]) == {"r/a", "r/b", "r/c"}
    assert stats["measures"]["r/a"]["clipped_dark"] == 1.0


def test_the_matching_budget_is_a_declared_parameter():
    stage = STAGES["sfm/colmap"]
    stage.check_params({"match_minutes": 30, "poses": "prior"})
    for bad in (0, 721, 1.5, "30"):
        with pytest.raises(ParamError):
            stage.check_params({"match_minutes": bad})


@pytest.mark.parametrize("sift", ["standard", "thorough"])
def test_the_camera_stage_takes_the_feature_search_to_the_solver_and_records_it(
    tmp_path, monkeypatch, sift
):
    seen: dict = {}

    def build_from_images(images, out, **kw):
        seen["sift"] = kw["sift"]
        _fake_model(out)
        return {"images": 3, "photos": 3, "registered": 3, "unregistered": 0, "unplaced": []}

    monkeypatch.setattr(sfm, "build_from_images", build_from_images)
    inputs = {"preview": tmp_path / "preview"}
    inputs["preview"].write_text(json.dumps({"working": {"depth": False}}))
    for name in ("a", "b", "c"):
        _jpeg(tmp_path / name, (10, 20, 30))
        inputs[f"image/r/{name}"] = tmp_path / name
    (tmp_path / "out").mkdir()
    params = {} if sift == "standard" else {"sift": sift}
    STAGES["sfm/colmap"].check_params(params)
    out = STAGES["sfm/colmap"].fn(inputs, params, tmp_path / "out")
    stats = json.loads(out["sfm_stats"].read_text())
    assert (seen["sift"], stats["sift"], stats["guarded"]) == (sift, sift, 0)


def test_the_feature_search_is_one_of_two():
    with pytest.raises(ParamError):
        STAGES["sfm/colmap"].check_params({"sift": "fast"})
