"""What the product's per-photograph measures (recon.photo_reason) do not hold, and a coach needs:
whether something covers a corner of the lens, whether a veil lifts the dark end of the picture,
and whether one direction of edges is smeared. Read from the picture as the sensor stored it, so
that a place in the frame is a place on the lens."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

from recon import decode, limits
from recon.coach import thresholds as limit
from recon.ruler import photo

_LONG = 640
_PATCH_LONG = 160


def _read(path: Path) -> np.ndarray:
    if limits.is_heif(path):
        picture = photo.read(path, upright=False)
    else:
        try:
            with decode.open_still(path) as im:
                im.draft("RGB", (_LONG, _LONG))
                picture = np.asarray(im.convert("RGB"))
        except (OSError, ValueError) as exc:
            raise photo.PhotoError("the photograph cannot be read") from exc
    scale = _LONG / max(picture.shape[:2])
    if scale < 1:
        picture = cv2.resize(picture, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    return picture


def _gradient(grey: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    gx = cv2.Sobel(grey, cv2.CV_32F, 1, 0) / 8
    gy = cv2.Sobel(grey, cv2.CV_32F, 0, 1) / 8
    return gx, gy, np.hypot(gx, gy)


def edge_sharpness(grey: np.ndarray) -> float | None:
    """The median step per pixel of the strong edges against the grey range around them: how
    narrow the edges are, whatever the contrast."""
    grey = grey.astype(np.float32)
    _, _, mag = _gradient(grey)
    around = cv2.dilate(grey, np.ones((9, 9))) - cv2.erode(grey, np.ones((9, 9)))
    strong = (mag > np.percentile(mag, 95)) & (around > 30)
    return float(np.median(mag[strong] / around[strong])) if strong.sum() > 50 else None


def edge_directions(grey: np.ndarray) -> float | None:
    """How sharp the softest of four edge directions is against the sharpest: an edge's sharpness
    is its step per pixel against the grey range around it, which does not depend on contrast."""
    grey = grey.astype(np.float32)
    gx, gy, mag = _gradient(grey)
    around = cv2.dilate(grey, np.ones((9, 9))) - cv2.erode(grey, np.ones((9, 9)))
    strong = (mag > np.percentile(mag, 95)) & (around > 30)
    sharp = mag[strong] / around[strong]
    towards = np.degrees(np.arctan2(gy[strong], gx[strong])) % 180
    which = ((towards + 22.5) // 45).astype(int) % 4
    said = [
        float(np.percentile(sharp[which == i], 75)) for i in range(4) if (which == i).sum() > 50
    ]
    return min(said) / max(said) if len(said) >= 2 else None


def corner_patch(picture: np.ndarray) -> str | None:
    """The corner that a smooth, soft-edged, skin-coloured patch fills, as `top right`; None where
    there is none. A finger over the lens looks like this; so can a skin-coloured thing close to
    the camera. A dark strap or glove is not found: a shaded chair looks the same."""
    scale = _PATCH_LONG / max(picture.shape[:2])
    small = cv2.resize(picture, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    grey = cv2.cvtColor(small, cv2.COLOR_RGB2GRAY).astype(np.float32)
    _, _, mag = _gradient(cv2.GaussianBlur(grey, (0, 0), 0.7))
    lab = cv2.cvtColor(small.astype(np.float32) / 255, cv2.COLOR_RGB2LAB)
    light, a, b = lab[..., 0], lab[..., 1], lab[..., 2]
    hue = np.degrees(np.arctan2(b, a))
    skin = (a >= 10) & (a <= 35) & (hue >= 30) & (hue <= 58) & (light > 25)
    smooth = ((mag < limit.PATCH_SMOOTH) & skin).astype(np.uint8)
    smooth = cv2.morphologyEx(smooth, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    count, label, stats, _ = cv2.connectedComponentsWithStats(smooth, 8)
    height, width = grey.shape
    best = None
    for i in range(1, count):
        x, y, w, h, area = stats[i]
        across = "left" if x == 0 else "right" if x + w == width else None
        down = "top" if y == 0 else "bottom" if y + h == height else None
        if not (across and down) or area < limit.PATCH_SHARE * height * width:
            continue
        patch = (label == i).astype(np.uint8)
        ring = (cv2.dilate(patch, np.ones((7, 7))) - patch).astype(bool)
        edge = cv2.dilate(mag, np.ones((3, 3)))[ring]
        if len(edge) and np.median(edge) <= limit.PATCH_EDGE and (not best or area > best[0]):
            best = (area, f"{down} {across}")
    return best[1] if best else None


def measure(path: Path) -> dict:
    picture = _read(path)
    grey = cv2.cvtColor(picture, cv2.COLOR_RGB2GRAY)
    height, width = grey.shape
    cells = [
        float(np.percentile(grey[row * height // 3 : (row + 1) * height // 3,
                                 col * width // 3 : (col + 1) * width // 3], 5))
        for row in range(3)
        for col in range(3)
    ]  # fmt: skip
    return {
        "cells": cells,
        "edge_sharpness": edge_sharpness(grey),
        "dark_end": float(np.percentile(grey, 5)),
        "edge_directions": edge_directions(grey),
        "corner": corner_patch(picture),
        "small": cv2.resize(grey, (40, 30), interpolation=cv2.INTER_AREA).astype(np.float32),
    }


def moved(a: dict, b: dict) -> bool:
    """Whether the scene changed between two photographs."""
    return float(np.abs(a["small"] - b["small"]).mean()) > limit.SCENE_MOVED
