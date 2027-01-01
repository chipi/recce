"""What a set of photographs does and does not determine (ADR-0010).

A low reprojection error says a model agrees with the photographs, not that the photographs allow
only that model. Three things are asked of them here: whether there is any baseline (else no
depth), whether the focal length is held by anything but the solver's start, and whether each
camera's lens centre (principal point) is told (ADR-0041), and with it the full distortion of a
camera mapped with one radial term (ADR-0057).
"""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pycolmap

from recon.stages.camera_meta import FEW_PHOTOGRAPHS

# Matching pairs with fewer verified matches than this are not asked.
MIN_MATCHES = 30
_MATCHES_ASKED = 200
# A pair is explained by turning alone when three in four of its matches land within this of where
# a pure rotation puts them: 2 px, or 0.2% of the long side. On the synthetic scenes
# (tests/preview/survey_scene.py, 1000 px) turning alone leaves 0.5 to 1.4 px, the narrowest
# baseline measured 2.6 px and above (2026-12-26).
ROTATION_PX = 2.0
ROTATION_SHARE_OF_SIDE = 0.002
# Matches that move less than this between two photographs: the same picture.
STILL_PX = 0.5
# The focal lengths and the radial distortions a rotation is tried with, about the file's focal
# length where it names one, else about the long side.
_NEAR_PRIOR = np.geomspace(1 / 1.6, 1.6, 11)
_ANY = np.geomspace(0.4, 2.0, 21)
_DISTORTION = (0.0, -0.2, -0.1, -0.05, 0.05, 0.1, 0.2)
_PAIRS_TO_CHOOSE_BY = 40
# Camera centres closer together than this share of the distance to what they see: one spot.
SPREAD_OF_DEPTH = 0.02

# The focal length test. A bounded number of points, so that the figures mean much the same for a
# set of twelve photographs and of a thousand (a long set's sample is larger: SAMPLE_PER_PHOTO).
MAX_TEST_POINTS = 5000
FOCAL_FACTORS = (0.8, 1.25)
# The reprojection error must rise by this share when the focal length is held 20% short or 25%
# long. Straight-down grid: 0%; the same with 1 to 2 degrees of tilt: 5% and 10%, focal right
# within 1%; tilted 9 degrees: 270%. Turned on one spot: 1 to 2%, focal 33% off.
MIN_RISE = 0.03
# The bundle adjustment's own uncertainty of the focal length, per pixel of noise, as a share of
# it: straight-down grid: none (singular) or 114% over uneven ground; 1 to 2 degrees of tilt: 3.5%.
MAX_RELATIVE_STD = 0.05
# Holding the file's focal length may not fit this much worse than leaving it free.
PRIOR_MAX_RISE = 0.2
# A point behind a camera scores about 1e154 px, one nearly in its plane anything up to that: one of
# them is the whole mean. A point whose error is longer than the picture's long side is taken for
# one and left out of both sides of a comparison. A first guess: on the ETH3D sets at 1600 px, held
# wrong, a few points in 150,000 scored 300 to 1400 px and are counted.
# A re-fit that leaves out more than this share of the points has lost its way, with nearly all of
# them behind the cameras, and measures nothing. A first guess, between what was seen: at most 0.5%
# in a re-fit of the ETH3D sets, 98% in a collapse on a made-up scene (2026-12-28).
REFIT_MAX_BEHIND = 0.05
# Points behind a camera with the file's focal length held and not with it free, as a share of all:
# above this the file's does not fit, whatever the others say. A first guess.
PRIOR_MAX_BEHIND = 0.01
# Where the covariance is singular, photographs with fewer of the test's points than this are left
# out of it: where one was taken from has six unknowns, which a few points, most seen by two
# photographs, need not hold. A first guess with room: on a 143 photograph set, photographs with 3
# to 8 sampled points made it singular, and leaving out those under 6, 10 or 20 each gave a
# covariance in 20 of 20 samples (9 of 20 with none left out, 2026-12-28).
POSE_POINTS = 10
# Each photograph keeps this many of its points in the test's sample. Drawn from all the points
# alike, 5,000 of Listening station's 135,627 left photographs of its 424 with none: the covariance
# was singular, and a focal length that four passes repeated to 0.05% read undetermined.
SAMPLE_PER_PHOTO = 30
# A camera with fewer photographs than this share of the model's does not decide the set's state.
MAJOR_SHARE, MAJOR_IMAGES = 0.1, 3

