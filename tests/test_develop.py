"""Developing photographs: recipes, renditions, one treatment for a light group."""

import colorsys
import json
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


def test_a_stored_entry_migrates_to_a_neutral_matching():
    creative = Recipe(wb=(2.0, 1.0, 1.5), exposure=0.5, contrast=0.2).to_dict() | {"recipe": 2}
    entry = {"preset": "neutral", "level": {}, "matching": creative, "look": None}
    moved = develop.migrate_entry(entry)
    assert Recipe.from_dict(moved["matching"]) == Recipe(wb=(2.0, 1.0, 1.5), exposure=0.5)
    assert moved["look"]["contrast"] == 0.2 and moved["matching"]["recipe"] == 3
    assert develop.migrate_entry(moved) is moved
    own = Recipe(saturation=0.1).to_dict()
    assert develop.migrate_entry(entry | {"look": own})["look"] == own
    plain = Recipe(exposure=0.2).to_dict() | {"recipe": 2}
    assert develop.migrate_entry(entry | {"matching": plain})["look"] is None
    # Without sensor data a person's shift is their white balance; a preset's is its look.
    shifted = Recipe(temperature=0.3).to_dict() | {"recipe": 2}
    assert develop.migrate_entry(entry | {"matching": shifted})["matching"]["temperature"] == 0.3
    daylight = develop.PRESETS["daylight"].to_dict() | {"recipe": 2}
    moved = develop.migrate_entry(entry | {"preset": "daylight", "matching": daylight})
    assert moved["matching"]["temperature"] == 0.0 and moved["look"]["temperature"] == 0.1


def test_a_recipe_round_trips_and_names_its_rendition():
    recipe = replace(develop.PRESETS["underwater-blue"], wb=(1.9, 1.0, 1.5))
    again = Recipe.from_dict(recipe.to_dict())
    assert again == recipe and again.key() == recipe.key() != Recipe().key()
    with pytest.raises(ValueError):
        Recipe.from_dict({"grade": [0, 0]})


def test_one_exposure_for_a_group_brings_its_median_to_middle_grey():
    assert develop.exposure_for([0.09, 0.09, 0.5], [0.3, 0.3, 0.9]) == pytest.approx(1.0)
    assert develop.exposure_for([0.0], [0.0]) == 0.0
    # Highlights near white stop the brightening; a bright set is darkened all the same.
    assert develop.exposure_for([0.09], [0.95]) == 0.0
    assert develop.exposure_for([0.36], [1.0]) == pytest.approx(-1.0)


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


# A Nikon D3X's XYZ to camera matrix: rows R, G, B; columns X, Y, Z.
CAM = np.array([[0.7171, -0.1986, -0.0648], [-0.8085, 1.5555, 0.2718], [-0.2170, 0.2512, 0.7457]])
RAMP = np.repeat(np.linspace(0.0, 1.0, 4096, dtype=np.float32)[None, :, None], 3, axis=2)
BANDS = ("red", "orange", "yellow", "green", "aqua", "blue", "purple", "magenta")


def shown(recipe: Recipe, level: float) -> int:
    """The display value a grey of display value `level` (0..255) is developed to."""
    lin = develop._SRGB_TO_LINEAR16[np.full((1, 1, 3), level, dtype=np.uint8)]
    return int(develop.apply(lin, recipe)[0, 0, 0])


def test_shadows_and_highlights_move_their_half_and_keep_black_and_white():
    for name, inside, outside in (("shadows", 48, 200), ("highlights", 208, 56)):
        up, down = Recipe(**{name: 1.0}), Recipe(**{name: -1.0})
        assert shown(up, inside) > inside + 8 and shown(down, inside) < inside - 8
        assert shown(up, outside) == outside == shown(down, outside)
        for recipe in (up, down):
            assert shown(recipe, 0) == 0 and shown(recipe, 255) == 255


def test_whites_and_blacks_move_their_point():
    assert shown(Recipe(whites=-1.0), 255) < 235 and shown(Recipe(whites=1.0), 235) == 255
    assert shown(Recipe(blacks=1.0), 0) > 20 and shown(Recipe(blacks=-1.0), 20) == 0
    assert abs(shown(Recipe(whites=1.0), 40) - 40) <= 1
    assert abs(shown(Recipe(blacks=1.0), 215) - 215) <= 1


@pytest.mark.parametrize("shadows", [-1.0, 1.0])
@pytest.mark.parametrize("other", [-1.0, 1.0])
def test_tone_adjustments_together_stay_monotone(shadows, other):
    recipe = Recipe(shadows=shadows, highlights=other, whites=other, blacks=-shadows)
    out = develop.apply(RAMP, recipe)[0].astype(int)
    assert np.diff(out, axis=0).min() >= 0


