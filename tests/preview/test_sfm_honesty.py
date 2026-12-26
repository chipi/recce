"""What a set of photographs does not determine is said, and what cannot be a model is refused
(review of ec543ce: B1, B3, M2, M4, M5, M8, M9, M10). Synthetic scenes (survey_scene)."""

from pathlib import Path

import numpy as np
import pycolmap
import pytest
import survey_scene as ss

from recon import sfm, sfm_pairs
from recon.stages import STAGES, memory


def _build(folder: Path, images, **kw) -> dict:
    return sfm.build_from_images(images, folder / "model", features=2000, threads=4, **kw)


# B1: the focal length


def test_parallel_views_leave_the_focal_length_undetermined(tmp_path):
    """Twelve photographs straight down: focal 1150 for a true 700, reprojection 0.1 px."""
    got = _build(tmp_path, ss.grid(tmp_path))["focal"]
    assert got["state"] == "undetermined" and got["parallel_views"]


def test_parallel_views_over_uneven_ground_do_not_determine_it_either(tmp_path):
    got = _build(tmp_path, ss.grid(tmp_path, surfaces=ss.BLOCKS))["focal"]
    assert got["state"] == "undetermined"


@pytest.mark.parametrize("tilt", [0.45, 1.2])
def test_tilted_and_oblique_views_determine_it(tmp_path, tilt):
    got = _build(tmp_path, ss.grid(tmp_path, tilt))["focal"]
    assert got["state"] == "determined"
    assert abs(got["pixels"] / ss.FOCAL - 1) < 0.03


def test_an_exif_focal_is_held_where_the_photographs_cannot_check_it(tmp_path):
    got = _build(tmp_path, ss.grid(tmp_path, f35=24))
    assert got["focal"]["state"] == "from-prior"
    assert got["focal"]["pixels"] == pytest.approx(got["focal"]["prior_pixels"], rel=1e-3)


# B3: no baseline


@pytest.mark.parametrize("surfaces", [ss.FLAT, ss.BLOCKS], ids=["flat", "uneven"])
def test_photographs_turned_on_one_spot_are_refused(tmp_path, surfaces):
    with pytest.raises(ValueError, match="taken from one spot"):
        _build(tmp_path, ss.turning(tmp_path, 8.0, surfaces=surfaces))


def test_identical_frames_are_named_as_the_same_picture(tmp_path):
    with pytest.raises(ValueError, match="are the same picture"):
        _build(tmp_path, ss.turning(tmp_path, 0.0, 5))


@pytest.mark.parametrize("surfaces", [ss.FLAT, ss.BLOCKS], ids=["flat", "uneven"])
def test_a_walk_past_a_scene_is_not_refused(tmp_path, surfaces):
    """A wall or a seabed is explained by a homography too; rotation alone does not explain it."""
    got = _build(tmp_path, ss.turning(tmp_path, 0.0, 8, 0.15, surfaces))
    assert got["registered"] >= 6 and "one_spot" not in got


# M2: a housing's port


def test_the_port_sets_where_the_focal_length_starts(tmp_path, monkeypatch):
    monkeypatch.setattr(pycolmap, "match_exhaustive", lambda *a, **k: None)
    monkeypatch.setattr(pycolmap, "incremental_mapping", lambda *a, **k: {})
    images = ss.grid(tmp_path, f35=24)[:4]
    in_air = 24 / np.hypot(36, 24) * np.hypot(ss.W, ss.H)
    ports = (("flat", 1.33, True), ("dome", 1.0, True), ("unknown", 1.15, False))
    for port, factor, prior in ports:
        folder = tmp_path / port
        folder.mkdir()
        with pytest.raises(ValueError, match="no model"):
            _build(folder, images, port=port)
        db = pycolmap.Database.open(folder / "model" / "database.db")
        (camera,) = db.read_all_cameras()
        db.close()
        assert camera.params[0] == pytest.approx(in_air * factor, rel=1e-3)
        assert camera.has_prior_focal_length is prior
        assert camera.model.name == "OPENCV"


# M10: a wide lens that does not name itself


def test_a_wide_lens_that_names_nothing_is_a_fisheye(tmp_path, monkeypatch):
    monkeypatch.setattr(pycolmap, "match_exhaustive", lambda *a, **k: None)
    monkeypatch.setattr(pycolmap, "incremental_mapping", lambda *a, **k: {})
    with pytest.raises(ValueError, match="no model"):
        _build(tmp_path, ss.grid(tmp_path)[:4], wide_lens=True)
    db = pycolmap.Database.open(tmp_path / "model" / "database.db")
    (camera,) = db.read_all_cameras()
    db.close()
    assert camera.model.name == "OPENCV_FISHEYE"
    assert camera.params[0] == pytest.approx(0.5 * ss.W)


