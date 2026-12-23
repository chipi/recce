"""Build a COLMAP model of a stored phone run at the device poses (experiment; overnight phase 2).

    python scripts/colmap_run.py ~/.cache/recce/phone-runs/run-xej684 ~/.cache/recce/colmap/desk

Steps, all in pycolmap (already a dependency):
1. the photographs as JPEG at full size (COLMAP does not read HEIC), one PINHOLE camera each with
   ARKit's intrinsics;
2. SIFT features, matched against each photograph's nearest neighbours by device pose;
3. a reconstruction with every image registered at its device pose (camera from world, the engine's
   z-up world), points triangulated (`triangulate_points`), then bundle adjustment with the poses
   held fixed, so the model stays in the phone's metric frame;
4. `sparse/` (COLMAP binary) and `undistorted/` (images and model) for splats and dense stereo.
Prints the model's statistics. Runs stay in the local data cache, never in git.
"""

import argparse
import json
import shutil
import sys
import time
from pathlib import Path

import numpy as np
import pycolmap
from pi_heif import register_heif_opener
from PIL import Image

from recon.preview import compute
from recon.service.preview_api import engine_pose, normalize_convention

register_heif_opener()


def jpegs(folder: Path, records: list[dict], out: Path) -> list[str]:
    out.mkdir(parents=True, exist_ok=True)
    names = []
    for rec in records:
        name = Path(rec["file"]).stem + ".jpg"
        target = out / name
        if not target.exists():
            Image.open(folder / rec["file"]).convert("RGB").save(target, quality=95)
        names.append(name)
    return names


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


# Refine poses and triangulate again this many times: each round lets tracks the device's pose noise
# had broken close.
ROUNDS = 3


def verified_pairs(db_path: Path, min_inliers: int = 15) -> int:
    db = pycolmap.Database.open(db_path)
    try:
        _, geometries = db.read_two_view_geometries()
        return sum(1 for g in geometries if len(g.inlier_matches) >= min_inliers)
    finally:
        db.close()


def stats(rec: pycolmap.Reconstruction) -> dict:
    return {
        "images": rec.num_reg_images(),
        "points": rec.num_points3D(),
        "mean_track_length": round(rec.compute_mean_track_length(), 2),
        "mean_observations_per_image": round(rec.compute_mean_observations_per_reg_image(), 1),
        "reprojection_px": round(rec.compute_mean_reprojection_error(), 3),
    }


def adjust(rec: pycolmap.Reconstruction, poses: bool) -> None:
    """Bundle adjustment with ARKit's intrinsics fixed; poses refined or held."""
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


