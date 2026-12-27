"""The headline figures of a scorecard, each with its unit: what a table across sets is built
from, and what `recon ruler compare` reads."""

from __future__ import annotations

import numpy as np

from recon.ruler import not_measured

# Repeat figures are made from pairs of runs: one figure of a set of runs, not one of each run.
OF_PAIRS = "repeat_"


def _figure(value: object, unit: str) -> dict:
    if isinstance(value, dict):
        return value | {"unit": unit}
    return {"value": value, "unit": unit}


def _placed(card: dict, name: str) -> object:
    said = card["placement"][name]
    return said.get("value", said)


def _repeat(card: dict, gauge: str, which: str, unit: str) -> dict:
    again = card["repeatability"]
    if "not_measured" in again:
        return _figure(again, unit)
    pairs = [p for p in again["pairs"] if "median" in p.get(gauge, {})]
    if not pairs:
        return _figure(not_measured("no pair of runs could be compared"), unit)
    values = [p[gauge][which] for p in pairs]
    found = _figure(float(np.median(values) if which == "median" else max(values)), unit)
    if apart := sorted({f"{p['a']}/{p['b']}" for p in pairs if not p["comparable"]}):
        found["note"] = (
            "not repeats: the stage versions or the photographs of these pairs are not known to"
            f" be the same: {', '.join(apart)}"
        )
    return found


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


def _stage_seconds(cost: dict) -> dict:
    if "stages" not in cost:
        return _figure(cost, "s")
    found: dict[str, dict] = {}
    for row in cost["stages"]:
        at = found.setdefault(row["stage"], {"node": row["node"], "seconds": 0.0})
        at["seconds"] += row["seconds"] or 0.0
        if row["node"] != at["node"]:
            at["node"] = "+".join(sorted({*at["node"].split("+"), row["node"]}))
    return {"per_stage": found, "unit": "s"}


def summary(card: dict) -> dict:
    seen, whole, cost = card["seen_views"], card["completeness"], card["cost"]
    surface, viewed = card["surface_agreement"], card["views_per_surface"]
    scene, working = "share of scene size", "share of working distance"
    pieces = "area_share_in_large_pieces"
    return {
        "placed_share": _figure(_placed(card, "share_placed"), "share"),
        "reprojection_px": _figure(_placed(card, "reprojection_px"), "px"),
        "sparse_points": _figure(_placed(card, "sparse_points"), "points"),
        "mean_track_length": _figure(_placed(card, "mean_track_length"), "photographs per point"),
        "repeat_position_median": _repeat(card, "position", "median", scene),
        "repeat_position_max": _repeat(card, "position", "max", scene),
        "repeat_position_median_working": _repeat(
            card, "position_of_working_distance", "median", working
        ),
        "repeat_position_max_working": _repeat(
            card, "position_of_working_distance", "max", working
        ),
        "surface_distance_median": _per_mesh(surface, "of_scene_size", "median", unit=scene),
        "surface_distance_p90": _per_mesh(surface, "of_scene_size", "p90", unit=scene),
        "surface_points_within_1pct": _per_mesh(
            surface, "within_of_scene_size", "0.01", unit="share of points"
        ),
        "surface_hidden_points": _per_mesh(surface, "hidden", "share", unit="share of points"),
        "views_per_surface_median": _per_mesh(viewed, "median_views", unit="cameras"),
        **{
            f"surface_seen_by_under_{n}": _per_mesh(
                viewed, "share_seen_by_fewer_than", n, unit="share of surface"
            )
            for n in ("2", "3", "5")
        },
        "view_angle_median": _per_mesh(viewed, "largest_angle_deg", "median", unit="degrees"),
        "surface_view_angle_under_10": _per_mesh(
            viewed, "largest_angle_deg", "share_under", "10", unit="share of surface seen twice"
        ),
        "covered_median": _per_mesh(whole, "covered", "median", unit="share"),
        "covered_p10": _per_mesh(whole, "covered", "p10", unit="share"),
        "area_share_in_large_pieces": _per_mesh(whole, "mesh", pieces, unit="share of area"),
        "pieces_for_90_percent_area": _per_mesh(
            whole, "mesh", "pieces_for_90_percent_area", unit="pieces"
        ),
        "boundary_length": _per_mesh(
            whole, "mesh", "boundary_length_of_diagonal", unit="diagonals"
        ),
        "seen_ssim_median": _per_mesh(seen, "median", "ssim_raw", unit="SSIM"),
        "seen_ssim_p10": _per_mesh(seen, "p10", "ssim_raw", unit="SSIM"),
        "seen_compared_share": _per_mesh(seen, "median", "compared_share", unit="share"),
        "total_seconds": _figure(cost.get("total_seconds", cost), "s"),
        "stage_seconds": _stage_seconds(cost),
        "peak_memory": _figure(cost.get("peak_memory_gb", cost), "GB"),
    }
