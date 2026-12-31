"""The sheet's corners and the solved cameras count pixels from different places.

COLMAP, and with it the matrices `recon.sfm` hands to `markers.locate`, has the centre of the
top-left pixel at (0.5, 0.5). OpenCV's detector, and with it `markers.detect`, has it at (0, 0).
`service/sheet_look` adds the half pixel; `markers.locate` does not.

The pictures here are drawn without either library's convention: pixel (i, j) covers the square
from (i, j) to (i + 1, j + 1) and is the mean of what the sheet shows inside it. Run this file to
print what the half pixel does at three distances and two viewing angles.
"""

import cv2
import numpy as np
import pytest

from recon import markers

W, H, F = 1600, 1200, 1400.0
FIRST = 4
FINE = 4  # samples across a pixel, per axis
MM = 25.4 / markers.DPI  # one pixel of the sheet's own image
K = np.array([[F, 0, W / 2], [0, F, H / 2], [0, 0, 1]])
TO_OPENCV = np.array([[1, 0, -0.5], [0, 1, -0.5], [0, 0, 1]])


def _printed_corners() -> dict[int, np.ndarray]:
    """Where the markers' corners are on the drawn sheet, in metres, on the plane z = 0. The
    sheet is drawn in whole pixels, so a side is 50.04 mm and not exactly 50."""
    out = {}
    side = markers._px(markers.SIDE_MM) * MM
    for mid, c in markers.sheet_layout(FIRST).items():
        x, y = markers._px(c[0][0]) * MM, markers._px(c[0][1]) * MM
        corners = [[x, y, 0], [x + side, y, 0], [x + side, y + side, 0], [x, y + side, 0]]
        out[mid] = np.array(corners) / 1000
    return out


def _project(p: np.ndarray, points: np.ndarray) -> np.ndarray:
    seen = np.c_[points, np.ones(len(points))] @ p.T
    return seen[:, :2] / seen[:, 2:]


def _cameras(distance: float, tilt_deg: float, n: int = 5) -> list[np.ndarray]:
    """COLMAP-convention matrices on a ring about the sheet, `tilt_deg` from straight above."""
    printed = np.concatenate(list(_printed_corners().values()))
    target = printed.mean(axis=0)
    tilt = np.radians(tilt_deg)
    out = []
    for i in range(n):
        a = 2 * np.pi * i / n
        away = [np.sin(tilt) * np.cos(a), np.sin(tilt) * np.sin(a), -np.cos(tilt)]
        centre = target + distance * np.array(away)
        z = (target - centre) / distance
        x = np.cross(z, [0.0, 1.0, 0.0])
        x /= np.linalg.norm(x)
        rot = np.stack([x, np.cross(z, x), z])
        out.append(K @ np.hstack([rot, (-rot @ centre)[:, None]]))
    return out


def _photograph(sheet: np.ndarray, p: np.ndarray) -> np.ndarray:
    to_image = p[:, [0, 1, 3]] @ np.diag([MM / 1000, MM / 1000, 1.0])  # from sheet pixels
    back = np.linalg.inv(to_image).astype(np.float32)
    columns = (np.arange(W * FINE, dtype=np.float32) + 0.5) / FINE
    bands = []
    for top in range(0, H, 100):  # in bands: all the samples at once take a gigabyte
        rows = (np.arange(top * FINE, (top + 100) * FINE, dtype=np.float32) + 0.5) / FINE
        u, v = np.meshgrid(columns, rows)
        s = back[2, 0] * u + back[2, 1] * v + back[2, 2]
        # remap counts from pixel centres: nearest to (edge - 0.5) is the pixel holding it.
        x = (back[0, 0] * u + back[0, 1] * v + back[0, 2]) / s - 0.5
        y = (back[1, 0] * u + back[1, 1] * v + back[1, 2]) / s - 0.5
        fine = cv2.remap(sheet, x, y, cv2.INTER_NEAREST, borderValue=200)
        bands.append(cv2.resize(fine, (W, 100), interpolation=cv2.INTER_AREA))
    return np.vstack(bands)


