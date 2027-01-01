"""Picked spots, and a plane fitted to them with how sure it is.

A spot's sigma is the standard deviation of its position along any one direction
(recon.project.scale.end_sigma gives it from the click and the mesh's detail).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from scipy.stats import chi2

from recon.shapes import RefusedError
from recon.shapes.figure import spot_sigma

MOST_SPOTS = 10_000
# Spots closer than this many sigmas say nothing of a direction; narrower than one twentieth of
# its length, a set of spots is a line and a plane through it turns freely about it.
_SIGMAS_APART = 3.0
_NARROWEST = 0.05
# Residuals beyond what the picking explains 99 times in 100: the surface is not flat there.
_FLAT_AT = 0.99


def points_of(spots, fewest: int) -> np.ndarray:
    try:
        p = np.array(spots, np.float64)
    except (ValueError, TypeError) as exc:
        raise RefusedError("bad_points") from exc
    if p.ndim != 2 or p.shape[1] != 3:
        raise RefusedError("bad_points" if p.size else "too_few_spots")
    if len(p) < fewest:
        raise RefusedError("too_few_spots", f"at least {fewest}")
    if len(p) > MOST_SPOTS:
        raise RefusedError("too_many_spots", f"at most {MOST_SPOTS}")
    if not np.isfinite(p).all() or np.abs(p).max() > 1e12:
        raise RefusedError("not_finite")
    return p


def sigmas_of(sigma, spots: np.ndarray) -> tuple[np.ndarray, tuple[str, ...]]:
    """One sigma a spot, and the reason when it had to be assumed."""
    if sigma is None:
        across = float(np.linalg.norm(np.ptp(spots, axis=0)))
        return np.full(len(spots), spot_sigma(across, None, None)), ("picking_assumed",)
    try:
        s = np.broadcast_to(np.asarray(sigma, np.float64), len(spots))
    except ValueError as exc:
        raise RefusedError("bad_sigma") from exc
    if not np.isfinite(s).all() or (s < 0).any():
        raise RefusedError("bad_sigma")
    return s, ()


def unit(direction, code: str = "bad_up") -> np.ndarray:
    d = np.asarray(direction, np.float64)
    if d.shape != (3,) or not np.isfinite(d).all() or not np.linalg.norm(d) > 0:
        raise RefusedError(code)
    return d / np.linalg.norm(d)


@dataclass(frozen=True)
class Plane:
    """`normal` and the in-plane axes `e1`, `e2` are unit; `_solve` (3, n) turns the spots'
    offsets from the plane into its height at `origin` and its two slopes."""

    origin: np.ndarray
    normal: np.ndarray
    e1: np.ndarray
    e2: np.ndarray
    sigmas: np.ndarray
    reasons: tuple[str, ...]
    _solve: np.ndarray

    def flipped(self) -> Plane:
        solve = self._solve * np.array([-1.0, 1.0, -1.0])[:, None]
        return Plane(
            self.origin, -self.normal, self.e2, self.e1, self.sigmas, self.reasons, solve[[0, 2, 1]]
        )

    def upward(self, up: np.ndarray) -> Plane:
        """The normal toward `up`; of an upright plane, toward a fixed side, whatever order the
        spots came in."""
        along = float(self.normal @ up)
        if abs(along) < 1e-6:
            along = self.normal[np.argmax(np.abs(self.normal))]
        return self.flipped() if along < 0 else self

    def height(self, points: np.ndarray) -> np.ndarray:
        return (points - self.origin) @ self.normal

    def height_sigma(self, point: np.ndarray) -> float:
        """How sure the plane's height is beside `point`: larger away from the spots."""
        u = point - self.origin
        weights = np.array([1.0, u @ self.e1, u @ self.e2]) @ self._solve
        return float(math.sqrt(((weights * self.sigmas) ** 2).sum()))

    def tilt_variance(self, toward: np.ndarray) -> float:
        """Of the normal's turn (radians squared) toward an in-plane direction; the largest over
        all directions when `toward` gives none."""
        rows = self._solve[1:] * self.sigmas
        cov = rows @ rows.T
        t = np.array([toward @ self.e1, toward @ self.e2])
        length = np.linalg.norm(t)
        if length <= 3 * math.sqrt(max(np.linalg.eigvalsh(cov)[-1], 0.0)):
            return float(np.linalg.eigvalsh(cov)[-1])
        t /= length
        return float(t @ cov @ t)


def fit_plane(spots, sigma=None) -> Plane:
    """Least squares through 3 or more spots. RefusedError: too_few_spots, too_many_spots, too_close
    (no wider than the picking), in_a_line, not_finite. The reason spots_not_flat widens every
    sigma by how much the residuals exceed the picking."""
    p = points_of(spots, 3)
    s, reasons = sigmas_of(sigma, p)
    origin = p.mean(axis=0)
    q = p - origin
    _, spread, axes = np.linalg.svd(q, full_matrices=False)
    wide, narrow = spread[0] / math.sqrt(len(p)), spread[1] / math.sqrt(len(p))
    noise = float(np.median(s))
    tiny = 1e-9 * (1.0 + float(np.abs(p).max()))
    if wide <= max(tiny, _SIGMAS_APART * noise):
        raise RefusedError("too_close")
    if narrow <= max(tiny, _SIGMAS_APART * noise, _NARROWEST * wide):
        raise RefusedError("in_a_line")
    e1, e2 = axes[0], axes[1]
    normal = np.cross(e1, e2)
    design = np.column_stack([np.ones(len(p)), q @ e1, q @ e2])
    solve = np.linalg.pinv(design)
    free = len(p) - 3
    if free and (s > 0).all():
        over = float((((q @ normal) / s) ** 2).sum())
        if over > chi2.ppf(_FLAT_AT, free):
            s, reasons = s * math.sqrt(over / free), (*reasons, "spots_not_flat")
    elif free and np.abs(q @ normal).max() > tiny:
        s = np.full(len(p), math.sqrt(((q @ normal) ** 2).sum() / free))
        reasons += ("spots_not_flat",)
    return Plane(origin, normal, e1, e2, s, reasons, solve)
