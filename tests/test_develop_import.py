"""A develop preset from a Lightroom sidecar or a developed photograph's XMP."""

import io

import pytest
from PIL import Image

from recon import develop_import as di

SIDECAR = b"""<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
<rdf:Description xmlns:crs="http://ns.adobe.com/camera-raw-settings/1.0/"
 crs:WhiteBalance="Custom" crs:Temperature="7750" crs:Tint="+30"
 crs:Exposure2012="+0.35" crs:Contrast2012="+40" crs:Highlights2012="-60" crs:Shadows2012="0"
 crs:Saturation="+10" crs:Vibrance="+20" crs:Dehaze="+25" crs:Clarity2012="+15"
 crs:ColorGradeShadowHue="300" crs:ColorGradeShadowSat="40"
 crs:SplitToningHighlightHue="60" crs:SplitToningHighlightSaturation="20"
 crs:HueAdjustmentBlue="-12" crs:LensProfileEnable="1" crs:ToneCurveName2012="Linear"/>
</rdf:RDF></x:xmpmeta>"""


def test_a_sidecar_becomes_a_preset_and_says_what_it_skipped():
    recipe, report = di.recipe_from(SIDECAR)
    assert recipe.exposure == 0.35 and recipe.contrast == 0.4 and recipe.dehaze == 0.25
    assert recipe.saturation == 0.2  # saturation 10 and half of vibrance 20
    assert recipe.light == (7750.0, 30.0) and recipe.wb is None
    # Magenta in the shadows: red and blue up, green down; yellow in the highlights: blue down.
    s_r, s_g, s_b = recipe.grade[0:3]
    assert s_r > 0 and s_b > 0 and s_g < 0
    assert recipe.grade[8] < 0 and recipe.grade[3:6] == (0.0, 0.0, 0.0)
    assert {"Exposure", "Contrast", "Dehaze", "Colour grading"} <= set(report["read"])
    assert report["approximate"] and report["approximate"][0].startswith("White balance")
    assert report["skipped"] == ["Clarity", "Lens profile"]
    assert recipe.highlights == -0.6 and recipe.shadows == 0.0
    assert recipe.hsl.hue == (0.0,) * 5 + (-0.12, 0.0, 0.0)
    assert {"Highlights", "HSL per colour"} <= set(report["read"])


def test_a_developed_jpeg_carries_its_settings_and_a_plain_one_is_refused():
    buf = io.BytesIO()
    Image.new("RGB", (8, 8)).save(buf, format="JPEG")
    plain = buf.getvalue()
    jpeg = plain[:2] + b"\xff\xe1" + (len(SIDECAR) + 31).to_bytes(2, "big") + (
        b"http://ns.adobe.com/xap/1.0/\x00" + SIDECAR) + plain[2:]  # fmt: skip
    assert di.recipe_from(jpeg)[0].contrast == 0.4
    with pytest.raises(di.NoSettingsError):
        di.recipe_from(plain)
    with pytest.raises(di.NoSettingsError):
        di.recipe_from(b"<x:xmpmeta><rdf:RDF/></x:xmpmeta>")


def test_an_edit_of_a_jpeg_uses_its_relative_white_balance():
    xmp = (b'<x:xmpmeta><rdf:Description crs:IncrementalTemperature="+25" crs:IncrementalTint="-10"'
           b' crs:Exposure2012="0"/></x:xmpmeta>')  # fmt: skip
    recipe, report = di.recipe_from(xmp)
    assert recipe.temperature == 0.25 and recipe.tint == -0.1 and not report["approximate"]
    assert di.name_for("Reef_warm.xmp") == "Reef warm"


def seq(name: str, points) -> bytes:
    items = "".join(f"<rdf:li>{x}, {y}</rdf:li>\n    " for x, y in points)
    return f"<crs:{name}>\n   <rdf:Seq>\n    {items}</rdf:Seq>\n  </crs:{name}>".encode()


def packet(attributes: bytes, *elements: bytes) -> bytes:
    body = b"".join(elements)
    return (
        b"<x:xmpmeta><rdf:Description "
        + attributes
        + b">"
        + body
        + b"</rdf:Description></x:xmpmeta>"
    )


def test_tone_curves_are_read_from_their_sequences():
    master = [(0, 0), (64, 48), (192, 210), (255, 255)]
    xmp = packet(
        b'crs:ToneCurveName2012="Custom"',
        seq("ToneCurvePV2012", master),
        seq("ToneCurvePV2012Red", [(0, 20), (255, 235)]),
        seq("ToneCurvePV2012Green", [(0, 0), (255, 255)]),
        seq("ToneCurvePV2012Blue", [(i * 8, i * 8) for i in range(31)] + [(255, 240)]),
    )
    recipe, report = di.recipe_from(xmp)
    assert recipe.curve == tuple((round(x / 255, 4), round(y / 255, 4)) for x, y in master)
    assert recipe.curve_r == ((0.0, round(20 / 255, 4)), (1.0, round(235 / 255, 4)))
    assert recipe.curve_g == ((0.0, 0.0), (1.0, 1.0))
    assert len(recipe.curve_b) == 16 and recipe.curve_b[0] == (0.0, 0.0)
    assert recipe.curve_b[-1] == (1.0, round(240 / 255, 4))
    assert report["read"] == ["Tone curve"] and report["skipped"] == []


