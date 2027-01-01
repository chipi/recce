"""The volume between the surface and the base plane of a rim clicked on it, above and below kept
apart.

Only the surface the corners were clicked on is counted (recon.shapes.joined), and of that the
highest over each cell of a grid on the base plane (outline.height_grid). The
cell is the side at which the outline holds 250 000 of them, about 500 across: halving it moves the
volume of the test bodies by well under 1 %.

A cell with no counted surface is a hole, and is not in `above` or `below`. The ranges fill each
hole level with the surface round it: with the lowest and the highest height found round it (and
the base, where the hole reaches the rim, and what else is seen over it). That is a guess's
bounds, not an error: a deeper pit or a higher peak inside a hole is not covered.

What it cannot do: overhangs, caves and undersides. Only what is seen looking square down on the
base plane counts, so the space under a lip is counted as solid. A roof joined to the ground it
stands over is said (`surfaces_overlap`), not taken apart.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy import ndimage

from recon.shapes.figure import Figure, Size, figure
from recon.shapes.joined import counted_of
from recon.shapes.mesh import Mesh
from recon.shapes.outline import (
    GRID_CELLS,
    HeightGrid,
    drawn_of,
    inside_of,
    outline_of,
)

_HOLES = 0.001


@dataclass(frozen=True)
class Volume:
    """`above` and `below` are of the cells that have a surface; the ranges (lowest, highest, in
    the figures' unit, without the size's or the picking's uncertainty) count the holes too."""

    above: Figure
    below: Figure
    above_range: tuple[float, float]
    below_range: tuple[float, float]
    cells: int  # inside the outline
    empty_cells: int
    empty_share: float
    cell: float  # model units
    band: float  # model units
    reasons: tuple[str, ...]
    unjoined_share: float  # of the empty share: only a surface not joined to the clicked one
    twice_share: float  # of the outline, where the counted surface lies over itself
    told: bool  # whether the clicked surface could be told
    widest_hole: float  # the widest circle in a hole over the widest in the outline
    drawn: dict  # outline.drawn_of


def volume(
    mesh: Mesh,
    corners,
    size: Size,
    sigma=None,
    up=(0.0, 0.0, 1.0),
    band: float | None = None,
    cells: int = GRID_CELLS,
) -> Volume:
    """`corners` clicked in order round the rim. Refused: outline_of's, no_surface, too_thin."""
    outline = outline_of(corners, sigma, up, band)
    found = inside_of(mesh, outline)
    of = counted_of(mesh, outline, found, outline.local(mesh.vertices), cells)
    grid = of.grid
    heights = grid.top[grid.filled]
    above = float(heights[heights > 0].sum()) * grid.cell_area
    below = float(-heights[heights < 0].sum()) * grid.cell_area

    reasons = [*outline.plane.reasons, *of.reasons]
    if sigma is None:
        reasons.append("picking_assumed")
    if grid.empty_share > _HOLES:
        reasons.append("holes")
    if found.dropped:
        reasons.append("floaters_dropped")
    reasons = tuple(dict.fromkeys(reasons))

    # The base plane's height, over the footprint it moves the figure by.
    centre = outline.shape.centroid
    at = outline.plane.origin + centre.x * outline.plane.e1 + centre.y * outline.plane.e2
    base = outline.plane.height_sigma(at)
    low, high = _filled(grid)
    seen = of.unjoined_top[grid.inside & np.isnan(grid.top)]
    low, high = np.fmin(low, seen), np.fmax(high, seen)
    unit = size.metres_per_unit or 1.0
    figures, ranges = [], []
    for value, footprint, fill_low, fill_high in (
        (above, (heights > 0).sum(), np.maximum(low, 0), np.maximum(high, 0)),
        (below, (heights < 0).sum(), np.maximum(-high, 0), np.maximum(-low, 0)),
    ):
        picking = base * float(footprint) * grid.cell_area
        figures.append(figure(value, picking, size, 3, reasons))
        ranges.append(
            tuple(
                (value + float(f.sum()) * grid.cell_area) * unit**3 for f in (fill_low, fill_high)
            )
        )
    return Volume(
        *figures,
        *ranges,
        int(grid.inside.sum()),
        int(grid.inside.sum() - grid.filled.sum()),
        grid.empty_share,
        grid.cell,
        outline.band,
        reasons,
        of.unjoined_share,
        of.twice_share,
        of.told,
        _widest_hole(grid),
        drawn_of(outline, grid),
    )


def _widest_hole(grid: HeightGrid) -> float:
    empty = grid.inside & np.isnan(grid.top)
    if not empty.any():
        return 0.0
    hole, whole = (ndimage.distance_transform_edt(np.pad(m, 1)).max() for m in (empty, grid.inside))
    return float(hole / whole)


def _filled(grid: HeightGrid) -> tuple[np.ndarray, np.ndarray]:
    """For each empty cell, the lowest and highest height it is allowed: those of the filled cells
    round its hole, with the base's 0 where the hole reaches the outline or nothing is round it."""
    empty = grid.inside & np.isnan(grid.top)
    holes, count = ndimage.label(empty)
    if not count:
        return np.zeros(0), np.zeros(0)
    low, high = np.full(count + 1, np.inf), np.full(count + 1, -np.inf)
    padded = np.pad(holes, 1)
    top = np.pad(grid.top, 1, constant_values=np.nan)
    inside = np.pad(grid.inside, 1)
    for axis, step in ((0, 1), (0, -1), (1, 1), (1, -1)):
        beside = np.roll(top, step, axis)
        meets = (padded > 0) & ~np.isnan(beside)
        np.minimum.at(low, padded[meets], beside[meets])
        np.maximum.at(high, padded[meets], beside[meets])
        rim = padded[(padded > 0) & ~np.roll(inside, step, axis)]
        low[rim] = np.minimum(low[rim], 0.0)
        high[rim] = np.maximum(high[rim], 0.0)
    low, high = np.where(np.isfinite(low), low, 0.0), np.where(np.isfinite(high), high, 0.0)
    return low[holes[empty]], high[holes[empty]]