def refine(rec: pycolmap.Reconstruction, db_path: Path, out: Path, centres: np.ndarray) -> dict:
    """Triangulate at the device poses, then let the images correct the poses (ARKit's rotation
    noise is up to 1 degree, ADR-0003), triangulate again, and bring the model back to the phone's
    metric frame with one similarity on the camera centres."""
    work = out / "sparse_work"
    work.mkdir(exist_ok=True)
    at_device = pycolmap.triangulate_points(rec, db_path, out / "images", work)
    first = stats(at_device)
    print("triangulated at device poses", first, flush=True)
    second = at_device
    for _ in range(ROUNDS):
        adjust(second, poses=True)
        second = pycolmap.triangulate_points(second, db_path, out / "images", work)
    adjust(second, poses=True)
    ids = sorted(second.reg_image_ids())
    refined = np.array([second.image(i).projection_center() for i in ids])
    device = np.array([centres[i - 1] for i in ids])
    found = pycolmap.estimate_sim3d_robust(refined, device)
    sim = found["tgt_from_src"] if found else None
    if sim is not None:
        second.transform(sim)
    moved = np.linalg.norm(
        np.array([second.image(i).projection_center() for i in ids]) - device, axis=1
    )
    sparse = out / "sparse" / "0"
    sparse.mkdir(parents=True, exist_ok=True)
    second.write(sparse)
    print("refined model written; undistorting", flush=True)
    shutil.rmtree(out / "undistorted", ignore_errors=True)
    pycolmap.undistort_images(out / "undistorted", sparse, out / "images")
    return {
        **stats(second),
        "at_device_poses": first,
        "sim3_scale": round(float(sim.scale), 4) if sim is not None else None,
        "centre_change_m": {
            "median": round(float(np.median(moved)), 4),
            "p95": round(float(np.percentile(moved, 95)), 4),
        },
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("run", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--partners", type=int, default=20)
    ap.add_argument("--max-angle", type=float, default=60.0)
    ap.add_argument("--features", type=int, default=8000)
    ap.add_argument("--refine-only", action="store_true", help="reuse database and sparse_poses")
    args = ap.parse_args(argv)
    folder, out = args.run.expanduser(), args.out.expanduser()
    out.mkdir(parents=True, exist_ok=True)
    hw = compute.current()
    t0 = time.monotonic()
    manifest = json.loads((folder / "manifest.json").read_text())
    convention = normalize_convention(manifest["pose_convention"])
    records = sorted(
        json.loads((folder / "images.json").read_text())["images"], key=lambda r: r["index"]
    )
    names = jpegs(folder, records, out / "images")
    if args.refine_only:
        poses = [engine_pose(r["pose"], convention) for r in records]
        centres = np.array([-np.asarray(r).T @ np.asarray(t) for r, t in poses])
        rec = pycolmap.Reconstruction(out / "sparse_poses")
        result = refine(rec, out / "database.db", out, centres)
        result["verified_pairs"] = verified_pairs(out / "database.db")
        (out / "summary.json").write_text(json.dumps(result, indent=1))
        print(json.dumps(result), flush=True)
        return 0

    poses = [engine_pose(r["pose"], convention) for r in records]
    rots = [np.asarray(rot) for rot, _ in poses]
    centres = np.array([-r.T @ np.asarray(t) for r, (_, t) in zip(rots, poses, strict=True)])
    views = np.array([r[2] for r in rots])  # camera +z (OpenCV) in the world: the third row of R

    db_path = out / "database.db"
    db_path.unlink(missing_ok=True)
    reader = pycolmap.ImageReaderOptions()
    reader.camera_model = "PINHOLE"
    extraction = pycolmap.FeatureExtractionOptions()
    extraction.sift.max_num_features = args.features
    extraction.num_threads = hw.threads
    extraction.use_gpu = hw.gpu
    for name, rec in zip(names, records, strict=True):
        k = rec["intrinsics"]
        reader.camera_params = f"{k['fx']},{k['fy']},{k['cx']},{k['cy']}"
        pycolmap.extract_features(
            db_path,
            out / "images",
            image_names=[name],
            camera_mode=pycolmap.CameraMode.PER_IMAGE,
            reader_options=reader,
            extraction_options=extraction,
            device=hw.device,
        )
    t_extract = time.monotonic() - t0

    pair_list = pairs_by_pose(centres, views, args.partners, args.max_angle)
    (out / "pairs.txt").write_text("".join(f"{names[i]} {names[j]}\n" for i, j in pair_list))
    matching = pycolmap.FeatureMatchingOptions()
    matching.num_threads = hw.threads
    matching.use_gpu = hw.gpu
    pairing = pycolmap.ImportedPairingOptions()
    pairing.match_list_path = str(out / "pairs.txt")
    pycolmap.match_image_pairs(
        db_path, matching_options=matching, pairing_options=pairing, device=hw.device
    )
    t_match = time.monotonic() - t0 - t_extract

    # The reconstruction at the device poses: cameras and images as the database has them.
    db = pycolmap.Database.open(db_path)
    rec = pycolmap.Reconstruction()
    for cam in db.read_all_cameras():
        rec.add_camera_with_trivial_rig(cam)
    by_name = {img.name: img for img in db.read_all_images()}
    keypoints = {i.image_id: db.read_keypoints(i.image_id)[:, :2] for i in by_name.values()}
    db.close()
    for name, (rot, trans) in zip(names, poses, strict=True):
        img = by_name[name]
        image = pycolmap.Image(
            name=name,
            keypoints=keypoints[img.image_id].astype(np.float64),
            camera_id=img.camera_id,
            image_id=img.image_id,
        )
        rec.add_image_with_trivial_frame(
            image,
            pycolmap.Rigid3d(pycolmap.Rotation3d(np.asarray(rot)), np.asarray(trans, dtype=float)),
        )
    sparse_in = out / "sparse_poses"
    sparse_in.mkdir(exist_ok=True)
    rec.write(sparse_in)
    t_tri0 = time.monotonic()
    result = refine(rec, db_path, out, centres)
    result |= {
        "pairs": len(pair_list),
        "verified_pairs": verified_pairs(db_path),
        "seconds": {
            "extract": round(t_extract),
            "match": round(t_match),
            "triangulate_and_refine": round(time.monotonic() - t_tri0),
            "total": round(time.monotonic() - t0),
        },
    }
    (out / "summary.json").write_text(json.dumps(result, indent=1))
    print(json.dumps(result), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
