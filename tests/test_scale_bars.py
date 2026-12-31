"""Scale bars given by their two marked ends: the file that keeps them, the size one or several
give, and how sure that is (recon.service.bar_marks, recon.ruler.bars)."""

import json
import math

import numpy as np
import pycolmap
import pytest

from recon.ruler import bars, marking
from recon.ruler.load import Camera
from recon.service import bar_marks as kept
from recon.service import share

W, H = 1600, 1200
LENS = pycolmap.Camera(model="SIMPLE_RADIAL", params=[1400, 800, 600, -0.08], width=W, height=H)
SHA = "a" * 64


def shot(index: int, of: int = 8) -> marking.Shot:
    angle = 2 * np.pi * index / of + 0.3
    eye = np.array([0.6 * np.cos(angle), 0.6 * np.sin(angle), 0.85 + 0.08 * (index % 3)])
    z = -eye / np.linalg.norm(eye)
    x = np.cross(z, [0, 0, 1])
    x /= np.linalg.norm(x)
    rotation = np.column_stack([x, np.cross(z, x), z])
    camera = Camera("run", str(index), rotation, eye, 1400, 1400, 800, 600, W, H)
    return marking.Shot(camera, LENS, (W, H))


SHOTS = {str(i): shot(i) for i in range(8)}


def seen(name: str, point) -> np.ndarray:
    camera = SHOTS[name].camera
    local = (np.asarray(point) - camera.position) @ camera.rotation
    return np.asarray(LENS.img_from_cam(local.reshape(1, 3)))[0]


def marks(point, photographs, noise=0.0, rng=None) -> list[marking.Mark]:
    found = []
    for name in photographs:
        at = seen(name, point) + (rng.normal(0, noise, 2) if rng else 0)
        found.append((name, (float(at[0]), float(at[1]))))
    return found


ENDS = {
    "one": ((-0.25, -0.1, 0.0), (0.25, -0.1, 0.0)),
    "two": ((0.1, -0.2, 0.0), (0.1, 0.2, 0.0)),
    "three": ((-0.2, 0.2, 0.0), (0.15, -0.05, 0.02)),
}
UNIT_M = 2.5  # metres a unit of this model
# Short bars, whose marks tell their length less closely than the least a bar claims (0.2%): on
# these the stated figure is the marks' own, and can be held against trials.
SHORT = {
    "s1": ((-0.1, -0.1, 0.0), (0.0, -0.1, 0.0)),
    "s2": ((0.1, -0.05, 0.0), (0.1, 0.05, 0.0)),
    "s3": ((-0.1, 0.1, 0.0), (-0.02, 0.04, 0.02)),
}


def span(key, photographs=("0", "2", "4", "6"), noise=0.0, rng=None):
    a, b = (ENDS | SHORT)[key]
    return bars.span(marks(a, photographs, noise, rng), marks(b, photographs, noise, rng), SHOTS)


def measured(key, metres=None, sigma=1e-4, **more) -> bars.Measured:
    a, b = (ENDS | SHORT)[key]
    true = math.dist(a, b) * UNIT_M
    return bars.Measured(key, span(key, **more), metres or true, sigma)


def test_exact_marks_give_the_exact_size():
    found = bars.judged([measured("one")])
    assert found.factor == pytest.approx(UNIT_M, rel=1e-7)
    assert found.noise_px == 1.0
    assert found.others == {} and found.spread is None and found.agree is None


def test_a_bar_is_as_sure_as_its_marks_and_its_length():
    loose = bars.judged([measured("one", sigma=0.0125)])  # 1% of the length
    tight = bars.judged([measured("one", sigma=1e-6)])
    assert loose.relative == pytest.approx(math.hypot(tight.relative, 0.01), rel=1e-6)
    assert 0 < tight.relative < 0.01


def test_an_end_marked_once_gives_no_span_and_says_which():
    a, b = ENDS["one"]
    found = bars.span(marks(a, ("0", "2")), marks(b, ("0",)), SHOTS)
    assert found.length is None
    assert found.why == {"a": None, "b": "marked in fewer than two photographs"}


