"""Which photographs share a camera, and which model COLMAP fits to it."""

import numpy as np
import pycolmap
import pytest
import synthetic_scene as sc
from PIL import ExifTags, Image

from recon import sfm

_TAG = ExifTags.Base


def write(path, make=None, model=None, lens=None, f35=None, size=(320, 240), seed=0):
    rng = np.random.default_rng(seed)
    pixels = np.kron(rng.integers(0, 255, (24, 32, 3), np.uint8), np.ones((10, 10, 1), np.uint8))
    exif = Image.Exif()
    if make:
        exif[_TAG.Make] = make
    if model:
        exif[_TAG.Model] = model
    detail = {}
    if lens:
        detail[_TAG.LensModel] = lens
    if f35:
        detail[_TAG.FocalLengthIn35mmFilm] = f35
    if detail:
        exif[ExifTags.IFD.Exif] = detail
    Image.fromarray(pixels.astype(np.uint8)).resize(size).save(path, "JPEG", exif=exif)
    return path


def cameras(tmp_path, monkeypatch, images, **kw):
    """The cameras COLMAP is given, read back before any mapping."""
    monkeypatch.setattr(pycolmap, "match_exhaustive", lambda *a, **k: None)
    monkeypatch.setattr(pycolmap, "match_sequential", lambda *a, **k: None)
    monkeypatch.setattr(pycolmap, "incremental_mapping", lambda *a, **k: {})
    with pytest.raises(ValueError, match="no model"):
        sfm.build_from_images(images, tmp_path / "model", features=100, **kw)
    db = pycolmap.Database.open(tmp_path / "model" / "database.db")
    cams = {c.camera_id: c for c in db.read_all_cameras()}
    used: dict[int, list[str]] = {}
    for img in db.read_all_images():
        used.setdefault(img.camera_id, []).append(img.name)
    db.close()
    return sorted(
        ((cams[i].model.name, sorted(names), cams[i]) for i, names in used.items()),
        key=lambda c: c[1],
    )


def test_two_bodies_of_one_size_get_their_own_intrinsics(tmp_path, monkeypatch):
    images = [
        write(tmp_path / f"{i}.jpg", "NIKON", "D850" if i % 2 else "D750", f35=28, seed=i)
        for i in range(4)
    ]
    got = cameras(tmp_path, monkeypatch, images)
    assert [len(names) for _, names, _ in got] == [2, 2]


def test_two_focal_lengths_of_one_body_get_their_own_intrinsics(tmp_path, monkeypatch):
    images = [
        write(tmp_path / f"{i}.jpg", "NIKON", "D850", f35=24 if i < 2 else 70, seed=i)
        for i in range(4)
    ]
    got = cameras(tmp_path, monkeypatch, images)
    assert [len(names) for _, names, _ in got] == [2, 2]
    focal = [cam.params[0] for _, _, cam in got]
    # 24 and 70 mm on a 35 mm frame, in pixels of a 320 x 240 photograph.
    assert focal == pytest.approx([24 / 43.267 * 400, 70 / 43.267 * 400], rel=0.01)
    assert all(cam.has_prior_focal_length for _, _, cam in got)


@pytest.mark.parametrize(
    ("exif", "model"),
    [
        ({"make": "GoPro", "model": "HERO12 Black"}, "OPENCV_FISHEYE"),
        ({"make": "DJI", "model": "Osmo Action 4"}, "OPENCV_FISHEYE"),
        ({"make": "Arashi Vision", "model": "Insta360 X3"}, "OPENCV_FISHEYE"),
        ({"make": "SONY", "model": "ILCE-7M4", "f35": 12}, "OPENCV"),  # short, not a fisheye
        ({"make": "SONY", "model": "ILCE-7M4", "f35": 35}, "OPENCV"),
        ({"make": "DJI", "model": "FC3582", "f35": 24}, "OPENCV"),
        ({}, "SIMPLE_RADIAL"),
    ],
)
def test_the_camera_model_follows_the_camera(tmp_path, monkeypatch, exif, model):
    images = [write(tmp_path / f"{i}.jpg", seed=i, **exif) for i in range(3)]
    (got,) = cameras(tmp_path, monkeypatch, images)
    assert got[0] == model


def test_a_large_set_of_an_unknown_camera_gets_tangential_terms(tmp_path, monkeypatch):
    images = [write(tmp_path / f"{i:02d}.jpg", seed=i) for i in range(30)]
    (got,) = cameras(tmp_path, monkeypatch, images)
    assert got[0] == "OPENCV"


def test_the_camera_model_can_be_named(tmp_path, monkeypatch):
    images = [write(tmp_path / f"{i}.jpg", "GoPro", "HERO12", seed=i) for i in range(3)]
    (got,) = cameras(tmp_path, monkeypatch, images, camera_model="RADIAL")
    assert got[0] == "RADIAL"


def test_capture_order_survives_the_grouping(tmp_path, monkeypatch):
    """Sequential matching pairs neighbours by name, so a zoom must not reorder the set."""
    images = [
        write(tmp_path / f"{i}.jpg", "NIKON", "D850", f35=24 if i % 2 else 70, seed=i)
        for i in range(4)
    ]
    got = cameras(tmp_path, monkeypatch, images)
    assert [names for _, names, _ in got] == [
        ["000000.jpg", "000002.jpg"],
        ["000001.jpg", "000003.jpg"],
    ]


def test_a_photo_only_model_keeps_the_look_under_the_same_names(tmp_path):
    images, looks = [], []
    for i, az in enumerate(range(0, 80, 10)):
        image = sc.write_jpeg(tmp_path / f"in{i}.jpg", sc.render(sc.arc_centre(az)))
        images.append(image)
        green = tmp_path / f"look{i}.jpg"
        with Image.open(image) as im:
            Image.fromarray(np.asarray(im.convert("RGB"))[..., [1, 0, 2]]).save(green, "JPEG")
        looks.append(green if i else None)  # one photograph without a look
    got = sfm.build_from_images(images, tmp_path / "model", features=2000, looks=looks)
    und = tmp_path / "model" / "undistorted"
    names = sorted(p.name for p in (und / "images").iterdir())
    assert names == sorted(p.name for p in (und / "images_look").iterdir())
    for name in names:
        with Image.open(und / "images" / name) as a, Image.open(und / "images_look" / name) as b:
            assert a.size == b.size
            expected = np.asarray(a.convert("RGB"), int)
            if name != "000000.jpg":
                expected = expected[..., [1, 0, 2]]
            assert np.abs(expected - np.asarray(b.convert("RGB"), int)).mean() < 6
    assert got["look_images"] == len(images) - 1
    assert got["upright"]["determined"] and got["cameras"][0]["images"] == got["images"]
