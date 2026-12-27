"""Views per surface point: a planted defect (half the cameras gone) halves the views and leaves
the other parts, and a surface seen from one direction is said to have no angle."""

import numpy as np
import pytest
import trimesh
from test_ruler_measure import MESH, _box, _camera, _write

from recon.ruler import complete, measure, surface_views, views
from recon.ruler.render import Scene

pytestmark = pytest.mark.integration


@pytest.fixture(autouse=True)
def small_pictures(monkeypatch):
    monkeypatch.setattr(views, "LONG_SIDE", 64)
    monkeypatch.setattr(complete, "LONG_SIDE", 64)


def test_half_the_cameras_halve_the_views_and_leave_the_mesh(tmp_path):
    every = [_camera(i, 24) for i in range(24)]
    whole = measure.measure(_write(tmp_path / "rec-a", cameras=every), tmp_path / "a")
    half = measure.measure(_write(tmp_path / "rec-b", cameras=every[::2]), tmp_path / "b")
    was, now = (c["views_per_surface"][MESH] for c in (whole, half))
    assert now["median_views"] == pytest.approx(was["median_views"] / 2, abs=1)
    assert now["share_seen_by_fewer_than"]["5"] > was["share_seen_by_fewer_than"]["5"]
    assert whole["completeness"][MESH]["mesh"] == half["completeness"][MESH]["mesh"]
    assert whole["summary"]["views_per_surface_median"]["per_mesh"][MESH] == was["median_views"]
    assert "surface_seen_by_under_3" in whole["definitions"]["summary"]


def test_a_hidden_or_turned_away_surface_is_not_seen():
    # The box's underside is turned from every camera above it.
    cameras = [_camera(i) for i in range(12)]
    points, normals = surface_views.sample([_box()], 2000)
    seen = surface_views.seen_by(Scene([_box()]), cameras, points, normals, 6.0)
    assert not seen[normals[:, 2] < -0.9].any()
    assert seen[normals[:, 2] > 0.9].any(axis=1).all()
    wall = trimesh.creation.box((4.0, 4.0, 0.1))
    wall.apply_translation((0, 0, 0.8))  # a lid between the cameras and the box's top
    covered = surface_views.seen_by(Scene([_box(), wall]), cameras, points, normals, 6.0)
    assert covered[normals[:, 2] > 0.9].sum() < seen[normals[:, 2] > 0.9].sum()


def test_cameras_side_by_side_give_a_small_angle():
    near = [_camera(0), _camera(0)]
    points, normals = surface_views.sample([_box()], 500)
    seen = surface_views.seen_by(Scene([_box()]), near, points, normals, 6.0)
    said = surface_views.described(
        {
            "points": points,
            "views": seen.sum(axis=1),
            "angle": surface_views.largest_angles(near, points, seen),
        }
    )
    assert said["largest_angle_deg"]["share_under"]["5"] == 1.0
    assert np.isnan(surface_views.largest_angles(near[:1], points, seen[:, :1])).all()