def test_a_curve_is_followed_without_overshoot_master_then_channel():
    points = ((0.0, 0.0), (0.25, 0.1), (0.5, 0.8), (0.75, 0.8), (1.0, 1.0))
    out = develop.apply(RAMP, Recipe(curve=points))[0, :, 0].astype(int)
    assert np.diff(out).min() >= 0 and abs(shown(Recipe(curve=points), 128) - 204) <= 2
    flat = shown(Recipe(curve=points), 140), shown(Recipe(curve=points), 180)
    assert flat == (204, 204)
    ends = Recipe(curve=((0.2, 0.1), (0.8, 0.9)))
    assert shown(ends, 0) == shown(ends, 30) == 26 and shown(ends, 255) == 230
    halve = ((0.0, 0.0), (1.0, 0.5))
    lift = ((0.0, 0.2), (1.0, 1.0))
    lin = develop._SRGB_TO_LINEAR16[np.full((1, 1, 3), 200, dtype=np.uint8)]
    red, green, blue = develop.apply(lin, Recipe(curve=halve, curve_r=lift))[0, 0]
    assert (int(red), int(green), int(blue)) == (131, 100, 100)


def hued(hue: float, sat: float = 0.7, light: float = 0.45) -> np.ndarray:
    rgb = np.array(colorsys.hls_to_rgb(hue / 360, light, sat))
    return develop._SRGB_TO_LINEAR16[np.full((2, 2, 3), np.round(rgb * 255), dtype=np.uint8)]


def hls_of(lin: np.ndarray, recipe: Recipe) -> tuple[float, float, float]:
    r, g, b = develop.apply(lin, recipe)[0, 0] / 255.0
    h, light, s = colorsys.rgb_to_hls(r, g, b)
    return h * 360, light, s


def band(kind: str, name: str, value: float) -> Recipe:
    values = [0.0] * 8
    values[BANDS.index(name)] = value
    return Recipe(hsl=develop.HSL(**{kind: tuple(values)}))


def test_hsl_shifts_scales_and_lightens_its_band_only():
    blue, orange = hued(240), hued(30)
    was = hls_of(blue, Recipe())
    assert hls_of(blue, band("hue", "blue", 1.0))[0] == pytest.approx(270, abs=3)
    assert hls_of(blue, band("hue", "blue", -1.0))[0] == pytest.approx(210, abs=3)
    assert hls_of(blue, band("saturation", "blue", -1.0))[2] == pytest.approx(0, abs=0.02)
    assert hls_of(blue, band("saturation", "blue", 0.4))[2] > was[2] + 0.2
    assert hls_of(blue, band("luminance", "blue", 1.0))[1] > was[1] * 1.4
    assert hls_of(blue, band("luminance", "blue", -1.0))[1] < was[1] * 0.6
    for kind in ("hue", "saturation", "luminance"):
        assert np.array_equal(
            develop.apply(orange, band(kind, "blue", 1.0)), develop.apply(orange, Recipe())
        )


def test_hsl_keeps_every_grey_neutral():
    greys = develop._SRGB_TO_LINEAR16[
        np.repeat(np.arange(256, dtype=np.uint8)[None, :, None], 3, axis=2)
    ]
    every = develop.HSL(hue=(1.0,) * 8, saturation=(1.0,) * 8, luminance=(1.0,) * 8)
    assert np.array_equal(develop.apply(greys, Recipe(hsl=every)), develop.apply(greys, Recipe()))


def test_hsl_takes_the_reddest_hues_opencv_rounds_up_to_180():
    colours = np.array([[[255, 193, 194], [61, 0, 1]]], dtype=np.uint8)
    lin = develop._SRGB_TO_LINEAR16[colours]
    got = develop.apply(lin, band("saturation", "red", -1.0))
    assert np.ptp(got.astype(int), axis=-1).max() <= 1


def test_a_version_1_recipe_loads_neutral_in_the_new_fields():
    old = {"recipe": 1, "wb": [2, 1, 1.5], "exposure": 0.5, "grade": [0] * 9}
    got = Recipe.from_dict(old)
    assert got == Recipe(wb=(2.0, 1.0, 1.5), exposure=0.5)
    assert got.curve == got.curve_b == ((0.0, 0.0), (1.0, 1.0))
    assert got.hsl == develop.HSL() and got.shadows == 0.0 and got.to_dict()["recipe"] == 3


