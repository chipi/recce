"""The similarity between two sets of matching points, so that wrong pairs do not bend it."""

from __future__ import annotations

import itertools
import math

import numpy as np
from scipy.stats import norm
from scipy.stats import t as student

# Triples tried for the transform; every one of a set this small, a sample of a larger one.
MAX_TRIPLES = 500


def umeyama(source: np.ndarray, target: np.ndarray) -> tuple[float, np.ndarray, np.ndarray]:
    """`s, R, t` with `target = s R source + t`, least squares."""
    mu_s, mu_t = source.mean(axis=0), target.mean(axis=0)
    a, b = source - mu_s, target - mu_t
    u, d, vt = np.linalg.svd(b.T @ a / len(source))
    sign = np.diag([1.0, 1.0, np.sign(np.linalg.det(u @ vt))])
    rotation = u @ sign @ vt
    scale = float(np.trace(np.diag(d) @ sign) / np.mean(np.sum(a**2, axis=1)))
    return scale, rotation, mu_t - scale * rotation @ mu_s


def spans_a_plane(points: np.ndarray) -> bool:
    s = np.linalg.svd(points - points.mean(axis=0), compute_uv=False)
    return bool(s[0] > 0 and s[1] > 1e-3 * s[0])


def errors(fit: tuple, source: np.ndarray, target: np.ndarray) -> np.ndarray:
    scale, rotation, shift = fit
    return np.linalg.norm(scale * source @ rotation.T + shift - target, axis=1)


def robust_similarity(
    source: np.ndarray, target: np.ndarray
) -> tuple[tuple[float, np.ndarray, np.ndarray], np.ndarray] | None:
    """`((s, R, t), inliers)` with `target = s R source + t`, by least median of squares over
    triples and a refit on the inliers, so that misplaced cameras do not bend it. None when
    fewer than three points span a plane."""
    n = len(source)
    if n < 3 or not (spans_a_plane(source) and spans_a_plane(target)):
        return None
    if math.comb(n, 3) <= MAX_TRIPLES:
        triples = list(itertools.combinations(range(n), 3))
    else:
        rng = np.random.default_rng(0)
        triples = [rng.choice(n, 3, replace=False) for _ in range(MAX_TRIPLES)]
    fits = [
        umeyama(source[list(t)], target[list(t)]) for t in triples if spans_a_plane(source[list(t)])
    ]
    if not fits:
        return None
    best = min(fits, key=lambda f: float(np.median(errors(f, source, target))))
    missed = errors(best, source, target)
    inliers = missed <= max(3 * float(np.median(missed)), 0.01 * spread(target))
    if inliers.sum() < 3 or not spans_a_plane(source[inliers]):
        return None
    return umeyama(source[inliers], target[inliers]), inliers


def spread(points: np.ndarray) -> float:
    return float(np.median(np.linalg.norm(points - np.median(points, axis=0), axis=1)))


def tilt_degrees(control: np.ndarray, off: np.ndarray, up: np.ndarray) -> float | None:
    """One standard deviation, in degrees, of how far the up of a least-squares similarity fit may
    lean toward the level direction in which it is least sure. None where the control points do
    not hold it. `control` are their places in the model, `off` the check points' errors there
    (vectors, model units), `up` the model's up.

    Derivation. A small turn w of the fit moves control point i (from their middle, p_i) by
    w x p_i. With independent errors of sigma on each coordinate, least squares gives
    cov(w) = sigma^2 J^-1, J = sum(|p_i|^2 I - p_i p_i^T); shift and scale are orthogonal to the
    turn about the middle. Up leans by the level part of w, so its variance in the worst level
    direction is the largest eigenvalue of E^T cov(w) E, E two level unit directions. Both the
    spread of the points in the level direction and their height above and below it enter J.

    sigma is taken from m check points, as the larger of two: the root mean square of their errors
    along each axis (|off| over the root of 3), resting on 3m numbers, and that of the up
    component alone, resting on m, since a height surveyed less well than a place tilts the most.
    Each is widened by Student's t for its numbers over the normal's, at 95 in 100. By simulation
    two of these hold 97 to 99 times in 100 with 2 or 4 check points and heights up to three
    times as poor as places; with 1 check point and errors alike in every direction, 99.3."""
    up = up / np.linalg.norm(up)
    p = control - control.mean(axis=0)
    info = (p**2).sum() * np.eye(3) - p.T @ p
    held = np.linalg.eigvalsh(info)
    if not held[0] > 1e-9 * held[-1]:
        return None
    sigma = max(
        math.sqrt(float(mean) / spread_of) * student.ppf(0.975, numbers) / norm.ppf(0.975)
        for mean, spread_of, numbers in (
            ((off**2).sum(axis=1).mean(), 3, 3 * len(off)),
            (((off @ up) ** 2).mean(), 1, len(off)),
        )
    )
    e1 = np.cross(up, np.eye(3)[np.argmin(np.abs(up))])
    e1 /= np.linalg.norm(e1)
    level = np.column_stack([e1, np.cross(up, e1)])
    worst = float(np.linalg.eigvalsh(level.T @ np.linalg.inv(info) @ level)[-1])
    return math.degrees(sigma * math.sqrt(worst))
