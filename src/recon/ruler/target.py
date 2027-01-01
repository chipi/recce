"""The exact centre of a printed quartered target (black and white in four quarters) near a rough
click, from the photograph's pixels alone (ADR-0053). It takes no survey, no label, no other mark
and no camera. It answers only where it is sure; elsewhere the person's click stands.

Pixels are the project's: the origin at the top left corner of the top left pixel, so a pixel's
centre is at .5, as in `observations.csv`.

    python -m recon.ruler.target photograph.jpg X Y
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import cv2
import numpy as np

# How far from the click the centre is looked for, in pixels.
REACH = 20
# The radii the quartered pattern is scored at.
RADII = (6, 9, 14, 20)
# A quartered target equals itself turned by half (+1) and its negative turned by a quarter (-1):
# the difference of the two is 2 for a perfect one.
LIMIT = 1.3
# The longest quarter border that is followed: a target 240 px across.
FARTHEST = 120
# How much of the photograph about the click is looked at.
WINDOW = REACH + FARTHEST + 16

_ANGLES = 128
# The least difference of the dark and the light quarters, in grey levels.
_CONTRAST = 30.0


@dataclass(frozen=True)
class Found:
    """`radius` is the scale the pattern was scored at; `size` how far the target's borders run,
    about the side of a square target or the diameter of a round one."""

    x: float
    y: float
    score: float
    radius: float
    size: float


def centre(gray: np.ndarray, x: float, y: float) -> Found | None:
    """The target's centre within `REACH` of (x, y), or None where that is not certain."""
    return _judged(gray, x, y)[0]


def _judged(gray: np.ndarray, x: float, y: float) -> tuple[Found | None, str]:
    """`centre`, and which rule refused where it did: for measuring the rules."""
    height, width = gray.shape
    if not (math.isfinite(x) and math.isfinite(y) and 0 <= x <= width and 0 <= y <= height):
        return None, "outside"
    left, top = max(0, int(x) - WINDOW), max(0, int(y) - WINDOW)
    part = gray[top : int(y) + WINDOW + 1, left : int(x) + WINDOW + 1]
    if min(part.shape) < 12:
        return None, "small"
    found, why = _judge(part.astype(np.float32), x - left, y - top)
    if found is None:
        return None, why
    at = Found(found.x + left, found.y + top, found.score, found.radius, found.size)
    return at, why


def _judge(img: np.ndarray, x: float, y: float) -> tuple[Found | None, str]:
    maps = [_score_map(img, x, y, r) for r in RADII]
    # Of all scales, the best; the best place in its map.
    r, scores = max(zip(RADII, maps, strict=True), key=lambda m: m[1].max())
    row, col = np.unravel_index(np.argmax(scores), scores.shape)
    score = float(scores[row, col])
    if not score > LIMIT:
        return None, "score"
    rows, cols = np.ogrid[: scores.shape[0], : scores.shape[1]]
    apart = np.hypot(rows - row, cols - col) > max(4.0, 0.5 * r)
    if apart.any() and scores[apart].max() > max(LIMIT - 0.2, score - 0.25):
        return None, "second"
    at = (x + col - REACH, y + row - REACH)
    corner = _corner(img, at, r)
    if corner is None or math.dist(corner, (x, y)) > REACH:
        return None, "corner"
    lines = _lines(img, corner, r)
    if lines is None:
        return None, "quarters"
    crossing, ways, levels = lines
    if math.dist(crossing, corner) > 1.0:
        return None, "lines"
    arms = [_arm(img, np.array(corner), way) for way in ways]
    size = _size(arms)
    if size is None:
        return None, "outline"
    if _in_a_grid(img, corner, ways, [length for length, _ in arms], levels):
        return None, "grid"
    return Found(float(corner[0]), float(corner[1]), score, float(r), size), "found"


def _score_map(img: np.ndarray, x: float, y: float, r: int) -> np.ndarray:
    """Over every whole-pixel step within `REACH` of (x, y): four turned rings of samples,
    compared as a correlation, so that no template is needed."""
    half_side = REACH + r + 2
    patch = cv2.getRectSubPix(
        img, (2 * half_side + 1, 2 * half_side + 1), (float(x) - 0.5, float(y) - 0.5)
    )
    n = 2 * REACH + 1
    steps = [
        (round(q * r * math.cos(t)), round(q * r * math.sin(t)))
        for q in (0.35, 0.6, 0.85, 1.0)
        for t in np.arange(0, math.pi / 2, math.pi / 16)
    ]

    def shifted(dx: int, dy: int) -> np.ndarray:
        top, left = half_side - REACH + dy, half_side - REACH + dx
        return patch[top : top + n, left : left + n]

    turned = np.stack(
        [[shifted(dx, dy), shifted(-dy, dx), shifted(-dx, -dy), shifted(dy, -dx)]
         for dx, dy in steps]
    )  # fmt: skip
    mean = turned.mean((0, 1))
    spread = turned.std((0, 1)) + 4
    a, b, c, d = (turned[:, i] - mean for i in range(4))
    halves = ((a * c + b * d) / 2).mean(0)
    quarters = ((a * b + c * d + b * c + d * a) / 4).mean(0)
    return (halves - quarters) / spread**2


