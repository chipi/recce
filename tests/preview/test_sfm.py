"""recon.sfm on a small synthetic scene: the model the dense products start from."""

import json
from pathlib import Path

import numpy as np
import pytest
import synthetic_scene as sc
from PIL import Image

from recon import sfm


def test_a_model_at_known_poses_is_refined_and_stays_in_their_frame(tmp_path):
    shots = []
    for i, az in enumerate(range(0, 80, 10)):
        centre = sc.arc_centre(az)
        rot, trans = sc.look_at(centre)
        image = sc.write_jpeg(tmp_path / f"in{i}.jpg", sc.render(centre))
        shots.append(sfm.Shot(f"{i:06d}.jpg", image, (sc.FOCAL, sc.FOCAL, sc.W / 2, sc.H / 2),
                              rot, trans))  # fmt: skip
    out = tmp_path / "model"
    stats = sfm.build(shots, out, features=2000, partners=6)
    assert stats["images"] == len(shots)
    assert stats["points"] > 200 and stats["reprojection_px"] < 1.5
    # One similarity brings the refined model back onto the given poses: scale near 1.
    assert abs(stats["sim3_scale"] - 1) < 0.05
    undistorted = out / "undistorted"
    assert len(list((undistorted / "images").iterdir())) == len(shots)
    assert (undistorted / "sparse_txt" / "images.txt").is_file()
    import pycolmap

    rec = pycolmap.Reconstruction(undistorted / "sparse")
    centres = {img.name: img.projection_center() for img in rec.images.values()}
    for s in shots:
        given = -s.rotation.T @ s.translation
        assert np.linalg.norm(centres[s.name] - given) < 0.05  # metres, on a 4 m arc


def test_a_model_from_the_photographs_alone(tmp_path):
    """No poses, no intrinsics: COLMAP finds the camera and the poses; the shape is right up to
    one similarity."""
    images, centres = [], []
    for i, az in enumerate(range(0, 80, 10)):
        centre = sc.arc_centre(az)
        images.append(sc.write_jpeg(tmp_path / f"in{i}.jpg", sc.render(centre)))
        centres.append(centre)
    stats = sfm.build_from_images(images, tmp_path / "model", features=2000)
    assert stats["images"] >= 6
    assert stats["scale"] == "arbitrary" and len(stats["cameras"]) == 1
    assert abs(stats["cameras"][0]["params"][0] - sc.FOCAL) / sc.FOCAL < 0.15
    assert (tmp_path / "model" / "undistorted" / "sparse_txt" / "images.txt").is_file()


def test_a_photo_only_model_is_turned_upright_and_centred(tmp_path):
    """COLMAP's own frame has no up; the viewer and every product assume +z (the no-LiDAR desk
    showed from an arbitrary side, 2026-12-24). Upright photographs have level x axes."""
    import pycolmap

    images = []
    for i, az in enumerate(range(0, 80, 10)):
        images.append(sc.write_jpeg(tmp_path / f"in{i}.jpg", sc.render(sc.arc_centre(az))))
    sfm.build_from_images(images, tmp_path / "model", features=2000)
    rec = pycolmap.Reconstruction(tmp_path / "model" / "sparse" / "0")
    for img in rec.images.values():
        rot = img.cam_from_world().rotation.matrix()
        assert abs(rot[0] @ [0, 0, 1]) < 0.1  # the camera's x axis is level
        assert -rot[1] @ [0, 0, 1] > 0.5  # and its up points up
    xyz = np.array([p.xyz for p in rec.points3D.values()])
    assert np.linalg.norm(np.median(xyz, axis=0)) < 0.1 * np.ptp(xyz, axis=0).max()


def test_the_vertical_comes_from_level_camera_axes():
    tilt = np.radians(35)
    rotations = []
    for az in np.radians(range(0, 80, 10)):
        # Looking down 35 degrees toward the origin from azimuth az; world z is up.
        fwd = np.array([-np.cos(az) * np.cos(tilt), -np.sin(az) * np.cos(tilt), -np.sin(tilt)])
        x = np.cross(fwd, [0, 0, 1])
        x /= np.linalg.norm(x)
        rotations.append(np.stack([x, np.cross(fwd, x), fwd]))
    turn, info = sfm.upright_rotation(rotations)
    assert info["determined"] and info["method"] == "level camera axes"
    assert np.allclose(turn, np.eye(3), atol=1e-6)


