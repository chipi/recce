"""Where a gap lies and where to stand for it, from what the detector already holds: the open
edge's points, a patch's samples and normals, the depth maps and the surface they made."""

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
    """What is known of the space: the surface's samples and the depth maps that saw them."""

    def __init__(self, samples: np.ndarray, views: list, floor_z: float | None) -> None:
        self.tree = cKDTree(samples)
        self.views, self.floor_z = views, floor_z
        self.rot = np.array([v.world_to_cam[:3, :3] for v in views])
        self.trans = np.array([v.world_to_cam[:3, 3] for v in views])
        self.k = np.array([v.k for v in views])
        self.centres = -np.einsum("vij,vi->vj", self.rot, self.trans)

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
        if self.tree.query(p)[0] < CLEAR_M:
            return False
        length = float(np.linalg.norm(at - p))
        if length < CLEAR_M * 2:
            return False
        along = np.arange(0.0, length - CLEAR_M, 0.04) / length
        if self.tree.query(p + along[:, None] * (at - p))[0].min() < 0.04:
            return False
        return self.free(p)

    def _height(self, p: np.ndarray, at: np.ndarray, normal: np.ndarray) -> np.ndarray:
        """At the gap's height when that can be reached, else as a person stands."""
        if self.floor_z is None:
            return p
        h = float(at[2]) - self.floor_z
        if abs(normal[2]) > 0.7 or h > REACH_M:
            stand = EYE_M
        else:
            stand = min(max(h, LOW_M), HIGH_M)
        return np.array([p[0], p[1], self.floor_z + stand])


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
            p = scene._height(at + distance * way, at, n)
            if any(np.linalg.norm(p - np.array(v["position"])) < APART_M for v in out):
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
