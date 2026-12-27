"""Part 2: the same photographs reconstructed more than once, compared with one another. A pair
of runs is compared by itself, so that its figures are the same in every scorecard it is in."""

from __future__ import annotations

import itertools

import numpy as np

from recon.ruler import not_measured
from recon.ruler.blocks import blocks
from recon.ruler.gauges import camera_extent_max, scene_size, working_distance
from recon.ruler.load import Camera, Reconstruction, Runs, capture_order, used_photographs
from recon.service.pass_cameras import similarity

OUTLIER_TIMES_MEDIAN = 10
# Below these a difference is float noise, however many times the median it is.
POSITION_FLOOR = 1e-6
ROTATION_FLOOR_DEG = 1e-3
# Absolute bands, so that sets can be held against each other: the relative list cannot, its
# limit moves with the pair's own median.
POSITION_BANDS = {"over_1pct": 0.01, "over_5pct": 0.05}
ROTATION_BANDS = {"over_2deg": 2.0, "over_10deg": 10.0}
BANDS = (*POSITION_BANDS, *ROTATION_BANDS)
# Per camera differences, kept while the pairs are read and not written out.
_EACH = "_each"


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


def _over(keys: list, position: np.ndarray, rotation: np.ndarray) -> dict[str, set]:
    found = {}
    for values, limits in ((position, POSITION_BANDS), (rotation, ROTATION_BANDS)):
        for name, limit in limits.items():
            found[name] = {k for k, v in zip(keys, values, strict=True) if v > limit}
    return found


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
        "cameras_over": {
            name: len(keys) for name, keys in _over(common, apart / size, rotation).items()
        },
        _EACH: (common, apart / size, rotation),
        "position": _summed(apart / size)
        | {"relative_over_10x_median": _odd(common, apart / size, POSITION_FLOOR)},
        "position_of_working_distance": _summed(apart / distance) if distance else none,
        "rotation_deg": _summed(rotation)
        | {"relative_over_10x_median": _odd(common, rotation, ROTATION_FLOOR_DEG)},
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


def _same_stages(runs: list[Reconstruction]) -> object:
    return _same([r.stages_ran for r in runs], "a datasheet does not say which stages ran")


def _order(run: Reconstruction) -> tuple[str, str]:
    return (str(run.sheet.get("reconstruction")), run.name)


def _pair(a: Reconstruction, b: Reconstruction) -> dict:
    """The pair in the order of the reconstructions' ids, whichever run is being measured."""
    a, b = sorted((a, b), key=_order)
    photographs, versions = _same_photographs([a, b]), _same_versions([a, b])
    stages = _same_stages([a, b])
    said = {
        "a": a.name,
        "b": b.name,
        "same_photographs": photographs,
        "same_stage_versions": versions,
        "same_stages_ran": stages,
        "comparable": photographs is True and versions is True and stages is True,
    }
    if missing := [r.name for r in (a, b) if not r.cameras]:
        return said | not_measured(
            f"{' and '.join(missing)}: no cameras.json (at the phone's poses every run has the"
            " same cameras, and comparing those would say nothing)"
        )
    points = a.sparse_points
    distance = working_distance(a.cameras, points) if points is not None else None
    return said | compare(a.cameras, b.cameras, distance)


def _odd_in(pair: dict) -> set:
    entries = [
        *pair["position"]["relative_over_10x_median"],
        *pair["rotation_deg"]["relative_over_10x_median"],
    ]
    return {(e["run_id"], e["photo_id"]) for e in entries}


def stability(pairs: list[dict], runs: list[str]) -> dict:
    """For each camera listed in any pair: whether it is odd wherever it appears, or only in the
    pairs with one run."""
    if len(runs) < 3:
        return not_measured("needs three runs or more")
    measured = [p for p in pairs if "position" in p]
    odd = [_odd_in(p) for p in measured]
    unstable, one_run, other = [], {}, []
    for key in sorted(set().union(*odd)) if odd else []:
        named = {"run_id": key[0], "photo_id": key[1]}
        seen = [
            ((p["a"], p["b"]), key in found)
            for p, found in zip(measured, odd, strict=True)
            if named in p["cameras"]
        ]
        listed = [flag for _, flag in seen]
        culprits = [
            run
            for run in runs
            if all(flag == (run in names) for names, flag in seen)
            and any(run in names for names, _ in seen)
        ]
        if len(seen) > 1 and all(listed):
            unstable.append(named)
        elif len(culprits) == 1 and sum(listed) > 1:
            one_run.setdefault(culprits[0], []).append(named)
        else:
            other.append(named)
    return {
        "rule": "relative: listed where the difference is over 10 times the pair's median",
        "unstable_in_every_run": unstable,
        "placed_differently_in": one_run,
        "no_pattern": other,
    }


def _blocks_of(across: dict, pairs: list[dict], runs: Runs | None) -> dict:
    groups = [
        ("unstable in every run", across["unstable_in_every_run"]),
        *(
            (f"placed differently in {run}", cameras)
            for run, cameras in across["placed_differently_in"].items()
        ),
        ("no pattern", across["no_pattern"]),
    ]
    differences: dict[tuple, list] = {}
    every = set()
    for pair in pairs:
        if _EACH not in pair:
            continue
        for key, position, rotation in zip(*pair[_EACH], strict=True):
            every.add(key)
            differences.setdefault(key, []).append(
                (float(position), float(rotation), (pair["a"], pair["b"]))
            )
    order, source = capture_order(every, runs)
    return {"capture_order": source, "blocks": blocks(groups, order, differences)}


def pooled(pairs: list[dict]) -> dict:
    """Of each band, the cameras over it in at least one pair."""
    found: dict[str, set] = {name: set() for name in BANDS}
    compared = 0
    for pair in pairs:
        if _EACH not in pair:
            continue
        compared += 1
        for name, keys in _over(*pair[_EACH]).items():
            found[name] |= keys
    if not compared:
        return not_measured("no pair of runs could be compared")
    return {name: len(keys) for name, keys in found.items()} | {"pairs": compared}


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


def repeatability(
    measured: Reconstruction, others: list[Reconstruction], folder_of_runs: Runs | None = None
) -> dict:
    if not others:
        return not_measured("no --repeat given")
    runs = [measured, *others]
    pairs = [_pair(a, b) for a, b in itertools.combinations(runs, 2)]
    extent = {
        r.name: camera_extent_max(np.array([c.position for c in r.cameras]))
        for r in runs
        if r.cameras
    }
    across = stability(pairs, [r.name for r in runs])
    if "not_measured" not in across:
        across |= _blocks_of(across, pairs, folder_of_runs)
    over = pooled(pairs)
    for pair in pairs:
        pair.pop(_EACH, None)
    return {
        "runs": [r.identity() for r in runs],
        "same_photographs": _same_photographs(runs),
        "same_stage_versions": _same_versions(runs),
        "same_stages_ran": _same_stages(runs),
        "placed": _placed_counts(runs),
        "camera_extent_max": extent,
        "cameras_over": over,
        "cameras_across_runs": across,
        "pairs": pairs,
    }
