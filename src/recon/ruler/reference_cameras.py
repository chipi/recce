"""Part 5, against reference cameras: each placed camera against the pose a reference states for
the same photograph."""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np

from recon import capture_set
from recon.ruler import alignment, not_measured
from recon.ruler.alignment import Fit
from recon.ruler.gauges import scene_size
from recon.ruler.load import Camera, Runs
from recon.ruler.names import given, matched, name_of
from recon.ruler.repeat import POSITION_BANDS, ROTATION_BANDS

# Candidates tried for the alignment on orientations.
_MOST_TRIED = 500
# Cameras within this of the best candidate's turn are its inliers, at the least.
_LEAST_ANGLE_DEG = 1.0
_STEPS = 20


def _pose(name: object, position: object, rotation: object) -> tuple[str, np.ndarray, np.ndarray]:
    centre, turn = np.array(position, float), np.array(rotation, float)
    if centre.shape != (3,) or turn.shape != (3, 3) or not np.isfinite(centre).all():
        raise ValueError(f"reference cameras: {name} is no position and 3x3 rotation")
    if not np.allclose(turn.T @ turn, np.eye(3), atol=1e-3) or np.linalg.det(turn) < 0:
        raise ValueError(f"reference cameras: {name} has no rotation")
    return str(name), centre, turn


def _colmap(folder: Path) -> list[tuple[str, np.ndarray, np.ndarray]]:
    text = (folder / "images.txt").read_text()
    lines = [line for line in text.splitlines() if not line.startswith("#")]
    found = []
    for line in lines[::2]:  # the other lines are the points of each image
        said = line.split()
        if len(said) < 10:
            continue
        w, x, y, z = (float(v) for v in said[1:5])
        from_world = np.array(capture_set.quat_to_matrix(x, y, z, w))
        centre = -from_world.T @ np.array([float(v) for v in said[5:8]])
        found.append(_pose(" ".join(said[9:]), centre, from_world.T))
    return found


def read(path: Path) -> dict[str, tuple[np.ndarray, np.ndarray]]:
    """By photograph name: the centre and the camera-to-world rotation (OpenCV axes), from a
    COLMAP text model's folder or a JSON list of `{photo, position, rotation}`."""
    if path.is_dir():
        poses = _colmap(path)
    else:
        said = json.loads(path.read_bytes())
        if not isinstance(said, list):
            raise ValueError("reference cameras: not a list")
        poses = [_pose(p["photo"], p["position"], p["rotation"]) for p in said]
    found = {name: (centre, turn) for name, centre, turn in poses}
    if not found or len(found) != len(poses):
        raise ValueError("reference cameras: none, or a photograph twice")
    return found


def angle(a: np.ndarray, b: np.ndarray) -> float:
    """Degrees between two rotations."""
    rel = a.T @ b
    sine = np.linalg.norm([rel[2, 1] - rel[1, 2], rel[0, 2] - rel[2, 0], rel[1, 0] - rel[0, 1]])
    return float(np.degrees(np.arctan2(sine / 2, (np.trace(rel) - 1) / 2)))


def _mean_turn(turns: np.ndarray) -> np.ndarray:
    u, _, vt = np.linalg.svd(turns.sum(axis=0))
    return u @ np.diag([1.0, 1.0, np.sign(np.linalg.det(u @ vt))]) @ vt


def align_orientations(mine: np.ndarray, theirs: np.ndarray) -> np.ndarray:
    """The turn that brings the model's orientations onto the reference's: the camera's own turn
    with the least median angle to the others', then the mean of those near it."""
    each = theirs @ mine.transpose(0, 2, 1)
    tried = np.unique(np.linspace(0, len(each) - 1, _MOST_TRIED).round().astype(int))

    def angles(turn: np.ndarray) -> np.ndarray:
        cosine = (np.einsum("nij,ij->n", each, turn) - 1) / 2
        return np.degrees(np.arccos(np.clip(cosine, -1, 1)))

    best = min(tried, key=lambda i: float(np.median(angles(each[i]))))
    off = angles(each[best])
    return _mean_turn(each[off <= max(3 * float(np.median(off)), _LEAST_ANGLE_DEG)])