def test_markers_seen_in_a_photo_only_model_give_it_metres(tmp_path, monkeypatch):
    """With printed markers in view the model comes out in metres (recon.markers). The synthetic
    scene holds no sheet, so the markers' corners are given in model units."""
    import pycolmap

    from recon import markers

    images = [sc.write_jpeg(tmp_path / f"in{i}.jpg", sc.render(sc.arc_centre(az)))
              for i, az in enumerate(range(0, 80, 10))]  # fmt: skip
    assert sfm.build_from_images(images, tmp_path / "plain", features=2000)["scale"] == "arbitrary"

    def found(projections, images, min_views=3):
        side = markers.SIDE_MM / 1000 / 0.5  # the sheet in a model where one unit is 0.5 m
        bar = markers.BAR_MM / 1000 / 0.5
        square = np.array([[0, 0, 0], [side, 0, 0], [side, side, 0], [0, side, 0]], float)
        return markers.Found({0: square, 1: np.add(square, [0, bar, 0])}, {0: 5, 1: 5})

    monkeypatch.setattr(markers, "locate", found)
    sized = sfm.build_from_images(images, tmp_path / "sized", features=2000)
    assert sized["scale"] == "scaled-by-markers"
    assert abs(sized["markers"]["metres_per_unit"] - 0.5) < 1e-6
    assert set(sized["markers"]["reference_points"]) == {"0", "1"}
    # Every copy of the model was scaled alike: the plain model, the undistorted one, the text.
    a = pycolmap.Reconstruction(tmp_path / "sized" / "sparse" / "0")
    b = pycolmap.Reconstruction(tmp_path / "sized" / "undistorted" / "sparse_txt")
    ca = sorted(np.linalg.norm(img.projection_center()) for img in a.images.values())
    cb = sorted(np.linalg.norm(img.projection_center()) for img in b.images.values())
    assert np.allclose(ca, cb, atol=1e-6)


def test_the_thread_count_and_image_size_reach_every_colmap_step(tmp_path, monkeypatch):
    """A node's memory holds a few extraction threads at 3200 px, not one per core (2026-12-24)."""
    import pycolmap

    class StopError(Exception):
        pass

    seen = {}
    monkeypatch.setattr(
        pycolmap,
        "extract_features",
        lambda *a, **kw: seen.update(
            extract=kw["extraction_options"].num_threads,
            size=kw["extraction_options"].max_image_size,
        ),
    )
    monkeypatch.setattr(
        pycolmap,
        "match_exhaustive",
        lambda *a, **kw: seen.update(match=kw["matching_options"].num_threads),
    )

    def mapping(*a, **kw):
        seen["map"] = kw["options"].num_threads
        raise StopError

    monkeypatch.setattr(pycolmap, "incremental_mapping", mapping)
    Image.new("RGB", (64, 48)).save(tmp_path / "a.jpg")
    with pytest.raises(StopError):
        sfm.build_from_images(
            [tmp_path / "a.jpg"] * 3, tmp_path / "m", threads=2, max_image_size=1600
        )
    assert seen == {"extract": 2, "size": 1600, "match": 2, "map": 2}


def _reprojection_errors(model: Path, cameras: list[dict]) -> np.ndarray:
    """Every observation of the model's points, projected through the emitted cameras."""
    import pycolmap

    rec = pycolmap.Reconstruction(model)
    by_name = {c["name"]: c for c in cameras}
    errors = []
    for img in rec.images.values():
        c = by_name[img.name]
        rot, centre = np.array(c["rotation"]), np.array(c["position"])
        for p in img.points2D:
            if not p.has_point3D():
                continue
            x, y, z = rot.T @ (rec.points3D[p.point3D_id].xyz - centre)
            uv = np.array([c["fx"] * x / z + c["cx"], c["fy"] * y / z + c["cy"]])
            errors.append(np.linalg.norm(uv - p.xy))
    return np.array(errors)


