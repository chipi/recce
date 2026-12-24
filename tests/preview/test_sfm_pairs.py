"""recon.sfm_pairs: which photographs are matched, and what a set that does not join reports
(a kitchen island of 155 photographs registered 31 of them, sequential matching, 2026-12-24)."""

import numpy as np
import pycolmap
import pytest
import synthetic_scene as sc
from PIL import ExifTags

from recon import sfm, sfm_pairs
from recon.stages import camera_meta


@pytest.mark.parametrize(
    ("photos", "threads", "minutes", "expected"),
    [
        (149, 8, 30, "exhaustive"),
        (155, 4, 30, "exhaustive"),
        (155, 1, 1, "retrieval"),
        (400, 14, 30, "exhaustive"),
        (400, 2, 30, "retrieval"),
        (633, 64, 100_000, "retrieval"),  # past the pair cap whatever the budget
        (20_000, 512, 100_000, "retrieval"),
    ],
)
def test_matching_is_exhaustive_while_the_budget_holds_it(photos, threads, minutes, expected):
    assert sfm_pairs.strategy(photos, threads, 8000, minutes) == expected


def test_the_estimate_is_the_measured_time_per_pair():
    pairs = 149 * 148 // 2
    assert sfm_pairs.matching_seconds(pairs, 1, 8000) == pytest.approx(pairs * 0.15)
    assert sfm_pairs.matching_seconds(pairs, 14, 8000) == pytest.approx(pairs * 0.15 / 7.5)
    assert sfm_pairs.matching_seconds(pairs, 1, 4000) == pytest.approx(pairs * 0.075)


def test_the_order_is_the_capture_time_not_the_file_name():
    times = ["2026:12:24 22:40:00.5", None, "2026:12:24 22:39:00", "2026:12:24 22:40:00.05", None]
    assert sfm_pairs.capture_order(times) == [2, 3, 0, 1, 4]


def test_a_working_copy_keeps_the_capture_time(tmp_path):
    from PIL import Image

    exif = Image.Exif()
    exif[ExifTags.IFD.Exif] = {
        ExifTags.Base.DateTimeOriginal: "2026:12:24 22:39:03",
        ExifTags.Base.SubsecTimeOriginal: "856",
    }
    Image.new("RGB", (64, 48)).save(tmp_path / "a.jpg", exif=exif)
    meta = camera_meta.read(tmp_path / "a.jpg")
    assert meta["taken"] == "2026:12:24 22:39:03.856"
    Image.new("RGB", (32, 24)).save(tmp_path / "copy.jpg", exif=camera_meta.to_exif(meta))
    assert camera_meta.read(tmp_path / "copy.jpg")["taken"] == meta["taken"]


def test_sequential_pairs_are_colmaps():
    got = sfm_pairs.sequential_pairs(40, overlap=3)
    assert {(0, 1), (0, 2), (0, 3), (0, 4)} <= got and (0, 5) not in got
    assert all(i < j < 40 for i, j in got)


def _database(path, images: list[np.ndarray]) -> None:
    """A COLMAP database of photographs with the given descriptors."""
    with pycolmap.Database.open(path) as db:
        camera = pycolmap.Camera.create_from_model_name(1, "SIMPLE_PINHOLE", 300, 320, 240)
        camera.camera_id = db.write_camera(camera)
        rng = np.random.default_rng(1)
        for i, descriptors in enumerate(images):
            image_id = db.write_image(
                pycolmap.Image(name=f"{i:06d}.jpg", camera_id=camera.camera_id)
            )
            keypoints = np.zeros((len(descriptors), 6), np.float32)
            keypoints[:, :2] = rng.uniform(0, 240, (len(descriptors), 2))
            keypoints[:, 2] = keypoints[:, 5] = 2
            db.write_keypoints(image_id, keypoints)
            db.write_descriptors(
                image_id,
                pycolmap.FeatureDescriptors(pycolmap.FeatureExtractorType.SIFT, descriptors),
            )


