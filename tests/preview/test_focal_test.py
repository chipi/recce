"""The focal length test (recon.sfm_checks.determine_focal) on made-up models: exact points,
six cameras on a line looking at them, half a pixel of noise. No photographs, no matching."""

from types import SimpleNamespace

import numpy as np
import pycolmap
import pytest

from recon import sfm_checks

F, W, H = 800.0, 1000, 750
# So far off that the two ends of the camera line hardly differ: held wrong, they end up behind.
# Not farther: at 4,000 one seed in three lost every re-fit, on a Mac and on Linux alike
# (2026-12-28); at 1,000 three seeds in three are determined on both.
FAR = [[x, 0.0, 1000.0] for x in (-250.0, -80.0, 80.0, 250.0)]
# The scene the collapse was seen on, kept for the test that replays it.
KNIFE_EDGE = [[x, 0.0, 4000.0] for x in (-1000.0, -320.0, 320.0, 1000.0)]
BEHIND = [[0.3, 0.2, -3.0]]


def scene(extra=(), seed=0, flat=False) -> pycolmap.Reconstruction:
    rng = np.random.default_rng(seed)
    camera = pycolmap.Camera.create_from_model_name(1, "SIMPLE_RADIAL", F, W, H)
    rec = pycolmap.Reconstruction()
    rec.add_camera_with_trivial_rig(camera)
    near = rng.uniform([-2, -1.5, 5], [2, 1.5, 8], (200, 3))
    if flat:
        near[:, 2] = 6.5
    points = np.vstack([near, *([extra] if len(extra) else [])])
    for i, x in enumerate(np.linspace(-1.5, 1.5, 6), 1):
        centre = np.array([x, 0.2 * np.sin(3 * x), 0.0])
        z = np.array([x, centre[1], 6.5] if flat else [0, 0, 6.5]) - centre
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


def flat_scene() -> pycolmap.Reconstruction:
    return scene(flat=True)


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


def tied_by_a_line_of_points(rec: pycolmap.Reconstruction) -> pycolmap.Reconstruction:
    """A seventh photograph whose only points lie on one line (the five of `LINE`): it may turn
    about that line, one unknown that nothing holds."""
    pose = rec.image(3).cam_from_world()
    ids = sorted(rec.points3D)[-len(LINE) :]
    xy = np.array([rec.cameras[1].img_from_cam(pose * rec.point3D(i).xyz) for i in ids])
    image = pycolmap.Image(name="7.jpg", keypoints=xy, camera_id=1, image_id=7)
    rec.add_image_with_trivial_frame(image, pose)
    for j, i in enumerate(ids):
        rec.add_observation(i, pycolmap.TrackElement(7, j))
    return rec


def with_a_lone_picture_of_a_wall(rec: pycolmap.Reconstruction) -> pycolmap.Reconstruction:
    """A stray with its own lens, square on to a flat patch: its focal length and its distance
    trade against each other, whatever the other photographs hold."""
    camera = pycolmap.Camera.create_from_model_name(2, "SIMPLE_RADIAL", 2000.0, W, H)
    rec.add_camera_with_trivial_rig(camera)
    pose = pycolmap.Rigid3d()
    wall = [i for i in sorted(rec.points3D) if rec.point3D(i).xyz[2] == 6.5]
    xy = np.array([camera.img_from_cam(pose * rec.point3D(i).xyz) for i in wall])
    image = pycolmap.Image(name="8.jpg", keypoints=xy, camera_id=2, image_id=8)
    rec.add_image_with_trivial_frame(image, pose)
    for j, i in enumerate(wall):
        rec.add_observation(i, pycolmap.TrackElement(8, j))
    return rec


LINE = [[x, 0.1, 6.5] for x in np.linspace(-1, 1, 5)]
WALL = [[x, y, 6.5] for x in np.linspace(-1, 1, 6) for y in np.linspace(-0.7, 0.7, 5)]


def test_a_photograph_that_its_few_points_cannot_place_does_not_decide(tmp_path):
    """It left one unknown free, and no covariance was computed: seen on a 143 photograph set,
    where the sample of points left a few photographs with 3 to 8, in 11 of 20 seeds."""
    got = judged(tmp_path, tied_by_a_line_of_points(scene(LINE)))
    assert got["state"] == "determined" and got["relative_uncertainty"] < 0.05


def test_a_stray_picture_with_its_own_lens_does_not_decide(tmp_path):
    got = judged(tmp_path, with_a_lone_picture_of_a_wall(scene(WALL)))
    assert got["state"] == "determined" and got["relative_uncertainty"] < 0.05


def test_a_loose_focal_length_stays_loose_beside_such_photographs(tmp_path):
    """Cameras side by side, square on to one wall: nothing holds the focal length."""
    rec = with_a_lone_picture_of_a_wall(tied_by_a_line_of_points(scene(LINE, flat=True)))
    got = judged(tmp_path, rec)
    assert got["state"] == "undetermined"
    assert got["relative_uncertainty"] is None or got["relative_uncertainty"] > 0.05


