"""The ruler's picture figures against values known beforehand."""

import numpy as np
import pytest

from recon.ruler import compare

pytestmark = pytest.mark.unit


def _noise(seed=0):
    return np.random.default_rng(seed).integers(20, 200, (40, 50, 3), dtype=np.uint8)


ALL = np.ones((40, 50), bool)


def test_identical_pictures_are_perfect():
    a = _noise()
    assert compare.ssim(a, a, ALL) == pytest.approx(1.0, abs=1e-12)
    assert compare.psnr(a, a, ALL) == compare.PSNR_CAP_DB


def test_ssim_of_two_flat_pictures_is_the_luminance_term():
    a, b = np.full((40, 50, 3), 100, np.uint8), np.full((40, 50, 3), 120, np.uint8)
    c1 = (0.01 * 255) ** 2
    expected = (2 * 100 * 120 + c1) / (100**2 + 120**2 + c1)
    assert compare.ssim(a, b, ALL) == pytest.approx(expected, abs=1e-9)


def test_unrelated_noise_is_unlike_and_psnr_is_the_formula():
    a, b = _noise(1), _noise(2)
    assert abs(compare.ssim(a, b, ALL)) < 0.2
    mse = np.mean((a.astype(float) - b.astype(float)) ** 2)
    assert compare.psnr(a, b, ALL) == pytest.approx(10 * np.log10(255**2 / mse))


def test_pixels_outside_the_mask_do_not_count():
    a = _noise()
    b = a.copy()
    b[:, 30:] = 0
    mask = ALL.copy()
    mask[:, 30:] = False
    assert compare.ssim(a, b, mask) == pytest.approx(1.0, abs=1e-12)
    assert compare.psnr(a, b, mask) == compare.PSNR_CAP_DB


def test_too_few_pixels_give_no_figure():
    a = _noise()
    none = np.zeros((40, 50), bool)
    assert compare.ssim(a, a, none) is None
    assert compare.psnr(a, a, none) is None


def test_the_fit_takes_out_a_gain_and_an_offset():
    render = _noise()
    photo = np.rint(render * 0.8 + 30).astype(np.uint8)
    fitted, gains, offsets = compare.fit_gain_offset(render, photo, ALL)
    assert gains == pytest.approx([0.8] * 3, abs=0.01)
    assert offsets == pytest.approx([30] * 3, abs=1)
    assert compare.psnr(photo, fitted, ALL) > compare.psnr(photo, render, ALL) + 20
