"""A develop preset from someone else's edit: a Lightroom or Camera Raw sidecar (.xmp), or a
developed photograph that carries its settings (an exported JPEG, TIFF or DNG keeps them in its
XMP unless the export stripped metadata) (owner, 2026-12-24).

What carries over: exposure, contrast, highlights, shadows, whites, blacks, saturation and
vibrance, dehaze, the tone curve (master and per channel), HSL per colour, colour grading
(shadows, midtones, highlights) and, approximately, white balance: Adobe stores Kelvin and tint
against its own camera profile, Recce's sliders are relative to the camera's own. What has no
control here yet is listed as skipped, never silently dropped: texture, clarity, sharpening, noise
reduction, the parametric curve, masks, local adjustments and lens corrections. The result is
close to the edit, not Adobe's rendering.
"""

from __future__ import annotations

import colorsys
import re
from pathlib import Path

from recon.develop import CURVE_POINTS, HSL, Recipe

_PACKET = re.compile(rb"<x:xmpmeta.*?</x:xmpmeta>", re.S)
# A profile ("Look") carries settings of its own, which are not the photograph's.
_PROFILE = re.compile(r"<crs:Look>.*?</crs:Look>", re.S)
_SEQUENCE = re.compile(r"<crs:(\w+)>\s*<rdf:Seq>(.*?)</rdf:Seq>", re.S)
_PAIR = re.compile(r"<rdf:li>\s*(\d+)\s*,\s*(\d+)\s*</rdf:li>")
_DAYLIGHT_K = 5500.0
_SKIPPED = {
    "Texture": "Texture", "Clarity2012": "Clarity", "Sharpness": "Sharpening",
    "LuminanceSmoothing": "Noise reduction", "ParametricShadows": "Parametric curve",
    "ParametricDarks": "Parametric curve", "ParametricLights": "Parametric curve",
    "ParametricHighlights": "Parametric curve",
}  # fmt: skip
_TONES = {"highlights": "Highlights2012", "shadows": "Shadows2012", "whites": "Whites2012",
          "blacks": "Blacks2012"}  # fmt: skip
_CURVES = {"curve": "ToneCurvePV2012", "curve_r": "ToneCurvePV2012Red",
           "curve_g": "ToneCurvePV2012Green", "curve_b": "ToneCurvePV2012Blue"}  # fmt: skip
_COLOURS = ("Red", "Orange", "Yellow", "Green", "Aqua", "Blue", "Purple", "Magenta")
# Range, then the hue and saturation fields, then their older split-toning names.
_GRADES = (
    (0, "ColorGradeShadowHue", "ColorGradeShadowSat",
     "SplitToningShadowHue", "SplitToningShadowSaturation"),
    (1, "ColorGradeMidtoneHue", "ColorGradeMidtoneSat", None, None),
    (2, "ColorGradeHighlightHue", "ColorGradeHighlightSat",
     "SplitToningHighlightHue", "SplitToningHighlightSaturation"),
)  # fmt: skip
_HSL = {"hue": "HueAdjustment", "saturation": "SaturationAdjustment",
        "luminance": "LuminanceAdjustment"}  # fmt: skip
_LOCAL = ("MaskGroupBasedCorrections", "GradientBasedCorrections", "PaintBasedCorrections",
          "CircularGradientBasedCorrections")  # fmt: skip


class NoSettingsError(ValueError):
    """The file carries no develop settings."""


def settings(data: bytes) -> dict[str, str]:
    """The Camera Raw settings (crs:*) in a file's XMP, as written; a sequence of points (a tone
    curve) as "x,y;x,y", any other sequence as an empty string."""
    match = _PACKET.search(data)
    if match is None:
        raise NoSettingsError("the file carries no XMP: an export can strip it")
    xmp = _PROFILE.sub("", match.group(0).decode("utf-8", errors="replace"))
    found = dict(re.findall(r'crs:(\w+)="([^"]*)"', xmp))
    found |= dict(re.findall(r"<crs:(\w+)>([^<]+)</crs:\1>", xmp))
    for name, items in _SEQUENCE.findall(xmp):
        found[name] = ";".join(f"{x},{y}" for x, y in _PAIR.findall(items))
    if not found:
        raise NoSettingsError("the XMP holds no develop settings (no Camera Raw fields)")
    return found


def _num(found: dict[str, str], key: str) -> float:
    try:
        return float(found.get(key, "0").replace("+", ""))
    except ValueError:
        return 0.0


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