# When a camera's principal point is freed (ADR-0041). The deviation and the shift are shares of
# the photograph's long side. Measured 2026-12-30: a full ETH3D set's deviation was at most
# 0.00045, a made-up weak one's (a flight straight down, a walk along or into a wall, an arc) at
# least 0.003. Of parts of the sets under 0.001, a model of 8 photographs or more was at worst
# 1.25 times further from the truth for it, one of 3 to 5 up to 1.9 times. A camera of 1 to 6
# photographs in a larger model was never further for it, and nearer than with it held whole: the
# count is the model's, not the camera's. The furthest a freed centre moved was 0.0058; the limit
# is a guard past that.
CENTRE_MIN_PHOTOS = 8
CENTRE_MAX_STD = 0.001
CENTRE_MAX_SHIFT = 0.02
# Iterations and gradient tolerance of the mapper's global adjustment.
_AS_THE_MAPPER = (50, 1.0)
# When a camera mapped with one radial term is given OPENCV in that adjustment (ADR-0057): only
# where its centre is told too, as tangential terms and the centre stand in for each other. 320
# made-up models (2027-01-01): of those so accepted, none was more than 1.12 times further from
# the truth than without it. The limit is on the standard deviation of the distortion at the
# corners and edge middles, as a share of the long side: 90 of 96 accepted were at most 0.005. Of
# the rest, four (0.0051, 12 photographs) gained 0.2 mm at most and two (0.08, 0.17) had their
# corners extrapolated.
UPGRADE_MAX_STD = 0.005
# Up to this many photographs the adjustment is solved directly; past 1,000 the adjuster's own
# choice is iterative, which on 1,294 photographs had not ended after 30 minutes where the direct
# one took 4 (5 GB). Past this many, a dense factor alone would pass 7 GB.
_DIRECT_UP_TO = 5000


@dataclass
class Lens:
    """What is known of a photograph's lens before mapping: its focal length in pixels from the
    file (None when unsaid) and whether it is a fisheye."""

    focal_px: float | None
    fisheye: bool
    long_side: int


@dataclass
class Pair:
    a: str
    b: str
    p: np.ndarray  # matched pixels from the image centre, in a
    q: np.ndarray  # and in b


def _pairs(db_path: Path) -> list[Pair]:
    rng = np.random.default_rng(0)
    db = pycolmap.Database.open(db_path)
    try:
        images = {i.image_id: i for i in db.read_all_images()}
        cameras = {c.camera_id: c for c in db.read_all_cameras()}
        points: dict[int, np.ndarray] = {}

        def centred(image_id: int) -> np.ndarray:
            if image_id not in points:
                camera = cameras[images[image_id].camera_id]
                xy = db.read_keypoints(image_id)[:, :2].astype(float)
                points[image_id] = xy - [camera.width / 2, camera.height / 2]
            return points[image_id]

        found = []
        # One pair's matches at a time: every pair's of a large set do not fit in memory.
        for pair_id, count in zip(*db.read_two_view_geometry_num_inliers(), strict=True):
            if count < MIN_MATCHES:
                continue
            a, b = pycolmap.pair_id_to_image_pair(pair_id)
            matches = np.asarray(db.read_two_view_geometry(a, b).inlier_matches)
            if len(matches) > _MATCHES_ASKED:
                matches = matches[rng.choice(len(matches), _MATCHES_ASKED, replace=False)]
            found.append(
                Pair(
                    images[a].name,
                    images[b].name,
                    centred(a)[matches[:, 0]],
                    centred(b)[matches[:, 1]],
                )
            )
        return found
    finally:
        db.close()


def _turn_residual(pair: Pair, a: Lens, b: Lens, factor: float, distortion: float) -> float:
    """The 75th percentile, in pixels, of what the best pure rotation leaves of the pair's
    matches with both focal lengths `factor` times their start."""

    def rays(xy: np.ndarray, lens: Lens) -> tuple[np.ndarray, np.ndarray, float]:
        focal = factor * (lens.focal_px or lens.long_side * (0.5 if lens.fisheye else 1.0))
        if lens.fisheye:  # equidistant: the angle from the axis goes with the radius
            radius = np.linalg.norm(xy, axis=1)
            angle = radius / focal
            unit = xy / np.maximum(radius, 1e-9)[:, None]
            found = np.c_[unit * np.sin(angle)[:, None], np.cos(angle)]
            return found, xy, focal
        flat = xy / (1 + distortion * np.sum((xy / lens.long_side) ** 2, axis=1))[:, None]
        found = np.c_[flat / focal, np.ones(len(flat))]
        return found / np.linalg.norm(found, axis=1)[:, None], flat, focal

    x, _, _ = rays(pair.p, a)
    y, seen, focal = rays(pair.q, b)
    u, _, vt = np.linalg.svd(y.T @ x)
    rotation = u @ np.diag([1.0, 1.0, np.linalg.det(u @ vt)]) @ vt
    z = x @ rotation.T
    if b.fisheye:
        angle = np.arccos(np.clip(z[:, 2], -1, 1))
        unit = z[:, :2] / np.maximum(np.linalg.norm(z[:, :2], axis=1), 1e-12)[:, None]
        at = unit * (focal * angle)[:, None]
    else:
        at = z[:, :2] / np.maximum(z[:, 2:], 1e-6) * focal
    return float(np.percentile(np.linalg.norm(at - seen, axis=1), 75))


