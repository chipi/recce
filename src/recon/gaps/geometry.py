"""Where a gap lies and where to stand for it, from what the detector already holds: the open
edge's points, a patch's samples and normals, the depth maps and the surface they made.

A place to stand is a place a person is sent to, so it is offered only where it is known to be
safe: on floor the photographs saw, reached from where a photograph was taken over floor they saw.
A diver or a drone needs no floor, only air or water seen to be empty, clear of everything."""

from __future__ import annotations

import numpy as np
from scipy.spatial import ConvexHull, QhullError, cKDTree

MOST_POINTS = 64
# Neighbours on an open edge are no farther apart than this.
CHAIN_M = 0.15
SIMPLIFY_M = 0.02
# Where to stand, tried in this order: within LiDAR's usable range.
DISTANCES_M = (1.2, 1.6, 0.8)
EYE_M = 1.4
LOW_M, HIGH_M, REACH_M = 0.5, 1.6, 2.2
CLEAR_M = 0.25
# A diver drifts and a drone's position wanders: farther from everything.
OPEN_CLEAR_M = 0.5
ON_FOOT = ("phone", "camera")
# Floor: surface facing up this steeply.
FLOOR_UP = 0.8
# How far under a photograph's position its floor can lie.
HELD_LOW_M, HELD_HIGH_M = 0.4, 2.2
# The floor under a photograph is looked for this far around it, and not asked for this close.
UNDER_M, FEET_M = 0.8, 0.35
# Along the walk: looked for in steps this long, this far around, never more than a step up or down.
STRIDE_M, COLUMN_M, STEP_M = 0.1, 0.1, 0.3
# A person standing needs floor this far to every side.
FOOTING_M = 0.25
BODY_M, BODY_CLEAR_M = 1.0, 0.15
WALKS_TRIED = 6
FREE_MARGIN_M = 0.1
NEAR_CAMERA_M = 0.3
APART_M = 0.5


def _round(points: np.ndarray) -> list[list[float]]:
    return [[round(float(v), 3) for v in p] for p in points]


def _off_line(points: np.ndarray, a: np.ndarray, b: np.ndarray) -> np.ndarray:
    ab = b - a
    t = np.clip((points - a) @ ab / max(float(ab @ ab), 1e-12), 0, 1)
    return np.linalg.norm(points - (a + t[:, None] * ab), axis=1)


def _keep(points: np.ndarray, tolerance: float) -> np.ndarray:
    """Douglas-Peucker: the points a line cannot do without."""
    keep = np.zeros(len(points), bool)
    keep[[0, -1]] = True
    spans = [(0, len(points) - 1)]
    while spans:
        lo, hi = spans.pop()
        if hi - lo < 2:
            continue
        far = _off_line(points[lo + 1 : hi], points[lo], points[hi])
        i = int(np.argmax(far))
        if far[i] > tolerance:
            keep[lo + 1 + i] = True
            spans += [(lo, lo + 1 + i), (lo + 1 + i, hi)]
    return keep


def _simplified(points: np.ndarray) -> np.ndarray:
    tolerance = SIMPLIFY_M
    out = points[_keep(points, tolerance)]
    while len(out) > MOST_POINTS:
        tolerance *= 1.5
        out = points[_keep(points, tolerance)]
    return out


def outline_edge(points: np.ndarray) -> list[list[float]] | None:
    """The open edge as a polyline: its points chained neighbour to neighbour, the longest chain
    when they fall into several."""
    left = np.ones(len(points), bool)
    chains = []
    centre = points.mean(axis=0) if len(points) else 0
    while left.any():
        open_ = np.flatnonzero(left)
        at = int(open_[np.argmax(np.linalg.norm(points[open_] - centre, axis=1))])
        left[at] = False
        chain = [at]
        # From one end, then from the other: a chain started midway grows both ways.
        for _ in range(2):
            while left.any():
                open_ = np.flatnonzero(left)
                d = np.linalg.norm(points[open_] - points[chain[-1]], axis=1)
                i = int(np.argmin(d))
                if d[i] > CHAIN_M:
                    break
                left[open_[i]] = False
                chain.append(int(open_[i]))
            chain.reverse()
        chains.append(chain)
    longest = max(chains, key=len, default=[])
    if len(longest) < 3:
        return None
    return _round(_simplified(points[longest]))


