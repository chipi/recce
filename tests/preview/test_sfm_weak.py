"""A photograph that joins on few points is placed again from the points that stand without it.

Its own points were triangulated with it, so they fit a wrong pose as well as a right one (ETH3D
kicker, one photograph on 22 points, 49 degrees off). Few is under 100 points, or under a tenth of
the median photograph's (kicker on Linux: 131 points where the median has 1,960, 23.7 degrees off).
"""

import numpy as np
import pycolmap
import pytest

from recon import sfm

WEAK = 22
# Over 100 points, and under a tenth of the median of a scene of 2,000.
THIN = 131


@pytest.fixture
def scene(tmp_path):
    """Twelve photographs, their matches in a database and the true model."""
    return _scene(tmp_path, 400)


@pytest.fixture
def rich(tmp_path):
    """The same, with photographs of 2,000 points each."""
    return _scene(tmp_path, 2000)


def _scene(tmp_path, points: int):
    pycolmap.set_random_seed(0)
    options = pycolmap.SyntheticDatasetOptions()
    options.num_rigs, options.num_cameras_per_rig, options.num_frames_per_rig = 1, 1, 12
    options.num_points3D = points
    db_path = tmp_path / "database.db"
    database = pycolmap.Database.open(db_path)
    try:
        rec = pycolmap.synthesize_dataset(options, database)
    finally:
        database.close()
    (tmp_path / "images").mkdir()
    return rec, db_path


def _split(rec: pycolmap.Reconstruction) -> tuple[pycolmap.Reconstruction, int]:
    """The model before its last photograph joined, and that photograph."""
    image_id = max(rec.reg_image_ids())
    before = pycolmap.Reconstruction(rec)
    before.deregister_frame(before.image(image_id).frame_id)
    return before, image_id


def _keep_points(rec: pycolmap.Reconstruction, image_id: int, count: int) -> None:
    seen = [i for i, p in enumerate(rec.image(image_id).points2D) if p.has_point3D()]
    for index in seen[count:]:
        rec.delete_observation(image_id, index)


def _misplace(rec: pycolmap.Reconstruction, image_id: int, count: int) -> None:
    """Turn the photograph 45 degrees, and give it `count` points that fit it there, each shared
    with one other photograph."""
    image = rec.image(image_id)
    camera = rec.cameras[image.camera_id]
    turn = pycolmap.Rotation3d(np.array([0.0, 0.3827, 0.0, 0.9239]))
    wrong = pycolmap.Rigid3d(turn, np.array([0.3, 0.0, 0.0])) * image.cam_from_world()
    shared = []
    for index, point in enumerate(image.points2D):
        if not point.has_point3D():
            continue
        others = rec.points3D[point.point3D_id].track.elements
        other = next(e for e in others if e.image_id != image_id)
        shared.append((index, other.image_id, other.point2D_idx))
    _keep_points(rec, image_id, 0)
    rec.frame(image.frame_id).set_cam_from_world(image.camera_id, wrong)
    for index, other, other_index in shared[:count]:
        ray = np.append(camera.cam_from_img(rec.image(image_id).points2D[index].xy), 1.0)
        if rec.image(other).points2D[other_index].has_point3D():
            rec.delete_observation(other, other_index)
        track = pycolmap.Track()
        track.add_element(image_id, index)
        track.add_element(other, other_index)
        rec.add_point3D(wrong.inverse() * (5.0 * ray), track)


def _mostly_unfitting(rec, db_path, image_id: int, fit: int, standing: int = WEAK) -> None:
    """Leave the photograph matches with `standing` points, `fit` of them where it sees them; the
    other photographs keep all of theirs."""
    points = enumerate(rec.image(image_id).points2D)
    seen = [(i, p.point3D_id) for i, p in points if p.has_point3D()]
    some = dict(seen[:standing])
    database = pycolmap.Database.open(db_path)
    try:
        ids, _ = database.read_two_view_geometry_num_inliers()
        for i, j in [pycolmap.pair_id_to_image_pair(p) for p in ids]:
            if image_id not in (i, j):
                continue
            geometry = database.read_two_view_geometry(i, j)
            column = 0 if i == image_id else 1
            matches = geometry.inlier_matches
            geometry.inlier_matches = matches[[int(m[column]) in some for m in matches]]
            database.update_two_view_geometry(i, j, geometry)
    finally:
        database.close()
    stray = np.random.default_rng(0)
    for point_id in list(some.values())[fit:]:
        point = rec.points3D[point_id]
        point.xyz = point.xyz + stray.uniform(-3.0, 3.0, 3)