def collapsing_at(monkeypatch, *factors):
    """A re-fit with the focal length held at any of `factors` times the true one ends with all
    but a few points behind the cameras, as a solver that has lost its way leaves them. Made to
    happen: which start does it by itself depends on the machine's arithmetic."""
    real = sfm_checks._adjuster

    def adjuster(rec, focal, threads, *held):
        made = real(rec, focal, threads, *held)
        at = rec.cameras[1].params[0] / F
        if focal or not any(abs(at - f) < 1e-6 for f in factors):
            return made

        def solve():
            made.solve()
            for i in sorted(rec.points3D)[:190]:
                rec.point3D(i).xyz = rec.point3D(i).xyz * [1, 1, -1]

        return SimpleNamespace(solve=solve)

    monkeypatch.setattr(sfm_checks, "_adjuster", adjuster)


@pytest.mark.parametrize(("lost", "sound"), [(0.8, 1), (1.25, 0)])
def test_a_collapsed_refit_is_not_used(tmp_path, monkeypatch, lost, sound):
    """Its mean is that of the few points it left in front: a rise of 7.8 or -1.0 was seen."""
    rises = sfm_checks._rises(scene(BEHIND), tmp_path / "work", 2)[0]
    assert abs(rises[0] - rises[1]) > 0.01  # else the test cannot tell which was used
    collapsing_at(monkeypatch, lost)
    got = judged(tmp_path, scene(BEHIND))
    assert got["state"] == "determined" and got["refits_failed"] == 1
    assert got["error_rise"] == pytest.approx(rises[sound], abs=0.003)
    assert got["points_left_out"] == 1


@pytest.mark.parametrize("lost", [(0.8, 1.25), (1.0,)], ids=["both held wrong", "the baseline"])
def test_with_no_sound_refit_the_rise_is_unknown(tmp_path, monkeypatch, lost):
    collapsing_at(monkeypatch, *lost)
    got = judged(tmp_path, scene(BEHIND))
    assert got["state"] == "undetermined" and got["refits_failed"] == 2
    assert got["error_rise"] is None and got["points_left_out"] <= 1
    # Not the true one to the last digit, which the made-up collapse would take for the baseline.
    assert judged(tmp_path, scene(BEHIND), {1: F * 1.001})["state"] == "from-prior"


def test_a_collapsed_fit_of_the_file_focal_is_refused_and_not_counted(tmp_path, monkeypatch):
    monkeypatch.setattr(sfm_checks, "MIN_RISE", 1e9)  # nothing counts as determined
    collapsing_at(monkeypatch, 1.02)
    got = judged(tmp_path, scene(), {1: F * 1.02})
    assert got["state"] == "undetermined" and got["points_left_out"] == 0


def test_the_collapse_as_it_was_seen(tmp_path):
    """The far points' scene with its start moved by a millionth: on one Mac the re-fit at 0.8
    then lost 201 of its 204 points and the rise read 7.8; CI's Linux did so unmoved."""
    rec = scene(KNIFE_EDGE)
    rng = np.random.default_rng(1)
    for i in rec.points3D:
        rec.point3D(i).xyz = rec.point3D(i).xyz * (1 + 1e-6 * rng.standard_normal(3))
    got = judged(tmp_path, rec)
    assert got["state"] == "determined" and got["error_rise"] < 2
    assert got["points_left_out"] <= len(KNIFE_EDGE)


def long_scene(cameras=40, points=4000, reach=1.2, seed=0) -> pycolmap.Reconstruction:
    """A walk past a wall: each photograph sees only the points near it, as in a video."""
    rng = np.random.default_rng(seed)
    camera = pycolmap.Camera.create_from_model_name(1, "SIMPLE_RADIAL", F, W, H)
    rec = pycolmap.Reconstruction()
    rec.add_camera_with_trivial_rig(camera)
    xs = np.linspace(-10, 10, cameras)
    cloud = rng.uniform([-11, -1.5, 3], [11, 1.5, 8], (points, 3))
    seen_by: dict[int, list[tuple[int, int]]] = {}
    for i, x in enumerate(xs, 1):
        centre = np.array([x, 0.2 * np.sin(3 * x), 0.8 * np.sin(1.3 * x)])
        turn = pycolmap.Rotation3d(np.array([0.0, 0.3 * np.sin(1.7 * x), 0.0]))
        pose = pycolmap.Rigid3d(turn, -(turn.matrix() @ centre))
        mine = [j for j, p in enumerate(cloud) if abs(p[0] - x) < reach]
        xy = np.array([camera.img_from_cam(pose * cloud[j]) for j in mine])
        xy += rng.normal(0, 0.5, xy.shape)
        image = pycolmap.Image(name=f"{i}.jpg", keypoints=xy, camera_id=1, image_id=i)
        rec.add_image_with_trivial_frame(image, pose)
        for k, j in enumerate(mine):
            seen_by.setdefault(j, []).append((i, k))
    for j, seen in seen_by.items():
        if len(seen) >= 2:
            track = pycolmap.Track()
            for i, k in seen:
                track.add_element(i, k)
            rec.add_point3D(cloud[j], track)
    return rec


def test_a_long_set_is_not_starved_by_the_sample(tmp_path, monkeypatch):
    """Listening station, 424 video frames: 5,000 points drawn from 135,627 left photographs with
    none, the covariance was singular and a focal length that repeated to 0.05% in four passes
    read undetermined (2026-12-28)."""
    monkeypatch.setattr(sfm_checks, "MAX_TEST_POINTS", 60)
    got = judged(tmp_path, long_scene())
    assert got["relative_uncertainty"] is not None
    assert got["state"] == "determined"
