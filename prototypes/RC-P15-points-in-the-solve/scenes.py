"""Made scenes with a known truth, solved the way real ones bend.

Points and cameras are made in metres; no photograph is rendered. The camera helpers are those of
tests/preview/sfm_synthetic.py, the ground with blocks is that of tests/preview/survey_scene.py.
"""

import sys
from pathlib import Path

import numpy as np
import pycolmap

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tests" / "preview"))

from sfm_synthetic import _rolled, looking
from survey_scene import BLOCKS

WIDTH, HEIGHT, FOCAL = 1600, 1200, 1300.0
NOISE_PX = 0.4
# The lens of ADR-0057's set: one radial term cannot follow it.
LENS = (-0.064, 0.051, 0.0, 0.0)
MILD = (-0.03, 0.012, 0.0, 0.0)
SCENES = ("lens", "dome", "corridor", "orbit")
TIES = 1800
CHECKS = 20


def _ground(draw, count, sx, sy):
    """survey_scene's ground and blocks, stretched to sx by sy metres, z up."""
    xy = draw.uniform(-1, 1, (count, 2)) * [sx / 2, sy / 2]
    z = np.zeros(count)
    unit = xy / [sx / 2, sy / 2] * 1.5
    for depth, x0, x1, y0, y1 in BLOCKS[1:]:
        inside = (unit[:, 0] >= x0) & (unit[:, 0] < x1) & (unit[:, 1] >= y0) & (unit[:, 1] < y1)
        z[inside] = -depth * sx / 8
    return np.c_[xy, z + draw.normal(0, sx / 2000, count)]


def _lens_scene(draw):
    """An arc in front of a facade with relief: strong enough, the lens half known."""
    points = np.c_[
        draw.uniform(-6, 6, TIES), draw.uniform(-0.8, 0.8, TIES), draw.uniform(0, 5, TIES)
    ]
    poses = []
    for i, angle in enumerate(np.linspace(-0.8, 0.8, 30)):
        eye = (11 * np.sin(angle), -11 * np.cos(angle), 2.5 + 1.2 * (i % 3 - 1))
        aim = (3 * np.sin(angle) + draw.normal(0, 0.4), 0, 2.5 + draw.normal(0, 0.4))
        poses.append(looking(eye, aim))
    return points, poses, LENS, "SIMPLE_RADIAL", None


def _dome_scene(draw):
    """A block flown straight down, 60 by 40 m from 30 m."""
    points = _ground(draw, TIES, 60, 40)
    poses = []
    for row, y in enumerate((-12.0, 0.0, 12.0)):
        xs = np.linspace(-24, 24, 12)
        for x in xs if row % 2 == 0 else xs[::-1]:
            eye = np.array([x, y, 30.0]) + draw.normal(0, 0.15, 3)
            aim = (eye[0] + draw.normal(0, 0.4), eye[1] + draw.normal(0, 0.4), 0.0)
            poses.append(looking(eye, aim, up=(0.0, 1.0, 0.0)))
    return points, poses, MILD, "SIMPLE_RADIAL", None