def test_two_ends_at_one_place_give_no_span():
    a, _ = ENDS["one"]
    found = bars.span(marks(a, ("0", "2")), marks(a, ("0", "2")), SHOTS)
    assert found.length is None and found.one_place


@pytest.mark.parametrize(("noise", "photographs"), [(0.5, 4), (1.0, 4), (2.0, 4), (1.0, 2)])
def test_the_stated_uncertainty_holds_about_as_often_as_it_claims(noise, photographs):
    """Two standard deviations claim 95 in 100. Under 1 px the claim is kept larger than the
    noise: a hand mark is taken to be no better than that."""
    rng = np.random.default_rng(11)
    names = ("0", "2", "4", "6")[:photographs] if photographs == 4 else ("0", "3")
    within = trials = 0
    for _ in range(300):
        found = bars.judged(
            [measured(k, sigma=1e-6, photographs=names, noise=noise, rng=rng) for k in SHORT]
        )
        trials += 1
        within += abs(found.factor / UNIT_M - 1) <= 2 * found.relative
    share = within / trials
    print(f"noise {noise} px, {photographs} photographs: within 2 sigma {share:.3f}")
    assert share >= 0.89
    if noise >= 1.0:
        assert share <= 0.995  # and not by claiming far too much


def test_one_bar_with_careless_marks_does_not_claim_too_much():
    """One bar, two photographs an end: how careless the marks are is told by two numbers only,
    and that estimate is itself uncertain."""
    rng = np.random.default_rng(12)
    for pair in [("0", "1"), ("0", "3")]:
        within = 0
        for _ in range(600):
            found = bars.judged(
                [measured(next(iter(SHORT)), sigma=1e-6, photographs=pair, noise=2.0, rng=rng)]
            )
            within += abs(found.factor / UNIT_M - 1) <= 2 * found.relative
        assert within / 600 >= 0.89, (pair, within / 600)


def test_two_bars_that_agree():
    found = bars.judged([measured("one"), measured("two")])
    assert found.factor == pytest.approx(UNIT_M, rel=1e-7)
    assert found.agree and found.spread < 1e-6 and found.disagreeing == []
    assert found.others["one"].factor == pytest.approx(UNIT_M, rel=1e-7)
    assert found.others["one"].apart == pytest.approx(0, abs=1e-6)


def test_with_two_bars_a_wrong_one_cannot_be_told():
    a, b = ENDS["two"]
    wrong = measured("two", metres=math.dist(a, b) * UNIT_M * 1.1)
    found = bars.judged([measured("one"), wrong])
    assert found.agree is False and found.spread == pytest.approx(0.1, rel=0.1)
    assert found.disagreeing == []
    # Each is still sized by the other: what the other says of its length.
    assert found.others["two"].apart == pytest.approx(1 / 1.1 - 1, abs=1e-6)
    assert found.others["one"].apart == pytest.approx(0.1, abs=1e-6)


def test_with_three_bars_the_wrong_one_is_named():
    a, b = ENDS["three"]
    wrong = measured("three", metres=math.dist(a, b) * UNIT_M * 1.1)
    found = bars.judged([measured("one"), measured("two"), wrong])
    assert found.disagreeing == ["three"] and found.agree is False
    assert found.others["three"].apart == pytest.approx(1 / 1.1 - 1, abs=1e-6)


def one(**more):
    mark = {
        "end": "a", "run_id": "r", "photo_id": "p", "sha256": SHA, "x": 1.0, "y": 2.0,
        "width": W, "height": H, "at": "2026-12-31T00:00:00Z",
    }  # fmt: skip
    bar = {
        "id": "bar-1", "name": "Bar 1", "length": "0.5", "unit": "m", "sigma": None,
        "aside": False, "marks": [mark],
    }  # fmt: skip
    return bar | more


def text(*found, **more):
    return json.dumps({"format": 1, "bars": list(found)} | more)


def with_mark(**more):
    return text(one(marks=[one()["marks"][0] | more]))


