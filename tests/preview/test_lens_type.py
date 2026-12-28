"""A fisheye is verified with its lens data whatever is known of its focal length, and no focal
length alone makes a lens a fisheye."""

from types import SimpleNamespace

import numpy as np
import pycolmap
import pytest
from PIL import ExifTags, Image

from recon import sfm
from recon.stages import camera_meta, datasheet

_TAG = ExifTags.Base
CONFIG = pycolmap.TwoViewGeometryConfiguration
POINTS = 400


def _two_views(camera: pycolmap.Camera) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """The same generated points seen by `camera` from two places, matched exactly."""
    rng = np.random.default_rng(0)
    seen = rng.uniform([-3, -2, 3], [3, 2, 8], (POINTS, 3))
    pose = pycolmap.Rigid3d(
        pycolmap.Rotation3d(np.array([0, 0.05, 0, 0.99875])), np.array([-0.8, 0.05, 0.1])
    )
    first = np.array([camera.img_from_cam(x) for x in seen])
    second = np.array([camera.img_from_cam(pose * x) for x in seen])
    return first, second, np.c_[np.arange(POINTS), np.arange(POINTS)].astype(np.uint32)


def test_colmap_cannot_verify_a_fisheye_without_its_lens_data():
    """The behaviour the fix rests on: should COLMAP change it, this says so."""
    camera = pycolmap.Camera.create_from_model_name(1, "OPENCV_FISHEYE", 1000.0, 2000, 1500)
    first, second, matches = _two_views(camera)

    without = pycolmap.estimate_two_view_geometry(camera, first, camera, second, matches)
    with_it = pycolmap.estimate_calibrated_two_view_geometry(camera, first, camera, second, matches)

    assert len(without.inlier_matches) == 0
    assert len(with_it.inlier_matches) > 0.9 * POINTS


def _photograph(path, make, model, f35=None, lens=None):
    exif = Image.Exif()
    exif[_TAG.Make], exif[_TAG.Model] = make, model
    detail = {_TAG.FocalLengthIn35mmFilm: f35} if f35 else {}
    if lens:
        detail[_TAG.LensModel] = lens
    if detail:
        exif[ExifTags.IFD.Exif] = detail
    noise = np.random.default_rng(1).integers(0, 255, (1500, 2000), np.uint8)
    Image.fromarray(noise).save(path, exif=exif)
    return path


def _verified(tmp_path, make, model, port, camera_model=None) -> tuple[pycolmap.Camera, int]:
    """Two photographs through the camera set-up of a pass, their matches replaced by exact
    ones, verified as a pass verifies them."""
    images = [_photograph(tmp_path / f"in{i}.jpg", make, model, f35=16) for i in range(2)]
    folder, db_path = tmp_path / "images", tmp_path / "database.db"
    groups = sfm._camera_groups(images, folder)
    sfm._extract_groups(
        db_path, folder, groups, sfm._extraction(200, 2, 500), pycolmap.Device.cpu,
        camera_model, port, False,
    )  # fmt: skip
    db = pycolmap.Database.open(db_path)
    (camera,) = db.read_all_cameras()
    first, second, matches = _two_views(camera)
    ids = sorted(i.image_id for i in db.read_all_images())
    db.clear_keypoints()
    for image_id, points in zip(ids, (first, second), strict=True):
        db.write_keypoints(image_id, points.astype(np.float32))
    db.write_matches(*ids, matches)
    db.close()
    (tmp_path / "pairs.txt").write_text("000000.jpg 000001.jpg\n")
    pycolmap.verify_matches(db_path, tmp_path / "pairs.txt", sfm._verification())
    db = pycolmap.Database.open(db_path)
    found = db.read_two_view_geometry(*ids)
    db.close()
    return camera, len(found.inlier_matches)


@pytest.mark.parametrize("port", ["unknown", "flat", "dome", None])
def test_a_fisheye_behind_any_port_verifies_its_pairs(tmp_path, port):
    camera, inliers = _verified(tmp_path, "GoPro", "HERO13 Black", port)

    assert camera.model.name == "OPENCV_FISHEYE" and camera.has_prior_focal_length
    assert inliers > 0.9 * POINTS


@pytest.mark.parametrize("model", ["RADIAL_FISHEYE", "THIN_PRISM_FISHEYE"])
def test_so_does_any_fisheye_model_a_job_names(tmp_path, model):
    camera, inliers = _verified(tmp_path, "SONY", "ILCE-7M4", "unknown", camera_model=model)

    assert camera.has_prior_focal_length and inliers > 0.9 * POINTS