def turning_pairs(db_path: Path, lenses: dict[str, Lens]) -> dict:
    """The matched pairs in `db_path`: `turning` (explained by a rotation alone), `moving` (they
    are not: there is a baseline), and `still` (every turning pair shows the same picture)."""
    pairs = _pairs(db_path)
    if not pairs:
        return {"turning": set(), "moving": set(), "still": False}
    named = all(lenses[n].focal_px for p in pairs for n in (p.a, p.b))
    pinhole = not any(lens.fisheye for lens in lenses.values())
    factors = _NEAR_PRIOR if named else _ANY

    def residual(pair: Pair, factor: float, distortion: float) -> float:
        return _turn_residual(pair, lenses[pair.a], lenses[pair.b], factor, distortion)

    def limit(pair: Pair) -> float:
        return max(ROTATION_PX, ROTATION_SHARE_OF_SIDE * lenses[pair.a].long_side)

    # One focal length and distortion for the set, chosen by the pairs most like turning.
    likely = sorted(pairs, key=lambda p: residual(p, 1.0, 0.0))[:_PAIRS_TO_CHOOSE_BY]

    def score(choice: tuple[float, float]) -> tuple[int, float]:
        left = [residual(p, *choice) for p in likely]
        return sum(r < limit(p) for r, p in zip(left, likely, strict=True)), -float(np.median(left))

    choices = [(f, d) for f in factors for d in (_DISTORTION if pinhole else (0.0,))]
    best = max(choices, key=score)
    turning = {(p.a, p.b) for p in pairs if residual(p, *best) < limit(p)}
    moving = {(p.a, p.b) for p in pairs} - turning
    still = all(
        np.median(np.linalg.norm(p.p - p.q, axis=1)) < STILL_PX
        for p in pairs
        if (p.a, p.b) in turning
    )
    return {"turning": turning, "moving": moving, "still": bool(turning) and still}


def _components(pairs: set[tuple[str, str]]) -> list[set[str]]:
    group: dict[str, set[str]] = {}
    for a, b in pairs:
        joined = group.get(a, {a}) | group.get(b, {b})
        for name in joined:
            group[name] = joined
    return list({id(g): g for g in group.values()}.values())


def refuse_without_baseline(found: dict) -> None:
    """Raises when no three photographs are linked by any baseline and most of those that matched
    only turned."""
    turning, moving = found["turning"], found["moving"]
    if any(len(group) >= 3 for group in _components(moving)):
        return
    seen = {name for pair in turning | moving for name in pair}
    largest = max((len(g) for g in _components(turning)), default=0)
    if largest < max(3, len(seen) / 2):
        return
    if found["still"] and not moving:
        raise ValueError("These photographs are the same picture: move between photographs.")
    raise ValueError(
        "These photographs were taken from one spot: move between photographs so the model has"
        " depth."
    )


def one_spot(found: dict) -> list[str]:
    """The photographs that only turn among themselves: three or more, with no baseline to any
    other. Those of a panorama that also match across a baseline are not among them."""
    moved = {name for pair in found["moving"] for name in pair}
    return sorted(
        name
        for group in _components(found["turning"])
        if len(group) >= 3 and not group & moved
        for name in group
    )


def centres_in_one_spot(rec: pycolmap.Reconstruction) -> bool:
    """Whether the model's cameras sit within `SPREAD_OF_DEPTH` of one another, as their distance
    to what they see goes."""
    ids = sorted(rec.reg_image_ids())
    centres = np.array([rec.image(i).projection_center() for i in ids])
    spread = float(np.sqrt(np.mean(np.sum((centres - centres.mean(axis=0)) ** 2, axis=1))))
    xyz = np.array([p.xyz for p in rec.points3D.values()])
    if not len(xyz):
        return False
    depth = float(np.median(np.linalg.norm(xyz - centres.mean(axis=0), axis=1)))
    return spread < SPREAD_OF_DEPTH * depth


# the focal length


def _copy(rec: pycolmap.Reconstruction, folder: Path) -> pycolmap.Reconstruction:
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    rec.write(folder)
    return pycolmap.Reconstruction(folder)