def _shoot(tmp_path, distance: float, tilt_deg: float):
    sheet = np.array(markers.sheet_image(FIRST))
    cameras, images = {}, {}
    for i, p in enumerate(_cameras(distance, tilt_deg)):
        path = tmp_path / f"{i}.png"
        cv2.imwrite(str(path), _photograph(sheet, p))
        cameras[path.name], images[path.name] = p, path
    return cameras, images


def _measure(cameras: dict, images: dict) -> dict:
    """What `markers.locate` makes of the sheet with the matrices it is given."""
    found = markers.locate(cameras, images)
    printed = _printed_corners()
    assert set(found.corners) == set(printed)
    reprojection, offsets = [], []
    for name, p in cameras.items():
        seen = markers.detect(cv2.imread(str(images[name]), cv2.IMREAD_GRAYSCALE))
        for mid, px in seen.items():
            reprojection.append(markers._off_px(p, found.corners[mid], px))
            offsets.append(px - _project(p, printed[mid]))
    got = markers.scale(found)
    return {
        "off": np.concatenate(offsets).mean(axis=0),
        "scatter": float(np.concatenate(offsets).std(axis=0).max()),
        "residual": max(reprojection),
        "size": got["metres_per_unit"] - 1,  # the cameras are in metres, so the truth is 1
        "check": got["check"],
        "moved_mm": 1000
        * float(np.mean([np.linalg.norm(found.corners[m] - printed[m], axis=1) for m in printed])),
    }


def _shifted(cameras: dict) -> dict:
    return {name: TO_OPENCV @ p for name, p in cameras.items()}


def test_the_detector_counts_from_the_centre_of_the_first_pixel(tmp_path):
    cameras, images = _shoot(tmp_path, 0.6, 30)
    got = _measure(cameras, images)
    assert got["off"] == pytest.approx([-0.5, -0.5], abs=0.1)
    assert _measure(_shifted(cameras), images)["residual"] < got["residual"]


def test_located_corners_are_half_a_pixel_from_the_sheet_as_things_stand(tmp_path):
    """`markers.locate` takes OpenCV's corners into COLMAP's cameras, half a pixel off each way.
    The correction changes what sfm/colmap computes, so it comes with the next change of that
    stage's version (owner, 2026-12-31). It makes this test fail: rewrite it then to assert an
    offset under 0.25 pixels."""
    cameras, images = _shoot(tmp_path, 0.6, 30)
    found = markers.locate(cameras, images)
    printed = _printed_corners()
    off = np.concatenate(
        [_project(p, found.corners[m]) - _project(p, printed[m]) for p in cameras.values()
         for m in printed]
    )  # fmt: skip
    assert 0.4 < np.linalg.norm(off.mean(axis=0)) < 0.9


if __name__ == "__main__":
    import sys
    import tempfile
    from pathlib import Path

    print("distance tilt | convention | offset px     scatter | residual | size     check   moved")
    for distance in (0.4, 0.8, 1.6):
        for tilt in (20, 50):
            with tempfile.TemporaryDirectory(dir=sys.argv[1]) as folder:
                cameras, images = _shoot(Path(folder), distance, tilt)
                for name, given in (("as now", cameras), ("half px", _shifted(cameras))):
                    m = _measure(given, images)
                    # The offset is against the matrices given; it is only of note "as now".
                    print(
                        f"{distance:>4} m {tilt:>3} | {name:>8}   |"
                        f" {m['off'][0]:+.3f} {m['off'][1]:+.3f} {m['scatter']:.3f} |"
                        f" {m['residual']:.3f}    | {100 * m['size']:+.3f}% {100 * m['check']:.3f}%"
                        f" {m['moved_mm']:.3f} mm"
                    )
