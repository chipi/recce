"""An outline of corners on the surface: the base plane through them, which triangles lie inside,
and a height grid over it. Shared by area and volume.

The rules:
- Base plane: least squares through the corners, its normal toward `up`.
- Depth band: a triangle counts when its centre is no farther from the base plane than `band`,
  by default the radius of the circle around the outline (half its width): what is nearer than
  that to the plane is taken to be the same surface, what is farther is something behind it.
- Triangles crossing the outline are cut there; one standing square to the base plane counts
  whole when its centre is inside, and not when it is on the line.
- Floaters: pieces not joined to one another are compared by the area they have inside; a piece
  under 2 % of the largest is dropped. Which of the remaining pieces is counted is
  recon.shapes.joined's.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import shapely
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

from recon.shapes import RefusedError
from recon.shapes.mesh import Mesh
from recon.shapes.plane import Plane, fit_plane, points_of, sigmas_of, unit

FLOATER_SHARE = 0.02
GRID_CELLS = 250_000
_MOST_GRID = 4_000_000  # the grid's box, which a thin slanted outline fills poorly
_CLASSES = 256
_CHUNK = 1 << 20  # triangles at once
MASK_SIDE = 128  # cells a side of the holes' mask, for drawing


@dataclass(frozen=True)
class Outline:
    plane: Plane
    corners: np.ndarray  # (k, 3)
    sigmas: np.ndarray  # as picked; the plane's are widened where the corners are not flat
    uv: np.ndarray  # (k, 2), on the plane
    shape: shapely.Polygon
    band: float

    def local(self, points: np.ndarray) -> np.ndarray:
        """(u, v, height) of points."""
        axes = np.column_stack([self.plane.e1, self.plane.e2, self.plane.normal])
        return (points - self.plane.origin) @ axes


def polygon_of(uv: np.ndarray) -> shapely.Polygon:
    keep = np.any(uv != np.roll(uv, -1, axis=0), axis=1)
    uv = uv[keep]
    if len(uv) < 3:
        raise RefusedError("in_a_line")
    shape = shapely.Polygon(uv)
    if not shape.is_valid:
        raise RefusedError("outline_crosses")
    return shape


def outline_of(corners, sigma=None, up=(0.0, 0.0, 1.0), band: float | None = None) -> Outline:
    """RefusedError: the plane's own reasons, outline_crosses, bad_band."""
    p = points_of(corners, 3)
    # A closing corner repeated is one corner.
    if len(p) > 3 and np.array_equal(p[0], p[-1]):
        p = p[:-1]
        sigma = sigma if sigma is None or np.ndim(sigma) == 0 else sigma[:-1]
    plane = fit_plane(p, sigma).upward(unit(up))
    uv = np.column_stack([(p - plane.origin) @ plane.e1, (p - plane.origin) @ plane.e2])
    shape = polygon_of(uv)
    if band is None:
        band = float(shapely.minimum_bounding_radius(shape))
    if not (math.isfinite(band) and band > 0):
        raise RefusedError("bad_band")
    return Outline(plane, p, sigmas_of(sigma, p)[0], uv, shape, band)


@dataclass(frozen=True)
class Inside:
    """The triangles (indices into the mesh's) with some of them inside the outline and the band:
    the share of each that is inside, and that part's area on the surface and on the base plane."""

    index: np.ndarray
    share: np.ndarray
    area: np.ndarray
    flat: np.ndarray
    piece: np.ndarray  # which joined piece each is of
    dropped: float  # the floaters' area