def _corridor_scene(draw):
    """A 30 m corridor, 3 m wide, walked looking ahead."""
    third = TIES
    along = draw.uniform(0, 34, (3, third // 2))
    left = np.c_[np.full(third // 2, -1.5), along[0], draw.uniform(0, 2.6, third // 2)]
    right = np.c_[np.full(third // 2, 1.5), along[1], draw.uniform(0, 2.6, third // 2)]
    floor = np.c_[draw.uniform(-1.5, 1.5, third // 2), along[2], np.zeros(third // 2)]
    points = np.vstack([left, right, floor])
    poses = []
    for i, y in enumerate(np.linspace(-1.5, 29, 44)):
        eye = (draw.normal(0, 0.15) + 0.35 * (-1) ** i, y, 1.5 + draw.normal(0, 0.1))
        aim = (eye[0] + (-1.2 if i % 2 else 1.2) + draw.normal(0, 0.3), y + 3.0, 1.2)
        poses.append(looking(eye, aim))
    return points, poses, LENS, "SIMPLE_RADIAL", 9.0


def _orbit_scene(draw):
    """A sound strong orbit: the lens model is the true one, every third photograph on its side."""
    points = draw.uniform(-4.0, 4.0, (TIES, 3))
    poses = []
    for i in range(30):
        angle = 2 * np.pi * i / 30
        eye = (20 * np.cos(angle), 20 * np.sin(angle), 8.0 * np.sin(3 * angle) + 2)
        pose = looking(eye, draw.uniform(-2.4, 2.4, 3))
        poses.append(_rolled(pose, np.pi / 2) if i % 3 == 0 else pose)
    return points, poses, LENS, "OPENCV", None


_MAKERS = {
    "lens": _lens_scene,
    "dome": _dome_scene,
    "corridor": _corridor_scene,
    "orbit": _orbit_scene,
}


def _chosen(draw, points, place, count):
    """Where `count` surveyed points stand: in the middle, or around the edge, by farthest-point
    sampling among the tie points' places."""
    low, high = np.percentile(points, 2, axis=0), np.percentile(points, 98, axis=0)
    half = np.maximum((high - low) / 2, 1e-6)
    out = np.abs((points - (low + high) / 2) / half)
    long = np.argsort(high - low)[-2:]
    reach = out[:, long].max(axis=1)
    pool = np.flatnonzero(reach < 0.4 if place == "middle" else (reach > 0.75) & (reach <= 1.0))
    picked = [int(draw.choice(pool))]
    while len(picked) < count:
        far = np.min(
            [np.linalg.norm(points[pool] - points[p], axis=1) for p in picked],
            axis=0,
        )
        picked.append(int(pool[np.argmax(far)]))
    return picked


class Scene:
    """One made set: its bent solve, and marks and surveyed places for points on it."""

    def __init__(self, name, seed):
        draw = np.random.default_rng([SCENES.index(name), seed])
        self.name, self.seed = name, seed
        self.points, self.poses, lens, mapped, self.reach = _MAKERS[name](draw)
        self.true = pycolmap.Camera.create_from_model_name(1, "OPENCV", FOCAL, WIDTH, HEIGHT)
        self.true.params = [*self.true.params[:4], *lens]
        self.rec = self._solved(draw, mapped)

    def _sees(self, pose, point):
        local = pose * point
        if local[2] <= 0.3 or (self.reach and local[2] > self.reach):
            return None
        if np.hypot(local[0], local[1]) > 1.2 * local[2]:
            return None
        at = self.true.img_from_cam(local)
        if at is None or not (0 < at[0] < WIDTH and 0 < at[1] < HEIGHT):
            return None
        return at

    def _solved(self, draw, mapped):
        rec = pycolmap.Reconstruction()
        start = pycolmap.Camera.create_from_model_name(1, mapped, FOCAL, WIDTH, HEIGHT)
        if mapped == "OPENCV":
            start.params = self.true.params
        rec.add_camera_with_trivial_rig(start)
        seen = [[] for _ in self.points]
        for image_id, pose in enumerate(self.poses, start=1):
            keypoints = []
            for index, point in enumerate(self.points):
                at = self._sees(pose, point)
                if at is not None:
                    seen[index].append((image_id, len(keypoints)))
                    keypoints.append(at + draw.normal(0, NOISE_PX, 2))
            image = pycolmap.Image(
                name=f"{image_id:04d}.jpg",
                keypoints=np.array(keypoints).reshape(-1, 2),
                camera_id=1,
                image_id=image_id,
            )
            rec.add_image_with_trivial_frame(image, pose)
        for point, track in zip(self.points, seen, strict=True):
            if len(track) >= 2:
                elements = [pycolmap.TrackElement(i, n) for i, n in track]
                rec.add_point3D(point, pycolmap.Track(elements=elements), np.zeros(3, np.uint8))
        options = pycolmap.BundleAdjustmentOptions()
        options.refine_principal_point = False
        options.ceres.solver_options.num_threads = 4
        pycolmap.bundle_adjustment(rec, options)
        return rec

    def survey(self, count, place, sigma, mark_px, trial=0):
        """`count` control and CHECKS check points: surveyed places (control ones with noise of
        `sigma` per axis), marks in up to eight photographs with noise of `mark_px`."""
        draw = np.random.default_rng([self.seed, count, place == "edge", trial, 7])
        visible = [
            p for p in self.points if sum(self._sees(q, p) is not None for q in self.poses) >= 3
        ]
        visible = np.array(visible)
        control = [visible[i] for i in _chosen(draw, visible, place, count)]
        check = [visible[i] for i in draw.choice(len(visible), CHECKS, replace=False)]
        surveyed, marks, truth = {}, {}, {}
        named = [(f"C{i}", p) for i, p in enumerate(control)]
        named += [(f"K{i}", p) for i, p in enumerate(check)]
        for label, point in named:
            views = [(i, self._sees(q, point)) for i, q in enumerate(self.poses, start=1)]
            views = [(i, at) for i, at in views if at is not None]
            picked = draw.permutation(len(views))[:8]
            marks[label] = [(views[k][0], views[k][1] + draw.normal(0, mark_px, 2)) for k in picked]
            truth[label] = point
            noise = draw.normal(0, sigma, 3) if label[0] == "C" else 0.0
            surveyed[label] = point + noise
        return surveyed, marks, truth, [f"C{i}" for i in range(count)]
