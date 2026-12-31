"""The headline figures of a scorecard, each with its unit: what a table across sets is built
from, and what `recon ruler compare` reads."""

from __future__ import annotations

import numpy as np

from recon.ruler import not_measured
from recon.ruler.reference_surface import TOLERANCES
from recon.ruler.repeat import BANDS
from recon.stages.mesh_textured import DEFAULT_TARGET_FACES

# Repeat figures are made from pairs of runs: one figure of a set of runs, not one of each run.
OF_PAIRS = "repeat_"
# The stages whose seconds are `mesh_seconds`.
MESH_STAGES = "mesh/"
# The tolerance the summary's F-score is at.
MIDDLE = f"{TOLERANCES[len(TOLERANCES) // 2]}x"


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
    found["pairs"] = len(values)
    return found | _not_repeats(pairs)


def _not_repeats(pairs: list[dict]) -> dict:
    apart = sorted({f"{p['a']}/{p['b']}" for p in pairs if not p["comparable"]})
    if not apart:
        return {}
    return {
        "note": "not repeats: the stage versions, the stages that ran or the photographs of"
        f" these pairs are not known to be the same: {', '.join(apart)}"
    }


def _over(card: dict, band: str) -> dict:
    """Cameras over an absolute band in at least one pair of the set."""
    again = card["repeatability"]
    if "not_measured" in again:
        return _figure(again, "cameras")
    over = again["cameras_over"]
    if "not_measured" in over:
        return _figure(over, "cameras")
    found = _figure(over[band], "cameras") | {"pairs": over["pairs"]}
    return found | _not_repeats([p for p in again["pairs"] if "cameras_over" in p])


def _triangles(whole: dict) -> dict:
    found = _per_mesh(whole, "mesh", "triangles", unit="triangles")
    counts = set(found.get("per_mesh", {}).values())
    if len(counts) > 1:
        found["note"] = (
            "the meshes differ in triangle count, so they are not the same geometry:"
            f" mesh/textured decimates to {DEFAULT_TARGET_FACES} triangles before it textures"
        )
    return found


def _mesh_seconds(cost: dict) -> dict:
    """The stages that make a mesh and its texture."""
    if "stages" not in cost:
        return _figure(cost, "s")
    rows = [r for r in cost["stages"] if str(r["stage"]).startswith(MESH_STAGES)]
    if not rows:
        return _figure(not_measured("no row of a mesh/ stage"), "s")
    return _figure(float(sum(r["seconds"] or 0.0 for r in rows)), "s")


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


def _against(card: dict, part: str) -> dict:
    """The note on a figure that rests on a reference: which one."""
    truth = card["reference"]
    files = ", ".join(sorted(truth["files"].values()))
    return {"note": f"reference: {truth['kind']} ({files})"}


def _dig(at: dict, *path: str) -> object:
    """The figure at `path`, or why there is none: the reason alone, without what stands beside
    it in the part."""
    for step in path:
        if "not_measured" in at:
            break
        if step not in at:  # with point roles, no fit of every point is said (ADR-0049)
            return not_measured("not said of points that have roles")
        at = at[step]
    if isinstance(at, dict) and "not_measured" in at:
        return not_measured(at["not_measured"])
    return at


def _reference(card: dict) -> dict:
    truth = card["reference"]
    cameras, surface, control = truth["cameras"], truth["surface"], truth["control_points"]
    out = {}
    for name, part, path, unit in (
        ("camera_position_median", cameras, ("by_positions", "position", "median"), "ref units"),
        ("camera_position_max", cameras, ("by_positions", "position", "max"), "ref units"),
        ("camera_position_median_of_scene", cameras,
         ("by_positions", "position_of_scene_size", "median"), "share of reference scene size"),
        ("camera_position_max_of_scene", cameras,
         ("by_positions", "position_of_scene_size", "max"), "share of reference scene size"),
        ("cameras_over_1pct", cameras, ("by_positions", "cameras_over", "over_1pct"), "cameras"),
        ("cameras_over_5pct", cameras, ("by_positions", "cameras_over", "over_5pct"), "cameras"),
        ("rotation_median", cameras, ("by_orientations", "rotation_deg", "median"), "degrees"),
        ("control_loo_rms", control, ("leave_one_out", "rms"), "ref units"),
        ("control_rms", control, ("residual", "rms"), "ref units"),
        ("control_median", control, ("residual", "median"), "ref units"),
    ):  # fmt: skip
        found = _figure(_dig(part, *path), unit)
        out[f"reference_{name}"] = found | ({} if "not_measured" in found else _against(card, name))
    for name, path, unit in (
        ("accuracy_median", ("accuracy", "median"), "ref units"),
        ("completeness_median", ("completeness", "median"), "ref units"),
        ("fscore", ("at", MIDDLE, "fscore"), "share, at the middle tolerance"),
    ):
        if "meshes" in surface:
            each = {m: _dig(v, *path) for m, v in surface["meshes"].items()}
            found = {"per_mesh": each, "unit": unit} | _against(card, name)
        else:
            found = _figure(_dig(surface), unit)
        out[f"reference_surface_{name}"] = found
    return out


def shown(name: str) -> str:
    """A figure's name in a table. The stored name stays, so that scorecards still compare."""
    return name.replace("reference_control_", "reference_check_point_")


def summary(card: dict) -> dict:
    seen, whole, cost = card["seen_views"], card["completeness"], card["cost"]
    surface, viewed = card["surface_agreement"], card["views_per_surface"]
    scene, working = "share of scene size", "share of working distance"
    return {
        "placed_share": _figure(_placed(card, "share_placed"), "share"),
        "posed_share": _figure(_placed(card, "posed_share"), "share"),
        "confirmed_by_pictures": _figure(_placed(card, "confirmed_by_pictures"), "photographs"),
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
        **{f"repeat_cameras_{band}": _over(card, band) for band in BANDS},
        "surface_distance_p90": _per_mesh(surface, "of_scene_size", "p90", unit=scene),
        **{
            f"surface_points_within_{level}pct": _per_mesh(
                surface, "within_of_scene_size", f"0.0{level}", unit="share of points"
            )
            for level in (1, 2)
        },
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
        "triangles": _triangles(whole),
        "covered_median": _per_mesh(whole, "covered", "median", unit="share"),
        "covered_p10": _per_mesh(whole, "covered", "p10", unit="share"),
        "area_share_in_large_pieces": _per_mesh(
            whole, "mesh", "area_share_in_large_pieces", unit="share of area"
        ),
        "area_share_in_largest_piece": _per_mesh(
            whole, "mesh", "area_share_in_largest_piece", unit="share of area"
        ),
        "detached_area_share": _per_mesh(
            whole, "mesh", "detached", "area_share", unit="share of area"
        ),
        "boundary_length": _per_mesh(
            whole, "mesh", "boundary_length_of_diagonal", unit="diagonals"
        ),
        "seen_ssim_median": _per_mesh(seen, "median", "ssim_raw", unit="SSIM"),
        "seen_ssim_p10": _per_mesh(seen, "p10", "ssim_raw", unit="SSIM"),
        "total_seconds": _figure(cost.get("total_seconds", cost), "s"),
        "mesh_seconds": _mesh_seconds(cost),
        "stage_seconds": _stage_seconds(cost),
        "peak_memory": _figure(cost.get("peak_memory_gb", cost), "GB"),
        **_reference(card),
    }