def _grade(found: dict[str, str]) -> tuple[float, ...]:
    out = [0.0] * 9
    for rng, hue_key, sat_key, old_hue, old_sat in _GRADES:
        sat = _num(found, sat_key) or (_num(found, old_sat) if old_sat else 0.0)
        if not sat:
            continue
        hue = _num(found, hue_key) if hue_key in found else _num(found, old_hue or hue_key)
        r, g, b = colorsys.hsv_to_rgb((hue % 360) / 360, 1.0, 1.0)
        mean = (r + g + b) / 3
        for c, v in enumerate((r, g, b)):
            out[rng * 3 + c] = round(_clamp((v - mean) * 1.5 * sat / 100, -1, 1), 3)
    return tuple(out)


def _points(written: str) -> tuple[tuple[float, float], ...] | None:
    """A Lightroom curve (points in 0..255) as a recipe's, thinned to what it holds with the ends
    kept; None when it changes nothing."""
    by_x: dict[int, int] = {}
    for pair in filter(None, written.split(";")):
        x, y = (min(int(v), 255) for v in pair.split(","))
        by_x[x] = y
    points = sorted(by_x.items())
    if len(points) < 2:
        return None
    if all(x == y for x, y in points) and points[0][0] == 0 and points[-1][0] == 255:
        return None
    most = CURVE_POINTS[1]
    if len(points) > most:
        points = [points[round(i * (len(points) - 1) / (most - 1))] for i in range(most)]
    return tuple((round(x / 255, 4), round(y / 255, 4)) for x, y in points)


def _skipped(found: dict[str, str]) -> list[str]:
    """Settings in use that have no control here yet."""
    out = {label for key, label in _SKIPPED.items() if _num(found, key)}
    named = found.get("ToneCurveName2012", "Linear") not in ("Linear", "")
    if named and not found.get(_CURVES["curve"]):  # a curve's name without its points
        out.add("Tone curve")
    if any(k.startswith(_LOCAL) for k in found):
        out.add("Masks and local adjustments")
    if found.get("LensProfileEnable") == "1":
        out.add("Lens profile")
    return sorted(out)


def recipe_from(data: bytes) -> tuple[Recipe, dict]:
    """The preset a file's settings give, and a report: what was read, what was approximated and
    what was skipped."""
    found = settings(data)
    read, approx = [], []
    basics = {"Exposure2012": "Exposure", "Contrast2012": "Contrast",
              **{key: name.title() for name, key in _TONES.items()},
              "Saturation": "Saturation", "Vibrance": "Vibrance", "Dehaze": "Dehaze"}  # fmt: skip
    for key, label in basics.items():
        if _num(found, key):
            read.append(label)
    temperature = tint = 0.0
    if "IncrementalTemperature" in found or "IncrementalTint" in found:  # a JPEG or TIFF edit
        temperature = _clamp(_num(found, "IncrementalTemperature") / 100, -1, 1)
        tint = _clamp(_num(found, "IncrementalTint") / 100, -1, 1)
        if temperature or tint:
            read.append("White balance")
    elif found.get("WhiteBalance", "As Shot") != "As Shot" and "Temperature" in found:
        temperature = _clamp((_num(found, "Temperature") - _DAYLIGHT_K) / 4500, -1, 1)
        tint = _clamp(_num(found, "Tint") / 150, -1, 1)
        approx.append("White balance (Adobe's Kelvin, read against daylight)")
    grade = _grade(found)
    if any(grade):
        read.append("Colour grading")
    bent = {
        name: points
        for name, key in _CURVES.items()
        if (points := _points(found.get(key, ""))) is not None
    }
    if bent:
        read.append("Tone curve")
    hsl = HSL(**{
        kind: tuple(
            round(_clamp(_num(found, key + colour) / 100, -1, 1), 3) for colour in _COLOURS
        )
        for kind, key in _HSL.items()
    })  # fmt: skip
    if hsl != HSL():
        read.append("HSL per colour")
    skipped = _skipped(found)
    recipe = Recipe(
        exposure=round(_clamp(_num(found, "Exposure2012"), -3, 3), 3),
        temperature=round(temperature, 3),
        tint=round(tint, 3),
        contrast=round(_clamp(_num(found, "Contrast2012") / 100, -1, 1), 3),
        saturation=round(
            _clamp(_num(found, "Saturation") / 100 + 0.5 * _num(found, "Vibrance") / 100, -1, 1), 3
        ),
        dehaze=round(_clamp(_num(found, "Dehaze") / 100, 0, 1), 3),
        grade=grade,
        hsl=hsl,
        **bent,
        **{name: round(_clamp(_num(found, k) / 100, -1, 1), 3) for name, k in _TONES.items()},
    )
    return recipe, {"read": read, "approximate": approx, "skipped": skipped}


def name_for(filename: str) -> str:
    stem = Path(filename).stem.replace("_", " ").strip()
    return (stem or "Imported look")[:60]