def _turned(rec: pycolmap.Reconstruction, image_id: int, degrees: float) -> None:
    """Turn the photograph about its own centre."""
    image = rec.image(image_id)
    half = np.radians(degrees) / 2
    turn = pycolmap.Rotation3d(np.array([0.0, np.sin(half), 0.0, np.cos(half)]))
    pose = pycolmap.Rigid3d(turn, np.zeros(3)) * image.cam_from_world()
    rec.frame(image.frame_id).set_cam_from_world(image.camera_id, pose)


def _extended(monkeypatch, before, after, db_path, folder):
    monkeypatch.setattr(pycolmap, "incremental_mapping", lambda *a, **k: {0: after})
    return sfm._extend(before, db_path, folder / "images", folder, 1)


def test_a_weak_photograph_placed_wrong_is_refused(scene, tmp_path, monkeypatch):
    rec, db_path = scene
    before, image_id = _split(rec)
    _misplace(rec, image_id, WEAK)
    name = rec.image(image_id).name
    points, error = sfm.own_fit(rec, image_id)
    assert points == WEAK and error < 0.01  # it holds up on its own points
    got, joined, refused = _extended(monkeypatch, before, rec, db_path, tmp_path)
    assert got is before and not joined
    assert list(refused) == [name] and refused[name][0] == WEAK


def test_a_weak_photograph_placed_right_stays(scene, tmp_path, monkeypatch):
    rec, db_path = scene
    before, image_id = _split(rec)
    _keep_points(rec, image_id, WEAK)
    got, joined, refused = _extended(monkeypatch, before, rec, db_path, tmp_path)
    assert got is rec and joined == {rec.image(image_id).name} and not refused


def test_a_weak_photograph_is_judged_by_what_joined_with_it(scene, tmp_path, monkeypatch):
    # A piece of its own that joins shares few points or none with the model before it.
    rec, db_path = scene
    before, image_id = _split(rec)
    for point_id in list(before.point3D_ids()):
        before.delete_point3D(point_id)
    _keep_points(rec, image_id, WEAK)
    got, joined, refused = _extended(monkeypatch, before, rec, db_path, tmp_path)
    assert got is rec and joined == {rec.image(image_id).name} and not refused


def test_a_pose_that_placements_agree_with_but_few_points_fit_is_refused(
    scene, tmp_path, monkeypatch
):
    # ETH3D kicker, 3.4 degrees off: 20 of 20 placements within 5 degrees, 8 of 22 points fitting.
    rec, db_path = scene
    _, image_id = _split(rec)
    _mostly_unfitting(rec, db_path, image_id, fit=8)
    before, _ = _split(rec)
    _keep_points(rec, image_id, WEAK)
    _turned(rec, image_id, 3.0)
    name = rec.image(image_id).name
    refused = sfm._unconfirmed(rec, before, db_path, {name})
    assert list(refused) == [name]


def test_a_pose_that_enough_points_fit_stays_though_they_are_under_half(scene, tmp_path):
    rec, db_path = scene
    _, image_id = _split(rec)
    _mostly_unfitting(rec, db_path, image_id, fit=17, standing=40)
    before, _ = _split(rec)
    _keep_points(rec, image_id, WEAK)
    assert not sfm._unconfirmed(rec, before, db_path, {rec.image(image_id).name})


def _first_round(monkeypatch, rec, db_path, folder):
    monkeypatch.setattr(pycolmap, "incremental_mapping", lambda *a, **k: {0: rec})
    monkeypatch.setattr(sfm.sfm_checks, "turning_pairs", lambda *a: {})
    monkeypatch.setattr(sfm.sfm_checks, "refuse_without_baseline", lambda turned: None)
    monkeypatch.setattr(sfm, "_place_again", lambda rec, *a: (rec, {}))
    monkeypatch.setattr(sfm, "_guard", lambda rec, names: {})
    photos = rec.num_reg_images()
    return sfm._map(db_path, folder / "images", folder, photos, 1, {})


def test_a_weak_photograph_of_the_first_round_is_judged_too(scene, tmp_path, monkeypatch):
    rec, db_path = scene
    _, image_id = _split(rec)
    _mostly_unfitting(rec, db_path, image_id, fit=8)
    _keep_points(rec, image_id, WEAK)
    name = rec.image(image_id).name
    placed = _first_round(monkeypatch, rec, db_path, tmp_path)
    assert name not in placed.main and len(placed.main) == 11
    assert list(placed.refused) == [name]


def test_a_right_weak_photograph_of_the_first_round_stays(scene, tmp_path, monkeypatch):
    rec, db_path = scene
    _, image_id = _split(rec)
    _keep_points(rec, image_id, WEAK)
    placed = _first_round(monkeypatch, rec, db_path, tmp_path)
    assert len(placed.main) == 12 and not placed.refused


