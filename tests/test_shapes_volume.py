import math

import numpy as np
import pytest

from recon.shapes import RefusedError
from recon.shapes.figure import Size
from recon.shapes.volume import volume
from test_shapes_bodies import block_on_floor, grid, join, pyramid, sphere, square

EXACT = Size(1.0, 0.0)
AROUND = square(0.5, 3.5, 0.5, 3.5)


def measured(mesh, corners, **more):
    return volume(mesh, corners, EXACT, sigma=more.pop("sigma", 0.0), **more)


def rim(radius, z, n=256):
    turn = np.linspace(0, 2 * math.pi, n, endpoint=False)
    return np.column_stack([radius * np.cos(turn), radius * np.sin(turn), np.full(n, z)])


def test_a_block_on_a_floor():
    got = measured(block_on_floor(), AROUND)
    assert got.above.raw == pytest.approx(4.0, rel=0.005)
    assert got.below.raw == pytest.approx(0.0, abs=1e-9)
    assert got.above_range == pytest.approx((4.0, 4.0), rel=0.005)
    assert got.empty_cells == 0
    assert got.reasons == ()


def test_the_way_round_and_a_concave_outline():
    ell = np.array([[0, 0, 0], [4, 0, 0], [4, 2, 0], [2, 2, 0], [2, 4, 0], [0, 4, 0]], float)
    for corners in (ell, ell[::-1]):
        assert measured(block_on_floor(), corners).above.raw == pytest.approx(3.0, rel=0.005)


def test_a_pyramid():
    got = measured(pyramid(), square(-1, 1, -1, 1))
    assert got.above.raw == pytest.approx(4 / 3, rel=0.002)


def test_a_cap_of_a_sphere_over_its_plane():
    got = measured(sphere(), rim(math.sqrt(0.75), 0.5))
    assert got.above.raw == pytest.approx(math.pi * 0.25 * 2.5 / 3, rel=0.01)
    assert got.below.raw == pytest.approx(0.0, abs=1e-4)


def test_what_is_dug_out_is_below():
    bowl = grid(-2, 2, -2, 2, 200, height=lambda x, y: -np.sqrt(np.clip(1 - x**2 - y**2, 0, None)))
    got = measured(bowl, rim(1.2, 0.0))
    assert got.below.raw == pytest.approx(2 * math.pi / 3, rel=0.01)
    assert got.above.raw == pytest.approx(0.0, abs=1e-6)


def test_above_and_below_are_kept_apart():
    wave = grid(
        -1, 5, -1, 3, 600, m=400,
        height=lambda x, y: np.where((x > 0) & (x < 4) & (y > 0) & (y < 2),
                                     np.where(x < 2, 0.5, -0.25), 0.0),
    )  # fmt: skip
    got = measured(wave, square(-0.5, 4.5, -0.5, 2.5))
    assert got.above.raw == pytest.approx(2.0, rel=0.01)
    assert got.below.raw == pytest.approx(1.0, rel=0.01)


def test_the_base_is_the_plane_of_the_rim_on_a_slope():
    def heap(x, y):
        return 0.5 * x + np.exp(-((x - 2) ** 2 + (y - 2) ** 2) / (2 * 0.3**2))

    corners = [[0, 0, 0], [4, 0, 2], [4, 4, 2], [0, 4, 0]]
    got = measured(grid(-1, 5, -1, 5, 600, height=heap), corners)
    assert got.above.raw == pytest.approx(2 * math.pi * 0.09, rel=0.01)  # the level one's


def test_a_box_with_a_hole_gives_a_range_that_holds_the_truth():
    holed = block_on_floor(skip=lambda x, y: (abs(x - 2) < 0.5) & (abs(y - 2) < 0.5))
    got = measured(holed, AROUND)
    assert got.above.raw == pytest.approx(3.0, rel=0.01)
    assert got.empty_share == pytest.approx(1 / 9, abs=0.01)
    assert got.above_range == pytest.approx((4.0, 4.0), rel=0.005)  # the block's top round it
    assert "holes" in got.reasons
    # A hole in the block's edge is bordered by the floor too: the range is wide, not a +-.
    edge = block_on_floor(skip=lambda x, y: (abs(x - 1) < 0.3) & (abs(y - 2) < 0.5))
    got = measured(edge, AROUND)
    assert got.above_range[0] < 4.0 < got.above_range[1]
    assert got.above_range[1] - got.above_range[0] > 0.5


