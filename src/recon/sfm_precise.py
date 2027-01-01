"""The camera solve straightened by positions that say they are precise (ADR-0061).

A similarity gives a model its size and place and cannot straighten a bent one. Where the
photographs carry positions good to centimetres (recon.gps.precise_std), the solved model is
moved onto them and adjusted once more, each position weighted by the accuracy its file states.
The result is kept only where cameras whose positions were not used come nearer theirs. A file
says itself that it is precise and may be wrong: positions that stand far off are left out.
"""

from __future__ import annotations

import logging

import numpy as np
import pycolmap

from recon import sfm_checks
from recon.similarity import errors, robust_similarity, umeyama

log = logging.getLogger("recon.stages")

# The limits. Where they come from: ADR-0061.
MIN_PRECISE = 20  # positions to try at all, so that at least four are held back
HOLD_EVERY = 5  # every fifth position, in capture order, checks and does not adjust
MIN_STD_M = 0.01  # no position is taken as better than this
WIDTH_M = 1.0  # positions narrower than this across, or than 20 stated deviations, are a line
# Before the adjustment, against one similarity, which a bent model misses by decimetres.
FAR_M, FAR_MEDIANS = 3.0, 5.0
# After it: a position further than this from its camera is wrong, whatever it says.
OUT_M, OUT_STDS = 0.25, 8.0
OUT_SHARE = 0.1  # more left out than this must be one offset together
BETTER = 0.8  # the held-back cameras' error falls to this share of what it was, or less
HELD_M, HELD_STDS = 0.3, 10.0  # and ends under this
# Under this before, there is nothing to correct; deviations of a position's three together.
AGREES_M, AGREES_STDS = 0.05, 2.0
WORSE_PX, WORSE_SHARE = 0.02, 1.05  # reprojection may rise by no more
BEHIND = 0.05
FOCAL_CHANGE = 0.1
# Whether the positions tell the focal length: adjusted again from one this much longer, the two
# results must agree this closely, else it is held as the solve had it.
FOCAL_PROBE = 0.02
FOCAL_AGREE = 0.005
LOOSE = 30.0  # how much looser the positions are held first
TRIM = 0.05  # the share of held-back cameras, the worst, that do not count; before and after

# Why the positions do not correct the solve, as a person is told it.
TOO_FEW = f"it takes {MIN_PRECISE} photographs with a precise position"
UNFIT = "the GPS positions and the photographs disagree about where the cameras were"
LINE = "the positions lie along one line"
TOO_MANY = "too many positions disagree with the photographs"
FAR = "in a trial, cameras kept out of the correction stayed far from their GPS positions"
NOT_BETTER = "in a trial, cameras kept out of the correction gained too little"
SHAPE = "the correction gave an impossible shape"
WORSE = "the photographs matched the corrected model worse than before"
LENS = "the correction changed the lens more than is believable"
FAILED = "the correction could not be computed"
AGREES = "the cameras already agree with them"


class _RefusedError(Exception):
    """Why the positions do not correct the solve."""


def _adjust(
    rec: pycolmap.Reconstruction,
    priors: dict[int, tuple[np.ndarray, np.ndarray]],
    free: set[int],
    threads: int,
    hold_focal: bool,
    robust: bool,
) -> None:
    """`rec` adjusted to `priors`, each camera centre and its deviations by image id; the lenses
    of `free` are adjusted too."""
    options = pycolmap.BundleAdjustmentOptions()
    options.refine_focal_length = not hold_focal
    options.refine_principal_point = True
    options.refine_extra_params = True
    options.print_summary = False
    options.ceres.solver_options.num_threads = threads
    config = pycolmap.BundleAdjustmentConfig()
    for image_id in rec.reg_image_ids():
        config.add_image(image_id)
    for camera_id, camera in rec.cameras.items():
        # A fisheye's centre is not measured (ADR-0041): it is held with its whole lens.
        if camera_id not in free or "FISHEYE" in camera.model.name:
            config.set_constant_cam_intrinsics(camera_id)
    given = []
    for number, (image_id, (at, std)) in enumerate(sorted(priors.items()), start=1):
        prior = pycolmap.PosePrior()
        prior.pose_prior_id = number
        prior.corr_data_id = rec.image(image_id).data_id
        prior.position = at
        prior.position_covariance = np.diag(std**2)
        prior.coordinate_system = pycolmap.PosePriorCoordinateSystem.CARTESIAN
        given.append(prior)
    prior_options = pycolmap.PosePriorBundleAdjustmentOptions()
    prior_options.alignment_ransac.random_seed = 0
    if robust:  # a wrong position loses its pull instead of bending what is around it
        prior_options.ceres.prior_position_loss_function_type = pycolmap.LossFunctionType.CAUCHY
    observations = rec.compute_num_observations()
    adjuster = pycolmap.create_pose_prior_bundle_adjuster(
        options, prior_options, config, given, rec
    )
    summary = adjuster.solve()
    # The adjuster first moves the model onto the positions, and where it cannot, it goes on
    # without them or does nothing: neither is an adjustment to them.
    solved = summary.ceres_summary
    if (
        not summary.is_solution_usable()
        or solved.num_residual_blocks < observations + len(given)
        or solved.num_successful_steps < 1
    ):
        raise _RefusedError(FAILED)


