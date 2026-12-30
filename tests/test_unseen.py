"""The side never photographed (recon.unseen), on made-up sets: what goes round a subject, and
what must never be taken to."""

import math

import numpy as np

from recon import unseen


def camera(position, toward) -> dict:
    """A level-held camera at `position` that looks at `toward`."""
    forward = np.subtract(toward, position).astype(float)
    forward /= np.linalg.norm(forward)
    right = np.cross(forward, [0.0, 0.0, 1.0])
    if np.linalg.norm(right) < 1e-6:
        right = np.array([1.0, 0.0, 0.0])
    right /= np.linalg.norm(right)
    down = np.cross(forward, right)
    return {
        "position": [float(v) for v in position],
        "rotation": np.column_stack([right, down, forward]).tolist(),
        "width": 4000,
        "height": 3000,
        "fx": 3000.0,
    }


def on_circle(angle: float, radius: float = 4.0, z: float = 2.0) -> list[float]:
    return [radius * math.cos(math.radians(angle)), radius * math.sin(math.radians(angle)), z]


def around(angles, radius: float = 4.0, z: float = 2.0) -> list[dict]:
    return [camera(on_circle(a, radius, z), (0, 0, 0)) for a in angles]


def subject(count: int = 400) -> list[list[float]]:
    rng = np.random.default_rng(1)
    return rng.uniform((-1, -1, -0.5), (1, 1, 0.5), (count, 3)).tolist()


def side_of(cameras, points=None):
    return unseen.side(unseen.ring(cameras, subject() if points is None else points))


def test_a_subject_walked_all_round_has_no_side_left_out():
    assert side_of(around(range(0, 360, 12))) is None


def test_a_wide_gap_is_found_with_the_photographs_at_its_edges():
    cameras = around(range(0, 241, 12))
    width, first, other = side_of(cameras)
    assert math.isclose(width, 120, abs_tol=1)
    assert (first, other) == (20, 0)
    found = unseen.ring(cameras, subject())
    assert np.allclose(found.centre, (0, 0, 0), atol=0.05) and math.isclose(found.radius, 4)
    assert math.isclose(found.step, 12, abs_tol=0.5) and math.isclose(found.level, 2)


def test_a_narrow_gap_is_seen_from_its_edges():
    assert side_of(around(range(0, 301, 12))) is None


def test_a_few_coarse_steps_all_round_are_no_gap():
    assert side_of(around(range(0, 360, 36))) is None


def test_a_second_ring_covers_what_the_first_left_out():
    low = around(range(0, 241, 12), z=1.0)
    assert side_of(low + around(range(180, 421, 12), z=3.0)) is None
    width, *_ = side_of(low + around(range(0, 241, 12), z=3.0))
    assert math.isclose(width, 120, abs_tol=1)


def test_a_wall_photographed_side_by_side_is_no_side():
    cameras = [camera((x, -4, 1.5), (x, 0, 1.5)) for x in np.arange(-5, 5, 0.5)]
    wall = [[x, 0, z] for x in np.arange(-5, 5, 0.2) for z in np.arange(0, 3, 0.2)]
    assert side_of(cameras, wall) is None


def test_a_facade_taken_from_an_arc_never_meant_to_go_round():
    assert side_of(around(range(225, 316, 6))) is None


def test_a_room_looked_at_from_its_middle_is_no_side():
    cameras = [camera((0, 0, 1.5), on_circle(a, 3, 1.5)) for a in range(0, 241, 12)]
    assert side_of(cameras) is None
    walked = [camera(on_circle(a, 1, 1.5), on_circle(a, 4, 1.5)) for a in range(0, 241, 12)]
    assert side_of(walked) is None


def test_a_room_photographed_across_has_nothing_in_its_middle():
    walls = [on_circle(a, 5, z) for a in range(0, 360, 3) for z in (0, 1, 2)]
    assert side_of(around(range(0, 241, 12)), walls) is None


def test_a_flight_straight_down_is_no_side():
    cameras = [
        camera((x, y, 50), (x, y + 1, 0)) for x in range(-20, 21, 10) for y in range(-20, 21, 5)
    ]
    assert side_of(cameras, []) is None


def test_cameras_in_an_upright_plane_are_not_taken_to_go_round():
    cameras = [camera((4 * math.cos(a), 0.3, 4 * math.sin(a)), (0, 0, 0)) for a in
               np.radians(range(-30, 211, 12))]  # fmt: skip
    assert side_of(cameras) is None


def test_a_handful_of_photographs_says_nothing():
    assert unseen.ring(around(range(0, 200, 40)), subject()) is None


def test_something_at_eye_height_in_the_gap_stands_there_and_a_table_does_not():
    found = unseen.ring(around(range(0, 241, 12)), subject())
    wall = [on_circle(a, 3.5, z) for a in range(250, 351, 2) for z in np.arange(0, 3, 0.1)]
    low = [on_circle(a, 3.5, z) for a in range(250, 351, 2) for z in np.arange(-0.5, 1, 0.1)]
    assert unseen.standing(found, wall + subject(), 240, 120)
    assert not unseen.standing(found, low + subject(), 240, 120)
    assert not unseen.standing(found, subject(), 240, 120)
    assert not unseen.standing(found, [], 240, 120)