def _adjuster(
    rec: pycolmap.Reconstruction,
    focal: bool,
    threads: int,
    held_lenses: tuple[int, ...] = (),
    centre: bool = False,
    stop: tuple[int, float] | None = None,
):
    options = pycolmap.BundleAdjustmentOptions()
    options.refine_focal_length = focal
    options.refine_principal_point = centre
    solver = options.ceres.solver_options
    solver.num_threads = threads
    if stop:
        solver.max_num_iterations, solver.gradient_tolerance = stop
        options.ceres.max_num_images_direct_sparse_cpu_solver = _DIRECT_UP_TO
    config = pycolmap.BundleAdjustmentConfig()
    for image_id in rec.reg_image_ids():
        config.add_image(image_id)
    for camera_id in held_lenses:
        config.set_constant_cam_intrinsics(camera_id)
    config.fix_gauge(pycolmap.BundleAdjustmentGauge.THREE_POINTS)
    return pycolmap.create_default_ceres_bundle_adjuster(options, config, rec)


def _errors(rec: pycolmap.Reconstruction) -> dict[int, float]:
    rec.update_point_3d_errors()
    return {i: point.error for i, point in rec.points3D.items()}


def _behind(errors: dict[int, float], rec: pycolmap.Reconstruction) -> set[int]:
    side = max(max(camera.width, camera.height) for camera in rec.cameras.values())
    return {i for i, error in errors.items() if not error <= side}


def _sound(errors: dict[int, float], behind: set[int]) -> bool:
    return len(behind) <= REFIT_MAX_BEHIND * len(errors)


def _mean(errors: dict[int, float], without: set[int]) -> float:
    kept = [error for i, error in errors.items() if i not in without]
    return float(np.mean(kept)) if kept else 0.0


def _set_focal(rec: pycolmap.Reconstruction, camera_id: int, focal) -> None:
    camera = rec.cameras[camera_id]
    params = camera.params.copy()
    for i in camera.focal_length_idxs():
        params[i] = focal(params[i])
    camera.params = params


def _rises(rec: pycolmap.Reconstruction, work: Path, threads: int) -> tuple[list[float], set[int]]:
    """The share by which the error rises with every focal length held at each of
    `FOCAL_FACTORS`, over the error with them held where they are, for the re-fits that are sound
    (none when the one they are measured against is not); and the points behind a camera in any
    sound re-fit, which none of the means counts."""

    def held_at(factor: float) -> dict[int, float]:
        copy = _copy(rec, work)
        for camera_id in copy.cameras:
            _set_focal(copy, camera_id, lambda f: f * factor)
        _adjuster(copy, False, threads).solve()
        return _errors(copy)

    before, *after = [held_at(f) for f in (1.0, *FOCAL_FACTORS)]
    lost = _behind(before, rec)
    if not _sound(before, lost):
        return [], set()
    fits = [(errors, _behind(errors, rec)) for errors in after]
    fits = [(errors, out) for errors, out in fits if _sound(errors, out)]
    behind = lost.union(*(out for _, out in fits))
    base = max(_mean(before, behind), 1e-9)
    return [_mean(errors, behind) / base - 1 for errors, _ in fits], behind


def _uncertainty(covariance, camera: pycolmap.Camera) -> float | None:
    """The focal length's standard deviation as a share of it; None where it is singular."""
    cov = None if covariance is None else covariance.get_other_params_cov(camera.params)
    if cov is None or not np.isfinite(cov[0][0]) or cov[0][0] < 0:
        return None
    return float(np.sqrt(cov[0][0]) / camera.params[0])


def _centre_uncertainty(covariance, camera: pycolmap.Camera) -> float | None:
    """The larger standard deviation of the principal point's two coordinates as a share of the
    long side; None where it is singular."""
    cov = None if covariance is None else covariance.get_other_params_cov(camera.params)
    if cov is None:
        return None
    variances = np.diag(cov)[list(camera.principal_point_idxs())]
    if not (np.isfinite(variances).all() and (variances >= 0).all()):
        return None
    return float(np.sqrt(variances.max())) / max(camera.width, camera.height)