def test_a_normal_lens_behind_an_unknown_port_stays_unsure(tmp_path):
    """Its pairs verify without the lens data, so COLMAP is still told the focal length is not
    the camera's."""
    camera, inliers = _verified(tmp_path, "SONY", "ILCE-7M4", "unknown")

    assert camera.model.name == "OPENCV" and not camera.has_prior_focal_length
    assert inliers > 0.9 * POINTS


@pytest.mark.parametrize(
    ("meta", "rule"),
    [
        ({"make": "SONY", "model": "ILCE-7M4", "f35": 12}, None),
        ({"f35": 8}, None),
        ({"make": "Canon", "lens": "EF8-15mm f/4L Fisheye USM", "f35": 15}, "lens name"),
        ({"make": "GoPro", "model": "HERO10 Black", "f35": 15}, "camera maker"),
    ],
)
def test_the_rule_that_makes_a_lens_a_fisheye(meta, rule):
    assert camera_meta.fisheye_rule(meta) == rule
    assert camera_meta.is_fisheye(meta) is (rule is not None)


@pytest.mark.parametrize(
    ("make", "model", "named", "chosen_by"),
    [
        ("GoPro", "HERO10 Black", None, "camera maker"),
        ("GoPro", "HERO10 Black", "OPENCV", "camera model setting"),
        ("SONY", "ILCE-7M4", None, None),
    ],
)
def test_the_stats_say_which_rule_chose_the_model(tmp_path, make, model, named, chosen_by):
    images = [_photograph(tmp_path / "in.jpg", make, model, f35=15)]
    groups = sfm._camera_groups(images, tmp_path / "images")
    sfm._extract_groups(
        tmp_path / "database.db", tmp_path / "images", groups, sfm._extraction(200, 2, 500),
        pycolmap.Device.cpu, named, None, False,
    )  # fmt: skip
    camera = pycolmap.Camera.create_from_model_name(1, named or "OPENCV", 800.0, 2000, 1500)
    image = SimpleNamespace(camera_id=1, name="000000.jpg")
    rec = SimpleNamespace(cameras={1: camera}, images={1: image})

    (said,) = sfm._cameras_of(rec, groups)

    assert said.get("chosen_by") == chosen_by


def test_a_failure_of_a_camera_taken_for_a_fisheye_says_so(tmp_path, monkeypatch):
    monkeypatch.setattr(pycolmap, "match_exhaustive", lambda *a, **k: None)
    monkeypatch.setattr(pycolmap, "incremental_mapping", lambda *a, **k: {})
    images = [_photograph(tmp_path / f"in{i}.jpg", "GoPro", "HERO10 Black") for i in range(3)]

    with pytest.raises(ValueError, match="no model") as raised:
        sfm.build_from_images(images, tmp_path / "model", features=200, port="unknown")

    said = str(raised.value)
    assert "Treated as a fisheye because the camera is a GoPro HERO10 Black" in said
    assert "no setting in the Studio" in said and len(said) <= 440


def test_the_datasheet_says_a_fisheye_is_the_makers_name(tmp_path):
    cameras = [{"model": "OPENCV_FISHEYE", "camera": "GoPro HERO10 Black",
                "chosen_by": "camera maker"}]  # fmt: skip

    (line,) = datasheet._lens_limits({"cameras": cameras}, {}, False)

    assert "because the camera is a GoPro HERO10 Black" in line and "straightened" in line
    assert "no setting in the Studio changes it yet" in line
    assert datasheet._lens_limits({"cameras": [{"model": "OPENCV"}]}, {}, False) == []


def test_a_cropped_iphone_picture_reads_its_focal_length_against_the_whole_frame():
    """Kitchen2: 2268 x 4032 from an iPhone 15 Pro, 24 mm stated; solved 2,845 px at that size."""
    meta = {"make": "Apple", "model": "iPhone 15 Pro", "f35": 24}
    whole = camera_meta.focal_pixels(meta, (4032, 3024))
    assert camera_meta.focal_pixels(meta, (2268, 4032)) == pytest.approx(whole)
    assert whole == pytest.approx(2795.5, abs=1)
    # A maker not measured keeps the picture's own diagonal.
    other = camera_meta.focal_pixels(meta | {"make": "Nikon"}, (4032, 2268))
    assert other == pytest.approx(24 / 43.2666 * 4626.1, abs=1)
