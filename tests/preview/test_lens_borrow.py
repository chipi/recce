"""Photographs whose files say nothing, and that are the size of a known camera's, start with its
lens model and focal length, as a camera of their own (ADR-0057)."""

from types import SimpleNamespace

import numpy as np
import pycolmap
import pytest
import sfm_synthetic as sy
from test_camera_groups import cameras, write

from recon import sfm, sfm_checks
from recon.stages import datasheet

SAID = "same size as a known camera"
NIKON = ("NIKON", "D850")


def _lost(tmp_path, count, size=(320, 240), first=100):
    return [write(tmp_path / f"lost{i}.jpg", size=size, seed=first + i) for i in range(count)]


def _known(tmp_path, count, f35=28, camera=NIKON, name="known", **kw):
    return [
        write(tmp_path / f"{name}{i}.jpg", *camera, f35=f35, seed=i, **kw) for i in range(count)
    ]


def _starts(tmp_path, images, camera_model=None, port=None, lens="auto", **kw):
    """(chosen_by, model, starting parameters) of the group holding the photographs that say
    nothing."""
    groups = sfm._camera_groups(images, tmp_path / "images")
    starts = sfm._lens_starts(groups, camera_model, port, lens, **kw)
    return [
        (g["chosen_by"], model, params)
        for g, (model, params) in zip(groups, starts, strict=True)
        if not g["meta"]["make"]
    ]


@pytest.mark.parametrize("count", [2, 8, 24])
def test_files_that_lost_their_data_start_as_the_known_camera(tmp_path, count):
    images = _known(tmp_path, 4) + _lost(tmp_path, count)
    ((by, model, params),) = _starts(tmp_path, images)
    focal = sfm._camera_params("OPENCV", {"f35": 28, "make": "NIKON"}, (320, 240))
    want = "SIMPLE_RADIAL" if count <= 3 else "OPENCV"
    assert (by, model) == (SAID, want)
    assert params.split(",")[0] == focal.split(",")[0]


def test_they_are_a_camera_of_their_own(tmp_path, monkeypatch):
    got = cameras(tmp_path, monkeypatch, _known(tmp_path, 4) + _lost(tmp_path, 5))
    assert [(model, len(names)) for model, names, _ in got] == [("OPENCV", 4), ("OPENCV", 5)]
    assert got[0][2].params[0] == got[1][2].params[0]


def test_turned_by_a_quarter(tmp_path):
    images = _known(tmp_path, 4) + _lost(tmp_path, 4, size=(240, 320))
    ((by, model, params),) = _starts(tmp_path, images)
    assert (by, model) == (SAID, "OPENCV") and params


def test_a_second_body_of_the_size_is_no_doubt(tmp_path):
    images = (
        _known(tmp_path, 3, serial="C1", name="a")
        + _known(tmp_path, 3, serial="C2", name="b")
        + _lost(tmp_path, 4)
    )
    ((by, model, _),) = _starts(tmp_path, images)
    assert (by, model) == (SAID, "OPENCV")


@pytest.mark.parametrize(
    "others",
    [
        pytest.param(dict(f35=55), id="a zoom"),
        pytest.param(dict(f35=None), id="one says no focal length"),
        pytest.param(dict(camera=("GoPro", "HERO10 Black")), id="a maker's fisheye"),
    ],
)
def test_no_guess_where_the_known_cameras_differ(tmp_path, others):
    images = _known(tmp_path, 3) + _known(tmp_path, 3, name="b", **others) + _lost(tmp_path, 4)
    assert _starts(tmp_path, images) == [(None, "SIMPLE_RADIAL", "")]


def test_another_size_is_another_camera(tmp_path):
    images = _known(tmp_path, 4) + _lost(tmp_path, 4, size=(320, 200))
    assert _starts(tmp_path, images) == [(None, "SIMPLE_RADIAL", "")]


def test_a_fisheye_by_its_makers_name_is_not_taken_over(tmp_path):
    images = _known(tmp_path, 4, camera=("GoPro", "HERO10 Black")) + _lost(tmp_path, 4)
    assert _starts(tmp_path, images) == [(None, "SIMPLE_RADIAL", "")]


