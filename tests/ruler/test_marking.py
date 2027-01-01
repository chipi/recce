"""A point marked by hand: the position it gives, the mark that disagrees, and where to look next.

The scene is made here: cameras on an arc around the points, a lens with radial distortion at half
the photographs' size, and fixed seeds."""

import inspect

import numpy as np
import pycolmap
import pytest

from recon.ruler import marking, target
from recon.ruler.control_points import View
from recon.ruler.load import Camera

FULL = (4000, 3000)
LENS = pycolmap.Camera(
    model="SIMPLE_RADIAL", width=2000, height=1500, params=[1600, 1000, 750, -0.08]
)
POINT = np.array([0.4, -0.3, 0.2])
AWAY = 10.0


def shot(azimuth: float, height: float = 0.0, name: str = "p", away: float = AWAY, at=(0, 0, 0)):
    """A camera on a circle about `at`, looking at it; z is up."""
    angle = np.radians(azimuth)
    around = np.array([away * np.cos(angle), away * np.sin(angle), height])
    centre = np.array(at, float) + around
    ahead = np.array(at, float) - centre
    ahead /= np.linalg.norm(ahead)
    right = np.cross(ahead, [0.0, 0.0, 1.0])
    right /= np.linalg.norm(right)
    rotation = np.column_stack([right, np.cross(ahead, right), ahead])
    camera = Camera("r", name, rotation, centre, 1600, 1600, 1000, 750, 2000, 1500)
    return marking.Shot(camera, LENS, FULL)


def seen(at: marking.Shot, point=POINT) -> np.ndarray:
    pixel = View(at.camera, at.lens, at.size, np.zeros(2)).projected(np.array(point, float))[1]
    assert pixel is not None
    return pixel


def arc(count: int, spread: float, heights=(0.0,)) -> dict[str, marking.Shot]:
    return {
        f"{i}.jpg": shot(a, heights[i % len(heights)], f"{i}.jpg")
        for i, a in enumerate(np.linspace(-spread / 2, spread / 2, count))
    }


def marks(shots, names=None, noise=0.0, rng=None, point=POINT):
    found = []
    for name in names or shots:
        pixel = seen(shots[name], point)
        if noise:
            pixel = pixel + rng.normal(0, noise, 2)
        found.append((name, tuple(pixel)))
    return found


def test_exact_marks_give_the_exact_position_through_the_distortion():
    shots = arc(5, 80, heights=(0.0, 3.0))
    found = marking.position(marks(shots), shots)
    assert found.why is None
    assert np.linalg.norm(found.point - POINT) < 1e-6
    assert max(found.residuals.values()) < 1e-4
    assert 70 < found.angle_deg < 85
    # Off the axis, where the lens bends most: without it the mark would be elsewhere.
    high = POINT + np.array([0.0, 0.0, 3.0])
    local = (high - shots["0.jpg"].camera.position) @ shots["0.jpg"].camera.rotation
    pinhole = (1600 * local[:2] / local[2] + [1000, 750]) * 2
    assert np.linalg.norm(pinhole - seen(shots["0.jpg"], high)) > 5
    assert np.linalg.norm(marking.position(marks(shots, point=high), shots).point - high) < 1e-6


@pytest.mark.parametrize("spread", [5.0, 60.0])
@pytest.mark.parametrize("count", [2, 3, 5])
def test_the_error_is_what_the_covariance_predicts_and_grows_with_the_noise(count, spread):
    shots = arc(count, spread)
    exact = marking.position(marks(shots), shots)
    rng = np.random.default_rng(count * 100 + int(spread))
    medians = {}
    for noise in (0.5, 1.0, 2.0, 5.0):
        errors = []
        for _ in range(500):
            found = marking.position(marks(shots, noise=noise, rng=rng), shots)
            errors.append(np.linalg.norm(found.point - POINT))
        normal = rng.multivariate_normal(np.zeros(3), noise**2 * exact.covariance, 20000)
        medians[noise] = float(np.median(errors))
        predicted = float(np.median(np.linalg.norm(normal, axis=1)))
        assert 0.8 < medians[noise] / predicted < 1.2
    assert 8 < medians[5.0] / medians[0.5] < 12.5


def test_the_covariance_scales_with_the_noise_and_a_narrow_angle_is_worse():
    narrow, wide = arc(2, 5), arc(2, 60)
    a = marking.position(marks(narrow), narrow)
    b = marking.position(marks(wide), wide)
    assert a.spread > 5 * b.spread
    assert marking.position(marks(wide), wide, noise_px=3).spread == pytest.approx(3 * b.spread)


def test_too_few_marks_and_parallel_rays_give_no_position():
    shots = arc(3, 1.0)
    for given in ([], marks(shots, ["0.jpg"])):
        found = marking.position(given, shots)
        assert found.point is None and "fewer than two" in found.why
    close = {"0.jpg": shots["0.jpg"], "1.jpg": shot(-0.1, name="1.jpg")}
    found = marking.position(marks(close), close)
    assert found.point is None and "parallel" in found.why and found.covariance is None
    # Face to face with the point between them.
    facing = {"0.jpg": shot(0, name="0.jpg"), "1.jpg": shot(180, name="1.jpg")}
    found = marking.position(marks(facing, point=(0, 0, 0)), facing)
    assert found.point is None and "parallel" in found.why