def _corner(img: np.ndarray, at: tuple[float, float], r: int) -> tuple[float, float] | None:
    """`at` refined to where the edges about it cross, to a fraction of a pixel."""
    side = max(3, int(r * 0.6))
    if min(img.shape) < 2 * side + 6:
        return None
    start = np.array([[[at[0] - 0.5, at[1] - 0.5]]], np.float32)
    stop = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 60, 0.005)
    got = cv2.cornerSubPix(img, start, (side, side), (-1, -1), stop)[0, 0]
    found = (float(got[0]) + 0.5, float(got[1]) + 0.5)
    inside = 0 <= found[0] <= img.shape[1] and 0 <= found[1] <= img.shape[0]
    return found if inside and math.dist(found, at) <= 2.5 else None


def _sample(img: np.ndarray, xs: np.ndarray, ys: np.ndarray) -> np.ndarray:
    """Bilinear samples at points of the project's frame."""
    return cv2.remap(
        img,
        (xs - 0.5).astype(np.float32),
        (ys - 0.5).astype(np.float32),
        cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_REPLICATE,
    )


def _ring(img: np.ndarray, at: tuple[float, float], radius: float) -> tuple | None:
    """The four places a circle about `at` goes from dark to light and back, as angles, with the
    dark and light levels; None where it is not four even quarters."""
    angle = np.arange(_ANGLES) * 2 * math.pi / _ANGLES
    values = _sample(
        img, at[0] + radius * np.cos(angle)[None], at[1] + radius * np.sin(angle)[None]
    )[0]
    low, high = np.percentile(values, (10, 90))
    if high - low < _CONTRAST:
        return None
    mid = (low + high) / 2
    light = values > mid
    changes = np.flatnonzero(light != np.roll(light, -1))
    if len(changes) != 4:
        return None
    crossings = []
    for i in changes:
        a, b = values[i], values[(i + 1) % _ANGLES]
        crossings.append((i + (mid - a) / (b - a)) * 2 * math.pi / _ANGLES)
    # Each quarter is even: away from its borders a dark one is dark and a light one light.
    levels, uneven = [], []
    for k in range(4):
        first, last = changes[k] + 1, changes[(k + 1) % 4] + (_ANGLES if k == 3 else 0)
        quarter = values[np.arange(first, last + 1) % _ANGLES]
        if len(quarter) < 8:
            return None
        inner = quarter[len(quarter) // 4 : len(quarter) - len(quarter) // 4]
        levels.append(float(np.median(inner)))
        uneven.append(float(inner.std()))
    contrast = abs(levels[0] + levels[2] - levels[1] - levels[3]) / 2
    if (
        contrast < _CONTRAST
        or max(uneven) > 0.3 * contrast
        or abs(levels[0] - levels[2]) > 0.45 * contrast
        or abs(levels[1] - levels[3]) > 0.45 * contrast
    ):
        return None
    pair = (levels[0] + levels[2]) / 2, (levels[1] + levels[3]) / 2
    return np.array(crossings), (min(pair), max(pair))


def _numbered(crossings: np.ndarray, first: np.ndarray) -> np.ndarray:
    """`crossings` started at the one nearest `first`'s start."""

    def apart(k: int) -> float:
        return float(np.abs(np.angle(np.exp(1j * (np.roll(crossings, k) - first)))).sum())

    return np.roll(crossings, min(range(4), key=apart))


def _lines(img: np.ndarray, at: tuple[float, float], r: int) -> tuple | None:
    """The two straight lines the quarters' borders make, over circles of several sizes: where
    they cross, and the four ways out along them. None where the borders are not two lines, or
    the four quarters do not hold at two thirds of the circles."""
    height, width = img.shape
    edge = min(at[0], at[1], width - at[0], height - at[1])
    largest = min(float(r), max(edge, 5.0))
    radii = np.linspace(min(3.0, largest / 2), largest, 8)
    points: list[list[np.ndarray]] = [[], []]
    levels = []
    first = None
    held = 0
    for radius in radii:
        found = _ring(img, at, float(radius))
        if found is None:
            continue
        crossings = found[0]
        levels.append(found[1])
        if first is None:
            first = crossings
        # Number the crossings as the first circle did.
        crossings = _numbered(crossings, first)
        held += 1
        for i, angle in enumerate(crossings):
            step = np.array([math.cos(angle), math.sin(angle)]) * radius
            points[i % 2].append(np.array(at) + step)
    if held < 5:
        return None
    fitted = []
    for of in points:
        cloud = np.array(of)
        mean = cloud.mean(0)
        _, spread, axes = np.linalg.svd(cloud - mean)
        if spread[1] / math.sqrt(len(cloud)) > max(0.6, 0.05 * largest):
            return None
        fitted.append((mean, axes[0]))
    (p, u), (q, v) = fitted
    cross = u[0] * v[1] - u[1] * v[0]
    if abs(cross) < math.sin(math.radians(28)):
        return None
    t = ((q - p)[0] * v[1] - (q - p)[1] * v[0]) / cross
    return tuple(p + t * u), (u, -u, v, -v), tuple(np.median(levels, axis=0))


def _arm(img: np.ndarray, at: np.ndarray, way: np.ndarray) -> tuple[float | None, bool]:
    """Along one quarter border from the centre: how far it runs, None where the photograph ends
    first, and whether the quarters swap farther out, as a chessboard's do."""
    height, width = img.shape
    t = np.arange(3.0, FARTHEST + 1)
    on = at + t[:, None] * way
    aside = np.array([-way[1], way[0]]) * 2.0
    inside = (on[:, 0] > 2) & (on[:, 1] > 2) & (on[:, 0] < width - 2) & (on[:, 1] < height - 2)
    t = t[: len(t) if inside.all() else int(np.argmin(inside))]
    if len(t) < 4:
        return None, False
    on = on[: len(t)]
    one = _sample(img, (on + aside)[None, :, 0], (on + aside)[None, :, 1])[0]
    other = _sample(img, (on - aside)[None, :, 0], (on - aside)[None, :, 1])[0]
    step = one - other
    strength = float(np.median(step[:4]))
    if abs(strength) < _CONTRAST / 2:
        return 3.0, False
    step = step / strength
    gone = step < 0.4
    # The first place from which it stays gone for three pixels.
    ends = np.flatnonzero(gone[:-2] & gone[1:-1] & gone[2:])
    if not len(ends):
        return (None if len(t) < FARTHEST - 2 else float(FARTHEST)), False
    end = int(ends[0])
    beyond = step[end : 2 * end + 8] < -0.5
    swapped = int(beyond.sum()) >= max(3, end // 3)
    return float(t[end]), swapped


def _size(arms: list[tuple[float | None, bool]]) -> float | None:
    """The target's size from how far its four borders run. None where they are not a target's:
    opposite borders of very different lengths, or quarters that repeat farther out."""
    if sum(swapped for _, swapped in arms) >= 2:
        return None
    for (one, _), (other, _) in (arms[0:2], arms[2:4]):
        # A border the photograph cuts says nothing.
        if one is not None and other is not None and max(one, other) > 1.5 * min(one, other) + 2.5:
            return None
    known = [length for length, _ in arms if length is not None]
    if not known or float(np.median(known)) < 4:
        return None
    return float(2 * np.median(known))


def _in_a_grid(
    img: np.ndarray, at: tuple[float, float], ways: tuple, lengths: list, levels: tuple
) -> bool:
    """Whether the crossing stands among black and white cells of its own size, as a corner inside
    a printed marker does: a target's surroundings are not even cells of both its colours."""
    known = [length for length in lengths if length is not None]
    usual = float(np.median(known))
    u, v = ways[0], ways[2]
    long_u = [lengths[i] or usual for i in (0, 1)]
    long_v = [lengths[i] or usual for i in (2, 3)]
    dark, light = levels
    near = 0.22 * (light - dark)
    spots = np.linspace(-0.25, 0.25, 4)
    height, width = img.shape
    count = [0, 0]
    for i in (-1.5, -0.5, 0.5, 1.5):
        for j in (-1.5, -0.5, 0.5, 1.5):
            if abs(i) < 1 and abs(j) < 1:
                continue
            a = (i + spots)[:, None] * long_u[i < 0]
            b = (j + spots)[None, :] * long_v[j < 0]
            xs = at[0] + a * u[0] + b * v[0]
            ys = at[1] + a * u[1] + b * v[1]
            if xs.min() < 0 or ys.min() < 0 or xs.max() > width or ys.max() > height:
                continue
            cell = _sample(img, xs, ys)
            if cell.std() < near:
                level = float(np.median(cell))
                count[0] += abs(level - dark) < 1.5 * near
                count[1] += abs(level - light) < 1.5 * near
    return min(count) >= 2


def _main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="A quartered target's centre in a photograph.")
    parser.add_argument("photograph")
    parser.add_argument("x", type=float)
    parser.add_argument("y", type=float)
    args = parser.parse_args(argv)
    gray = cv2.imread(args.photograph, cv2.IMREAD_GRAYSCALE)
    if gray is None:
        print("the photograph cannot be read")
        return 2
    found, why = _judged(gray, args.x, args.y)
    if found is None:
        print(f"not sure: {why}")
        return 1
    print(
        f"x {found.x:.2f} y {found.y:.2f} score {found.score:.2f}"
        f" radius {found.radius:g} size {found.size:.0f}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
