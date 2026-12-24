"""A develop preset from someone else's edit: a Lightroom or Camera Raw sidecar (.xmp), or a
developed photograph that carries its settings (an exported JPEG, TIFF or DNG keeps them in its
XMP unless the export stripped metadata) (owner, 2026-12-24).

What carries over: exposure, contrast, highlights, shadows, whites, blacks, saturation and
vibrance, dehaze, the tone curve (master and per channel), HSL per colour, colour grading
(shadows, midtones, highlights) and white balance. A RAW edit states an absolute Kelvin and tint:
the preset keeps them (`Recipe.light`), and each camera's matrix turns them into multipliers where
the preset is applied; Adobe reads them against its own profile, so this is approximate. What has
no control here is listed as skipped, and what is carried differently as approximate: nothing is
dropped silently. The result is close to the edit, not Adobe's rendering.
"""

from __future__ import annotations

import colorsys
import math
import re
from collections.abc import Iterator
from pathlib import Path

from recon import limits
from recon.develop import CURVE_POINTS, HSL, KELVIN_RANGE, TINT_RANGE, Recipe

# Opening tags only: what closes them is looked for once with `find`, so that a file of
# thousands that never close costs one pass and not one each.
_SEQUENCE = re.compile(r"<crs:(\w+)>\s*<rdf:Seq>")
_PAIR = re.compile(r"<rdf:li>\s*(\d{1,6})\s*,\s*(\d{1,6})\s*</rdf:li>")
_SKIPPED = {
    "Texture": "Texture", "Clarity2012": "Clarity", "Sharpness": "Sharpening",
    "LuminanceSmoothing": "Noise reduction", "ColorNoiseReduction": "Noise reduction",
    "ParametricShadows": "Parametric curve", "ParametricDarks": "Parametric curve",
    "ParametricLights": "Parametric curve", "ParametricHighlights": "Parametric curve",
    "ColorGradeGlobalSat": "Global colour grade", "ColorGradeGlobalLum": "Colour grade luminance",
    "ColorGradeShadowLum": "Colour grade luminance",
    "ColorGradeMidtoneLum": "Colour grade luminance",
    "ColorGradeHighlightLum": "Colour grade luminance",
    "SplitToningBalance": "Colour grade balance", "PostCropVignetteAmount": "Vignette",
    "VignetteAmount": "Vignette", "GrainAmount": "Grain", "ShadowTint": "Camera calibration",
    "RedHue": "Camera calibration", "RedSaturation": "Camera calibration",
    "GreenHue": "Camera calibration", "GreenSaturation": "Camera calibration",
    "BlueHue": "Camera calibration", "BlueSaturation": "Camera calibration",
    "DefringePurpleAmount": "Defringe", "DefringeGreenAmount": "Defringe",
    "LensManualDistortionAmount": "Manual lens correction",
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


def _packet(data: bytes) -> bytes:
    """The first XMP packet in a file."""
    end_tag = b"</x:xmpmeta>"
    start = data.find(b"<x:xmpmeta")
    end = data.find(end_tag, start) if start >= 0 else -1
    if end < 0:
        raise NoSettingsError("the file carries no XMP: an export can strip it")
    if end - start > limits.SIDECAR_BYTES:
        raise NoSettingsError("the file's XMP is larger than a preset may be")
    return data[start : end + len(end_tag)]


def _without_profile(xmp: str) -> str:
    """A profile ("Look") carries settings of its own, which are not the photograph's."""
    kept, at = [], 0
    while (start := xmp.find("<crs:Look>", at)) >= 0:
        end = xmp.find("</crs:Look>", start)
        if end < 0:
            break
        kept.append(xmp[at:start])
        at = end + len("</crs:Look>")
    return "".join([*kept, xmp[at:]])


def _sequences(xmp: str) -> Iterator[tuple[str, str]]:
    at = 0
    while match := _SEQUENCE.search(xmp, at):
        end = xmp.find("</rdf:Seq>", match.end())
        if end < 0:
            return
        yield match.group(1), xmp[match.end() : end]
        at = end + len("</rdf:Seq>")


def settings(data: bytes) -> dict[str, str]:
    """The Camera Raw settings (crs:*) in a file's XMP, as written; a sequence of points (a tone
    curve) as "x,y;x,y", any other sequence as an empty string."""
    xmp = _without_profile(_packet(data).decode("utf-8", errors="replace"))
    found = dict(re.findall(r'crs:(\w+)="([^"]*)"', xmp))
    found |= dict(re.findall(r"<crs:(\w+)>([^<]+)</crs:\1>", xmp))
    for name, items in _sequences(xmp):
        found[name] = ";".join(f"{x},{y}" for x, y in _PAIR.findall(items))
    if not found:
        raise NoSettingsError("the XMP holds no develop settings (no Camera Raw fields)")
    return found


def _num(found: dict[str, str], key: str) -> float:
    try:
        value = float(found.get(key, "0").replace("+", ""))
    except ValueError:
        return 0.0
    return value if math.isfinite(value) else 0.0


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
    if found.get("ConvertToGrayscale") == "True":
        out.add("Black and white conversion")
    if found.get("HasCrop") == "True":
        out.add("Crop")
    named = found.get("ToneCurveName2012", "Linear") not in ("Linear", "")
    if named and not found.get(_CURVES["curve"]):  # a curve's name without its points
        out.add("Tone curve")
    if any(k.startswith(_LOCAL) for k in found):
        out.add("Masks and local adjustments")
    if found.get("LensProfileEnable") == "1":
        out.add("Lens profile")
    if (dehaze := _num(found, "Dehaze")) < 0:
        out.add(f"Dehaze {dehaze:g} (only removing haze is possible)")
    return sorted(out)


def _light(found: dict[str, str], approx: list[str]) -> tuple[float, float] | None:
    """An edit's absolute white balance, or None for "As Shot"."""
    if found.get("WhiteBalance", "As Shot") == "As Shot" or "Temperature" not in found:
        return None
    written = _num(found, "Temperature"), _num(found, "Tint")
    held = _clamp(written[0], *KELVIN_RANGE), _clamp(written[1], *TINT_RANGE)
    note = "Adobe's Kelvin, read through the camera's own matrix; RAW only"
    for name, was, now in zip(("Temperature", "Tint"), written, held, strict=True):
        if was != now:
            note += f"; {name} {was:g} held to {now:g}"
    approx.append(f"White balance ({note})")
    return held


def _basics_notes(found: dict[str, str], approx: list[str]) -> None:
    if exposure := _num(found, "Exposure2012"):
        held = _clamp(exposure, -3, 3)
        note = "" if held == exposure else f"{exposure:+g} EV held to {held:+g} EV; "
        approx.append(f"Exposure ({note}Adobe's exposure baseline differs)")
    if _num(found, "Vibrance"):
        approx.append("Vibrance (as half as much saturation)")


def recipe_from(data: bytes) -> tuple[Recipe, dict]:
    """The preset a file's settings give, and a report: what was read, what was approximated and
    what was skipped."""
    found = settings(data)
    read, approx = [], []
    basics = {"Exposure2012": "Exposure", "Contrast2012": "Contrast",
              **{key: name.title() for name, key in _TONES.items()},
              "Saturation": "Saturation", "Vibrance": "Vibrance", "Dehaze": "Dehaze"}  # fmt: skip
    for key, label in basics.items():
        value = _num(found, key)
        if value and not (key == "Dehaze" and value < 0):
            read.append(label)
    temperature = tint = 0.0
    light = None
    if "IncrementalTemperature" in found or "IncrementalTint" in found:  # a JPEG or TIFF edit
        temperature = _clamp(_num(found, "IncrementalTemperature") / 100, -1, 1)
        tint = _clamp(_num(found, "IncrementalTint") / 100, -1, 1)
        if temperature or tint:
            read.append("White balance")
    elif (light := _light(found, approx)) is not None:
        read.append("White balance")
    _basics_notes(found, approx)
    grade = _grade(found)
    if any(grade):
        read.append("Colour grading")
        approx.append("Colour grading (as a tint of each tonal range)")
    bent = {
        name: points
        for name, key in _CURVES.items()
        if (points := _points(found.get(key, ""))) is not None
    }
    if bent:
        read.append("Tone curve")
        if any(len(found[_CURVES[name]].split(";")) > CURVE_POINTS[1] for name in bent):
            approx.append(f"Tone curve (thinned to {CURVE_POINTS[1]} points)")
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
        light=light,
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
