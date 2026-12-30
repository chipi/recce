"""The side of a subject that was never photographed, from the cameras alone: what the
photographs look at together, the directions they were taken from seen from above, and the widest
gap between those (recon.next_pass words it).

Only a set that clearly goes round a subject has such a side. A wall, a room seen from inside and a
flight straight down have none, and each limit below keeps one of them out."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

# Fewer photographs than this say nothing of where a person meant to walk.
FEW = 8
# A photograph steeper than this looks down (or up) at the subject and stands on no side of it.
STEEP_DEG = 70.0
# With a smaller share of photographs looking sideways, the set is a flight straight down.
SIDEWAYS_SHARE = 0.6
# Under this the lines of sight are so nearly parallel that they meet nowhere: a wall, a facade.
MEETING = 0.12
# A photograph looks inwards that holds the common place in its width; a lens is taken to be no
# narrower and no wider than these half angles.
HALF_VIEW_DEG = (20.0, 40.0)
# This share of the photographs looks inwards in a set that goes round something.
INWARD_SHARE = 0.55
# A photograph closer to the middle than this share of the ring stands above it, on no side.
OVER = 0.3
# A subject stands in the middle: at least this share of the sparse points lies nearer the middle
# than CORE of the ring. A room photographed across has its points at the walls.
CORE = 0.6
CORE_SHARE = 0.15
# Less of the circle than this was never meant to go round.
COVERED_DEG = 150.0
# A narrower gap is seen at a slant from its two edges.
GAP_DEG = 75.0
# A gap is also this many of the person's own steps: sparse sets have wide steps everywhere.
GAP_STEPS = 3.0
# Cameras walked round something lie nearer level than upright. A plane of them whose normal is
# this flat is a sweep over the top, or a model whose vertical was taken wrongly.
EDGE = 0.17
# ... which only a set that lies in a plane can say.
PLANAR = 0.5
# What stands where the person would: sparse points at the cameras' height, between these shares
# of the ring from the middle, in this share of the gap's directions.
STANDING = (0.7, 1.0)
# ... from a little under that height up: tables and chairs stand lower and are walked round.
AT_HEIGHT = (-0.1, 0.4)
STANDING_SHARE = 0.4
BIN_DEG = 10.0
BIN_POINTS = (5, 0.001)  # at least so many, and so large a share of all points
# The step a photograph is asked at, however coarse or fine the person's own was.
STEP_DEG = (10.0, 20.0)


@dataclass
class Ring:
    """What the cameras alone say of a set, whether or not it has a side left out."""

    sideways: float  # share of photographs that are not steep
    meeting: float  # 0 parallel lines of sight, 0.5 all round
    inward: float = 0.0  # share of the sideways ones, not over the middle, that look inwards
    core: float | None = None  # share of the sparse points near the middle
    centre: tuple[float, float, float] | None = None
    radius: float = 0.0
    azimuths: np.ndarray | None = None  # degrees, of `members`
    members: tuple[int, ...] = ()  # indices into the cameras: those that look inwards
    step: float = 0.0  # degrees, between a photograph and the next one taken
    level: float = 1.0  # height the cameras walked at
    on_edge: bool = False

    def gap(self) -> tuple[float, int, int]:
        """The widest gap in degrees, and the cameras at its first and its other edge."""
        order = np.argsort(self.azimuths)
        ordered = self.azimuths[order]
        steps = np.diff(np.append(ordered, ordered[0] + 360))
        at = int(np.argmax(steps))
        first, other = order[at], order[(at + 1) % len(order)]
        return float(steps[at]), self.members[first], self.members[other]


def _meet(p: np.ndarray, f: np.ndarray) -> tuple[np.ndarray, float]:
    """The point of the plane nearest to the lines of sight from `p` along `f` that have it ahead,
    a line far from the others counting little; and how far from parallel they are."""
    across = np.eye(2) - f[:, :, None] * f[:, None, :]
    weight = np.ones(len(p))
    centre, meeting = p.mean(axis=0), 0.0
    for _ in range(12):
        total = weight.sum()
        if not total > 0:
            break
        normal = (weight[:, None, None] * across).sum(axis=0) / total
        meeting = float(np.linalg.eigvalsh(normal)[0])
        if meeting < 1e-6:
            break
        pull = (weight[:, None] * np.einsum("nij,nj->ni", across, p)).sum(axis=0) / total
        centre = np.linalg.solve(normal, pull)
        to = centre - p
        off = np.linalg.norm(np.einsum("nij,nj->ni", across, to), axis=1)
        scale = 0.25 * float(np.median(np.linalg.norm(to, axis=1))) or 1.0
        weight = np.where((to * f).sum(axis=1) > 0, 1 / (1 + (off / scale) ** 2), 0.0)
    return centre, meeting


def ring(cameras: Sequence[dict], points: Sequence[Sequence[float]] = ()) -> Ring | None:
    """What the cameras, in the order the photographs were taken, say; `points` are the pass's
    sparse ones. None for too few."""
    if len(cameras) < FEW:
        return None
    position = np.array([c["position"] for c in cameras], float)
    forward = np.array([[row[2] for row in c["rotation"]] for c in cameras], float)
    level = np.abs(forward[:, 2]) < math.sin(math.radians(STEEP_DEG))
    sideways = float(level.mean())
    if level.sum() < FEW:
        return Ring(sideways, 0.0)
    flat = forward[:, :2] / np.maximum(np.linalg.norm(forward[:, :2], axis=1), 1e-9)[:, None]
    middle, meeting = _meet(position[level, :2], flat[level])
    if meeting < 1e-6:
        return Ring(sideways, meeting)
    out = position[:, :2] - middle
    away = np.linalg.norm(out, axis=1)
    radius = float(np.median(away[level]))
    half = np.array(
        [
            np.clip(
                math.degrees(math.atan(0.5 * max(c["width"], c["height"]) / c["fx"])),
                *HALF_VIEW_DEG,
            )
            for c in cameras
        ]
    )
    towards = -(out * flat).sum(axis=1) / np.maximum(away, 1e-9)
    beside = level & (away >= OVER * radius)
    looks = beside & (towards >= np.cos(np.radians(half)))
    found = Ring(sideways, meeting, float(looks.sum() / max(beside.sum(), 1)), radius=radius)
    if looks.sum() < FEW:
        return found
    found.members = tuple(int(i) for i in np.flatnonzero(looks))
    found.azimuths = np.degrees(np.arctan2(out[looks, 1], out[looks, 0])) % 360
    found.radius = float(np.median(away[looks]))
    # Where the lines of sight pass the middle, for its height.
    reach = away[looks] / np.maximum(np.linalg.norm(forward[looks, :2], axis=1), 1e-9)
    height = float(np.median(position[looks, 2] + reach * forward[looks, 2]))
    found.centre = (float(middle[0]), float(middle[1]), height)
    found.level = float(np.median(position[looks, 2]))
    spread, axes = np.linalg.eigh(np.cov(position[looks].T))
    found.on_edge = bool(spread[0] < PLANAR * spread[1] and abs(axes[2, 0]) < EDGE)
    turned = np.abs((np.diff(found.azimuths) + 180) % 360 - 180)
    turned = turned[turned > 1.0]
    found.step = float(np.median(turned)) if len(turned) else 0.0
    if len(points):
        near = np.linalg.norm(np.array([p[:2] for p in points], float) - middle, axis=1)
        found.core = float((near < CORE * found.radius).mean())
    return found


def goes_round(found: Ring) -> bool:
    """Whether the photographs clearly go round a subject and cover a good part of the circle."""
    if found.sideways < SIDEWAYS_SHARE or found.meeting < MEETING or found.on_edge:
        return False
    if found.centre is None or found.inward < INWARD_SHARE:
        return False
    if found.core is not None and found.core < CORE_SHARE:
        return False
    return 360 - found.gap()[0] >= COVERED_DEG


def side(found: Ring | None) -> tuple[float, int, int] | None:
    """The side left out: the gap in degrees and the cameras at its edges; None where the set has
    none or never meant to go round."""
    if found is None or not goes_round(found):
        return None
    width, first, other = found.gap()
    if width < max(GAP_DEG, GAP_STEPS * found.step):
        return None
    return width, first, other


def standing(found: Ring, points: Sequence[Sequence[float]], from_deg: float, width: float) -> bool:
    """Whether the points show something standing where one would stand to photograph the gap.
    No points there says nothing: a plain wall has none."""
    if not len(points):
        return False
    out = np.array([p[:3] for p in points], float) - found.centre
    away = np.hypot(out[:, 0], out[:, 1]) / found.radius
    height = (out[:, 2] + found.centre[2] - found.level) / found.radius
    at = (np.degrees(np.arctan2(out[:, 1], out[:, 0])) - from_deg) % 360
    # The edges of the gap are where the person did stand.
    near = (away >= STANDING[0]) & (away <= STANDING[1])
    near &= (height >= AT_HEIGHT[0]) & (height <= AT_HEIGHT[1])
    near &= (at > BIN_DEG) & (at < width - BIN_DEG)
    bins = max(1, int((width - 2 * BIN_DEG) // BIN_DEG))
    held = np.histogram(at[near], bins=bins, range=(BIN_DEG, width - BIN_DEG))[0]
    least = max(BIN_POINTS[0], BIN_POINTS[1] * len(points))
    return bool((held >= least).mean() >= STANDING_SHARE)
