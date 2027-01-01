"""A COLMAP model of photographs at known poses, refined by the photographs, in the poses' frame.

The input both dense paths need (OpenMVS, Gaussian splats): `build` writes JPEGs, extracts SIFT
features, matches each photograph with its nearest neighbours by pose, builds a reconstruction at
the given poses, triangulates, lets bundle adjustment correct the poses (intrinsics fixed), brings
the model back to the poses' frame with one similarity on the camera centres, and writes the
undistorted images and model (`undistorted/`). All pycolmap. On the desk (89 frames) the refined
model had 10,699 points at 1.03 px; on the living room (529) 38,136 (overnight plan, phase 2).
"""

from __future__ import annotations

import functools
import logging
import shutil
import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np
import pycolmap
from PIL import Image, ImageOps

from recon import (
    gps,
    markers,
    pass_outcome,
    sfm_checks,
    sfm_diagnosis,
    sfm_matching,
    sfm_pairs,
    sfm_placing,
    sfm_precise,
)
from recon.preview import compute
from recon.stages import camera_meta, external, memory

log = logging.getLogger("recon.stages")

# Refine poses and triangulate again this many times: each round lets tracks the device's pose noise
# had broken close.
ROUNDS = 3
# Every solver that takes a seed gets this one. Threads still take turns as they like, so two runs
# may differ; the libraries' versions are recorded with the model.
SEED = 0
# COLMAP starts from a pair at 16 degrees or more; the third placing asks for this.
SECOND_START_ANGLE_DEG = 24.0
# A path whose sideways spread is under this share (in variance: 5% of the length) of its length
# does not say how the model is turned about it.
NEAR_STRAIGHT = 0.0025
# Camera centres all within this of their middle, metres: the camera did not move.
STILL_M = 0.01
# How far a camera may sit from the similarity fitted to the path: metres, or this share of it.
PATH_ERROR_M, PATH_ERROR_SHARE = 0.1, 0.02
# A fisheye made rectilinear loses the edges of its view; more than this is told.
VIEW_LOST_DEG = 10.0
# Likewise when the middle of the image keeps less than this share of its detail.
DETAIL_KEPT = 0.75
# Where the focal length behind a housing's port starts, as a factor of the file's in-air value:
# a flat port magnifies by water's index, a dome does not; unknown starts between.
PORT_FOCAL = {"flat": 1.33, "dome": 1.0, "unknown": 1.15}
# The lens setting's values; `wide` is what stored jobs and older Studios say for `fisheye`.
LENS_ALIASES = {"wide": "fisheye"}
# How `chosen_by` marks a camera that `auto` placed as the other type of lens.
SECOND_TRY = "second try"
# How `chosen_by` marks a camera tried as a normal lens first because the preview placed it so.
LIVE_PREVIEW = "live preview"
# How `chosen_by` marks photographs that say nothing and start as a known camera of their size.
SAME_SIZE = "same size as a known camera"


@dataclass
class Shot:
    name: str  # file name to write, .jpg
    image: Path
    k: tuple[float, float, float, float]  # fx, fy, cx, cy for the image as given
    rotation: np.ndarray  # 3x3, camera from world (OpenCV axes)
    translation: np.ndarray  # 3, camera from world
    look: Path | None = None  # the same photograph developed for texture and splat


def pairs_by_pose(centres: np.ndarray, views: np.ndarray, k: int, max_angle: float) -> list:
    """Each photograph's k nearest photographs whose views are within `max_angle` degrees."""
    pairs = set()
    cos_max = np.cos(np.radians(max_angle))
    for i in range(len(centres)):
        d = np.linalg.norm(centres - centres[i], axis=1)
        ok = (views @ views[i]) >= cos_max
        ok[i] = False
        for j in np.argsort(np.where(ok, d, np.inf))[:k]:
            if np.isfinite(d[j]) and ok[j]:
                pairs.add((min(i, j), max(i, j)))
    return sorted(pairs)


def stats(rec: pycolmap.Reconstruction) -> dict:
    return {
        "images": rec.num_reg_images(),
        "points": rec.num_points3D(),
        "mean_track_length": round(rec.compute_mean_track_length(), 2),
        "reprojection_px": round(rec.compute_mean_reprojection_error(), 3),
    }


def _pipeline(threads: int, turn: int = 0) -> pycolmap.IncrementalPipelineOptions:
    """The mapper's options. `turn` 0 is the pass's own placing; 1 and 2 place the same database
    another way (ADR-0060). A seed and a thread fewer alone leave the order of placing as it was:
    turn 1 also chooses the next photograph by another rule, turn 2 starts from a pair at a wider
    angle."""
    options = pycolmap.IncrementalPipelineOptions()
    options.num_threads = max(1, threads - min(turn, 1)) if threads > 0 else threads
    options.random_seed = SEED + turn
    if turn == 1:
        method = pycolmap.ImageSelectionMethod.MAX_VISIBLE_POINTS_RATIO
        options.mapper.image_selection_method = method
    if turn == 2:
        options.mapper.init_min_tri_angle = SECOND_START_ANGLE_DEG
    return options


def _verification() -> pycolmap.TwoViewGeometryOptions:
    options = pycolmap.TwoViewGeometryOptions()
    options.ransac.random_seed = SEED
    return options


def _versions() -> dict:
    return {"pycolmap": pycolmap.__version__, "opencv": cv2.__version__, "numpy": np.__version__}


def undistortion(long_side: int) -> pycolmap.UndistortCameraOptions:
    """Rectilinear images no larger than the working ones: the memory estimate and the dense
    stages' resolution are for that size. COLMAP's own scales are kept (no blank pixels, a canvas
    of up to twice the side before this cap), so what is lost of the view is the corners'."""
    options = pycolmap.UndistortCameraOptions()
    options.blank_pixels, options.min_scale, options.max_scale = 0.0, 0.2, 2.0
    options.max_image_size = long_side
    return options


def undistortion_cost(cameras, options: pycolmap.UndistortCameraOptions) -> tuple[float, float]:
    """What making the fisheyes among `cameras` rectilinear takes: the most degrees lost of the
    width of view, and the least share of the detail kept in the middle of the image."""
    lost, detail = 0.0, 1.0
    for camera in cameras:
        if "FISHEYE" not in camera.model.name:
            continue
        seen = sum(
            np.degrees(np.arctan(abs(camera.cam_from_img(np.array([x, camera.height / 2]))[0])))
            for x in (0.0, float(camera.width))
        )
        out = pycolmap.undistort_camera(options, camera)
        focal = out.calibration_matrix()[0, 0]
        lost = max(lost, float(seen - 2 * np.degrees(np.arctan(out.width / 2 / focal))))
        detail = min(detail, float(focal / camera.calibration_matrix()[0, 0]))
    return round(lost, 1), round(detail, 2)


def _cost_said(lost: float, detail: float) -> dict:
    return {
        **({"view_lost_deg": lost} if lost > VIEW_LOST_DEG else {}),
        **({"detail_kept": detail} if detail < DETAIL_KEPT else {}),
    }


def _long_side(folder: Path) -> int:
    side = 0
    for path in folder.iterdir():
        with Image.open(path) as im:
            side = max(side, *im.size)
    return side


def to_given_frame(
    centres: np.ndarray,
    rotations: list[np.ndarray],
    given_centres: np.ndarray,
    given_rotations: list[np.ndarray],
) -> tuple[pycolmap.Sim3d | None, str]:
    """The similarity that brings the refined model back into the poses' frame, and how it was
    found: from the camera centres, or on a near-straight path (which they cannot turn about
    itself) the turn from the cameras' orientations and only scale and place from the centres;
    `none` when the camera did not move. Rotations are camera from world."""
    middle = given_centres.mean(axis=0)
    off = given_centres - middle
    w = np.linalg.eigvalsh(off.T @ off)
    if len(centres) < 3 or np.sqrt(w[2] / len(centres)) < STILL_M:
        return None, "none"
    if w[1] >= NEAR_STRAIGHT * w[2]:
        ransac = pycolmap.RANSACOptions()
        extent = float(np.ptp(given_centres, axis=0).max())
        ransac.max_error = max(PATH_ERROR_M, PATH_ERROR_SHARE * extent)
        ransac.random_seed = SEED
        if found := pycolmap.estimate_sim3d_robust(centres, given_centres, ransac):
            return found["tgt_from_src"], "camera centres"
    u, _, vt = np.linalg.svd(
        sum(given.T @ own for given, own in zip(given_rotations, rotations, strict=True))
    )
    turn = u @ np.diag([1.0, 1.0, np.linalg.det(u @ vt)]) @ vt
    along = (centres - centres.mean(axis=0)) @ turn.T
    scale = float(np.sum(along * off) / max(np.sum(along * along), 1e-12))
    if scale <= 0:
        return None, "none"
    shift = middle - scale * turn @ centres.mean(axis=0)
    return pycolmap.Sim3d(scale, pycolmap.Rotation3d(turn), shift), "camera orientations"


def _extraction(features: int, threads: int, max_image_size: int | None, sift: str = "standard"):
    """Extraction's memory goes with threads and pixels (recon.stages.memory): both are set."""
    extraction = pycolmap.FeatureExtractionOptions()
    extraction.sift.domain_size_pooling = sift == "thorough"
    extraction.sift.max_num_features = features
    extraction.num_threads = threads
    extraction.max_image_size = min(max_image_size or memory.SIFT_MAX_SIDE, memory.SIFT_MAX_SIDE)
    return extraction


def _extract_on(extraction, hw, sift: str) -> pycolmap.Device:
    """Where to extract, set in `extraction` too. COLMAP's GPU SIFT has no domain-size pooling."""
    extraction.use_gpu = hw.gpu and sift != "thorough"
    return hw.device if extraction.use_gpu else pycolmap.Device.cpu