def outline_region(points: np.ndarray) -> list[list[float]] | None:
    """A patch is only a set of samples: its convex outline on the plane fitted to them."""
    if len(points) < 3:
        return None
    centre = points.mean(axis=0)
    _, _, axes = np.linalg.svd(points - centre, full_matrices=False)
    flat = (points - centre) @ axes[:2].T
    try:
        ring = flat[ConvexHull(flat).vertices]
    except QhullError:  # all on one line
        return None
    closed = centre + np.vstack([ring, ring[:1]]) @ axes[:2]
    return _round(_simplified(closed)[:-1])


class Scene:
    """What is known of the space: the surface's samples and normals, the depth maps that saw
    them, and whom the places are for."""

    def __init__(
        self, samples: np.ndarray, normals: np.ndarray, views: list, mode: str = "phone"
    ) -> None:
        self.tree = cKDTree(samples)
        self.views, self.on_foot = views, mode in ON_FOOT
        self.rot = np.array([v.world_to_cam[:3, :3] for v in views])
        self.trans = np.array([v.world_to_cam[:3, 3] for v in views])
        self.k = np.array([v.k for v in views])
        self.centres = -np.einsum("vij,vi->vj", self.rot, self.trans)
        floor = samples[normals[:, 2] > FLOOR_UP]
        self.floor_z = floor[:, 2]
        self.floor = cKDTree(floor[:, :2]) if len(floor) else None
        self._stood: list[tuple[np.ndarray, float]] | None = None

    def _floors(self, xy: np.ndarray, radius: float) -> np.ndarray:
        if self.floor is None:
            return np.zeros(0)
        return self.floor_z[self.floor.query_ball_point(xy, radius)]

    def _level(self, xy: np.ndarray, level: float) -> float | None:
        """The floor at `xy` a step from `level` at most; None over a drop or where unseen."""
        near = self._floors(xy, COLUMN_M)
        near = near[np.abs(near - level) <= STEP_M]
        return float(near[np.argmin(np.abs(near - level))]) if len(near) else None

    def _grounded(self) -> list[tuple[np.ndarray, float]]:
        """The photographs' positions that have floor under them, with its height."""
        if self._stood is None:
            self._stood = []
            for c in self.centres:
                below = self._floors(c[:2], UNDER_M)
                below = below[(below >= c[2] - HELD_HIGH_M) & (below <= c[2] - HELD_LOW_M)]
                if len(below):
                    self._stood.append((c[:2], float(below.min())))
        return self._stood

    def _walk(self, start: np.ndarray, level: float, end: np.ndarray) -> float | None:
        """The floor's height at `end`, when floor seen leads there from `start` with nothing
        in a person's way."""
        length = float(np.linalg.norm(end - start))
        far = np.minimum(np.arange(STRIDE_M, length + STRIDE_M, STRIDE_M), length)
        xy = start + far[:, None] * (end - start) / max(length, 1e-9)
        under = self.floor.query_ball_point(xy, COLUMN_M)
        feet = []
        for distance, near in zip(far, under, strict=True):
            z = self.floor_z[near]
            z = z[np.abs(z - level) <= STEP_M]
            if len(z):
                level = float(z[np.argmin(np.abs(z - level))])
            elif distance > FEET_M:
                return None
            feet.append(level + BODY_M)
        ahead = far > FEET_M
        if ahead.any():
            body = np.c_[xy[ahead], np.array(feet)[ahead]]
            if self.tree.query(body)[0].min() < BODY_CLEAR_M:
                return None
        return level

    def footing(self, p: np.ndarray) -> float | None:
        """The floor's height where a person would stand under `p`, when there is a way there."""
        stood = sorted(self._grounded(), key=lambda s: float(np.linalg.norm(s[0] - p[:2])))
        for start, level in stood[:WALKS_TRIED]:
            found = self._walk(start, level, p[:2])
            if found is None:
                continue
            around = FOOTING_M * np.array([[1, 0], [-1, 0], [0, 1], [0, -1]])
            near_start = np.linalg.norm(p[:2] - start) <= FEET_M
            if near_start or all(self._level(p[:2] + d, found) is not None for d in around):
                return found
        return None

    def free(self, p: np.ndarray) -> bool:
        """A photograph was taken near here, or one saw through here to something farther."""
        if np.linalg.norm(self.centres - p, axis=1).min() < NEAR_CAMERA_M:
            return True
        cam = self.rot @ p + self.trans
        z = cam[:, 2]
        front = z > 1e-3
        depth_of = np.where(front, z, 1.0)
        u = np.round(self.k[:, 0, 0] * cam[:, 0] / depth_of + self.k[:, 0, 2]).astype(int)
        v = np.round(self.k[:, 1, 1] * cam[:, 1] / depth_of + self.k[:, 1, 2]).astype(int)
        for i in np.flatnonzero(front):
            h, w = self.views[i].depth_m.shape
            if 0 <= u[i] < w and 0 <= v[i] < h:
                if self.views[i].depth_m[v[i], u[i]] > z[i] + FREE_MARGIN_M:
                    return True
        return False

    def stands(self, p: np.ndarray, at: np.ndarray) -> bool:
        """In known air, clear of the surface, with nothing between it and `at`."""
        if self.tree.query(p)[0] < (CLEAR_M if self.on_foot else OPEN_CLEAR_M):
            return False
        length = float(np.linalg.norm(at - p))
        if length < CLEAR_M * 2:
            return False
        along = np.arange(0.0, length - CLEAR_M, 0.04) / length
        if self.tree.query(p + along[:, None] * (at - p))[0].min() < 0.04:
            return False
        return self.free(p)

    def placed(self, p: np.ndarray, at: np.ndarray, normal: np.ndarray) -> np.ndarray | None:
        """`p` as somebody would be there: on foot, over floor, at the gap's height when that can
        be reached and else as a person stands; None where nobody can be sent."""
        if not self.on_foot:
            return p
        floor = self.footing(p)
        if floor is None:
            return None
        h = float(at[2]) - floor
        if abs(normal[2]) > 0.7 or h > REACH_M:
            stand = EYE_M
        else:
            stand = min(max(h, LOW_M), HIGH_M)
        return np.array([p[0], p[1], floor + stand])


