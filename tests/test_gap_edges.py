"""Open edges are lines: they are grouped along the line, not by how full a cell of space is."""

import numpy as np
import pytest

from recon import gaps as gap_rules
from recon import surface as surf


def straight(offset=0.0, length=3.0):
    x = np.arange(0, length, surf.VOXEL_M) + offset
    return np.stack([x, np.full(len(x), 0.07), np.full(len(x), 0.07)], 1)


def l_shaped():
    up = np.arange(surf.VOXEL_M, 1.5, surf.VOXEL_M)
    corner = np.stack([np.zeros(len(up)), np.full(len(up), 0.07), up + 0.07], 1)
    return np.vstack([straight(length=1.5), corner])


def ragged(seed=3, length=3.0):
    """A sensor's edge: points a voxel apart, a few centimetres off their line, some missing."""
    rng = np.random.default_rng(seed)
    pts = straight(length=length) + rng.normal(0, 0.012, (round(length / surf.VOXEL_M), 3))
    return pts[rng.random(len(pts)) > 0.15]


def pieces(edge):
    kept = [e for g in gap_rules._edge_groups(edge) for e in gap_rules._pieces(edge, g)]
    return kept, sum(len(k) for k in kept) / len(edge)


@pytest.mark.parametrize(
    "edge", [straight(), straight(0.07), l_shaped(), ragged()], ids=["a", "b", "L", "ragged"]
)
def test_an_open_edge_is_kept_whole_and_cut_into_a_few_places(edge):
    groups = gap_rules._edge_groups(edge)
    assert len(groups) == 1 and len(groups[0]) == len(edge)
    kept, share = pieces(edge)
    assert 2 <= len(kept) <= 5 and share > 0.9


def test_two_edges_apart_stay_two_and_specks_are_no_edge():
    far = straight() + np.array([0.0, 1.0, 0.0])
    assert len(gap_rules._edge_groups(np.vstack([straight(), far]))) == 2
    rng = np.random.default_rng(0)
    specks = rng.uniform(0, 4, (60, 3))
    assert pieces(specks)[0] == []


def test_a_hole_with_straight_clean_sides_is_a_gap():
    import test_gap_geometry as t

    def square(p):
        return (np.abs(p[..., 0]) < 0.6) & (np.abs(p[..., 2] - 1.2) < 0.6) & (p[..., 1] > -0.05)

    found, _ = t.gaps_of([t.WALL, t.FLOOR], t.WALL_CAMERAS, square)
    near = [
        g for g in found
        if g["kind"] == "not_seen" and abs(g["region"]["centre"][1]) < 0.1
        and 0.4 < g["region"]["centre"][2] < 2.0 and abs(g["region"]["centre"][0]) < 0.8
    ]  # fmt: skip
    assert sum(g["evidence"]["edge_vertices"] for g in near) > 150, "most of 4.8 m of edge"


def test_an_edge_gap_goes_on_only_while_some_of_its_edge_is_open():
    tracker = gap_rules.GapTracker()

    def seen(edge):
        tracker.begin("run")
        centre = edge.mean(axis=0)
        return tracker.assign("not_seen", centre, 0.5, None, near=0.15, edge=edge)

    first = seen(straight(length=1.0))
    assert seen(straight(0.5, length=1.0)) == first, "half of it is still open"
    moved = straight(0.5, length=1.0) + np.array([0.0, 0.3, 0.0])
    assert seen(moved) != first, "a new edge 30 cm on: the old one was covered"
