"""The principal point is found where the photographs tell it, and what reads the cameras afterwards
takes it where it is (ADR-0041). Made-up models with a known centre (sfm_synthetic)."""

import json
import shutil

import cv2
import numpy as np
import pycolmap
import pytest
import sfm_synthetic as sy
import synthetic_scene as sc

from recon import next_pass, rough, sfm, sfm_checks
from recon.coach import findings
from recon.ruler import photo
from recon.ruler.load import Camera
from recon.service import pass_cameras

# Pixels off the middle of a 1600 x 1200 photograph: about 1% of its long side.
OFF = (16.0, -11.0)


def _refine(rec, tmp_path, focal="determined", port=None):
    return sfm_checks.refine_centres(rec, focal, port, tmp_path / "centre_test", 2)


def _lens(rec, camera_id=1) -> np.ndarray:
    return np.array(rec.cameras[camera_id].params)


def _off(rec, camera_id=1) -> np.ndarray:
    camera = rec.cameras[camera_id]
    return np.array([camera.principal_point_x, camera.principal_point_y]) - (800, 600)


def test_a_centre_the_photographs_tell_is_found(tmp_path):
    poses, points = sy.orbit(24)
    rec = sy.model([(poses, points)], [OFF])
    assert np.all(_off(rec) == 0)
    found, said = _refine(rec, tmp_path)
    assert said[1]["refined"]
    assert said[1]["std"] <= sfm_checks.CENTRE_MAX_STD
    np.testing.assert_allclose(_off(found), OFF, atol=2.0)
    assert sy.position_error(found, poses) < 0.5 * sy.position_error(rec, poses)
    assert not (tmp_path / "centre_test").exists() and not (tmp_path / "centre_free").exists()


def test_a_centre_in_the_middle_stays_there(tmp_path):
    poses, points = sy.orbit(24)
    rec = sy.model([(poses, points)], [(0.0, 0.0)])
    found, _ = _refine(rec, tmp_path)
    np.testing.assert_allclose(_off(found), 0.0, atol=2.0)
    assert sy.position_error(found, poses) < 1.2 * sy.position_error(rec, poses)


def _unchanged(rec, found, camera_id=1):
    np.testing.assert_array_equal(_lens(found, camera_id), _lens(rec, camera_id))


def test_a_flight_straight_down_over_flat_ground_tells_nothing(tmp_path):
    rec = sy.model([sy.nadir(16)], [OFF])
    found, said = _refine(rec, tmp_path)
    assert found is rec and said[1]["why"] == "not told" and not said[1]["refined"]


def test_few_photographs_are_not_asked(tmp_path):
    rec = sy.model([sy.orbit(sfm_checks.CENTRE_MIN_PHOTOS - 1)], [OFF])
    found, said = _refine(rec, tmp_path)
    assert found is rec and said[1] == {"refined": False, "why": "few photographs"}


@pytest.mark.parametrize(
    "focal,port,why",
    [
        ("undetermined", None, "focal length not determined"),
        ("from-prior", None, "focal length not determined"),
        ("determined", "dome", "behind a housing's port"),
    ],
)
def test_a_centre_is_held_behind_a_port_and_without_a_focal_length(tmp_path, focal, port, why):
    rec = sy.model([sy.orbit(24)], [OFF])
    found, said = _refine(rec, tmp_path, focal, port)
    assert found is rec and said[1] == {"refined": False, "why": why}


def test_a_fisheye_is_held(tmp_path):
    rec = sy.model([sy.orbit(24)], [OFF], "OPENCV_FISHEYE")
    found, said = _refine(rec, tmp_path)
    assert found is rec and said[1] == {"refined": False, "why": "fisheye"}


def test_a_centre_that_moves_too_far_is_held(tmp_path, monkeypatch):
    monkeypatch.setattr(sfm_checks, "CENTRE_MAX_SHIFT", 0.005)
    rec = sy.model([sy.orbit(24)], [OFF])
    found, said = _refine(rec, tmp_path)
    assert found is rec and said[1]["why"] == "moved too far" and said[1]["shift"] > 0.005


