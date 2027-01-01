import math

import numpy as np
import pytest

from recon.shapes import RefusedError
from recon.shapes.area import area
from recon.shapes.figure import Size
from recon.shapes.mesh import mesh_of
from test_shapes_bodies import cube, grid, join, sphere, square

EXACT = Size(1.0, 0.0)
SHEET = grid(-1, 3, -1, 3, 80)
TWO = square(0, 2, 0, 2)


def measured(mesh, corners, **more):
    return area(mesh, corners, EXACT, sigma=more.pop("sigma", 0.0), **more)


def test_a_square_cut_out_of_a_sheet_clips_the_triangles():
    # Corners that lie between the sheet's lines.
    got = measured(SHEET, square(0.013, 1.487, 0.021, 1.333))
    assert got.surface.raw == pytest.approx(1.474 * 1.312, rel=1e-6)
    assert got.seen.raw == pytest.approx(1.474 * 1.312, rel=1e-6)
    assert got.no_surface_share == 0.0
    assert got.reasons == ()


def test_which_way_round_the_corners_go_does_not_matter():
    a = measured(SHEET, TWO)
    b = measured(SHEET, TWO[::-1])
    closed = measured(SHEET, np.vstack([TWO, TWO[:1]]))
    assert a.surface.raw == pytest.approx(b.surface.raw) == pytest.approx(closed.surface.raw)
    assert a.surface.raw == pytest.approx(4.0)


def test_a_concave_outline():
    ell = [[0, 0, 0], [2, 0, 0], [2, 1, 0], [1, 1, 0], [1, 2, 0], [0, 2, 0]]
    assert measured(SHEET, ell).surface.raw == pytest.approx(3.0, rel=1e-6)


def test_a_slope_is_larger_on_its_surface_than_seen_from_above():
    slope = grid(-1, 3, -1, 3, 80, height=lambda x, y: x)
    corners = [[0, 0, 0], [2, 0, 2], [2, 2, 2], [0, 2, 0]]
    got = measured(slope, corners)
    assert got.surface.raw == pytest.approx(4 * math.sqrt(2), rel=1e-6)
    assert got.seen.raw == pytest.approx(4.0, rel=1e-3)
    sideways = measured(slope, corners, seen_along=(1, 0, 0))
    assert sideways.seen.raw == pytest.approx(4.0, rel=1e-3)


def test_the_face_of_a_cube_without_its_sides():
    got = measured(cube(), square(0, 1, 0, 1, z=1.0))
    assert got.surface.raw == pytest.approx(1.0, rel=1e-6)


def test_a_sphere_cap():
    turn = np.linspace(0, 2 * math.pi, 256, endpoint=False)
    rim = np.column_stack(
        [math.sqrt(0.75) * np.cos(turn), math.sqrt(0.75) * np.sin(turn), np.full(256, 0.5)]
    )
    got = measured(sphere(), rim)
    assert got.surface.raw == pytest.approx(2 * math.pi * 0.5, rel=0.005)
    assert got.seen.raw == pytest.approx(math.pi * 0.75, rel=0.005)


def test_a_sheet_behind_is_not_counted_and_a_near_one_is_said():
    far = join(SHEET, grid(-1, 3, -1, 3, 20, height=lambda x, y: x * 0 - 5))
    got = measured(far, TWO)
    assert got.surface.raw == pytest.approx(4.0)
    assert "another_surface" not in got.reasons
    near = join(SHEET, grid(-1, 3, -1, 3, 20, height=lambda x, y: x * 0 - 0.5))
    got = measured(near, TWO)
    assert got.surface.raw == pytest.approx(4.0)
    assert got.seen.raw == pytest.approx(4.0)
    assert "another_surface" in got.reasons
    assert measured(near, TWO, band=0.2).surface.raw == pytest.approx(4.0)


def test_a_floater_is_dropped_and_a_large_separate_piece_is_another_surface():
    speck = grid(0.5, 0.6, 0.5, 0.6, 2, height=lambda x, y: x * 0 + 0.4)
    got = measured(join(SHEET, speck), TWO)
    assert got.surface.raw == pytest.approx(4.0)
    assert got.dropped == pytest.approx(0.01)
    assert "floaters_dropped" in got.reasons
    slab = grid(0.5, 1.0, 0.5, 1.0, 4, height=lambda x, y: x * 0 + 0.4)
    got = measured(join(SHEET, slab), TWO)
    assert got.surface.raw == pytest.approx(4.0)
    assert "another_surface" in got.reasons and got.dropped == 0.0


