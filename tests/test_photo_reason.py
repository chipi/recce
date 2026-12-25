"""Why a photograph was not placed, from the picture itself (recon.photo_reason)."""

import cv2
import numpy as np
import pytest
from PIL import Image

from recon import photo_reason


def textured(seed: int = 1) -> np.ndarray:
    blocks = np.random.default_rng(seed).integers(40, 215, (60, 80), dtype=np.uint8)
    return cv2.resize(blocks, (640, 480), interpolation=cv2.INTER_NEAREST)


NORMAL = photo_reason.measure_grey(textured())
MEDIAN = photo_reason.medians([NORMAL] * 5)


def said(grey, why="too few matches", best=7):
    return photo_reason.reason(photo_reason.measure_grey(grey), MEDIAN, why, best)


@pytest.mark.parametrize(
    ("grey", "cause", "sentence"),
    [
        (
            np.full((480, 640), 128, np.uint8),
            "plain",
            "Too little texture: a plain surface fills the frame",
        ),
        (cv2.GaussianBlur(textured(), (0, 0), 2.5), "blurred", "Blurred"),
        (textured() // 16, "dark", "Too dark"),
        (np.full((480, 640), 255, np.uint8), "bright", "Blown out"),
        (textured(2), "few_matches", "Too few matches with the others (best: 7)"),
    ],
)
def test_the_picture_says_why_before_the_solver_does(grey, cause, sentence):
    assert said(grey) == (cause, sentence)


@pytest.mark.parametrize(
    ("why", "sentence"),
    [
        ("separate piece", "Belongs to a separate piece that did not join"),
        ("not positioned", "Not positioned"),
        ("not positioned reliably", "Not positioned reliably"),
        ("no features", "No features"),
    ],
)
def test_a_sound_picture_takes_the_camera_stages_reason(why, sentence):
    assert said(textured(2), why=why)[1] == sentence


def test_without_measures_only_the_camera_stage_speaks():
    assert photo_reason.reason(None, {}, "too few matches", None) == (
        "few_matches",
        "Too few matches with the others",
    )
    assert photo_reason.reason(None, {}, None, None) is None
    assert photo_reason.reason(NORMAL, MEDIAN, None, None) is None


def test_plain_is_judged_against_the_set():
    half = NORMAL | {"textured_share": NORMAL["textured_share"] * 0.4}
    assert photo_reason.reason(half, MEDIAN, "no features", 0)[0] == "plain"
    # In a set that is all that plain, the same photograph is not singled out.
    assert photo_reason.reason(half, photo_reason.medians([half]), "no features", 0)[0] == "other"


def test_a_file_is_measured_on_a_reduced_copy(tmp_path):
    path = tmp_path / "large.jpg"
    Image.fromarray(textured()).resize((2560, 1920), Image.Resampling.NEAREST).save(path)
    got = photo_reason.measure(path)
    assert set(got) == set(photo_reason.MEASURES)
    assert got["textured_share"] == pytest.approx(NORMAL["textured_share"], abs=0.05)