def test_a_lens_that_says_fisheye_is_taken_over(tmp_path):
    images = _known(tmp_path, 4, lens="8mm fisheye") + _lost(tmp_path, 4)
    ((by, model, _),) = _starts(tmp_path, images)
    assert (by, model) == (SAID, "OPENCV_FISHEYE")


@pytest.mark.parametrize(
    "kw,chosen",
    [
        (dict(camera_model="SIMPLE_RADIAL"), "camera model setting"),
        (dict(lens="normal"), "lens setting"),
        (dict(borrow=False), None),
    ],
)
def test_a_persons_choice_and_the_switch_win(tmp_path, kw, chosen):
    images = _known(tmp_path, 4) + _lost(tmp_path, 4)
    ((by, model, params),) = _starts(tmp_path, images, **kw)
    assert (by, model, params) == (chosen, "SIMPLE_RADIAL", "")


def test_behind_a_port_the_ports_rule_stands(tmp_path):
    images = _known(tmp_path, 4) + _lost(tmp_path, 2)
    ((by, model, params),) = _starts(tmp_path, images, port="flat")
    assert (by, model) == (SAID, "OPENCV")
    own = sfm._camera_params("OPENCV", {"f35": 28, "make": "NIKON"}, (320, 240), "flat")
    assert params == own


def test_the_borrowed_focal_length_is_known_but_not_held(tmp_path):
    groups = sfm._camera_groups(_known(tmp_path, 4) + _lost(tmp_path, 4), tmp_path / "images")
    starts = sfm._lens_starts(groups, None, None, "auto")
    lenses, priors = sfm._known_lenses(groups, starts, None)
    assert len({lens.focal_px for lens in lenses.values()}) == 1
    assert sorted(priors) == [f"{i:06d}.jpg" for i in range(4)]
    assert sfm._second_type(groups) is None


def test_without_a_borrowed_focal_length_the_other_type_is_still_open(tmp_path):
    images = _known(tmp_path, 4, f35=None) + _lost(tmp_path, 4)
    groups = sfm._camera_groups(images, tmp_path / "images")
    sfm._lens_starts(groups, None, None, "auto")
    to, changed = sfm._second_type(groups)
    assert to == "fisheye" and len(changed) == 2


def test_the_stats_and_the_datasheet_say_it(tmp_path):
    groups = sfm._camera_groups(_known(tmp_path, 4) + _lost(tmp_path, 5), tmp_path / "images")
    sfm._lens_starts(groups, None, None, "auto")
    camera = pycolmap.Camera.create_from_model_name(1, "OPENCV", 250.0, 320, 240)

    images_of = {i: SimpleNamespace(camera_id=2, name=f"{i:06d}.jpg") for i in range(4, 9)}
    rec = SimpleNamespace(cameras={2: camera}, images=images_of)
    (said,) = sfm._cameras_of(rec, groups)
    assert said["chosen_by"] == SAID and said["same_size_as"] == "NIKON D850"
    (line,) = datasheet._guessed_lens({"cameras": [said]})
    assert "NIKON D850" in line and "5 photographs" in line


def _priors(tmp_path, monkeypatch, images, **kw):
    """Whether COLMAP is told each camera's focal length is a prior, as it verifies and places."""
    return [camera.has_prior_focal_length for _, _, camera in
            cameras(tmp_path, monkeypatch, images, **kw)]  # fmt: skip


@pytest.mark.parametrize(
    "kw,priors",
    [({}, [True, False]), (dict(borrow_lens="trusted"), [True, True])],
    ids=["a start only", "trusted"],
)
def test_a_borrowed_focal_length_is_no_prior(tmp_path, monkeypatch, kw, priors):
    images = _known(tmp_path, 4) + _lost(tmp_path, 5)
    assert _priors(tmp_path, monkeypatch, images, **kw) == priors


def test_a_borrowed_fisheye_keeps_its_prior(tmp_path, monkeypatch):
    images = _known(tmp_path, 4, lens="8mm fisheye") + _lost(tmp_path, 5)
    assert _priors(tmp_path, monkeypatch, images) == [True, True]


