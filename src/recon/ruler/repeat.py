"""Part 2: the same photographs reconstructed more than once, compared with one another. A pair
of runs is compared by itself, so that its figures are the same in every scorecard it is in."""

from __future__ import annotations

import itertools

import numpy as np

from recon.ruler import not_measured
from recon.ruler.gauges import camera_extent_max, scene_size, working_distance
from recon.ruler.load import Camera, Reconstruction, used_photographs
from recon.service.pass_cameras import similarity

OUTLIER_TIMES_MEDIAN = 10
# Below these a difference is float noise, however many times the median it is.
POSITION_FLOOR = 1e-6
ROTATION_FLOOR_DEG = 1e-3


def _poses(cameras: list[Camera]) -> dict:
    return {c.key: (c.rotation, c.position) for c in cameras}


def _angle(a: np.ndarray, b: np.ndarray) -> float:
    """Degrees between two rotations."""
    rel = a.T @ b
    sine = np.linalg.norm([rel[2, 1] - rel[1, 2], rel[0, 2] - rel[2, 0], rel[1, 0] - rel[0, 1]])
    return float(np.degrees(np.arctan2(sine / 2, (np.trace(rel) - 1) / 2)))


def _summed(values: np.ndarray) -> dict:
    return {
        "median": float(np.median(values)),
        "p95": float(np.percentile(values, 95)),
        "max": float(values.max()),
    }


def _odd(keys: list, values: np.ndarray, floor: float) -> list[dict]:
    limit = max(OUTLIER_TIMES_MEDIAN * float(np.median(values)), floor)
    return [
        {"run_id": k[0], "photo_id": k[1], "difference": float(v)}
        for k, v in zip(keys, values, strict=True)
        if v > limit
    ]


def compare(a: list[Camera], b: list[Camera], distance: float | None) -> dict:
    """Run `b` brought onto run `a` by one similarity that misplaced cameras do not bend; every
    common camera is reported. `distance`: a's working distance."""
    first, second = _poses(a), _poses(b)
    common = sorted(first.keys() & second.keys())
    fit = similarity(
        np.array([second[k][1] for k in common]).reshape(-1, 3),
        np.array([first[k][1] for k in common]).reshape(-1, 3),
    )
    size = scene_size(np.array([c.position for c in a]))
    if fit is None or not size > 0:
        return not_measured(
            f"the {len(common)} common camera centres do not fit one another (fewer than three,"
            " all on a line, or too unlike)"
        )
    turn, shift = np.array(fit["rotation"]), np.array(fit["translation"])
    apart = np.array(
        [np.linalg.norm(first[k][1] - (fit["scale"] * turn @ second[k][1] + shift)) for k in common]
    )
    rotation = np.array([_angle(first[k][0], turn @ second[k][0]) for k in common])
    none = not_measured("the first run of the pair keeps no sparse points")
    return {
        "common": len(common),
        "cameras": [{"run_id": k[0], "photo_id": k[1]} for k in common],
        "fit": {
            "scale": fit["scale"],
            "inliers": fit["matched"],
            "rms": fit["rms"],
            "rms_of_scene_size": fit["rms"] / size,
        },
        "scene_size": size,
        "working_distance": distance if distance else none,
        "position": _summed(apart / size)
        | {"over_10x_median": _odd(common, apart / size, POSITION_FLOOR)},
        "position_of_working_distance": _summed(apart / distance) if distance else none,
        "rotation_deg": _summed(rotation)
        | {"over_10x_median": _odd(common, rotation, ROTATION_FLOOR_DEG)},
    }


def _photographs(sheet: dict) -> set | None:
    said = used_photographs(sheet)
    return {p.get("sha256") for p in said.values()} if said else None


def _same(values: list, missing: str) -> object:
    if any(v is None for v in values):
        return not_measured(missing)
    return all(v == values[0] for v in values)


def _same_photographs(runs: list[Reconstruction]) -> object:
    return _same([_photographs(r.sheet) for r in runs], "a datasheet lists no input photographs")


def _same_versions(runs: list[Reconstruction]) -> object:
    return _same([r.versions for r in runs], "a reconstruction has no made_with.json")


def _order(run: Reconstruction) -> tuple[str, str]:
    return (str(run.sheet.get("reconstruction")), run.name)


def _pair(a: Reconstruction, b: Reconstruction) -> dict:
    """The pair in the order of the reconstructions' ids, whichever run is being measured."""
    a, b = sorted((a, b), key=_order)
    photographs, versions = _same_photographs([a, b]), _same_versions([a, b])
    said = {
        "a": a.name,
        "b": b.name,
        "same_photographs": photographs,
        "same_stage_versions": versions,
        "comparable": photographs is True and versions is True,
    }
    if missing := [r.name for r in (a, b) if not r.cameras]:
        return said | not_measured(
            f"{' and '.join(missing)}: no cameras.json (at the phone's poses every run has the"
            " same cameras, and comparing those would say nothing)"
        )
    points = a.sparse_points
    distance = working_distance(a.cameras, points) if points is not None else None
    return said | compare(a.cameras, b.cameras, distance)


def stability(pairs: list[dict], runs: list[str]) -> dict:
    """For each camera listed in any pair: whether it is odd wherever it appears, or only in the
    pairs with one run."""
    if len(runs) < 3:
        return not_measured("needs three runs or more")
    measured = [p for p in pairs if "position" in p]
    listed: dict[tuple, list[bool]] = {}
    odd = []
    for pair in measured:
        entries = pair["position"]["over_10x_median"] + pair["rotation_deg"]["over_10x_median"]
        odd.append({(e["run_id"], e["photo_id"]) for e in entries})
    unstable, one_run, other = [], {}, []
    for key in sorted(set().union(*odd)) if odd else []:
        named = {"run_id": key[0], "photo_id": key[1]}
        seen = [
            ((p["a"], p["b"]), key in found)
            for p, found in zip(measured, odd, strict=True)
            if named in p["cameras"]
        ]
        listed[key] = [flag for _, flag in seen]
        culprits = [
            run
            for run in runs
            if all(flag == (run in names) for names, flag in seen)
            and any(run in names for names, _ in seen)
        ]
        if len(seen) > 1 and all(listed[key]):
            unstable.append(named)
        elif len(culprits) == 1 and sum(listed[key]) > 1:
            one_run.setdefault(culprits[0], []).append(named)
        else:
            other.append(named)
    return {
        "unstable_in_every_run": unstable,
        "placed_differently_in": one_run,
        "no_pattern": other,
    }


def _placed_counts(runs: list[Reconstruction]) -> dict:
    values = [(r.sheet.get("registration") or {}).get("registered") for r in runs]
    if any(v is None for v in values):
        return not_measured("a datasheet does not state registration.registered")
    return {
        "values": values,
        "min": min(values),
        "max": max(values),
        "range": max(values) - min(values),
    }


def repeatability(measured: Reconstruction, others: list[Reconstruction]) -> dict:
    if not others:
        return not_measured("no --repeat given")
    runs = [measured, *others]
    pairs = [_pair(a, b) for a, b in itertools.combinations(runs, 2)]
    extent = {
        r.name: camera_extent_max(np.array([c.position for c in r.cameras]))
        for r in runs
        if r.cameras
    }
    return {
        "runs": [r.identity() for r in runs],
        "same_photographs": _same_photographs(runs),
        "same_stage_versions": _same_versions(runs),
        "placed": _placed_counts(runs),
        "camera_extent_max": extent,
        "cameras_across_runs": stability(pairs, [r.name for r in runs]),
        "pairs": pairs,
    }
