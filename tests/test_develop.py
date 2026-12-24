"""Developing photographs: recipes, renditions, one treatment for a light group."""

from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from recon import develop
from recon.develop import Recipe

NEF = Path.home() / ".cache/recce/datasets/eth3d-raw/pipes/images/dslr_images"


def grey(level: float) -> np.ndarray:
    return np.full((4, 4, 3), level, dtype=np.float32)


def test_a_neutral_recipe_is_the_srgb_curve_and_nothing_else():
    out = develop.apply(grey(0.18), Recipe())
    assert out.dtype == np.uint8 and set(out.ravel()) == {118}  # 18% grey in sRGB


def test_exposure_is_in_stops_and_gains_are_per_channel():
    one_stop = develop.apply(grey(0.09), Recipe(exposure=1.0))
    assert np.array_equal(one_stop, develop.apply(grey(0.18), Recipe()))
    red = develop.apply(grey(0.18), Recipe(red=1.0))[0, 0]
    assert red[0] > red[1] == red[2] == 118
    warm = develop.apply(grey(0.18), Recipe(temperature=0.5))[0, 0]
    assert warm[0] > warm[1] > warm[2]


def test_the_grade_moves_one_tonal_range_of_one_channel():
    shadows_red = Recipe(grade=(1.0, 0, 0, 0, 0, 0, 0, 0, 0))
    dark = develop.apply(grey(0.01), shadows_red)[0, 0].astype(int)
    bright = develop.apply(grey(0.9), shadows_red)[0, 0].astype(int)
    assert dark[0] - dark[1] > 15 and dark[1] == dark[2]
    assert abs(bright[0] - bright[1]) <= 1


def test_saturation_keeps_grey_and_spreads_colour():
    lin = np.array([[[0.3, 0.2, 0.1]]], dtype=np.float32)
    plain = develop.apply(lin, Recipe())[0, 0].astype(int)
    more = develop.apply(lin, Recipe(saturation=0.5))[0, 0].astype(int)
    assert more[0] - more[2] > plain[0] - plain[2]
    assert set(develop.apply(grey(0.18), Recipe(saturation=1.0)).ravel()) == {118}


def test_a_recipe_round_trips_and_names_its_rendition():
    recipe = replace(develop.PRESETS["underwater-blue"], wb=(1.9, 1.0, 1.5))
    again = Recipe.from_dict(recipe.to_dict())
    assert again == recipe and again.key() == recipe.key() != Recipe().key()
    with pytest.raises(ValueError):
        Recipe.from_dict({"grade": [0, 0]})


def test_one_exposure_for_a_group_brings_its_median_to_middle_grey():
    assert develop.exposure_for([0.09, 0.09, 0.5]) == pytest.approx(1.0)
    assert develop.exposure_for([0.0]) == 0.0


def test_a_jpeg_takes_the_same_recipe_in_reduced_form(tmp_path):
    path = tmp_path / "frame.jpg"
    Image.new("RGB", (400, 200), (118, 118, 118)).save(path, quality=95)
    same = develop.develop(path, Recipe())
    assert same.size == (400, 200) and abs(same.getpixel((5, 5))[0] - 118) <= 1
    small = develop.develop(path, Recipe(exposure=1.0), long_side=100)
    assert small.size == (100, 50) and small.getpixel((5, 5))[0] > 150
    got = develop.group_recipe([path], develop.PRESETS["daylight"])
    assert got.wb is None and abs(got.exposure) < 0.05 and got.contrast == 0.1


@pytest.mark.skipif(not NEF.is_dir(), reason="the ETH3D RAW set is not in the data cache")
def test_raw_files_of_a_group_share_one_white_balance_and_exposure():
    paths = sorted(NEF.glob("*.NEF"))[:3]
    recipe = develop.group_recipe(paths)
    assert recipe.wb is not None and recipe.wb[1] == 1.0 and 1.2 < recipe.wb[0] < 3.0
    image = develop.develop(paths[0], recipe, long_side=1600)
    assert max(image.size) == 1600
    level = np.asarray(image.convert("L"), dtype=float).mean()
    assert 60 < level < 180  # a usable exposure, neither black nor blown


def test_linear_can_keep_the_files_own_orientation(tmp_path):
    exif = Image.Exif()
    exif[0x0112] = 6
    Image.new("RGB", (60, 40)).save(tmp_path / "p.jpg", exif=exif)
    assert develop.linear(tmp_path / "p.jpg").shape == (60, 40, 3)
    assert develop.linear(tmp_path / "p.jpg", upright=False).shape == (40, 60, 3)


def test_a_small_read_orders_photographs_by_brightness(tmp_path):
    for name, v in (("dark.jpg", 40), ("light.jpg", 200)):
        Image.new("RGB", (800, 600), (v, v, v)).save(tmp_path / name)
    dark = develop.small_luminance(tmp_path / "dark.jpg")
    assert 0 < dark < develop.small_luminance(tmp_path / "light.jpg") <= 1
