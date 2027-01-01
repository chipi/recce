"""Printed markers: scale and reference points for a model that has neither (plan: cameras, scale,
print, section 3).

A sheet carries two ArUco markers (4x4, IDs `first` and `first + 1`) of a known side, their centres
a known distance apart: a scale bar. Each marker is also a reference point with an ID, so the same
marker seen in two sessions ties them together. The model's photographs are searched for the
markers, each corner is triangulated from every photograph that sees it, and the known lengths
(the bar between the centres, and each marker's four sides) give the scale with its spread.

The sheet prints at 100% on A4 (a PDF at 300 dpi); a 100 mm ruler on it shows whether the
printer scaled it.
"""

from __future__ import annotations

import io
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw

DICTIONARY = cv2.aruco.DICT_4X4_50
SIDE_MM = 50.0
BAR_MM = 150.0
DPI = 300
A4_MM = (210.0, 297.0)
# A corner that reprojects further than this from where its photograph shows it is not the same
# corner: a false detection, a second print, a sheet that moved. The synthetic sheet of
# tests/test_markers.py reprojects within 0.7 px.
MAX_REPROJECTION_PX = 2.0
# References that imply sizes further apart than this give no size. On the synthetic sheet the bar
# and each marker's mean side agree within 0.2%; a sheet lying flat has no reason to reach 2%.
AGREE_WITHIN = 0.02


def _px(mm: float) -> int:
    return round(mm / 25.4 * DPI)


def _dictionary():
    return cv2.aruco.getPredefinedDictionary(DICTIONARY)


def sheet_layout(first: int) -> dict[int, np.ndarray]:
    """Each marker's corners on the sheet in millimetres (top-left, top-right, bottom-right,
    bottom-left, as ArUco orders them), origin at the sheet's top-left."""
    cx, top = A4_MM[0] / 2, 40.0
    out = {}
    for k in range(2):
        x0, y0 = cx - SIDE_MM / 2, top + k * BAR_MM
        out[first + k] = np.array(
            [[x0, y0], [x0 + SIDE_MM, y0], [x0 + SIDE_MM, y0 + SIDE_MM], [x0, y0 + SIDE_MM]]
        )
    return out