def test_the_stage_brings_home_its_cameras_in_the_models_final_frame(tmp_path):
    from recon.stages import STAGES

    preview = tmp_path / "preview"
    preview.write_text(json.dumps({"working": {"depth": False}}))
    inputs = {"preview": preview}
    for i, az in enumerate(range(0, 100, 10)):
        image = sc.write_jpeg(tmp_path / f"in{i}.jpg", sc.render(sc.arc_centre(az)))
        inputs[f"image/run-1/{i + 1:06d}.jpg"] = image
    (tmp_path / "out").mkdir()
    out = STAGES["sfm/colmap"].fn(inputs, {"features": 2000}, tmp_path / "out")

    assert STAGES["sfm/colmap"].output_problems(set(out)) is None
    doc = json.loads(out["sfm_cameras"].read_text())
    cameras = doc["cameras"]
    assert len(cameras) >= 8 and {c["run_id"] for c in cameras} == {"run-1"}
    for c in cameras:
        rot = np.array(c["rotation"])
        assert np.allclose(rot.T @ rot, np.eye(3), atol=1e-6) and np.linalg.det(rot) > 0
        assert c["photo_id"].endswith(".jpg") and c["model"] == "PINHOLE"
        assert -rot[:, 1] @ [0, 0, 1] > 0.5  # camera-to-world: its up points up in the z-up frame
        assert rot[:, 2] @ -np.array(c["position"]) > 0  # and it looks at the model, at the origin
    c_names = [{**c, "name": f"{int(c['photo_id'][:6]) - 1:06d}.jpg"} for c in cameras]
    errors = _reprojection_errors(tmp_path / "out" / "model" / "undistorted" / "sparse", c_names)
    assert len(errors) > 1000
    stats = json.loads(out["sfm_stats"].read_text())
    assert stats["relaxed"] == []
    assert len(stats["measures"]) == 10
    one = stats["measures"]["run-1/000001.jpg"]
    assert one["keypoints"] > 100 and one["textured_share"] > 0 and one["sharpness"] > 0
    print(f"reprojection px: median {np.median(errors):.3f}, p95 {np.percentile(errors, 95):.3f}")
    assert np.median(errors) < 1.0 and np.percentile(errors, 95) < 2.0
    points = np.array(doc["points"])
    assert 200 < len(points) <= 20_000 and points.shape[1] == 6
    assert points[:, 3:].max() > 0 and points[:, 3:].max() <= 255


def test_the_cameras_of_a_model_at_known_poses_are_in_the_poses_frame(tmp_path):
    shots = []
    for i, az in enumerate(range(0, 80, 10)):
        centre = sc.arc_centre(az)
        rot, trans = sc.look_at(centre)
        image = sc.write_jpeg(tmp_path / f"in{i}.jpg", sc.render(centre))
        shots.append(sfm.Shot(f"{i:06d}.jpg", image, (sc.FOCAL, sc.FOCAL, sc.W / 2, sc.H / 2),
                              rot, trans))  # fmt: skip
    sfm.build(shots, tmp_path / "model", features=2000, partners=6)
    cameras, points = sfm.model_cameras(tmp_path / "model" / "undistorted" / "sparse", 100)
    assert len(points) == 100
    by_name = {c["name"]: c for c in cameras}
    for s in shots:
        got = by_name[s.name]
        assert np.linalg.norm(np.array(got["position"]) + s.rotation.T @ s.translation) < 0.05
        assert np.allclose(np.array(got["rotation"]), s.rotation.T, atol=0.02)


@pytest.fixture(scope="module")
def whole(tmp_path_factory):
    """A model of eight photographs, with its database and images."""
    tmp = tmp_path_factory.mktemp("relaxed")
    images = [sc.write_jpeg(tmp / f"in{i}.jpg", sc.render(sc.arc_centre(az)))
              for i, az in enumerate(range(0, 80, 10))]  # fmt: skip
    sfm.build_from_images(images, tmp / "model", features=2000)
    return tmp / "model"


