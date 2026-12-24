"""A COLMAP model of photographs at known poses, refined by the photographs, in the poses' frame.

The input both dense paths need (OpenMVS, Gaussian splats): `build` writes JPEGs, extracts SIFT
features, matches each photograph with its nearest neighbours by pose, builds a reconstruction at
the given poses, triangulates, lets bundle adjustment correct the poses (intrinsics fixed), brings
the model back to the poses' frame with one similarity on the camera centres, and writes the
undistorted images and model (`undistorted/`). All pycolmap. On the desk (89 frames) the refined
model had 10,699 points at 1.03 px; on the living room (529) 38,136 (overnight plan, phase 2).
"""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pycolmap
from PIL import Image, ImageOps

from recon import markers
from recon.preview import compute
from recon.stages import camera_meta, memory

# Refine poses and triangulate again this many times: each round lets tracks the device's pose noise
# had broken close.
ROUNDS = 3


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


def _pipeline(threads: int) -> pycolmap.IncrementalPipelineOptions:
    options = pycolmap.IncrementalPipelineOptions()
    options.num_threads = threads
    return options


def _extraction(features: int, threads: int, max_image_size: int | None):
    """Extraction's memory goes with threads and pixels (recon.stages.memory): both are set."""
    extraction = pycolmap.FeatureExtractionOptions()
    extraction.sift.max_num_features = features
    extraction.num_threads = threads
    extraction.max_image_size = min(max_image_size or memory.SIFT_MAX_SIDE, memory.SIFT_MAX_SIDE)
    return extraction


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


def _undistort_look(out: Path, sparse: Path, looks: dict[str, Path | None], threads: int) -> int:
    """`undistorted/images_look`: the look photographs, undistorted exactly as the matching ones
    and under the same names (the matching one where a photograph has no look). Returns how many
    have a look; with none, nothing is written."""
    count = sum(look is not None for look in looks.values())
    if not count:
        return 0
    source, made = out / "looks", out / "look_undistorted"
    source.mkdir(exist_ok=True)
    for name, look in looks.items():
        if look is None:
            shutil.copyfile(out / "images" / name, source / name)
        else:
            with Image.open(look) as im:
                im.convert("RGB").save(source / name, quality=95)
    shutil.rmtree(made, ignore_errors=True)
    pycolmap.undistort_images(made, sparse, source, num_threads=threads)
    (made / "images").rename(out / "undistorted" / "images_look")
    return count


def build(
    shots: list[Shot],
    out: Path,
    features: int = 8000,
    partners: int = 20,
    max_angle: float = 60.0,
    threads: int | None = None,
    max_image_size: int | None = None,
) -> dict:
    """The refined, undistorted model in `out/undistorted` (images/, sparse/); returns its stats."""
    hw = compute.current()
    threads = threads or hw.threads
    images = out / "images"
    images.mkdir(parents=True, exist_ok=True)
    for s in shots:
        target = images / s.name
        if not target.exists():
            Image.open(s.image).convert("RGB").save(target, quality=95)

    db_path = out / "database.db"
    db_path.unlink(missing_ok=True)
    reader = pycolmap.ImageReaderOptions()
    reader.camera_model = "PINHOLE"
    extraction = _extraction(features, threads, max_image_size)
    extraction.use_gpu = hw.gpu
    for s in shots:
        reader.camera_params = ",".join(str(v) for v in s.k)
        pycolmap.extract_features(
            db_path,
            images,
            image_names=[s.name],
            camera_mode=pycolmap.CameraMode.PER_IMAGE,
            reader_options=reader,
            extraction_options=extraction,
            device=hw.device,
        )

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
        db_path, matching_options=matching, pairing_options=pairing, device=hw.device
    )

    db = pycolmap.Database.open(db_path)
    rec = pycolmap.Reconstruction()
    for cam in db.read_all_cameras():
        rec.add_camera_with_trivial_rig(cam)
    by_name = {img.name: img for img in db.read_all_images()}
    keypoints = {i.image_id: db.read_keypoints(i.image_id)[:, :2] for i in by_name.values()}
    db.close()
    for s in shots:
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
    refined = np.array([rec.image(i).projection_center() for i in ids])
    found = pycolmap.estimate_sim3d_robust(refined, centres[[i - 1 for i in ids]])
    sim = found["tgt_from_src"] if found else None
    if sim is not None:
        rec.transform(sim)
    sparse = out / "sparse" / "0"
    sparse.mkdir(parents=True, exist_ok=True)
    rec.write(sparse)
    shutil.rmtree(out / "undistorted", ignore_errors=True)
    pycolmap.undistort_images(out / "undistorted", sparse, images, num_threads=threads)
    # Text as well: OpenMVS's InterfaceCOLMAP reads text, and COLMAP 4's binary adds files it skips.
    text = out / "undistorted" / "sparse_txt"
    text.mkdir(exist_ok=True)
    pycolmap.Reconstruction(out / "undistorted" / "sparse").write_text(text)
    looks = _undistort_look(out, sparse, {s.name: s.look for s in shots}, threads)
    return {
        **({"look_images": looks} if looks else {}),
        **stats(rec),
        "at_given_poses": first,
        "pairs": len(pair_list),
        "sim3_scale": round(float(sim.scale), 4) if sim is not None else None,
    }


