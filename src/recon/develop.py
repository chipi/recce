"""Developing photographs: from the camera's file to the rendition a stage reads (plan: workflows
and develop, 2026-12-24).

A recipe is a small set of numbers applied alike to every photograph of a light group; the
original is never changed, and a rendition is a cache made from original and recipe. Two recipes
may apply to a photograph: the *matching* one, what geometry reads, and an optional *look*, what the
texture and splat are painted from. Matching is neutral in tone and colour: it holds the group's
white balance and one exposure, and every preset is a look (`Recipe.neutral_part`).

RAW goes through LibRaw (rawpy) to linear light with one white balance; JPEG and video frames are
taken back to linear from sRGB, so the same recipe applies in reduced form (what the camera
clipped or compressed stays lost). In linear light: exposure, temperature and tint as channel
gains. Red restore acts on a RAW file's camera channels, before the colour matrix clips what it
leaves negative; on anything else it is a gain like the others. After the sRGB curve, in display
space: contrast, dehaze and the tone-by-channel grade as one curve per channel; shadows,
highlights, whites and blacks; the master tone curve, then the channel's own. All of these are one
table per channel. Then, pixel by pixel, HSL per colour band and saturation.

White balance is three multipliers. For a RAW file they also read as a colour temperature in Kelvin
and a tint, through the camera's own matrix.
"""

from __future__ import annotations

import hashlib
import io
import json
import math
from dataclasses import asdict, dataclass, field, replace
from functools import lru_cache
from itertools import pairwise
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

RAW_SUFFIXES = (
    ".nef",
    ".arw",
    ".raf",
    ".cr2",
    ".cr3",
    ".dng",
    ".orf",
    ".rw2",
    ".pef",
    ".rwl",
    ".srw",
    ".3fr",
    ".gpr",
)
# The middle grey a set's median luminance is brought to (linear light).
MIDDLE_GREY = 0.18
# Auto exposure brightens no further than the 99th percentile reaching this, and stays within
# this many stops either way.
_HIGHLIGHT = 0.95
_AUTO_REACH = 2.0
RECIPE_VERSION = 3
_KNOTS = np.array([0.0, 0.25, 0.5, 0.75, 1.0])
_CONTRAST = np.array([0.0, -0.07, 0.0, 0.07, 0.0])
_DEHAZE = np.array([-0.10, -0.08, -0.02, 0.03, 0.0])
_RANGES = np.array(
    [[1.0, 0.6, 0.1, 0.0, 0.0], [0.0, 0.5, 1.0, 0.5, 0.0], [0.0, 0.0, 0.1, 0.6, 1.0]]
)
_GRADE_REACH = 0.15
_LUMA = np.array([0.2126, 0.7152, 0.0722])
_TONE_REACH = 0.07  # shadows and highlights, in display space
_POINT_REACH = 0.15  # whites and blacks
_IDENTITY = ((0.0, 0.0), (1.0, 1.0))
CURVE_POINTS = (2, 16)
_CURVES = ("curve", "curve_r", "curve_g", "curve_b")
_TONES = ("highlights", "shadows", "whites", "blacks")
# The HSL bands in order: red, orange, yellow, green, aqua, blue, purple, magenta.
BAND_CENTRES = (0, 30, 60, 120, 180, 240, 270, 300)  # degrees of hue
_HUE_REACH = 30.0  # degrees at +-1
_LUM_REACH = 0.5
# The chroma (0..255) from which a pixel takes a band's luminance in full: a grey has no band.
_FULL_CHROMA = 32.0
KELVIN_RANGE = (2000.0, 15000.0)
TINT_RANGE = (-150.0, 150.0)
_TINT_PER_UV = 3000.0  # the DNG SDK's scale: tint 150 is 0.05 off the locus in CIE 1960 uv
# A tint never takes a camera channel below this share of what it reads on the locus.
_CHANNEL_FLOOR = 0.25
_WHITE = 65535
_CLIPPED, _DARK = 0.95, 0.005