def _without(model: Path, name: str):
    """(the model as it was, the same without the photograph `name`)."""
    import pycolmap

    full, first = (pycolmap.Reconstruction(model / "sparse" / "0") for _ in range(2))
    (gone,) = [
        first.image(i).frame_id for i in first.reg_image_ids() if first.image(i).name == name
    ]
    first.deregister_frame(gone)
    return full, first


@pytest.mark.parametrize("shifted", [False, True])
def test_a_photograph_joins_a_relaxed_round_only_if_its_own_fit_holds(
    whole, tmp_path, monkeypatch, shifted
):
    import pycolmap

    full, first = _without(whole, "000007.jpg")
    if shifted:
        image = next(i for i in full.reg_image_ids() if full.image(i).name == "000007.jpg")
        frame = full.frame(full.image(image).frame_id)
        pose = frame.rig_from_world
        frame.rig_from_world = pycolmap.Rigid3d(
            pose.rotation, pose.translation + np.array([0.05, 0, 0])
        )
    monkeypatch.setattr(pycolmap, "incremental_mapping", lambda *a, **kw: {0: full})
    # The whole model's mean is not what is under test here.
    monkeypatch.setattr(sfm, "RELAXED_WORSE_PX", 100.0)
    rec, relaxed, refused = sfm._extend(first, whole / "database.db", whole / "images", tmp_path, 1)
    if shifted:
        assert (relaxed, set(refused)) == (set(), {"000007.jpg"})
        assert rec is first
    else:
        assert (relaxed, refused) == ({"000007.jpg"}, {})
        assert rec.num_reg_images() == 8


def _strip(rec, name: str, keep: int) -> None:
    """Leave the photograph `name` of `rec` on `keep` triangulated points."""
    image = next(i for i in rec.reg_image_ids() if rec.image(i).name == name)
    seen = [i for i, p in enumerate(rec.image(image).points2D) if p.has_point3D()]
    for i in seen[keep:]:
        if rec.image(image).points2D[i].has_point3D():
            rec.delete_observation(image, i)


def test_a_photograph_on_too_few_points_is_taken_out_and_a_well_held_one_stays(whole):
    import pycolmap

    rec = pycolmap.Reconstruction(whole / "sparse" / "0")
    _strip(rec, "000000.jpg", sfm.GUARD_MIN_POINTS - 1)
    refused = sfm._guard(rec, sfm._registered(rec))
    assert list(refused) == ["000000.jpg"]
    assert 0 < refused["000000.jpg"][0] < sfm.GUARD_MIN_POINTS
    assert rec.num_reg_images() == 7 and "000000.jpg" not in sfm._registered(rec)


def test_a_photograph_that_fits_badly_is_taken_out(whole):
    import pycolmap

    rec = pycolmap.Reconstruction(whole / "sparse" / "0")
    image = next(i for i in rec.reg_image_ids() if rec.image(i).name == "000003.jpg")
    frame = rec.frame(rec.image(image).frame_id)
    pose = frame.rig_from_world
    frame.rig_from_world = pycolmap.Rigid3d(pose.rotation, pose.translation + np.array([0.3, 0, 0]))
    refused = sfm._guard(rec, sfm._registered(rec))
    assert list(refused) == ["000003.jpg"]
    assert refused["000003.jpg"][1] > 1.5


def test_the_guard_looks_only_at_the_photographs_named(whole):
    import pycolmap

    rec = pycolmap.Reconstruction(whole / "sparse" / "0")
    _strip(rec, "000000.jpg", 3)
    assert sfm._guard(rec, sfm._registered(rec) - {"000000.jpg"}) == {}
    assert rec.num_reg_images() == 8


