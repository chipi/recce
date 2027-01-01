"""Where a plane cuts the surface: polylines, with their width, height and length along.

A gap in the surface stays a gap. A piece shorter than 2 % of the longest is a floater's and is
dropped. The figures carry the size's uncertainty, and that of picked ends; how near the mesh is to
the real surface is in none of them.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import shapely

from recon.shapes import RefusedError
from recon.shapes.figure import Figure, Size, figure
from recon.shapes.mesh import Mesh
from recon.shapes.plane import points_of, sigmas_of, unit

UP = (0.0, 0.0, 1.0)
_FLOATER = 0.02
# An end farther from the outline than this share of the outline's extent is not on it.
_OFF = 0.02


@dataclass(frozen=True)
class Section:
    """`polylines` (k, 3) in the model's frame; a closed one does not repeat its first point.
    `width` is level and `height` up, in the plane; of a level plane, the long and short side of
    the smallest rectangle round the outline."""

    polylines: tuple[np.ndarray, ...]
    closed: tuple[bool, ...]
    width: Figure
    height: Figure
    normal: np.ndarray
    up: np.ndarray
    reasons: tuple[str, ...]


@dataclass(frozen=True)
class Along:
    along: Figure | None  # following the outline; None over a gap
    level: Figure  # the level distance between the two ends
    reasons: tuple[str, ...]


def plane_through(start, end, up=UP) -> tuple[np.ndarray, np.ndarray]:
    """(origin, normal) of the upright plane through two ends. RefusedError: too_close when they are
    one above the other."""
    a, b = points_of([start, end], 2)
    normal = np.cross(unit(up), b - a)
    if not np.linalg.norm(normal) > 1e-9 * (1.0 + np.abs(a).max()):
        raise RefusedError("too_close")
    return (a + b) / 2, normal / np.linalg.norm(normal)


def section(mesh: Mesh, origin, normal, size: Size, up=UP) -> Section:
    """RefusedError: bad_plane, bad_up, no_surface."""
    origin = np.asarray(origin, np.float64)
    if origin.shape != (3,) or not np.isfinite(origin).all():
        raise RefusedError("bad_plane")
    normal = unit(normal, "bad_plane")
    up = unit(up)
    lines = _chains(mesh, (mesh.vertices - origin) @ normal)
    long = [_length(line, closed) for line, closed in lines]
    if not lines or not max(long) > 0:
        raise RefusedError("no_surface")
    kept = [lines[i] for i in np.argsort(long)[::-1] if long[i] >= _FLOATER * max(long)]
    reasons = []
    if len(kept) < sum(length > 0 for length in long):
        reasons.append("floaters_dropped")
    if not all(closed for _, closed in kept):
        reasons.append("gaps" if len(kept) > 1 else "open")

    points = np.vstack([line for line, _ in kept])
    rise = up - (up @ normal) * normal
    if np.linalg.norm(rise) > 0.1:
        rise /= np.linalg.norm(rise)
        across = np.cross(rise, normal)
        width, height = np.ptp(points @ across), np.ptp(points @ rise)
    else:
        reasons.append("plane_level")
        e1 = unit(np.cross(normal, np.eye(3)[np.argmin(np.abs(normal))]))
        flat = np.column_stack([points @ e1, points @ np.cross(normal, e1)])
        width, height = _rectangle(flat)
    reasons = tuple(reasons)
    return Section(
        tuple(line for line, _ in kept),
        tuple(closed for _, closed in kept),
        figure(float(width), 0.0, size, 1, reasons),
        figure(float(height), 0.0, size, 1, reasons),
        normal,
        up,
        reasons,
    )


def _rectangle(points: np.ndarray) -> tuple[float, float]:
    """The long and short side of the smallest rectangle round points of a plane: one of its sides
    lies along a side of their hull."""
    hull = shapely.convex_hull(shapely.MultiPoint(points))
    corners = np.asarray(hull.exterior.coords if hull.geom_type == "Polygon" else hull.coords)
    step = np.diff(corners, axis=0)
    step = step[np.linalg.norm(step, axis=1) > 0]
    angles = np.unique(np.arctan2(step[:, 1], step[:, 0]) % (math.pi / 2))
    turned = [corners @ [[math.cos(a), -math.sin(a)], [math.sin(a), math.cos(a)]] for a in angles]
    sides = min((np.ptp(t, axis=0) for t in turned), key=lambda s: s[0] * s[1])
    return float(sides.max()), float(sides.min())


def _chains(mesh: Mesh, distance: np.ndarray) -> list[tuple[np.ndarray, bool]]:
    """The cut as (points, closed). Each crossed triangle gives one segment between two of its
    edges; segments that share an edge of the mesh are joined."""
    above = distance >= 0
    corners = above[mesh.triangles]
    crossed = mesh.triangles[corners.any(axis=1) & ~corners.all(axis=1)]
    if not len(crossed):
        return []
    edges = np.sort(np.stack([crossed, np.roll(crossed, -1, axis=1)], axis=2), axis=2)
    cut = above[edges[:, :, 0]] != above[edges[:, :, 1]]
    pairs = edges[cut].reshape(-1, 2).astype(np.int64)  # two to a triangle, in turn
    keys, node = np.unique(pairs[:, 0] * len(distance) + pairs[:, 1], return_inverse=True)
    a, b = keys // len(distance), keys % len(distance)
    t = (distance[a] / (distance[a] - distance[b]))[:, None]
    points = mesh.vertices[a] + t * (mesh.vertices[b] - mesh.vertices[a])

    beside: list[list[int]] = [[] for _ in range(len(keys))]
    for i, j in node.reshape(-1, 2).tolist():
        beside[i].append(j)
        beside[j].append(i)
    out = []
    # Open ends first, so that an open line is walked from its end and not from its middle.
    starts = sorted(range(len(keys)), key=lambda i: len(beside[i]) % 2 == 0)
    for start in starts:
        while beside[start]:
            chain, at = [start], start
            while beside[at]:
                onward = beside[at].pop()
                beside[onward].remove(at)
                chain.append(onward)
                at = onward
            closed = len(chain) > 2 and chain[0] == chain[-1]
            line = points[chain[:-1] if closed else chain]
            fresh = np.ones(len(line), bool)
            fresh[1:] = (line[1:] != line[:-1]).any(axis=1)
            out.append((line[fresh], closed))
    return out


def _length(line: np.ndarray, closed: bool) -> float:
    if closed:
        line = np.vstack([line, line[:1]])
    return float(np.linalg.norm(np.diff(line, axis=0), axis=1).sum())


def _nearest(cut: Section, point: np.ndarray) -> tuple[float, int, float]:
    """(distance, polyline, length along it from its start) of the outline's point nearest."""
    best = (math.inf, -1, 0.0)
    for n, (line, closed) in enumerate(zip(cut.polylines, cut.closed, strict=True)):
        if closed:
            line = np.vstack([line, line[:1]])
        if len(line) < 2:
            continue
        start, step = line[:-1], np.diff(line, axis=0)
        square = (step**2).sum(axis=1)
        t = np.clip(((point - start) * step).sum(axis=1) / np.where(square > 0, square, 1), 0, 1)
        apart = np.linalg.norm(start + t[:, None] * step - point, axis=1)
        k = int(apart.argmin())
        if apart[k] < best[0]:
            long = np.sqrt(square)
            best = (float(apart[k]), n, float(long[:k].sum() + t[k] * long[k]))
    return best


def along(cut: Section, start, end, size: Size, sigma=None) -> Along:
    """The length along the ground between two ends picked on the outline; round a closed one, the
    shorter way. RefusedError: end_off_outline."""
    ends = points_of([start, end], 2)
    s, reasons = sigmas_of(sigma, ends)
    extent = float(np.linalg.norm(np.ptp(np.vstack(cut.polylines), axis=0)))
    found = [_nearest(cut, p) for p in ends]
    if any(
        f[0] > max(_OFF * extent, 3 * float(sigma_)) for f, sigma_ in zip(found, s, strict=True)
    ):
        raise RefusedError("end_off_outline")
    picking = math.hypot(*s)
    offset = ends[1] - ends[0]
    level = float(np.linalg.norm(offset - (offset @ cut.up) * cut.up))
    (_, one, a), (_, other, b) = found
    long = None
    if one != other:
        reasons += ("gap_between_ends",)
    else:
        long = abs(b - a)
        if cut.closed[one]:
            reasons += ("shorter_way",)
            long = min(long, _length(cut.polylines[one], True) - long)
    return Along(
        None if long is None else figure(long, picking, size, 1, reasons),
        figure(level, picking, size, 1, reasons),
        reasons,
    )