# The angle from the mean view within which nine photographs in ten make a survey's parallel views.
PARALLEL_DEG = 12.0
# A camera axis this far off level counts against a vertical, and no further.
ROLL_TOLERANCE_DEG = 12.0
# The vertical from level camera axes is not stated when it is less certain than this.
UNCERTAINTY_DEG = 4.0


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
    best, best_score = None, np.inf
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
        score = float(np.sum(np.minimum(off, limit) ** 2))
        if score < best_score:
            best, best_score = up, score
    if best is None:
        return _unit(mean_up), 0.0, 180.0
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
        return level if level @ mean_up > 0 else -level, "level camera axes", round(share, 2)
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


def _scale_by_markers(out: Path) -> dict | None:
    """Printed markers in the undistorted photographs give the model metres (recon.markers): the
    model in `out` (sparse/0 and undistorted/) is scaled in place. None when no marker is seen."""
    und = out / "undistorted"
    rec = pycolmap.Reconstruction(und / "sparse")
    projections, images = {}, {}
    for img in rec.images.values():
        k = rec.cameras[img.camera_id].calibration_matrix()
        projections[img.name] = k @ img.cam_from_world().matrix()
        images[img.name] = und / "images" / img.name
    found = markers.locate(projections, images)
    got = markers.scale(found)
    if got is None:
        return None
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


def _camera_groups(images: list[Path], folder: Path) -> list[dict]:
    """The photographs written upright into `folder` (000000.jpg onwards, in the order given,
    which sequential matching pairs by), grouped by camera: make, model, lens, focal length and
    size as taken. A photograph that says none of these is grouped by size."""
    folder.mkdir(parents=True, exist_ok=True)
    groups: dict[tuple, dict] = {}
    for i, src in enumerate(images):
        meta = camera_meta.read(src)
        name = f"{i:06d}.jpg"
        with Image.open(src) as im:
            # Upright in pixels as the camera was held, so a portrait photograph's up is up.
            rgb = ImageOps.exif_transpose(im).convert("RGB")
        if not (folder / name).exists():
            rgb.save(folder / name, quality=95, exif=camera_meta.to_exif(meta))
        said = tuple(meta.get(k) for k in ("make", "model", "lens", "focal_mm", "f35"))
        key = (*said, *meta["original"], *rgb.size)
        group = groups.setdefault(key, {"meta": meta, "size": rgb.size, "names": []})
        group["names"].append(name)
    return list(groups.values())


def _camera_params(model: str, meta: dict, size: tuple[int, int]) -> str:
    """The model's starting parameters when the focal length is known, else "" for COLMAP's own."""
    focal = camera_meta.focal_pixels(meta, size)
    if focal is None:
        return ""
    return pycolmap.Camera.create_from_model_name(1, model, focal, *size).params_to_string()