def test_a_model_of_weak_photographs_is_not_judged_by_them(scene, tmp_path, monkeypatch):
    rec, db_path = scene
    for image_id in list(rec.reg_image_ids()):
        _keep_points(rec, image_id, WEAK)
    placed = _first_round(monkeypatch, rec, db_path, tmp_path)
    assert len(placed.main) == 12 and not placed.refused


def test_a_judged_first_round_is_said_with_what_it_refused(scene, tmp_path, monkeypatch):
    rec, db_path = scene
    _, image_id = _split(rec)
    _mostly_unfitting(rec, db_path, image_id, fit=8)
    _keep_points(rec, image_id, WEAK)
    name = rec.image(image_id).name

    weak = _first_round(monkeypatch, rec, db_path, tmp_path).weak

    assert weak["under_points"] == 100 and weak["photographs"] == 0
    assert weak["first_round"] == {"judged": True, "under_points": 100}
    first = {"judged": False, "why": "every photograph was in the first model"}
    assert weak["second_round"] == first
    (refused,) = weak["refused"]
    assert (refused["name"], refused["points"]) == (name, WEAK)
    assert 0 <= refused["fitting"] <= refused["seen"] and refused["seen"] > 0
    assert "not_confirmed" not in weak


def test_a_model_of_weak_photographs_says_that_it_was_not_judged(scene, tmp_path, monkeypatch):
    rec, db_path = scene
    for image_id in list(rec.reg_image_ids()):
        _keep_points(rec, image_id, WEAK)

    weak = _first_round(monkeypatch, rec, db_path, tmp_path).weak

    assert weak["first_round"] == {
        "judged": False,
        "why": "more than half of the model's photographs are on few points",
    }
    assert weak["photographs"] == weak["not_confirmed"] == 12 and weak["refused"] == []


def test_the_second_round_is_said_with_what_it_refused(scene, tmp_path, monkeypatch):
    rec, db_path = scene
    before, image_id = _split(rec)
    _misplace(rec, image_id, WEAK)
    said = {"refused": {}}
    monkeypatch.setattr(pycolmap, "incremental_mapping", lambda *a, **k: {0: rec})

    sfm._extend(before, db_path, tmp_path / "images", tmp_path, 1, said=said)

    assert said["second_round"] == {"judged": True, "under_points": 100}
    assert list(said["refused"]) == [rec.image(image_id).name]


def test_a_second_round_that_nothing_joins_is_said(scene, tmp_path, monkeypatch):
    rec, db_path = scene
    said = {"refused": {}}
    monkeypatch.setattr(pycolmap, "incremental_mapping", lambda *a, **k: {})

    sfm._extend(rec, db_path, tmp_path / "images", tmp_path, 1, said=said)

    assert said["second_round"] == {"judged": False, "why": "no photograph joined"}


def test_a_photograph_far_under_the_median_is_judged_though_over_100_points(
    rich, tmp_path, monkeypatch
):
    rec, db_path = rich
    before, image_id = _split(rec)
    _misplace(rec, image_id, THIN)
    name = rec.image(image_id).name
    points, error = sfm.own_fit(rec, image_id)
    assert points == THIN and error < 0.01
    said = {"refused": {}}
    monkeypatch.setattr(pycolmap, "incremental_mapping", lambda *a, **k: {0: rec})

    got, joined, refused = sfm._extend(before, db_path, tmp_path / "images", tmp_path, 1, said=said)

    assert got is before and not joined
    assert list(refused) == [name] and list(said["refused"]) == [name]


def test_the_first_round_judges_by_the_median_too_and_says_the_limit(rich, tmp_path, monkeypatch):
    rec, db_path = rich
    _, image_id = _split(rec)
    _misplace(rec, image_id, THIN)
    name = rec.image(image_id).name
    median = np.median([sfm.own_fit(rec, i)[0] for i in rec.reg_image_ids()])

    placed = _first_round(monkeypatch, rec, db_path, tmp_path)

    assert list(placed.refused) == [name]
    assert placed.weak["under_points"] == int(np.ceil(median / 10)) > THIN


@pytest.mark.parametrize(
    ("points", "limit"),
    [
        ([], 100),
        ([22, 22, 22], 100),  # evenly weak
        ([300, 900, 900], 100),
        ([131, 1960, 2000], 196),
        ([131, 3000], 157),  # two photographs: the median is between them
    ],
)
def test_the_limit_is_100_or_a_tenth_of_the_median(points, limit):
    assert sfm._weak_limit(points) == limit
