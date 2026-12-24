"""Printed markers give a photo-only model its scale (plan: cameras, scale, print, section 3)."""

import cv2
import numpy as np

from recon import markers

UNIT_M = 0.4  # one model unit is 0.4 m in the synthetic scene: the answer to find
W, H, F = 1600, 1200, 1400.0


def _look_at(centre, target):
    z = target - centre
    z /= np.linalg.norm(z)
    x = np.cross(z, [0.0, 1.0, 0.0])
    x /= np.linalg.norm(x)
    rot = np.stack([x, np.cross(z, x), z])
    return rot, -rot @ centre


def _shoot(tmp_path, n=5):
    """Photographs of the sheet lying on z = 0 (sheet mm to model units through UNIT_M)."""
    sheet = np.array(markers.sheet_image(first=4))
    mm_per_px = 25.4 / markers.DPI
    to_plane = np.diag([mm_per_px / 1000 / UNIT_M] * 2 + [1.0])  # sheet pixel to plane units
    k = np.array([[F, 0, W / 2], [0, F, H / 2], [0, 0, 1]])
    target = np.array([0.105, 0.15, 0.0]) / UNIT_M
    projections, images = {}, {}
    for i in range(n):
        a = 2 * np.pi * i / n
        centre = target + np.array([0.25 * np.cos(a), 0.25 * np.sin(a), -0.55]) / UNIT_M
        rot, t = _look_at(centre, target)
        p = k @ np.hstack([rot, t[:, None]])
        homography = p[:, [0, 1, 3]] @ to_plane
        img = cv2.warpPerspective(sheet, homography, (W, H), borderValue=200)
        path = tmp_path / f"{i}.png"
        cv2.imwrite(str(path), img)
        projections[path.name], images[path.name] = p, path
    return projections, images


def test_the_sheet_is_a4_at_true_size():
    page = markers.sheet_image(0)
    assert page.size == (2480, 3508)
    assert markers.sheet_pdf(0).startswith(b"%PDF")


def test_markers_seen_from_several_photographs_give_the_scale(tmp_path):
    projections, images = _shoot(tmp_path)
    found = markers.locate(projections, images)
    assert set(found.corners) == {4, 5} and min(found.seen_by.values()) >= 3
    got = markers.scale(found)
    assert got["from"] == "bars" and got["bars"] == 1
    assert abs(got["metres_per_unit"] / UNIT_M - 1) < 0.01
    assert got["check"] < 0.01


def test_no_markers_no_scale(tmp_path):
    assert markers.scale(markers.Found()) is None
