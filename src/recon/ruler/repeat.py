"""Part 2: the same photographs reconstructed more than once, compared with one another."""

from __future__ import annotations

import itertools

import numpy as np

from recon.ruler import not_measured
from recon.ruler.load import Camera, Reconstruction, used_photographs
from recon.service.pass_cameras import similarity

OUTLIER_TIMES_MEDIAN = 10
# Below these a difference is float noise, however many times the median it is.
POSITION_FLOOR = 1e-6
ROTATION_FLOOR_DEG = 1e-3


def diameter(centres: np.ndarray) -> float:
    return max((float(np.linalg.norm(centres - c, axis=1).max()) for c in centres), default=0.0)


def _fit(source: dict, target: dict) -> tuple[list, dict | None]:
    common = sorted(source.keys() & target.keys())
    a = np.array([source[k][1] for k in common]).reshape(-1, 3)
    b = np.array([target[k][1] for k in common]).reshape(-1, 3)
    return common, similarity(a, b)


def _moved(poses: dict, fit: dict) -> dict:
    turn = np.array(fit["rotation"])
    shift = np.array(fit["translation"])
    return {k: (turn @ r, fit["scale"] * turn @ c + shift) for k, (r, c) in poses.items()}


def _angle(a: np.ndarray, b: np.ndarray) -> float:
    """Degrees between two rotations."""
    rel = a.T @ b
    sine = np.linalg.norm([rel[2, 1] - rel[1, 2], rel[0, 2] - rel[2, 0], rel[1, 0] - rel[0, 1]])
    return float(np.degrees(np.arctan2(sine / 2, (np.trace(rel) - 1) / 2)))


def _spread(keys: list, values: np.ndarray, floor: float) -> dict:
    median = float(np.median(values))
    limit = max(OUTLIER_TIMES_MEDIAN * median, floor)
    return {
        "median": median,
        "p95": float(np.percentile(values, 95)),
        "max": float(values.max()),
        "over_10x_median": [
            {"run_id": k[0], "photo_id": k[1], "difference": float(v)}
            for k, v in zip(keys, values, strict=True)
            if v > limit
        ],
    }


def compare(first: dict, second: dict, size: float) -> dict:
    """`first` and `second`: (rotation, centre) by photograph. The second is brought onto the
    first by a similarity that misplaced cameras do not bend; every common camera is reported."""
    common, fit = _fit(second, first)
    if fit is None:
        return not_measured(
            f"the {len(common)} common camera centres do not fit one another (fewer than three,"
            " all on a line, or too unlike)"
        )
    second = _moved(second, fit)
    position = np.array([np.linalg.norm(first[k][1] - second[k][1]) for k in common]) / size
    rotation = np.array([_angle(first[k][0], second[k][0]) for k in common])
    return {
        "common": len(common),
        "fit_inliers": fit["matched"],
        "fit_scale": fit["scale"],
        "position": _spread(common, position, POSITION_FLOOR),
        "rotation_deg": _spread(common, rotation, ROTATION_FLOOR_DEG),
    }


def _poses(cameras: list[Camera]) -> dict:
    return {c.key: (c.rotation, c.position) for c in cameras}


def _photographs(sheet: dict) -> set | None:
    said = used_photographs(sheet)
    return {p.get("sha256") for p in said.values()} if said else None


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


def _pairs(runs: list[Reconstruction]) -> tuple[list[dict], float | None]:
    measured = runs[0]
    if not measured.cameras:
        return [
            not_measured(
                "the measured reconstruction has no cameras.json: at the phone's poses every run"
                " has the same cameras, and comparing those would say nothing"
            )
        ], None
    reference = _poses(measured.cameras)
    size = diameter(np.array([c for _, c in reference.values()]))
    if not size > 0:
        return [not_measured("the measured reconstruction's cameras have no spread")], None
    # Every run in the measured one's frame, so that one size serves every pair.
    framed: dict[int, dict] = {0: reference}
    why: dict[int, str] = {}
    for i, run in enumerate(runs[1:], start=1):
        if not run.cameras:
            why[i] = f"{run.name} has no cameras.json"
            continue
        _, fit = _fit(_poses(run.cameras), reference)
        if fit is None:
            why[i] = f"{run.name}'s camera centres do not fit the measured reconstruction's"
        else:
            framed[i] = _moved(_poses(run.cameras), fit)
    pairs = []
    for i, j in itertools.combinations(range(len(runs)), 2):
        names = {"a": runs[i].name, "b": runs[j].name}
        if i in framed and j in framed:
            pairs.append(names | compare(framed[i], framed[j], size))
        else:
            pairs.append(names | not_measured("; ".join(why[k] for k in (i, j) if k in why)))
    return pairs, size


def repeatability(measured: Reconstruction, others: list[Reconstruction]) -> dict:
    if not others:
        return not_measured("no --repeat given")
    runs = [measured, *others]
    pairs, size = _pairs(runs)
    given = [_photographs(r.sheet) for r in runs]
    return {
        "runs": [r.identity() for r in runs],
        "same_photographs": not_measured("a datasheet lists no input photographs")
        if None in given
        else all(g == given[0] for g in given),
        "same_stage_versions": all(r.versions == measured.versions for r in runs)
        if all(r.versions for r in runs)
        else not_measured("a reconstruction has no made_with.json"),
        "placed": _placed_counts(runs),
        "scene_size": size,
        "pairs": pairs,
    }
