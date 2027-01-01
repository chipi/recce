import math

import numpy as np
import pytest

from recon.shapes import RefusedError
from recon.shapes.figure import Size
from recon.shapes.lines import (
    angle_between,
    angle_to_up,
    height_above_plane,
    height_above_spot,
    path,
)
from recon.shapes.plane import fit_plane

EXACT = Size(1.0, 0.0)
FLOOR = [[0, 0, 0], [4, 0, 0], [4, 3, 0], [0, 3, 0]]


def test_path_is_the_sum_of_its_straight_pieces():
    got = path([[0, 0, 0], [3, 0, 0], [3, 4, 0], [3, 4, 12]], Size(2.0, 0.01), 0.0)
    assert got.raw == pytest.approx(38.0)
    assert got.raw_sigma == pytest.approx(0.38)  # one size error for all pieces, not /sqrt(3)


def test_picking_of_a_straight_path_is_that_of_its_ends():
    straight = path([[x, 0, 0] for x in range(11)], EXACT, 0.01)
    assert straight.raw_sigma == pytest.approx(0.01 * math.sqrt(2))
    bent = path([[0, 0, 0], [5, 0, 0], [5, 5, 0]], EXACT, 0.01)
    assert bent.raw_sigma == pytest.approx(0.01 * math.sqrt(4))  # the corner moves both pieces


def test_picking_not_given_is_assumed_and_said():
    got = path([[0, 0, 0], [10, 0, 0]], EXACT, None)
    assert got.raw_sigma == pytest.approx(0.05 * math.sqrt(2))
    assert "picking_assumed" in got.reasons


def test_height_above_a_plane_and_below_it():
    assert height_above_plane([1, 1, 2.5], FLOOR, EXACT, 0.0).raw == pytest.approx(2.5)
    assert height_above_plane([1, 1, -2], FLOOR[::-1], EXACT, 0.0).raw == pytest.approx(-2.0)


def test_height_above_a_slope_is_taken_square_to_it():
    slope = [[0, 0, 0], [1, 0, 1], [0, 1, 0], [1, 1, 1]]
    got = height_above_plane([0, 0, 1], slope, EXACT, 0.0)
    assert got.raw == pytest.approx(1 / math.sqrt(2))


def test_spots_that_do_not_lie_flat_are_said():
    rough = [[0, 0, 0], [4, 0, 0], [4, 4, 0], [0, 4, 0], [2, 2, 1.0]]
    got = height_above_plane([1, 1, 2], rough, EXACT, 0.01)
    assert "spots_not_flat" in got.reasons
    assert got.raw_sigma > 0.1


def test_height_above_one_spot_has_the_ups_own_error():
    got = height_above_spot([10, 0, 3], [0, 0, 0], EXACT, 0.0, up_degrees=1.0)
    assert got.raw == pytest.approx(3.0)
    assert got.raw_sigma == pytest.approx(math.radians(1.0) * 10)
    unknown = height_above_spot([10, 0, 3], [0, 0, 0], EXACT, 0.01)
    assert unknown.uncertainty is None
    assert "up_unknown" in unknown.reasons


def test_angles():
    slope = [[0, 0, 0], [1, 0, 1], [0, 1, 0], [1, 1, 1]]
    assert angle_to_up(slope, 0.0, up_degrees=0.0).value == 45.0
    wall = [[0, 0, 0], [0, 1, 0], [0, 0, 1]]
    assert angle_to_up(wall, 0.0, up_degrees=0.0).value == 90.0
    assert angle_between(slope, wall, 0.0).value == 45.0
    assert angle_between(FLOOR, FLOOR, 0.001).value == 0.0
    assert angle_to_up(slope, 0.001).uncertainty is None
    assert "near_level" in angle_to_up(FLOOR, 0.01, up_degrees=0.0).reasons


@pytest.mark.parametrize(
    ("spots", "code"),
    [
        ([[0, 0, 0], [1, 0, 0]], "too_few_spots"),
        ([[0, 0, 0], [1, 0, 0], [2, 0, 0]], "in_a_line"),
        ([[0, 0, 0], [1, 0, 0], [2, 0.02, 0]], "in_a_line"),
        ([[1, 1, 1]] * 3, "too_close"),
        ([[0, 0, 0], [0.01, 0, 0], [0, 0.01, 0]], "too_close"),
        ([[0, 0, 0], [1, 0, 0], [0, math.nan, 0]], "not_finite"),
        ([[0, 0], [1, 0], [0, 1]], "bad_points"),
        (np.zeros((1_000_000, 3)), "too_many_spots"),
    ],
)
def test_spots_that_make_no_plane_are_refused(spots, code):
    with pytest.raises(RefusedError) as refused:
        fit_plane(spots, 0.01)
    assert refused.value.code == code