def test_retrieval_pairs_the_photographs_of_one_thing(tmp_path):
    """Three things, five photographs of each, interleaved: order says nothing."""
    rng = np.random.default_rng(0)
    things = [rng.integers(0, 120, (300, 128)) for _ in range(3)]
    images = []
    for i in range(15):
        seen = things[i % 3][rng.permutation(300)[:200]]
        images.append(np.clip(seen + rng.integers(-4, 5, seen.shape), 0, 255).astype(np.uint8))
    _database(tmp_path / "database.db", images)
    assert sfm_pairs.build_vocabulary(tmp_path / "database.db", tmp_path / "tree.bin")
    pairs = sfm_pairs.retrieval_pairs(tmp_path / "database.db", tmp_path / "tree.bin", 4)
    assert len(pairs) >= 30
    assert all(int(a[:6]) % 3 == int(b[:6]) % 3 for a, b in pairs)


def test_a_set_too_poor_for_words_makes_no_vocabulary(tmp_path):
    _database(tmp_path / "database.db", [np.zeros((5, 128), np.uint8)] * 3)
    assert not sfm_pairs.build_vocabulary(tmp_path / "database.db", tmp_path / "tree.bin")


def _two_passes(tmp_path):
    """The same corner walked twice, a low and a high pass, with another scene between them."""
    views = [(az, 35.0, False) for az in range(0, 72, 6)]
    views += [(az, 35.0, True) for az in range(0, 72, 6)]
    views += [(az, 46.0, False) for az in range(3, 75, 6)]
    return [
        sc.write_jpeg(
            tmp_path / f"in{i:02d}.jpg", sc.render(sc.arc_centre(az, elevation_deg=el), other)
        )
        for i, (az, el, other) in enumerate(views)
    ]


FIRST, BETWEEN, SECOND = range(0, 12), range(12, 24), range(24, 36)


def _names(places):
    return {f"{i:06d}.jpg" for i in places}


@pytest.fixture
def near_order_only(monkeypatch):
    """Order alone reaches three places on, so that the small scene's two passes lie apart."""
    monkeypatch.setattr(sfm_pairs, "SEQUENTIAL_OVERLAP", 3)
    monkeypatch.setattr(sfm_pairs, "RETRIEVAL_NEIGHBOURS", 8)


def test_two_passes_that_order_alone_leaves_apart_join_by_retrieval(
    tmp_path, monkeypatch, near_order_only
):
    images = _two_passes(tmp_path)
    kw = {"features": 2000, "matching": "retrieval", "threads": 4}
    with monkeypatch.context() as m:
        m.setattr(sfm_pairs, "build_vocabulary", lambda *a, **k: False)
        apart = sfm.build_from_images(images, tmp_path / "order", **kw)
    assert apart["images"] < 24 and len(apart["models"]) >= 2
    assert apart["matching"]["loop_closure"] is False
    joined = sfm.build_from_images(images, tmp_path / "retrieval", **kw)
    main = set(joined["models"][0]["registered"])
    assert _names(FIRST) | _names(SECOND) <= main
    assert joined["matching"]["loop_closure"] is True


def test_what_does_not_join_is_reported_not_dropped(tmp_path):
    """Two scenes and a photograph of nothing: the second scene is a piece of its own."""
    images = _two_passes(tmp_path)
    images.append(sc.write_jpeg(tmp_path / "in36.jpg", sc.noise_image()))
    got = sfm.build_from_images(images, tmp_path / "model", features=2000)
    main, other = (set(m["registered"]) for m in got["models"])
    assert main == _names(FIRST) | _names(SECOND) and other == _names(BETWEEN)
    assert got["registered"] == got["images"] == 24 and got["unregistered"] == 13
    why = {u["name"]: u["why"] for u in got["unplaced"]}
    assert {why[n] for n in _names(BETWEEN)} == {"separate piece"}
    assert why["000036.jpg"] in ("too few matches", "no features")
    assert got["models"][1]["images"] == 12 and got["models"][1]["points"] > 100


def test_why_a_photograph_is_not_placed():
    keypoints = {"a": 900, "b": 900, "c": 900, "d": 900, "e": 4}
    inliers = {"b": {"a": 12}, "c": {"a": 200}, "d": {"a": 0, "c": 500}}
    got = sfm.placement(list("abcde"), {"a"}, [{"d"}], keypoints, inliers)
    assert [(u["name"], u["why"]) for u in got] == [
        ("b", "too few matches"),
        ("c", "not positioned"),
        ("d", "separate piece"),
        ("e", "no features"),
    ]