def test_a_photograph_of_the_first_round_on_too_few_points_is_left_out_with_its_numbers(
    whole, tmp_path, monkeypatch
):
    import pycolmap

    mapped = pycolmap.Reconstruction(whole / "sparse" / "0")
    _strip(mapped, "000000.jpg", 3)
    monkeypatch.setattr(pycolmap, "incremental_mapping", lambda *a, **kw: {0: mapped})
    images = sorted((whole / "images").iterdir())
    stats = sfm.build_from_images(images, tmp_path / "model", features=2000)
    assert stats["registered"] == 7 and stats["guarded"] == 1
    (left,) = stats["unplaced"]
    assert (left["name"], left["why"], left["points"]) == (
        "000000.jpg", "not positioned reliably", 3,
    )  # fmt: skip
    assert left["own_error_px"] > 0
    assert stats["models"][0]["images"] == 7 and len(stats["models"]) == 1
    written = pycolmap.Reconstruction(tmp_path / "model" / "undistorted" / "sparse")
    assert written.num_reg_images() == 7


def _shots_and_loose(tmp_path):
    shots, loose = [], []
    for i, az in enumerate(range(0, 80, 10)):
        centre = sc.arc_centre(az)
        image = sc.write_jpeg(tmp_path / f"in{i}.jpg", sc.render(centre))
        if i in (2, 5):
            loose.append((f"{i:06d}.jpg", image, None))
            continue
        rot, trans = sc.look_at(centre)
        k = (sc.FOCAL, sc.FOCAL, sc.W / 2, sc.H / 2)
        shots.append(sfm.Shot(f"{i:06d}.jpg", image, k, rot, trans))
    return shots, loose


def test_with_phone_poses_only_the_photographs_placed_by_the_images_are_guarded(
    tmp_path, monkeypatch
):
    import pycolmap

    real = pycolmap.incremental_mapping

    def weak(*a, **kw):
        models = real(*a, **kw)
        for rec in models.values():
            _strip(rec, "000000.jpg", 3)  # posed: the device places it
            _strip(rec, "000002.jpg", 3)  # loose
        return models

    monkeypatch.setattr(pycolmap, "incremental_mapping", weak)
    shots, loose = _shots_and_loose(tmp_path)
    stats = sfm.build(shots, tmp_path / "model", features=2000, partners=7, loose=loose)
    assert (stats["images"], stats["guarded"], stats["without_poses_placed"]) == (7, 1, 1)
    (left,) = stats["unplaced"]
    assert (left["name"], left["why"], left["points"]) == (
        "000002.jpg", "not positioned reliably", 3,
    )  # fmt: skip


def test_a_capture_of_phone_poses_alone_is_never_guarded(tmp_path, monkeypatch):
    def fail(*a):
        raise AssertionError("the guard ran on photographs the device placed")

    monkeypatch.setattr(sfm, "_guard", fail)
    shots, _ = _shots_and_loose(tmp_path)
    assert sfm.build(shots, tmp_path / "model", features=2000, partners=6)["images"] == 6


def test_a_thorough_search_pools_over_sizes_and_runs_on_the_processor():
    import pycolmap

    from recon.preview import compute

    gpu = compute.Compute(threads=2, gpu=True)
    plain, thorough = (sfm._extraction(100, 2, None, s) for s in ("standard", "thorough"))
    assert not plain.sift.domain_size_pooling and thorough.sift.domain_size_pooling
    assert sfm._extract_on(plain, gpu, "standard") == pycolmap.Device.cuda and plain.use_gpu
    assert sfm._extract_on(thorough, gpu, "thorough") == pycolmap.Device.cpu
    assert not thorough.use_gpu


def test_a_refused_photograph_is_said_to_be_not_positioned_reliably():
    found = sfm.placement(["a", "b"], {"a"}, [], {"b": 500}, {"b": {"a": 200}}, {"b": (4, 0.8)})
    assert found == [
        {"name": "b", "why": "not positioned reliably", "best_inliers": 200,
         "points": 4, "own_error_px": 0.8}
    ]  # fmt: skip


