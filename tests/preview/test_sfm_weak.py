"""A photograph that joins on few points is placed again from the points that stand without it.

Its own points were triangulated with it, so they fit a wrong pose as well as a right one (ETH3D
kicker, one photograph on 22 points, 49 degrees off).
"""

import numpy as np
import pycolmap
import pytest

from recon import sfm

WEAK = 22


@pytest.fixture
def scene(tmp_path):
    """Twelve photographs, their matches in a database and the true model."""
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
