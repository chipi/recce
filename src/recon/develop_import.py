"""A develop preset from someone else's edit: a Lightroom or Camera Raw sidecar (.xmp), or a
developed photograph that carries its settings (an exported JPEG, TIFF or DNG keeps them in its
XMP unless the export stripped metadata) (owner, 2026-12-24).

What carries over: exposure, contrast, saturation and vibrance, dehaze, colour grading (shadows,
midtones, highlights) and, approximately, white balance: Adobe stores Kelvin and tint against its
own camera profile, Recce's are relative to the camera's own. What has no control here yet is
listed as skipped, never silently dropped: the tone curve, HSL per colour, highlights, shadows,
whites, blacks, texture, clarity, masks and lens corrections. The result is close to the edit,
not Adobe's rendering.
"""

from __future__ import annotations

import colorsys
import re
from pathlib import Path

from recon.develop import Recipe

_PACKET = re.compile(rb"<x:xmpmeta.*?</x:xmpmeta>", re.S)
_DAYLIGHT_K = 5500.0
_SKIPPED = {
    "Highlights2012": "Highlights", "Shadows2012": "Shadows", "Whites2012": "Whites",
    "Blacks2012": "Blacks", "Texture": "Texture", "Clarity2012": "Clarity",
    "Sharpness": None, "LuminanceSmoothing": "Noise reduction",
}  # fmt: skip
# Range, then the hue and saturation fields, then their older split-toning names.
_GRADES = (
    (0, "ColorGradeShadowHue", "ColorGradeShadowSat",
     "SplitToningShadowHue", "SplitToningShadowSaturation"),
    (1, "ColorGradeMidtoneHue", "ColorGradeMidtoneSat", None, None),
    (2, "ColorGradeHighlightHue", "ColorGradeHighlightSat",
     "SplitToningHighlightHue", "SplitToningHighlightSaturation"),
)  # fmt: skip
_HSL = ("HueAdjustment", "SaturationAdjustment", "LuminanceAdjustment")
_LOCAL = ("MaskGroupBasedCorrections", "GradientBasedCorrections", "PaintBasedCorrections",
          "CircularGradientBasedCorrections")  # fmt: skip


class NoSettingsError(ValueError):
    """The file carries no develop settings."""


def settings(data: bytes) -> dict[str, str]:
    """The Camera Raw settings (crs:*) in a file's XMP, as written."""
    match = _PACKET.search(data)
    if match is None:
        raise NoSettingsError("the file carries no XMP: an export can strip it")
    xmp = match.group(0).decode("utf-8", errors="replace")
    found = dict(re.findall(r'crs:(\w+)="([^"]*)"', xmp))
    found |= dict(re.findall(r"<crs:(\w+)>([^<]+)</crs:\1>", xmp))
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


def _skipped(found: dict[str, str]) -> list[str]:
    """Settings in use that have no control here yet."""
    out = {label for key, label in _SKIPPED.items() if label and _num(found, key)}
    if any(k.startswith(_HSL) and _num(found, k) for k in found):
        out.add("HSL per colour")
    if found.get("ToneCurveName2012", "Linear") not in ("Linear", "") or "ToneCurvePV2012" in found:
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
    basics = {"Exposure2012": "Exposure", "Contrast2012": "Contrast", "Saturation": "Saturation",
              "Vibrance": "Vibrance", "Dehaze": "Dehaze"}  # fmt: skip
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
    )
    return recipe, {"read": read, "approximate": approx, "skipped": skipped}


def name_for(filename: str) -> str:
    stem = Path(filename).stem.replace("_", " ").strip()
    return (stem or "Imported look")[:60]
