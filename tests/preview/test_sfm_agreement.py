"""A photograph whose pose its verified matches contradict is placed again, or left out.

A facade that repeats can place a photograph at another stretch of it on matches that agree among
themselves, so its own points fit well; the matches the model leaves out are what tell
(courtyard of ETH3D, one run in three: test_sfm_accuracy).
"""

import numpy as np
import pycolmap
import pytest

from recon import sfm


@pytest.fixture
def scene(tmp_path):
    """A synthetic set of twelve photographs, their matches in a database and the true model."""
    pycolmap.set_random_seed(0)
    options = pycolmap.SyntheticDatasetOptions()
    options.num_rigs, options.num_cameras_per_rig, options.num_frames_per_rig = 1, 1, 12
    options.num_points3D = 400
    db_path = tmp_path / "database.db"
    database = pycolmap.Database.open(db_path)
    try:
        rec = pycolmap.synthesize_dataset(options, database)
    finally:
        database.close()
    (tmp_path / "images").mkdir()
    return rec, db_path


def _move(rec: pycolmap.Reconstruction, image_id: int) -> str:
    image = rec.image(image_id)
    pose = image.cam_from_world()
    turn = pycolmap.Rotation3d(np.array([0.0, 0.7071, 0.0, 0.7071])).matrix()
    rec.frame(image.frame_id).set_cam_from_world(
        image.camera_id,
        pycolmap.Rigid3d(
            pycolmap.Rotation3d(turn @ pose.rotation.matrix()),
            pose.translation + np.array([1.0, 0, 0]),
        ),
    )
    return image.name


def _centres(rec: pycolmap.Reconstruction) -> dict[str, np.ndarray]:
    return {rec.image(i).name: rec.image(i).projection_center() for i in rec.reg_image_ids()}


def test_the_true_model_is_left_alone(scene, tmp_path):
    rec, db_path = scene
    again, refused = sfm._place_again(rec, db_path, tmp_path / "images", tmp_path, 1)
    assert again is rec and not refused and rec.num_reg_images() == 12


def test_only_the_contradicted_photograph_is_taken_out(scene):
    rec, db_path = scene
    name = _move(rec, 5)
    refused = sfm._take_out_disagreeing(rec, db_path)
    assert list(refused) == [name]
    assert rec.num_reg_images() == 11


def test_a_contradicted_photograph_is_placed_again_where_its_matches_put_it(scene, tmp_path):
    rec, db_path = scene
    true = _centres(rec)
    name = _move(rec, 5)
    again, refused = sfm._place_again(rec, db_path, tmp_path / "images", tmp_path, 1)
    assert not refused
    placed = _centres(again)
    assert placed.keys() == true.keys()
    names = sorted(true)
    found = pycolmap.estimate_sim3d(
        np.array([placed[n] for n in names]), np.array([true[n] for n in names])
    )
    off = np.linalg.norm(found * placed[name] - true[name])
    assert off < 0.01


def test_a_group_placed_wrong_together_is_taken_out_and_the_larger_one_stays(scene):
    rec, db_path = scene
    # The same move of the world for four photographs: among themselves they still agree.
    shift = pycolmap.Rigid3d(
        pycolmap.Rotation3d(np.array([0.0, 0.3827, 0.0, 0.9239])), np.array([20.0, 0, 0])
    )
    moved = set()
    for image_id in sorted(rec.reg_image_ids())[:4]:
        image = rec.image(image_id)
        pose = image.cam_from_world() * shift
        rec.frame(image.frame_id).set_cam_from_world(image.camera_id, pose)
        moved.add(image.name)
    refused = sfm._take_out_disagreeing(rec, db_path)
    assert set(refused) == moved
    assert rec.num_reg_images() == 8


def test_a_group_placed_wrong_together_is_placed_again(scene, tmp_path):
    rec, db_path = scene
    true = _centres(rec)
    shift = pycolmap.Rigid3d(pycolmap.Rotation3d(), np.array([20.0, 0, 0]))
    for image_id in sorted(rec.reg_image_ids())[:4]:
        image = rec.image(image_id)
        pose = image.cam_from_world() * shift
        rec.frame(image.frame_id).set_cam_from_world(image.camera_id, pose)
    again, refused = sfm._place_again(rec, db_path, tmp_path / "images", tmp_path, 1)
    assert not refused
    placed = _centres(again)
    assert placed.keys() == true.keys()
    names = sorted(true)
    found = pycolmap.estimate_sim3d(
        np.array([placed[n] for n in names]), np.array([true[n] for n in names])
    )
    assert max(np.linalg.norm(found * placed[n] - true[n]) for n in names) < 0.01


def test_a_low_share_with_an_agreeing_strongest_partner_stays():
    # "c" agrees with its strongest partner and with little else: like fronts match falsely.
    right = [("a", "b"), ("d", "a"), ("d", "b"), ("e", "a")]
    false = [("b", "c"), ("d", "c"), ("e", "c")]
    pairs = [("a", "c", 80, 100)]
    pairs += [(a, b, 90, 100) for a, b in right] + [(a, b, 0, 90) for a, b in false]
    assert sfm._contradicted(pairs) is None
    assert sfm._apart(pairs) == set()
    pairs[0] = ("a", "c", 5, 100)
    assert sfm._contradicted(pairs) == "c"


def test_a_group_joined_by_few_agreeing_matches_is_not_apart():
    # Two rooms with a narrow door between them: under GUARD_EDGE_MATCHES, but they agree.
    pairs = [("a", "b", 90, 100), ("b", "c", 90, 100), ("d", "e", 90, 100), ("c", "d", 18, 20)]
    assert sfm._apart(pairs) == set()
    pairs[3] = ("c", "d", 2, 20)
    assert sfm._apart(pairs) == {"d", "e"}