def _numbers(values: object, count: int) -> bool:
    return (
        isinstance(values, list | tuple)
        and len(values) == count
        and all(type(v) in (int, float) and math.isfinite(v) for v in values)
    )


def _points(name: str, value: object) -> tuple[tuple[float, float], ...]:
    least, most = CURVE_POINTS
    if not (
        isinstance(value, list | tuple)
        and least <= len(value) <= most
        and all(_numbers(p, 2) and all(0 <= v <= 1 for v in p) for p in value)
    ):
        raise ValueError(f"{name} holds {least} to {most} points [x, y], each in 0..1")
    if any(a[0] >= b[0] for a, b in pairwise(value)):
        raise ValueError(f"{name} is sorted by x, and no two points share one")
    return tuple((float(x), float(y)) for x, y in value)


def _light(value: object) -> tuple[float, float]:
    if not (
        _numbers(value, 2)
        and KELVIN_RANGE[0] <= value[0] <= KELVIN_RANGE[1]
        and TINT_RANGE[0] <= value[1] <= TINT_RANGE[1]
    ):
        raise ValueError("light is null or a Kelvin and a tint within their ranges")
    return (float(value[0]), float(value[1]))


@dataclass(frozen=True)
class HSL:
    """Hue, saturation and luminance per colour band (`BAND_CENTRES`), each -1 .. +1."""

    hue: tuple[float, ...] = (0.0,) * 8
    saturation: tuple[float, ...] = (0.0,) * 8
    luminance: tuple[float, ...] = (0.0,) * 8

    @classmethod
    def from_dict(cls, data: object) -> HSL:
        names = cls.__dataclass_fields__
        if not isinstance(data, dict) or set(data) - set(names):
            raise ValueError(f"hsl holds {', '.join(names)}")
        for name, values in data.items():
            if not (_numbers(values, 8) and all(-1 <= v <= 1 for v in values)):
                raise ValueError(f"hsl {name} holds eight numbers in -1..1")
        return cls(**{name: tuple(float(v) for v in values) for name, values in data.items()})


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
    highlights: float = 0.0  # -1 .. +1, the bright half
    shadows: float = 0.0  # -1 .. +1, the dark half
    whites: float = 0.0  # -1 .. +1, the white point
    blacks: float = 0.0  # -1 .. +1, the black point
    saturation: float = 0.0  # -1 .. +1
    red: float = 0.0  # red restore, 0 .. 2: water takes red first
    dehaze: float = 0.0  # 0 .. 1
    # Tone by channel: shadows, midtones, highlights, each R, G, B, -1 .. +1.
    grade: tuple[float, ...] = field(default=(0.0,) * 9)
    # Tone curves as control points in display space: the master, then one per channel.
    curve: tuple[tuple[float, float], ...] = _IDENTITY
    curve_r: tuple[tuple[float, float], ...] = _IDENTITY
    curve_g: tuple[tuple[float, float], ...] = _IDENTITY
    curve_b: tuple[tuple[float, float], ...] = _IDENTITY
    hsl: HSL = HSL()
    # An absolute white balance (Kelvin, tint) that no camera has turned into `wb` yet: what an
    # imported preset carries. `kelvin_to_wb` resolves it where the preset meets a group.
    light: tuple[float, float] | None = None

    def to_dict(self) -> dict:
        return {"recipe": RECIPE_VERSION, **asdict(self)}

    def neutral_part(self, reduced: bool = False) -> Recipe:
        """What of a recipe geometry may read: white balance and exposure. A photograph without
        sensor data (`reduced`) has no `wb`, so temperature and tint are its white balance."""
        kept = Recipe(wb=self.wb, exposure=self.exposure)
        if reduced:
            kept = replace(kept, temperature=self.temperature, tint=self.tint)
        return kept

    @classmethod
    def from_dict(cls, data: dict) -> Recipe:
        known = {k: data[k] for k in cls.__dataclass_fields__ if k in data}
        if known.get("wb") is not None:
            known["wb"] = tuple(float(v) for v in known["wb"])
        if known.get("light") is not None:
            known["light"] = _light(known["light"])
        grade = tuple(float(v) for v in known.get("grade", (0.0,) * 9))
        if len(grade) != 9:
            raise ValueError("grade holds nine numbers: shadows, midtones, highlights by R, G, B")
        for name in _TONES:
            if name in known:
                if not (_numbers([known[name]], 1) and -1 <= known[name] <= 1):
                    raise ValueError(f"{name} is a number in -1..1")
                known[name] = float(known[name])
        for name in _CURVES:
            if name in known:
                known[name] = _points(name, known[name])
        if "hsl" in known:
            known["hsl"] = HSL.from_dict(known["hsl"])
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


