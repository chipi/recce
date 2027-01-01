"""A camera mapped with one radial term is given OPENCV in the last adjustment where the
photographs tell it (ADR-0057). Made-up models with a known lens (sfm_synthetic); the bend is
measured by a similarity fit to the true positions, not by reprojection, which hides it."""

import numpy as np
import pycolmap
import pytest
import sfm_synthetic as sy
import synthetic_scene as sc

from recon import sfm, sfm_checks

# Barrel, then back: one radial term cannot follow both.
LENS = (-0.064, 0.051, 0.0, 0.0)
STRONG = (-0.12, 0.1, 0.001, -0.001)
OFF = (6.0, -4.0)


def _models(*scenes, mapped="SIMPLE_RADIAL", lens=LENS):
    """The model as the mapping leaves it, and the true one."""
    kw = dict(distortion=lens)
    centres = [OFF] * len(scenes)
    rec = sy.model(list(scenes), centres, mapped=mapped, **kw)
    return rec, sy.model(list(scenes), centres, adjust=False, **kw)


def _wide(count, seed=0):
    poses, points = sy.orbit(count, seed)
    return poses, points * 1.8


def _facade(count):
    """Along a wall with a metre of relief, looking left and right in turn."""
    draw = np.random.default_rng(0)
    points = np.c_[draw.uniform(-6, 6, 1500), draw.uniform(0, 1, 1500), draw.uniform(-2, 2, 1500)]
    poses = [
        sy.looking((x, -4.0, 0.0), (x + 1.5 * (-1) ** i, 0.0, 0.0))
        for i, x in enumerate(np.linspace(-4.5, 4.5, count))
    ]
    return poses, points


def _refine(rec, tmp_path, focal="determined", port=None, **kw):
    return sfm_checks.refine_centres(rec, focal, port, tmp_path / "centre_test", 2, **kw)


def _same_lens(found, today):
    # Two runs of one adjustment on two threads differ in the last digits.
    np.testing.assert_allclose(found.cameras[1].params, today.cameras[1].params, rtol=1e-9)


def _kept(rec, found, said, why, camera_id=1):
    assert said[camera_id]["lens_upgrade"] == {"upgraded": False, "why": why} | {
        k: v for k, v in said[camera_id]["lens_upgrade"].items() if k == "std"
    }
    assert found.cameras[camera_id].model.name == "SIMPLE_RADIAL"


@pytest.mark.parametrize(
    "scene,lens",
    [(_facade(29), LENS), (_wide(8), STRONG)],
    ids=["29 along a wall", "a small set of 8"],
)
def test_a_bent_model_is_straightened(tmp_path, scene, lens):
    """`today` frees the centre of the one-term camera and stays bent."""
    rec, truth = _models(scene, lens=lens)
    poses = scene[0]
    today, _ = _refine(rec, tmp_path, upgrade=False)
    found, said = _refine(rec, tmp_path)
    assert found.cameras[1].model.name == "OPENCV"
    assert said[1]["refined"] and said[1]["lens_upgrade"]["upgraded"]
    assert said[1]["lens_upgrade"]["std"] <= sfm_checks.UPGRADE_MAX_STD
    np.testing.assert_allclose(found.cameras[1].params[4:6], lens[:2], atol=0.02)
    assert sy.position_error(found, poses) < 0.5 * sy.position_error(today, poses)
    assert sy.point_error(found, truth) <= 1.05 * sy.point_error(today, truth)


@pytest.mark.parametrize(
    "scene",
    [sy.nadir(16), sy.orbit(8)],
    ids=["straight down over flat ground", "8 photographs on few points of the frame"],
)
def test_weak_geometry_is_refused(tmp_path, scene):
    rec, _ = _models(scene)
    today, _ = _refine(rec, tmp_path, upgrade=False)
    found, said = _refine(rec, tmp_path)
    _kept(rec, found, said, "centre not told")
    _same_lens(found, today)
    assert sy.position_error(found, scene[0]) == pytest.approx(sy.position_error(today, scene[0]))


@pytest.mark.parametrize(
    "kw,why",
    [
        (dict(port="dome"), "behind a housing's port"),
        (dict(focal="undetermined"), "focal length not determined"),
    ],
)
def test_the_exclusions_of_the_centre(tmp_path, kw, why):
    rec, _ = _models(sy.orbit(24))
    found, said = _refine(rec, tmp_path, **kw)
    assert found is rec
    _kept(rec, found, said, why)


def test_few_photographs_are_not_asked(tmp_path):
    rec, _ = _models(sy.orbit(sfm_checks.CENTRE_MIN_PHOTOS - 1))
    found, said = _refine(rec, tmp_path)
    assert found is rec
    _kept(rec, found, said, "few photographs")