def _uncertainties(
    rec: pycolmap.Reconstruction,
    cameras: list[int],
    work: Path,
    threads: int,
    read=_uncertainty,
    held: tuple[int, ...] = (),
    centre: bool = False,
) -> list[float | None]:
    """`read` of each of `cameras`, with the lenses of `held` held and, with `centre`, the
    principal points free. A covariance that is singular is asked again without what was seen to
    make it so: the photographs too weakly tied to hold their own pose, and the lens, held as it
    is, of another camera with too few photographs to hold one (a stray)."""

    def of(model: pycolmap.Reconstruction, lone: tuple[int, ...] = ()) -> list[float | None]:
        adjuster = _adjuster(model, True, threads, (*held, *lone), centre)
        covariance = pycolmap.estimate_ba_covariance(
            pycolmap.BACovarianceOptions(), model, adjuster
        )
        return [read(covariance, model.cameras[c]) for c in cameras]

    found = of(rec)
    if None not in found:
        return found
    used = [rec.image(i).camera_id for i in rec.reg_image_ids()]
    lone = tuple(c for c in set(used) - set(cameras) - set(held) if used.count(c) < MAJOR_IMAGES)
    weak = [i for i in rec.reg_image_ids() if rec.image(i).num_points3D < POSE_POINTS]
    if not (weak or lone):
        return found
    trimmed = _copy(rec, work)
    for image_id in weak:
        trimmed.deregister_frame(trimmed.image(image_id).frame_id)
    # Written and read again: the covariance refuses a frame left without a pose.
    return of(_copy(trimmed, work), lone)


def _beyond_the_sample(rec: pycolmap.Reconstruction) -> list[int]:
    """The points the test does without: all but SAMPLE_PER_PHOTO of each photograph's, and of
    the rest as many as fill MAX_TEST_POINTS."""
    ids = sorted(rec.points3D)
    if len(ids) <= MAX_TEST_POINTS:
        return []
    rng = np.random.default_rng(0)
    kept: set[int] = set()
    for image_id in sorted(rec.reg_image_ids()):
        own = sorted({p.point3D_id for p in rec.image(image_id).points2D if p.has_point3D()})
        have = len(kept.intersection(own))
        spare = [i for i in own if i not in kept]
        if have < SAMPLE_PER_PHOTO and spare:
            kept.update(
                int(i)
                for i in rng.choice(spare, min(len(spare), SAMPLE_PER_PHOTO - have), replace=False)
            )
    rest = [i for i in ids if i not in kept]
    more = max(0, MAX_TEST_POINTS - len(kept))
    kept.update(int(i) for i in rng.choice(rest, min(len(rest), more), replace=False))
    return [i for i in ids if i not in kept]


def determine_focal(
    rec: pycolmap.Reconstruction, priors: dict[int, float], work: Path, threads: int
) -> tuple[pycolmap.Reconstruction, dict]:
    """Whether the photographs hold the focal length, and the model to use: `rec`, or where they
    do not and the files name one (`priors`, pixels by camera id), `rec` adjusted with that held.

    The block: `state` (`determined`, `from-prior`, `undetermined`), `pixels` and `prior_pixels`
    of the camera with most photographs, `relative_uncertainty` (None: singular),
    `error_rise`, the least the error rose with the focal length held wrong (None: no re-fit was
    sound, and the state is not `determined`), `refits_failed`, how many of the held values gave
    no sound re-fit, and `points_left_out`, the points behind a camera that those errors do not
    count."""
    test = _copy(rec, work)
    for i in _beyond_the_sample(test):
        test.delete_point3D(i)
    held = work.parent / "focal_held"
    rises, behind = _rises(test, held, threads)
    images = {c: 0 for c in rec.cameras}
    for image_id in rec.reg_image_ids():
        images[rec.image(image_id).camera_id] += 1
    main = max(images, key=images.get)
    few = max(MAJOR_IMAGES, MAJOR_SHARE * sum(images.values()))
    major = [c for c, n in images.items() if n >= few] or [main]
    uncertainty = _uncertainties(test, major, work, threads)
    worst = None if None in uncertainty else max(uncertainty)
    shutil.rmtree(work, ignore_errors=True)
    shutil.rmtree(held, ignore_errors=True)
    least = min(rises, default=None)
    held_by_rise = least is not None and least >= MIN_RISE
    determined = worst is not None and worst <= MAX_RELATIVE_STD and held_by_rise
    state = "determined" if determined else "undetermined"
    if not determined and main in priors:
        given = _copy(rec, work)
        for camera_id, focal in priors.items():
            if camera_id in given.cameras:
                _set_focal(given, camera_id, lambda _, k=focal: k)
        _adjuster(given, False, threads).solve()
        free, fixed = _errors(_copy(rec, held)), _errors(given)
        lost, lost_held = _behind(free, rec), _behind(fixed, rec)
        if _sound(free, lost) and _sound(fixed, lost_held):
            gone, newly = lost | lost_held, lost_held - lost
            behind |= gone
            fits = _mean(fixed, gone) <= _mean(free, gone) * (1 + PRIOR_MAX_RISE)
            if fits and len(newly) <= PRIOR_MAX_BEHIND * len(fixed):
                rec, state = given, "from-prior"
        shutil.rmtree(work, ignore_errors=True)
        shutil.rmtree(held, ignore_errors=True)
    prior = priors.get(main)
    return rec, {
        "state": state,
        "pixels": round(float(rec.cameras[main].params[0]), 1),
        "prior_pixels": None if prior is None else round(float(prior), 1),
        "relative_uncertainty": None if worst is None else round(worst, 4),
        "error_rise": None if least is None else round(float(least), 4),
        "refits_failed": len(FOCAL_FACTORS) - len(rises),
        "points_left_out": len(behind),
    }


