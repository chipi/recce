"""What a photograph itself shows of why the camera stage could not place it, and the one sentence
a person is told.

`measure` reads the picture on a grey copy 640 px long (`recon.video.sharpness` on the same copy).
`reason` is arithmetic on the stored numbers, so whoever holds a datasheet can say the same."""

from __future__ import annotations

import statistics
from collections.abc import Iterable, Mapping
from pathlib import Path

import numpy as np
from PIL import Image

from recon import video

# A grey level at or under, at or over, which a pixel holds nothing.
DARK_LEVEL = 16
BRIGHT_LEVEL = 250
# A step of more grey levels than this from one pixel to the next is texture: noise in a reduced
# copy stays under it.
TEXTURE_STEP = 3.0

# The photograph is mostly clipped.
MOSTLY = 0.5
# Plain: less than this share of the set's median is textured, and no more than the ceiling; under
# the floor it is plain whatever the set is like. Kitchen2's median is 0.20 and its tenth
# percentile 0.13 (149 photographs, 2026-12-25). The share of the median and the ceiling are chosen,
# not measured, so the sentence says "looks".
PLAIN_OF_MEDIAN = 0.6
PLAIN_CEILING = 0.2
PLAIN_FLOOR = 0.02
# Blurred: under this share of the set's median sharpness, with texture present. Of 83 sharp
# photographs (ETH3D kicker, pipes, courtyard) none is under 0.50 of its set's median, and a
# Gaussian blur of 0.75 px on the 640 px copy leaves 0.14 to 0.17 (2026-12-26). A photograph of a
# plainer part of the scene reads lower too, so the sentence says "looks".
BLURRED_OF_MEDIAN = 0.35

MEASURES = ("sharpness", "textured_share", "clipped_dark", "clipped_bright")
# The causes in the order they are looked for, which is the order a list sorted by them shows.
CAUSES = ("dark", "bright", "plain", "blurred", "few_matches", "separate", "other")


def measure_grey(grey: np.ndarray) -> dict:
    import cv2

    scale = video.SHARPNESS_SIDE / max(grey.shape)
    if scale < 1:
        grey = cv2.resize(grey, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    # Sobel weighs a step of one level a pixel as 8.
    step = np.hypot(cv2.Sobel(grey, cv2.CV_32F, 1, 0), cv2.Sobel(grey, cv2.CV_32F, 0, 1)) / 8
    return {
        "sharpness": round(video.sharpness(grey), 1),
        "textured_share": round(float((step > TEXTURE_STEP).mean()), 4),
        "clipped_dark": round(float((grey <= DARK_LEVEL).mean()), 4),
        "clipped_bright": round(float((grey >= BRIGHT_LEVEL).mean()), 4),
    }


def measure(path: Path) -> dict:
    with Image.open(path) as im:
        im.draft("L", (video.SHARPNESS_SIDE, video.SHARPNESS_SIDE))
        return measure_grey(np.asarray(im.convert("L")))


def _number(value: object) -> float | None:
    return float(value) if type(value) in (int, float) else None


def medians(measures: Iterable[Mapping]) -> dict[str, float]:
    """The set's own median of each measure; a measure nothing states is absent."""
    rows = [m for m in measures if isinstance(m, Mapping)]
    found = {}
    for key in MEASURES:
        values = [v for m in rows if (v := _number(m.get(key))) is not None]
        if values:
            found[key] = statistics.median(values)
    return found


def _cause(measured: Mapping, median: Mapping, why: str | None) -> str:
    if (_number(measured.get("clipped_dark")) or 0) > MOSTLY:
        return "dark"
    if (_number(measured.get("clipped_bright")) or 0) > MOSTLY:
        return "bright"
    textured = _number(measured.get("textured_share"))
    if textured is not None:
        usual = median.get("textured_share")
        limit = min(PLAIN_OF_MEDIAN * usual, PLAIN_CEILING) if usual is not None else 0
        if textured < max(limit, PLAIN_FLOOR):
            return "plain"
    sharp, usual = _number(measured.get("sharpness")), median.get("sharpness")
    if sharp is not None and usual is not None and sharp < BLURRED_OF_MEDIAN * usual:
        return "blurred"
    if why == "too few matches":
        return "few_matches"
    if why == "separate piece":
        return "separate"
    return "other"


def reason(
    measured: Mapping | None, median: Mapping, why: str | None, best_inliers: int | None
) -> tuple[str, str] | None:
    """(cause, sentence) for a photograph the model does not hold; None when nothing says.
    `measured` is what `measure` gave for it, `median` the set's (`medians`), `why` and
    `best_inliers` the camera stage's own (`recon.sfm.placement`)."""
    cause = _cause(measured or {}, median, why)
    if cause == "other" and not why:
        return None
    if cause == "few_matches":
        best = "" if best_inliers is None else f" (best: {best_inliers})"
        return cause, f"Too few matches with the others{best}"
    said = {
        "dark": "Too dark",
        "bright": "Blown out",
        "plain": "Looks plain: little texture to match on",
        "blurred": "Looks blurred",
        "separate": "Belongs to a separate piece that did not join",
    }.get(cause)
    return cause, said or why[:1].upper() + why[1:]


__all__ = ["CAUSES", "measure", "measure_grey", "medians", "reason"]
