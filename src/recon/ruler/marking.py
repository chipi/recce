"""A point marked by hand in the photographs: where the marks put it, which of them disagrees,
and where to look for it next.

A mark is (photograph, (x, y)): a fractional pixel of the photograph at its full size, the origin
at the top left corner, as in the observations file of `control_points`. Positions are in the
model's own units. Nothing here takes a surveyed position: a guide made from the answer would pull
the marks towards it, and the marks could then not check the model."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import numpy as np
import pycolmap

from recon.ruler.control_points import LEAST_ANGLE_DEG, View, triangulate
from recon.ruler.load import Camera

# A mark is named when it lies farther from where the others put it than both of these: the floor
# in pixels, and this many times what the others are off among themselves.
FLAG_PX = 3.0
FLAG_TIMES = 3.0
# The share of true positions a search ring is meant to hold, and its least radius in pixels.
RING_SHARE = 0.95
RING_FLOOR_PX = 8.0
# Vertices of a guide line: the lens bends it, so two ends alone would miss by several pixels.
LINE_VERTICES = 129
_LINE_SAMPLES = 4001
_BORDER_SAMPLES = 33

Mark = tuple[str, Sequence[float]]
Pixel = tuple[float, float]


class MarkError(ValueError):
    """The marks, or what they are asked of, cannot be used; the message says why."""


@dataclass(frozen=True)
class Shot:
    """One placed photograph: its camera from `cameras.json`, the lens the pass solved
    (`photo.Photographs.lens`) and its full size (`control_points.full_size`)."""

    camera: Camera
    lens: pycolmap.Camera
    size: tuple[int, int]


@dataclass(frozen=True)
class Position:
    """`point` is None when the marks give none, and `why` says why. `covariance` is that of
    `point` for `noise_px` of standard deviation on each pixel coordinate of each mark."""

    point: np.ndarray | None
    why: str | None
    residuals: dict[str, float]
    angle_deg: float | None
    covariance: np.ndarray | None
    noise_px: float

    @property
    def spread(self) -> float | None:
        """The root mean square distance to expect between `point` and the truth."""
        return None if self.covariance is None else float(np.sqrt(np.trace(self.covariance)))


@dataclass(frozen=True)
class LeftOut:
    """`distances` in pixels between each mark and the position the other marks give; None where
    they give none. `why` says what could not be judged."""

    distances: dict[str, float | None]
    flagged: tuple[str, ...]
    why: str | None


@dataclass(frozen=True)
class Guide:
    """Where to look in another photograph: a `line` (its first and last vertex are its ends), or
    a ring of `radius_px` about `centre`; neither, and `why`."""

    line: tuple[Pixel, ...] | None = None
    centre: Pixel | None = None
    radius_px: float | None = None
    why: str | None = None


@dataclass(frozen=True)
class Offer:
    """A photograph to mark next: where the point should be, and the widest angle with it."""

    photograph: str
    pixel: Pixel
    angle_deg: float
    gain_deg: float


def _shot(shots: Mapping[str, Shot], name: str) -> Shot:
    if name not in shots:
        raise MarkError(f"{name!r} is no placed photograph")
    return shots[name]


def _noise(noise_px: float) -> float:
    if not (np.isfinite(noise_px) and noise_px > 0):
        raise MarkError("the pixel noise is not a positive number")
    return float(noise_px)


def _inside(pixel: np.ndarray, size: tuple[int, int]) -> bool:
    return bool((pixel >= 0).all() and (pixel <= np.array(size)).all())


def _views(marks: Sequence[Mark], shots: Mapping[str, Shot]) -> dict[str, View]:
    found: dict[str, View] = {}
    for name, value in marks:
        shot = _shot(shots, name)
        if name in found:
            raise MarkError(f"{name!r} is marked twice")
        try:
            pixel = np.array(value, float)
        except (TypeError, ValueError):
            raise MarkError(f"the mark in {name!r} is no pixel position") from None
        if pixel.shape != (2,) or not np.isfinite(pixel).all():
            raise MarkError(f"the mark in {name!r} is no pixel position")
        if not _inside(pixel, shot.size):
            raise MarkError(f"the mark in {name!r} is outside the photograph")
        view = View(shot.camera, shot.lens, shot.size, pixel)
        if not np.isfinite(view.ray()).all():
            raise MarkError(f"the lens gives no ray for the mark in {name!r}")
        found[name] = view
    return found


def _between(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.degrees(np.arctan2(np.linalg.norm(np.cross(a, b)), a @ b)))


def _lines(angle: float) -> float:
    """Rays that run against one another fix a depth no better than rays that run together."""
    return min(angle, 180.0 - angle)


def _angles(rays: Sequence[np.ndarray]) -> np.ndarray:
    """`_between` of every ray with every other, as one array: pair by pair, many marks cost
    seconds."""
    a = np.array(rays)
    across = np.linalg.norm(np.cross(a[:, None], a[None, :]), axis=-1)
    return np.degrees(np.arctan2(across, a @ a.T))


def _solve(views: list[View]) -> tuple[np.ndarray | None, str | None]:
    if len(views) < 2:
        return None, "marked in fewer than two photographs"
    angles = _angles([v.ray() for v in views])
    if np.minimum(angles, 180.0 - angles).max() < LEAST_ANGLE_DEG:
        return None, "its rays are nearly parallel"
    found = triangulate(views)
    return (None, found) if isinstance(found, str) else (found[0], None)


def _slope(view: View, point: np.ndarray) -> np.ndarray:
    """Pixels per model unit, 2 x 3, at `point`."""
    step = 1e-6 * float(np.linalg.norm(point - view.camera.position))
    return np.column_stack(
        [(view.off(point + d) - view.off(point - d)) / (2 * step) for d in step * np.eye(3)]
    )


def position(marks: Sequence[Mark], shots: Mapping[str, Shot], noise_px: float = 1.0) -> Position:
    """The point the marks give, with what is needed to say how well they fix it."""
    noise_px = _noise(noise_px)
    views = _views(marks, shots)
    rays = [v.ray() for v in views.values()]
    angle = float(_angles(rays).max()) if len(rays) > 1 else None
    point, why = _solve(list(views.values()))
    if point is None:
        return Position(None, why, {}, angle, None, noise_px)
    slopes = np.vstack([_slope(v, point) for v in views.values()])
    covariance = noise_px**2 * np.linalg.pinv(slopes.T @ slopes)
    residuals = {n: float(np.linalg.norm(v.off(point))) for n, v in views.items()}
    return Position(point, None, residuals, angle, covariance, noise_px)


def left_out(marks: Sequence[Mark], shots: Mapping[str, Shot]) -> LeftOut:
    """A wrong mark pulls the fit towards itself and hides in its own residual, so each is held
    against a position made without it, and against how well that position suits the others."""
    views = _views(marks, shots)
    if len(views) < 3:
        why = (
            "with two photographs a wrong mark along the line of sight cannot be seen; mark a third"
            if len(views) == 2
            else "marked in fewer than two photographs"
        )
        return LeftOut(dict.fromkeys(views), (), why)
    distances: dict[str, float | None] = {}
    flagged: list[tuple[float, str]] = []
    for name, view in views.items():
        rest = [v for n, v in views.items() if n != name]
        point, _ = _solve(rest)
        pixel = None if point is None else view.projected(point)[1]
        if pixel is None:
            distances[name] = None
            continue
        distances[name] = float(np.linalg.norm(pixel - view.pixel))
        others = float(np.median([np.linalg.norm(v.off(point)) for v in rest]))
        if distances[name] > max(FLAG_PX, FLAG_TIMES * others):
            flagged.append((others, name))
    why = None
    if len(flagged) > 1:
        why = "these marks disagree, and which of them is wrong is not certain"
    elif None in distances.values():
        why = "not every mark can be judged: the others give no position for it"
    # First the mark without which the others agree best.
    return LeftOut(distances, tuple(n for _, n in sorted(flagged)), why)


def _pair(pixel: np.ndarray) -> Pixel:
    return float(pixel[0]), float(pixel[1])


def _projector(shot: Shot) -> View:
    return View(shot.camera, shot.lens, shot.size, np.zeros(2))


def _field(view: View) -> tuple[np.ndarray, np.ndarray] | None:
    """The least and greatest normalised coordinates the frame reaches."""
    width, height = view.size
    across, down = (np.linspace(0, side, _BORDER_SAMPLES) for side in (width, height))
    border = np.vstack(
        [np.column_stack([across, np.full_like(across, y)]) for y in (0, height)]
        + [np.column_stack([np.full_like(down, x), down]) for x in (0, width)]
    )
    at = np.asarray(view.lens.cam_from_img(border * view.to_working))[:, :2]
    at = at[np.isfinite(at).all(axis=1)]
    if not len(at):
        return None
    low, high = at.min(axis=0), at.max(axis=0)
    margin = 0.01 * (high - low)
    return low - margin, high + margin


def _ray_line(source: View, target: View) -> Guide:
    """The ray of `source`'s mark as `target` sees it. In `target`'s axes (1 - s) * centre +
    s * direction, for s from 0 to 1, is the whole ray, up to a factor that projection drops."""
    turn = target.camera.rotation
    start = (source.camera.position - target.camera.position) @ turn
    start = start / max(np.linalg.norm(start), 1.0)
    end = source.ray() @ turn
    field = _field(target)
    if field is None:
        return Guide(why="the lens gives no field of view")
    (x0, y0), (x1, y1) = field
    sides = np.array([[0, 0, -1], [1, 0, -x1], [-1, 0, x0], [0, 1, -y1], [0, -1, y0]], float)
    at_start, at_end = sides @ start, sides @ end
    at_start[0] += 1e-9  # in front of the camera, not merely not behind it
    at_end[0] += 1e-9
    first, last = 0.0, 1.0
    for a, b in zip(at_start, at_end, strict=True):
        if a > 0 and b > 0:
            first, last = 1.0, 0.0
        elif a > 0:
            first = max(first, a / (a - b))
        elif b > 0:
            last = min(last, a / (a - b))
    outside = Guide(why="the line of the mark does not cross this photograph")
    if not first < last:
        return outside
    ends = [(1 - s) * start + s * end for s in (first, last)]
    a, b = (p[:2] / p[2] for p in ends)
    at = a + np.linspace(0, 1, _LINE_SAMPLES)[:, None] * (b - a)
    pixels = np.asarray(target.lens.img_from_cam(np.column_stack([at, np.ones(len(at))])))
    pixels = pixels / target.to_working
    seen = np.isfinite(pixels).all(axis=1)
    seen &= (pixels >= 0).all(axis=1) & (pixels <= np.array(target.size)).all(axis=1)
    edges = np.flatnonzero(np.diff(np.concatenate([[0], seen.view(np.int8), [0]])))
    if not len(edges):
        return outside
    low, high = max(edges.reshape(-1, 2), key=lambda run: run[1] - run[0])
    line = pixels[low:high]
    if np.linalg.norm(np.ptp(line, axis=0)) < 1:
        return Guide(why="the mark's ray points straight at this camera: it shows as a dot")
    picked = np.unique(np.linspace(0, len(line) - 1, LINE_VERTICES).round().astype(int))
    return Guide(line=tuple(_pair(p) for p in line[picked]))


def guide(
    marks: Sequence[Mark], shots: Mapping[str, Shot], photograph: str, noise_px: float = 1.0
) -> Guide:
    """Where this point's own marks say to look in `photograph`: a line from one mark, a ring from
    two or more."""
    return guides(marks, shots, [photograph], noise_px)[photograph]


def guides(
    marks: Sequence[Mark],
    shots: Mapping[str, Shot],
    photographs: Sequence[str],
    noise_px: float = 1.0,
) -> dict[str, Guide]:
    """`guide` for each of `photographs`, with the point's position found once."""
    noise_px = _noise(noise_px)
    views = _views(marks, shots)
    targets = {name: _projector(_shot(shots, name)) for name in photographs}
    if not views:
        return dict.fromkeys(targets, Guide(why="not marked yet"))
    if len(views) == 1:
        source = next(iter(views.values()))
        marked = Guide(why="it is marked in this photograph")
        return {
            name: marked if name in views else _ray_line(source, target)
            for name, target in targets.items()
        }
    found = position(marks, shots, noise_px)
    return {name: _ring(found, target) for name, target in targets.items()}