# M8: a path too straight to say how the model is turned


def _walk(cross: float, rng):
    """A model in its own frame and the phone's frame it should come back to: 30 cameras along 4 m
    with `cross` metres of sideways wobble, both read with a centimetre of noise."""
    n = 30
    given = np.stack([np.linspace(0, 4, n), rng.normal(0, cross, n), rng.normal(0, cross, n)], 1)
    rotations = [pycolmap.Rotation3d(rng.normal(0, 0.3, 3) * (i > 0)).matrix() for i in range(n)]
    turn = pycolmap.Rotation3d(np.array([0.4, -0.2, 0.9])).matrix()
    refined = (given + rng.normal(0, 0.01, (n, 3))) @ turn * 0.5 + [1, 2, 3]
    own = [r @ turn for r in rotations]
    return refined, own, given, rotations


@pytest.mark.parametrize(
    ("cross", "method"),
    [(0.0, "camera orientations"), (0.005, "camera orientations"), (0.6, "camera centres")],
)
def test_the_phones_frame_does_not_roll_about_a_straight_path(cross, method):
    """A 4 m line with 5 mm of wobble rolled the model up to 37 degrees."""
    for seed in range(6):
        refined, own, given, rotations = _walk(cross, np.random.default_rng(seed))
        sim, used = sfm.to_given_frame(refined, own, given, rotations)
        assert used == method
        got = own[5] @ sim.rotation.matrix().T
        off = np.degrees(np.arccos(np.clip((np.trace(got @ rotations[5].T) - 1) / 2, -1, 1)))
        assert off < 1.0
        assert sim.scale == pytest.approx(2.0, rel=0.02)


def test_cameras_that_did_not_move_give_no_frame():
    rotations = [np.eye(3)] * 4
    sim, used = sfm.to_given_frame(np.zeros((4, 3)), rotations, np.zeros((4, 3)), rotations)
    assert sim is None and used == "none"


# M9: a fisheye made rectilinear stays within the size memory was estimated for


@pytest.mark.parametrize("focal_share", [0.45, 0.33])
def test_undistorting_a_fisheye_stays_within_the_working_size(focal_share):
    camera = pycolmap.Camera.create_from_model_name(
        1, "OPENCV_FISHEYE", focal_share * 2500, 2500, 1875
    )
    out = pycolmap.undistort_camera(sfm.undistortion(2500), camera)
    assert max(out.width, out.height) <= 2500
    lost, detail = sfm.undistortion_cost([camera], sfm.undistortion(2500))
    # What it costs is told: to about 140 degrees detail in the middle, past that its edges.
    assert (lost > 10) is (focal_share < 0.4)
    assert (detail < 0.75) is (focal_share > 0.4)


# M4: the same choices on every node


def test_matching_is_chosen_by_the_task_not_by_the_nodes_threads(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(
        sfm_pairs, "strategy", lambda photos, threads, *a: seen.append(threads) or "exhaustive"
    )
    monkeypatch.setattr(pycolmap, "match_exhaustive", lambda *a, **k: None)
    monkeypatch.setattr(pycolmap, "incremental_mapping", lambda *a, **k: {})
    for threads in (1, 4):
        with pytest.raises(ValueError, match="no model"):
            sfm.build_from_images(
                ss.grid(tmp_path)[:3], tmp_path / f"m{threads}", features=100, threads=threads
            )
    assert seen == [sfm_pairs.NOMINAL_THREADS] * 2


def test_guided_matching_is_part_of_what_the_task_needs():
    stage = STAGES["sfm/colmap"]
    plain = stage.memory_gb(149, 1600, {"features": 8000})
    guided = stage.memory_gb(149, 1600, {"features": 8000, "guided": "required"})
    assert plain < 6 < 10 < guided == pytest.approx(memory.sfm_guided_gb(149, 8000), abs=0.01)


def test_a_node_that_cannot_match_as_asked_sends_the_task_elsewhere(tmp_path):
    from PIL import Image

    Image.new("RGB", (64, 48)).save(tmp_path / "a.jpg")
    with pytest.raises(memory.StageMemoryError, match="guided"):
        sfm.build_from_images(
            [tmp_path / "a.jpg"] * 3, tmp_path / "m", features=8000, allowed_gb=6, guided="required"
        )
