"""A full pass's cameras in the Studio: checked as they come from a node, and the way from the
preview's frame to the pass's.

The two are reconstructions of their own for a set without a phone's poses, with different
origins, scales and orientations; the camera centres they share say how one lies in the other.
A camera is `position` and a 3x3 camera-to-world `rotation`, OpenCV camera axes
(recon.sfm.model_cameras)."""

from __future__ import annotations

import itertools
import json
import math

import numpy as np

from recon import limits
from recon.safe import safe_name
from recon.stages import CAMERA_MODELS
from recon.stages.sfm_colmap import MAX_CAMERA_POINTS

# Triples tried for the transform; every one of a set this small, a sample of a larger one.
MAX_TRIPLES = 500
# A fit whose error is this share of the cameras' spread says the two sets are not one scene.
MAX_RMS_SHARE = 0.2


def _numbers(value: object, count: int, what: str) -> list[float]:
    if not isinstance(value, list) or len(value) != count:
        raise ValueError(f"{what} is not {count} numbers")
    if not all(type(v) in (int, float) and math.isfinite(v) for v in value):
        raise ValueError(f"{what} holds something that is not a number")
    return value


def _camera(raw: object) -> dict:
    if not isinstance(raw, dict):
        raise ValueError("a camera is not an object")
    out = {k: safe_name(raw.get(k), what=k) for k in ("run_id", "photo_id")}
    out["position"] = _numbers(raw.get("position"), 3, "position")
    rotation = raw.get("rotation")
    if not isinstance(rotation, list) or len(rotation) != 3:
        raise ValueError("rotation is not 3x3")
    out["rotation"] = [_numbers(row, 3, "rotation") for row in rotation]
    turn = np.array(out["rotation"], float)
    if not np.allclose(turn.T @ turn, np.eye(3), atol=1e-3) or np.linalg.det(turn) < 0:
        raise ValueError("rotation is not a rotation")
    for key in ("width", "height"):
        if type(raw.get(key)) is not int or not 0 < raw[key] <= 100_000:
            raise ValueError(f"{key} is not a size")
        out[key] = raw[key]
    fx, fy, cx, cy = _numbers([raw.get(k) for k in ("fx", "fy", "cx", "cy")], 4, "intrinsics")
    if fx <= 0 or fy <= 0:
        raise ValueError("a focal length is not positive")
    if raw.get("model") not in CAMERA_MODELS:
        raise ValueError("an unknown camera model")
    return out | {"fx": fx, "fy": fy, "cx": cx, "cy": cy, "model": raw["model"]}


def parse(data: bytes) -> dict:
    """`sfm_cameras` as the Studio keeps and serves it; ValueError when it is not one."""
    doc = json.loads(data)
    if not isinstance(doc, dict) or not isinstance(doc.get("cameras"), list):
        raise ValueError("no list of cameras")
    points = doc.get("points") or []
    if len(doc["cameras"]) > limits.PHOTOGRAPHS or not isinstance(points, list):
        raise ValueError("too many cameras")
    if len(points) > MAX_CAMERA_POINTS:
        raise ValueError("too many points")
    return {
        "cameras": [_camera(c) for c in doc["cameras"]],
        "points": [_numbers(p, 6, "a point") for p in points] or None,
    }


def _umeyama(source: np.ndarray, target: np.ndarray) -> tuple[float, np.ndarray, np.ndarray]:
    """`s, R, t` with `target = s R source + t`, least squares."""
    mu_s, mu_t = source.mean(axis=0), target.mean(axis=0)
    a, b = source - mu_s, target - mu_t
    u, d, vt = np.linalg.svd(b.T @ a / len(source))
    sign = np.diag([1.0, 1.0, np.sign(np.linalg.det(u @ vt))])
    rotation = u @ sign @ vt
    scale = float(np.trace(np.diag(d) @ sign) / np.mean(np.sum(a**2, axis=1)))
    return scale, rotation, mu_t - scale * rotation @ mu_s


