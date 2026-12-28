"""Which photographs share a camera, and which model COLMAP fits to it."""

import json
from types import SimpleNamespace

import numpy as np
import pycolmap
import pytest
import synthetic_scene as sc
from PIL import ExifTags, Image

from recon import sfm
from recon.stages import camera_meta

_TAG = ExifTags.Base


def write(path, make=None, model=None, lens=None, f35=None, size=(320, 240), seed=0, serial=None):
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
    if serial:
        detail[_TAG.BodySerialNumber] = serial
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


SERIALS = ("C3501324500001", "C3501324500002")
HERO = ("GoPro", "HERO13 Black")


def bodies(tmp_path, serials):
    return [
        write(tmp_path / f"{i}.jpg", *HERO, seed=i, serial=serial)
        for i, serial in enumerate(serials)
    ]


def test_two_bodies_of_one_model_get_their_own_intrinsics(tmp_path, monkeypatch):
    """Two cameras on a bar, each in its own housing: two lenses, whatever their names say."""
    got = cameras(tmp_path, monkeypatch, bodies(tmp_path, SERIALS * 4))
    assert [names for _, names, _ in got] == [
        [f"{i:06d}.jpg" for i in range(0, 8, 2)],
        [f"{i:06d}.jpg" for i in range(1, 8, 2)],
    ]


@pytest.mark.parametrize(
    "serials",
    [[SERIALS[0]] * 4, [SERIALS[0], None, SERIALS[0], None], [None, SERIALS[0], None, None]],
    ids=["all say it", "some lost it", "one says it"],
)
def test_one_body_is_one_camera_whether_every_file_says_its_serial(tmp_path, monkeypatch, serials):
    (got,) = cameras(tmp_path, monkeypatch, bodies(tmp_path, serials))
    assert got[1] == [f"{i:06d}.jpg" for i in range(4)]


def test_a_file_that_names_no_body_of_two_is_given_to_neither(tmp_path, monkeypatch):
    got = cameras(tmp_path, monkeypatch, bodies(tmp_path, [*SERIALS, None]))
    assert [len(names) for _, names, _ in got] == [1, 1, 1]


def test_the_serial_number_is_in_no_working_copy_and_no_stats(tmp_path):
    images = bodies(tmp_path, SERIALS * 2)
    groups = sfm._camera_groups(images, tmp_path / "images")
    camera = pycolmap.Camera.create_from_model_name(1, "OPENCV_FISHEYE", 160.0, 320, 240)
    rec = SimpleNamespace(
        cameras={1: camera, 2: camera},
        images={
            i: SimpleNamespace(camera_id=1 + i % 2, name=f"{i:06d}.jpg") for i in range(len(images))
        },
    )
    said = sfm._cameras_of(rec, groups)
    assert [c["body"] for c in said] == ["1 of 2", "2 of 2"]
    hidden = [camera_meta.read(path)["body"] for path in images[:2]]
    assert hidden[0] != hidden[1]
    assert not any(word in json.dumps(said) for word in (*SERIALS, *hidden))
    copies = sorted((tmp_path / "images").iterdir())
    assert not any(s.encode() in path.read_bytes() for path in copies for s in SERIALS)
    assert camera_meta.read(copies[0])["body"] == hidden[0]


def test_one_camera_is_not_numbered(tmp_path):
    groups = sfm._camera_groups(bodies(tmp_path, [SERIALS[0]] * 2), tmp_path / "images")
    camera = pycolmap.Camera.create_from_model_name(1, "OPENCV_FISHEYE", 160.0, 320, 240)
    rec = SimpleNamespace(
        cameras={1: camera}, images={1: SimpleNamespace(camera_id=1, name="000000.jpg")}
    )
    (said,) = sfm._cameras_of(rec, groups)
    assert "body" not in said


@pytest.mark.parametrize("serial", ["000000000", "   "])
def test_a_blank_serial_number_is_none(tmp_path, serial):
    assert "body" not in camera_meta.read(write(tmp_path / "a.jpg", *HERO, serial=serial))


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