def test_the_key_changes_with_every_new_field_and_is_stable_otherwise():
    bent = ((0.0, 0.0), (0.5, 0.6), (1.0, 1.0))
    changed = [
        Recipe(highlights=0.1), Recipe(shadows=0.1), Recipe(whites=0.1), Recipe(blacks=0.1),
        Recipe(curve=bent), Recipe(curve_r=bent), Recipe(curve_g=bent), Recipe(curve_b=bent),
        band("hue", "red", 0.1), band("saturation", "aqua", 0.1),
        band("luminance", "magenta", 0.1),
    ]  # fmt: skip
    keys = [r.key() for r in (Recipe(), *changed)]
    assert len(set(keys)) == len(keys)
    for r in changed:
        again = Recipe.from_dict(json.loads(json.dumps(r.to_dict())))
        assert again == r and again.key() == r.key()


@pytest.mark.parametrize(
    "bad",
    [
        {"highlights": 1.5},
        {"blacks": "1"},
        {"curve": [[0, 0]]},
        {"curve": [[i / 16, i / 16] for i in range(17)]},
        {"curve_r": [[0.5, 0], [0.2, 1]]},
        {"curve_g": [[0.5, 0], [0.5, 1]]},
        {"curve_b": [[0, 0], [1, 1.2]]},
        {"curve": [[0, 0], [1]]},
        {"curve": [[0, 0], [float("nan"), 1]]},
        {"curve": None},
        {"hsl": {"hue": [0] * 7}},
        {"hsl": {"saturation": [2] + [0] * 7}},
        {"hsl": {"chroma": [0] * 8}},
        {"hsl": [0] * 8},
    ],
)
def test_a_recipe_refuses_what_it_cannot_hold(bad):
    with pytest.raises(ValueError):
        Recipe.from_dict(bad)


@pytest.mark.parametrize("kelvin", [2000, 2856, 4000, 5500, 6504, 9000, 15000])
@pytest.mark.parametrize("tint", [-150, -40, 0, 10, 150])
def test_kelvin_and_tint_round_trip_through_the_cameras_matrix(kelvin, tint):
    wb = develop.kelvin_to_wb(CAM, kelvin, tint)
    assert wb[1] == 1.0 and min(wb) > 0
    got_k, got_t = develop.wb_to_kelvin(CAM, wb)
    assert got_k == pytest.approx(kelvin, rel=0.01) and got_t == pytest.approx(tint, abs=1)


@pytest.mark.parametrize(
    "kelvin, tint", [(5500, 10), (6500, 10), (7500, 10), (2850, 0), (3800, 21), (5500, 0)]
)
def test_the_panels_starting_points_round_trip(kelvin, tint):
    got = develop.wb_to_kelvin(CAM, develop.kelvin_to_wb(CAM, kelvin, tint))
    assert got == (pytest.approx(kelvin, rel=0.01), pytest.approx(tint, abs=1))


def test_a_higher_kelvin_is_warmer_and_a_higher_tint_more_magenta():
    low, high = develop.kelvin_to_wb(CAM, 3000, 0), develop.kelvin_to_wb(CAM, 8000, 0)
    assert high[0] > low[0] and high[2] < low[2]
    green, magenta = develop.kelvin_to_wb(CAM, 5500, -30), develop.kelvin_to_wb(CAM, 5500, 30)
    assert magenta[0] > green[0] and magenta[2] > green[2]
    # LibRaw's daylight multipliers for this camera are D65's: 6504 K, a little above the locus.
    kelvin, tint = develop.wb_to_kelvin(CAM, (2.626, 1.0, 1.264))
    assert kelvin == pytest.approx(6504, rel=0.02) and tint == pytest.approx(10, abs=2)


def test_the_neutral_picker_makes_the_patch_grey():
    camera = np.full((40, 60, 3), 20000, dtype=np.uint16)
    camera[10:20, 30:40] = (8000, 16000, 10000)
    wb = develop.neutral_wb(camera, 35, 15, 3)
    assert wb == pytest.approx((2.0, 1.0, 1.6))
    assert camera[15, 35] * np.array(wb) == pytest.approx([16000] * 3)
    # At an edge the patch is what lies inside the photograph.
    assert develop.neutral_wb(camera, 0, 0, 3) == pytest.approx((1.0, 1.0, 1.0))


@pytest.mark.parametrize("value", [(65535, 30000, 30000), (30000, 65535, 30000), (50, 60, 40)])
def test_the_neutral_picker_refuses_a_clipped_or_black_patch(value):
    camera = np.full((20, 20, 3), value, dtype=np.uint16)
    with pytest.raises(ValueError, match=r"clipped|dark"):
        develop.neutral_wb(camera, 10, 10, 3)