def _two_cameras(second: int, off):
    """A camera of 24 photographs and one of `second`, their true centres `OFF` and `off`."""
    poses, points = sy.orbit(24)
    other = sy.orbit(24, seed=5)[0][:: 24 // second]
    return sy.model([(poses, points), (other, points)], [OFF, off])


def test_each_camera_is_judged_alone(tmp_path, monkeypatch):
    """A second camera whose centre moves too far keeps its lens whole: the other's is found."""
    monkeypatch.setattr(sfm_checks, "CENTRE_MAX_SHIFT", 0.016)
    monkeypatch.setattr(sfm_checks, "CENTRE_MAX_STD", 0.01)
    rec = _two_cameras(24, (30.0, -20.0))
    found, said = _refine(rec, tmp_path)
    assert said[1]["refined"] and said[2]["why"] == "moved too far"
    _unchanged(rec, found, 2)
    assert np.linalg.norm(_off(found, 1)) > 10


@pytest.mark.parametrize("second", [1, 4])
def test_the_count_of_photographs_is_the_models_not_the_cameras(tmp_path, second):
    """A camera of few photographs in a larger model is judged by what its covariance says."""
    rec = _two_cameras(second, OFF)
    found, said = _refine(rec, tmp_path)
    assert said[1]["refined"]
    np.testing.assert_allclose(_off(found, 1), OFF, atol=3.0)
    if said[2]["refined"]:
        np.testing.assert_allclose(_off(found, 2), OFF, atol=6.0)
    else:
        assert said[2]["why"] in ("not told", "moved too far")
        _unchanged(rec, found, 2)


def test_the_stats_say_what_became_of_each_centre():
    rec = sy.model([sy.orbit(8)], [OFF])
    groups = [{"names": [i.name for i in rec.images.values()], "meta": {}}]
    centres = {1: {"refined": False, "why": "fisheye"}}
    (said,) = sfm._cameras_of(rec, groups, centres)
    assert (said["width"], said["height"], said["centre"]) == (1600, 1200, centres[1])


# what reads the cameras

# Far enough from the middle that a consumer that takes the middle is wrong by a lot.
FAR = (240.0, -150.0)


@pytest.fixture(scope="module")
def far_off():
    """An exact model whose principal point is well off the middle."""
    return sy.model([sy.orbit(8)], [FAR], adjust=False)


def _seen(rec, image_id, point) -> np.ndarray:
    image = rec.image(image_id)
    return rec.cameras[image.camera_id].img_from_cam(image.cam_from_world() * point)


def _undistorted(rec, tmp_path):
    images = tmp_path / "images"
    images.mkdir()
    for image in rec.images.values():
        picture = np.zeros((sy.HEIGHT, sy.WIDTH, 3), np.uint8)
        cv2.circle(picture, np.round(_seen(rec, image.image_id, np.zeros(3))).astype(int), 6,
                   (255, 255, 255), -1)  # fmt: skip
        cv2.imwrite(str(images / image.name), picture)
    sparse = tmp_path / "sparse"
    sparse.mkdir()
    rec.write(sparse)
    pycolmap.undistort_images(
        tmp_path / "out", sparse, images, undistort_options=sfm.undistortion(sy.WIDTH)
    )
    return tmp_path / "out"


def test_the_undistorted_photographs_and_cameras_agree(far_off, tmp_path):
    """A dot drawn where the lens puts the model's zero is where the undistorted camera, which
    the dense mesh, the texture and the splat read, sees the zero."""
    out = _undistorted(far_off, tmp_path)
    flat = pycolmap.Reconstruction(out / "sparse")
    (camera,) = flat.cameras.values()
    assert abs(camera.principal_point_x - camera.width / 2) > 100
    for image in flat.images.values():
        picture = cv2.imread(str(out / "images" / image.name), cv2.IMREAD_GRAYSCALE)
        rows, columns = np.nonzero(picture > 127)
        dot = np.array([columns.mean() + 0.5, rows.mean() + 0.5])
        np.testing.assert_allclose(dot, _seen(flat, image.image_id, np.zeros(3)), atol=1.5)


def test_every_reader_of_the_cameras_projects_with_the_centre(far_off, tmp_path):
    out = _undistorted(far_off, tmp_path)
    flat = pycolmap.Reconstruction(out / "sparse")
    cameras, points = sfm.model_cameras(out / "sparse", 10)
    document = {
        "cameras": [c | {"run_id": "r", "photo_id": c["name"]} for c in cameras],
        "points": points,
    }
    sent = pass_cameras.parse(json.dumps(document).encode())["cameras"]
    ids = {i.name: i.image_id for i in flat.images.values()}
    point = np.array([0.2, -0.1, 0.15])
    for camera in sent:
        true = _seen(flat, ids[camera["photo_id"]], point)
        share = true / (camera["width"], camera["height"])
        u, v, _ = next_pass._project(camera, list(point))
        np.testing.assert_allclose((u, v), share, atol=1e-6)
        assert rough._inside(camera, point) is not None
        numbers = ("fx", "fy", "cx", "cy", "width", "height")
        ruler = Camera(
            "r", "p", np.array(camera["rotation"]), np.array(camera["position"]),
            *(camera[k] for k in numbers),
        )  # fmt: skip
        ray = ruler.rays()[int(true[1]), int(true[0])]
        world = ruler.rotation @ ray
        toward = point - ruler.position
        cos = world @ toward / np.linalg.norm(world) / np.linalg.norm(toward)
        assert np.degrees(np.arccos(min(cos, 1))) < 0.1


def test_the_ruler_takes_a_lens_at_its_size_not_at_twice_its_centre(far_off):
    camera = far_off.cameras[1]
    entry = {"model": camera.model.name, "params": list(camera.params)}
    (lens,) = photo.lenses({"sfm": {"cameras": [entry | {"width": 1600, "height": 1200}]}})
    assert (lens.width, lens.height) == (1600, 1200)
    centred = list(camera.params)
    centred[2:4] = 800, 600
    (old,) = photo.lenses({"sfm": {"cameras": [entry | {"params": centred}]}})
    assert (old.width, old.height) == (1600, 1200)


def test_the_coach_takes_a_cameras_size_as_recorded():
    camera = {"model": "OPENCV", "params": [1300, 1300, 1040, 450, 0, 0, 0, 0]}
    assert findings._pixel_size(camera | {"width": 1600, "height": 1200}) == (1200, 1600)


@pytest.fixture(scope="module")
def photographs(tmp_path_factory):
    folder = tmp_path_factory.mktemp("centre-photographs")
    return [
        sc.write_jpeg(folder / f"in{i}.jpg", sc.render(sc.arc_centre(az)))
        for i, az in enumerate(range(0, 100, 10))
    ]


def test_the_products_are_made_from_the_refined_cameras(photographs, tmp_path, monkeypatch):
    """The adjustment comes before the vertical and undistortion: a centre it moves is in the
    written model, in the dense stages' cameras and in the stats."""
    moved = {}

    def refine(rec, focal_state, port, work, threads, upgrade):
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir(parents=True)
        rec.write(work)
        copy = pycolmap.Reconstruction(work)
        for camera_id, camera in copy.cameras.items():
            camera.principal_point_x += 40
            moved[camera_id] = camera.principal_point_x
        return copy, {c: {"refined": True} for c in copy.cameras}

    monkeypatch.setattr(sfm_checks, "refine_centres", refine)
    stats = sfm.build_from_images(photographs, tmp_path / "model", features=2000)
    sparse = pycolmap.Reconstruction(tmp_path / "model" / "sparse" / "0")
    assert {c: camera.principal_point_x for c, camera in sparse.cameras.items()} == moved
    dense = pycolmap.Reconstruction(tmp_path / "model" / "undistorted" / "sparse")
    for camera in dense.cameras.values():
        assert camera.principal_point_x - camera.width / 2 > 20
    assert all(c["centre"] == {"refined": True} for c in stats["cameras"])
    assert stats["focal"]["pixels"] == pytest.approx(stats["cameras"][0]["params"][0], abs=0.1)