def _box(tri: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """The least and most of each triangle's corners, written out: numpy's reduction over an axis
    of three is several times slower, and a dense mesh has millions."""
    a, b, c = tri[:, 0], tri[:, 1], tri[:, 2]
    return np.minimum(np.minimum(a, b), c), np.maximum(np.maximum(a, b), c)


class _Classes:
    """A coarse raster of the outline: a triangle whose box meets no cell with an edge in it is
    wholly in or wholly out, and most triangles of a fine mesh are."""

    def __init__(self, shape: shapely.Polygon) -> None:
        x0, y0, x1, y1 = shape.bounds
        self.low = np.array([x0, y0])
        self.high = np.array([x1, y1])
        self.step = max(x1 - x0, y1 - y0) / _CLASSES
        self.n = np.maximum(np.ceil((self.high - self.low) / self.step).astype(int), 1)
        xs, ys = (self.low[i] + (np.arange(self.n[i]) + 0.5) * self.step for i in (0, 1))
        shapely.prepare(shape)
        self.inside = shapely.contains_xy(shape, *np.meshgrid(xs, ys))
        ring = np.asarray(shape.exterior.coords)
        length = np.linalg.norm(np.diff(ring, axis=0), axis=1)
        counts = np.ceil(length / (self.step / 2)).astype(int) + 1
        edge = np.zeros((self.n[1], self.n[0]), bool)
        start = np.repeat(ring[:-1], counts, axis=0)
        along = np.repeat(np.diff(ring, axis=0), counts, axis=0)
        k = np.arange(counts.sum()) - np.repeat(np.cumsum(counts) - counts, counts)
        share = k / np.repeat(np.maximum(counts - 1, 1), counts)
        at = self.cell(start + along * share[:, None])
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                edge[
                    np.clip(at[:, 1] + dy, 0, self.n[1] - 1),
                    np.clip(at[:, 0] + dx, 0, self.n[0] - 1),
                ] = True
        self.sum = np.zeros((self.n[1] + 1, self.n[0] + 1), np.int64)
        self.sum[1:, 1:] = edge.cumsum(axis=0).cumsum(axis=1)

    def cell(self, points: np.ndarray) -> np.ndarray:
        return np.clip(((points - self.low) / self.step).astype(np.int64), 0, self.n - 1)

    def sort(self, low: np.ndarray, high: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """(wholly in, to be cut) of triangle boxes that meet the outline's box."""
        a, b = self.cell(low), self.cell(high) + 1
        s = self.sum
        edges = (
            s[b[:, 1], b[:, 0]] - s[a[:, 1], b[:, 0]] - s[b[:, 1], a[:, 0]] + s[a[:, 1], a[:, 0]]
        )
        clear = edges == 0
        within = ((low >= self.low) & (high <= self.high)).all(axis=1)
        inside = self.inside[a[:, 1], a[:, 0]]
        return clear & within & inside, ~clear | (inside & ~within)


def inside_of(mesh: Mesh, outline: Outline) -> Inside:
    """RefusedError: no_surface."""
    local = outline.local(mesh.vertices)
    classes = _Classes(outline.shape)
    edge = outline.shape.exterior
    tolerance = 1e-6 * outline.band
    found: list[tuple[np.ndarray, ...]] = []
    for at in range(0, len(mesh.triangles), _CHUNK):
        tri = local[mesh.triangles[at : at + _CHUNK]]
        low, high = _box(tri[:, :, :2])
        near = np.abs(tri[:, 0, 2] + tri[:, 1, 2] + tri[:, 2, 2]) <= 3 * outline.band
        near &= (high >= classes.low).all(axis=1) & (low <= classes.high).all(axis=1)
        index = np.flatnonzero(near)
        if not len(index):
            continue
        tri, low, high = tri[index], low[index], high[index]
        a, b = tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]
        cross = np.cross(a, b)
        whole = np.linalg.norm(cross, axis=1) / 2
        flat = np.abs(cross[:, 2]) / 2
        full, cut = classes.sort(low, high)
        share = full.astype(float)
        upright = flat <= 1e-6 * whole
        k = np.flatnonzero(cut & upright)
        if len(k):
            centre = shapely.points(tri[k, :, :2].mean(axis=1))
            share[k] = shapely.contains(outline.shape, centre) & (
                shapely.distance(edge, centre) > tolerance
            )
        k = np.flatnonzero(cut & ~upright)
        if len(k):
            pieces = shapely.polygons(tri[k, :, :2])
            share[k] = np.minimum(
                shapely.area(shapely.intersection(pieces, outline.shape)) / flat[k], 1.0
            )
        keep = share > 1e-12
        found.append((index[keep] + at, share[keep], (whole * share)[keep], (flat * share)[keep]))
    if not found or not sum(len(f[0]) for f in found):
        raise RefusedError("no_surface")
    index, share, area, flat = (np.concatenate(column) for column in zip(*found, strict=True))
    if not area.sum() > 0:
        raise RefusedError("no_surface")
    piece = _pieces(mesh.triangles[index], len(mesh.vertices))
    sizes = np.bincount(piece, area)
    keep = sizes[piece] >= FLOATER_SHARE * sizes.max()
    return Inside(
        index[keep], share[keep], area[keep], flat[keep], piece[keep], float(area[~keep].sum())
    )


def _pieces(triangles: np.ndarray, vertices: int) -> np.ndarray:
    """For each triangle, which set joined through shared vertices it is of."""
    rows = np.concatenate([triangles[:, 0], triangles[:, 1]])
    columns = np.concatenate([triangles[:, 1], triangles[:, 2]])
    links = coo_matrix((np.ones(len(rows), np.int8), (rows, columns)), shape=(vertices, vertices))
    _, piece = connected_components(links, directed=False)
    return piece[triangles[:, 0]]


@dataclass(frozen=True)
class HeightGrid:
    """Cells of side `cell` whose centres are inside a shape: `top` is the highest surface over
    each and `bottom` the lowest (NaN: none), and each counts for `cell_area`, so that they add
    up to the shape's."""

    inside: np.ndarray
    top: np.ndarray
    bottom: np.ndarray
    cell: float
    cell_area: float

    @property
    def filled(self) -> np.ndarray:
        return self.inside & ~np.isnan(self.top)

    @property
    def empty_share(self) -> float:
        return float(1 - self.filled.sum() / self.inside.sum())


def height_grid(
    local: np.ndarray, triangles: np.ndarray, shape: shapely.Polygon, cells: int = GRID_CELLS
) -> HeightGrid:
    """The highest point of the surface over each cell's centre, of `local` (u, v, height).
    The cell is the side at which the shape holds about `cells` of them."""
    x0, y0, x1, y1 = shape.bounds
    cell = max(math.sqrt(shape.area / cells), math.sqrt((x1 - x0) * (y1 - y0) / _MOST_GRID))
    nx, ny = max(math.ceil((x1 - x0) / cell), 1), max(math.ceil((y1 - y0) / cell), 1)
    shapely.prepare(shape)
    inside = shapely.contains_xy(
        shape, *np.meshgrid(x0 + (np.arange(nx) + 0.5) * cell, y0 + (np.arange(ny) + 0.5) * cell)
    )
    if not inside.any():
        raise RefusedError("too_thin")
    top, bottom = np.full(nx * ny, -np.inf), np.full(nx * ny, np.inf)
    origin = np.array([x0, y0])
    for at in range(0, len(triangles), _CHUNK):
        tri = local[triangles[at : at + _CHUNK]]
        xy = (tri[:, :, :2] - origin) / cell - 0.5  # cell centres at whole numbers
        low, high = _box(xy)
        first = np.maximum(np.ceil(low - 1e-9), 0).astype(np.int64)
        last = np.minimum(np.floor(high + 1e-9), [nx - 1, ny - 1]).astype(np.int64)
        span = np.maximum(last - first + 1, 0)
        count = span[:, 0] * span[:, 1]
        k = np.flatnonzero(count)
        if not len(k):
            continue
        # A few million cell tests at a time, however large the triangles are.
        ends = np.cumsum(count[k])
        for part in np.split(k, np.searchsorted(ends, np.arange(_CHUNK * 4, ends[-1], _CHUNK * 4))):
            if not len(part):
                continue
            n = count[part]
            which = np.repeat(part, n)
            step = np.arange(n.sum()) - np.repeat(np.cumsum(n) - n, n)
            ix = first[which, 0] + step % span[which, 0]
            iy = first[which, 1] + step // span[which, 0]
            p, z = xy[which], tri[which, :, 2]
            a, b = p[:, 1] - p[:, 0], p[:, 2] - p[:, 0]
            q = np.column_stack([ix, iy]) - p[:, 0]
            det = a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]
            good = np.abs(det) > 1e-12
            det = np.where(good, det, 1.0)
            s = (q[:, 0] * b[:, 1] - q[:, 1] * b[:, 0]) / det
            t = (a[:, 0] * q[:, 1] - a[:, 1] * q[:, 0]) / det
            good &= (s >= -1e-9) & (t >= -1e-9) & (s + t <= 1 + 1e-9)
            height = z[:, 0] + s * (z[:, 1] - z[:, 0]) + t * (z[:, 2] - z[:, 0])
            at_cell, height = (iy * nx + ix)[good], height[good]
            np.maximum.at(top, at_cell, height)
            np.minimum.at(bottom, at_cell, height)
    top, bottom = (np.where(np.isfinite(g), g, np.nan).reshape(ny, nx) for g in (top, bottom))
    return HeightGrid(inside, top, bottom, cell, shape.area / int(inside.sum()))


