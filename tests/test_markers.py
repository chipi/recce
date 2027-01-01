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
    """Photographs of the sheet lying on z = 0 (sheet mm to model units through UNIT_M), with
    the cameras in COLMAP's convention: the top-left pixel's centre at (0.5, 0.5)."""
    sheet = np.array(markers.sheet_image(first=4))
    mm_per_px = 25.4 / markers.DPI
    to_plane = np.diag([mm_per_px / 1000 / UNIT_M] * 2 + [1.0])  # sheet pixel to plane units
    k = np.array([[F, 0, W / 2], [0, F, H / 2], [0, 0, 1]])
    target = np.array([0.105, 0.15, 0.0]) / UNIT_M
    # OpenCV, which warps, has a pixel's centre at a whole number, in both pictures.
    half = np.array([[1, 0, 0.5], [0, 1, 0.5], [0, 0, 1]])
    projections, images = {}, {}
    for i in range(n):
        a = 2 * np.pi * i / n
        centre = target + np.array([0.25 * np.cos(a), 0.25 * np.sin(a), -0.55]) / UNIT_M
        rot, t = _look_at(centre, target)
        p = k @ np.hstack([rot, t[:, None]])
        homography = np.linalg.inv(half) @ p[:, [0, 1, 3]] @ to_plane @ half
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


def _square(at, side_m, unit=UNIT_M):
    s = side_m / unit
    return np.array([[0, 0, 0], [s, 0, 0], [s, s, 0], [0, s, 0]], float) + at


def _found(**squares):
    corners = {int(k[1:]): v for k, v in squares.items()}
    return markers.Found(corners, dict.fromkeys(corners, 5))


BAR = np.array([0, markers.BAR_MM / 1000 / UNIT_M, 0])


def test_a_bar_that_disagrees_with_the_marker_sides_gives_no_scale():
    """It printed "True size" and "agree within 140.0%" (review of ec543ce, B2)."""
    got = markers.scale(_found(m0=_square(0, 0.05), m1=_square(BAR * 2.4, 0.05)))
    assert "metres_per_unit" not in got
    assert got["refused"] and got["check"] > 0.5
    assert any("bar between markers 0 and 1" in d for d in got["disagreeing"])


def test_markers_that_disagree_give_no_scale_and_are_named():
    got = markers.scale(
        _found(m7=_square(0, 0.05 * 2.5), m3=_square(1, 0.05), m11=_square(3, 0.05 * 0.45))
    )
    assert got["refused"] and "metres_per_unit" not in got
    assert any("marker 7" in d for d in got["disagreeing"])


def test_one_marker_at_odds_with_the_others_is_left_out_and_named():
    got = markers.scale(
        _found(m1=_square(0, 0.05), m3=_square(1, 0.05), m5=_square(2, 0.05), m7=_square(3, 0.07))
    )
    assert abs(got["metres_per_unit"] / UNIT_M - 1) < 1e-6
    assert got["dropped"] == ["marker 7"] and got["markers"] == 3 and got["check"] < 1e-6


def test_a_detection_that_does_not_fit_the_other_photographs_is_not_used(tmp_path):
    """The same sheet lying elsewhere in one photograph (a second print, or a false detection)."""
    projections, images = _shoot(tmp_path)
    img = cv2.imread(str(images["0.png"]), cv2.IMREAD_GRAYSCALE)
    shifted = cv2.warpAffine(img, np.float32([[1, 0, 90], [0, 1, 40]]), (W, H), borderValue=200)
    cv2.imwrite(str(images["0.png"]), shifted)
    found = markers.locate(projections, images)
    assert set(found.seen_by.values()) == {4}
    got = markers.scale(found)
    assert abs(got["metres_per_unit"] / UNIT_M - 1) < 0.01 and got["check"] < 0.01
