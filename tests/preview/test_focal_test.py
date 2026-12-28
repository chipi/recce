"""The focal length test (recon.sfm_checks.determine_focal) on made-up models: exact points,
six cameras on a line looking at them, half a pixel of noise. No photographs, no matching."""

import numpy as np
import pycolmap
import pytest

from recon import sfm_checks

F, W, H = 800.0, 1000, 750
# So far off that the two ends of the camera line hardly differ: held wrong, they end up behind.
FAR = [[x, 0.0, 4000.0] for x in (-1000.0, -320.0, 320.0, 1000.0)]
BEHIND = [[0.3, 0.2, -3.0]]


def scene(extra=(), seed=0) -> pycolmap.Reconstruction:
    rng = np.random.default_rng(seed)
    camera = pycolmap.Camera.create_from_model_name(1, "SIMPLE_RADIAL", F, W, H)
    rec = pycolmap.Reconstruction()
    rec.add_camera_with_trivial_rig(camera)
    near = rng.uniform([-2, -1.5, 5], [2, 1.5, 8], (200, 3))
    points = np.vstack([near, *([extra] if len(extra) else [])])
    for i, x in enumerate(np.linspace(-1.5, 1.5, 6), 1):
        centre = np.array([x, 0.2 * np.sin(3 * x), 0.0])
        z = np.array([0, 0, 6.5]) - centre
        z /= np.linalg.norm(z)
        a = np.cross([0, 1, 0], z)
        a /= np.linalg.norm(a)
        turn = np.stack([a, np.cross(z, a), z])
        pose = pycolmap.Rigid3d(pycolmap.Rotation3d(turn), -turn @ centre)
        seen = [camera.img_from_cam(pose * p) for p in points]
        # A point behind the camera has no place in the picture.
        xy = np.array([[W / 2, H / 2] if s is None else s for s in seen])
        xy += rng.normal(0, 0.5, xy.shape)
        image = pycolmap.Image(name=f"{i}.jpg", keypoints=xy, camera_id=1, image_id=i)
        rec.add_image_with_trivial_frame(image, pose)
    for j, point in enumerate(points):
        track = pycolmap.Track()
        for i in range(1, 7):
            track.add_element(i, j)
        rec.add_point3D(point, track)
    return rec


def with_a_photograph_of_two_points(rec: pycolmap.Reconstruction) -> pycolmap.Reconstruction:
    """A seventh photograph tied by two points: too few to say where it was taken from."""
    pose = rec.image(3).cam_from_world()
    camera = rec.cameras[1]
    seen = [rec.point3D(i).xyz for i in sorted(rec.points3D)[:2]]
    xy = np.array([camera.img_from_cam(pose * p) for p in seen])
    image = pycolmap.Image(name="7.jpg", keypoints=xy, camera_id=1, image_id=7)
    rec.add_image_with_trivial_frame(image, pose)
    for j, i in enumerate(sorted(rec.points3D)[:2]):
        rec.add_observation(i, pycolmap.TrackElement(7, j))
    return rec


def judged(tmp_path, rec, priors=None) -> dict:
    return sfm_checks.determine_focal(rec, priors or {}, tmp_path / "focal_test", 2)[1]


def clean(tmp_path) -> dict:
    return judged(tmp_path, scene())


def test_the_made_up_scene_determines_its_focal_length(tmp_path):
    got = clean(tmp_path)
    assert got["state"] == "determined" and got["error_rise"] > 0.1
    assert got["points_left_out"] == 0


@pytest.mark.parametrize("extra", [FAR, BEHIND], ids=["behind when held wrong", "behind already"])
def test_a_point_behind_a_camera_does_not_swamp_the_rise(tmp_path, extra):
    """One such point scores about 1e154 px: the rise was 1e152, or 0 with it on both sides."""
    got = judged(tmp_path, scene(extra))
    assert got["state"] == "determined"
    assert 0.1 < got["error_rise"] < 2
    assert 1 <= got["points_left_out"] <= len(extra)


def test_an_error_longer_than_the_picture_is_not_a_reprojection():
    """A point nearly in a camera's plane scores anything: 1e81 px was seen."""
    errors = {1: 0.5, 2: 900.0, 3: 1e81, 4: 1.34e154, 5: float("nan")}
    assert sfm_checks._behind(errors, scene()) == {3, 4, 5}


def test_a_point_behind_a_camera_does_not_let_a_wrong_file_focal_in(tmp_path, monkeypatch):
    """On both sides of the comparison it made any held focal length fit as well as the free one."""
    monkeypatch.setattr(sfm_checks, "MIN_RISE", 1e9)  # nothing counts as determined
    assert judged(tmp_path, scene(BEHIND), {1: F * 2})["state"] == "undetermined"
    assert judged(tmp_path, scene(BEHIND), {1: F})["state"] == "from-prior"


def test_one_weakly_tied_photograph_does_not_decide_the_focal_length(tmp_path):
    """It alone made the covariance singular, so the model was called undetermined."""
    got = judged(tmp_path, with_a_photograph_of_two_points(scene()))
    assert got["state"] == "determined" and got["relative_uncertainty"] is not None