def model_cameras(model: Path, point_cap: int) -> tuple[list[dict], list[list[float]]]:
    """A written model's cameras, by image name, and at most `point_cap` of its points as
    `[x, y, z, r, g, b]`, all in the model's frame.

    Each camera has `position` (its centre) and `rotation`, the 3x3 camera-to-world matrix with
    OpenCV camera axes (x right, y down, z forward): the convention of the preview's cameras on
    the wire, so the Studio draws both alike."""
    rec = pycolmap.Reconstruction(model)
    cameras = []
    for image_id in sorted(rec.reg_image_ids()):
        image = rec.image(image_id)
        camera = rec.cameras[image.camera_id]
        k = camera.calibration_matrix()
        cameras.append(
            {
                "name": image.name,
                "position": [float(v) for v in image.projection_center()],
                "rotation": image.cam_from_world().rotation.matrix().T.tolist(),
                "width": camera.width,
                "height": camera.height,
                "fx": float(k[0, 0]),
                "fy": float(k[1, 1]),
                "cx": float(k[0, 2]),
                "cy": float(k[1, 2]),
                "model": camera.model.name,
            }
        )
    ids = sorted(rec.points3D)
    step = max(1, -(-len(ids) // point_cap))  # evenly through the model, never past the cap
    points = []
    for i in ids[::step]:
        point = rec.points3D[i]
        xyz = [round(float(v), 5) for v in point.xyz]
        points.append(xyz + [int(v) for v in point.color])
    return cameras, points


def adjust(rec: pycolmap.Reconstruction, poses: bool, threads: int) -> None:
    """Bundle adjustment with the intrinsics fixed; poses refined or held."""
    opts = pycolmap.BundleAdjustmentOptions()
    opts.refine_focal_length = False
    opts.refine_principal_point = False
    opts.refine_extra_params = False
    opts.refine_rig_from_world = poses
    opts.ceres.solver_options.num_threads = threads
    config = pycolmap.BundleAdjustmentConfig()
    for image_id in rec.reg_image_ids():
        config.add_image(image_id)
        config.set_constant_cam_intrinsics(rec.image(image_id).camera_id)
        if not poses:
            config.set_constant_rig_from_world_pose(rec.image(image_id).frame_id)
    if poses:
        config.fix_gauge(pycolmap.BundleAdjustmentGauge.THREE_POINTS)
    pycolmap.create_default_bundle_adjuster(opts, config, rec).solve()


def _undistort_threads(rec: pycolmap.Reconstruction, threads: int, allowed_gb: float | None) -> int:
    if not allowed_gb:
        return threads
    pixels = max((c.width * c.height for c in rec.cameras.values()), default=1)
    return memory.undistort_threads(allowed_gb, rec.num_reg_images(), pixels, threads)


def _undistort_look(out: Path, sparse: Path, looks: dict[str, Path | None], threads: int) -> int:
    """`undistorted/images_look`: the look photographs, undistorted exactly as the matching ones
    and under the same names (the matching one where a photograph has no look). Returns how many
    have a look; with none, nothing is written."""
    count = sum(look is not None for look in looks.values())
    if not count:
        return 0
    source, made = out / "looks", out / "look_undistorted"
    source.mkdir(exist_ok=True)
    options = undistortion(_long_side(out / "images"))
    for name, look in looks.items():
        if look is None:
            shutil.copyfile(out / "images" / name, source / name)
        else:
            with Image.open(look) as im:
                im.convert("RGB").save(source / name, quality=95)
    shutil.rmtree(made, ignore_errors=True)
    pycolmap.undistort_images(made, sparse, source, num_threads=threads, undistort_options=options)
    (made / "images").rename(out / "undistorted" / "images_look")
    return count


def _extract_posed(db_path: Path, folder: Path, shots: list[Shot], extraction, device) -> None:
    """Every photograph's features and its own camera, at the intrinsics its shot says. One call:
    a call per photograph leaves all extraction threads but one idle."""
    reader = pycolmap.ImageReaderOptions()
    reader.camera_model = "PINHOLE"
    pycolmap.extract_features(
        db_path, folder, image_names=[s.name for s in shots],
        camera_mode=pycolmap.CameraMode.PER_IMAGE, reader_options=reader,
        extraction_options=extraction, device=device,
    )  # fmt: skip
    given = {s.name: s.k for s in shots}
    db = pycolmap.Database.open(db_path)
    try:
        cameras = {c.camera_id: c for c in db.read_all_cameras()}
        for image in db.read_all_images():
            camera = cameras[image.camera_id]
            camera.params = [float(v) for v in given[image.name]]
            camera.has_prior_focal_length = True
            db.update_camera(camera)
    finally:
        db.close()


def build(
    shots: list[Shot],
    out: Path,
    features: int = 8000,
    partners: int = 20,
    max_angle: float = 60.0,
    threads: int | None = None,
    max_image_size: int | None = None,
    loose: list[tuple[str, Path, Path | None]] = (),
    match_minutes: float = sfm_pairs.MATCH_MINUTES,
    camera_model: str | None = None,
    allowed_gb: float | None = None,
    sift: str = "standard",
    guided: str | None = None,
    extract_threads: int | None = None,
) -> dict:
    """The refined, undistorted model in `out/undistorted` (images/, sparse/); returns its stats.

    `extract_threads` are feature extraction's, whose memory allows fewer than the `threads` of
    every other step. `loose` are photographs without poses, as (file name to write, image,
    look): they are registered into the model of the posed ones, which stays where the poses put
    it."""
    hw = compute.current()
    threads = threads or hw.threads
    extract_threads = extract_threads or threads
    pycolmap.set_random_seed(SEED)
    images = out / "images"
    images.mkdir(parents=True, exist_ok=True)
    for s in shots:
        target = images / s.name
        if not target.exists():
            Image.open(s.image).convert("RGB").save(target, quality=95)

    db_path = out / "database.db"
    db_path.unlink(missing_ok=True)
    extraction = _extraction(features, extract_threads, max_image_size, sift)
    _extract_posed(db_path, images, shots, extraction, _extract_on(extraction, hw, sift))

    centres = np.array([-s.rotation.T @ s.translation for s in shots])
    views = np.array([s.rotation[2] for s in shots])  # camera +z in the world
    pair_list = pairs_by_pose(centres, views, partners, max_angle)
    (out / "pairs.txt").write_text(
        "".join(f"{shots[i].name} {shots[j].name}\n" for i, j in pair_list)
    )
    matching = pycolmap.FeatureMatchingOptions()
    matching.num_threads = threads
    matching.use_gpu = hw.gpu
    pairing = pycolmap.ImportedPairingOptions()
    pairing.match_list_path = str(out / "pairs.txt")
    pycolmap.match_image_pairs(
        db_path, matching_options=matching, pairing_options=pairing,
        verification_options=_verification(), device=hw.device,
    )  # fmt: skip

    db = pycolmap.Database.open(db_path)
    rec = pycolmap.Reconstruction()
    for cam in db.read_all_cameras():
        rec.add_camera_with_trivial_rig(cam)
    by_name = {img.name: img for img in db.read_all_images()}
    keypoints = {i.image_id: db.read_keypoints(i.image_id)[:, :2] for i in by_name.values()}
    db.close()
    for s in shots:
        if s.name not in by_name:
            raise ValueError(f"{s.name} could not be read, so it has no features")
        img = by_name[s.name]
        image = pycolmap.Image(
            name=s.name,
            keypoints=keypoints[img.image_id].astype(np.float64),
            camera_id=img.camera_id,
            image_id=img.image_id,
        )
        rec.add_image_with_trivial_frame(
            image, pycolmap.Rigid3d(pycolmap.Rotation3d(s.rotation), s.translation.astype(float))
        )
    work = out / "sparse_work"
    work.mkdir(exist_ok=True)
    options = _pipeline(threads)
    rec = pycolmap.triangulate_points(rec, db_path, images, work, options=options)
    first = stats(rec)
    for _ in range(ROUNDS):
        adjust(rec, poses=True, threads=threads)
        rec = pycolmap.triangulate_points(rec, db_path, images, work, options=options)
    adjust(rec, poses=True, threads=threads)
    ids = sorted(rec.reg_image_ids())
    row = {s.name: n for n, s in enumerate(shots)}  # the ids are not in the order of `shots`
    sim, frame_from = to_given_frame(
        np.array([rec.image(i).projection_center() for i in ids]),
        [rec.image(i).cam_from_world().rotation.matrix() for i in ids],
        centres[[row[rec.image(i).name] for i in ids]],
        [shots[row[rec.image(i).name]].rotation for i in ids],
    )
    if sim is not None:
        rec.transform(sim)
    said = {}
    if loose:
        rec, said = _register_loose(
            rec, out, [s.name for s in shots], loose, features=features, threads=threads,
            extract_threads=extract_threads, max_image_size=max_image_size,
            match_minutes=match_minutes, camera_model=camera_model,
            allowed_gb=allowed_gb, sift=sift, guided=guided,
        )  # fmt: skip
    sparse = out / "sparse" / "0"
    sparse.mkdir(parents=True, exist_ok=True)
    rec.write(sparse)
    shutil.rmtree(out / "undistorted", ignore_errors=True)
    options_out = undistortion(_long_side(images))
    flat = _undistort_threads(rec, threads, allowed_gb)
    pycolmap.undistort_images(
        out / "undistorted", sparse, images, num_threads=flat, undistort_options=options_out
    )
    cost = _cost_said(*undistortion_cost(rec.cameras.values(), options_out))
    # Text as well: OpenMVS's InterfaceCOLMAP reads text, and COLMAP 4's binary adds files it skips.
    text = out / "undistorted" / "sparse_txt"
    text.mkdir(exist_ok=True)
    pycolmap.Reconstruction(out / "undistorted" / "sparse").write_text(text)
    every = {s.name: s.look for s in shots} | {name: look for name, _, look in loose}
    looks = _undistort_look(out, sparse, every, flat)
    return {
        **({"look_images": looks} if looks else {}),
        **stats(rec),
        "at_given_poses": first,
        "pairs": len(pair_list),
        "sim3_scale": round(float(sim.scale), 4) if sim is not None else None,
        "frame_from": frame_from,
        "versions": _versions(),
        "threads": {
            "extraction": extract_threads,
            "matching": said.get("matching", {}).get("threads", threads),
            "mapping": threads,
        },
        **cost,
        **said,
    }


def _register_loose(
    rec: pycolmap.Reconstruction,
    out: Path,
    posed: list[str],
    loose: list[tuple[str, Path, Path | None]],
    *,
    features: int,
    threads: int,
    max_image_size: int | None,
    match_minutes: float,
    camera_model: str | None,
    allowed_gb: float | None,
    sift: str,
    guided: str | None = None,
    extract_threads: int | None = None,
) -> tuple[pycolmap.Reconstruction, dict]:
    """`rec` with the pose-less photographs that match it registered, the posed frames held fixed;
    and what to say of them. Their focal lengths and poses are COLMAP's to find."""
    hw = compute.current()
    db_path, images = out / "database.db", out / "images"
    names = [name for name, _, _ in loose]
    groups = _camera_groups([path for _, path, _ in loose], images, names)
    extraction = _extraction(features, extract_threads or threads, max_image_size, sift)
    device = _extract_on(extraction, hw, sift)
    for group in groups:
        reader = pycolmap.ImageReaderOptions()
        reader.camera_model = camera_model or camera_meta.colmap_model(
            group["meta"], len(group["names"])
        )
        reader.camera_params = _camera_params(reader.camera_model, group["meta"], group["size"])
        pycolmap.extract_features(
            db_path, images, image_names=group["names"], camera_mode=pycolmap.CameraMode.SINGLE,
            reader_options=reader, extraction_options=extraction, device=device,
        )  # fmt: skip
    every = [*posed, *names]
    matching, said = _matching_options(db_path, threads, hw, allowed_gb, guided)
    pairs = {(a, b) for i, a in enumerate(names) for b in [*posed, *names[i + 1 :]]}
    seconds = sfm_pairs.matching_seconds(len(pairs), sfm_pairs.NOMINAL_THREADS, features)
    if seconds > match_minutes * 60 or len(pairs) > sfm_pairs.MAX_EXHAUSTIVE_PAIRS:
        tree = out / "vocabulary.bin"
        if sfm_pairs.build_vocabulary(db_path, tree, threads):
            found = sfm_pairs.retrieval_pairs(db_path, tree, threads=threads)
            loose_ones = set(names)
            pairs = {(names[i], names[j]) for i, j in sfm_pairs.sequential_pairs(len(names))}
            pairs |= {(a, b) for a, b in found if a in loose_ones or b in loose_ones}
            said["strategy"] = "retrieval"
    (out / "pairs.txt").write_text("".join(f"{a} {b}\n" for a, b in sorted(pairs)))
    pairing = pycolmap.ImportedPairingOptions()
    pairing.match_list_path = str(out / "pairs.txt")
    pycolmap.match_image_pairs(
        db_path, matching_options=matching, pairing_options=pairing,
        verification_options=_verification(), device=hw.device,
    )  # fmt: skip

    given, made = out / "posed", out / "registered"
    for path in (given, made):
        shutil.rmtree(path, ignore_errors=True)
        path.mkdir()
    rec.write(given)
    options = _pipeline(threads)
    options.multiple_models = False
    options.fix_existing_frames = True
    options.mapper.fix_existing_frames = True
    options.mapper.constant_cameras = set(rec.cameras)
    models = pycolmap.incremental_mapping(db_path, images, made, options=options, input_path=given)
    best = max(models.values(), key=lambda r: r.num_reg_images(), default=rec)
    if best.num_reg_images() > rec.num_reg_images():
        rec = best
    guarded = _guard(rec, set(names))  # those with poses are placed by the device (ADR-0002)
    main = _registered(rec)
    unplaced = placement(every, main, [], *_inliers(db_path), guarded)
    return rec, {
        "photos": len(every),
        "registered": len(main),
        "unregistered": len(unplaced),
        "unplaced": unplaced,
        "guarded": len(guarded),
        "without_poses": len(names),
        "without_poses_placed": sum(n in main for n in names),
        "matching": {"pairs": len(pairs)} | said,
    }


# The angle from the mean view within which nine photographs in ten make a survey's parallel views.
PARALLEL_DEG = 12.0
# A camera axis this far off level counts against a vertical, and no further.
ROLL_TOLERANCE_DEG = 12.0
# The vertical from level camera axes is not stated when it is less certain than this.
UNCERTAINTY_DEG = 4.0
# With fewer photographs than this agreeing on a level axis, other directions fit about as well
# and the best of them may lie on its side: 90 degrees off on a table photographed by hand.
CLEAR_SHARE = 0.75
# How far such a direction may be from the photographs' average up.
AVERAGE_DEG = 30.0


def _unit(v: np.ndarray) -> np.ndarray:
    return v / max(np.linalg.norm(v), 1e-12)


def _onto_z(up: np.ndarray) -> np.ndarray:
    z = np.array([0.0, 0.0, 1.0])
    axis, c = np.cross(up, z), float(up @ z)
    if c < -0.999999:
        return np.diag([1.0, -1.0, -1.0])
    k = np.array([[0, -axis[2], axis[1]], [axis[2], 0, -axis[0]], [-axis[1], axis[0], 0]])
    return np.eye(3) + k + k @ k / (1 + c)


def _spread(centres: np.ndarray | None) -> tuple[np.ndarray, np.ndarray] | None:
    """Eigenvalues (ascending) and axes of the camera centres; None when they say nothing."""
    if centres is None or len(centres) < 3:
        return None
    d = centres - centres.mean(axis=0)
    w, v = np.linalg.eigh(d.T @ d)
    return (w, v) if w[2] > 1e-12 else None


def _survey_up(views: np.ndarray, ups: np.ndarray, centres: np.ndarray | None):
    """The vertical of photographs that all look one way, when the path shows it was flown over
    the ground: legs flown both ways, or along the photographs' own up. A walk along a wall looks
    the same otherwise, and gets no answer."""
    spread = _spread(centres)
    if spread is None:
        return None
    w, axes = spread
    heading = np.linalg.eigh(ups.T @ ups)[1][:, 2]
    along = ups @ heading
    both_ways = np.mean(np.abs(along) > 0.9) > 0.7
    both_ways &= min(np.mean(along > 0.9), np.mean(along < -0.9)) > 0.2
    mean_up = ups.mean(axis=0)
    forward = np.linalg.norm(mean_up) > 0.5 and abs(axes[:, 2] @ _unit(mean_up)) > 0.6
    if not (both_ways or forward):
        return None
    view = _unit(views.mean(axis=0))
    if w[1] <= 0.05 * w[2]:  # one leg
        return -view
    normal = axes[:, 0]  # of the flight, which is level: true also for an oblique camera
    if abs(normal @ view) < 0.34:
        return None  # the path runs along the view: not a flight over what is seen
    return -normal if normal @ view > 0 else normal


def _as_held(found: list[tuple[float, float, np.ndarray]], average: np.ndarray) -> np.ndarray:
    """The best of the (score, share, up) found. In front of a wall a level line can fit as well as
    the vertical: where the best has the photographs lying on their side and another that as many
    agree with does not, the other one."""
    _, share, best = min(found, key=lambda f: f[0])
    if abs(best @ average) > 0.5:
        return best
    upright = [f for f in found if f[1] >= share - 0.05 and abs(f[2] @ average) > 0.7]
    return min(upright, key=lambda f: f[0])[2] if upright else best


def _level_up(xs: np.ndarray, ys: np.ndarray) -> tuple[np.ndarray, float, float]:
    """The direction most nearly perpendicular to one image axis of each photograph, whichever
    of the two is level (a photograph may be turned by 90 degrees); with the share of
    photographs that agree and its uncertainty in degrees."""
    limit = np.sin(np.radians(ROLL_TOLERANCE_DEG))

    def level(up):
        a, b = np.abs(xs @ up), np.abs(ys @ up)
        return np.where((a <= b)[:, None], xs, ys), np.minimum(a, b)

    def axes_of(up):
        axes, off = level(up)
        keep = axes[off < limit]
        return keep, off, np.linalg.eigvalsh(keep.T @ keep) if len(keep) >= 3 else None

    mean_up = -ys.mean(axis=0)
    starts = [*(-ys), *xs, mean_up, np.linalg.eigh(xs.T @ xs)[1][:, 0]]
    found_ups = []
    for up in (_unit(u) for u in starts):
        for _ in range(4):
            keep, _, w = axes_of(up)
            if w is None:
                break
            found = np.linalg.eigh(keep.T @ keep)[1][:, 0]
            up = found if found @ up >= 0 else -found
        keep, off, w = axes_of(up)
        # A level direction fits every unrolled photograph's y axis: it says nothing of up, and
        # neither do axes that are all parallel.
        if w is None or w[1] <= 1e-3 * w[2] or abs(up @ mean_up) <= 0.15:
            continue
        found_ups.append((float(np.sum(np.minimum(off, limit) ** 2)), len(keep) / len(xs), up))
    if not found_ups:
        return _unit(mean_up), 0.0, 180.0
    best = _as_held(found_ups, _unit(mean_up))
    keep, off, w = axes_of(best)
    noise = max(float(np.sqrt(np.mean(off[off < limit] ** 2))), np.sin(np.radians(1)))
    return best, len(keep) / len(xs), float(np.degrees(noise / np.sqrt(max(w[1], 1e-12))))


def _ring_up(views: np.ndarray, centres: np.ndarray | None) -> np.ndarray | None:
    """The normal of the plane the cameras stand in, when they look around it from many sides."""
    spread = _spread(centres)
    if spread is None:
        return None
    w, axes = spread
    if not (w[0] < 0.02 * w[1] and w[1] > 0.05 * w[2]):
        return None
    normal = axes[:, 0]
    flat = views - np.outer(views @ normal, normal)
    length = np.linalg.norm(flat, axis=1)
    if (
        length.mean() < 0.5
        or np.linalg.norm((flat / length[:, None].clip(1e-9)).mean(axis=0)) > 0.85
    ):
        return None
    return normal


def _average_up(ups: np.ndarray, views: np.ndarray) -> np.ndarray | None:
    """The photographs' own up on average, where they look around from many sides: each one's roll
    cancels out there. A look downwards leans it towards where the photographs look, unless they
    stand all round: that part is taken out. From one side there is no answer."""
    mean = ups.mean(axis=0)
    up = _unit(mean)
    flat = views - np.outer(views @ up, up)
    length = np.linalg.norm(flat, axis=1)
    one_way = np.linalg.norm((flat / length[:, None].clip(1e-9)).mean(axis=0))
    if np.linalg.norm(mean) < 0.6 or length.mean() < 0.4 or one_way > 0.6:
        return None
    for _ in range(20):
        sink = -(views @ up)
        ahead = views + np.outer(sink, up)
        ahead /= np.linalg.norm(ahead, axis=1)[:, None].clip(1e-9)
        level = np.sqrt(np.clip(1 - sink**2, 0, 1))
        unrolled = level[:, None] * up + sink[:, None] * ahead
        held = np.mean(np.sum(ups * unrolled, axis=1))
        up = _unit((ups - held * sink[:, None] * ahead).mean(axis=0))
    return up


def _vertical(
    xs: np.ndarray, ys: np.ndarray, views: np.ndarray, centres: np.ndarray | None
) -> tuple[np.ndarray | None, str, float]:
    ups = -ys
    mean_up = ups.mean(axis=0)
    off_mean = np.degrees(np.arccos(np.clip(views @ _unit(views.mean(axis=0)), -1, 1)))
    if len(views) >= 3 and np.percentile(off_mean, 90) < PARALLEL_DEG:
        up = _survey_up(views, ups, centres)
        return (up, "survey", 0.8) if up is not None else (None, "parallel views", 0.0)
    level, share, uncertainty = _level_up(xs, ys)
    ring = _ring_up(views, centres)
    if ring is not None and share < 0.7 and abs(ring @ mean_up) > 0.15:
        return ring if ring @ mean_up > 0 else -ring, "camera ring", 0.8
    if share >= 0.35 and uncertainty < UNCERTAINTY_DEG and abs(level @ mean_up) > 0.15:
        level = level if level @ mean_up > 0 else -level
        if share < CLEAR_SHARE:
            average = _average_up(ups, views)
            if average is not None:
                return average, "average camera up", 0.5
            if level @ _unit(mean_up) < np.cos(np.radians(AVERAGE_DEG)):
                return None, "level camera axes", 0.0
        return level, "level camera axes", round(share, 2)
    return None, "level camera axes", 0.0


def upright_rotation(
    rotations: list[np.ndarray], centres: np.ndarray | None = None
) -> tuple[np.ndarray, dict]:
    """The rotation that makes +z the vertical of a model in COLMAP's own frame, and how that was
    found: `determined`, `method`, `confidence` (0 to 1). Not determined is the identity: nothing
    in a set of photographs measures gravity, so a doubtful vertical is left alone.

    `rotations` are camera from world, `centres` the cameras' positions."""
    r = np.array(rotations)
    up, method, confidence = _vertical(r[:, 0], r[:, 1], r[:, 2], centres)
    info = {"determined": up is not None, "method": method, "confidence": confidence}
    if up is not None:  # nothing measures gravity: an estimate, and from what
        flown = method == "survey"
        info["from"] = "the path flown" if flown else "how the camera was held"
    return (np.eye(3) if up is None else _onto_z(_unit(up))), info


def _make_upright(rec: pycolmap.Reconstruction) -> dict:
    """Turn the model upright where that can be told, and put the middle of its points at the
    origin; scale unchanged."""
    images = [rec.image(i) for i in rec.reg_image_ids()]
    turn, info = upright_rotation(
        [img.cam_from_world().rotation.matrix() for img in images],
        np.array([img.projection_center() for img in images]),
    )
    xyz = np.array([p.xyz for p in rec.points3D.values()])
    centre = turn @ np.median(xyz, axis=0) if len(xyz) else np.zeros(3)
    rec.transform(pycolmap.Sim3d(1.0, pycolmap.Rotation3d(turn), -centre))
    return info


def _place_by_gps(
    rec: pycolmap.Reconstruction,
    positions: dict[str, dict] | None,
    upright: dict,
    precise: bool = False,
) -> tuple[dict | None, dict]:
    """The model brought to GPS metres and east-north-up where the positions of its photographs,
    by file name, allow it (recon.gps): size and up together about the model's zero, the size
    alone for a nearly straight flight. Returns what was found (None when no placed photograph
    has a position) and what is now known of which way is up."""
    cameras = [
        {"photo_id": img.name, "position": img.projection_center()}
        for img in (rec.image(i) for i in rec.reg_image_ids())
    ]
    found = gps.evaluate(cameras, positions, precise) if positions else None
    if found is None or not found["usable"]:
        return found, upright
    found["up_applied"] = found.pop("up") is not None
    turn = np.eye(3)
    if found["up_applied"]:
        turn = np.array(found["rotation"])
        upright = {"determined": True, "method": "gps positions"}
    scale = found["metres_per_model_unit"]
    rec.transform(pycolmap.Sim3d(scale, pycolmap.Rotation3d(turn), np.zeros(3)))
    return found | {"turn": turn}, upright


def _said_of_positions(
    rec: pycolmap.Reconstruction, said: dict, upright: dict, *, metric: bool
) -> dict:
    """The stats' `positions`, what precise positions did, and `bend_risk` for a flight straight
    down from one height that none straightened or agrees with. `rec` is upright; `metric`, its
    units are metres."""
    # Cameras alone say it: nothing of it needs metres or a position.
    flown = sfm_checks.straight_down(rec) if upright.get("determined") else None
    found: dict = {}
    sound = said.get("applied") or said.get("why") == sfm_precise.AGREES
    if said:
        if sound and flown and metric:
            said["height_m"] = 0.01 * flown
        found["positions"] = said | {"statement": sfm_precise.statement(said)}
    if flown and not sound:
        found["bend_risk"] = True
    return found


def _settle_gps(found: dict | None, scale: dict) -> dict:
    """The stats' `scale` with what GPS did. Printed markers are the more exact: where they sized
    the model, GPS keeps up and the place, and its size is a check on theirs."""
    if found is None:
        return scale
    markers_factor = (scale.get("markers") or {}).get("metres_per_unit")
    by_markers = scale["scale"] == "scaled-by-markers"
    turn = found.pop("turn", None)
    source, target = (np.array(found.pop(k, [0, 0, 0])) for k in ("source_mean", "target_mean"))
    found.pop("rotation", None)
    size = found.pop("metres_per_model_unit", None)
    if found["usable"]:
        factor = markers_factor if by_markers else 1.0
        if found["up_applied"]:
            found["offset_m"] = (target - factor * size * turn @ source).tolist()
        if by_markers:
            found["over_markers"] = 1 / factor - 1
        else:
            scale = {**scale, "scale": "metric-from-priors"}
    return scale | {"gps": found}


def _scale_by_markers(out: Path) -> dict | None:
    """Printed markers in the undistorted photographs give the model metres (recon.markers): the
    model in `out` (sparse/0 and undistorted/) is scaled in place. None when no marker is seen;
    markers that do not agree are reported (`refused`) and the model is left as it is."""
    und = out / "undistorted"
    rec = pycolmap.Reconstruction(und / "sparse")
    projections, images = {}, {}
    for img in rec.images.values():
        k = rec.cameras[img.camera_id].calibration_matrix()
        projections[img.name] = k @ img.cam_from_world().matrix()
        images[img.name] = und / "images" / img.name
    found = markers.locate(projections, images)
    got = markers.scale(found)
    if got is None or got.get("refused"):
        return got
    factor = got["metres_per_unit"]
    sim = pycolmap.Sim3d(factor, pycolmap.Rotation3d(np.eye(3)), np.zeros(3))
    rec.transform(sim)
    rec.write(und / "sparse")
    rec.write_text(und / "sparse_txt")
    model = pycolmap.Reconstruction(out / "sparse" / "0")
    model.transform(sim)
    model.write(out / "sparse" / "0")
    got["reference_points"] = {
        str(mid): (c.mean(axis=0) * factor).round(4).tolist() for mid, c in found.corners.items()
    }
    return got


# A second mapping round continues the largest model and takes a photograph with fewer points in
# common than the first round asks for; it is kept only if the fit stays this close.
RELAXED_MIN_INLIERS = 15
RELAXED_WORSE_PX = 0.15
# Each photograph that joins so must hold up on its own: as many triangulated points as it was
# admitted with (the first round ends with as few as 22 on Kitchen2), and a mean error of its own
# this far over the first model's at most (the worst of its first round sits 0.7 px over).
RELAXED_OWN_WORSE_PX = 1.0
# A photograph that joins so on few points can hold up on them and be wrong: they are triangulated
# with it, and agree with its pose by construction. One under `_weak_limit` is placed again from
# the points that stand without it, in whichever round it joined. ETH3D kicker, 2026-12-28:
# 22 points and 49 degrees off in 16 of 40 extensions, the next weakest photograph 180 points.
RELAXED_WEAK_POINTS = 100
# The count of points grows with the features and the working size, so few is also few beside the
# model's other photographs: on Linux kicker's was 131 points and 23.7 degrees off where the median
# had 1,960 and the next weakest, placed right, 215.
RELAXED_WEAK_SHARE = 0.1
# Placements tried, each from this share of those points, so that no single one decides.
RELAXED_TRIALS = 20
RELAXED_TRIAL_SHARE = 0.75
# How far a placement may land from the model's and still agree: degrees turned, and the camera
# centre's move as a share of the cameras' extent.
RELAXED_AGREE_DEG = 5.0
RELAXED_AGREE_CENTRE = 0.05
# Placements can agree and be wrong when most of those points fit no pose: kicker, 3.4 degrees off
# with 20 of 20 agreeing and 8 of 22 points fitting. So this share of them, or RELAXED_MIN_INLIERS
# of them, must lie within RELAXED_FIT_PX (the absolute pose estimator's own limit) of where the
# model's pose sees them.
RELAXED_FIT_PX = 12.0
RELAXED_FIT_SHARE = 0.5
# Every photograph placed by the images alone, whichever round placed it, holds up on its own. On
# ETH3D kicker a photograph placed 3.4 and 22.7 degrees wrong rested on 13 and 2 points; no other
# set measured had a photograph under 16, or one more than 0.72 px over its model (2026-12-25).
GUARD_MIN_POINTS = 15
GUARD_OWN_WORSE_PX = 1.0
# The agreement check. A photograph's own points say nothing of the matches the model leaves out,
# so its verified matches with the placed photographs are asked too: how many lie within AGREE_PX of
# the epipolar geometry of the two poses. All the figures below are of 2026-12-26.
#
# One photograph is wrong when under GUARD_MIN_AGREEING of its matches agree and under
# GUARD_MIN_PARTNER of those with its strongest partner (the most matches), which is as a rule the
# photograph beside it. ETH3D courtyard, placed on another stretch of a repeating facade: 0.15 to
# 0.18 overall, 0.02 with the strongest partner; misplaced in a kitchen capture: 0.00 with it. The
# overall share alone is not enough there: photographs not shown to be wrong reach 0.30 (false
# matches between like cabinet fronts), with 0.23 to 0.83 for the strongest partner. One of them
# (0.23) has a second place most runs give it, 12 degrees off, that this limit lets through.
#
# A group placed wrong together agrees with itself, so it is found as a graph: photographs are
# joined by a pair of GUARD_EDGE_MATCHES matches or more of which GUARD_EDGE_AGREEING agree, and a
# group of two or more cut off from the largest is wrong when under GUARD_MIN_AGREEING of its
# matches with the largest agree. In that kitchen, 15 photographs placed 14 scene sizes away: 0.24
# across, 0.71 within. Every model placed rightly (kitchen, a second kitchen) was one group and
# single photographs, at 15 to 50 matches and 0.3 to 0.5 agreeing; at 0.7 they fell apart.
AGREE_PX = 4.0
GUARD_MIN_AGREEING = 0.4
GUARD_MIN_PARTNER = 0.2
GUARD_EDGE_MATCHES = 30
GUARD_EDGE_AGREEING = 0.5
# Photographs whose rays the check holds: at 20,000 keypoints each, under 0.25 GB.
AGREE_RAYS_HELD = 1000
# Why a photograph is not in the model: fewer keypoints than this say nothing, and fewer verified
# matches with one placed photograph than COLMAP's `abs_pose_min_num_inliers` cannot place it.
FEW_FEATURES = 100
PLACEABLE_INLIERS = 30


def _matching_options(
    db_path: Path, threads: int, hw, allowed_gb: float | None, asked: str | None = None
):
    """The options to match with and what to report of them. Guided matching runs on as many of
    `threads` as its memory allows; the `threads` reported are matching's alone."""
    matching = pycolmap.FeatureMatchingOptions()
    # A second search along each pair's geometry: on a kitchen's plain fronts and speckled stone it
    # placed 134 of 149 photographs in one piece where the first search placed 108 in two. Its
    # memory goes with keypoints squared (recon.stages.memory), so it gets threads of its own.
    guided = 0 if asked == "off" else threads
    if allowed_gb and asked != "off":
        db = pycolmap.Database.open(db_path)
        counts = [db.num_keypoints_for_image(i.image_id) for i in db.read_all_images()]
        db.close()
        guided = memory.guided_threads(allowed_gb, counts, threads)
        if not guided and asked == "required":
            raise memory.StageMemoryError(
                f"sfm/colmap cannot match guided within {allowed_gb:.1f} GB: it takes a node with"
                " more memory",
                step="sfm/colmap",
                limit_bytes=allowed_gb * 1e9,
            )
    matching.guided_matching = guided > 0
    matching.num_threads = guided or threads
    matching.use_gpu = hw.gpu
    said = {"guided": matching.guided_matching, "threads": matching.num_threads}
    log.info(
        "%s matching on %d threads",
        "guided" if matching.guided_matching else "unguided",
        matching.num_threads,
    )
    return matching, said


def _match(
    db_path: Path,
    names: list[str],
    out: Path,
    kind: str | None,
    threads: int,
    hw,
    features: int,
    minutes: float,
    allowed_gb: float | None,
    guided: str | None = None,
) -> dict:
    """Match the photographs `names` (in capture order) as `kind` says, or as `recon.sfm_pairs`
    decides for them."""
    matching, said = _matching_options(db_path, threads, hw, allowed_gb, guided)
    kind = kind or sfm_pairs.strategy(len(names), sfm_pairs.NOMINAL_THREADS, features, minutes)
    if kind == "exhaustive":
        pycolmap.match_exhaustive(
            db_path, matching_options=matching, verification_options=_verification(),
            device=hw.device,
        )  # fmt: skip
        return {"strategy": kind, "pairs": len(names) * (len(names) - 1) // 2} | said
    pairs = {(names[i], names[j]) for i, j in sfm_pairs.sequential_pairs(len(names))}
    tree = out / "vocabulary.bin"
    closed = sfm_pairs.build_vocabulary(db_path, tree, threads)
    if closed:
        pairs |= sfm_pairs.retrieval_pairs(db_path, tree, threads=threads)
    (out / "pairs.txt").write_text("".join(f"{a} {b}\n" for a, b in sorted(pairs)))
    pairing = pycolmap.ImportedPairingOptions()
    pairing.match_list_path = str(out / "pairs.txt")
    pycolmap.match_image_pairs(
        db_path, matching_options=matching, pairing_options=pairing,
        verification_options=_verification(), device=hw.device,
    )  # fmt: skip
    return {"strategy": kind, "pairs": len(pairs), "loop_closure": closed} | said


def _inliers(db_path: Path) -> tuple[dict[str, int], dict[str, dict[str, int]]]:
    """Each photograph's keypoints, and its verified matches with each other one."""
    db = pycolmap.Database.open(db_path)
    try:
        names = {i.image_id: i.name for i in db.read_all_images()}
        keypoints = {n: db.num_keypoints_for_image(i) for i, n in names.items()}
        found: dict[str, dict[str, int]] = {n: {} for n in names.values()}
        # The counts alone: every pair's inlier matches of a large set do not fit in memory.
        for pair_id, count in zip(*db.read_two_view_geometry_num_inliers(), strict=True):
            a, b = (names[i] for i in pycolmap.pair_id_to_image_pair(pair_id))
            found[a][b] = found[b][a] = count
    finally:
        db.close()
    return keypoints, found


def _registered(rec: pycolmap.Reconstruction) -> set[str]:
    return {rec.image(i).name for i in rec.reg_image_ids()}


def keypoint_counts(db_path: Path) -> dict[str, int]:
    """Each photograph's keypoints by its name in the database; empty without one."""
    if not db_path.is_file():
        return {}
    db = pycolmap.Database.open(db_path)
    try:
        return {i.name: db.num_keypoints_for_image(i.image_id) for i in db.read_all_images()}
    finally:
        db.close()


def own_fit(rec: pycolmap.Reconstruction, image_id: int) -> tuple[int, float]:
    """A photograph's triangulated points, and the mean distance in pixels of each from where the
    camera sees it."""
    image = rec.image(image_id)
    camera = rec.cameras[image.camera_id]
    pose = image.cam_from_world()
    errors = []
    for point in image.points2D:
        if not point.has_point3D():
            continue
        seen = camera.img_from_cam(pose * rec.points3D[point.point3D_id].xyz)
        if seen is not None:  # behind the camera
            errors.append(float(np.linalg.norm(seen - point.xy)))
    return len(errors), float(np.mean(errors)) if errors else float("inf")


def _take_out(
    rec: pycolmap.Reconstruction, names: set[str], min_points: int, limit_px: float
) -> dict[str, tuple[int, float]]:
    """Take out of `rec` those of `names` that do not hold up on their own; each one's triangulated
    points and mean error."""
    refused, frames = {}, []
    for image_id in rec.reg_image_ids():
        image = rec.image(image_id)
        if image.name in names:
            points, error = own_fit(rec, image_id)
            if points < min_points or error > limit_px:
                refused[image.name] = (points, error)
                frames.append(image.frame_id)
    for frame_id in frames:
        rec.deregister_frame(frame_id)
    return refused


def _guard(rec: pycolmap.Reconstruction, names: set[str]) -> dict[str, tuple[int, float]]:
    """`_take_out` until all of `names` that stay hold up: one that goes takes points with it."""
    limit_px = rec.compute_mean_reprojection_error() + GUARD_OWN_WORSE_PX
    refused = {}
    while found := _take_out(rec, names, GUARD_MIN_POINTS, limit_px):
        refused |= found
    return refused


def _agreeing(
    rec: pycolmap.Reconstruction, db_path: Path, within_px: float | None = None
) -> list[tuple[str, str, int, int]]:
    """For each verified pair of placed photographs: their names, the matches that agree with the
    model's two poses (`within_px`, else AGREE_PX), and all of them. Angles between rays, so that
    any lens is measured alike."""
    placed = {rec.image(i).name: rec.image(i) for i in rec.reg_image_ids()}
    found = []
    db = pycolmap.Database.open(db_path)
    try:
        names = {i.image_id: i.name for i in db.read_all_images()}

        # Held for a few photographs, not for all: at 10,000 they would be about a GB beside the
        # model, which the stage's memory need does not count.
        @functools.lru_cache(maxsize=AGREE_RAYS_HELD)
        def bearings(image_id: int) -> np.ndarray:
            camera = rec.cameras[placed[names[image_id]].camera_id]
            xy = camera.cam_from_img(db.read_keypoints(image_id)[:, :2].astype(np.float64))
            ray = np.column_stack([xy, np.ones(len(xy))])
            return (ray / np.linalg.norm(ray, axis=1, keepdims=True)).astype(np.float32)

        for pair_id, count in zip(*db.read_two_view_geometry_num_inliers(), strict=True):
            i, j = pycolmap.pair_id_to_image_pair(pair_id)
            a, b = names[i], names[j]
            if not count or a not in placed or b not in placed:
                continue
            matches = db.read_two_view_geometry(i, j).inlier_matches
            x, y = bearings(i)[matches[:, 0]], bearings(j)[matches[:, 1]]
            first, second = placed[a].cam_from_world(), placed[b].cam_from_world()
            turn = second.rotation.matrix() @ first.rotation.matrix().T
            step = second.translation - turn @ first.translation
            step = step / max(np.linalg.norm(step), 1e-12)
            cross = np.array(
                [[0, -step[2], step[1]], [step[2], 0, -step[0]], [-step[1], step[0], 0]]
            )
            essential = cross @ turn
            in_b, in_a = x @ essential.T, y @ essential  # each ray's epipolar plane's normal
            product = np.abs(np.sum(y * in_b, axis=1))
            narrower = np.minimum(np.linalg.norm(in_a, axis=1), np.linalg.norm(in_b, axis=1))
            off = product / np.maximum(narrower, 1e-12)
            # Where the camera only turned there is no epipolar geometry, only the turn.
            off = np.minimum(off, np.linalg.norm(x @ turn.T - y, axis=1))
            focal = min(rec.cameras[placed[n].camera_id].mean_focal_length() for n in (a, b))
            limit = within_px or AGREE_PX
            found.append((a, b, int(np.sum(off * focal < limit)), len(matches)))
    finally:
        db.close()
    return found


def _apart(pairs: list[tuple[str, str, int, int]]) -> set[str]:
    """The photographs of the groups that agree within themselves and not with the largest group
    (`_agreeing`'s pairs)."""
    root: dict[str, str] = {name: name for pair in pairs for name in pair[:2]}

    def find(name: str) -> str:
        while root[name] != name:
            root[name] = root[root[name]]
            name = root[name]
        return name

    for a, b, ok, count in pairs:
        if count >= GUARD_EDGE_MATCHES and ok >= GUARD_EDGE_AGREEING * count:
            root[find(a)] = find(b)
    groups: dict[str, set[str]] = {}
    for name in root:
        groups.setdefault(find(name), set()).add(name)
    if not groups:
        return set()
    largest = min(groups.values(), key=lambda g: (-len(g), min(g)))
    # Each other group's agreeing and all matches with the largest, in one pass over the pairs.
    across: dict[str, tuple[int, int]] = {}
    for a, b, ok, count in pairs:
        if (a in largest) != (b in largest):
            key = find(b if a in largest else a)
            agree, total = across.get(key, (0, 0))
            across[key] = (agree + ok, total + count)
    return {
        name
        for key, (agree, total) in across.items()
        if len(groups[key]) > 1 and agree < GUARD_MIN_AGREEING * total
        for name in groups[key]
    }


def _contradicted(pairs: list[tuple[str, str, int, int]]) -> str | None:
    """The photograph whose matches contradict its pose the most, among those that its strongest
    partner contradicts too; None when there is none."""
    agree: dict[str, int] = {}
    total: dict[str, int] = {}
    strongest: dict[str, tuple[int, int]] = {}  # matches and agreeing ones
    for a, b, ok, count in pairs:
        for name in (a, b):
            agree[name] = agree.get(name, 0) + ok
            total[name] = total.get(name, 0) + count
            strongest[name] = max(strongest.get(name, (0, 0)), (count, ok))
    wrong = [
        name
        for name, (count, ok) in strongest.items()
        if agree[name] < GUARD_MIN_AGREEING * total[name] and ok < GUARD_MIN_PARTNER * count
    ]
    return min(wrong, key=lambda n: (agree[n] / total[n], n), default=None)


def _take_out_disagreeing(
    rec: pycolmap.Reconstruction, db_path: Path
) -> dict[str, tuple[int, float]]:
    """Take out of `rec` the groups that stand apart, then one by one, the worst first, the
    photographs their matches contradict; each one's triangulated points and mean error."""
    pairs = _agreeing(rec, db_path)
    ids = {rec.image(i).name: i for i in rec.reg_image_ids()}
    refused: dict[str, tuple[int, float]] = {}
    while True:
        found = _apart(pairs)
        if not found and (one := _contradicted(pairs)):
            found = {one}
        if not found:
            return refused
        # Every fit before any leaves: one that goes takes points with it.
        refused |= {name: own_fit(rec, ids[name]) for name in sorted(found)}
        for name in found:
            rec.deregister_frame(rec.image(ids[name]).frame_id)
        pairs = [p for p in pairs if p[0] not in found and p[1] not in found]


def _place_again(
    rec: pycolmap.Reconstruction,
    db_path: Path,
    folder: Path,
    out: Path,
    threads: int,
    turn: int = 0,
) -> tuple[pycolmap.Reconstruction, dict[str, tuple[int, float]]]:
    """`rec` with every photograph its matches contradict taken out and, now that its neighbours
    are in the model, placed afresh; and the names that could not be."""
    first = _take_out_disagreeing(rec, db_path)
    if not first or rec.num_reg_images() < 2:  # nothing to continue from
        return rec, first
    given, made = out / "replace_from", out / "replaced"
    for path in (given, made):
        shutil.rmtree(path, ignore_errors=True)
        path.mkdir()
    rec.write(given)
    options = _pipeline(threads, turn)
    options.multiple_models = False
    models = pycolmap.incremental_mapping(db_path, folder, made, options=options, input_path=given)
    again = max(models.values(), key=lambda r: r.num_reg_images(), default=None)
    if again is None or again.num_reg_images() <= rec.num_reg_images():
        return rec, first
    refused = _take_out_disagreeing(again, db_path)
    missing = first.keys() - _registered(again)
    return again, {n: first[n] for n in missing} | refused


def _seen_without(
    rec: pycolmap.Reconstruction, db: pycolmap.Database, pairs: list[tuple[int, int]], image_id: int
) -> list[tuple[int, int]]:
    """The keypoints of a photograph that its verified matches tie to a point of `rec` which two
    other photographs see: each keypoint's index and the point's id."""
    found = set()
    for i, j in pairs:
        other = j if i == image_id else i
        if not rec.exists_image(other) or not rec.image(other).has_pose:
            continue
        points = rec.image(other).points2D
        for match in db.read_two_view_geometry(i, j).inlier_matches:
            mine, theirs = match if i == image_id else match[::-1]
            point = points[int(theirs)]
            if point.has_point3D():
                track = rec.points3D[point.point3D_id].track.elements
                if sum(e.image_id != image_id for e in track) >= 2:
                    found.add((int(mine), point.point3D_id))
    return sorted(found)


def _onto(rec: pycolmap.Reconstruction, other: pycolmap.Reconstruction) -> pycolmap.Sim3d:
    """From `rec`'s frame to `other`'s, by the cameras both have: the mapper moves and rescales a
    model it continues. Two points beside each centre hold the turn where centres lie on a line."""
    shared = [i for i in rec.reg_image_ids() if other.image(i).has_pose]
    ends = []
    for model in (rec, other):
        poses = [model.image(i).cam_from_world() for i in shared]
        centres = np.array([model.image(i).projection_center() for i in shared])
        step = np.sqrt(np.mean(np.sum((centres - centres.mean(axis=0)) ** 2, axis=1)))
        axes = [np.array([p.rotation.matrix()[k] for p in poses]) for k in (1, 2)]
        ends.append(np.vstack([centres, *(centres + step * a for a in axes)]))
    return pycolmap.estimate_sim3d(*ends)


def _weak_limit(points: list[int]) -> int:
    """Under how many triangulated points a photograph is weak, in a model whose photographs have
    these."""
    median = float(np.median(points)) if points else 0.0
    return max(RELAXED_WEAK_POINTS, int(np.ceil(RELAXED_WEAK_SHARE * median)))


def _points(rec: pycolmap.Reconstruction) -> dict[int, int]:
    return {i: own_fit(rec, i)[0] for i in rec.reg_image_ids()}


def _weak(rec: pycolmap.Reconstruction, names: set[str]) -> dict[int, str]:
    """Those of `names` in `rec` on under `_weak_limit` triangulated points, by image id."""
    points = _points(rec)
    limit = _weak_limit(list(points.values()))
    return {
        i: rec.image(i).name for i, n in points.items() if rec.image(i).name in names and n < limit
    }


def _fitting(
    xy: np.ndarray, xyz: np.ndarray, camera: pycolmap.Camera, pose: pycolmap.Rigid3d
) -> int:
    """How many of these points a camera at `pose` sees within RELAXED_FIT_PX of their keypoints."""
    count = 0
    for keypoint, point in zip(xy, xyz, strict=True):
        seen = camera.img_from_cam(pose * point)
        count += seen is not None and bool(np.linalg.norm(seen - keypoint) <= RELAXED_FIT_PX)
    return count


def _deregister(rec: pycolmap.Reconstruction, names) -> None:
    for image_id in list(rec.reg_image_ids()):
        if rec.image(image_id).name in names:
            rec.deregister_frame(rec.image(image_id).frame_id)


def _unconfirmed(
    rec: pycolmap.Reconstruction,
    before: pycolmap.Reconstruction,
    db_path: Path,
    names: set[str],
    fits: dict[str, dict] | None = None,
) -> dict[str, tuple[int, float]]:
    """Those of `names` in `rec` that have few points and that the points standing without them do
    not confirm: too few of those fit the pose (RELAXED_FIT_SHARE), or placing again does not bring
    it back. `before` is the model they joined, or `rec` itself where there is none. Each one's
    triangulated points and mean error. `fits` is told, of each one refused, how many of the
    standing points it saw fit its pose."""
    weak = _weak(rec, names)
    if not weak:
        return {}
    centres = [rec.image(i).projection_center() for i in rec.reg_image_ids()]
    reach = RELAXED_AGREE_CENTRE * float(np.linalg.norm(np.ptp(centres, axis=0)))
    moved = _onto(before, rec)
    refused = {}
    db = pycolmap.Database.open(db_path)
    try:
        ids, counts = db.read_two_view_geometry_num_inliers()
        pairs = [pycolmap.pair_id_to_image_pair(p) for p, n in zip(ids, counts, strict=True) if n]
        for image_id, name in sorted(weak.items()):
            image = rec.image(image_id)
            mine = [pair for pair in pairs if image_id in pair]
            # Of the two, the more telling: `before` owes nothing to any photograph that joined,
            # and a piece that joined is held by its own points, which `before` does not have.
            early = _seen_without(before, db, mine, image_id)
            late = _seen_without(rec, db, mine, image_id)
            if len(early) >= len(late):
                seen = [(k, moved * before.points3D[p].xyz) for k, p in early]
            else:
                seen = [(k, rec.points3D[p].xyz) for k, p in late]
            keypoints = db.read_keypoints(image_id)
            xy = np.array([keypoints[k, :2] for k, _ in seen], dtype=np.float64)
            xyz = np.array([xyz for _, xyz in seen])
            camera, pose = rec.cameras[image.camera_id], image.cam_from_world()
            fitting = _fitting(xy, xyz, camera, pose)
            if (
                fitting < min(RELAXED_MIN_INLIERS, RELAXED_FIT_SHARE * len(seen))
                or _placements_agreeing(xy, xyz, camera, pose, reach) < RELAXED_TRIALS / 2
            ):
                refused[name] = own_fit(rec, image_id)
                if fits is not None:
                    fits[name] = {
                        "points": refused[name][0],
                        "fitting": fitting,
                        "seen": len(seen),
                    }
    finally:
        db.close()
    return refused


def _placements_agreeing(
    xy: np.ndarray,
    xyz: np.ndarray,
    camera: pycolmap.Camera,
    pose: pycolmap.Rigid3d,
    reach: float,
) -> int:
    """How many of RELAXED_TRIALS placements from a share of these points land at `pose`."""
    take = int(np.ceil(RELAXED_TRIAL_SHARE * len(xy)))
    if take < 4:  # three points place a camera, a fourth tells its solutions apart
        return 0
    draw = np.random.default_rng(SEED)
    centre = -pose.rotation.matrix().T @ pose.translation
    agreeing = 0
    for trial in range(RELAXED_TRIALS):
        some = draw.choice(len(xy), take, replace=False)
        options = pycolmap.AbsolutePoseEstimationOptions()
        options.ransac.random_seed = SEED + trial
        found = pycolmap.estimate_and_refine_absolute_pose(xy[some], xyz[some], camera, options)
        if found is None:
            continue
        turn = found["cam_from_world"].rotation.matrix()
        cos = (np.trace(turn @ pose.rotation.matrix().T) - 1) / 2
        away = -turn.T @ found["cam_from_world"].translation - centre
        agreeing += bool(
            np.degrees(np.arccos(np.clip(cos, -1, 1))) <= RELAXED_AGREE_DEG
            and np.linalg.norm(away) <= reach
        )
    return agreeing


def _extend(
    rec: pycolmap.Reconstruction,
    db_path: Path,
    folder: Path,
    out: Path,
    threads: int,
    said: dict | None = None,
    turn: int = 0,
) -> tuple[pycolmap.Reconstruction, set[str], dict[str, tuple[int, float]]]:
    """`rec` continued with relaxed registration (the photographs of other pieces that share
    points with it join it), the names that joined so and the names refused because their own fit
    is poor or their pose is not confirmed (`_unconfirmed`); `rec` itself when nothing joins or
    the whole fit gets worse. `said` is the pass's `weak` block, told of this round."""
    said = {"refused": {}} if said is None else said
    said["second_round"] = {"judged": False, "why": "no photograph joined"}
    given, made = out / "extend_from", out / "extended"
    for path in (given, made):
        shutil.rmtree(path, ignore_errors=True)
        path.mkdir()
    rec.write(given)
    options = _pipeline(threads, turn)
    options.multiple_models = False
    options.mapper.abs_pose_min_num_inliers = RELAXED_MIN_INLIERS
    options.mapper.max_reg_trials = 5
    models = pycolmap.incremental_mapping(db_path, folder, made, options=options, input_path=given)
    better = max(models.values(), key=lambda r: r.num_reg_images(), default=None)
    if better is None or better.num_reg_images() <= rec.num_reg_images():
        return rec, set(), {}
    mean = rec.compute_mean_reprojection_error()
    if better.compute_mean_reprojection_error() > mean + RELAXED_WORSE_PX:
        said["second_round"]["why"] = "the whole fit got worse"
        return rec, set(), {}
    limit = _weak_limit(list(_points(better).values()))
    said["second_round"] = {"judged": True, "under_points": limit}
    added = _registered(better) - _registered(rec)
    refused = _take_out(better, added, RELAXED_MIN_INLIERS, mean + RELAXED_OWN_WORSE_PX)
    # All are judged before any leaves: one that goes takes points with it.
    unconfirmed = _unconfirmed(better, rec, db_path, added - refused.keys(), said["refused"])
    _deregister(better, unconfirmed)
    refused |= unconfirmed
    if better.num_reg_images() <= rec.num_reg_images():
        return rec, set(), refused
    return better, added - refused.keys(), refused


def placement(
    names: list[str],
    main: set[str],
    others: list[set[str]],
    keypoints: dict[str, int],
    inliers: dict[str, dict[str, int]],
    refused: Mapping[str, tuple[int, float]] | None = None,
) -> list[dict]:
    """The photographs outside the main model, each with why: `not positioned reliably` (`refused`,
    with its `points` and `own_error_px`), `no features`, `too few matches` with every placed one,
    `separate piece` (in a model of its own) or `not positioned`."""
    refused = refused or {}
    found = []
    for name in names:
        if name in main:
            continue
        best = max((n for other, n in inliers.get(name, {}).items() if other in main), default=0)
        if name in refused:
            why = "not positioned reliably"
        elif keypoints.get(name, 0) < FEW_FEATURES:
            why = "no features"
        elif any(name in other for other in others):
            why = "separate piece"
        elif best < PLACEABLE_INLIERS:
            why = "too few matches"
        else:
            why = "not positioned"
        entry = {"name": name, "why": why, "best_inliers": best}
        if name in refused:
            points, error = refused[name]
            entry |= {"points": points, "own_error_px": round(error, 3) if points else None}
        found.append(entry)
    return found


def _camera_groups(images: list[Path], folder: Path, names: list[str] | None = None) -> list[dict]:
    """The photographs written upright into `folder` (000000.jpg onwards, in the order given,
    which sequential matching pairs by), grouped by camera: make, model, lens, focal length and
    size as taken, and the body where the files give its serial number. A photograph that says
    none of these is grouped by size."""
    folder.mkdir(parents=True, exist_ok=True)
    written = []
    for i, src in enumerate(images):
        meta = camera_meta.read(src)
        name = names[i] if names else f"{i:06d}.jpg"
        with Image.open(src) as im:
            # Upright in pixels as the camera was held, so a portrait photograph's up is up.
            rgb = ImageOps.exif_transpose(im).convert("RGB")
        if not (folder / name).exists():
            rgb.save(folder / name, quality=95, exif=camera_meta.to_exif(meta))
        said = tuple(meta.get(k) for k in ("make", "model", "lens", "focal_mm", "f35"))
        written.append(((*said, *meta["original"], *rgb.size), meta, rgb.size, name))
    bodies: dict[tuple, set[str]] = {}
    for key, meta, _, _ in written:
        if body := meta.get("body"):
            bodies.setdefault(key, set()).add(body)
    groups: dict[tuple, dict] = {}
    for key, meta, size, name in written:
        # Where only one body is named, the files without its number are its too.
        named = bodies.get(key, set())
        body = next(iter(named)) if len(named) == 1 else meta.get("body")
        group = groups.setdefault((key, body), {"meta": meta, "size": size, "names": []})
        if body and not group["meta"].get("body"):
            group["meta"] = meta | {"body": body}
        group["names"].append(name)
    return list(groups.values())


def _camera_params(
    model: str,
    meta: dict,
    size: tuple[int, int],
    port: str | None = None,
    fisheye: bool | None = None,
) -> str:
    """The model's starting parameters when the focal length is known, else "" for COLMAP's own."""
    focal = camera_meta.focal_pixels(meta, size, fisheye)
    if focal is None and "FISHEYE" in model:
        focal = 0.5 * max(size)
    if focal is None:
        return ""
    if meta.get("f35"):
        focal *= PORT_FOCAL.get(port, 1.0)
    return pycolmap.Camera.create_from_model_name(1, model, focal, *size).params_to_string()


def _parallel(rec: pycolmap.Reconstruction) -> bool:
    """Whether nine photographs in ten look the same way."""
    views = np.array(
        [rec.image(i).cam_from_world().rotation.matrix()[2] for i in rec.reg_image_ids()]
    )
    off = np.degrees(np.arccos(np.clip(views @ _unit(views.mean(axis=0)), -1, 1)))
    return bool(np.percentile(off, 90) < PARALLEL_DEG)


def _camera_id(db_path: Path, name: str) -> int:
    db = pycolmap.Database.open(db_path)
    try:
        return next(i.camera_id for i in db.read_all_images() if i.name == name)
    finally:
        db.close()


def _set_prior_flags(
    db_path: Path,
    priors: dict[str, float],
    unsure: bool,
    start_only: set[str] = frozenset(),
) -> dict[int, float]:
    """`priors` (by photograph) by camera id; `unsure`: COLMAP is told the focal length it starts
    from is not the camera's, and searches about it. It is told so too of the cameras of
    `start_only`, whose focal length is borrowed (ADR-0057).

    Not for a fisheye: COLMAP marks every pair of one without a focal length degenerate, as it
    cannot be recovered from a fundamental matrix. A fisheye is verified with the one it starts
    from, which bundle adjustment refines; `priors` alone says what may be held."""
    db = pycolmap.Database.open(db_path)
    try:
        images = db.read_all_images()
        found = {i.camera_id: priors[i.name] for i in images if i.name in priors}
        loose = {i.camera_id for i in images if i.name in start_only}
        for camera in db.read_all_cameras():
            fisheye = "FISHEYE" in camera.model.name
            if fisheye or unsure or camera.camera_id in loose:
                camera.has_prior_focal_length = fisheye
                db.update_camera(camera)
    finally:
        db.close()
    return found


def _named(meta: dict) -> str:
    return " ".join(v for v in (meta.get("make"), meta.get("model")) if v)


def _guessed(groups: list[dict]) -> str | None:
    """The first camera taken for a fisheye by its maker's name."""
    return next((_named(g["meta"]) for g in groups if g.get("chosen_by") == "camera maker"), None)


def _tried_first(groups: list[dict]) -> str | None:
    """The first camera tried as a normal lens because the preview placed it so."""
    return next((_named(g["meta"]) for g in groups if g.get("chosen_by") == LIVE_PREVIEW), None)


def _model_for(
    group: dict, split: bool, camera_model: str | None, port: str | None, lens: str
) -> tuple[str, str | None]:
    """The camera model of a group of photographs, and what chose it where it was not the plain
    rule of the files: `camera model setting`, `lens setting`, `lens name`, `camera maker`,
    `same size as a known camera`."""
    meta = group["meta"]
    if camera_model:
        return camera_model, "camera model setting"
    count = len(group["names"])
    if lens == "fisheye":
        return "OPENCV_FISHEYE", "lens setting"
    said = "lens setting" if lens == "normal" else None
    if lens == "auto" and (like := group.get("like")):
        meta, said = like, SAME_SIZE
    if lens != "normal" and (rule := camera_meta.fisheye_rule(meta)):
        return "OPENCV_FISHEYE", SAME_SIZE if said == SAME_SIZE else rule
    if port in ("flat", "unknown"):  # refraction bends more than one radial term
        return "OPENCV", said
    return camera_meta.colmap_model(meta, count, split=split, fisheye=False), said


def _says_nothing(meta: dict) -> bool:
    return not any(meta.get(k) for k in ("make", "model", "lens", "focal_mm", "f35"))


def _like(group: dict, groups: list[dict]) -> dict | None:
    """The known camera whose lens model and focal length photographs that say nothing start with
    (ADR-0057): the files' data of a camera whose photographs have their pixel size, also turned by
    a quarter. None where they say something, no camera has the size, those that have it differ in
    focal length or lens type (a zoom is not guessed), or one is a fisheye by its maker's name
    alone."""
    if not _says_nothing(group["meta"]):
        return None

    def pixels(g: dict) -> tuple:
        return sorted(g["size"]), g["meta"].get("original")

    found = [g for g in groups if not _says_nothing(g["meta"]) and pixels(g) == pixels(group)]
    said = {
        (
            camera_meta.fisheye_rule(g["meta"]),
            g["meta"].get("focal_mm"),
            g["meta"].get("f35"),
            camera_meta.focal_pixels(g["meta"], g["size"]),
        )
        for g in found
    }
    if len(said) != 1 or next(iter(said))[0] == "camera maker":
        return None
    return found[0]["meta"]


def _preview_says_normal(groups: list[dict], preview: dict | None) -> bool:
    """Whether the preview placed, as a normal lens, most of the photographs of the cameras that
    only their maker's name makes fisheyes (ADR-0021). The preview's count does not say which
    photographs it placed, so every other camera's are taken to be among them. Most is the share
    under which a pass is poor, and more than a handful."""
    if not preview or "FISHEYE" in preview["model"]:
        return False
    guessed = sum(
        len(g["names"]) for g in groups if camera_meta.fisheye_rule(g["meta"]) == "camera maker"
    )
    sure = preview["placed"] - (sum(len(g["names"]) for g in groups) - guessed)
    return _most(sure, guessed)


def _most(placed: int, photos: int) -> bool:
    return placed > pass_outcome.HANDFUL and placed >= pass_outcome.POOR_BELOW * photos


def _previewed(groups: list[dict], preview: dict | None) -> list[dict]:
    """The maker-guessed cameras to try as normal lenses first. Where the preview says which
    photographs it placed (`placed_names`, ADR-0056) each camera is judged by its own, else all
    of them together by the count of its largest piece (ADR-0021)."""
    if not preview or "FISHEYE" in preview["model"]:
        return []
    guessed = [g for g in groups if camera_meta.fisheye_rule(g["meta"]) == "camera maker"]
    if "placed_names" not in preview:
        return guessed if _preview_says_normal(groups, preview) else []
    placed = set(preview["placed_names"])
    return [g for g in guessed if _most(len(placed & set(g["names"])), len(g["names"]))]


def _preview_said(preview: dict, reordered: str | None) -> dict:
    """The stats' `preview`: the names of what it placed become their number."""
    said = {k: v for k, v in preview.items() if k != "placed_names"}
    if "placed_names" in preview:
        said["in_pieces"] = len(preview["placed_names"])
    return said | ({"order_changed": reordered} if reordered else {})


def _cameras_of(
    rec: pycolmap.Reconstruction, groups: list[dict], centres: dict[int, dict] | None = None
) -> list[dict]:
    said = {name: g for g in groups for name in g["names"]}
    # The bodies of each make and model, so that two of one can be told apart without a serial.
    bodies: dict[str, dict[str, None]] = {}
    for group in groups:
        if body := group["meta"].get("body"):
            bodies.setdefault(_named(group["meta"]), {})[body] = None
    out = []
    for camera_id, camera in sorted(rec.cameras.items()):
        names = [i.name for i in rec.images.values() if i.camera_id == camera_id]
        group = said.get(names[0], {}) if names else {}
        meta = group.get("meta", {})
        found = {
            "camera": _named(meta),
            "lens": meta.get("lens"),
            "focal_mm": meta.get("focal_mm"),
            "chosen_by": group.get("chosen_by"),
            "same_size_as": _named(like) if (like := _borrowed(group)) else None,
        }
        same = list(bodies.get(_named(meta), {}))
        if len(same) > 1 and meta.get("body"):
            found["body"] = f"{same.index(meta['body']) + 1} of {len(same)}"
        centre = dict(centres[camera_id]) if centres else None
        upgrade = centre.pop("lens_upgrade", None) if centre else None
        out.append(
            {
                "model": camera.model.name,
                "params": [round(p, 4) for p in camera.params],
                "width": camera.width,
                "height": camera.height,
                **({"centre": centre} if centre else {}),
                **({"lens_upgrade": upgrade} if upgrade else {}),
                "images": len(names),
                **{k: v for k, v in found.items() if v},
            }
        )
    return out


def _borrowed(group: dict) -> dict | None:
    """The known camera's data a group starts with, where that is what chose it: a second lens
    try takes its own."""
    return group.get("like") if group.get("chosen_by") == SAME_SIZE else None


def _start_only(groups: list[dict]) -> set[str]:
    """The photographs whose borrowed focal length COLMAP starts from and is not to trust."""
    return {n for g in groups if _borrowed(g) and not g.get("trusted") for n in g["names"]}


def _key_groups(groups: list[dict], starts: list[tuple[str, str]]) -> list[tuple]:
    """Each group as a kept database's key sees it: verification differs with the trust in a
    borrowed focal length."""
    return [
        (g["names"], *start, *(("start only",) if _start_only([g]) else ()))
        for g, start in zip(groups, starts, strict=True)
    ]


def _lens_start(group: dict, model: str, port: str | None) -> tuple[sfm_checks.Lens, float | None]:
    """What is known of a group's lens before mapping, and the file's focal length where it may
    be held."""
    meta, size = _borrowed(group) or group["meta"], group["size"]
    focal = None
    if meta.get("f35"):
        focal = camera_meta.focal_pixels(meta, size) * PORT_FOCAL.get(port, 1.0)
    # A borrowed focal length is a start, never one to hold.
    held = focal if port != "unknown" and group["meta"].get("f35") else None
    return sfm_checks.Lens(focal, "FISHEYE" in model, max(size)), held


def _lens_starts(
    groups: list[dict],
    camera_model: str | None,
    port: str | None,
    lens: str,
    preview: dict | None = None,
    borrow: bool | str = True,
) -> list[tuple[str, str]]:
    """The camera model and starting parameters each group is extracted with; what chose the
    model is noted in the group, and under `like` the known camera it starts as (`borrow`)."""
    first = _previewed(groups, preview) if lens == "auto" and not camera_model else []
    starts = []
    for group in groups:
        like = _like(group, groups) if borrow and lens == "auto" and not camera_model else None
        if like:
            group["like"], group["trusted"] = like, borrow == "trusted"
        else:
            group.pop("like", None)
        model, group["chosen_by"] = _model_for(group, len(groups) > 1, camera_model, port, lens)
        fisheye = False if lens == "normal" and not camera_model else None
        if group["chosen_by"] == "camera maker" and any(group is g for g in first):
            model, _ = _model_for(group, len(groups) > 1, None, port, "normal")
            group["chosen_by"], fisheye = LIVE_PREVIEW, False
        meta = _borrowed(group) or group["meta"]
        starts.append((model, _camera_params(model, meta, group["size"], port, fisheye)))
    return starts


def _known_lenses(
    groups: list[dict], starts: list[tuple[str, str]], port: str | None
) -> tuple[dict, dict[str, float]]:
    """What is known of each photograph's lens, and the file's focal lengths by photograph."""
    lenses, priors_by_name = {}, {}
    for group, (model, _) in zip(groups, starts, strict=True):
        known, held = _lens_start(group, model, port)
        lenses |= dict.fromkeys(group["names"], known)
        if held:
            priors_by_name |= dict.fromkeys(group["names"], held)
    return lenses, priors_by_name


def _extract_groups(
    db_path: Path,
    folder: Path,
    groups: list[dict],
    extraction,
    device,
    camera_model: str | None,
    port: str | None,
    lens: str,
    preview: dict | None = None,
    borrow: bool | str = True,
) -> tuple[dict, dict[int, float]]:
    """Each camera's photographs extracted with the model and start its lens calls for; what is
    known of each photograph's lens, and the file's focal lengths by camera id."""
    starts = _lens_starts(groups, camera_model, port, lens, preview, borrow)
    for group, (model, params) in zip(groups, starts, strict=True):
        reader = pycolmap.ImageReaderOptions()
        reader.camera_model = model
        reader.camera_params = params
        pycolmap.extract_features(
            db_path, folder, image_names=group["names"], camera_mode=pycolmap.CameraMode.SINGLE,
            reader_options=reader, extraction_options=extraction, device=device,
        )  # fmt: skip
    lenses, priors_by_name = _known_lenses(groups, starts, port)
    priors = _set_prior_flags(db_path, priors_by_name, port == "unknown", _start_only(groups))
    return lenses, priors


def _second_type(groups: list[dict]) -> tuple[str, list[dict]] | None:
    """The lens type `auto` may try next, and the cameras it changes: those taken for fisheyes by
    their maker's name become normal, or fisheyes where the preview had them tried as normal
    first; else those whose files state no focal length, and no rule decided, become fisheyes."""
    if guessed := [g for g in groups if g.get("chosen_by") == "camera maker"]:
        return "normal", guessed
    if previewed := [g for g in groups if g.get("chosen_by") == LIVE_PREVIEW]:
        return "fisheye", previewed
    silent = []
    for g in groups:
        said = _borrowed(g) or g["meta"]
        stated = said.get("f35") or said.get("focal_mm")
        if g.get("chosen_by") in (None, SAME_SIZE) and not stated:
            silent.append(g)
    return ("fisheye", silent) if silent else None


def _relens(
    db_path: Path,
    groups: list[dict],
    to: str,
    changed: list[dict],
    port: str | None,
    threads: int,
) -> tuple[dict, dict[int, float]]:
    """The `changed` cameras made `to` lenses in the database, and the matches already made
    verified again under them: features and raw matches do not depend on the lens. Returns as
    `_extract_groups` does."""
    lenses, priors_by_name = {}, {}
    db = pycolmap.Database.open(db_path)
    try:
        ids = {i.name: i.camera_id for i in db.read_all_images()}
        for group in groups:
            meta, size = group["meta"], group["size"]
            if group not in changed:
                model = db.read_camera(ids[group["names"][0]]).model.name
            else:
                model, _ = _model_for(group, len(groups) > 1, None, port, to)
                group["chosen_by"] = SECOND_TRY
                params = _camera_params(model, meta, size, port, fisheye=to == "fisheye")
                # 1.2 x the long side is COLMAP's own start where the file says none.
                camera = pycolmap.Camera.create_from_model_name(
                    ids[group["names"][0]], model, 1.2 * max(size), *size
                )
                if params:
                    camera.params = [float(p) for p in params.split(",")]
                camera.has_prior_focal_length = bool(params)
                db.update_camera(camera)
            known, held = _lens_start(group, model, port)
            lenses |= dict.fromkeys(group["names"], known)
            if held:
                priors_by_name |= dict.fromkeys(group["names"], held)
        db.clear_two_view_geometries()
    finally:
        db.close()
    priors = _set_prior_flags(db_path, priors_by_name, port == "unknown", _start_only(groups))
    verifier = pycolmap.GeometricVerifierOptions()
    verifier.num_threads = threads
    pycolmap.geometric_verification(
        db_path, verifier_options=verifier, two_view_geometry_options=_verification()
    )
    return lenses, priors


@dataclass
class _Placed:
    turned: dict
    pieces: list  # the mapper's models, the largest first
    rec: pycolmap.Reconstruction | None
    main: set[str]
    others: list  # the pieces the largest has not taken in
    relaxed: set[str]
    refused: dict
    weak: dict = field(default_factory=dict)  # what the weak-photograph rule did


def _map(
    db_path: Path,
    folder: Path,
    out: Path,
    photos: int,
    threads: int,
    lenses: dict,
    turn: int = 0,
    turned: dict | None = None,
) -> _Placed:
    """The cameras placed from the database's matches, under the lenses it holds now; `turn`
    chooses how (`_pipeline`). `turned` is what an earlier placing of the same database found of
    its pairs, where it is not to be asked again."""
    if turned is None:
        turned = sfm_checks.turning_pairs(db_path, lenses)
        sfm_checks.refuse_without_baseline(turned)
    mapped = out / "mapped"
    shutil.rmtree(mapped, ignore_errors=True)
    mapped.mkdir()
    models = pycolmap.incremental_mapping(db_path, folder, mapped, options=_pipeline(threads, turn))
    pieces = sorted(models.values(), key=lambda r: r.num_reg_images(), reverse=True)
    if not pieces:
        return _Placed(turned, [], None, set(), [], set(), {})
    rec = pieces[0]
    relaxed, refused = set(), {}
    weak: dict = {
        "second_round": {"judged": False, "why": "every photograph was in the first model"},
        "refused": {},
    }
    if rec.num_reg_images() < photos:
        rec, relaxed, refused = _extend(rec, db_path, folder, out, threads, said=weak, turn=turn)
    rec, contradicted = _place_again(rec, db_path, folder, out, threads, turn)
    refused = {n: v for n, v in refused.items() if n not in _registered(rec)} | contradicted
    # A piece the main model has since taken in is no longer a piece of its own.
    others = [p for p in pieces[1:] if _registered(p) - _registered(rec)]
    refused |= _guard(rec, _registered(rec))
    # Then the weak ones `_extend` did not judge: the first round's and those placed again. Not in
    # a model that is mostly weak photographs, where nothing stands to judge them by.
    limit = _weak_limit(list(_points(rec).values()))
    standing = _weak(rec, _registered(rec))
    if 2 * len(standing) <= rec.num_reg_images():
        weak["first_round"] = {"judged": True, "under_points": limit}
        left = _registered(rec) - relaxed
        unconfirmed = _unconfirmed(rec, rec, db_path, left, weak["refused"])
        if unconfirmed:
            _deregister(rec, unconfirmed)
            refused |= unconfirmed | _guard(rec, _registered(rec))
    else:
        why = "more than half of the model's photographs are on few points"
        weak["first_round"] = {"judged": False, "why": why}
        weak["not_confirmed"] = len(set(standing.values()) - relaxed)
    main = _registered(rec)
    weak["under_points"] = _weak_limit(list(_points(rec).values()))
    weak["photographs"] = len(_weak(rec, main))
    weak["refused"] = [
        {"name": n} | counts for n, counts in sorted(weak["refused"].items()) if n not in main
    ]
    return _Placed(turned, pieces, rec, main, others, relaxed, refused, weak)


def _failed(placed: _Placed, photos: int) -> bool:
    return not placed.main or pass_outcome.tiny(len(placed.main), photos)


def _second_is_better(first: _Placed, second: _Placed, photos: int) -> bool:
    """One that places over one that does not; else the more photographs in the largest model;
    within `pass_outcome.NEAR_TIE_SHARE` of them, the smaller reprojection error; else the first."""
    if _failed(second, photos):
        return False
    if _failed(first, photos):
        return True
    more = len(second.main) - len(first.main)
    if abs(more) > pass_outcome.NEAR_TIE_SHARE * photos:
        return more > 0
    return (
        second.rec.compute_mean_reprojection_error() < first.rec.compute_mean_reprojection_error()
    )


def _spot(rec: pycolmap.Reconstruction, turned: dict, main: set[str]) -> list[str]:
    """The model's photographs taken from one spot: those that only turn among themselves, or all
    where the model's cameras sit together."""
    spot = [n for n in sfm_checks.one_spot(turned) if n in main]
    if not spot and sfm_checks.centres_in_one_spot(rec):
        spot = sorted(main)
    return spot


def _video(rec: pycolmap.Reconstruction, groups: list[dict], db_path: Path, main: set[str]) -> dict:
    """`video_frames`, and `video_unnamed` when one that names no camera was read as a normal
    lens."""
    video = [g for g in groups if str(g["meta"].get("lens") or "").startswith("video ")]
    if not video:
        return {}
    unnamed = any(
        not (g["meta"].get("make") or g["meta"].get("f35"))
        and "FISHEYE" not in rec.cameras[_camera_id(db_path, g["names"][0])].model.name
        for g in video
        if set(g["names"]) & main
    )
    said = {"video_frames": sum(len(g["names"]) for g in video)}
    return said | ({"video_unnamed": True} if unnamed else {})


def _failed_solve(
    out: Path, db_path: Path, found: dict, rec: pycolmap.Reconstruction | None = None
) -> ValueError:
    """What to raise for a solve with no model, or `rec` with a handful of the photographs; the
    matching database and `rec` are kept beside the model."""
    sfm_diagnosis.keep(out, db_path, found)
    placed = None
    if rec is not None and rec.num_reg_images():
        placed = rec.num_reg_images()
        sparse = out / sfm_diagnosis.FOLDER / "sparse"
        sparse.mkdir()
        rec.write(sparse)
    log.warning("%s", sfm_diagnosis.line(found))
    return ValueError(sfm_diagnosis.sentence_and_counts(found, placed))


def _timed_map(
    db_path: Path, folder: Path, out: Path, photos: int, threads: int, lenses: dict
) -> tuple[_Placed, float]:
    started = time.monotonic()
    found = _map(db_path, folder, out, photos, threads, lenses)
    return found, time.monotonic() - started


def _checked(
    placed: _Placed,
    lenses: dict,
    seconds: float,
    *,
    db_path: Path,
    folder: Path,
    out: Path,
    photos: int,
    threads: int,
    on: bool,
) -> tuple[_Placed, dict]:
    """The placing to go on with after `placed`, which took `seconds`, and the stats' `placing`
    (recon.sfm_placing); `placed` itself and nothing where the check is not `on`."""
    if not on:
        return placed, {}

    def again(turn: int) -> _Placed:
        try:
            return _map(db_path, folder, out, photos, threads, lenses, turn, placed.turned)
        except (external.StoppedError, external.StageKilledError, MemoryError,
                memory.StageMemoryError):  # fmt: skip
            raise
        except Exception:  # the pass has a model: a check of it must not lose it
            log.warning("placing the cameras again failed", exc_info=True)
            return _Placed(placed.turned, [], None, set(), [], set(), {})

    kept, said = sfm_placing.confirm(
        placed,
        again,
        lambda rec, within: _agreeing(rec, db_path, within),
        photos,
        seconds,
    )
    return kept, {"placing": said}


def _place(
    db_path: Path,
    folder: Path,
    out: Path,
    photos: int,
    threads: int,
    groups: list[dict],
    lenses: dict,
    priors: dict[int, float],
    pairs: int,
    port: str | None,
    lens: str,
    camera_model: str | None = None,
    check: bool = True,
) -> tuple[_Placed, dict, dict[int, float], dict]:
    """The cameras placed, the lenses and priors they were placed under, and the stats' `lens`
    block when it tried the second type, which it does for a guessed one that places under the
    share of a poor pass (ADR-0056), and `placing`: with `check`, the kept type's model is placed
    again (ADR-0060). Raises `_failed_solve` when no type places them."""
    guessed = _guessed(groups)
    previewed = _tried_first(groups)
    second_type = _second_type(groups) if lens == "auto" else None
    cameras = {tuple(g["meta"].get(k) for k in ("make", "model", "lens")) for g in groups}

    def diagnose(database: Path, placed: _Placed) -> dict:
        return sfm_diagnosis.counts(
            database, pairs, [p.num_reg_images() for p in placed.pieces], port, lens,
            mapped=(placed.rec if placed.main else placed.pieces[0]) if placed.pieces else None,
            guessed=guessed, camera_model=camera_model, differ=len(cameras) > 1,
        )  # fmt: skip

    mapping = functools.partial(_timed_map, folder=folder, out=out, photos=photos, threads=threads)
    checked = functools.partial(
        _checked, db_path=db_path, folder=folder, out=out, photos=photos, threads=threads, on=check
    )

    placed, seconds = mapping(db_path, lenses=lenses)
    failed = _failed(placed, photos)
    # A handful is poor too; a guessed lens type that places too little is tried as the other.
    if not failed and (not second_type or len(placed.main) >= pass_outcome.POOR_BELOW * photos):
        placed, placing = checked(placed, lenses, seconds)
        return placed, lenses, priors, placing
    found = diagnose(db_path, placed) if failed else None
    if not second_type:
        raise _failed_solve(out, db_path, found, placed.rec)
    to, changed = second_type
    tried = ["fisheye", "normal"] if to == "normal" else ["normal", "fisheye"]
    log.warning("poor or no placing as a %s lens: verifying again as a %s one", *tried)
    # Read before `_relens` marks the cameras as tried again.
    marks = [g.get("chosen_by") for g in changed]
    # On a copy: where the second is not kept, the database stays the first attempt's.
    second = out / "database_normal.db"
    shutil.copyfile(db_path, second)
    again_lenses, again_priors = _relens(second, groups, to, changed, port, threads)
    try:
        again, again_seconds = mapping(second, lenses=again_lenses)
    except ValueError:  # no baseline under this lens, where the first one saw some
        again, again_seconds = _Placed({}, [], None, set(), [], set(), {}), 0.0
    if failed and _failed(again, photos):
        both = diagnose(second, again)
        second.unlink()
        # The attempt that got further in verifying says what went wrong.
        said = max((found, both), key=lambda f: f["verified"])
        said = said | {"tried": tried, "candidates": [found, both]}
        said |= {"previewed": previewed} if previewed else {}
        best = max((placed, again), key=lambda p: len(p.main))
        raise _failed_solve(out, db_path, said, best.rec)
    block = {"tried": tried, "solved_as": to, "first_chosen_by": marks[0]}
    if not _second_is_better(placed, again, photos):
        second.unlink()
        for group, mark in zip(changed, marks, strict=True):
            group["chosen_by"] = mark
        block |= {"solved_as": tried[0], "kept_first": True}
        block |= {"first_placed": len(placed.main), "second_placed": len(again.main)}
        placed, placing = checked(placed, lenses, seconds)
        return placed, lenses, priors, {"lens": block} | placing
    second.replace(db_path)
    if not failed:
        block |= {"first_placed": len(placed.main), "placed": len(again.main)}
    again, placing = checked(again, again_lenses, again_seconds)
    return again, again_lenses, again_priors, {"lens": block} | placing


def _matched_database(
    db_path: Path,
    images: list[Path],
    names: list[str],
    out: Path,
    groups: list[dict],
    extraction,
    hw,
    *,
    kept: sfm_matching.Kept | None,
    matching: str | None,
    threads: int,
    features: int,
    sift: str,
    match_minutes: float,
    allowed_gb: float | None,
    guided: str | None,
    camera_model: str | None,
    port: str | None,
    lens: str,
    preview: dict | None,
    borrow: bool | str = True,
) -> tuple[dict, dict[int, float], dict]:
    """The matching database at `db_path`, the one the node kept or a new one; what is known of
    each photograph's lens, the file's focal lengths by camera id and the stats' `matching`."""
    out_folder = out / "images"
    device = _extract_on(extraction, hw, sift)
    matched = None
    if kept:
        matching = matching or sfm_pairs.strategy(
            len(names), sfm_pairs.NOMINAL_THREADS, features, match_minutes
        )
        starts = _lens_starts(groups, camera_model, port, lens, preview, borrow)
        key = sfm_matching.step_key(
            images,
            _key_groups(groups, starts),
            unsure=port == "unknown",
            features=features,
            sift=sift,
            max_image_size=extraction.max_image_size,
            extract_gpu=extraction.use_gpu,
            match_gpu=hw.gpu,
            strategy=matching,
        )
        matched = kept.take(key, db_path)
        if matched:
            said = _matching_options(db_path, threads, hw, allowed_gb, guided)[1]
            if said["guided"] != matched["guided"]:
                db_path.unlink()
                matched = None
    if matched:
        kept.reused()
        lenses, by_name = _known_lenses(groups, starts, port)
        priors = _set_prior_flags(db_path, by_name, port == "unknown", _start_only(groups))
        return lenses, priors, matched | {"database": "reused"}
    lenses, priors = _extract_groups(
        db_path, out_folder, groups, extraction, device, camera_model, port, lens, preview, borrow
    )
    matched = _match(
        db_path, names, out, matching, threads, hw, features, match_minutes, allowed_gb, guided
    )
    if kept and (why := kept.keep(db_path, matched)):
        matched = matched | {"database_kept": False, "database_not_kept": why}
    return lenses, priors, matched | {"database": "made"}


def _threads_said(extract_threads: int, matched: dict, threads: int) -> dict:
    """The threads each phase ran on; a kept database ran neither extraction nor matching."""
    if matched["database"] == "reused":
        return {"mapping": threads}
    return {"extraction": extract_threads, "matching": matched["threads"], "mapping": threads}


def build_from_images(
    images: list[Path],
    out: Path,
    features: int = 8000,
    match_minutes: float = sfm_pairs.MATCH_MINUTES,
    matching: str | None = None,
    camera_model: str | None = None,
    looks: list[Path | None] | None = None,
    threads: int | None = None,
    max_image_size: int | None = None,
    allowed_gb: float | None = None,
    sift: str = "standard",
    guided: str | None = None,
    port: str | None = None,
    lens: str = "auto",
    positions: dict[str, dict] | None = None,
    preview: dict | None = None,
    kept: sfm_matching.Kept | None = None,
    extract_threads: int | None = None,
    borrow_lens: bool | str = True,
    upgrade_lens: bool = True,
    check_placing: bool = True,
    precise_positions: bool = True,
) -> dict:
    """The model from photographs alone (an action camera, a DSLR): COLMAP estimates the cameras
    (one per `_camera_groups`, its model by `camera_meta.colmap_model` unless `camera_model`
    names one) and every pose; the scale is its own. `images` are in capture order. Every pair is
    matched while that fits `match_minutes`, else by order and retrieval (recon.sfm_pairs;
    `matching` forces one); `allowed_gb` is the memory guided matching must fit, and
    `extract_threads` are feature extraction's, whose memory allows fewer than the `threads` of
    every other step. The largest model
    is the pass's; `models`, `unplaced` and `registered` say what is not in it. `looks` are the
    same photographs developed for texture and splat. Writes `out/undistorted` like `build`;
    returns its stats.

    `port` (`flat`, `dome`, `unknown`) says the camera was in a housing under water; `lens`
    (`auto`, `normal`, `fisheye`) what kind of lens every camera has; `guided` (`required`,
    `off`) what the server decided of guided matching, else this node's memory does. Under
    `auto`, where placing fails, cameras taken for fisheyes by their maker's name are placed
    again as normal lenses, else cameras whose files state no focal length are placed again as
    fisheyes, on the same matches (`lens` in the result). `preview` is what the live preview found
    (`placed`, `photos`, `model`): where it placed a camera that only its maker's name makes a
    fisheye, that camera is tried as a normal lens first (ADR-0021). Refuses a set with no
    baseline (ValueError) and says in `focal` whether the photographs hold the focal length.
    With no model, or a handful of the photographs in it (recon.pass_outcome), raises ValueError
    saying whether they did not match or the cameras could not be placed (recon.sfm_diagnosis).

    `kept` is the node's matching database store (recon.sfm_matching): a database it holds for
    the same step key stands in for extraction and matching, which `matching.database` says
    (`reused`, else `made`).

    `borrow_lens` starts photographs that say nothing as a known camera of their size, their
    borrowed focal length no prior to COLMAP (`"trusted"`: a prior, for comparison), and
    `upgrade_lens` gives a SIMPLE_RADIAL camera OPENCV in the last adjustment where the
    photographs tell it, unless `camera_model` names one (ADR-0057). `check_placing` places the
    cameras a second time and a third where the two differ (`placing` in the result, ADR-0060).
    `precise_positions` adjusts the cameras to the positions that say they are precise, where
    cameras held back from it come nearer theirs (recon.sfm_precise; `positions` in the result,
    ADR-0061); where it does, the model is placed by those positions.
    All four are for comparison, not settings a person has."""
    lens = LENS_ALIASES.get(lens, lens)
    hw = compute.current()
    threads = threads or hw.threads
    extract_threads = extract_threads or threads
    if guided == "required" and allowed_gb:
        need = memory.sfm_guided_gb(features)
        if need > allowed_gb:
            raise memory.StageMemoryError(
                f"sfm/colmap needs {need:.1f} GB to match guided and this node may use"
                f" {allowed_gb:.1f} GB",
                step="sfm/colmap",
                limit_bytes=allowed_gb * 1e9,
                refused_before_start=True,
                need_gb=need,
            )
    pycolmap.set_random_seed(SEED)
    folder = out / "images"
    groups = _camera_groups(images, folder)
    db_path = out / "database.db"
    db_path.unlink(missing_ok=True)
    extraction = _extraction(features, extract_threads, max_image_size, sift)
    names = [f"{i:06d}.jpg" for i in range(len(images))]
    lenses, priors, matched = _matched_database(
        db_path, images, names, out, groups, extraction, hw,
        kept=kept, matching=matching, threads=threads, features=features, sift=sift,
        match_minutes=match_minutes, allowed_gb=allowed_gb, guided=guided,
        camera_model=camera_model, port=port, lens=lens, preview=preview, borrow=borrow_lens,
    )  # fmt: skip
    reordered = _tried_first(groups)
    placed, lenses, priors, second = _place(
        db_path, folder, out, len(images), threads, groups, lenses, priors, matched["pairs"],
        port, lens, camera_model, check_placing,
    )  # fmt: skip
    rec, main, others, turned = placed.rec, placed.main, placed.others, placed.turned
    relaxed, refused = placed.relaxed & main, placed.refused
    unplaced = placement(names, main, [_registered(p) for p in others], *_inliers(db_path), refused)
    parallel = _parallel(rec)
    rec, focal = sfm_checks.determine_focal(rec, priors, out / "focal_test", threads)
    focal["parallel_views"] = parallel
    # Before the vertical, GPS, markers and undistortion: all of them read these cameras.
    rec, centres = sfm_checks.refine_centres(
        rec, focal["state"], port, out / "centre_test", threads,
        upgrade=upgrade_lens and not camera_model,
    )  # fmt: skip
    # After the placing check and the lens centre: it adjusts the model those left.
    straightened, adjusted = {}, None
    if precise_positions and positions and not port:
        rec, straightened, adjusted = sfm_precise.straighten(
            rec, positions, threads, focal_state=focal["state"]
        )
    used = [rec.image(i).camera_id for i in rec.reg_image_ids()]
    focal["pixels"] = round(float(rec.cameras[max(rec.cameras, key=used.count)].params[0]), 1)
    if port:
        focal["port"] = port
    spot = _spot(rec, turned, main)
    found = [
        {"images": p.num_reg_images(), "points": p.num_points3D(),
         "registered": sorted(_registered(p))}
        for p in (rec, *others)
    ]  # fmt: skip
    upright = _make_upright(rec)
    found_gps, upright = _place_by_gps(
        rec, adjusted or positions, upright, precise=adjusted is not None
    )
    sparse = out / "sparse" / "0"
    shutil.rmtree(out / "sparse", ignore_errors=True)
    sparse.mkdir(parents=True)
    rec.write(sparse)
    shutil.rmtree(out / "undistorted", ignore_errors=True)
    options_out = undistortion(_long_side(folder))
    flat = _undistort_threads(rec, threads, allowed_gb)
    pycolmap.undistort_images(
        out / "undistorted", sparse, folder, num_threads=flat, undistort_options=options_out
    )
    cost = _cost_said(*undistortion_cost(rec.cameras.values(), options_out))
    text = out / "undistorted" / "sparse_txt"
    text.mkdir(exist_ok=True)
    pycolmap.Reconstruction(out / "undistorted" / "sparse").write_text(text)
    looked = 0
    if looks:
        looked = _undistort_look(
            out, sparse, {f"{i:06d}.jpg": look for i, look in enumerate(looks)}, flat
        )
    by_markers = _scale_by_markers(out)
    scale: dict = {"scale": "arbitrary"}
    if by_markers and by_markers.get("refused"):
        scale["marker_check"] = by_markers
    elif by_markers:
        rec = pycolmap.Reconstruction(out / "sparse" / "0")
        scale = {"scale": "scaled-by-markers", "markers": by_markers}
    scale = _settle_gps(found_gps, scale)
    metric = scale["scale"] != "arbitrary"
    said_of_positions = _said_of_positions(rec, straightened, upright, metric=metric)
    return {
        **stats(rec),
        "photos": len(images),
        "registered": len(main),
        "unregistered": len(unplaced),
        "models": found,
        "unplaced": unplaced,
        "relaxed": sorted(relaxed),
        "guarded": len(refused),
        "weak": placed.weak,
        "matching": matched,
        "threads": _threads_said(extract_threads, matched, threads),
        "cameras": _cameras_of(rec, groups, centres),
        "upright": upright,
        "focal": focal,
        "versions": _versions(),
        **({"one_spot": spot} if spot else {}),
        **cost,
        **({"port": port} if port else {}),
        **second,
        **({"preview": _preview_said(preview, reordered)} if preview else {}),
        **_video(rec, groups, db_path, main),
        **({"look_images": looked} if looked else {}),
        **said_of_positions,
        **scale,
    }