@pytest.mark.skipif(not NEF.is_dir(), reason="the ETH3D RAW set is not in the data cache")
def test_a_real_nefs_white_balance_in_kelvin_and_a_picked_neutral():
    path = sorted(NEF.glob("*.NEF"))[0]
    matrix, as_shot = develop.camera_color(path)
    assert matrix.shape == (3, 3) and as_shot == pytest.approx(develop.as_shot_wb(path))
    kelvin, tint = develop.wb_to_kelvin(matrix, as_shot)
    print(f"as shot: {as_shot} is {kelvin:.0f} K, tint {tint:.1f}")
    assert 3000 < kelvin < 8000 and abs(tint) < 60
    camera = develop.camera_linear(path, half=True)
    height, width = camera.shape[:2]
    x, y = width // 2, height // 2
    wb = develop.neutral_wb(camera, x, y, 8)
    lin = develop.linear(path, wb, half=True)
    mean = lin[y - 8 : y + 9, x - 8 : x + 9].reshape(-1, 3).mean(axis=0)
    assert mean == pytest.approx([mean[1]] * 3, rel=0.02)


def jpeg_of(tmp_path, name: str, image: np.ndarray) -> Path:
    path = tmp_path / name
    Image.fromarray(image.astype(np.uint8)).save(path, quality=100, subsampling=0)
    return path


def test_auto_exposure_of_a_dark_frame_is_bounded(tmp_path):
    path = jpeg_of(tmp_path, "dark.jpg", np.full((64, 64, 3), 7))  # linear 0.002
    assert develop.group_recipe([path]).exposure == pytest.approx(2.0)


def test_auto_exposure_on_a_black_backdrop_keeps_the_subjects_highlights(tmp_path):
    image = np.zeros((64, 64, 3))
    image[:, :24] = 225  # the subject, linear 0.75, under half of the frame
    ev = develop.group_recipe([jpeg_of(tmp_path, "backdrop.jpg", image)]).exposure
    assert 0.0 <= ev <= np.log2(0.95 / 0.75) + 0.02


def test_auto_exposure_of_a_normal_scene_brings_its_median_to_middle_grey(tmp_path):
    image = np.full((64, 64, 3), 85)  # linear 0.09
    image[:, :8] = 160
    path = jpeg_of(tmp_path, "scene.jpg", image)
    assert develop.group_recipe([path]).exposure == pytest.approx(1.0, abs=0.05)


class FakeRaw:
    """A camera-space patch developed the way LibRaw does it: white balance, then the camera's
    matrix, then negatives clipped to zero."""

    MATRIX = np.array([[1.8, -0.8, 0.0], [-0.2, 1.4, -0.2], [0.0, -0.5, 1.5]])
    camera_whitebalance = (2.0, 1.0, 1.5, 0.0)

    def __init__(self, asked: list[dict], camera=(0.05, 0.4, 0.2)):
        self.asked, self.camera = asked, np.array(camera)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def postprocess(self, **params):
        self.asked.append(params)
        wb = params.get("user_wb") or self.camera_whitebalance
        rgb = self.MATRIX @ (self.camera * np.array(wb[:3]))
        return np.full((4, 4, 3), np.round(np.clip(rgb, 0, 1) * 65535), np.uint16)


@pytest.fixture
def fake_raw(monkeypatch):
    import rawpy

    asked: list[dict] = []
    monkeypatch.setattr(rawpy, "imread", lambda path: FakeRaw(asked))
    return asked


def test_red_is_restored_before_the_matrix_can_clip_it(fake_raw):
    path = Path("patch.nef")
    plain = np.asarray(develop.develop(path, Recipe(wb=(2.0, 1.0, 1.5))))
    assert plain[0, 0, 0] == 0  # the matrix takes all the red
    restored = np.asarray(develop.develop(path, Recipe(wb=(2.0, 1.0, 1.5), red=2.0)))
    assert restored[0, 0, 0] > 0
    assert np.asarray(develop.develop(path, Recipe(red=2.0)))[0, 0, 0] > 0  # as shot


def test_libraw_never_rescales_a_frame_by_its_own_maximum(fake_raw):
    path = Path("patch.nef")
    develop.linear(path)
    develop.linear(path, (2.0, 1.0, 1.5), half=True)
    develop.camera_linear(path)
    assert [p.get("adjust_maximum_thr") for p in fake_raw] == [0.0, 0.0, 0.0]
