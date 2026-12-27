"""The similarity between two sets of matching points, so that wrong pairs do not bend it."""

from __future__ import annotations

import itertools
import math

import numpy as np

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


def _spans_a_plane(points: np.ndarray) -> bool:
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
    if n < 3 or not (_spans_a_plane(source) and _spans_a_plane(target)):
        return None
    if math.comb(n, 3) <= MAX_TRIPLES:
        triples = list(itertools.combinations(range(n), 3))
    else:
        rng = np.random.default_rng(0)
        triples = [rng.choice(n, 3, replace=False) for _ in range(MAX_TRIPLES)]
    fits = [
        umeyama(source[list(t)], target[list(t)])
        for t in triples
        if _spans_a_plane(source[list(t)])
    ]
    if not fits:
        return None
    best = min(fits, key=lambda f: float(np.median(errors(f, source, target))))
    missed = errors(best, source, target)
    inliers = missed <= max(3 * float(np.median(missed)), 0.01 * spread(target))
    if inliers.sum() < 3 or not _spans_a_plane(source[inliers]):
        return None
    return umeyama(source[inliers], target[inliers]), inliers


def spread(points: np.ndarray) -> float:
    return float(np.median(np.linalg.norm(points - np.median(points, axis=0), axis=1)))