# the lens centre


def _shift(before: pycolmap.Camera, after: pycolmap.Camera) -> float:
    moved = np.hypot(
        after.principal_point_x - before.principal_point_x,
        after.principal_point_y - before.principal_point_y,
    )
    return float(moved) / max(before.width, before.height)


def _as_opencv(rec: pycolmap.Reconstruction, cameras: set[int]) -> None:
    """Each of `cameras`, SIMPLE_RADIAL, made the OPENCV camera that projects the same."""
    for camera_id in cameras:
        camera = rec.cameras[camera_id]
        focal, cx, cy, k1 = camera.params
        camera.model = pycolmap.CameraModelId.OPENCV
        camera.params = [focal, focal, cx, cy, k1, 0.0, 0.0, 0.0]


def _freed(
    rec: pycolmap.Reconstruction,
    free: list[int],
    work: Path,
    threads: int,
    upgrade: set[int] = frozenset(),
) -> pycolmap.Reconstruction:
    """A copy of `rec` adjusted with the principal points of `free` free, the cameras of `upgrade`
    as OPENCV; every other camera's lens is held whole."""
    copy = _copy(rec, work)
    if upgrade:
        _as_opencv(copy, upgrade)
        copy = _copy(copy, work)
    held = tuple(set(copy.cameras) - set(free))
    # Where the mapper's own adjustment of the whole model stops: the same result on ten ETH3D
    # sets, in less time than the adjuster's defaults.
    _adjuster(copy, True, threads, held, centre=True, stop=_AS_THE_MAPPER).solve()
    return copy


def _distortion_uncertainty(covariance, camera: pycolmap.Camera) -> float | None:
    """The largest standard deviation of where an OPENCV camera's distortion puts a corner or the
    middle of an edge, as a share of the long side; None where it is singular."""
    cov = None if covariance is None else covariance.get_other_params_cov(camera.params)
    if cov is None:
        return None
    cov = np.asarray(cov)[-4:, -4:]
    if not (np.isfinite(cov).all() and (np.diag(cov) >= 0).all()):
        return None
    fx, fy, cx, cy = camera.params[:4]
    worst = 0.0
    for u in (0, camera.width / 2, camera.width):
        for v in (0, camera.height / 2, camera.height):
            x, y = (u - cx) / fx, (v - cy) / fy
            r = x * x + y * y
            # by k1, k2, p1, p2
            moves = np.array(
                [
                    [fx * x * r, fx * x * r * r, fx * 2 * x * y, fx * (r + 2 * x * x)],
                    [fy * y * r, fy * y * r * r, fy * (r + 2 * y * y), fy * 2 * x * y],
                ]
            )
            worst = max(worst, float(np.trace(moves @ cov @ moves.T)))
    return float(np.sqrt(worst)) / max(camera.width, camera.height)


def _folds(camera: pycolmap.Camera) -> bool:
    """Whether an OPENCV camera's distortion stops being one-to-one inside the picture: walking out
    from the centre along 360 directions, the Jacobian turns before the picture's edge is left, or
    the edge is never reached."""
    fx, fy, cx, cy, k1, k2, p1, p2 = camera.params
    angle = np.linspace(0, 2 * np.pi, 360, endpoint=False)[:, None]
    radius = np.linspace(0, 5, 2001)[None, :]
    x, y = radius * np.cos(angle), radius * np.sin(angle)
    r = x * x + y * y
    radial = 1 + k1 * r + k2 * r * r
    slope = 2 * (k1 + 2 * k2 * r)
    xx = radial + x * x * slope + 2 * p1 * y + 6 * p2 * x
    yy = radial + y * y * slope + 6 * p1 * y + 2 * p2 * x
    xy = x * y * slope + 2 * p1 * x + 2 * p2 * y
    u = cx + fx * (x * radial + 2 * p1 * x * y + p2 * (r + 2 * x * x))
    v = cy + fy * (y * radial + p1 * (r + 2 * y * y) + 2 * p2 * x * y)
    outside = (u < 0) | (u > camera.width) | (v < 0) | (v > camera.height)
    turned = xx * yy - xy * xy <= 0
    left = np.where(outside.any(axis=1), outside.argmax(axis=1), radius.size)
    return any(end == radius.size or t[:end].any() for t, end in zip(turned, left, strict=True))