def _spans_a_plane(points: np.ndarray) -> bool:
    s = np.linalg.svd(points - points.mean(axis=0), compute_uv=False)
    return bool(s[0] > 0 and s[1] > 1e-3 * s[0])


def _errors(fit: tuple, source: np.ndarray, target: np.ndarray) -> np.ndarray:
    scale, rotation, shift = fit
    return np.linalg.norm(scale * source @ rotation.T + shift - target, axis=1)


def similarity(source: np.ndarray, target: np.ndarray) -> dict | None:
    """The similarity from `source` points onto the matching `target` ones, by least median of
    squares over triples and a refit on the inliers, so that misplaced cameras do not bend it.
    None when fewer than three span a plane, or the two do not fit one another."""
    n = len(source)
    if n < 3 or not (_spans_a_plane(source) and _spans_a_plane(target)):
        return None
    if math.comb(n, 3) <= MAX_TRIPLES:
        triples = list(itertools.combinations(range(n), 3))
    else:
        rng = np.random.default_rng(0)
        triples = [rng.choice(n, 3, replace=False) for _ in range(MAX_TRIPLES)]
    fits = [
        _umeyama(source[list(t)], target[list(t)])
        for t in triples
        if _spans_a_plane(source[list(t)])
    ]
    if not fits:
        return None
    best = min(fits, key=lambda f: float(np.median(_errors(f, source, target))))
    errors = _errors(best, source, target)
    spread = float(np.median(np.linalg.norm(target - np.median(target, axis=0), axis=1)))
    inliers = errors <= max(3 * float(np.median(errors)), 0.01 * spread)
    if inliers.sum() < 3 or not _spans_a_plane(source[inliers]):
        return None
    scale, rotation, shift = _umeyama(source[inliers], target[inliers])
    residual = _errors((scale, rotation, shift), source[inliers], target[inliers])
    rms = float(np.sqrt(np.mean(residual**2)))
    if not scale > 0 or rms > MAX_RMS_SHARE * spread:
        return None
    return {
        "scale": scale,
        "rotation": rotation.tolist(),
        "translation": shift.tolist(),
        "rms": rms,
        "matched": int(inliers.sum()),
    }


def _shared(preview: list[dict], cameras: list[dict]) -> tuple[np.ndarray, np.ndarray]:
    """The centres of the photographs both have placed, preview's first."""
    placed = {
        (c.get("run_id"), c.get("photo_id")): c["position"] for c in preview if c.get("position")
    }
    pairs = [
        ([placed[key]["x"], placed[key]["y"], placed[key]["z"]], c["position"])
        for c in cameras
        if (key := (c["run_id"], c["photo_id"])) in placed
    ]
    return np.array([p for p, _ in pairs], float), np.array([q for _, q in pairs], float)


def from_preview(preview: list[dict], cameras: list[dict], own_frame: bool) -> dict | None:
    """The preview's frame onto the pass's. A pass at the phone's poses is already in it (its
    own refinement was brought back by the similarity it reports as `sim3_scale`)."""
    source, target = _shared(preview, cameras)
    if not own_frame:
        return {
            "scale": 1.0,
            "rotation": np.eye(3).tolist(),
            "translation": [0.0, 0.0, 0.0],
            "rms": 0.0,
            "matched": len(source),
        }
    return similarity(source, target)


def own_frame(sheet: dict) -> bool:
    """Whether the pass solved its own cameras, in a frame of its own: photographs alone."""
    sfm = sheet.get("sfm") or {}
    return "upright" in sfm and not (sheet.get("mesh") or {}).get("poses")


def frame(sheet: dict) -> dict:
    said = sheet.get("frame") if isinstance(sheet.get("frame"), dict) else {}
    upright = ((sheet.get("sfm") or {}).get("upright") or {}).get("determined") is True
    up = said.get("up") or ("+z" if upright else None)
    return {"name": said.get("name") or "model", "up": up}