def _unit(v: np.ndarray) -> np.ndarray | None:
    length = float(np.linalg.norm(v))
    return v / length if length > 1e-6 else None


def _ways(kind: str, n: np.ndarray, onward: np.ndarray | None) -> list[np.ndarray]:
    """Directions from the gap to try, best first: left and right of it, on the side seen."""
    side = _unit(np.cross([0.0, 0.0, 1.0], n))
    side = np.array([1.0, 0.0, 0.0]) if side is None else side
    if kind == "grazing":
        ways = [n, n + 0.3 * side, n - 0.3 * side]
    elif kind == "far":
        ways = [n, n + 0.5 * side, n - 0.5 * side]
    else:
        ways = [n + 0.6 * side, n - 0.6 * side, n]
    if onward is not None and (o := _unit(onward - (onward @ n) * n)) is not None:
        # Past the edge first: from either side of it, then straight on.
        ways = [o + n + 0.6 * side, o + n - 0.6 * side, o + n, o + 0.4 * n, *ways]
    return ways


def viewpoints(
    scene: Scene,
    kind: str,
    at: np.ndarray,
    normals: np.ndarray,
    onward: np.ndarray | None = None,
) -> list[dict]:
    """Up to two places to stand and look at `at`. `normals` are the surface's around it, which
    face the air the photographs saw; `onward` is where an open edge's surface would continue."""
    if not len(normals):
        return []
    n = normals.mean(axis=0)
    if np.linalg.norm(n) < 0.3:  # both faces of something thin: no side to choose
        return []
    n = _unit(n)
    out: list[dict] = []
    for way in _ways(kind, n, onward):
        way = _unit(way)
        if way is None:
            continue
        for distance in DISTANCES_M:
            p = scene.placed(at + distance * way, at, n)
            if p is None or any(np.linalg.norm(p - np.array(v["position"])) < APART_M for v in out):
                continue
            if not scene.stands(p, at):
                continue
            out.append(
                {
                    "position": _round([p])[0],
                    "look_at": [round(float(v), 4) for v in at],
                    "distance_m": round(float(np.linalg.norm(p - at)), 2),
                }
            )
            break
        if len(out) == 2:
            break
    return out