def _cameras_of(rec: pycolmap.Reconstruction, groups: list[dict]) -> list[dict]:
    said = {name: g["meta"] for g in groups for name in g["names"]}
    out = []
    for camera_id, camera in sorted(rec.cameras.items()):
        names = [i.name for i in rec.images.values() if i.camera_id == camera_id]
        meta = said.get(names[0], {}) if names else {}
        named = " ".join(v for v in (meta.get("make"), meta.get("model")) if v)
        found = {"camera": named, "lens": meta.get("lens"), "focal_mm": meta.get("focal_mm")}
        out.append(
            {
                "model": camera.model.name,
                "params": [round(p, 4) for p in camera.params],
                "images": len(names),
                **{k: v for k, v in found.items() if v},
            }
        )
    return out


def build_from_images(
    images: list[Path],
    out: Path,
    features: int = 8000,
    sequential_over: int = 150,
    camera_model: str | None = None,
    looks: list[Path | None] | None = None,
    threads: int | None = None,
    max_image_size: int | None = None,
) -> dict:
    """The model from photographs alone (an action camera, a DSLR): COLMAP estimates the cameras
    (one per `_camera_groups`, its model by `camera_meta.colmap_model` unless `camera_model`
    names one) and every pose; the scale is its own. Exhaustive matching up to `sequential_over`
    photographs, sequential with a 20-frame overlap beyond. `looks` are the same photographs
    developed for texture and splat. Writes `out/undistorted` like `build`; returns its stats."""
    hw = compute.current()
    threads = threads or hw.threads
    folder = out / "images"
    groups = _camera_groups(images, folder)
    db_path = out / "database.db"
    db_path.unlink(missing_ok=True)
    extraction = _extraction(features, threads, max_image_size)
    for group in groups:
        reader = pycolmap.ImageReaderOptions()
        reader.camera_model = camera_model or camera_meta.colmap_model(
            group["meta"], len(group["names"])
        )
        reader.camera_params = _camera_params(reader.camera_model, group["meta"], group["size"])
        pycolmap.extract_features(
            db_path, folder, image_names=group["names"], camera_mode=pycolmap.CameraMode.SINGLE,
            reader_options=reader, extraction_options=extraction, device=hw.device,
        )  # fmt: skip
    matching = pycolmap.FeatureMatchingOptions()
    matching.num_threads = threads
    if len(images) <= sequential_over:
        pycolmap.match_exhaustive(db_path, matching_options=matching, device=hw.device)
    else:
        pairing = pycolmap.SequentialPairingOptions()
        pairing.overlap = 20
        pycolmap.match_sequential(
            db_path, matching_options=matching, pairing_options=pairing, device=hw.device
        )
    mapped = out / "mapped"
    shutil.rmtree(mapped, ignore_errors=True)
    mapped.mkdir()
    models = pycolmap.incremental_mapping(db_path, folder, mapped, options=_pipeline(threads))
    if not models:
        raise ValueError("no model: the photographs did not match each other")
    rec = max(models.values(), key=lambda r: r.num_reg_images())
    upright = _make_upright(rec)
    sparse = out / "sparse" / "0"
    shutil.rmtree(out / "sparse", ignore_errors=True)
    sparse.mkdir(parents=True)
    rec.write(sparse)
    shutil.rmtree(out / "undistorted", ignore_errors=True)
    pycolmap.undistort_images(out / "undistorted", sparse, folder, num_threads=threads)
    text = out / "undistorted" / "sparse_txt"
    text.mkdir(exist_ok=True)
    pycolmap.Reconstruction(out / "undistorted" / "sparse").write_text(text)
    looked = 0
    if looks:
        looked = _undistort_look(
            out, sparse, {f"{i:06d}.jpg": look for i, look in enumerate(looks)}, threads
        )
    by_markers = _scale_by_markers(out)
    if by_markers is not None:
        rec = pycolmap.Reconstruction(out / "sparse" / "0")
    scale = (
        {"scale": "scaled-by-markers", "markers": by_markers}
        if by_markers
        else {"scale": "arbitrary"}
    )
    return {
        **stats(rec),
        "photos": len(images),
        "models": len(models),
        "cameras": _cameras_of(rec, groups),
        "upright": upright,
        **({"look_images": looked} if looked else {}),
        **scale,
    }