def _ring(found: Position, target: View) -> Guide:
    if found.point is None:
        return Guide(why=found.why)
    front, pixel = target.projected(found.point)
    if not front:
        return Guide(why="the point is behind this camera")
    if pixel is None or not _inside(pixel, target.size):
        return Guide(why="the point is outside this photograph")
    slope = _slope(target, found.point)
    widest = float(np.linalg.eigvalsh(slope @ found.covariance @ slope.T)[-1])
    # The radius that holds RING_SHARE of a round normal spread as wide as the widest axis.
    radius = np.sqrt(-2 * np.log(1 - RING_SHARE) * max(widest, 0.0))
    return Guide(centre=_pair(pixel), radius_px=float(max(radius, RING_FLOOR_PX)))


def offers(marks: Sequence[Mark], shots: Mapping[str, Shot]) -> tuple[Offer, ...]:
    """The unmarked photographs that hold the point, those that would fix its depth best first;
    among those that widen nothing, the one farthest from any mark. Empty without a position."""
    views = _views(marks, shots)
    point, _ = _solve(list(views.values()))
    if point is None:
        return ()

    def towards(camera: Camera) -> np.ndarray:
        ray = point - camera.position
        return ray / np.linalg.norm(ray)

    marked = [towards(v.camera) for v in views.values()]
    angles = _angles(marked)
    now = float(np.minimum(angles, 180.0 - angles).max())
    found = []
    for name, shot in shots.items():
        if name in views:
            continue
        pixel = _projector(shot).projected(point)[1]
        if pixel is None or not _inside(pixel, shot.size):
            continue
        ray = towards(shot.camera)
        angles = [_between(ray, m) for m in marked]
        widest = max(now, *(_lines(a) for a in angles))
        offer = Offer(name, _pair(pixel), widest, widest - now)
        found.append((-offer.gain_deg, -min(_lines(a) for a in angles), name, offer))
    return tuple(f[-1] for f in sorted(found, key=lambda f: f[:3]))


def pixel_size(at: np.ndarray, shot: Shot) -> float | None:
    """Model units that one pixel of the full size covers at `at`, a position in the model; None
    behind the camera. With the model's size known, this says what a pixel is worth."""
    point = np.array(at, float)
    if point.shape != (3,) or not np.isfinite(point).all():
        raise MarkError("the position is not three numbers")
    ray = point - shot.camera.position
    if not ray @ shot.camera.rotation[:, 2] > 0:
        return None
    focal = np.array([shot.lens.focal_length_x, shot.lens.focal_length_y])
    per_working = np.array([shot.lens.width, shot.lens.height]) / np.array(shot.size)
    return float(np.linalg.norm(ray) / (focal / per_working).mean())
