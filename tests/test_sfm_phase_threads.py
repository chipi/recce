"""Each sub-step of the camera solve has its own threads and memory need: what extraction's or
guided matching's memory allows does not slow the rest."""

import pycolmap
import pytest
from PIL import Image

from recon import sfm, sfm_pairs
from recon.preview import compute
from recon.stages import memory

PIXELS = 3200 * 2400


class StopError(Exception):
    pass


def test_the_need_is_the_largest_phase_not_their_sum():
    extraction, mapping = memory.sfm_extract_gb(PIXELS, 1), memory.sfm_mapping_gb(1294)
    assert memory.sfm_gb(1294, PIXELS, 1) == mapping > extraction
    assert memory.sfm_gb(40, PIXELS, 1) == extraction > memory.sfm_mapping_gb(40)


def test_the_photographs_do_not_take_threads_from_extraction():
    """1,294 photographs on a 24 GB node had 2 threads for the whole solve."""
    few = memory.sfm_threads(24, 40, PIXELS, 16)
    assert memory.sfm_threads(24, 1294, PIXELS, 16) == few >= 8


def test_no_extraction_threads_where_mapping_does_not_fit():
    assert memory.sfm_mapping_gb(3000) > 24
    assert memory.sfm_threads(24, 3000, PIXELS, 16) == 0
    assert memory.sfm_side_that_fits(24, 3000) == 0


# Photographs and the peak of placing them, GB: alone from a finished database, and the two that
# were measured inside a whole solve.
ALONE = [
    (38, 0.40),
    (40, 0.54),
    (100, 0.59),
    (143, 0.64),
    (200, 1.08),
    (228, 1.50),
    (400, 2.00),
    (800, 3.33),
]
WHOLE = [(38, 0.86), (1294, 8.8)]


@pytest.mark.parametrize(("photos", "peak"), ALONE + WHOLE)
def test_what_mapping_is_planned_with_covers_every_measured_set(photos, peak):
    assert memory.USABLE * memory.sfm_mapping_gb(photos) > 1.1 * peak


def test_a_set_of_2239_photographs_fits_a_node_of_24_gb():
    assert memory.sfm_threads(24, 2239, PIXELS, 16) >= 8


def _mocked(monkeypatch, seen: dict) -> None:
    def record(name, result=None):
        return lambda *a, **kw: seen.__setitem__(name, kw["threads"]) or result

    def extract(*a, **kw):
        seen["extraction"] = kw["extraction_options"].num_threads

    def match(*a, **kw):
        seen["matching"] = kw["matching_options"].num_threads

    def vocabulary(database, tree, threads=1):
        seen["vocabulary"] = threads
        return True

    def mapping(*a, **kw):
        seen["mapping"] = kw["options"].num_threads
        raise StopError

    monkeypatch.setattr(compute, "_current", compute.Compute(threads=16, gpu=False))
    monkeypatch.setattr(memory, "guided_threads", lambda *a: 2)
    monkeypatch.setattr(pycolmap, "extract_features", extract)
    monkeypatch.setattr(pycolmap, "match_image_pairs", match)
    monkeypatch.setattr(pycolmap, "incremental_mapping", mapping)
    monkeypatch.setattr(sfm_pairs, "build_vocabulary", vocabulary)
    monkeypatch.setattr(sfm_pairs, "retrieval_pairs", record("retrieval", set()))


EACH = {"extraction": 5, "matching": 2, "vocabulary": 16, "retrieval": 16, "mapping": 16}


def test_each_step_of_a_solve_from_photographs_has_its_own_threads(tmp_path, monkeypatch):
    seen: dict = {}
    _mocked(monkeypatch, seen)
    Image.new("RGB", (64, 48)).save(tmp_path / "a.jpg")
    with pytest.raises(StopError):
        sfm.build_from_images(
            [tmp_path / "a.jpg"] * 3, tmp_path / "m", matching="retrieval", allowed_gb=24,
            extract_threads=5,
        )  # fmt: skip
    assert seen == EACH


def test_each_step_of_the_photographs_without_poses_has_its_own_threads(tmp_path, monkeypatch):
    seen: dict = {}
    _mocked(monkeypatch, seen)
    Image.new("RGB", (64, 48)).save(tmp_path / "a.jpg")
    (tmp_path / "images").mkdir()
    with pytest.raises(StopError):
        sfm._register_loose(
            pycolmap.Reconstruction(), tmp_path, [],
            [("b.jpg", tmp_path / "a.jpg", None), ("c.jpg", tmp_path / "a.jpg", None)],
            features=8000, threads=16, extract_threads=5, max_image_size=None, match_minutes=0,
            camera_model=None, allowed_gb=24, sift="standard",
        )  # fmt: skip
    assert seen == EACH


def test_the_node_that_cannot_match_guided_matches_on_all_its_threads(tmp_path):
    matching, said = sfm._matching_options(
        tmp_path / "none.db", 16, compute.Compute(threads=16, gpu=False), None, "off"
    )
    assert (matching.num_threads, said) == (16, {"guided": False, "threads": 16})


def test_a_solve_reports_the_threads_of_each_phase():
    ran = {"database": "made", "threads": 2}
    assert sfm._threads_said(5, ran, 16) == {"extraction": 5, "matching": 2, "mapping": 16}
    kept = {"database": "reused", "threads": 4}
    assert sfm._threads_said(5, kept, 16) == {"mapping": 16}


def test_a_square_photograph_is_not_advised_a_size_it_already_has():
    side = memory.sfm_side_that_fits(4, 3, aspect=1.0)
    assert side < 3200 and memory.sfm_extract_gb(side * side, 1) <= 4


def test_undistortion_takes_the_threads_that_fit_beside_the_model():
    assert memory.undistort_threads(24, 40, PIXELS, 16) == 16
    room = memory.sfm_mapping_gb(100) + 3.5 * 8 * PIXELS / 1e9 / memory.USABLE
    assert memory.undistort_threads(room, 100, PIXELS, 16) == 3
    assert memory.undistort_threads(memory.sfm_mapping_gb(100), 100, PIXELS, 16) == 1


def test_a_solve_undistorts_at_the_photographs_own_size():
    rec = pycolmap.Reconstruction()
    rec.add_camera(
        pycolmap.Camera(
            camera_id=1, model="PINHOLE", width=6400, height=4800, params=[5000, 5000, 3200, 2400]
        )
    )
    assert sfm._undistort_threads(rec, 16, None) == 16
    allowed = memory.sfm_mapping_gb(0) + 2.5 * 8 * 6400 * 4800 / 1e9 / memory.USABLE
    assert sfm._undistort_threads(rec, 16, allowed) == 2
