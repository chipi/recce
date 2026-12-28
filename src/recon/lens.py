"""What a photograph's file says its camera starts as: the lens type and the focal length.

The live preview, the import's calibration and the full pass read a file by these rules (ADR-0021).
They are starts: a solve refines what they give.
"""

from __future__ import annotations

import math

# The diagonal of a 36 x 24 mm frame: the 35 mm equivalent focal length is defined over it.
DIAGONAL_35MM = math.hypot(36, 24)
# Millimetres per FocalPlaneResolutionUnit: 2 inch, 3 centimetre, 4 millimetre, 5 micrometre.
_UNIT_MM = {2: 25.4, 3: 10.0, 4: 1.0, 5: 0.001}

# Cameras taken for fisheyes by their maker's name: (make, part of the model; empty for every
# model). A guess: some of their modes deliver straightened pictures. Said as such in the stats.
FISHEYE_CAMERAS = (
    ("gopro", ""),
    ("dji", "osmoaction"),
    ("insta360", ""),
    ("arashivision", ""),
)
# The shape of the frame a maker's 35 mm-equivalent focal length is stated for, where it is not the
# picture's: an iPhone's 16:9 photograph is its 4:3 frame with the top and bottom cut off, and its
# file still says the 4:3 frame's 24 mm. Read against the 16:9 picture's own diagonal, that was
# 2,037 px for Kitchen2 where eight passes solved 2,258 to 2,262; against the 4:3 frame it is 2,219
# (2026-12-28). Other makers are not measured.
NATIVE_ASPECT = {"apple": 4 / 3}
# The preview's model. A PhotoMeta carries no maker or lens name, so `fisheye_rule` has nothing
# that would make its camera a fisheye; the full pass alone acts on the guess, and tries again.
PREVIEW_MODEL = "SIMPLE_RADIAL"


def _squeezed(value: object) -> str:
    return "".join(str(value or "").lower().split())


def fisheye_rule(meta: dict) -> str | None:
    """What makes this a fisheye: `lens name`, `camera maker` (a guess), or None for not one.
    Never the focal length: a fisheye is how a lens maps the view, and rectilinear lenses are
    made far shorter than any limit."""
    if "fisheye" in (meta.get("lens") or "").lower():
        return "lens name"
    make, model = (_squeezed(meta.get(k)) for k in ("make", "model"))
    if any(m in make and part in model for m, part in FISHEYE_CAMERAS):
        return "camera maker"
    return None


def _frame_diagonal(size: tuple[float, float], make: str | None) -> float:
    """In pixels of a `size` picture, the diagonal of the frame its maker states focal lengths
    for."""
    long, short = max(size), min(size)
    native = NATIVE_ASPECT.get(_squeezed(make))
    if native and long / short > native:
        short = long / native
    return math.hypot(long, short)


def equivalent_to_pixels(f35: float, size: tuple[float, float], make: str | None) -> float:
    return f35 / DIAGONAL_35MM * _frame_diagonal(size, make)


def pixels_to_equivalent(pixels: float, size: tuple[float, float], make: str | None) -> float:
    return pixels * DIAGONAL_35MM / _frame_diagonal(size, make)


def plane_focal(
    focal_mm: float | None,
    density: float | None,
    unit: int,
    size: tuple[float, float],
    taken_width: float | None = None,
) -> float | None:
    """The focal length in pixels of a `size` picture from the sensor's pixel density, or None.
    The density counts the pixels as taken, `taken_width` wide where the file says so."""
    unit_mm = _UNIT_MM.get(unit)
    if not (focal_mm and density and unit_mm):
        return None
    return focal_mm * density / unit_mm * max(size) / max(taken_width or max(size), 1.0)


def stated_focal(
    size: tuple[float, float],
    *,
    make: str | None = None,
    f35: float | None = None,
    plane: float | None = None,
) -> tuple[float, str] | None:
    """The focal length in pixels of a `size` picture and what gave it: `focal plane` (`plane`,
    from `plane_focal`) before `35 mm`. None when neither is given."""
    if plane is not None:
        return plane, "focal plane"
    if f35:
        return equivalent_to_pixels(f35, size, make), "35 mm"
    return None


__all__ = [
    "DIAGONAL_35MM",
    "FISHEYE_CAMERAS",
    "NATIVE_ASPECT",
    "PREVIEW_MODEL",
    "equivalent_to_pixels",
    "fisheye_rule",
    "pixels_to_equivalent",
    "plane_focal",
    "stated_focal",
]