def test_a_hole_is_counted():
    centre = SHEET.vertices[SHEET.triangles].mean(axis=1)
    inside = (abs(centre[:, 0] - 1) < 0.5) & (abs(centre[:, 1] - 1) < 0.5)
    holed = mesh_of(SHEET.vertices, SHEET.triangles[~inside])
    got = measured(holed, TWO)
    assert got.surface.raw == pytest.approx(3.0, rel=1e-6)
    assert got.no_surface_share == pytest.approx(0.25, abs=0.003)
    assert "holes" in got.reasons


def test_the_same_body_at_two_finenesses():
    rim = square(-0.5, 0.5, -0.5, 0.5, z=math.sqrt(0.5))
    coarse = measured(sphere(level=4), rim).surface.raw
    fine = measured(sphere(level=7), rim).surface.raw
    assert fine == pytest.approx(coarse, rel=0.01)


@pytest.mark.parametrize(
    ("noise", "rough"), [(0.0, False), (0.0005, False), (0.002, False), (0.01, True)]
)
def test_noise_grows_the_area_and_the_coarsened_copy_shows_it(noise, rough):
    rng = np.random.default_rng(3)
    noisy = grid(-1, 3, -1, 3, 400, height=lambda x, y: rng.normal(0, noise, x.shape))
    got = measured(noisy, TWO)
    assert ("rough_surface" in got.reasons) == rough
    if rough:
        assert got.surface.raw > 1.5 * got.coarse.raw
        assert got.coarse.raw < 4.3
    else:
        assert got.surface.raw == pytest.approx(got.coarse.raw, rel=0.1)


@pytest.mark.parametrize(
    ("corners", "code"),
    [
        ([[0, 0, 0], [2, 2, 0], [2, 0, 0], [0, 2, 0]], "outline_crosses"),
        ([[0, 0, 0], [2, 0, 0], [2, 2, 0], [0.5, -1, 0]], "outline_crosses"),
        ([[0, 0, 0], [1, 0, 0]], "too_few_spots"),
        ([[0, 0, 0], [1, 0, 0], [2, 0, 0]], "in_a_line"),
        ([[math.nan, 0, 0]] * 3, "not_finite"),
        (np.zeros((1_000_000, 3)), "too_many_spots"),
        (square(10, 12, 10, 12), "no_surface"),
        (square(0, 2, 0, 2, z=9), "no_surface"),
    ],
)
def test_outlines_that_give_no_area_are_refused(corners, code):
    with pytest.raises(RefusedError) as refused:
        measured(SHEET, corners)
    assert refused.value.code == code


def test_hostile_numbers_for_the_band():
    for band in (0.0, -1.0, math.nan, math.inf):
        with pytest.raises(RefusedError) as refused:
            measured(SHEET, TWO, band=band)
        assert refused.value.code == "bad_band"


def test_coverage_of_an_area():
    rng = np.random.default_rng(4)
    flat = grid(-1, 3, -1, 3, 16)
    held, trials = 0, 500
    for _ in range(trials):
        corners = TWO + rng.normal(0, 0.01, (4, 3))
        size = Size(1 + rng.normal(0, 0.005), 0.005)
        got = area(flat, corners, size, sigma=0.01, cells=2_000)
        held += abs(got.surface.raw - 4.0) <= 2 * got.surface.raw_sigma
    assert 0.93 * trials <= held <= 0.99 * trials, held / trials


def test_relief_under_the_corners_is_not_taken_for_picking():
    saddle = grid(-1, 3, -1, 3, 80, height=lambda x, y: 0.2 * (x - 1) * (y - 1))
    corners = [[0, 0, 0.2], [2, 0, -0.2], [2, 2, 0.2], [0, 2, -0.2]]
    got = area(saddle, corners, EXACT, sigma=0.01)
    assert "spots_not_flat" in got.reasons
    ratio = got.surface.raw / 4
    assert got.surface.raw_sigma == pytest.approx(ratio * 0.01 * 2 * math.sqrt(2), rel=0.05)