def sheet_image(first: int) -> Image.Image:
    """The sheet at 300 dpi: two markers a bar apart, their IDs, and a 100 mm ruler."""
    w, h = _px(A4_MM[0]), _px(A4_MM[1])
    page = Image.new("L", (w, h), 255)
    draw = ImageDraw.Draw(page)
    for mid, corners in sheet_layout(first).items():
        side = _px(SIDE_MM)
        marker = cv2.aruco.generateImageMarker(_dictionary(), mid, side)
        x, y = _px(corners[0][0]), _px(corners[0][1])
        page.paste(Image.fromarray(marker), (x, y))
        draw.text((x + side + _px(4), y + side // 2), f"Recce marker {mid}", fill=0)
    y = _px(255)
    x0 = _px(A4_MM[0] / 2 - 50)
    draw.line([(x0, y), (x0 + _px(100), y)], fill=0, width=3)
    for mm in range(0, 101, 10):
        draw.line([(x0 + _px(mm), y - _px(3)), (x0 + _px(mm), y)], fill=0, width=2)
    note = (
        f"Print at 100%: this line is 100 mm. Marker side {SIDE_MM:g} mm; "
        f"centres {BAR_MM:g} mm apart. Lay flat, in view of several photographs."
    )
    draw.text((_px(20), y + _px(6)), note, fill=0)
    return page


def sheet_pdf(first: int = 0) -> bytes:
    buf = io.BytesIO()
    sheet_image(first).save(buf, format="PDF", resolution=DPI)
    return buf.getvalue()


def detect(gray: np.ndarray) -> dict[int, np.ndarray]:
    """Markers in one photograph: ID to its four corners in pixels, refined to sub-pixel."""
    params = cv2.aruco.DetectorParameters()
    params.cornerRefinementMethod = cv2.aruco.CORNER_REFINE_SUBPIX
    corners, ids, _ = cv2.aruco.ArucoDetector(_dictionary(), params).detectMarkers(gray)
    if ids is None:
        return {}
    return {
        int(i): c.reshape(4, 2).astype(float) for i, c in zip(ids.ravel(), corners, strict=True)
    }


def triangulate(views: list[tuple[np.ndarray, np.ndarray]]) -> np.ndarray:
    """One point from two or more (3x4 projection, pixel) pairs: linear least squares (DLT)."""
    rows = []
    for p, (u, v) in views:
        rows.append(u * p[2] - p[0])
        rows.append(v * p[2] - p[1])
    _, _, vt = np.linalg.svd(np.array(rows))
    x = vt[-1]
    return x[:3] / x[3]


@dataclass
class Found:
    """Markers located in a model: corners in model units, how many photographs saw each, and
    those seen that no position explains."""

    corners: dict[int, np.ndarray] = field(default_factory=dict)
    seen_by: dict[int, int] = field(default_factory=dict)
    unfit: list[int] = field(default_factory=list)


def _off_px(p: np.ndarray, corners: np.ndarray, px: np.ndarray) -> float:
    """The farthest a corner reprojects from where this photograph shows it."""
    seen = np.c_[corners, np.ones(len(corners))] @ p.T
    return float(np.max(np.linalg.norm(seen[:, :2] / seen[:, 2:] - px, axis=1)))


def locate(
    projections: dict[str, np.ndarray], images: dict[str, Path], min_views: int = 3
) -> Found:
    """Every marker seen by at least `min_views` photographs, triangulated corner by corner from
    those it fits within `MAX_REPROJECTION_PX`. `projections` maps a photograph's name to its 3x4
    matrix for the image as given (pinhole), in COLMAP's pixels: the top-left one's centre at
    (0.5, 0.5)."""
    seen: dict[int, list[tuple[np.ndarray, np.ndarray]]] = {}
    for name, p in projections.items():
        gray = cv2.imread(str(images[name]), cv2.IMREAD_GRAYSCALE)
        if gray is None:
            continue
        for mid, px in detect(gray).items():
            # OpenCV has a pixel's centre at a whole number; the matrices, its top left corner.
            seen.setdefault(mid, []).append((p, px + 0.5))
    found = Found()
    for mid, obs in seen.items():
        if len(obs) < min_views:
            continue
        while len(obs) >= min_views:
            corners = np.array([triangulate([(p, px[k]) for p, px in obs]) for k in range(4)])
            off = [_off_px(p, corners, px) for p, px in obs]
            if max(off) <= MAX_REPROJECTION_PX:
                found.corners[mid] = corners
                found.seen_by[mid] = len(obs)
                break
            obs = [o for i, o in enumerate(obs) if i != int(np.argmax(off))]
        else:
            found.unfit.append(mid)
    return found


def references(found: Found, side_mm: float, bar_mm: float, without: int | None = None):
    """What implies a size: each bar, and each marker's mean side, as (name, metres per unit)."""
    bars, sides = [], []
    for mid, c in sorted(found.corners.items()):
        if mid == without:
            continue
        length = np.mean([np.linalg.norm(c[k] - c[(k + 1) % 4]) for k in range(4)])
        sides.append((f"marker {mid}", side_mm / 1000 / length))
        if mid % 2 == 0 and mid + 1 in found.corners and mid + 1 != without:
            d = np.linalg.norm(c.mean(axis=0) - found.corners[mid + 1].mean(axis=0))
            bars.append((f"the bar between markers {mid} and {mid + 1}", bar_mm / 1000 / d))
    return bars, sides


def _agreement(found: Found, side_mm: float, bar_mm: float, without: int | None = None):
    """The size the references give (the bars', else the markers'), and how far the farthest of
    them is from it."""
    bars, sides = references(found, side_mm, bar_mm, without)
    use = [v for _, v in bars or sides]
    factor = float(np.median(use))
    values = [v for _, v in bars + sides]
    if len(values) == 1:  # one marker: its four sides are all there is to compare
        c = next(c for mid, c in found.corners.items() if mid != without)
        values = [side_mm / 1000 / np.linalg.norm(c[k] - c[(k + 1) % 4]) for k in range(4)]
    check = float(max(abs(v / factor - 1) for v in values))
    return factor, check, bars, sides, use


def scale(found: Found, side_mm: float = SIDE_MM, bar_mm: float = BAR_MM) -> dict | None:
    """Metres per model unit from the bars (pairs 2k, 2k+1), else from the markers' sides, with
    how closely every reference agrees (`check`). With three or more markers one that disagrees
    is left out and named (`dropped`). References that do not agree within `AGREE_WITHIN` give
    `refused` and `disagreeing` in place of a size. None without a marker."""
    unfit = [f"marker {mid} (no position fits what the photographs show)" for mid in found.unfit]
    if not found.corners:
        return {"refused": True, "markers": 0, "disagreeing": unfit} if unfit else None
    factor, check, bars, sides, use = _agreement(found, side_mm, bar_mm)
    dropped: list[str] = []
    if check > AGREE_WITHIN and len(found.corners) >= 3:
        best = min(found.corners, key=lambda m: _agreement(found, side_mm, bar_mm, m)[1])
        without = _agreement(found, side_mm, bar_mm, best)
        if without[1] <= AGREE_WITHIN:
            factor, check, bars, sides, use = without
            dropped = [f"marker {best}"]
    common = {
        "from": "bars" if bars else "marker sides",
        "bars": len(bars),
        "markers": len(found.corners) - len(dropped),
        "check": check,
    }
    if check > AGREE_WITHIN:
        every = bars + sides
        middle = float(np.median([v for _, v in every]))
        said = [
            f"{name} ({abs(v / middle - 1) * 100:.1f}% off)"
            for name, v in every
            if abs(v / middle - 1) > AGREE_WITHIN / 2
        ]
        return common | {"refused": True, "disagreeing": (said or [n for n, _ in every]) + unfit}
    return common | {
        "metres_per_unit": factor,
        "spread": float(np.std(use) / factor) if len(use) > 1 else None,
        **({"dropped": dropped + unfit} if dropped or unfit else {}),
    }
