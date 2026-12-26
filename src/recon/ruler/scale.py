"""Part 5: known lengths against the model's."""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np

from recon.ruler import not_measured


def _length(raw: object) -> dict:
    try:
        a, b = np.array(raw["a"], float), np.array(raw["b"], float)
        name, metres = str(raw["name"]), float(raw["metres"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"--lengths: a length is not name, a, b and metres: {raw!r}") from exc
    if a.shape != (3,) or b.shape != (3,) or not math.isfinite(metres) or metres <= 0:
        raise ValueError(f"--lengths: {name} needs two points of three numbers and metres above 0")
    model = float(np.linalg.norm(a - b))
    if not math.isfinite(model):
        raise ValueError(f"--lengths: {name} has a point that is not a number")
    return {"name": name, "model_length": model, "metres": metres, "ratio": model / metres}


def scale(sheet: dict, lengths: Path | None) -> dict:
    said = sheet.get("scale") or not_measured("the datasheet has no scale block")
    if lengths is None:
        return {"datasheet_claims": said} | not_measured("no --lengths given")
    raw = json.loads(lengths.read_bytes())
    if not isinstance(raw, list) or not raw:
        return {"datasheet_claims": said} | not_measured("the --lengths file lists no length")
    found = [_length(item) for item in raw]
    ratios = [f["ratio"] for f in found]
    median = float(np.median(ratios))
    spread = (
        {"min": min(ratios), "max": max(ratios), "range_of_median": float(np.ptp(ratios) / median)}
        if len(ratios) > 1
        else not_measured("one length has no spread")
    )
    return {
        "datasheet_claims": said,
        "lengths": found,
        "ratio_median": median,
        "ratio_spread": spread,
    }
