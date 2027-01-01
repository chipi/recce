"""Figures from clicked spots alone: a path's length, a height, an angle. No mesh is read."""

from __future__ import annotations

import math

import numpy as np

from recon.shapes import RefusedError
from recon.shapes.figure import Figure, Size, angle_figure, figure
from recon.shapes.plane import fit_plane, points_of, sigmas_of, unit

UP = (0.0, 0.0, 1.0)


def path(spots, size: Size, sigma=None) -> Figure:
    """The length along straight pieces from spot to spot: not along the surface between them.
    Picking is carried through each spot's pull on the total, so a spot in a straight run adds
    nothing and a corner does."""
    p = points_of(spots, 2)
    s, reasons = sigmas_of(sigma, p)
    step = np.diff(p, axis=0)
    long = np.linalg.norm(step, axis=1)
    total = float(long.sum())
    if total <= max(1e-9 * (1.0 + float(np.abs(p).max())), 3 * math.sqrt(2) * np.median(s)):
        raise RefusedError("too_close")
    along = step / np.where(long > 0, long, 1.0)[:, None]
    pull = np.zeros_like(p)
    pull[1:] += along
    pull[:-1] -= along
    picking = math.sqrt(float(((s[:, None] * pull) ** 2).sum()))
    return figure(total, picking, size, 1, reasons)


def height_above_plane(spot, plane_spots, size: Size, sigma=None, up=UP) -> Figure:
    """From the plane through 3 or more spots to `spot`, square to the plane; above is the side
    `up` is on. Of an upright plane there is no above, and the distance is given."""
    plane = fit_plane(plane_spots, sigma).upward(unit(up))
    p = points_of([spot], 1)[0]
    s = float(np.median(sigmas_of(sigma, points_of(plane_spots, 3))[0]))
    height = float(plane.height(p))
    reasons = plane.reasons
    if abs(plane.normal @ unit(up)) < 0.1:
        height, reasons = abs(height), (*reasons, "plane_upright")
    return figure(height, math.hypot(plane.height_sigma(p), s), size, 1, reasons)


def height_above_spot(
    spot, below, size: Size, sigma=None, up=UP, up_degrees: float | None = None
) -> Figure:
    """The difference of two spots' levels. `up_degrees` is the sigma of `up`'s tilt; a tilt moves
    the height by itself times the level distance between the spots. Without it, no uncertainty."""
    p = points_of([spot, below], 2)
    s, reasons = sigmas_of(sigma, p)
    up = unit(up)
    offset = p[0] - p[1]
    height = float(offset @ up)
    level = float(np.linalg.norm(offset - height * up))
    picking = None
    if _known(up_degrees):
        picking = math.hypot(*s, math.radians(up_degrees) * level)
    else:
        reasons += ("up_unknown",)
    return figure(height, picking, size, 1, reasons)


def _known(up_degrees: float | None) -> bool:
    if up_degrees is None:
        return False
    if not (math.isfinite(up_degrees) and up_degrees >= 0):
        raise RefusedError("bad_up")
    return True


def _between(a: np.ndarray, b: np.ndarray) -> float:
    return math.atan2(np.linalg.norm(np.cross(a, b)), float(a @ b))


def angle_to_up(spots, sigma=None, up=UP, up_degrees: float | None = None) -> Figure:
    """How steep the plane through the spots is: 0 level, 90 upright."""
    up = unit(up)
    plane = fit_plane(spots, sigma).upward(up)
    turn = _between(plane.normal, up)
    if turn > math.pi / 2:
        turn = math.pi - turn
    toward = up - (up @ plane.normal) * plane.normal
    variance = plane.tilt_variance(toward)
    reasons = plane.reasons
    if math.sin(turn) <= 3 * math.sqrt(variance):
        reasons += ("near_level",)
    degrees_sigma = None
    if _known(up_degrees):
        degrees_sigma = math.hypot(math.degrees(math.sqrt(variance)), up_degrees)
    else:
        reasons += ("up_unknown",)
    return angle_figure(math.degrees(turn), degrees_sigma, reasons)


def angle_between(spots_a, spots_b, sigma=None) -> Figure:
    """Between two planes, 0 to 90 degrees: which side of each is outside is not known."""
    a, b = fit_plane(spots_a, sigma), fit_plane(spots_b, sigma)
    if a.normal @ b.normal < 0:
        b = b.flipped()
    turn = _between(a.normal, b.normal)
    variance = a.tilt_variance(b.normal - (b.normal @ a.normal) * a.normal)
    variance += b.tilt_variance(a.normal - (a.normal @ b.normal) * b.normal)
    reasons = (*a.reasons, *b.reasons)
    if math.sin(turn) <= 3 * math.sqrt(variance):
        reasons += ("near_parallel",)
    return angle_figure(
        math.degrees(turn), math.degrees(math.sqrt(variance)), tuple(dict.fromkeys(reasons))
    )
