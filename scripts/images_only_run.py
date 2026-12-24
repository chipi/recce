"""Reconstruct a phone run from its photographs alone, as a GoPro or a DSLR would (experiment).

    python scripts/images_only_run.py ~/.cache/recce/phone-runs/run-xej684 out/desk

No depth, no device poses, no intrinsics: COLMAP estimates one camera (SIMPLE_RADIAL, focal from
the image size) and finds the poses itself (incremental mapping). The device poses are used only
afterwards, to judge: one similarity maps the photo-only model onto them, and the camera centres'
residuals say how close it came (the model's own scale is arbitrary; a photo-only capture needs a
known distance or a marker for metres). Writes `undistorted/` (images, `sparse/`, `sparse_txt/`) for
OpenMVS and splats, as recon.sfm does, and `summary.json`. Runs stay in the cache, never in git.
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


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("run", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--features", type=int, default=8000)
    ap.add_argument("--long-side", type=int, default=1600, help="reduce photographs to this")
    ap.add_argument("--threads", type=int)
    args = ap.parse_args(argv)
    compute.configure(args.threads)
    hw = compute.current()
    folder, out = args.run.expanduser(), args.out.expanduser()
    out.mkdir(parents=True, exist_ok=True)
    t0 = time.monotonic()
    manifest = json.loads((folder / "manifest.json").read_text())
    convention = normalize_convention(manifest["pose_convention"])
    records = sorted(
        json.loads((folder / "images.json").read_text())["images"], key=lambda r: r["index"]
    )

    images = out / "images"
    images.mkdir(exist_ok=True)
    device = {}
    for rec in records:
        name = Path(rec["file"]).stem + ".jpg"
        target = images / name
        if not target.exists():
            im = Image.open(folder / rec["file"]).convert("RGB")
            scale = min(1.0, args.long_side / max(im.size))
            if scale < 1:
                im = im.resize((round(im.width * scale), round(im.height * scale)), Image.LANCZOS)
            im.save(target, quality=95)
        rot, trans = engine_pose(rec["pose"], convention)
        device[name] = -np.asarray(rot).T @ np.asarray(trans)

    db = out / "database.db"
    db.unlink(missing_ok=True)
    reader = pycolmap.ImageReaderOptions()
    reader.camera_model = "SIMPLE_RADIAL"
    extraction = pycolmap.FeatureExtractionOptions()
    extraction.sift.max_num_features = args.features
    extraction.num_threads = hw.threads
    pycolmap.extract_features(
        db, images, camera_mode=pycolmap.CameraMode.SINGLE, reader_options=reader,
        extraction_options=extraction, device=hw.device,
    )  # fmt: skip
    t_extract = time.monotonic() - t0
    matching = pycolmap.FeatureMatchingOptions()
    matching.num_threads = hw.threads
    if len(records) <= 150:
        pycolmap.match_exhaustive(db, matching_options=matching, device=hw.device)
    else:
        pairing = pycolmap.SequentialPairingOptions()
        pairing.overlap = 20
        pycolmap.match_sequential(
            db, matching_options=matching, pairing_options=pairing, device=hw.device
        )
    t_match = time.monotonic() - t0 - t_extract

    sparse = out / "sparse"
    shutil.rmtree(sparse, ignore_errors=True)
    sparse.mkdir()
    models = pycolmap.incremental_mapping(db, images, sparse)
    t_map = time.monotonic() - t0 - t_extract - t_match
    if not models:
        print(json.dumps({"models": 0, "note": "no model: nothing registered"}))
        return 1
    _, rec = max(models.items(), key=lambda kv: kv[1].num_reg_images())
    cam = next(iter(rec.cameras.values()))

    # Judge against the device: one similarity onto the device centres, then the residuals.
    names = [img.name for img in rec.images.values()]
    ours = np.array([img.projection_center() for img in rec.images.values()])
    theirs = np.array([device[n] for n in names])
    found = pycolmap.estimate_sim3d_robust(ours, theirs)
    sim = found["tgt_from_src"] if found else None
    residual = None
    if sim is not None:
        rec.transform(sim)
        moved = np.array([img.projection_center() for img in rec.images.values()])
        residual = np.linalg.norm(moved - theirs, axis=1)
    model_dir = out / "model"
    shutil.rmtree(model_dir, ignore_errors=True)
    model_dir.mkdir()
    rec.write(model_dir)
    shutil.rmtree(out / "undistorted", ignore_errors=True)
    pycolmap.undistort_images(out / "undistorted", model_dir, images)
    text = out / "undistorted" / "sparse_txt"
    text.mkdir(exist_ok=True)
    pycolmap.Reconstruction(out / "undistorted" / "sparse").write_text(text)

    result = {
        "photos": len(records),
        "models": len(models),
        "registered": rec.num_reg_images(),
        "points": rec.num_points3D(),
        "mean_track_length": round(rec.compute_mean_track_length(), 2),
        "reprojection_px": round(rec.compute_mean_reprojection_error(), 3),
        "camera": {"model": cam.model.name, "params": [round(p, 2) for p in cam.params]},
        "device_focal_px_at_this_size": None,
        "to_device_scale": round(float(sim.scale), 4) if sim is not None else None,
        "centre_error_m": {
            "median": round(float(np.median(residual)), 3),
            "p95": round(float(np.percentile(residual, 95)), 3),
        }
        if residual is not None
        else None,
        "seconds": {
            "extract": round(t_extract),
            "match": round(t_match),
            "map": round(t_map),
            "total": round(time.monotonic() - t0),
        },
    }
    k = records[0]["intrinsics"]
    w = Image.open(images / names[0]).width
    result["device_focal_px_at_this_size"] = round(k["fx"] * w / k["width"], 1)
    (out / "summary.json").write_text(json.dumps(result, indent=1))
    print(json.dumps(result), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