def test_a_hole_at_the_rim_may_be_at_the_base():
    half = block_on_floor(skip=lambda x, y: x > 2)
    got = measured(half, AROUND)
    assert got.empty_share == pytest.approx(0.5, abs=0.02)
    assert got.above_range[0] == pytest.approx(got.above.raw, rel=0.01)
    assert got.above_range[1] > 3.9


def test_floaters_do_not_stand_for_the_surface():
    speck = grid(1.5, 1.7, 1.5, 1.7, 2, height=lambda x, y: x * 0 + 1.8)
    got = measured(join(block_on_floor(), speck), AROUND)
    assert got.above.raw == pytest.approx(4.0, rel=0.005)
    assert "floaters_dropped" in got.reasons


def test_halving_the_cell_changes_less_than_a_hundredth():
    for mesh, corners in (
        (sphere(), rim(math.sqrt(0.75), 0.5)),
        (pyramid(), square(-1, 1, -1, 1)),
        (block_on_floor(), AROUND),
    ):
        usual = measured(mesh, corners)
        finer = measured(mesh, corners, cells=1_000_000)
        assert finer.cell == pytest.approx(usual.cell / 2, rel=0.01)
        assert finer.above.raw == pytest.approx(usual.above.raw, rel=0.01)


def test_the_same_body_at_two_finenesses_and_with_noise():
    rng = np.random.default_rng(5)
    corners = rim(math.sqrt(0.75), 0.5)
    truth = measured(sphere(level=7), corners).above.raw
    assert measured(sphere(level=4), corners).above.raw == pytest.approx(truth, rel=0.02)
    for noise, within in ((0.002, 0.01), (0.01, 0.05)):
        ball = sphere(level=6)
        rough = type(ball)(
            ball.vertices + rng.normal(0, noise, ball.vertices.shape), ball.triangles
        )
        assert measured(rough, corners).above.raw == pytest.approx(truth, rel=within)


def test_the_uncertainty_is_the_base_planes_over_the_footprint():
    got = volume(block_on_floor(), AROUND, EXACT, sigma=0.01)
    # Four corners: at their middle the plane is half as unsure as one of them.
    assert got.above.raw_sigma == pytest.approx(0.005 * 4.0, rel=0.35)
    sized = volume(block_on_floor(), AROUND, Size(2.0, 0.02), sigma=0.0)
    assert sized.above.raw == pytest.approx(32.0, rel=0.005)
    assert sized.above.raw_sigma == pytest.approx(3 * 0.02 * sized.above.raw)
    assert sized.above_range == pytest.approx((32.0, 32.0), rel=0.005)


def test_a_rim_that_is_not_flat_is_said():
    saddle = grid(-1, 3, -1, 3, 80, height=lambda x, y: 0.2 * (x - 1) * (y - 1))
    corners = [[0, 0, 0.2], [1, 0, 0], [2, 0, -0.2], [2, 2, 0.2], [0, 2, -0.2]]
    got = volume(saddle, corners, EXACT, sigma=0.01)
    assert "spots_not_flat" in got.reasons


@pytest.mark.parametrize(
    ("corners", "code"),
    [
        ([[0, 0, 0], [2, 2, 0], [2, 0, 0], [0, 2, 0]], "outline_crosses"),
        (square(10, 12, 10, 12), "no_surface"),
        ([[0, 0, 0], [1, 0, 0], [2, 0, 0]], "in_a_line"),
    ],
)
def test_refusals(corners, code):
    with pytest.raises(RefusedError) as refused:
        measured(block_on_floor(), corners)
    assert refused.value.code == code


def test_coverage_of_a_volume():
    # A smooth heap: a block's upright walls move the grid's answer by a cell, which no picking
    # explains (within 1 % at the usual cell, far more at this coarse one).
    rng = np.random.default_rng(6)
    mesh = grid(0, 4, 0, 4, 80, height=lambda x, y: np.exp(-((x - 2) ** 2 + (y - 2) ** 2) / 0.18))
    truth = volume(mesh, AROUND, EXACT, sigma=0.0, cells=2_500).above.raw
    held, trials = 0, 400
    for _ in range(trials):
        corners = AROUND + rng.normal(0, 0.01, (4, 3))
        size = Size(1 + rng.normal(0, 0.003), 0.003)
        got = volume(mesh, corners, size, sigma=0.01, cells=2_500)
        held += abs(got.above.raw - truth) <= 2 * got.above.raw_sigma
    assert 0.93 * trials <= held <= 0.99 * trials, held / trials
