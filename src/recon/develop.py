"""Developing photographs: from the camera's file to the rendition a stage reads (plan: workflows
and develop, 2026-12-24).

A recipe is a small set of numbers applied alike to every photograph of a light group; the
original is never changed, and a rendition is a cache made from original and recipe. Two recipes
may apply to a photograph: the *matching* one (neutral, what geometry reads) and an optional *look*
(what the texture and splat are painted from).

RAW goes through LibRaw (rawpy) to linear light with one white balance; JPEG and video frames are
taken back to linear from sRGB, so the same recipe applies in reduced form (what the camera
clipped or compressed stays lost). In linear light: exposure, temperature, tint and red restore as
channel gains. After the sRGB curve: contrast, dehaze and the tone-by-channel grade as one curve per
channel, then saturation.
"""

from __future__ import annotations

import hashlib
import io
import json
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

RAW_SUFFIXES = (".nef", ".arw", ".raf", ".cr2", ".cr3", ".dng", ".orf", ".rw2")
# The middle grey a set's median luminance is brought to (linear light).
MIDDLE_GREY = 0.18
_KNOTS = np.array([0.0, 0.25, 0.5, 0.75, 1.0])
_CONTRAST = np.array([0.0, -0.07, 0.0, 0.07, 0.0])
_DEHAZE = np.array([-0.10, -0.08, -0.02, 0.03, 0.0])
_RANGES = np.array(
    [[1.0, 0.6, 0.1, 0.0, 0.0], [0.0, 0.5, 1.0, 0.5, 0.0], [0.0, 0.0, 0.1, 0.6, 1.0]]
)
_GRADE_REACH = 0.15
_LUMA = np.array([0.2126, 0.7152, 0.0722])


@dataclass(frozen=True)
class Recipe:
    """Every field 0 is "leave as it is". `wb` are the R, G, B multipliers for a RAW file (green
    1.0); None takes the camera's own for each photograph, which is not the same for a whole group:
    `group_wb` gives one."""

    wb: tuple[float, float, float] | None = None
    exposure: float = 0.0  # EV
    temperature: float = 0.0  # -1 cooler .. +1 warmer
    tint: float = 0.0  # -1 green .. +1 magenta
    contrast: float = 0.0  # -1 .. +1
    saturation: float = 0.0  # -1 .. +1
    red: float = 0.0  # red restore, 0 .. 2: water takes red first
    dehaze: float = 0.0  # 0 .. 1
    # Tone by channel: shadows, midtones, highlights, each R, G, B, -1 .. +1.
    grade: tuple[float, ...] = field(default=(0.0,) * 9)

    def to_dict(self) -> dict:
        return {"recipe": 1, **asdict(self)}

    @classmethod
    def from_dict(cls, data: dict) -> Recipe:
        known = {k: data[k] for k in cls.__dataclass_fields__ if k in data}
        if known.get("wb") is not None:
            known["wb"] = tuple(float(v) for v in known["wb"])
        grade = tuple(float(v) for v in known.get("grade", (0.0,) * 9))
        if len(grade) != 9:
            raise ValueError("grade holds nine numbers: shadows, midtones, highlights by R, G, B")
        return cls(**{**known, "grade": grade})

    def key(self) -> str:
        """Names a rendition: the same recipe gives the same key."""
        return hashlib.sha256(json.dumps(self.to_dict(), sort_keys=True).encode()).hexdigest()[:16]


PRESETS: dict[str, Recipe] = {
    "neutral": Recipe(),
    "daylight": Recipe(temperature=0.1, contrast=0.1),
    "underwater-blue": Recipe(red=1.05, temperature=0.08, exposure=0.1, contrast=0.25, dehaze=0.7),
    "underwater-green": Recipe(red=0.9, tint=0.35, contrast=0.25, dehaze=0.6),
    "underwater-lights": Recipe(red=0.45, contrast=0.15, dehaze=0.3),
}


def is_raw(path: Path) -> bool:
    return path.suffix.lower() in RAW_SUFFIXES


def as_shot_wb(path: Path) -> tuple[float, float, float]:
    """The camera's own white balance for a RAW file, as R, G, B multipliers with green 1."""
    import rawpy

    with rawpy.imread(str(path)) as raw:
        r, g, b, _ = raw.camera_whitebalance
    return (r / g, 1.0, b / g)


def group_wb(paths: list[Path]) -> tuple[float, float, float]:
    """One white balance for a light group: the median of its photographs' own (RC-P5: one white
    balance for the set registers best and leaves no colour seams)."""
    all_wb = np.array([as_shot_wb(p) for p in paths])
    r, g, b = np.median(all_wb, axis=0)
    return (float(r), float(g), float(b))


def exposure_for(medians: list[float]) -> float:
    """The EV that brings a group's median luminance (the median of each photograph's median, in
    linear light) to middle grey; one value for the group."""
    level = float(np.median(medians))
    return float(np.log2(MIDDLE_GREY / level)) if level > 0 else 0.0


def linear(
    path: Path,
    wb: tuple[float, float, float] | None = None,
    half: bool = False,
    upright: bool = True,
) -> np.ndarray:
    """The photograph in linear light, uint16 RGB with 65535 at the sensor's white, upright;
    `upright=False` keeps a JPEG's pixels as stored (a RAW file is always turned upright)."""
    if is_raw(path):
        import rawpy

        with rawpy.imread(str(path)) as raw:
            params = dict(no_auto_bright=True, output_bps=16, gamma=(1, 1), half_size=half)
            if wb is None:
                rgb = raw.postprocess(use_camera_wb=True, **params)
            else:
                rgb = raw.postprocess(user_wb=[wb[0], wb[1], wb[2], wb[1]], **params)
        return rgb
    with Image.open(path) as im:
        srgb = np.asarray((ImageOps.exif_transpose(im) if upright else im).convert("RGB"))
    return _SRGB_TO_LINEAR16[srgb]