def _centres(rec: pycolmap.Reconstruction, ids: list[int]) -> np.ndarray:
    return np.array([rec.image(i).projection_center() for i in ids], float)


class _Fit:
    """One adjustment of a copy of `start`, a model already moved onto the positions, to those of
    `ids` that `fitted` says: `rec`, and `off`, how far each of `ids` then stands from its
    position."""

    def __init__(self, start, ids, target, stds, fitted, free, threads, hold_focal, robust=False):
        self.rec = pycolmap.Reconstruction(start)
        chosen = np.flatnonzero(fitted)
        # Loosely first: a bent model pulled to centimetres at once can run off with its focal
        # length.
        for loose in (LOOSE, 1.0):
            priors = {ids[i]: (target[i], stds[i] * loose) for i in chosen}
            _adjust(self.rec, priors, free, threads, hold_focal, robust)
        self.off = np.linalg.norm(target - _centres(self.rec, ids), axis=1)


def _focals(rec: pycolmap.Reconstruction, cameras: set[int]) -> np.ndarray:
    return np.array([rec.cameras[c].calibration_matrix()[0, 0] for c in sorted(cameras)])


def _told(start: pycolmap.Reconstruction, free: set[int], adjusted) -> bool:
    """Whether the positions tell the focal lengths of `free`. `adjusted` adjusts a model with
    them free. Seen straight down from one height they do not: the focal length then stays, or
    wanders, wherever it started."""
    longer = pycolmap.Reconstruction(start)
    for camera_id in free:
        camera = longer.cameras[camera_id]
        params = np.array(camera.params)
        params[list(camera.focal_length_idxs())] *= 1 + FOCAL_PROBE
        camera.params = params
    first, second = _focals(adjusted(start).rec, free), _focals(adjusted(longer).rec, free)
    return bool(
        np.abs(first / second - 1).max() <= FOCAL_AGREE
        and np.abs(first / _focals(start, free) - 1).max() <= FOCAL_CHANGE
    )


def _free(rec: pycolmap.Reconstruction, ids: list[int], used: np.ndarray) -> set[int]:
    """The cameras whose lens is adjusted: one with few precise positions has nothing new to be
    told by."""
    count: dict[int, int] = {}
    for image_id, take in zip(ids, used, strict=True):
        camera_id = rec.image(image_id).camera_id
        count[camera_id] = count.get(camera_id, 0) + int(take)
    return {c for c, n in count.items() if n >= sfm_checks.CENTRE_MIN_PHOTOS}


def _rms(values: np.ndarray) -> float:
    return float(np.sqrt(np.mean(values**2)))


def _sane(before: pycolmap.Reconstruction, after: pycolmap.Reconstruction) -> str | None:
    """Why the adjusted model is not one to keep, by itself."""
    was, now = sfm_checks._errors(before), sfm_checks._errors(after)
    newly = sfm_checks._behind(now, after) - sfm_checks._behind(was, before)
    if len(newly) > BEHIND * len(now):
        return SHAPE
    old = sfm_checks._mean(was, set())
    if sfm_checks._mean(now, newly) > max(old * WORSE_SHARE, old + WORSE_PX):
        return WORSE
    for camera_id, camera in after.cameras.items():
        first = before.cameras[camera_id]
        change = camera.calibration_matrix()[[0, 1], [0, 1]]
        change = change / first.calibration_matrix()[[0, 1], [0, 1]] - 1
        if np.abs(change).max() > FOCAL_CHANGE:
            return LENS
        if sfm_checks._shift(first, camera) > sfm_checks.CENTRE_MAX_SHIFT:
            return LENS
        if camera.model.name == "OPENCV" and sfm_checks._folds(camera):
            if not sfm_checks._folds(first):
                return LENS
    return None