def migrate_entry(entry: dict) -> dict:
    """A group's stored entry from before matching was neutral: what was creative in `matching`
    becomes the look, unless the group has a look of its own, and matching keeps white balance
    and exposure. An entry of this version is returned as it is."""
    if entry["matching"].get("recipe", 1) >= RECIPE_VERSION:
        return entry
    old = Recipe.from_dict(entry["matching"])
    reduced = old.wb is None
    kept = old.neutral_part(reduced)
    preset = PRESETS.get(entry.get("preset"))
    # A reduced group's shift that is its preset's was never a white balance someone set.
    if reduced and preset and (old.temperature, old.tint) == (preset.temperature, preset.tint):
        kept = replace(kept, temperature=0.0, tint=0.0)
    look = entry.get("look")
    if look is None:
        look = None if old == kept else old.to_dict()
    else:
        look = Recipe.from_dict(look).to_dict()
    return {**entry, "matching": kept.to_dict(), "look": look}


def is_raw(path: Path) -> bool:
    return path.suffix.lower() in RAW_SUFFIXES


def _postprocess(path: Path, options: dict) -> np.ndarray:
    from recon import decode, limits

    return decode.call(decode.raw_develop, path, options, time_s=limits.DEVELOP_DECODE_S)


def as_shot_wb(path: Path) -> tuple[float, float, float]:
    """The camera's own white balance for a RAW file, as R, G, B multipliers with green 1."""
    from recon import decode

    r, g, b, _ = decode.call(decode.raw_white_balance, path)
    return (r / g, 1.0, b / g)


def group_wb(paths: list[Path]) -> tuple[float, float, float]:
    """One white balance for a light group: the median of its photographs' own (RC-P5: one white
    balance for the set registers best and leaves no colour seams)."""
    all_wb = np.array([as_shot_wb(p) for p in paths])
    r, g, b = np.median(all_wb, axis=0)
    return (float(r), float(g), float(b))


@lru_cache(maxsize=1024)
def _camera_color(path: str, mtime_ns: int) -> tuple[np.ndarray, tuple[float, float, float]]:
    from recon import decode

    found = decode.call(decode.raw_colour, path)
    # LibRaw: one row per camera channel (R, G, B, second G), columns X, Y, Z.
    matrix = np.array(found["matrix"], dtype=np.float64)
    r, g, b, _ = found["wb"]
    if abs(np.linalg.det(matrix)) < 1e-6:
        raise ValueError(f"LibRaw has no colour matrix for {Path(path).name}")
    matrix.setflags(write=False)
    return matrix, (r / g, 1.0, b / g)


def camera_color(path: Path) -> tuple[np.ndarray, tuple[float, float, float]]:
    """A RAW file's colour matrix, XYZ to camera, and its as-shot multipliers; read once."""
    return _camera_color(str(path), path.stat().st_mtime_ns)


def _planck(kelvin: float) -> np.ndarray:
    """The Planckian locus in CIE 1960 uv (Krystek's approximation)."""
    t = kelvin
    u = (0.860117757 + 1.54118254e-4 * t + 1.28641212e-7 * t * t) / (
        1 + 8.42420235e-4 * t + 7.08145163e-7 * t * t
    )
    v = (0.317398726 + 4.22806245e-5 * t + 4.20481691e-8 * t * t) / (
        1 - 2.89741816e-5 * t + 1.61456053e-7 * t * t
    )
    return np.array([u, v])


