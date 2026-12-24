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


def adjust(rec: pycolmap.Reconstruction, poses: bool) -> None:
    """Bundle adjustment with the intrinsics fixed; poses refined or held."""
    opts = pycolmap.BundleAdjustmentOptions()
    opts.refine_focal_length = False
    opts.refine_principal_point = False
    opts.refine_extra_params = False
    opts.refine_rig_from_world = poses
    config = pycolmap.BundleAdjustmentConfig()
    for image_id in rec.reg_image_ids():
        config.add_image(image_id)
        config.set_constant_cam_intrinsics(rec.image(image_id).camera_id)
        if not poses:
            config.set_constant_rig_from_world_pose(rec.image(image_id).frame_id)
    if poses:
        config.fix_gauge(pycolmap.BundleAdjustmentGauge.THREE_POINTS)
    pycolmap.create_default_bundle_adjuster(opts, config, rec).solve()


def build(
    shots: list[Shot],
    out: Path,
    features: int = 8000,
    partners: int = 20,
    max_angle: float = 60.0,
) -> dict:
    """The refined, undistorted model in `out/undistorted` (images/, sparse/); returns its stats."""
    hw = compute.current()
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
    extraction = pycolmap.FeatureExtractionOptions()
    extraction.sift.max_num_features = features
    extraction.num_threads = hw.threads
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
    matching.num_threads = hw.threads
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
    first = stats(rec := pycolmap.triangulate_points(rec, db_path, images, work))
    for _ in range(ROUNDS):
        adjust(rec, poses=True)
        rec = pycolmap.triangulate_points(rec, db_path, images, work)
    adjust(rec, poses=True)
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
    pycolmap.undistort_images(out / "undistorted", sparse, images)
    # Text as well: OpenMVS's InterfaceCOLMAP reads text, and COLMAP 4's binary adds files it skips.
    text = out / "undistorted" / "sparse_txt"
    text.mkdir(exist_ok=True)
    pycolmap.Reconstruction(out / "undistorted" / "sparse").write_text(text)
    return {
        **stats(rec),
        "at_given_poses": first,
        "pairs": len(pair_list),
        "sim3_scale": round(float(sim.scale), 4) if sim is not None else None,
    }


def upright_rotation(rotations: list[np.ndarray]) -> np.ndarray:
    """The rotation that makes +z the vertical of a model in COLMAP's own frame. Photographs held
    upright have level x axes, so the vertical is the direction most nearly perpendicular to all
    of them; their average up gives its sign. When every camera faces one way the x axes do not
    fix it, and the average up stands in."""
    xs = np.array([r[0] for r in rotations])
    ups = -np.array([r[1] for r in rotations])
    mean_up = ups.mean(axis=0)
    w, v = np.linalg.eigh(xs.T @ xs)
    up = v[:, 0] if w[1] > 0.05 * w[2] else mean_up
    up = up / np.linalg.norm(up)
    if up @ mean_up < 0:
        up = -up
    z = np.array([0.0, 0.0, 1.0])
    axis, c = np.cross(up, z), float(up @ z)
    if c < -0.999999:
        return np.diag([1.0, -1.0, -1.0])
    k = np.array([[0, -axis[2], axis[1]], [axis[2], 0, -axis[0]], [-axis[1], axis[0], 0]])
    return np.eye(3) + k + k @ k / (1 + c)


def _make_upright(rec: pycolmap.Reconstruction) -> None:
    """Turn the model upright and put the middle of its points at the origin; scale unchanged."""
    turn = upright_rotation(
        [rec.image(i).cam_from_world().rotation.matrix() for i in rec.reg_image_ids()]
    )
    xyz = np.array([p.xyz for p in rec.points3D.values()])
    centre = turn @ np.median(xyz, axis=0) if len(xyz) else np.zeros(3)
    rec.transform(pycolmap.Sim3d(1.0, pycolmap.Rotation3d(turn), -centre))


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


def build_from_images(
    images: list[Path], out: Path, features: int = 8000, sequential_over: int = 150
) -> dict:
    """The model from photographs alone (an action camera, a DSLR): COLMAP estimates the camera,
    one per image size, and every pose; the scale is its own. Exhaustive matching up to
    `sequential_over` photographs, sequential with a 20-frame overlap beyond. Writes
    `out/undistorted` like `build`; returns its stats."""
    hw = compute.current()
    folder = out / "images"
    folder.mkdir(parents=True, exist_ok=True)
    # One folder per image size, so each camera (body and lens) gets its own intrinsics.
    for i, src in enumerate(images):
        with Image.open(src) as im:
            # Upright in pixels as the camera was held, so a portrait photograph's up is up.
            rgb = ImageOps.exif_transpose(im).convert("RGB")
        target = folder / f"{rgb.width}x{rgb.height}" / f"{i:06d}.jpg"
        target.parent.mkdir(exist_ok=True)
        if not target.exists():
            rgb.save(target, quality=95)
    db_path = out / "database.db"
    db_path.unlink(missing_ok=True)
    reader = pycolmap.ImageReaderOptions()
    reader.camera_model = "SIMPLE_RADIAL"
    extraction = pycolmap.FeatureExtractionOptions()
    extraction.sift.max_num_features = features
    extraction.num_threads = hw.threads
    pycolmap.extract_features(
        db_path, folder, camera_mode=pycolmap.CameraMode.PER_FOLDER,
        reader_options=reader, extraction_options=extraction, device=hw.device,
    )  # fmt: skip
    matching = pycolmap.FeatureMatchingOptions()
    matching.num_threads = hw.threads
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
    models = pycolmap.incremental_mapping(db_path, folder, mapped)
    if not models:
        raise ValueError("no model: the photographs did not match each other")
    rec = max(models.values(), key=lambda r: r.num_reg_images())
    _make_upright(rec)
    sparse = out / "sparse" / "0"
    shutil.rmtree(out / "sparse", ignore_errors=True)
    sparse.mkdir(parents=True)
    rec.write(sparse)
    shutil.rmtree(out / "undistorted", ignore_errors=True)
    pycolmap.undistort_images(out / "undistorted", sparse, folder)
    text = out / "undistorted" / "sparse_txt"
    text.mkdir(exist_ok=True)
    pycolmap.Reconstruction(out / "undistorted" / "sparse").write_text(text)
    by_markers = _scale_by_markers(out)
    if by_markers is not None:
        rec = pycolmap.Reconstruction(out / "sparse" / "0")
    cams = [
        {"model": c.model.name, "params": [round(p, 2) for p in c.params]}
        for c in rec.cameras.values()
    ]
    scale = (
        {"scale": "scaled-by-markers", "markers": by_markers}
        if by_markers
        else {"scale": "arbitrary"}
    )
    return {**stats(rec), "photos": len(images), "models": len(models), "cameras": cams, **scale}