def _sample(rec: pycolmap.Reconstruction) -> pycolmap.Reconstruction:
    """A copy of `rec` with as many points as a judgement needs: the trials cost what the
    focal length's test costs, however large the set."""
    found = pycolmap.Reconstruction(rec)
    for i in sfm_checks._beyond_the_sample(found):
        found.delete_point3D(i)
    return found


def _moved(
    rec: pycolmap.Reconstruction, ids: list[int], target: np.ndarray, usual: float
) -> tuple[pycolmap.Reconstruction, np.ndarray]:
    """A copy of `rec` moved onto the positions by a similarity, and which of them fit it."""
    across = np.linalg.svd(target - target.mean(axis=0), compute_uv=False)[1]
    if across / np.sqrt(len(target)) < max(WIDTH_M, 20 * usual):
        raise _RefusedError(LINE)
    source = _centres(rec, ids)
    found = robust_similarity(source, target)
    if found is None:
        raise _RefusedError(UNFIT)
    off = errors(found[0], source, target)
    usable = off <= max(FAR_M, FAR_MEDIANS * float(np.median(off)))
    if usable.sum() < MIN_PRECISE:
        raise _RefusedError(UNFIT)
    scale, turn, shift = umeyama(source[usable], target[usable])
    start = pycolmap.Reconstruction(rec)
    start.transform(pycolmap.Sim3d(scale, pycolmap.Rotation3d(turn), shift))
    return start, usable


def _trimmed(off: np.ndarray) -> float:
    """The rms of `off` without its worst TRIM share."""
    return _rms(np.sort(off)[: len(off) - int(TRIM * len(off))])