def off_the_line(line, pixel) -> float:
    """The distance from `pixel` to the polyline."""
    at = np.array(line)
    a, b = at[:-1], at[1:]
    along = np.clip(((pixel - a) * (b - a)).sum(1) / ((b - a) ** 2).sum(1), 0, 1)
    return float(np.linalg.norm(a + along[:, None] * (b - a) - pixel, axis=1).min())


def test_one_mark_draws_a_line_through_the_point_in_every_other_photograph():
    shots = {
        f"{i}.jpg": shot(a, h, f"{i}.jpg")
        for i, (a, h) in enumerate((a, h) for a in range(0, 360, 30) for h in (0.0, 4.0))
    }
    rng = np.random.default_rng(7)
    worst, drawn = 0.0, 0
    for point in rng.uniform(-2, 2, (5, 3)):
        given = marks(shots, ["0.jpg"], point=point)
        for name in shots:
            if name == "0.jpg":
                continue
            pixel = seen(shots[name], point)
            if not ((pixel >= 0).all() and (pixel <= FULL).all()):
                continue
            found = marking.guide(given, shots, name)
            assert found.line is not None and found.radius_px is None, found.why
            assert all(0 <= x <= FULL[0] and 0 <= y <= FULL[1] for x, y in found.line)
            worst = max(worst, off_the_line(found.line, pixel))
            drawn += 1
    assert drawn > 100 and worst < 0.25


def test_no_guide_behind_a_camera_or_outside_the_frame():
    shots = arc(3, 60)
    # Looks away from the points.
    shots["away.jpg"] = shot(180, name="away.jpg", at=(30, 0, 0))
    for names in (["0.jpg"], ["0.jpg", "2.jpg"]):
        found = marking.guide(marks(shots, names), shots, "away.jpg")
        assert found.line is None and found.centre is None and found.why
    # In front, and far to one side of what the camera holds.
    shots["side.jpg"] = shot(0, name="side.jpg", at=(0, 40, 0))
    found = marking.guide(marks(shots, ["0.jpg", "2.jpg"]), shots, "side.jpg")
    assert found.centre is None and "outside" in found.why


def test_a_ray_that_points_at_the_other_camera_is_no_line():
    shots = {"0.jpg": shot(0, name="0.jpg"), "1.jpg": shot(0, name="1.jpg", away=20)}
    found = marking.guide(marks(shots, ["0.jpg"], point=(0, 0, 0)), shots, "1.jpg")
    assert found.line is None and "dot" in found.why


def test_the_ring_holds_the_point_as_often_as_it_claims():
    shots = arc(2, 20)
    shots["t.jpg"] = shot(90, name="t.jpg")
    truth = seen(shots["t.jpg"])
    rng = np.random.default_rng(11)
    held, radii = 0, []
    for _ in range(600):
        given = marks(shots, ["0.jpg", "1.jpg"], noise=3.0, rng=rng)
        found = marking.guide(given, shots, "t.jpg", noise_px=3.0)
        radii.append(found.radius_px)
        held += np.linalg.norm(truth - found.centre) <= found.radius_px
    assert min(radii) > marking.RING_FLOOR_PX
    assert held / 600 >= marking.RING_SHARE - 0.02


def test_the_ring_is_never_smaller_than_its_floor():
    shots = arc(5, 90)
    found = marking.guide(marks(shots, list(shots)[:4]), shots, "4.jpg", noise_px=0.1)
    assert found.radius_px == marking.RING_FLOOR_PX


@pytest.mark.parametrize("count", [3, 4, 5, 8])
def test_a_blunder_of_30_px_is_flagged(count):
    shots = arc(count, 80, heights=(0.0, 4.0, 1.0))
    rng = np.random.default_rng(count)
    alone, trials = 0, 0
    for wrong in shots:
        for turn in np.linspace(0, 2 * np.pi, 8, endpoint=False):
            given = marks(shots, noise=0.5, rng=rng)
            given = [
                (n, (p[0] + 30 * np.cos(turn), p[1] + 30 * np.sin(turn))) if n == wrong else (n, p)
                for n, p in given
            ]
            found = marking.left_out(given, shots)
            assert wrong in found.flagged, (wrong, turn, found)
            alone += found.flagged == (wrong,)
            trials += 1
            assert found.why or found.flagged == (wrong,)
    if count >= 5:
        assert alone == trials


def test_good_marks_are_not_flagged():
    shots = arc(5, 80, heights=(0.0, 4.0, 1.0))
    rng = np.random.default_rng(2)
    flagged = sum(
        bool(marking.left_out(marks(shots, noise=0.5, rng=rng), shots).flagged) for _ in range(100)
    )
    assert flagged == 0