def _own_error(rec: pycolmap.Reconstruction, camera_id: int) -> float:
    """The mean reprojection error of one camera's observations, those behind it apart."""
    camera = rec.cameras[camera_id]
    side, errors = max(camera.width, camera.height), []
    for image_id in rec.reg_image_ids():
        image = rec.image(image_id)
        if image.camera_id != camera_id:
            continue
        seen = [p for p in image.points2D if p.has_point3D()]
        if not seen:
            continue
        pose = image.cam_from_world()
        xyz = np.array([rec.points3D[p.point3D_id].xyz for p in seen])
        local = xyz @ pose.rotation.matrix().T + pose.translation
        off = np.linalg.norm(camera.img_from_cam(local) - np.array([p.xy for p in seen]), axis=1)
        errors.extend(off[np.isfinite(off) & (off <= side)])
    return float(np.mean(errors)) if errors else 0.0


def _held_because(
    camera: pycolmap.Camera, photographs: int, focal_state: str, port: str | None
) -> str | None:
    """Why a camera's principal point is left as it was without trying, in a model of
    `photographs`; None to try."""
    if port:
        return "behind a housing's port"
    if "FISHEYE" in camera.model.name:
        return "fisheye"
    if focal_state != "determined":
        return "focal length not determined"
    return "few photographs" if photographs < CENTRE_MIN_PHOTOS else None


def _judged_lens(
    rec: pycolmap.Reconstruction,
    found: pycolmap.Reconstruction,
    camera_id: int,
    centre: dict,
    std: float | None,
) -> dict:
    """What became of the OPENCV terms of a camera of `found`, whose centre was judged `centre`
    and whose distortion's deviation is `std`."""
    why = None
    if not centre["refined"]:
        why = f"centre {centre['why']}"
    elif std > UPGRADE_MAX_STD:
        why = "not told"
    elif _folds(found.cameras[camera_id]):
        why = "distortion folds"
    elif not _own_error(found, camera_id) < _own_error(rec, camera_id):
        why = "error did not fall"
    said = {"upgraded": False, "why": why} if why else {"upgraded": True}
    return said if std is None else said | {"std": round(std, 6)}


def _judged_centres(
    rec: pycolmap.Reconstruction,
    found: pycolmap.Reconstruction,
    free: list[int],
    work: Path,
    threads: int,
    upgrade: set[int] = frozenset(),
) -> dict[int, dict]:
    """What became of the principal point of each of `free` in `found`, the adjustment of `rec`,
    and under `lens_upgrade` of the OPENCV terms of each of `upgrade`."""
    errors = _errors(found)
    newly = _behind(errors, found) - _behind(_errors(rec), rec)
    if len(newly) > REFIT_MAX_BEHIND * len(errors):
        return {c: {"refined": False, "why": "the adjustment failed"} for c in free}
    sample = _copy(found, work)
    for i in _beyond_the_sample(sample):
        sample.delete_point3D(i)
    held = tuple(set(rec.cameras) - set(free))

    def read(covariance, camera: pycolmap.Camera) -> tuple[float, float | None] | None:
        centre = _centre_uncertainty(covariance, camera)
        if camera.camera_id not in upgrade:
            return None if centre is None else (centre, None)
        lens = _distortion_uncertainty(covariance, camera)
        return None if centre is None or lens is None else (centre, lens)

    deviations = _uncertainties(sample, free, work, threads, read, held, centre=True)
    said = {}
    for camera_id, deviation in zip(free, deviations, strict=True):
        std, lens_std = deviation or (None, None)
        shift = _shift(rec.cameras[camera_id], found.cameras[camera_id])
        told = {"std": None if std is None else round(std, 6), "shift": round(shift, 6)}
        if std is None or std > CENTRE_MAX_STD:
            said[camera_id] = {"refined": False, "why": "not told"} | told
        elif shift > CENTRE_MAX_SHIFT:
            said[camera_id] = {"refined": False, "why": "moved too far"} | told
        else:
            said[camera_id] = {"refined": True} | told
        if camera_id in upgrade:
            said[camera_id]["lens_upgrade"] = _judged_lens(
                rec, found, camera_id, said[camera_id], lens_std
            )
    return said


