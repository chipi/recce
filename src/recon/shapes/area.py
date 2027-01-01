"""The area of the surface inside an outline, and the same seen from above.

What it cannot do: tell a surface from another nearer the base plane than the band (both are
counted, and `surfaces_overlap` says so); give an area that holds at every fineness of a rough
surface (`coarse` is the area of a copy merged on a grid a hundredth of the outline's width, and
`rough_surface` says the two differ by more than a tenth); count what has no surface.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace

import numpy as np
import shapely

from recon.shapes import RefusedError
from recon.shapes.figure import Figure, Size, figure
from recon.shapes.mesh import Mesh, mesh_of
from recon.shapes.outline import (
    GRID_CELLS,
    Outline,
    corner_pull,
    height_grid,
    inside_of,
    outline_of,
    polygon_of,
)
from recon.shapes.plane import sigmas_of, unit

_ROUGH = 1.1
_OVERLAP = 1.2
_HOLES = 0.01
_COARSE_CELLS = 50  # to the outline's radius
_TALL = 4


@dataclass(frozen=True)
class Area:
    surface: Figure
    seen: Figure  # from above, along `seen_along`: overlaps once
    coarse: Figure  # the surface's, on the coarsened copy
    coarse_cell: float  # model units
    no_surface_share: float  # of the outline
    dropped: float  # floaters' area, model units squared
    band: float  # model units
    reasons: tuple[str, ...]


def area(
    mesh: Mesh,
    corners,
    size: Size,
    sigma=None,
    up=(0.0, 0.0, 1.0),
    seen_along=None,
    band: float | None = None,
    cells: int = GRID_CELLS,
) -> Area:
    """`corners` clicked in order on the surface; `seen_along` is the direction looked along, by
    default `up`. RefusedError: outline_of's and no_surface."""
    outline = outline_of(corners, sigma, up, band)
    s, assumed = sigmas_of(None if sigma is None else outline.plane.sigmas, outline.corners)
    found = inside_of(mesh, outline)
    surface = float(found.area.sum())
    triangles = mesh.triangles[found.index]
    grid = height_grid(outline.local(mesh.vertices), triangles, outline.shape, cells)

    reasons = [*outline.plane.reasons, *assumed]
    if grid.empty_share > _HOLES:
        reasons.append("holes")
    if found.dropped:
        reasons.append("floaters_dropped")
    covered = grid.filled.sum() * grid.cell_area
    if found.flat.sum() > _OVERLAP * max(covered, grid.cell_area):
        reasons.append("surfaces_overlap")

    cell = float(shapely.minimum_bounding_radius(outline.shape)) / _COARSE_CELLS
    coarse = _coarse_area(mesh, outline, cell)
    if surface > _ROUGH * coarse:
        reasons.append("rough_surface")

    # Picking: the corners move the outline over the surface beside it.
    ratio = max(surface / outline.shape.area, 1.0)
    picking = ratio * math.sqrt(float(((s * corner_pull(outline.uv)) ** 2).sum()))
    seen, seen_pick, seen_reasons = _seen(
        mesh, triangles, outline, s, unit(up if seen_along is None else seen_along), cells
    )
    reasons = tuple(dict.fromkeys(reasons))
    return Area(
        figure(surface, picking, size, 2, reasons),
        figure(seen, seen_pick, size, 2, (*reasons, *seen_reasons)),
        figure(coarse, picking, size, 2, reasons),
        cell,
        grid.empty_share,
        found.dropped,
        outline.band,
        reasons,
    )


def _coarse_area(mesh: Mesh, outline: Outline, cell: float) -> float:
    """The area inside of the same surface with its vertices merged, in each square of side `cell`
    on the base plane and _TALL of it in height, into their mean. Taller than wide, so that noise
    square to the surface is averaged away; surfaces closer than that become one."""
    # Past the outline by a few cells: merging pulls an open border inward.
    wide = replace(outline, shape=outline.shape.buffer(3 * cell), band=outline.band + 3 * cell)
    used, faces = np.unique(mesh.triangles[inside_of(mesh, wide).index], return_inverse=True)
    v = mesh.vertices[used]
    local = outline.local(v)
    at = np.floor((local - local.min(axis=0)) / (cell * np.array([1, 1, _TALL]))).astype(np.int64)
    span = at.max(axis=0) + 1
    key = at[:, 0] + span[0] * (at[:, 1] + span[1] * at[:, 2])
    _, group = np.unique(key, return_inverse=True)
    count = np.bincount(group)
    mean = np.column_stack([np.bincount(group, v[:, i]) / count for i in range(3)])
    try:
        return float(inside_of(mesh_of(mean, group[faces.reshape(-1, 3)]), outline).area.sum())
    except RefusedError:  # the whole surface is smaller than one square
        return 0.0


def _seen(mesh, triangles, outline: Outline, s, direction, cells):
    """The outline as it looks along `direction`, less the part with no surface."""
    axis = np.eye(3)[np.argmin(np.abs(direction))]
    e1 = np.cross(axis, direction)
    e1 /= np.linalg.norm(e1)
    axes = np.column_stack([e1, np.cross(direction, e1), direction])
    uv = (outline.corners - outline.plane.origin) @ axes[:, :2]
    if abs(direction @ outline.plane.normal) < 1e-3:
        return 0.0, None, ("outline_upright",)
    shape = polygon_of(uv)
    local = (mesh.vertices - outline.plane.origin) @ axes
    grid = height_grid(local, triangles, shape, cells)
    seen = shape.area * (1 - grid.empty_share)
    picking = math.sqrt(float(((s * corner_pull(uv)) ** 2).sum()))
    return float(seen), picking, ()