def test_hostile_input_to_the_tools():
    for call, code in (
        (lambda: path([[0, 0, 0]], EXACT, 0.1), "too_few_spots"),
        (lambda: path([[1, 1, 1], [1, 1, 1]], EXACT, 0.1), "too_close"),
        (lambda: path([[0, 0, 0], [math.inf, 0, 0]], EXACT, 0.1), "not_finite"),
        (lambda: path([[0, 0, 0], [1, 0, 0]], EXACT, -1.0), "bad_sigma"),
        (lambda: path([[0, 0, 0], [1, 0, 0]], EXACT, math.nan), "bad_sigma"),
        (lambda: height_above_spot([0, 0, 1], [0, 0, 0], EXACT, 0.1, up=(0, 0, 0)), "bad_up"),
        (lambda: path("abc", EXACT, 0.1), "bad_points"),
    ):
        with pytest.raises(RefusedError) as refused:
            call()
        assert refused.value.code == code


# The stated "+-" (2 sigma) holds the truth 93 to 99 times in 100 ---------------------------------

TRIALS = 2000


def _coverage(measure, truth, clean, sigma, factor=2.0, relative=0.01):
    rng = np.random.default_rng(1)
    raw = shown = 0
    for _ in range(TRIALS):
        noisy = [np.asarray(p, float) + rng.normal(0, sigma, np.shape(p)) for p in clean]
        size = Size(factor * (1 + rng.normal(0, relative)), relative)
        got = measure(size, *noisy)
        scale = 1.0 if got.unit == "deg" else factor
        off = abs(got.raw - truth * scale)
        raw += off <= 2 * got.raw_sigma
        shown += abs(got.value - truth * scale) <= got.uncertainty
    assert 0.93 * TRIALS <= raw <= 0.99 * TRIALS, raw / TRIALS
    assert shown >= 0.93 * TRIALS, shown / TRIALS


def test_coverage_of_a_path():
    clean = [[[0, 0, 0], [3, 0, 0], [3, 4, 0], [6, 4, 2]]]
    truth = 3 + 4 + math.sqrt(13)
    _coverage(lambda size, p: path(p, size, 0.02), truth, clean, 0.02)


@pytest.mark.parametrize("spots", [3, 4, 9])
def test_coverage_of_a_height_above_a_plane(spots):
    floor = [[0, 0, 0], [4, 0, 0], [0, 3, 0], [4, 3, 0], [2, 0, 0], [0, 1, 0]]
    floor += [[4, 2, 0], [2, 3, 0], [2, 1, 0]]
    _coverage(
        lambda size, p, q: height_above_plane(p, q, size, 0.02),
        2.0,
        [[5, 4, 2], floor[:spots]],
        0.02,
    )


def test_coverage_of_a_height_above_a_spot_with_a_tilted_up():
    rng = np.random.default_rng(2)
    held = 0
    for _ in range(TRIALS):
        tilt = math.radians(rng.normal(0, 0.5))
        up = (math.sin(tilt), 0, math.cos(tilt))
        p, q = np.add(rng.normal(0, 0.02, 3), [8, 0, 3]), rng.normal(0, 0.02, 3)
        got = height_above_spot(p, q, EXACT, 0.02, up=up, up_degrees=0.5)
        held += abs(got.raw - 3) <= 2 * got.raw_sigma
    assert 0.93 * TRIALS <= held <= 0.99 * TRIALS, held / TRIALS


def test_coverage_of_angles():
    slope = [[0, 0, 0], [2, 0, 1], [0, 2, 0], [2, 2, 1]]
    truth = math.degrees(math.atan(0.5))
    _coverage(lambda _, p: angle_to_up(p, 0.01, up_degrees=0.0), truth, [slope], 0.01)
    wall = [[0, 0, 0], [0, 2, 0], [0, 0, 2]]
    _coverage(lambda _, p, q: angle_between(p, q, 0.01), 90 - truth, [slope, wall], 0.01)
