"""The centre of a printed quartered target, from the photograph alone (ADR-0053): how often it is
sure, how near it is when it is, and what it leaves alone. The pictures are drawn here."""

import cv2
import numpy as np
import pytest

from recon.ruler import target

SUPER = 4


def ground(rng, w, h):
    """Textured ground: patches at several scales, stones with hard edges, and grain."""
    out = np.full((h, w), rng.uniform(70, 170), np.float32)
    for cell, amp in ((64, 40), (16, 30), (6, 22), (2, 12)):
        coarse = rng.normal(0, amp, (h // cell + 2, w // cell + 2)).astype(np.float32)
        out += cv2.resize(coarse, (w, h), interpolation=cv2.INTER_CUBIC)
    for _ in range(w * h // 900):
        at = rng.uniform((0, 0), (w, h))
        angles = np.sort(rng.uniform(0, 2 * np.pi, rng.integers(3, 8)))
        radius = rng.uniform(3, 22) * rng.uniform(0.5, 1, len(angles))
        corners = at + np.c_[np.cos(angles), np.sin(angles)] * radius[:, None]
        cv2.fillPoly(out, [corners.astype(np.int32)], float(rng.uniform(20, 235)), cv2.LINE_AA)
    return out


def finish(rng, img, blur, noise):
    if blur:
        img = cv2.GaussianBlur(img, (0, 0), blur)
    img = img + rng.normal(0, noise, img.shape)
    return np.clip(img, 0, 255).astype(np.uint8)


def warped(scene, w, h, to_scene):
    """`scene(u, v)` seen through the inverse map `to_scene`, each pixel the mean of SUPER^2."""
    at = (np.arange(max(w, h) * SUPER) + 0.5) / SUPER
    xx, yy = np.meshgrid(at[: w * SUPER], at[: h * SUPER])
    out = scene(*to_scene(xx, yy))
    return cv2.resize(out.astype(np.float32), (w, h), interpolation=cv2.INTER_AREA)


def drawn(rng, size, *, tilt=0.0, turn=0.0, blur=0.5, noise=2.0, round_=False, at=None,
          shape=(360, 360), lit=0.0, dark=30.0, light=225.0):  # fmt: skip
    """A quartered target `size` px across on textured ground, tilted and turned; returns the
    picture and the true centre in the project's frame (a pixel's centre at .5)."""
    w, h = shape
    cx, cy = at if at is not None else (w / 2 + rng.uniform(-3, 3), h / 2 + rng.uniform(-3, 3))
    half = size / 2
    c, s = np.cos(turn), np.sin(turn)
    squeeze = np.cos(tilt)
    persp = np.sin(tilt) * 0.5 / max(size, 60)

    def to_scene(x, y):
        dx, dy = x - cx, y - cy
        u, v = c * dx + s * dy, -s * dx + c * dy
        # A plane tipped about the u axis.
        v = v / (squeeze - persp * v)
        u = u * (1 + persp * v)
        return u, v

    base = ground(rng, w * SUPER, h * SUPER)

    def scene(u, v):
        inside = np.hypot(u, v) < half if round_ else (np.abs(u) < half) & (np.abs(v) < half)
        quarter = np.where(u * v > 0, dark, light)
        return np.where(inside, quarter, base[: u.shape[0], : u.shape[1]])

    img = warped(scene, w, h, to_scene)
    img = img * (1 + lit * ((np.arange(w) - cx) / w))[None, :]
    return finish(rng, img, blur, noise), (float(cx), float(cy))


def clicked(rng, truth, most=15.0):
    angle, far = rng.uniform(0, 2 * np.pi), most * np.sqrt(rng.uniform())
    return truth[0] + far * np.cos(angle), truth[1] + far * np.sin(angle)


def off(found, truth):
    return float(np.hypot(found.x - truth[0], found.y - truth[1]))


def test_the_frame_has_a_pixels_centre_at_a_half():
    """Quarters that meet between pixel 99 and 100, and between 79 and 80, meet at (100, 80): the
    frame of `observations.csv`."""
    img = np.full((160, 200), 128, np.uint8)
    img[50:80, 70:100] = img[80:110, 100:130] = 30
    img[50:80, 100:130] = img[80:110, 70:100] = 220
    img = cv2.GaussianBlur(img, (0, 0), 0.7)
    found = target.centre(img, 107.0, 73.0)
    assert found is not None and (found.x, found.y) == pytest.approx((100, 80), abs=0.05)
    assert 48 <= found.size <= 72 and found.radius > 0 and found.score > 1.3


def test_a_round_target_and_a_square_one_are_both_found():
    for round_ in (False, True):
        rng = np.random.default_rng(3)
        img, truth = drawn(rng, 60, round_=round_, turn=0.4)
        found = target.centre(img, *clicked(rng, truth))
        assert found is not None and off(found, truth) < 0.3, round_


@pytest.mark.parametrize("surround", [235, 25, 128])
def test_a_target_on_an_even_board_is_found(surround):
    """White paper, a black frame or grey board around it: not a marker's grid."""
    for size in (24, 60, 140):
        img = np.full((320, 320), surround, np.float32)
        half = size // 2
        img[160 - half : 160, 160 - half : 160] = img[160 : 160 + half, 160 : 160 + half] = 30
        img[160 - half : 160, 160 : 160 + half] = img[160 : 160 + half, 160 - half : 160] = 225
        img = finish(np.random.default_rng(size), img, 0.7, 2)
        found = target.centre(img, 165, 156)
        assert found is not None and off(found, (160, 160)) < 0.2, size


def test_of_the_targets_it_is_sure_of_nearly_all_are_right():
    """Sizes of 12 to 200 px, tilted to 65 degrees, any turn, blurred, noisy, unevenly lit."""
    errors, asked = [], 0
    for seed in range(260):
        rng = np.random.default_rng(1000 + seed)
        img, truth = drawn(
            rng,
            float(np.exp(rng.uniform(np.log(12), np.log(200)))),
            tilt=rng.uniform(0, np.radians(65)),
            turn=rng.uniform(0, np.pi),
            blur=rng.uniform(0, 2.2),
            noise=rng.uniform(0, 8),
            lit=rng.uniform(-0.5, 0.5),
            round_=bool(seed % 3 == 0),
            dark=rng.uniform(15, 80),
            light=rng.uniform(160, 245),
        )
        asked += 1
        if found := target.centre(img, *clicked(rng, truth)):
            errors.append(off(found, truth))
    errors = np.array(errors)
    print(f"sure of {len(errors)}/{asked}, within 1.5 px {np.mean(errors < 1.5):.3f},"
          f" median {np.median(errors):.3f}")  # fmt: skip
    assert len(errors) >= 0.6 * asked
    assert np.mean(errors < 1.5) >= 0.98
    assert np.median(errors) < 0.25


def test_ground_without_a_target_is_left_alone():
    taken, asked = 0, 0
    for seed in range(40):
        rng = np.random.default_rng(seed)
        img = finish(rng, ground(rng, 700, 700), rng.uniform(0, 1.2), rng.uniform(0, 5))
        for _ in range(25):
            asked += 1
            taken += target.centre(img, *rng.uniform(40, 660, 2)) is not None
    print(f"ground taken for a target: {taken}/{asked}")
    assert taken < 0.01 * asked


@pytest.mark.parametrize("square", [8, 12, 18, 30, 60])
def test_a_chessboard_is_no_target(square):
    rng = np.random.default_rng(square)
    cells = (np.indices((8, 8)).sum(0) % 2 * 190 + 30).astype(np.uint8)
    board = np.kron(cells, np.ones((square, square), np.uint8))
    img = finish(rng, np.pad(board.astype(np.float32), 60, constant_values=128), 0.6, 2)
    corners = [(60 + square * i, 60 + square * j) for i in (2, 3, 5) for j in (2, 4, 5)]
    taken = [at for at in corners if target.centre(img, *clicked(rng, at, 4))]
    assert not taken


def test_a_printed_aruco_marker_is_seldom_taken():
    words = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
    taken, asked = 0, 0
    for number in range(20):
        rng = np.random.default_rng(number)
        for cell in (10, 24):
            marker = cv2.aruco.generateImageMarker(words, number, 6 * cell)
            img = np.pad(marker.astype(np.float32), 80, constant_values=235)
            img = finish(rng, img, 0.6, 2)
            for i in range(1, 6):
                for j in range(1, 6):
                    asked += 1
                    at = (80 + cell * i, 80 + cell * j)
                    taken += target.centre(img, *clicked(rng, at, 3)) is not None
    print(f"marker corners taken for a target: {taken}/{asked}")
    # What is left is a crossing of one marker whose quarters are 1 cell by 2: as a tilted target.
    assert taken < 0.03 * asked


@pytest.mark.parametrize("thick", [3, 8, 16])
def test_a_cross_of_two_sticks_is_no_target(thick):
    for seed in range(6):
        rng = np.random.default_rng(seed)
        img = ground(rng, 300, 300)
        turn = rng.uniform(0, np.pi)
        for angle in (turn, turn + rng.uniform(1.1, 2.0)):
            end = np.array([np.cos(angle), np.sin(angle)]) * 120
            p, q = (np.array([150, 150]) + sign * end for sign in (-1, 1))
            cv2.line(img, p.astype(int).tolist(), q.astype(int).tolist(), 235.0, thick, cv2.LINE_AA)
        img = finish(rng, img, 0.6, 2)
        assert target.centre(img, *clicked(rng, (150, 150), 8)) is None


def test_a_target_cut_by_the_photographs_edge():
    errors = []
    for seed in range(40):
        rng = np.random.default_rng(seed)
        at = (rng.uniform(8, 30), rng.uniform(100, 200))
        img, truth = drawn(rng, 80, at=at, turn=rng.uniform(0, np.pi))
        if found := target.centre(img, *clicked(rng, truth, 6)):
            errors.append(off(found, truth))
    assert len(errors) >= 20 and max(errors) < 1.5


def test_a_click_anywhere_answers():
    img = np.zeros((40, 30), np.uint8)
    for x, y in ((0, 0), (30, 40), (-5, 10), (1e9, 0), (float("nan"), 3)):
        assert target.centre(img, x, y) is None
    assert target.centre(np.zeros((3, 3), np.uint8), 1, 1) is None