def fit_about(mine: np.ndarray, theirs: np.ndarray, turn: np.ndarray) -> Fit | None:
    """Scale and shift for a turn already known, least squares on the inliers, so that misplaced
    cameras do not bend them."""
    turned = mine @ turn.T
    spread_mine = np.linalg.norm(turned - np.median(turned, axis=0), axis=1)
    spread_theirs = np.linalg.norm(theirs - np.median(theirs, axis=0), axis=1)
    if not np.median(spread_mine) > 0:
        return None
    scale = float(np.median(spread_theirs) / np.median(spread_mine))
    shift = np.median(theirs - scale * turned, axis=0)
    spread = float(np.median(spread_theirs))
    for _ in range(_STEPS):
        off = np.linalg.norm(scale * turned + shift - theirs, axis=1)
        near = off <= max(3 * float(np.median(off)), 0.01 * spread)
        a, b = turned[near] - turned[near].mean(axis=0), theirs[near] - theirs[near].mean(axis=0)
        if near.sum() < 2 or not np.sum(a**2) > 0:
            return None
        scale = float(np.sum(a * b) / np.sum(a**2))
        shift = theirs[near].mean(axis=0) - scale * turned[near].mean(axis=0)
    return Fit(scale, turn, shift) if scale > 0 else None


def _summed(values: np.ndarray) -> dict:
    return {
        "median": float(np.median(values)),
        "p95": float(np.percentile(values, 95)),
        "max": float(values.max()),
    }


def _against(fit: Fit, centres: tuple, turns: tuple, size: float) -> tuple[dict, list]:
    """The errors of every common camera under one alignment."""
    mine, theirs = centres
    off = np.linalg.norm(fit(mine) - theirs, axis=1)
    degrees = np.array([angle(b, fit.turn @ a) for a, b in zip(*turns, strict=True)])
    over = {name: int((off > share * size).sum()) for name, share in POSITION_BANDS.items()}
    over |= {name: int((degrees > limit).sum()) for name, limit in ROTATION_BANDS.items()}
    said = {
        "fit": fit.stated(),
        "position": _summed(off),
        "position_of_scene_size": _summed(off / size),
        "rotation_deg": _summed(degrees),
        "cameras_over": over,
    }
    each = [
        {"position": float(p), "position_of_scene_size": float(p / size), "rotation_deg": float(r)}
        for p, r in zip(off, degrees, strict=True)
    ]
    return said, each


def compare(
    path: Path, sheet: dict, cameras: list[Camera] | None, why: str, runs: Runs | None
) -> tuple[dict, Fit | None]:
    """The figures, and the model's alignment onto the reference for the other parts: the one
    fitted on positions, else the one on orientations."""
    if not cameras:
        return not_measured(why), None
    reference = read(path)
    keys = given(sheet, runs, cameras)
    pairs, twice = matched(sorted(reference), keys, runs)
    placed = {c.key: c for c in cameras}
    common = [name for name, key in pairs.items() if key in placed]
    size = scene_size(np.array([centre for centre, _ in reference.values()]))
    head = {
        "reference_cameras": len(reference),
        "matched_photographs": len(pairs),
        "common": len(common),
        "not_placed": [
            {"run_id": key[0], "photo_id": key[1], "name": name}
            for name, key in pairs.items()
            if key not in placed
        ],
        "reference_not_given": len(reference) - len(pairs) - len(twice),
        "ambiguous_names": twice,
        "placed_without_reference": len(placed.keys() - set(pairs.values())),
        "scene_size": size,
    }
    if len(common) < 3 or not size > 0:
        return head | not_measured("fewer than three cameras in common with the reference"), None
    cams = [placed[pairs[name]] for name in common]
    centres = (
        np.array([c.position for c in cams]),
        np.array([reference[name][0] for name in common]),
    )
    turns = (
        np.array([c.rotation for c in cams]),
        np.array([reference[name][1] for name in common]),
    )
    by_positions = alignment.robust(*centres)
    oriented = fit_about(*centres, align_orientations(*turns))
    out = head | {"not_placed_count": len(head["not_placed"])}
    each = [
        {"run_id": c.run_id, "photo_id": c.photo_id, "name": name_of(c.key, runs)} for c in cams
    ]
    fits = {
        "by_positions": by_positions[0] if by_positions else None,
        "by_orientations": oriented,
    }
    for label, fit in fits.items():
        if fit is None:
            out[label] = not_measured("the camera centres do not fit the reference's")
            continue
        out[label], errors = _against(fit, centres, turns, size)
        for row, error in zip(each, errors, strict=True):
            row[label] = error
    if by_positions:
        out["by_positions"]["fit"] |= by_positions[1]
    chosen = fits["by_positions"] or fits["by_orientations"]
    if chosen is None or not math.isfinite(chosen.scale):
        return out | {"per_camera": each}, None
    return out | {"reference_units_per_model_unit": chosen.scale, "per_camera": each}, chosen