def test_trusted_and_not_do_not_share_a_kept_database(tmp_path):
    images = _known(tmp_path, 4) + _lost(tmp_path, 4)
    keys = []
    for borrow in (True, "trusted"):
        groups = sfm._camera_groups(images, tmp_path / "images")
        starts = sfm._lens_starts(groups, None, None, "auto", borrow=borrow)
        keys.append(sfm._key_groups(groups, starts))
    assert keys[0] != keys[1]


def test_a_second_try_that_drops_the_borrow_says_nothing_of_it(tmp_path):
    images = _known(tmp_path, 4, f35=None) + _lost(tmp_path, 4)
    groups = sfm._camera_groups(images, tmp_path / "images")
    starts = sfm._lens_starts(groups, None, None, "auto")
    db_path = tmp_path / "database.db"
    db = pycolmap.Database.open(db_path)
    for camera_id, (group, (model, _)) in enumerate(zip(groups, starts, strict=True), start=1):
        camera = pycolmap.Camera.create_from_model_name(camera_id, model, 384.0, 320, 240)
        db.write_camera(camera, use_camera_id=True)
        for name in group["names"]:
            db.write_image(pycolmap.Image(name=name, camera_id=camera_id))
    db.close()
    to, changed = sfm._second_type(groups)
    sfm._relens(db_path, groups, to, changed, None, 1)
    assert not any(sfm._borrowed(g) for g in groups)
    camera = pycolmap.Camera.create_from_model_name(1, "OPENCV_FISHEYE", 160.0, 320, 240)
    images_of = {i: SimpleNamespace(camera_id=1, name=f"{i:06d}.jpg") for i in range(4, 8)}
    (said,) = sfm._cameras_of(SimpleNamespace(cameras={1: camera}, images=images_of), groups)
    assert said["chosen_by"] == "second try" and "same_size_as" not in said


def _arc(count, seed=0):
    """Along a sixth of a circle round a block of points."""
    draw = np.random.default_rng(seed)
    points = draw.uniform(-1.0, 1.0, (900, 3))
    poses = []
    for i, angle in enumerate(np.linspace(0, np.radians(60), count)):
        eye = (5 * np.cos(angle), 5 * np.sin(angle), 0.6 + 0.1 * (i % 2))
        poses.append(sy.looking(eye, draw.uniform(-0.2, 0.2, 3)))
    return poses, points


@pytest.mark.parametrize("variant", ["today", "a start only", "trusted"])
def test_a_second_body_with_a_longer_lens_is_placed(tmp_path, variant):
    """16 photographs of the known camera and 8 of a second body of the same pixel size whose
    focal length is 1.4 times the first's; the database says of the second what each rule says."""
    scenes = [_arc(16), _arc(8)]
    borrowed = ("OPENCV", sy.FOCAL, True)
    own = ("SIMPLE_RADIAL", 1.2 * sy.WIDTH, False)
    db_path = tmp_path / "database.db"
    sy.database(
        db_path,
        scenes,
        [sy.FOCAL, 1.4 * sy.FOCAL],
        [("OPENCV", sy.FOCAL, True), own if variant == "today" else borrowed],
        (-0.064, 0.051, 0.0, 0.0),
    )
    start_only = {f"{i:06d}.jpg" for i in range(16, 24)} if variant == "a start only" else set()
    sfm._set_prior_flags(db_path, {}, unsure=False, start_only=start_only)
    pycolmap.set_random_seed(sfm.SEED)
    verifier = pycolmap.GeometricVerifierOptions()
    verifier.num_threads = 2
    pycolmap.geometric_verification(
        db_path, verifier_options=verifier, two_view_geometry_options=sfm._verification()
    )
    models = pycolmap.incremental_mapping(db_path, tmp_path, tmp_path, options=sfm._pipeline(2))
    rec = max(models.values(), key=lambda r: r.num_reg_images())
    rec, _ = sfm_checks.refine_centres(rec, "determined", None, tmp_path / "centre_test", 2)
    assert rec.num_reg_images() == 24
    assert rec.cameras[2].params[0] == pytest.approx(1.4 * sy.FOCAL, rel=0.01)
    assert sy.position_error(rec, scenes[0][0] + scenes[1][0]) < 0.0015