def test_a_profiles_own_curve_does_not_replace_the_photographs():
    mine = seq("ToneCurvePV2012", [(0, 0), (128, 150), (255, 255)])
    theirs = seq("ToneCurvePV2012", [(0, 0), (22, 16), (255, 255)])
    look = b"<crs:Look><rdf:Description><crs:Parameters><rdf:Description>"
    look += theirs + b"</rdf:Description></crs:Parameters></rdf:Description></crs:Look>"
    recipe, _ = di.recipe_from(packet(b'crs:Exposure2012="0"', mine, look))
    assert recipe.curve[1] == (round(128 / 255, 4), round(150 / 255, 4))


def test_tone_by_range_and_hsl_per_colour_are_read():
    attributes = b'crs:Highlights2012="+10" crs:Shadows2012="+35" crs:Whites2012="-20"'
    attributes += b' crs:Blacks2012="+5"'
    colours = ("Red", "Orange", "Yellow", "Green", "Aqua", "Blue", "Purple", "Magenta")
    for i, colour in enumerate(colours, 1):
        attributes += f' crs:HueAdjustment{colour}="+{i}"'.encode()
        attributes += f' crs:SaturationAdjustment{colour}="-{i * 10}"'.encode()
        attributes += f' crs:LuminanceAdjustment{colour}="{i * 5}"'.encode()
    recipe, report = di.recipe_from(packet(attributes))
    assert (recipe.highlights, recipe.shadows, recipe.whites, recipe.blacks) == (
        0.1, 0.35, -0.2, 0.05,
    )  # fmt: skip
    assert recipe.hsl.hue == tuple(i / 100 for i in range(1, 9))
    assert recipe.hsl.saturation == tuple(-i / 10 for i in range(1, 9))
    assert recipe.hsl.luminance == tuple(i / 20 for i in range(1, 9))
    assert report["read"] == ["Highlights", "Shadows", "Whites", "Blacks", "HSL per colour"]


def test_what_still_has_no_control_is_listed():
    attributes = b'crs:Texture="+10" crs:Sharpness="40" crs:LuminanceSmoothing="20"'
    attributes += b' crs:ParametricShadows="+15" crs:ToneCurveName2012="Strong Contrast"'
    _, report = di.recipe_from(packet(attributes))
    assert report["read"] == []
    assert report["skipped"] == [
        "Noise reduction", "Parametric curve", "Sharpening", "Texture", "Tone curve",
    ]  # fmt: skip


def test_masks_written_as_a_sequence_are_listed():
    masks = b"<crs:MaskGroupBasedCorrections><rdf:Seq><rdf:li/></rdf:Seq>"
    masks += b"</crs:MaskGroupBasedCorrections>"
    _, report = di.recipe_from(packet(b'crs:Exposure2012="+1"', masks))
    assert report["skipped"] == ["Masks and local adjustments"]


def test_an_absolute_white_balance_stays_absolute():
    """A tungsten edit at 3200 K must not become a cooling of the camera's own balance."""
    xmp = packet(b'crs:WhiteBalance="Custom" crs:Temperature="3200" crs:Tint="+5"')
    recipe, report = di.recipe_from(xmp)
    assert recipe.temperature == 0.0 and recipe.tint == 0.0 and recipe.wb is None
    assert recipe.to_dict()["light"] == (3200.0, 5.0)
    assert any(a.startswith("White balance") for a in report["approximate"])
    as_shot, _ = di.recipe_from(packet(b'crs:WhiteBalance="As Shot" crs:Temperature="3200"'))
    assert as_shot.to_dict()["light"] is None and as_shot.temperature == 0.0
    far, report = di.recipe_from(
        packet(b'crs:WhiteBalance="Custom" crs:Temperature="50000" crs:Tint="0"')
    )
    assert far.to_dict()["light"] == (15000.0, 0.0)
    assert any("50000" in a and "15000" in a for a in report["approximate"])


def test_what_is_dropped_or_approximated_is_reported():
    attributes = (
        b'crs:Dehaze="-30" crs:Exposure2012="+4.50" crs:ColorGradeGlobalHue="200"'
        b' crs:ColorGradeGlobalSat="30" crs:ColorGradeShadowLum="-10"'
        b' crs:ConvertToGrayscale="True" crs:PostCropVignetteAmount="-20" crs:GrainAmount="25"'
        b' crs:RedHue="+10"'
    )
    recipe, report = di.recipe_from(packet(attributes))
    assert recipe.dehaze == 0.0 and recipe.exposure == 3.0
    assert "Dehaze" not in report["read"]
    assert any(s.startswith("Dehaze") and "-30" in s for s in report["skipped"])
    for label in (
        "Global colour grade", "Colour grade luminance", "Black and white conversion",
        "Vignette", "Grain", "Camera calibration",
    ):  # fmt: skip
        assert label in report["skipped"], label
    said = " ".join(report["approximate"])
    assert "4.5" in said and "+3" in said and "baseline" in said
