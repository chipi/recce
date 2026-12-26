"""A place to stand is offered only on floor the photographs saw, reached over floor."""

import numpy as np
import pytest

import test_gap_geometry as t
from recon import surface as surf
from recon.gaps import geometry


def scene(meshes, cameras, mode="phone", missing=lambda p: np.zeros(p.shape[:-1], bool)):
    s = t.fused(meshes, cameras, missing)
    cov = surf.coverage(s.extract(), s.views, 0.05)
    return geometry.Scene(cov.xyz, cov.normal, s.views, mode), cov


def stand(sc, at, normal, kind="few_photos", onward=None):
    got = geometry.viewpoints(sc, kind, np.array(at, float), np.tile(normal, (5, 1)), onward)
    return [np.array(v["position"]) for v in got]


def sweep(xs, ys, z, toward, down=(0.0, -0.8)):
    """A walk that looks ahead and down at each stop."""
    return [((x, y, z), (x + toward[0], y + toward[1], z + dz)) for x in xs for y in ys
            for dz in (-1.4, -0.6)]  # fmt: skip


# A balcony: its floor ends at x = 0, the ground lies 6 m below.
BALCONY = [t.box((-4, -3, -0.2), (0, 3, 0)), t.box((-6, -6, -6.2), (8, 6, -6.0))]
BALCONY_CAMERAS = [
    *sweep((-2.6, -1.8, -1.0), (-0.8, 0.0, 0.8), 1.4, (1.2, 0.0)),
    ((-0.5, 0.0, 1.5), (0.8, 0.0, -1.0)),
]


def test_nobody_is_sent_out_over_a_balconys_drop():
    sc, _ = scene(BALCONY, BALCONY_CAMERAS)
    # The slab's outer face, looked at from outside: there is only air out there.
    assert all(p[0] <= 0.0 for p in stand(sc, (0, 0, -0.1), (1, 0, 0)))
    # A thing by the edge, asked for from the void side and from the balcony.
    assert stand(sc, (-0.1, 0, 0.6), (1, 0, 0)) == []
    onto = stand(sc, (-0.2, 0, 0.6), (-1, 0, 0))
    assert onto and all(p[0] < 0.0 and 0.4 < p[2] < 1.7 for p in onto), onto


# A stairwell: the landing ends at y = 0 over a flight that drops away.
STAIRWELL = (
    [t.box((-3, -3, -0.2), (3, 0, 0))]
    + [
        t.box((-3, 0.3 * i, -0.45 * (i + 1) - 0.2), (3, 0.3 * (i + 1), -0.45 * (i + 1)))
        for i in range(8)
    ]
    + [t.box((-3, 2.7, -4.0), (3, 2.8, 2.4))]
)


def test_a_stairwells_void_is_not_walked_into():
    cameras = sweep((-0.8, 0.0, 0.8), (-2.4, -1.6, -0.9), 1.4, (0.0, 1.2))
    sc, _ = scene(STAIRWELL, cameras)
    assert stand(sc, (0, 0.2, 0.3), (0, 1, 0)) == []
    back = stand(sc, (0, -0.2, 0.5), (0, -1, 0))
    assert back and all(p[1] < 0.0 for p in back), back


# A quay: stone to x = 0, then water, which gives a LiDAR nothing.
QUAY = [t.box((-4, -3, -0.5), (0, 3, 0))]


def test_a_quays_edge_is_not_stepped_off():
    cameras = sweep((-2.6, -1.8, -1.0), (-0.8, 0.0, 0.8), 1.4, (1.2, 0.0))
    sc, _ = scene(QUAY, cameras)
    for normal in ((1, 0, 0), (0, 0, 1)):
        for at in ((0, 0, -0.2), (-0.1, 0.0, 0.3)):
            assert all(p[0] <= 0.0 for p in stand(sc, at, normal))


ROOM = [t.box((-3, -3, -0.2), (3, 3, 0)), t.box((-3, 2.0, 0), (3, 2.1, 2.4))]


def test_in_a_room_the_place_is_on_the_floor_and_in_front_of_the_wall():
    cameras = sweep((-1.2, 0.0, 1.2), (-2.0, -1.0, 0.0), 1.4, (0.0, 1.2))
    sc, _ = scene(ROOM, cameras)
    got = stand(sc, (0, 2.0, 1.0), (0, -1, 0))
    assert len(got) == 2
    for p in got:
        assert p[1] < 1.75 and p[2] == pytest.approx(1.0, abs=0.05), p


def test_with_no_floor_seen_nobody_is_placed_on_foot():
    cameras = [((x, -2.0, 1.2), (x, 0, 1.2)) for x in (-0.8, 0.0, 0.8)]
    sc, _ = scene([t.box((-3, 0, 0), (3, 0.1, 2.4))], cameras)
    assert stand(sc, (0, 0, 1.2), (0, -1, 0)) == []


@pytest.mark.parametrize("mode", ["diver", "drone"])
def test_a_diver_or_a_drone_needs_no_floor_but_air_clear_of_everything(mode):
    cameras = [((x, -2.4, 1.2), (x, 0, 1.2)) for x in (-1.2, -0.6, 0.0, 0.6, 1.2)]
    sc, cov = scene([t.box((-3, 0, 0), (3, 0.1, 2.4))], cameras, mode)
    got = stand(sc, (0, 0, 1.2), (0, -1, 0))
    assert got
    for p in got:
        assert p[1] < -0.5 and sc.free(p)
        assert np.linalg.norm(cov.xyz - p, axis=1).min() >= geometry.OPEN_CLEAR_M
    # Behind the wall nothing was seen: nobody goes there.
    assert stand(sc, (0, 0.1, 1.2), (0, 1, 0)) == []
