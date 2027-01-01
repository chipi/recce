"""One measured figure: its value, how sure, and why.

Uncertainties follow recon.project.scale: a sigma is one standard deviation, and the "±" a person
reads is SHOWN_SIGMAS of them. The size's relative sigma r is one error shared by every part of a
figure, so it is r, 2r or 3r of the whole length, area or volume and is never averaged down over
segments or triangles; picking is independent of it and adds in quadrature.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from recon.project.scale import SHOWN_SIGMAS, end_sigma

# Rounding the uncertainty down to its one figure may not take more than this share of it.
_MOST_LOST = 0.05


@dataclass(frozen=True)
class Size:
    """Metres per model unit (None: the model has no size) and its relative sigma (None: nothing
    says how sure it is)."""

    metres_per_unit: float | None
    relative: float | None = None


@dataclass(frozen=True)
class Figure:
    """`value` and `uncertainty` are rounded for display, `uncertainty` being the "±"; `raw` and
    `raw_sigma` (one sigma) are not rounded. `unit`: m, m2, m3, deg, or u, u2, u3 without a size."""

    value: float
    uncertainty: float | None
    unit: str
    raw: float
    raw_sigma: float | None
    reasons: tuple[str, ...] = ()


def spot_sigma(length: float, pixel: float | None, detail: float | None) -> float:
    """One picked spot's sigma in model units, for a shape about `length` across."""
    return end_sigma(length, pixel, detail)


def _one_figure(x: float) -> tuple[float, int]:
    place = math.floor(math.log10(x))
    step = 10.0**place
    nearest = round(x / step) * step
    if nearest < x * (1 - _MOST_LOST):
        nearest += step
    return nearest, math.floor(math.log10(nearest) + 1e-9)


def rounded(value: float, shown: float | None, figures: int | None = None):
    """(value, uncertainty) as a person reads them: the uncertainty to one figure and the value to
    the same place. With `figures` (3, for areas and volumes) the value has no more than that, and
    2 when the uncertainty is beyond 5 % of it; the uncertainty then rounds up to the value's
    place, never stated finer than the value."""
    if shown is None or not shown > 0:
        if not value:
            return 0.0, shown
        place = math.floor(math.log10(abs(value))) - 2
        return round(value, -place), shown
    one, place = _one_figure(shown)
    if figures and value:
        kept = 2 if shown > 0.05 * abs(value) else figures
        coarsest = math.floor(math.log10(abs(value))) - kept + 1
        if coarsest > place:
            place = coarsest
            one = math.ceil(shown / 10.0**place - 1e-9) * 10.0**place
    return round(value, -place), round(one, -place)


def figure(
    model_value: float,
    picking: float | None,
    size: Size,
    dimension: int,
    reasons: tuple[str, ...] = (),
) -> Figure:
    """A length (dimension 1), area (2) or volume (3) from its value and picking sigma in model
    units; `picking` None when it cannot be told, which the caller says in `reasons`."""
    factor = size.metres_per_unit
    relative = size.relative
    if factor is None:
        unit, factor, relative = "u", 1.0, 0.0
        reasons += ("no_size",)
    else:
        unit = "m"
        if relative is None:
            reasons += ("size_not_checked",)
    value = model_value * factor**dimension
    sigma = None
    if picking is not None and relative is not None:
        sigma = math.hypot(picking * factor**dimension, dimension * relative * value)
    shown = None if sigma is None else SHOWN_SIGMAS * sigma
    out, plus = rounded(value, shown, None if dimension == 1 else 3)
    unit += "" if dimension == 1 else str(dimension)
    return Figure(out, plus, unit, value, sigma, reasons)


def angle_figure(degrees: float, sigma: float | None, reasons: tuple[str, ...] = ()) -> Figure:
    """Whole degrees, and never surer than one."""
    plus = None if sigma is None else float(max(1, math.ceil(SHOWN_SIGMAS * sigma - 1e-9)))
    return Figure(float(round(degrees)), plus, "deg", degrees, sigma, reasons)