def corner_pull(uv: np.ndarray) -> np.ndarray:
    """How much the outline's area changes for each corner moved by one unit, at most."""
    return np.linalg.norm(np.roll(uv, -1, axis=0) - np.roll(uv, 1, axis=0), axis=1) / 2


def drawn_of(outline: Outline, grid: HeightGrid) -> dict:
    """What is counted and what is not, to be drawn: masks no larger than MASK_SIDE cells a side
    on the base plane, in the model's frame. Cell (row, column) is the square at
    origin + column*cell*u + row*cell*v. `empty` is runs of [row, first column, how many]; a cell
    is empty where any part of it has no counted surface. `counted` is runs of [row, first column,
    heights along `normal`]; a cell is counted where at least half of what is inside the outline
    has a surface, and its height is the highest there."""
    empty = grid.inside & np.isnan(grid.top)
    ny, nx = empty.shape
    k = max(1, math.ceil(max(nx, ny) / MASK_SIDE))
    shape = (-(-ny // k), -(-nx // k))

    def blocks(values: np.ndarray, fill) -> np.ndarray:
        padded = np.full((shape[0] * k, shape[1] * k), fill, values.dtype)
        padded[:ny, :nx] = values
        return padded.reshape(shape[0], k, shape[1], k)

    small = blocks(empty, False).any(axis=(1, 3))
    inside = blocks(grid.inside, False).sum(axis=(1, 3))
    filled = blocks(grid.filled, False).sum(axis=(1, 3))
    top = blocks(np.where(grid.filled, grid.top, -np.inf), -np.inf).max(axis=(1, 3))
    counted = (filled > 0) & (2 * filled >= inside)
    places = max(0, 2 - math.floor(math.log10(grid.cell * k)))
    x0, y0 = outline.shape.bounds[:2]
    plane = outline.plane
    return {
        "origin": (plane.origin + x0 * plane.e1 + y0 * plane.e2).tolist(),
        "u": plane.e1.tolist(),
        "v": plane.e2.tolist(),
        "normal": plane.normal.tolist(),
        "base": plane.origin.tolist(),
        "band": outline.band,
        "cell": grid.cell * k,
        "nx": shape[1],
        "ny": shape[0],
        "empty": [[r, a, b - a] for r, a, b in _runs(small)],
        "counted": [
            [r, a, [round(h, places) for h in top[r, a:b].tolist()]] for r, a, b in _runs(counted)
        ],
    }


def _runs(mask: np.ndarray) -> list[tuple[int, int, int]]:
    """(row, first column, one past the last) of each run of a mask."""
    edges = np.diff(np.pad(mask.astype(np.int8), ((0, 0), (1, 1))), axis=1)
    rows, start = np.nonzero(edges == 1)
    _, end = np.nonzero(edges == -1)
    return [(int(r), int(a), int(b)) for r, a, b in zip(rows, start, end, strict=True)]