def _locus(kelvin: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """A point of the locus, its unit tangent towards higher Kelvin and its unit normal towards
    green."""
    step = kelvin * 1e-4
    along = _planck(kelvin + step) - _planck(kelvin - step)
    along /= np.linalg.norm(along)
    return _planck(kelvin), along, np.array([along[1], -along[0]])


def _uv_per_tint(cam_from_xyz: np.ndarray, kelvin: float, sign: float) -> float:
    """How far one unit of tint moves off the locus. It is Lightroom's scale, but for warm lights
    with much tint: there that scale leaves the colours that exist (a camera channel reaches zero),
    so the whole tint range is fitted into what is left."""
    point, _, normal = _locus(kelvin)
    # Camera channels times 2v / Y are affine in (u, v), so linear in the offset.
    at = cam_from_xyz @ np.array([3 * point[0], 2 * point[1], 4 - point[0] - 10 * point[1]])
    step = sign * normal
    moved = cam_from_xyz @ np.array([3 * step[0], 2 * step[1], -step[0] - 10 * step[1]])
    falling = moved < 0
    reach = np.min((1 - _CHANNEL_FLOOR) * at[falling] / -moved[falling], initial=np.inf)
    return float(min(1 / _TINT_PER_UV, max(reach, 1e-6) / TINT_RANGE[1]))


def kelvin_to_wb(
    cam_from_xyz: np.ndarray, kelvin: float, tint: float
) -> tuple[float, float, float]:
    """The multipliers (green 1) that make a light of this colour temperature neutral. The tint is
    Lightroom's: positive renders more magenta, because it places the light towards green, at right
    angles to the Planckian locus."""
    point, _, normal = _locus(kelvin)
    u, v = point + tint * _uv_per_tint(cam_from_xyz, kelvin, math.copysign(1.0, tint)) * normal
    x, y = 3 * u / (2 * u - 8 * v + 4), 2 * v / (2 * u - 8 * v + 4)
    camera = np.maximum(cam_from_xyz @ np.array([x / y, 1.0, (1 - x - y) / y]), 1e-6)
    return (float(camera[1] / camera[0]), 1.0, float(camera[1] / camera[2]))


def wb_to_kelvin(cam_from_xyz: np.ndarray, wb: tuple[float, float, float]) -> tuple[float, float]:
    """The colour temperature and tint of the light that `wb` makes neutral, held to the ranges a
    person can type (`KELVIN_RANGE`, `TINT_RANGE`)."""
    x, y, z = np.linalg.solve(cam_from_xyz, wb[1] / np.asarray(wb, dtype=np.float64))
    total = max(x + 15 * y + 3 * z, 1e-9)
    uv = np.array([4 * x / total, 6 * y / total])
    # Bisection in mired for the foot of the perpendicular from uv to the locus.
    low, high = 1e6 / 20000, 1e6 / 1500
    for _ in range(50):
        middle = (low + high) / 2
        point, along, _ = _locus(1e6 / middle)
        low, high = (low, middle) if (uv - point) @ along > 0 else (middle, high)
    kelvin = 1e6 / ((low + high) / 2)
    point, _, normal = _locus(kelvin)
    offset = float((uv - point) @ normal)
    tint = offset / _uv_per_tint(cam_from_xyz, kelvin, math.copysign(1.0, offset))
    return float(np.clip(kelvin, *KELVIN_RANGE)), float(np.clip(tint, *TINT_RANGE))


def representable(cam_from_xyz: np.ndarray, wb: tuple[float, float, float]) -> bool:
    """Whether a Kelvin and tint within their ranges say these multipliers; a strong underwater
    balance is beyond them."""
    back = kelvin_to_wb(cam_from_xyz, *wb_to_kelvin(cam_from_xyz, wb))
    return bool(np.allclose(back, np.asarray(wb) / wb[1], rtol=0.02))


def camera_linear(path: Path, half: bool = False) -> np.ndarray:
    """A RAW file in the camera's own channels: linear uint16, no white balance and no colour
    matrix, upright. What `neutral_wb` reads."""
    options = dict(
        user_wb=[1.0, 1.0, 1.0, 1.0],
        output_color="raw",
        no_auto_bright=True,
        output_bps=16,
        gamma=(1, 1),
        half_size=half,
        adjust_maximum_thr=0.0,
    )
    return _postprocess(path, options)


def neutral_wb(linear_rgb16: np.ndarray, x: int, y: int, radius: int) -> tuple[float, float, float]:
    """The multipliers (green 1) that make the patch around pixel (x, y) neutral. The array holds
    the camera's channels without a white balance (`camera_linear`): after the camera's matrix a
    balance cannot be divided out channel by channel."""
    patch = linear_rgb16[max(y - radius, 0) : y + radius + 1, max(x - radius, 0) : x + radius + 1]
    if (patch >= _CLIPPED * _WHITE).any(axis=-1).mean() > 0.05:
        raise ValueError("the patch is clipped: pick a grey that is not blown out")
    r, g, b = patch.reshape(-1, 3).mean(axis=0)
    if min(r, g, b) < _DARK * _WHITE:
        raise ValueError("the patch is too dark to read: pick a lighter grey")
    return (float(g / r), 1.0, float(g / b))


def exposure_for(medians: list[float], highlights: list[float]) -> float:
    """One EV for a group, from each photograph's median luminance and 99th percentile (linear
    light): towards middle grey, brightening only as far as the highlights stay short of
    clipping, within +-2 EV."""
    median, top = float(np.median(medians)), float(np.median(highlights))
    if top <= 0:
        return 0.0
    ev = math.log2(MIDDLE_GREY / max(median, 1e-6))
    if ev > 0:
        ev = min(ev, max(math.log2(_HIGHLIGHT / top), 0.0))
    return float(np.clip(ev, -_AUTO_REACH, _AUTO_REACH))


def linear(
    path: Path,
    wb: tuple[float, float, float] | None = None,
    half: bool = False,
    upright: bool = True,
    red: float = 0.0,
) -> np.ndarray:
    """The photograph in linear light, uint16 RGB with 65535 at the sensor's white, upright;
    `upright=False` keeps a JPEG's pixels as stored (a RAW file is always turned upright). `red`
    restores a RAW file's red with the white balance, ahead of the colour matrix."""
    if is_raw(path):
        if red:
            r, g, b = wb or as_shot_wb(path)
            wb = (r * (1 + red), g, b)
        # LibRaw would otherwise rescale a frame whose maximum is near white, each on its own.
        options = dict(
            no_auto_bright=True, output_bps=16, gamma=(1, 1), half_size=half,
            adjust_maximum_thr=0.0,
        )  # fmt: skip
        if wb is None:
            options["use_camera_wb"] = True
        else:
            options["user_wb"] = [float(v) for v in (wb[0], wb[1], wb[2], wb[1])]
        return _postprocess(path, options)
    from recon import decode, limits

    if path.suffix.lower() in limits.HEIF_SUFFIXES:
        return _SRGB_TO_LINEAR16[decode.call(decode.heif_rgb, path, upright)]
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


def _tones(v: np.ndarray, recipe: Recipe) -> np.ndarray:
    """Shadows, highlights, whites and blacks, in that order, on display values in 0..1. With
    s, h, w and b the recipe's numbers and bump(u) = 6.75 u (1 - u)^2, which peaks at 1 for u = 1/3:

        shadows      v + 0.07 s bump(min(2 v, 1))          0 and the upper half stay
        highlights   v + 0.07 h bump(min(2 (1 - v), 1))    1 and the lower half stay
        whites       v + 0.15 w v^4                        moves what white becomes
        blacks       v + 0.15 b (1 - v)^4                  moves what black becomes

    Each step rises with v for any number in -1..1, so their chain does too."""
    for value, mirrored in ((recipe.shadows, False), (recipe.highlights, True)):
        if value:
            u = np.minimum(2 * (1 - v if mirrored else v), 1.0)
            v = np.clip(v + _TONE_REACH * value * 6.75 * u * (1 - u) ** 2, 0.0, 1.0)
    if recipe.whites:
        v = np.clip(v + _POINT_REACH * recipe.whites * v**4, 0.0, 1.0)
    if recipe.blacks:
        v = np.clip(v + _POINT_REACH * recipe.blacks * (1 - v) ** 4, 0.0, 1.0)
    return v


def _curve(points: tuple[tuple[float, float], ...], v: np.ndarray) -> np.ndarray:
    """A tone curve through its points by monotone cubic interpolation (PCHIP), which never
    overshoots them; level before the first point and after the last."""
    if points == _IDENTITY:
        return v
    from scipy.interpolate import PchipInterpolator

    x, y = np.array(points).T
    return np.clip(PchipInterpolator(x, y)(np.clip(v, x[0], x[-1])), 0.0, 1.0)


def lookup(recipe: Recipe) -> np.ndarray:
    """Gains, the sRGB curve and the tone curves as one table per channel: linear uint16 in, sRGB
    uint8 out. Everything but HSL and saturation works on one channel at a time, so a table holds
    it."""
    levels = np.arange(65536, dtype=np.float64) / 65535.0
    table, gain = curves(recipe), gains(recipe)
    out = np.empty((3, 65536), dtype=np.uint8)
    for c in range(3):
        v = np.interp(_to_srgb(levels * gain[c]), _KNOTS, table[c])
        v = _tones(np.clip(v, 0.0, 1.0), recipe)
        v = _curve((recipe.curve_r, recipe.curve_g, recipe.curve_b)[c], _curve(recipe.curve, v))
        out[c] = (v * 255.0 + 0.5).astype(np.uint8)
    return out


def _band_weights() -> np.ndarray:
    """Each band's share of each of OpenCV's 180 hues (two degrees apart): between neighbouring
    centres the two cross over smoothly, and the shares of a hue add to 1."""
    out = np.zeros((8, 180), dtype=np.float32)
    hues = np.arange(180) * 2.0
    ends = (*BAND_CENTRES, 360)
    for i, (start, end) in enumerate(pairwise(ends)):
        inside = (hues >= start) & (hues < end)
        t = (hues[inside] - start) / (end - start)
        step = t * t * (3 - 2 * t)
        out[i, inside] = 1 - step
        out[(i + 1) % 8, inside] = step
    return out


_BAND_WEIGHTS = _band_weights()


def _apply_hsl(rgb: np.ndarray, hsl: HSL) -> np.ndarray:
    """HSL per colour band on 8-bit sRGB, through OpenCV's HLS; changes `rgb` and returns it. A
    pixel of a hue no band touches stays as it is, without the conversion's rounding."""
    import cv2

    shift, sat, lum = (
        np.array(v, dtype=np.float32) @ _BAND_WEIGHTS
        for v in (hsl.hue, hsl.saturation, hsl.luminance)
    )
    shift = np.round(shift * _HUE_REACH / 2).astype(np.int16)  # in OpenCV's hue units
    touched = (shift != 0) | (sat != 0) | (lum != 0)
    hue, light, chroma = cv2.split(cv2.cvtColor(rgb, cv2.COLOR_RGB2HLS))
    hue[hue >= 180] = 0  # OpenCV rounds the last hues before red up to 180
    mask = touched.astype(np.uint8)[hue]
    new_hue, new_light, new_chroma = hue, light, chroma
    if shift.any():
        new_hue = ((np.arange(180) + shift) % 180).astype(np.uint8)[hue]
    if sat.any():
        table = np.clip(np.arange(256) * (1 + sat[:, None]) + 0.5, 0, 255).astype(np.uint8)
        new_chroma = table[hue, chroma]
    if lum.any():
        level = np.arange(256, dtype=np.float32)
        spread = level * (255 - np.abs(2 * level[:, None] - 255)) / 255  # [light, saturation]
        ramp = np.minimum(spread / _FULL_CHROMA, 1.0)
        scaled = light * (1 + _LUM_REACH * lum[hue] * ramp[light, chroma])
        new_light = np.clip(scaled + 0.5, 0, 255).astype(np.uint8)
    made = cv2.cvtColor(cv2.merge((new_hue, new_light, new_chroma)), cv2.COLOR_HLS2RGB)
    return cv2.copyTo(made, mask, rgb)


def apply(lin: np.ndarray, recipe: Recipe, red_in_linear: bool = False) -> np.ndarray:
    """The rendition of a linear photograph (uint16, or float with 1.0 at white): uint8 sRGB.
    `red_in_linear` says `linear` has restored the red already."""
    if red_in_linear:
        recipe = replace(recipe, red=0.0)
    if lin.dtype != np.uint16:
        lin = (np.clip(lin, 0.0, 1.0) * 65535.0 + 0.5).astype(np.uint16)
    table = lookup(recipe)
    out = np.stack([table[c][lin[..., c]] for c in range(3)], axis=-1)
    if recipe.hsl != HSL():
        out = _apply_hsl(out, recipe.hsl)
    if recipe.saturation:
        v = out.astype(np.float32)
        luma = (v @ _LUMA.astype(np.float32))[..., None]
        out = np.clip(luma + (v - luma) * (1 + recipe.saturation) + 0.5, 0, 255).astype(np.uint8)
    return out


def render(path: Path, recipe: Recipe, half: bool = False, upright: bool = True) -> np.ndarray:
    """A photograph developed by a recipe, as uint8 sRGB."""
    red = {"red": recipe.red} if recipe.red and is_raw(path) else {}
    lin = linear(path, recipe.wb, half, upright, **red)
    return apply(lin, recipe, red_in_linear=bool(red))


def develop(path: Path, recipe: Recipe, long_side: int | None = None) -> Image.Image:
    """A photograph developed by a recipe, reduced to `long_side` when given. A RAW file reduced
    to half its size or less is demosaiced at half size, four times faster."""
    from recon import decode

    half = False
    if long_side and is_raw(path):
        sizes = decode.call(decode.raw_sizes, path)
        half = max(sizes["width"], sizes["height"]) >= 2 * long_side
    image = Image.fromarray(render(path, recipe, half))
    if long_side and max(image.size) > long_side:
        image.thumbnail((long_side, long_side), Image.LANCZOS)
    return image


def levels(path: Path, wb: tuple[float, float, float] | None = None) -> tuple[float, float]:
    """A photograph's median luminance and the 99th percentile of its brightest channel, in
    linear light, from a half-size read."""
    lin = linear(path, wb, half=True)[::4, ::4].astype(np.float32) / 65535.0
    return float(np.median(lin @ _LUMA.astype(np.float32))), float(np.percentile(lin.max(-1), 99))


def small_luminance(path: Path) -> float:
    """A photograph's median luminance (linear light) from the smallest read there is, to rank
    photographs by: a RAW file's embedded preview, a JPEG decoded at a fraction of its size."""
    from recon import decode, limits

    if is_raw(path):
        thumb = decode.call(decode.raw_thumbnail, path)
        if thumb is None:
            return levels(path)[0]
        source = io.BytesIO(thumb)
    else:
        source = path
    if not isinstance(source, io.BytesIO) and limits.is_heif(source):
        small = Image.fromarray(decode.call(decode.heif_rgb, source, False))
        small.thumbnail((400, 400))
    else:
        with Image.open(source, formats=limits.IN_PROCESS_FORMATS) as im:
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
    ev = exposure_for(*map(list, zip(*(levels(p, wb) for p in chosen), strict=True)))
    return replace(base, wb=wb, exposure=round(base.exposure + ev, 3))