def _asked(
    rec: pycolmap.Reconstruction, focal_state: str, port: str | None, upgrade: bool
) -> tuple[dict[int, dict], list[int], set[int], dict[int, dict]]:
    """Before any adjustment: what is already said of each camera, those whose centre is tried,
    which of them are tried as OPENCV, and the `lens_upgrade` of those that are not."""
    used = [rec.image(i).camera_id for i in rec.reg_image_ids()]
    said: dict[int, dict] = {}
    free = []
    simple: set[int] = set()
    refused: dict[int, dict] = {}
    for camera_id, camera in rec.cameras.items():
        one_term = upgrade and camera.model.name == "SIMPLE_RADIAL"
        if why := _held_because(camera, len(used), focal_state, port):
            said[camera_id] = {"refined": False, "why": why}
            if one_term:
                said[camera_id]["lens_upgrade"] = {"upgraded": False, "why": why}
        else:
            free.append(camera_id)
            if one_term and used.count(camera_id) > FEW_PHOTOGRAPHS:
                simple.add(camera_id)
            elif one_term:
                why = "few photographs of this camera"
                refused[camera_id] = {"upgraded": False, "why": why}
    return said, free, simple, refused


def refine_centres(
    rec: pycolmap.Reconstruction,
    focal_state: str,
    port: str | None,
    work: Path,
    threads: int,
    upgrade: bool = True,
) -> tuple[pycolmap.Reconstruction, dict[int, dict]]:
    """`rec`, or a copy of it adjusted with the principal point of each camera that tells it; and
    what became of each camera's, by camera id: `refined`, with `why` where it was not, and the
    `std` and `shift` (shares of the long side) that were found.

    A camera is left as it was behind a housing's port and with a fisheye (neither measured),
    where the photographs do not tell the focal length, in a model of under CENTRE_MIN_PHOTOS
    photographs, where the covariance does not hold its centre to CENTRE_MAX_STD, and where it
    moves further than CENTRE_MAX_SHIFT. Where one is refused, the others are adjusted again with
    its lens held whole.

    With `upgrade`, a SIMPLE_RADIAL camera of more than FEW_PHOTOGRAPHS photographs is adjusted
    as OPENCV in the same step (ADR-0057) and keeps it where its centre is told, its distortion is
    held to UPGRADE_MAX_STD and does not fold inside the picture, and its reprojection error
    falls; else it is adjusted again as it was mapped. `lens_upgrade` says which, with `why`."""
    said, free, simple, refused = _asked(rec, focal_state, port, upgrade)
    adjusted = work.parent / "centre_free"
    found = rec
    while free:
        tried = _freed(rec, free, adjusted, threads, simple)
        judged = _judged_centres(rec, tried, free, work, threads, simple)
        failed = {c for c in simple if not judged[c].get("lens_upgrade", {}).get("upgraded")}
        if failed:
            for c in failed:
                # The whole adjustment failing says nothing of the lens by itself.
                lost = {"upgraded": False, "why": judged[c].get("why")}
                refused[c] = judged[c].get("lens_upgrade", lost)
            simple -= failed
            continue
        said |= judged
        kept = [c for c in free if judged[c]["refined"]]
        if kept == free:
            found = tried
            break
        free = kept
        simple &= set(kept)
    for camera_id, upgraded in refused.items():
        said[camera_id]["lens_upgrade"] = upgraded
    shutil.rmtree(work, ignore_errors=True)
    shutil.rmtree(adjusted, ignore_errors=True)
    return found, said


# flown straight down (ADR-0061)

DOWN_DEG = 15.0  # a look this near straight down counts
DOWN_SHARE = 0.8  # of the photographs
ONE_HEIGHT = 0.05  # the cameras' heights spread (std) by under this share of the flying height
DOWN_MIN_PHOTOS = 20


def straight_down(rec: pycolmap.Reconstruction) -> float | None:
    """The flying height, in model units, of a model whose z is up and that is mostly flown
    straight down from one height, over ground wider than that height; else None."""
    images = [rec.image(i) for i in rec.reg_image_ids()]
    if len(images) < DOWN_MIN_PHOTOS:
        return None
    views = np.array([im.cam_from_world().rotation.matrix()[2] for im in images])
    if np.mean(views[:, 2] < -np.cos(np.radians(DOWN_DEG))) < DOWN_SHARE:
        return None
    centres = np.array([im.projection_center() for im in images])
    xyz = np.array([p.xyz for p in rec.points3D.values()])
    if not len(xyz):
        return None
    height = float(np.median(centres[:, 2]) - np.median(xyz[:, 2]))
    if height <= 0 or np.std(centres[:, 2]) > ONE_HEIGHT * height:
        return None
    return height if np.linalg.norm(np.ptp(centres[:, :2], axis=0)) > height else None
