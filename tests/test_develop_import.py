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
    assert recipe.temperature == 0.5 and recipe.tint == 0.2 and recipe.wb is None
    # Magenta in the shadows: red and blue up, green down; yellow in the highlights: blue down.
    s_r, s_g, s_b = recipe.grade[0:3]
    assert s_r > 0 and s_b > 0 and s_g < 0
    assert recipe.grade[8] < 0 and recipe.grade[3:6] == (0.0, 0.0, 0.0)
    assert {"Exposure", "Contrast", "Dehaze", "Colour grading"} <= set(report["read"])
    assert report["approximate"] and report["approximate"][0].startswith("White balance")
    assert report["skipped"] == ["Clarity", "HSL per colour", "Highlights", "Lens profile"]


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