def _tried(rec, ids, target, stds, threads: int, said: dict, sets: dict) -> pycolmap.Reconstruction:
    """The adjusted model; `said` gets what the trial found, `sets` which positions adjust it
    (`fit`) and which are held back to judge it (`held`)."""
    usual = float(np.median(stds))
    start, usable = _moved(rec, ids, target, usual)
    # Chosen before any adjustment, by nothing an adjustment found.
    held = np.zeros(len(ids), bool)
    held[np.flatnonzero(usable)[HOLD_EVERY // 2 :: HOLD_EVERY]] = True
    fit = usable & ~held
    free = _free(rec, ids, usable)
    trial = _sample(start)

    def fitted(model, which: np.ndarray, hold: bool, robust: bool = False) -> _Fit:
        return _Fit(model, ids, target, stds, which, free, threads, hold, robust)

    hold = not free or not _told(trial, free, lambda m: fitted(m, fit, False))
    said["focal_held"] = hold
    # Found by an adjustment a wrong position cannot pull; judged and kept by a plain one.
    fit = fit & (fitted(trial, fit, hold, True).off <= max(OUT_M, OUT_STDS * usual))
    sets |= {"fit": fit, "held": held}
    if held.sum() < 3 or fit.sum() < MIN_PRECISE - MIN_PRECISE // HOLD_EVERY:
        raise _RefusedError(TOO_MANY)
    judged = fitted(trial, fit, hold)
    # Many left out are believed only as one flight's own offset: together, and in one shape.
    left = ~(fit | held)
    if left.sum() > OUT_SHARE * len(ids):
        miss = (target - _centres(judged.rec, ids))[left]
        shape = np.linalg.norm(miss - np.median(miss, axis=0), axis=1)
        if float(np.median(shape)) > max(HELD_M, HELD_STDS * usual):
            raise _RefusedError(TOO_MANY)
    sets["agrees"] = max(AGREES_M, AGREES_STDS * float(np.median(np.linalg.norm(stds, axis=1))))
    _judge(rec, ids, target, usual, judged, sets, said)
    final = fitted(start, fit, hold)
    if why := _sane(rec, final.rec):
        raise _RefusedError(why)
    # Judged again as it is: what is said is of the model a person gets.
    _judge(rec, ids, target, usual, final, sets, said)
    return final.rec


def _judge(rec, ids, target, usual, adjusted: _Fit, sets: dict, said: dict) -> None:
    """Refuses an adjustment that the held-back cameras do not support."""
    fit, held = sets["fit"], sets["held"]
    # Before: one similarity on the positions the adjustment is given, judged at the others.
    source = _centres(rec, ids)
    before = _trimmed(errors(umeyama(source[fit], target[fit]), source[held], target[held]))
    after = _trimmed(adjusted.off[held])
    said |= {"checked": int(held.sum()), "before_m": before, "after_m": after}
    if before <= sets["agrees"]:
        raise _RefusedError(AGREES)
    if after > max(HELD_M, HELD_STDS * usual):
        raise _RefusedError(FAR)
    if after > BETTER * before:
        raise _RefusedError(NOT_BETTER)


def straighten(
    rec: pycolmap.Reconstruction, positions: dict[str, dict], threads: int
) -> tuple[pycolmap.Reconstruction, dict, dict[str, dict] | None]:
    """`rec`, or a copy of it adjusted to the precise of `positions` (by file name: `east`,
    `north`, `up` metres and `std_m`, their stated deviations); what was done, empty where no
    position is precise; and the precise positions for the placing that follows, where the copy
    is taken or `rec` already agrees with them. Of a copy's, those marked `check` were held back
    from it."""
    ids = [
        i
        for i in sorted(rec.reg_image_ids(), key=lambda i: rec.image(i).name)
        if "std_m" in positions.get(rec.image(i).name, {})
    ]
    if not ids:
        return rec, {}, None
    names = [rec.image(i).name for i in ids]
    said: dict = {"precise": len(ids), "placed": rec.num_reg_images(), "applied": False}
    target = np.array([[positions[n][k] for k in ("east", "north", "up")] for n in names], float)
    stds = np.maximum(np.array([positions[n]["std_m"] for n in names], float), MIN_STD_M)
    sets: dict = {}

    def placing(check: np.ndarray) -> dict[str, dict]:
        return {
            names[i]: dict(zip(("east", "north", "up"), target[i].tolist(), strict=True))
            | ({"check": True} if check[i] else {})
            for i in np.flatnonzero(sets["fit"] | sets["held"])
        }

    try:
        if len(ids) < MIN_PRECISE:
            raise _RefusedError(TOO_FEW)
        found = _tried(rec, ids, target, stds, threads, said, sets)
    except _RefusedError as why:
        log.info("the precise positions were not used in the solve: %s", why)
        agrees = str(why) == AGREES
        # The model is the solve's own: none of the positions it agrees with was held back.
        given = placing(np.zeros(len(ids), bool)) if agrees else None
        return rec, said | {"why": str(why)}, given
    kept = sets["fit"] | sets["held"]
    left = [n for n, k in zip(names, kept, strict=True) if not k]
    said |= {"applied": True, "used": int(sets["fit"].sum()), "left_out": left}
    return found, said, placing(sets["held"])


def _length(metres: float) -> str:
    return f"{metres * 100:.0f} cm" if metres < 1 else f"{metres:.1f} m"


def _height(said: dict) -> str:
    """What is said of the ground's height, where the flight leaves it open."""
    if not (height := said.get("height_m")):
        return ""
    if said.get("focal_held"):
        return (
            " How high the ground is was not settled: seen straight down from one height, a"
            " longer lens and lower ground look alike, and each percent of error in the focal"
            f" length is {_length(height)} of height."
        )
    return (
        " The photographs look straight down from one height, so how high the ground is"
        f" rests on small differences between them and may be off by {_length(height)}"
        " or more."
    )


def statement(said: dict) -> str | None:
    """What the precise positions did, in plain words; None where there were none."""
    if not said:
        return None
    if not said.get("applied"):
        if said.get("why") == AGREES:
            return (
                "The cameras already agreed with the drone's precise GPS to"
                f" {_length(said['before_m'])}, so the solve was left as it was."
            ) + _height(said)
        return (
            "The drone's precise GPS was left aside and the cameras stay as first solved:"
            f" {said.get('why', 'no reason was kept')}."
        )
    text = (
        "The drone's precise GPS straightened the model: cameras it did not use are"
        f" {_length(said['after_m'])} off, before {_length(said['before_m'])}."
    )
    if left := len(said.get("left_out") or []):
        of = "1 photograph" if left == 1 else f"{left} photographs"
        text += f" The GPS of {of} disagreed with the rest and was left out; the report names"
        text += f" the {'file' if left == 1 else 'files'}."
    return text + _height(said)
