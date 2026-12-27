"""Part 3, seen views: the mesh rendered from each photograph's camera against the photograph
itself. These photographs made the model: the figures are NOT held-out figures."""

from __future__ import annotations

import math
from pathlib import Path

import cv2
import numpy as np

from recon.ruler import compare, not_measured, photo
from recon.ruler.load import Camera
from recon.ruler.render import BACKGROUND, HOLE, Scene

LONG_SIDE = 480
SUPERSAMPLE = 3
MAX_VIEWS = 60
# The long side a camera asked for by name has its pair written at.
NAMED_LONG_SIDE = 960
FIGURES = ("psnr_raw_db", "psnr_fitted_db", "ssim_raw", "ssim_fitted", "compared_share")


def _reduced(image: np.ndarray, size: tuple[int, int]) -> np.ndarray:
    return cv2.resize(image, size, interpolation=cv2.INTER_AREA)


def rendered(scene: Scene, camera: Camera) -> tuple[np.ndarray, np.ndarray]:
    """The mesh from the camera at its size, supersampled; a pixel counts as covered only when
    every one of its samples meets a surface that faces the camera."""
    fine = camera.resized(camera.width * SUPERSAMPLE, camera.height * SUPERSAMPLE)
    cast = scene.cast(fine)
    size = (camera.width, camera.height)
    share = _reduced((cast["hit"] & cast["facing"]).astype(np.float32), size)
    return _reduced(scene.colour(cast), size), share > 1 - 1e-4


def photographed(
    photographs: photo.Photographs, camera: Camera, small: Camera
) -> tuple[np.ndarray, np.ndarray]:
    fine = small.resized(small.width * SUPERSAMPLE, small.height * SUPERSAMPLE)
    picture, inside = photographs.taken(camera, fine)
    size = (small.width, small.height)
    share = _reduced(inside.astype(np.float32), size)
    return _reduced(picture, size), share > 1 - 1e-4


def figures(picture: np.ndarray, render: np.ndarray, mask: np.ndarray) -> dict:
    fitted, gains, offsets = compare.fit_gain_offset(render, picture, mask)
    return {
        "compared_share": float(mask.mean()),
        "psnr_raw_db": compare.psnr(picture, render, mask),
        "psnr_fitted_db": compare.psnr(picture, fitted, mask),
        "ssim_raw": compare.ssim(picture, render, mask),
        "ssim_fitted": compare.ssim(picture, fitted, mask),
        "gain": gains,
        "offset": offsets,
    }


def _summary(views: list[dict]) -> tuple[dict, dict]:
    median, p10 = {}, {}
    for name in FIGURES:
        values = [v[name] for v in views if v[name] is not None]
        if values:
            median[name] = float(np.median(values))
            p10[name] = float(np.percentile(values, 10))
        else:
            median[name] = p10[name] = not_measured("too few covered pixels in every view")
    return median, p10


def _pair(scene: Scene, small: Camera, picture, render, covered) -> np.ndarray:
    opening = scene.holes(small, covered, outside=False)
    ground = np.where(opening[..., None], np.array(HOLE, np.uint8), np.array(BACKGROUND, np.uint8))
    return np.hstack([picture, np.where(covered[..., None], render, ground)])


def asked(cameras: list[Camera] | None, names: list[str]) -> list[tuple[str, list[Camera]]]:
    """For each name, `PHOTO_ID` or `RUN_ID/PHOTO_ID`, with or without the file's ending, the
    placed cameras it names: none, or one for each run that holds that id."""
    found = []
    for name in names:
        run, _, wanted = name.rpartition("/")
        mine = [
            c
            for c in cameras or []
            if (not run or c.run_id == run) and wanted in (c.photo_id, Path(c.photo_id).stem)
        ]
        found.append((name, mine))
    return found


def named_view(
    scene: Scene,
    camera: Camera,
    photographs: photo.Photographs | None,
    out: Path,
    folder: str,
    taken: dict,
) -> dict:
    """One camera asked for by name: figured as the sample's are, its pair written large."""
    if photographs is None:
        return not_measured("no --runs-dir given")
    if not scene.coloured:
        return not_measured("the mesh has no colours to compare")
    small, large = camera.fitted(LONG_SIDE), camera.fitted(NAMED_LONG_SIDE)
    try:
        if camera.key not in taken:
            taken[camera.key] = photographed(photographs, camera, small)
        big, _ = photographed(photographs, camera, large)
    except photo.PhotoError as exc:
        return not_measured(str(exc))
    picture, inside = taken[camera.key]
    render, covered = rendered(scene, small)
    file = f"{folder}/named_{camera.run_id}_{Path(camera.photo_id).stem}.png"
    drawn, drawn_covered = rendered(scene, large)
    (out / folder).mkdir(parents=True, exist_ok=True)
    pair = _pair(scene, large, big, drawn, drawn_covered)
    cv2.imwrite(str(out / file), cv2.cvtColor(pair, cv2.COLOR_RGB2BGR))
    return {"file": file} | figures(picture, render, covered & inside)


def seen_views(
    scene: Scene,
    cameras: list[Camera],
    photographs: photo.Photographs,
    out: Path,
    folder: str,
    taken: dict,
) -> dict:
    """`folder`: where the pairs go, under `out`. `taken` keeps the photographs between the
    meshes of one reconstruction."""
    if not scene.coloured:
        return not_measured("the mesh has no colours to compare")
    every = max(1, math.ceil(len(cameras) / MAX_VIEWS))
    (out / folder).mkdir(parents=True, exist_ok=True)
    views, skipped = [], []
    for camera in cameras[::every]:
        named = {"run_id": camera.run_id, "photo_id": camera.photo_id}
        small = camera.fitted(LONG_SIDE)
        try:
            if camera.key not in taken:
                taken[camera.key] = photographed(photographs, camera, small)
        except photo.PhotoError as exc:
            skipped.append(named | {"reason": str(exc)})
            continue
        picture, inside = taken[camera.key]
        render, covered = rendered(scene, small)
        file = f"{folder}/{camera.run_id}_{Path(camera.photo_id).stem}.png"
        pair = _pair(scene, small, picture, render, covered)
        cv2.imwrite(str(out / file), cv2.cvtColor(pair, cv2.COLOR_RGB2BGR))
        views.append(named | {"file": file} | figures(picture, render, covered & inside))
    if not views:
        reasons = sorted({s["reason"] for s in skipped})
        return not_measured("no photograph could be compared: " + "; ".join(reasons))
    median, p10 = _summary(views)
    return {
        "note": "seen views: these photographs made the model; not held-out figures",
        "lens_from": sorted(photographs.used),
        "every_kth": every,
        "compared": len(views),
        "skipped": skipped,
        "median": median,
        "p10": p10,
        "views": views,
    }