def test_two_photographs_cannot_see_a_blunder_along_the_line_of_sight_and_say_so():
    # Level cameras and a level point: each mark's line runs across the other photograph.
    shots = arc(2, 40)
    point = (0.4, -0.3, 0.0)
    (a, first), (b, second) = marks(shots, point=point)
    wrong = [(a, (first[0] + 30, first[1])), (b, second)]
    fit = marking.position(wrong, shots)
    assert max(fit.residuals.values()) < 1 and np.linalg.norm(fit.point - point) > 0.05
    found = marking.left_out(wrong, shots)
    assert found.flagged == () and "cannot be seen" in found.why
    assert found.distances == {a: None, b: None}


def test_the_photograph_that_widens_the_angle_comes_first():
    shots = {
        "0.jpg": shot(0, name="0.jpg"),
        "1.jpg": shot(20, name="1.jpg"),
        "beside.jpg": shot(1, name="beside.jpg"),
        "between.jpg": shot(10, name="between.jpg"),
        "wide.jpg": shot(70, name="wide.jpg"),
        "wider.jpg": shot(-65, name="wider.jpg"),
        "away.jpg": shot(180, name="away.jpg", at=(30, 0, 0)),
    }
    found = marking.offers(marks(shots, ["0.jpg", "1.jpg"]), shots)
    assert [o.photograph for o in found] == ["wider.jpg", "wide.jpg", "between.jpg", "beside.jpg"]
    assert found[0].gain_deg > found[1].gain_deg > 0 == found[2].gain_deg
    assert np.linalg.norm(np.array(found[0].pixel) - seen(shots["wider.jpg"])) < 1e-3
    assert marking.offers(marks(shots, ["0.jpg"]), shots) == ()


def test_a_pixel_on_the_ground_is_distance_over_focal_length():
    at = shot(0)
    # The lens's 1600 px at half size is 3200 px of the photograph.
    assert marking.pixel_size(np.zeros(3), at) == pytest.approx(AWAY / 3200)
    step = np.linalg.norm(seen(at, (0, 0.01, 0)) - seen(at, (0, 0, 0)))
    assert 0.01 / step == pytest.approx(AWAY / 3200, rel=1e-3)
    assert marking.pixel_size(np.array([20.0, 0, 0]), at) is None
    with pytest.raises(marking.MarkError):
        marking.pixel_size(np.array([np.nan, 0, 0]), at)


@pytest.mark.parametrize(
    "bad",
    [
        (np.nan, 10),
        (10, np.inf),
        (-1, 10),
        (10, 3001),
        (1e300, 10),
        (10,),
        ("x", "y"),
        None,
    ],
)
def test_a_pixel_that_is_none_is_refused(bad):
    shots = arc(3, 40)
    given = [("0.jpg", bad), *marks(shots, ["1.jpg"])]
    for call in (
        lambda: marking.position(given, shots),
        lambda: marking.left_out(given, shots),
        lambda: marking.guide(given, shots, "2.jpg"),
        lambda: marking.offers(given, shots),
    ):
        with pytest.raises(marking.MarkError, match=r"0\.jpg"):
            call()


def test_unknown_and_repeated_photographs_no_cameras_and_bad_noise_are_refused():
    shots = arc(3, 40)
    good = marks(shots, ["0.jpg", "1.jpg"])
    with pytest.raises(marking.MarkError, match="no placed photograph"):
        marking.position([("x.jpg", (1, 1))], shots)
    with pytest.raises(marking.MarkError, match="marked twice"):
        marking.position([good[0], good[0]], shots)
    with pytest.raises(marking.MarkError, match="no placed photograph"):
        marking.position(good, {})
    with pytest.raises(marking.MarkError, match="no placed photograph"):
        marking.guide(good, shots, "x.jpg")
    with pytest.raises(marking.MarkError, match="noise"):
        marking.position(good, shots, noise_px=np.nan)
    assert marking.position([], {}).point is None
    assert marking.offers([], {}) == ()
    assert marking.left_out([], {}).flagged == ()
    assert marking.guide([], shots, "0.jpg").why == "not marked yet"


def test_marks_that_disagree_wildly_never_give_a_number_that_is_none():
    shots = arc(2, 40)
    (a, first), (b, second) = marks(shots)
    for x, other in ((3900, 100), (100, 3900)):
        given = [(a, (x, first[1])), (b, (other, second[1]))]
        found = marking.position(given, shots)
        assert found.why or np.isfinite([*found.point, *found.covariance.ravel()]).all()


def public_of(module) -> dict:
    return {
        name: tuple(inspect.signature(thing).parameters)
        for name, thing in vars(module).items()
        if inspect.isfunction(thing)
        and thing.__module__ == module.__name__
        and not name.startswith("_")
    }


def test_no_public_function_takes_a_surveyed_position():
    """A guide made from the surveyed answer would lead the marks to it. A new parameter or
    function has to be written down here, and judged."""
    assert public_of(marking) == {
        "position": ("marks", "shots", "noise_px"),
        "left_out": ("marks", "shots"),
        "guide": ("marks", "shots", "photograph", "noise_px"),
        "guides": ("marks", "shots", "photographs", "noise_px"),
        "offers": ("marks", "shots"),
        "pixel_size": ("at", "shot"),
    }
    # The one function that places a mark from the photograph (ADR-0053): a picture and a click.
    assert public_of(target) == {"centre": ("gray", "x", "y")}
