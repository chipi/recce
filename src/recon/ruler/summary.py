"""The headline figures of a scorecard, each with its unit: what a table across sets is built
from."""

from __future__ import annotations

import numpy as np

from recon.ruler import not_measured


def _figure(value: object, unit: str) -> dict:
    if isinstance(value, dict):
        return value | {"unit": unit}
    return {"value": value, "unit": unit}


def _placed(card: dict, name: str) -> object:
    said = card["placement"][name]
    return said.get("value", said)


def _repeat(card: dict, which: str) -> object:
    again = card["repeatability"]
    if "not_measured" in again:
        return again
    pairs = [p["position"] for p in again["pairs"] if "position" in p]
    if not pairs:
        return not_measured("no pair of runs could be compared")
    values = [p[which] for p in pairs]
    return float(np.median(values) if which == "median" else max(values))


def _per_mesh(part: dict, *path: str, unit: str) -> dict:
    """One figure for every measured mesh of a part that is by mesh."""
    if "not_measured" in part:
        return _figure(part, unit)
    found = {}
    for mesh, at in part.items():
        for step in path:
            if "not_measured" in at:
                break
            at = at[step]
        found[mesh] = at
    return {"per_mesh": found, "unit": unit}


def summary(card: dict) -> dict:
    seen, whole = card["seen_views"], card["completeness"]
    cost = card["cost"]
    return {
        "placed_share": _figure(_placed(card, "share_placed"), "share"),
        "reprojection": _figure(_placed(card, "reprojection_px"), "px"),
        "repeat_position_median": _figure(_repeat(card, "median"), "share of scene size"),
        "repeat_position_max": _figure(_repeat(card, "max"), "share of scene size"),
        "covered_median": _per_mesh(whole, "covered", "median", unit="share"),
        "covered_p10": _per_mesh(whole, "covered", "p10", unit="share"),
        "largest_component_share": _per_mesh(
            whole, "mesh", "largest_component_share", unit="share of triangles"
        ),
        "boundary_length": _per_mesh(
            whole, "mesh", "boundary_length_of_diagonal", unit="diagonals"
        ),
        "seen_ssim_median": _per_mesh(seen, "median", "ssim_raw", unit="SSIM"),
        "seen_ssim_p10": _per_mesh(seen, "p10", "ssim_raw", unit="SSIM"),
        "total_seconds": _figure(cost.get("total_seconds", cost), "s"),
        "peak_memory": _figure(cost.get("peak_memory_gb", cost), "GB"),
    }
