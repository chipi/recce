import math

import numpy as np
import pytest

from recon.shapes import RefusedError
from recon.shapes.figure import Size
from recon.shapes.mesh import mesh_of
from recon.shapes.section import along, plane_through, section
from test_shapes_bodies import cube, grid, join, sphere

EXACT = Size(1.0, 0.0)
HILL = grid(0, 4, -1, 1, 200, height=lambda x, y: np.where(x < 2, x, 4 - x) * 0.75, m=20)


def test_a_circle_of_a_sphere():
    got = section(sphere(level=6), (0, 0, 0.5), (0, 0, 1), EXACT)
    assert len(got.polylines) == 1 and got.closed == (True,)
    line = got.polylines[0]
    length = np.linalg.norm(np.diff(np.vstack([line, line[:1]]), axis=0), axis=1).sum()
    assert length == pytest.approx(2 * math.pi * math.sqrt(0.75), rel=0.002)
    assert got.width.raw == pytest.approx(math.sqrt(3), rel=0.002)
    assert got.height.raw == pytest.approx(math.sqrt(3), rel=0.002)
    assert "plane_level" in got.reasons


def test_an_upright_cut_has_its_width_and_height():
    got = section(cube(2.0), (1, 0, 0), (1, 0, 0), Size(3.0, 0.01))
    assert (got.width.raw, got.height.raw) == pytest.approx((6.0, 6.0))
    assert got.width.raw_sigma == pytest.approx(0.06)
    assert got.closed == (True,)


def test_gaps_are_left_as_gaps():
    centre = HILL.vertices[HILL.triangles].mean(axis=1)
    holed = mesh_of(HILL.vertices, HILL.triangles[abs(centre[:, 0] - 1) > 0.2])
    got = section(holed, (0, 0.013, 0), (0, 1, 0), EXACT)
    assert len(got.polylines) == 2 and got.closed == (False, False)
    assert got.width.raw == pytest.approx(4.0)
    assert got.height.raw == pytest.approx(1.5)
    assert "gaps" in got.reasons


def test_length_along_the_ground_between_two_ends():
    origin, normal = plane_through((0.5, 0, 0.375), (3.5, 0, 0.375))
    got = section(HILL, origin, normal, EXACT)
    found = along(got, (0.5, 0, 0.375), (3.5, 0, 0.375), Size(2.0, 0.01), sigma=0.0)
    assert found.along.raw == pytest.approx(2 * 3 * 1.25)
    assert found.level.raw == pytest.approx(6.0)
    assert found.along.raw_sigma == pytest.approx(0.01 * found.along.raw)
    assert along(got, (3.5, 0, 0.375), (0.5, 0, 0.375), EXACT).along.raw == pytest.approx(3.75)


def test_a_closed_outline_is_followed_the_shorter_way():
    got = section(cube(2.0), (1, 0, 0), (1, 0, 0), EXACT)
    found = along(got, (1, 0, 0.5), (1, 0.5, 0), EXACT, sigma=0.0)
    assert found.along.raw == pytest.approx(1.0)
    assert "shorter_way" in found.reasons


def test_no_length_over_a_gap_and_none_from_off_the_outline():
    centre = HILL.vertices[HILL.triangles].mean(axis=1)
    holed = mesh_of(HILL.vertices, HILL.triangles[abs(centre[:, 0] - 2) > 0.2])
    got = section(holed, (0, 0, 0), (0, 1, 0), EXACT)
    found = along(got, (0.5, 0, 0.375), (3.5, 0, 0.375), EXACT, sigma=0.0)
    assert found.along is None and "gap_between_ends" in found.reasons
    assert found.level.raw == pytest.approx(3.0)
    with pytest.raises(RefusedError) as refused:
        along(got, (0.5, 0, 3), (3.5, 0, 0.375), EXACT)
    assert refused.value.code == "end_off_outline"


def test_a_floaters_outline_does_not_widen_the_figure():
    speck = grid(6, 6.02, -0.01, 0.01, 1, height=lambda x, y: x * 0 + 5)
    got = section(join(HILL, speck), (0, 0, 0), (0, 1, 0), EXACT)
    assert got.width.raw == pytest.approx(4.0)
    assert "floaters_dropped" in got.reasons


@pytest.mark.parametrize(
    ("origin", "normal", "code"),
    [
        ((0, 0, 9), (0, 0, 1), "no_surface"),
        ((0, 0, 0), (0, 0, 0), "bad_plane"),
        ((math.nan, 0, 0), (0, 0, 1), "bad_plane"),
    ],
)
def test_planes_that_give_no_section(origin, normal, code):
    with pytest.raises(RefusedError) as refused:
        section(HILL, origin, normal, EXACT)
    assert refused.value.code == code


def test_ends_one_above_the_other_make_no_upright_plane():
    with pytest.raises(RefusedError) as refused:
        plane_through((1, 1, 0), (1, 1, 3))
    assert refused.value.code == "too_close"