@pytest.mark.parametrize(
    "name,value,why",
    [
        ("UPGRADE_MAX_STD", 0.0, "not told"),
        ("_folds", lambda camera: True, "distortion folds"),
        ("_own_error", lambda rec, camera_id: 1.0, "error did not fall"),
    ],
)
def test_a_refused_upgrade_leaves_the_centre_rule_as_it_was(
    tmp_path, monkeypatch, name, value, why
):
    rec, _ = _models(sy.orbit(24))
    today, before = _refine(rec, tmp_path, upgrade=False)
    monkeypatch.setattr(sfm_checks, name, value)
    found, said = _refine(rec, tmp_path)
    _kept(rec, found, said, why)
    assert said[1]["refined"] == before[1]["refined"]
    _same_lens(found, today)


def _distorted(k1, k2=0.0):
    camera = pycolmap.Camera.create_from_model_name(1, "OPENCV", 1300.0, 1600, 1200)
    camera.params = [1300, 1300, 800, 600, k1, k2, 0, 0]
    return camera


def test_a_fold_inside_the_frame_is_seen():
    assert not sfm_checks._folds(_distorted(-0.064, 0.051))
    assert not sfm_checks._folds(_distorted(0.1))
    assert sfm_checks._folds(_distorted(-0.6))
    assert sfm_checks._folds(_distorted(0.1, -0.5))


def test_only_the_simple_camera_is_upgraded(tmp_path):
    rec, _ = _models(sy.orbit(24), sy.orbit(24, seed=5), mapped=["OPENCV", "SIMPLE_RADIAL"])
    found, said = _refine(rec, tmp_path)
    assert "lens_upgrade" not in said[1] and said[2]["lens_upgrade"]["upgraded"]
    assert [c.model.name for _, c in sorted(found.cameras.items())] == ["OPENCV", "OPENCV"]


def test_a_set_without_a_simple_camera_is_as_before(tmp_path):
    rec, _ = _models(sy.orbit(24), mapped="OPENCV")
    today, before = _refine(rec, tmp_path, upgrade=False)
    found, said = _refine(rec, tmp_path)
    assert said == before
    _same_lens(found, today)
    for i, point in today.points3D.items():
        np.testing.assert_allclose(found.points3D[i].xyz, point.xyz, rtol=0, atol=1e-9)


def test_the_stats_say_what_became_of_the_lens():
    rec, _ = _models(sy.orbit(8))
    groups = [{"names": [i.name for i in rec.images.values()], "meta": {}}]
    upgrade = {"upgraded": False, "why": "centre not told"}
    centres = {1: {"refined": False, "why": "not told", "lens_upgrade": upgrade}}
    (said,) = sfm._cameras_of(rec, groups, centres)
    assert said["lens_upgrade"] == upgrade
    assert said["centre"] == {"refined": False, "why": "not told"}


@pytest.fixture(scope="module")
def photographs(tmp_path_factory):
    """Ten photographs that say nothing: few enough of an unknown camera for SIMPLE_RADIAL."""
    folder = tmp_path_factory.mktemp("upgrade-photographs")
    return [
        sc.write_jpeg(folder / f"in{i}.jpg", sc.render(sc.arc_centre(az)))
        for i, az in enumerate(range(0, 100, 10))
    ]


@pytest.mark.parametrize(
    "kw,asked",
    [({}, True), (dict(upgrade_lens=False), False), (dict(camera_model="SIMPLE_RADIAL"), False)],
    ids=["the rule", "switched off", "a person's model"],
)
def test_the_pass_asks_for_the_upgrade_unless_a_person_chose(photographs, tmp_path, kw, asked):
    stats = sfm.build_from_images(photographs, tmp_path / "model", features=2000, **kw)
    (camera,) = stats["cameras"]
    assert ("lens_upgrade" in camera) == asked
    assert camera["model"] == ("OPENCV" if camera.get("lens_upgrade", {}).get("upgraded") else
                               "SIMPLE_RADIAL")  # fmt: skip


def test_a_stray_camera_of_a_few_photographs_keeps_its_one_term(tmp_path):
    poses, points = sy.orbit(24)
    stray = (sy.orbit(24, seed=5)[0][::12], points)
    rec, _ = _models((poses, points), stray, mapped=["OPENCV", "SIMPLE_RADIAL"])
    found, said = _refine(rec, tmp_path)
    assert said[2]["lens_upgrade"] == {"upgraded": False, "why": "few photographs of this camera"}
    assert found.cameras[2].model.name == "SIMPLE_RADIAL"


def test_a_distortion_held_to_over_half_a_percent_is_refused(tmp_path):
    rec, _ = _models(sy.orbit(12, seed=1), lens=STRONG)
    found, said = _refine(rec, tmp_path)
    assert said[1]["lens_upgrade"]["std"] > 0.005
    _kept(rec, found, said, "not told")
