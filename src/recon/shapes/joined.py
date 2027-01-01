"""Which surface inside an outline is counted: the one its corners were clicked on.

Triangles inside the outline and the band are sorted into pieces joined through shared vertices,
going through nothing outside them. The pieces the corners lie on are counted; the rest are not,
and what that leaves out is said. A corner lies on a piece when the piece comes within
`SEED_SHARE` of the band of it, or within three of its sigmas.

Its limits: a surface joined to the clicked one anywhere inside the outline (a roof on a post, a
tree on its trunk) is one surface and is counted, and only where it lies over itself is that seen
(`twice_share`, for surfaces more than `TWICE_SHARE` of the band apart); ground cut off from the
clicked ground by a crack is left out unless a corner lies on it too; and with no corner on any
surface the largest piece is taken, and `told` is False.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from recon.shapes.mesh import Mesh
from recon.shapes.outline import HeightGrid, Inside, Outline, height_grid

SEED_SHARE = 0.05
TWICE_SHARE = 0.02
_MASK = 256  # cells a side of the raster that finds the triangles near a corner
_CHUNK = 1 << 20
_SAID = 0.01
_ANOTHER = 0.001


@dataclass(frozen=True)
class Counted:
    main: np.ndarray  # which of Inside's triangles are counted
    grid: HeightGrid  # of those
    unjoined_top: np.ndarray  # the highest of the rest where none is counted, else NaN
    unjoined_share: float  # of the outline's cells: a surface, and none counted
    twice_share: float  # of the outline's cells: the counted surface over itself
    told: bool
    reasons: tuple[str, ...]


def counted_of(
    mesh: Mesh, outline: Outline, found: Inside, local: np.ndarray, cells: int
) -> Counted:
    """`local` is `outline.local(mesh.vertices)`."""
    main, told = _clicked(mesh, outline, found, local)
    grid = height_grid(local, mesh.triangles[found.index[main]], outline.shape, cells)
    inside = int(grid.inside.sum())
    unjoined = np.full(grid.top.shape, np.nan)
    over = 0
    if not main.all():
        rest = height_grid(local, mesh.triangles[found.index[~main]], outline.shape, cells)
        unjoined = np.where(grid.inside & np.isnan(grid.top), rest.top, np.nan)
        over = int((rest.filled & grid.filled).sum())
    unjoined_share = int((~np.isnan(unjoined)).sum()) / inside
    twice = grid.filled & (grid.top - grid.bottom > TWICE_SHARE * outline.band)
    twice_share = int(twice.sum()) / inside
    reasons = []
    if over > _ANOTHER * inside:
        reasons.append("another_surface")
    if unjoined_share > _SAID:
        reasons.append("not_joined")
    if twice_share > _SAID:
        reasons.append("surfaces_overlap")
    if not told:
        reasons.append("joined_unsure")
    return Counted(main, grid, unjoined, unjoined_share, twice_share, told, tuple(reasons))


def _clicked(
    mesh: Mesh, outline: Outline, found: Inside, local: np.ndarray
) -> tuple[np.ndarray, bool]:
    if (found.piece == found.piece[0]).all():
        return np.ones(len(found.index), bool), True
    tolerance = np.maximum(SEED_SHARE * outline.band, 3 * outline.sigmas)
    near = _near(outline, found, mesh, local, float(tolerance.max()))
    seeds = set()
    tri = mesh.vertices[mesh.triangles[found.index[near]]]
    piece = found.piece[near]
    low = np.minimum(np.minimum(tri[:, 0], tri[:, 1]), tri[:, 2])
    high = np.maximum(np.maximum(tri[:, 0], tri[:, 1]), tri[:, 2])
    for corner, most in zip(outline.corners, tolerance, strict=True):
        gap = np.maximum(np.maximum(low - corner, corner - high), 0.0)
        k = np.flatnonzero(np.einsum("ij,ij->i", gap, gap) <= most**2)
        if not len(k):
            continue
        away = _distance(corner, tri[k])
        if away.min() <= most:
            seeds.add(int(piece[k[np.argmin(away)]]))
    if seeds:
        return np.isin(found.piece, list(seeds)), True
    return found.piece == np.argmax(np.bincount(found.piece, found.area)), False


def _near(
    outline: Outline, found: Inside, mesh: Mesh, local: np.ndarray, reach: float
) -> np.ndarray:
    """The triangles of `found` whose box on the base plane comes near a corner: few of millions,
    so that each corner looks at those alone."""
    low = outline.uv.min(axis=0) - reach
    step = float((outline.uv.max(axis=0) + reach - low).max()) / _MASK
    mark = np.zeros((_MASK, _MASK), bool)
    for at in outline.uv:
        a = np.clip(((at - reach - low) / step).astype(int), 0, _MASK - 1)
        b = np.clip(((at + reach - low) / step).astype(int), 0, _MASK - 1)
        mark[a[1] : b[1] + 1, a[0] : b[0] + 1] = True
    total = np.zeros((_MASK + 1, _MASK + 1), np.int64)
    total[1:, 1:] = mark.cumsum(axis=0).cumsum(axis=1)
    out = []
    for at in range(0, len(found.index), _CHUNK):
        uv = local[mesh.triangles[found.index[at : at + _CHUNK]], :2]
        box_low = np.minimum(np.minimum(uv[:, 0], uv[:, 1]), uv[:, 2])
        box_high = np.maximum(np.maximum(uv[:, 0], uv[:, 1]), uv[:, 2])
        a = np.clip((box_low - low) // step, 0, _MASK - 1).astype(np.int64)
        b = np.clip((box_high - low) // step, 0, _MASK - 1).astype(np.int64) + 1
        marked = (
            total[b[:, 1], b[:, 0]]
            - total[a[:, 1], b[:, 0]]
            - total[b[:, 1], a[:, 0]]
            + total[a[:, 1], a[:, 0]]
        )
        out.append(np.flatnonzero(marked > 0) + at)
    return np.concatenate(out)


def _distance(p: np.ndarray, tri: np.ndarray) -> np.ndarray:
    """From a place to each triangle."""
    a, b, c = tri[:, 0], tri[:, 1], tri[:, 2]
    normal = np.cross(b - a, c - a)
    within = np.ones(len(tri), bool)
    edges = np.full(len(tri), np.inf)
    for start, end in ((a, b), (b, c), (c, a)):
        along, to = end - start, p - start
        long = np.einsum("ij,ij->i", along, along)
        share = np.clip(np.einsum("ij,ij->i", to, along) / np.where(long > 0, long, 1.0), 0, 1)
        gap = to - along * share[:, None]
        edges = np.minimum(edges, np.einsum("ij,ij->i", gap, gap))
        within &= np.einsum("ij,ij->i", np.cross(along, to), normal) >= 0
    area = np.einsum("ij,ij->i", normal, normal)
    within &= area > 0
    flat = np.einsum("ij,ij->i", p - a, normal) ** 2 / np.where(area > 0, area, 1.0)
    return np.sqrt(np.where(within, flat, edges))
