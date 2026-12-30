"""`sfm.upright_rotation` on synthetic camera paths, each seen in an arbitrary model frame."""

import numpy as np
import pytest
from scipy.spatial.transform import Rotation

from recon import sfm

UP = np.array([0.0, 0.0, 1.0])


def camera(forward, image_up=UP, roll=0.0):
    """World-to-camera rows (right, down, forward) of a camera held level, then rolled."""
    f = forward / np.linalg.norm(forward)
    x = np.cross(f, image_up)
    x /= np.linalg.norm(x)
    y = np.cross(f, x)
    c, s = np.cos(np.radians(roll)), np.sin(np.radians(roll))
    return np.stack([c * x + s * y, -s * x + c * y, f])


def orbit(rng, rolls, arc=360.0, tilt=25.0, radius=4.0):
    cams, centres = [], []
    for az, roll in zip(np.radians(np.linspace(0, arc, len(rolls), endpoint=False)), rolls,
                        strict=True):  # fmt: skip
        height = radius * np.tan(np.radians(tilt)) + rng.normal(0, 0.05)
        c = np.array([radius * np.cos(az), radius * np.sin(az), height])
        cams.append(camera(-c, roll=roll + rng.normal(0, 3)))
        centres.append(c)
    return cams, centres


def survey(rng, alternate=True, pitch=0.0, rows=4, per_row=10):
    """A drone's lawnmower grid: legs along +-x, image up along the heading."""
    cams, centres = [], []
    for row in range(rows):
        heading = np.array([1.0, 0, 0]) * (-1 if alternate and row % 2 else 1)
        for i in range(per_row):
            c = np.array([i * 5.0, row * 8.0, 60 + rng.normal(0, 0.3)])
            p = np.radians(pitch)
            fwd = np.array([np.sin(p), 0, -np.cos(p)]) + rng.normal(0, 0.02, 3)
            cams.append(camera(fwd, image_up=heading))
            centres.append(c)
    return cams, centres


def rolled_90(rng):
    rolls = np.where(rng.random(48) < 0.6, 90.0, 0.0)
    return orbit(rng, rolls)


def rolled_90_on_an_arc(rng):
    rolls = np.where(rng.random(48) < 0.6, 90.0, 0.0)
    return orbit(rng, rolls, arc=140)


def wall_walk(rng):
    centres = [np.array([i * 0.5, rng.normal(0, 0.03), 1.6 + rng.normal(0, 0.03)])
               for i in range(20)]  # fmt: skip
    return [camera(np.array([0.0, 1, 0]) + rng.normal(0, 0.02, 3)) for _ in centres], centres


def narrow_arc(rng):
    return orbit(rng, np.zeros(10), arc=25, tilt=35)


def held_every_which_way(rng, n=75, arc=360.0):
    """Round a table by hand: heights, tilts and rolls all differ, more rolled than level."""
    cams, centres = [], []
    for az in np.radians(np.linspace(0, arc, n, endpoint=False)):
        tilt = np.radians(rng.uniform(15, 65))
        c = 4 * np.array([np.cos(az) * np.cos(tilt), np.sin(az) * np.cos(tilt), np.sin(tilt)])
        cams.append(camera(-c, roll=rng.normal(0, 30)))
        centres.append(c)
    return cams, centres


def relief(rng, n=18):
    """A relief on a wall, the camera level and carried up and down in front of it: the level line
    along the wall is as square to every photograph's side axis or up axis as the vertical is."""
    cams, centres = [], []
    for i in range(n):
        a = np.radians(rng.uniform(35, 75)) * (1 if i % 3 else 0)
        side = rng.choice([-1, 1])
        c = np.array([side * np.sin(a) * 2, -np.cos(a) * 2, 0.0]) if i % 2 else (
            np.array([0.0, -np.cos(a) * 2, np.sin(a) * 2]))  # fmt: skip
        c = c + rng.normal(0, 0.01, 3)
        cams.append(camera(-c, roll=rng.normal(0, 1.5)))
        centres.append(c)
    return cams, centres


CASES = {
    "level orbit": lambda rng: orbit(rng, np.zeros(36), tilt=0),
    "60% rolled 90": rolled_90,
    "nadir lawnmower": survey,
    "random roll sd 40": lambda rng: orbit(rng, rng.normal(0, 40, 48)),
    "60% rolled 90 on an arc": rolled_90_on_an_arc,
    "lawnmower, one heading": lambda rng: survey(rng, alternate=False),
    "oblique survey": lambda rng: survey(rng, pitch=40),
    "a relief on a wall": relief,
    "held every which way round a table": held_every_which_way,
    "held every which way, two thirds of the way round": lambda rng: held_every_which_way(
        rng, 150, 240
    ),
}
# Nothing in these tells a level camera from a pitched one.
UNDECIDABLE = {"a walk along a wall": wall_walk, "a narrow arc": narrow_arc}


def error(case, seed):
    rng = np.random.default_rng(seed)
    cams, centres = (CASES | UNDECIDABLE)[case](rng)
    world = Rotation.random(random_state=seed).as_matrix()  # model = world @ scene
    rotations = [r @ world.T for r in cams]
    turn, info = sfm.upright_rotation(rotations, np.array(centres) @ world.T)
    if not info["determined"]:
        assert np.allclose(turn, np.eye(3))
        return None
    got = turn @ (world @ UP)
    return float(np.degrees(np.arccos(np.clip(got[2], -1, 1))))


@pytest.mark.parametrize("case", list(CASES))
def test_up_is_found_or_said_to_be_unknown(case):
    errors = [error(case, seed) for seed in range(20)]
    found = [e for e in errors if e is not None]
    assert len(found) >= 15, f"{case}: determined in only {len(found)} of 20"
    assert np.median(found) < 5, f"{case}: median error {np.median(found):.1f} degrees"
    assert np.max(found) < 25, f"{case}: worst error {np.max(found):.1f} degrees"


@pytest.mark.parametrize("case", list(UNDECIDABLE))
def test_an_undecidable_vertical_is_right_or_not_claimed(case):
    for seed in range(20):
        found = error(case, seed)
        assert found is None or found < 10, f"{case} seed {seed}: {found:.1f} degrees"


def test_cameras_rolled_every_which_way_along_one_line_are_not_guessed():
    rng = np.random.default_rng(0)
    cams = [camera(np.array([0.0, 1, 0]), roll=rng.uniform(-180, 180)) for _ in range(12)]
    turn, info = sfm.upright_rotation(cams, np.array([[i, 0.0, 0] for i in range(12)]))
    assert not info["determined"] and np.allclose(turn, np.eye(3))
