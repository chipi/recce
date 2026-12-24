"""Printed markers: scale and reference points for a model that has neither (plan: cameras, scale,
print, section 3).

A sheet carries two ArUco markers (4x4, IDs `first` and `first + 1`) of a known side, their centres
a known distance apart: a scale bar. Each marker is also a reference point with an ID, so the same
marker seen in two sessions ties them together. The model's photographs are searched for the
markers, each corner is triangulated from every photograph that sees it, and the known lengths
(the bar between the centres, and each marker's four sides) give the scale with its spread.

The sheet prints at true size on A4 (a PDF at 300 dpi); a 100 mm ruler on it shows whether the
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
    """Markers located in a model: corners in model units, how many photographs saw each."""

    corners: dict[int, np.ndarray] = field(default_factory=dict)
    seen_by: dict[int, int] = field(default_factory=dict)


def locate(
    projections: dict[str, np.ndarray], images: dict[str, Path], min_views: int = 3
) -> Found:
    """Every marker seen by at least `min_views` photographs, triangulated corner by corner.
    `projections` maps a photograph's name to its 3x4 matrix for the image as given (pinhole)."""
    seen: dict[int, list[tuple[np.ndarray, np.ndarray]]] = {}
    for name, p in projections.items():
        gray = cv2.imread(str(images[name]), cv2.IMREAD_GRAYSCALE)
        if gray is None:
            continue
        for mid, px in detect(gray).items():
            seen.setdefault(mid, []).append((p, px))
    found = Found()
    for mid, obs in seen.items():
        if len(obs) < min_views:
            continue
        found.corners[mid] = np.array(
            [triangulate([(p, px[k]) for p, px in obs]) for k in range(4)]
        )
        found.seen_by[mid] = len(obs)
    return found


def scale(found: Found, side_mm: float = SIDE_MM, bar_mm: float = BAR_MM) -> dict | None:
    """Metres per model unit from the bars (pairs 2k, 2k+1), else from the markers' sides; with
    the relative spread of the estimates and how many there were. None without a marker."""
    bars, sides = [], []
    for mid, c in found.corners.items():
        sides += [side_mm / 1000 / np.linalg.norm(c[k] - c[(k + 1) % 4]) for k in range(4)]
        if mid % 2 == 0 and mid + 1 in found.corners:
            d = np.linalg.norm(c.mean(axis=0) - found.corners[mid + 1].mean(axis=0))
            bars.append(bar_mm / 1000 / d)
    use = bars or sides
    if not use:
        return None
    factor = float(np.median(use))
    spread = float(np.std(use) / factor) if len(use) > 1 else None
    return {
        "metres_per_unit": factor,
        "spread": spread,
        "from": "bars" if bars else "marker sides",
        "bars": len(bars),
        "markers": len(found.corners),
        "check": _check(sides, factor),
    }


def _check(sides: list[float], factor: float) -> float | None:
    """How far the markers' sides disagree with the scale used, as a fraction: an accuracy check."""
    if not sides:
        return None
    return float(np.median(np.abs(np.array(sides) / factor - 1)))
