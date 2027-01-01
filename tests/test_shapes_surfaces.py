"""Which surface is counted: the one the outline's corners were clicked on (ADR-0054)."""

import math

import numpy as np
import pytest

from recon.shapes.area import area
from recon.shapes.figure import Size
from recon.shapes.mesh import mesh_of
from recon.shapes.volume import volume
from test_shapes_bodies import grid, join, square

EXACT = Size(1.0, 0.0)
GROUND = grid(-1, 5, -1, 5, 120)
AROUND = square(0, 4, 0, 4)
# Flat, 0.8 above half of the outline, reaching past its edge, joined to nothing.
ROOF = grid(2, 4.5, -0.5, 4.5, 40, height=lambda x, y: 0.0 * x + 0.8)


def vol(mesh, corners=AROUND, **more):
    return volume(mesh, corners, EXACT, sigma=more.pop("sigma", 0.0), **more)


def test_a_roof_over_level_ground_is_not_a_heap():
    got = vol(join(GROUND, ROOF))
    assert got.above.raw == pytest.approx(0.0, abs=1e-6)
    assert "another_surface" in got.reasons
    assert got.twice_share == 0.0


def test_a_roof_is_not_counted_in_an_area_either():
    got = area(join(GROUND, ROOF), AROUND, EXACT, sigma=0.0)
    assert got.surface.raw == pytest.approx(16.0, rel=1e-6)
    assert "another_surface" in got.reasons


def test_a_rock_behind_and_above_the_outline_is_left_out():
    heap = grid(-1, 5, -1, 5, 240, height=lambda x, y: np.exp(-((x - 2) ** 2 + (y - 2) ** 2) / 0.5))
    rock = grid(1, 3, 2.5, 3.5, 10, height=lambda x, y: 2.0 + 0.2 * x)
    alone = vol(heap).above.raw
    got = vol(join(heap, rock))
    assert got.above.raw == pytest.approx(alone, rel=1e-6)
    assert "another_surface" in got.reasons


def test_a_surface_joined_to_the_ground_that_lies_over_itself_is_said():
    """A roof on a post: one surface, twice over the same ground."""
    post = GROUND.vertices[np.argmin(np.linalg.norm(GROUND.vertices - [3, 2, 0], axis=1))]
    roof = grid(2, 4.5, -0.5, 4.5, 40, height=lambda x, y: 0.0 * x + 0.8)
    top = roof.vertices[np.argmin(np.linalg.norm(roof.vertices - [3, 2, 0.8], axis=1))]
    both = join(GROUND, roof)
    a = int(np.argmin(np.linalg.norm(both.vertices - post, axis=1)))
    b = int(np.argmin(np.linalg.norm(both.vertices - top, axis=1)))
    beside = int(np.argmin(np.linalg.norm(both.vertices - [*(post[:1] + 0.05), *post[1:]], axis=1)))
    joined = mesh_of(both.vertices, np.vstack([both.triangles, [[a, beside, b]]]))
    got = vol(joined)
    assert got.twice_share == pytest.approx(0.5, abs=0.05)
    assert "surfaces_overlap" in got.reasons


def test_ground_in_pieces_without_the_clicked_one_is_not_taken_for_it():
    """A roof over ground that was not reconstructed: nothing under it says what it is."""
    centre = GROUND.vertices[GROUND.triangles].mean(axis=1)
    open_ = mesh_of(GROUND.vertices, GROUND.triangles[centre[:, 0] < 2])
    got = vol(join(open_, ROOF))
    assert got.above.raw == pytest.approx(0.0, abs=1e-6)
    assert got.unjoined_share == pytest.approx(0.5, abs=0.03)
    assert got.empty_share == pytest.approx(0.5, abs=0.03)
    assert "not_joined" in got.reasons


def test_ground_clicked_on_both_sides_of_a_crack_is_all_counted():
    centre = GROUND.vertices[GROUND.triangles].mean(axis=1)
    cracked = mesh_of(GROUND.vertices, GROUND.triangles[np.abs(centre[:, 0] - 2) > 0.05])
    got = vol(cracked)
    assert got.unjoined_share == 0.0
    assert got.empty_share < 0.04


def test_corners_that_are_on_no_surface_are_said():
    lifted = square(0, 4, 0, 4, z=0.4)
    got = vol(join(GROUND, ROOF), lifted)
    assert "joined_unsure" in got.reasons
    assert got.above.raw == pytest.approx(0.0, abs=1e-6)


def test_what_was_counted_comes_back_to_be_drawn():
    got = vol(join(GROUND, ROOF))
    drawn = got.drawn
    assert drawn["nx"] <= 128 and drawn["ny"] <= 128
    assert drawn["normal"] == pytest.approx([0, 0, 1]) and drawn["band"] == pytest.approx(got.band)
    heights = [h for _, _, run in drawn["counted"] for h in run]
    assert max(map(abs, heights)) < 1e-6  # the ground's, not the roof's
    assert len(heights) * drawn["cell"] ** 2 == pytest.approx(16.0, rel=0.05)


def test_the_widest_hole_against_the_outline():
    centre = GROUND.vertices[GROUND.triangles].mean(axis=1)

    def cut(side):
        hole = (np.abs(centre[:, 0] - 2) < side / 2) & (np.abs(centre[:, 1] - 2) < side / 2)
        return mesh_of(GROUND.vertices, GROUND.triangles[~hole])

    assert vol(cut(1.0)).widest_hole == pytest.approx(0.25, abs=0.02)
    assert vol(cut(2.0)).widest_hole == pytest.approx(0.5, abs=0.02)
    assert vol(GROUND).widest_hole == 0.0


def test_a_rim_of_a_sphere_cap_is_still_exact():
    from test_shapes_bodies import sphere

    turn = np.linspace(0, 2 * math.pi, 256, endpoint=False)
    rim = np.column_stack(
        [math.sqrt(0.75) * np.cos(turn), math.sqrt(0.75) * np.sin(turn), np.full(256, 0.5)]
    )
    got = vol(sphere(), rim)
    assert got.above.raw == pytest.approx(math.pi * 0.25 * 2.5 / 3, rel=0.01)
    assert got.twice_share == 0.0 and got.unjoined_share == 0.0