def test_the_file_reads_back():
    assert kept.parse(text(one())) == [one()]
    assert kept.parse(kept.text_of([one()])) == [one()]


@pytest.mark.parametrize(
    "said",
    [
        "",
        "[]",
        "{",
        "[" * 100_000,
        text(one(), format=2),
        text(one(), format=True),
        text(one(), extra=1),
        text(one(extra=1)),
        text(one(), one()),
        text(*[one(id=f"bar-{i}", marks=[]) for i in range(kept.MOST_BARS + 1)]),
        text(one(id="../x")),
        text(one(id=1)),
        text(one(name="")),
        text(one(name="x" * 101)),
        text(one(name="a\nb")),
        text(one(length=0.5)),
        text(one(length="0")),
        text(one(length="-1")),
        text(one(length="1e400")),
        text(one(length="9" * 401)),
        text(one(length="2000000", unit="m")),
        text(one(unit="yd")),
        text(one(unit=[])),
        text(one(sigma=0)),
        text(one(sigma="1")),
        text(one(sigma=True)),
        text(one()).replace('"sigma": null', '"sigma": NaN'),
        text(one()).replace('"sigma": null', '"sigma": ' + "9" * 401),
        text(one()).replace('"sigma": null', '"sigma": 1e999'),
        text(one(aside=0)),
        text(one(marks={})),
        text(one(marks=[one()["marks"][0]] * 2)),
        with_mark(end="c"),
        with_mark(run_id="../r"),
        with_mark(photo_id=None),
        with_mark(sha256="x"),
        with_mark(width=0),
        with_mark(width=1.5),
        with_mark(x=-1),
        with_mark(x=W + 1),
        with_mark(x="1"),
        with_mark().replace('"x": 1.0', '"x": ' + "9" * 401),
        with_mark().replace('"x": 1.0', '"x": NaN'),
        with_mark(at="x" * 65),
        with_mark(label="P1"),
    ],
)
def test_a_file_that_is_none_of_ours_is_refused_in_fixed_words(said):
    with pytest.raises(ValueError, match=r"^bars\.json: not a file of scale bars$"):
        kept.parse(said)


def test_too_many_marks_are_refused():
    marked = [one()["marks"][0] | {"photo_id": f"p{i}"} for i in range(kept.MOST_MARKS + 1)]
    with pytest.raises(ValueError):
        kept.parse(text(one(marks=marked)))


def test_a_shares_card_counts_the_bars_and_names_none():
    found = {
        "state": "from-bars", "uncertainty": 0.002, "references": 0, "checked": True,
        "agreement": 0.001, "bars": {"used": 3}, "disagreement": None,
    }  # fmt: skip
    said = share.scale_sentence(found, "Size unknown.")
    assert said == "Size from 3 scale bars its author gave (±0.4%), which agree within 0.1%."
    one_bar = found | {"bars": {"used": 1}, "agreement": None, "checked": False}
    said = share.scale_sentence(one_bar, "Size unknown.")
    assert said == "Size from 1 scale bar its author gave (±0.4%), not checked against another."
    both = found | {"references": 1, "checked": False, "agreement": 0.05}
    assert share.scale_sentence(both, "").startswith(
        "Size from 3 scale bars and 1 distance its author gave (±0.4%), which differ by up to 5.0%."
    )
    own = found | {"state": "metric", "disagreement": 0.02}
    assert share.scale_sentence(own, "In metres.") == (
        "In metres. Compared with 3 scale bars its author gave: they differ by 2.0%."
    )


def test_one_bar_never_claims_better_than_two_parts_in_a_thousand():
    """The cameras' own errors are not in the marks: however close the marks agree, and however
    well the length is known, a bar is not said to be better than 0.2%."""
    a, b = ENDS["one"]
    large = bars.Span(100.0, {"a": None, "b": None}, variance=1e-8, squares=0.0, dof=2)
    found = bars.judged([bars.Measured("one", large, 100.0 * math.dist(a, b), 0.0)])
    assert found.relative == pytest.approx(0.002)
