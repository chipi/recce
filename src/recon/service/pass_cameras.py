"""A full pass's cameras in the Studio: checked as they come from a node, and the way from the
preview's frame to the pass's.

The two are reconstructions of their own for a set without a phone's poses, with different
origins, scales and orientations; the camera centres they share say how one lies in the other.
A camera is `position` and a 3x3 camera-to-world `rotation`, OpenCV camera axes
(recon.sfm.model_cameras)."""

from __future__ import annotations

import json
import math

import numpy as np

from recon import limits
from recon.safe import safe_name
from recon.similarity import errors as _errors
from recon.similarity import robust_similarity, spans_a_plane
from recon.similarity import spread as _spread
from recon.stages import CAMERA_MODELS
from recon.stages.sfm_colmap import MAX_CAMERA_POINTS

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


def _fitted(source: np.ndarray, target: np.ndarray) -> tuple[dict, float] | None:
    """The robust fit, and its error as a share of the targets' spread."""
    found = robust_similarity(source, target)
    if found is None:
        return None
    (scale, rotation, shift), inliers = found
    residual = _errors((scale, rotation, shift), source[inliers], target[inliers])
    rms = float(np.sqrt(np.mean(residual**2)))
    if not scale > 0:
        return None
    wide = _spread(target)
    fit = {
        "scale": scale,
        "rotation": rotation.tolist(),
        "translation": shift.tolist(),
        "rms": rms,
        "matched": int(inliers.sum()),
    }
    return fit, rms / wide if wide > 0 else (math.inf if rms > 0 else 0.0)


def in_place(matched: int) -> dict:
    return {
        "scale": 1.0,
        "rotation": np.eye(3).tolist(),
        "translation": [0.0, 0.0, 0.0],
        "rms": 0.0,
        "matched": matched,
    }


def similarity(source: np.ndarray, target: np.ndarray) -> dict | None:
    """The similarity from `source` points onto the matching `target` ones. None when fewer than
    three span a plane, or the two do not fit one another."""
    found = _fitted(source, target)
    return found[0] if found and found[1] <= MAX_RMS_SHARE else None


def between(a: list[dict], b: list[dict]) -> dict:
    """The way from pass `b`'s frame into pass `a`'s, by the centres of the photographs both
    placed; or why there is none, with the figures that say so."""
    placed = {(c["run_id"], c["photo_id"]): c["position"] for c in a}
    pairs = [
        (c["position"], placed[key]) for c in b if (key := (c["run_id"], c["photo_id"])) in placed
    ]
    said = {
        "fit": None,
        "why": None,
        "shared": len(pairs),
        "placed": {"a": len(a), "b": len(b)},
        "error_share": None,
        "error_limit": MAX_RMS_SHARE,
        "same_frame": False,
    }
    if not a or not b:
        return said | {"why": "no_cameras"}
    if len(pairs) < 3:
        return said | {"why": "few_shared"}
    source = np.array([p for p, _ in pairs], float)
    target = np.array([q for _, q in pairs], float)
    if not (spans_a_plane(source) and spans_a_plane(target)):
        return said | {"why": "on_a_line"}
    found = _fitted(source, target)
    if found and found[1] <= MAX_RMS_SHARE:
        return said | {"fit": found[0]}
    share = found[1] if found and math.isfinite(found[1]) else None
    return said | {"why": "disagree", "error_share": share}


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
        return in_place(len(source))
    return similarity(source, target)


def own_frame(sheet: dict) -> bool:
    """Whether the pass solved its own cameras, in a frame of its own: photographs alone."""
    sfm = sheet.get("sfm") or {}
    return "upright" in sfm and not (sheet.get("mesh") or {}).get("poses")


def phones_frame(sheet: dict) -> bool:
    """Whether the pass stands at the phone's poses, as its mesh says."""
    return bool((sheet.get("mesh") or {}).get("poses"))


def frame(sheet: dict) -> dict:
    said = sheet.get("frame") if isinstance(sheet.get("frame"), dict) else {}
    upright = ((sheet.get("sfm") or {}).get("upright") or {}).get("determined") is True
    up = said.get("up") or ("+z" if upright else None)
    return {"name": said.get("name") or "model", "up": up}