def test_posed_photographs_are_extracted_in_one_call_and_keep_their_own_cameras(
    tmp_path, monkeypatch
):
    """One call per photograph left every extraction thread but one idle."""
    import pycolmap

    calls = []
    real = pycolmap.extract_features
    monkeypatch.setattr(
        pycolmap,
        "extract_features",
        lambda *a, **kw: calls.append(kw["extraction_options"].num_threads) or real(*a, **kw),
    )
    shots, _ = _shots_and_loose(tmp_path)
    for i, s in enumerate(shots):
        s.k = (sc.FOCAL + i, sc.FOCAL + 2 * i, sc.W / 2 + i, sc.H / 2 - i)
    sfm.build(shots, tmp_path / "model", features=2000, partners=6, extract_threads=4)
    assert calls == [4]
    db = pycolmap.Database.open(tmp_path / "model" / "database.db")
    cameras = {c.camera_id: c for c in db.read_all_cameras()}
    found = {i.name: cameras[i.camera_id] for i in db.read_all_images()}
    db.close()
    for s in shots:
        assert list(found[s.name].params) == pytest.approx(list(s.k)), s.name
        assert found[s.name].has_prior_focal_length
    assert len({c.camera_id for c in found.values()}) == len(shots)


def test_the_frame_does_not_depend_on_the_order_the_database_numbers_the_photographs(
    tmp_path, monkeypatch
):
    """Threads finish in any order, and the database numbers photographs as they finish."""
    import pycolmap

    real = pycolmap.extract_features

    def shuffled(*a, **kw):
        names = kw.pop("image_names")
        for name in [*names[1::2], *names[0::2]]:
            real(*a, image_names=[name], **kw)

    monkeypatch.setattr(pycolmap, "extract_features", shuffled)
    shots, _ = _shots_and_loose(tmp_path)
    stats = sfm.build(shots, tmp_path / "model", features=2000, partners=6)
    assert stats["frame_from"] == "camera centres"
    assert abs(stats["sim3_scale"] - 1) < 0.05
    rec = pycolmap.Reconstruction(tmp_path / "model" / "undistorted" / "sparse")
    found = {img.name: img for img in rec.images.values()}
    for s in shots:
        given = -s.rotation.T @ s.translation
        assert np.linalg.norm(found[s.name].projection_center() - given) < 0.05
        assert np.allclose(found[s.name].cam_from_world().rotation.matrix(), s.rotation, atol=0.05)


def test_the_stage_brings_home_the_rough_surface_of_its_own_solve(tmp_path):
    from recon import rough
    from recon.stages import STAGES

    preview = tmp_path / "preview"
    preview.write_text(json.dumps({"working": {"depth": False}}))
    inputs = {"preview": preview}
    for i, az in enumerate(range(0, 100, 10)):
        image = sc.write_jpeg(tmp_path / f"in{i}.jpg", sc.render(sc.arc_centre(az)))
        inputs[f"image/run-1/{i + 1:06d}.jpg"] = image
    (tmp_path / "out").mkdir()
    out = STAGES["sfm/colmap"].fn(inputs, {"features": 2000}, tmp_path / "out")

    assert STAGES["sfm/colmap"].output_problems(set(out)) is None
    surface = rough.read(out["rough_ply"])
    cameras = json.loads(out["sfm_cameras"].read_text())["cameras"]
    assert surface.photo.max() < len(cameras) and surface.views.min() >= 2
    said = json.loads(out["sfm_stats"].read_text())["rough"]
    assert said["triangles"] == len(surface.triangles)


def test_a_rough_surface_that_cannot_be_made_does_not_fail_the_solve(tmp_path, monkeypatch):
    from recon import rough
    from recon.stages import STAGES

    monkeypatch.setattr(rough, "make", lambda *_: None)
    preview = tmp_path / "preview"
    preview.write_text(json.dumps({"working": {"depth": False}}))
    inputs = {"preview": preview}
    for i, az in enumerate(range(0, 50, 10)):
        image = sc.write_jpeg(tmp_path / f"in{i}.jpg", sc.render(sc.arc_centre(az)))
        inputs[f"image/run-1/{i + 1:06d}.jpg"] = image
    (tmp_path / "out").mkdir()
    out = STAGES["sfm/colmap"].fn(inputs, {"features": 2000}, tmp_path / "out")

    assert set(out) == {"sfm_tar", "sfm_stats", "sfm_cameras"}
    assert "rough" not in json.loads(out["sfm_stats"].read_text())