def _from_srgb(v: np.ndarray) -> np.ndarray:
    return np.where(v <= 0.04045, v / 12.92, ((v + 0.055) / 1.055) ** 2.4).astype(np.float32)


_SRGB_TO_LINEAR16 = (_from_srgb(np.arange(256) / 255.0) * 65535.0 + 0.5).astype(np.uint16)


def _to_srgb(v: np.ndarray) -> np.ndarray:
    v = np.clip(v, 0.0, 1.0)
    return np.where(v <= 0.0031308, v * 12.92, 1.055 * v ** (1 / 2.4) - 0.055).astype(np.float32)


def curves(recipe: Recipe) -> np.ndarray:
    """One tone curve per channel as its values at 0, 0.25, 0.5, 0.75 and 1."""
    grade = np.array(recipe.grade).reshape(3, 3)  # range x channel
    out = np.empty((3, 5))
    for c in range(3):
        out[c] = (
            _KNOTS
            + recipe.contrast * _CONTRAST
            + recipe.dehaze * _DEHAZE
            + _GRADE_REACH * (grade[:, c] @ _RANGES)
        )
    return np.clip(out, 0.0, 1.0)


def gains(recipe: Recipe) -> np.ndarray:
    ev = 2.0**recipe.exposure
    return ev * np.array([
        (1 + 0.5 * recipe.temperature) * (1 + recipe.red),
        1 - 0.3 * recipe.tint,
        1 - 0.5 * recipe.temperature,
    ])  # fmt: skip


def lookup(recipe: Recipe) -> np.ndarray:
    """Gains, the sRGB curve and the tone curve as one table per channel: linear uint16 in, sRGB
    uint8 out. Everything but saturation works on one channel at a time, so a table holds it."""
    levels = np.arange(65536, dtype=np.float64) / 65535.0
    table, gain = curves(recipe), gains(recipe)
    out = np.empty((3, 65536), dtype=np.uint8)
    for c in range(3):
        v = np.interp(_to_srgb(levels * gain[c]), _KNOTS, table[c])
        out[c] = (np.clip(v, 0.0, 1.0) * 255.0 + 0.5).astype(np.uint8)
    return out


def apply(lin: np.ndarray, recipe: Recipe) -> np.ndarray:
    """The rendition of a linear photograph (uint16, or float with 1.0 at white): uint8 sRGB."""
    if lin.dtype != np.uint16:
        lin = (np.clip(lin, 0.0, 1.0) * 65535.0 + 0.5).astype(np.uint16)
    table = lookup(recipe)
    out = np.stack([table[c][lin[..., c]] for c in range(3)], axis=-1)
    if recipe.saturation:
        v = out.astype(np.float32)
        luma = (v @ _LUMA.astype(np.float32))[..., None]
        out = np.clip(luma + (v - luma) * (1 + recipe.saturation) + 0.5, 0, 255).astype(np.uint8)
    return out


def develop(path: Path, recipe: Recipe, long_side: int | None = None) -> Image.Image:
    """A photograph developed by a recipe, reduced to `long_side` when given. A RAW file reduced
    to half its size or less is demosaiced at half size, four times faster."""
    half = False
    if long_side and is_raw(path):
        import rawpy

        with rawpy.imread(str(path)) as raw:
            half = max(raw.sizes.width, raw.sizes.height) >= 2 * long_side
    image = Image.fromarray(apply(linear(path, recipe.wb, half), recipe))
    if long_side and max(image.size) > long_side:
        image.thumbnail((long_side, long_side), Image.LANCZOS)
    return image


def median_luminance(path: Path, wb: tuple[float, float, float] | None = None) -> float:
    """A photograph's median luminance in linear light, from a half-size read."""
    lin = linear(path, wb, half=True)[::4, ::4].astype(np.float32) / 65535.0
    return float(np.median(lin @ _LUMA.astype(np.float32)))


def small_luminance(path: Path) -> float:
    """A photograph's median luminance (linear light) from the smallest read there is, to rank
    photographs by: a RAW file's embedded preview, a JPEG decoded at a fraction of its size."""
    if is_raw(path):
        import rawpy

        try:
            with rawpy.imread(str(path)) as raw:
                thumb = raw.extract_thumb()
        except rawpy.LibRawError:
            thumb = None
        if thumb is None or thumb.format != rawpy.ThumbFormat.JPEG:
            return median_luminance(path)
        source = io.BytesIO(thumb.data)
    else:
        source = path
    with Image.open(source) as im:
        im.draft("RGB", (400, 400))
        small = im.convert("RGB")
        small.thumbnail((400, 400))
    lin = _SRGB_TO_LINEAR16[np.asarray(small)].astype(np.float32) / 65535.0
    return float(np.median(lin @ _LUMA.astype(np.float32)))


def group_recipe(paths: list[Path], base: Recipe | None = None, sample: int = 12) -> Recipe:
    """A recipe for a light group: `base` (a preset) with one white balance for the group (RAW
    only) and the exposure that brings the group to middle grey, measured on up to `sample`
    photographs spread through it."""
    base = base or Recipe()
    step = max(1, len(paths) // sample)
    chosen = paths[::step][:sample]
    raws = [p for p in chosen if is_raw(p)]
    wb = group_wb(raws) if raws else None
    ev = exposure_for([median_luminance(p, wb) for p in chosen])
    return replace(base, wb=wb, exposure=round(base.exposure + ev, 3))
