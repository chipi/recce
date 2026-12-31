"""The model from photographs alone against ETH3D's reference cameras: how far the two agree after
the model is fitted to them, a guard against getting worse. It is no measure of accuracy: the fit
absorbs what all cameras share. A low reprojection error would guard nothing (review of ec543ce,
M11).

Skipped unless the sets are under `$RECCE_DATA_DIR/datasets/eth3d`; they are only read. Run with
`-s` to see the figures.
"""

import shutil
import time
from pathlib import Path

import numpy as np
import pycolmap
import pytest
from PIL import Image

from recon import sfm
from recon.ruler.reference_cameras import align_orientations
from recon.stages import camera_meta

LONG_SIDE = 1600
# Camera centre error as a share of the scene's size (the farthest camera pair), median and worst,
# in percent; rotation error in degrees, median and worst, after the model is turned onto the truth
# by the orientations alone (as the ruler does: a turn fitted to camera centres that lie almost in
# a plane tips, and every camera's angle with it); focal length error in percent, median.
# Measured 2026-12-30 at 1600 px and 4,000 features with the principal point found (ADR-0041;
# pycolmap 4.2.1, Linux, a loaded machine), the worst of four runs:
#              centre median  centre max  rotation median  rotation max  focal
#   pipes (14)      0.15         0.68          0.11            0.24       0.37
#   kicker (31)     0.08         0.68          0.11            0.55       0.17
#   courtyard (38)  0.12         0.32          0.11            0.25       0.10
# With it held in the middle (2026-12-28, Apple laptop) pipes stood at 0.24 and 0.41 degrees.
# A photograph placed 3.4 degrees wrong passed while only the median was bounded.
BOUNDS = {
    "centre_median": 0.3,
    "centre_max": 1.2,
    "rotation_median": 0.3,
    "rotation_max": 1.2,
    "focal": 1.0,
}


def _truth(root: Path) -> dict[str, tuple[np.ndarray, np.ndarray, float]]:
    """Each photograph's centre, camera-from-world rotation and calibrated focal length as a share
    of the long side, by file name."""
    calibration = root / "dslr_calibration_jpg"
    focals = {
        f[0]: float(f[4]) / max(int(f[2]), int(f[3]))
        for line in (calibration / "cameras.txt").read_text().splitlines()
        if line and not line.startswith("#") and (f := line.split())
    }
    lines = [
        line
        for line in (calibration / "images.txt").read_text().splitlines()
        if not line.startswith("#")
    ]
    poses = {}
    for line in lines[::2]:
        f = line.split()
        w, x, y, z = (float(v) for v in f[1:5])
        turn = pycolmap.Rotation3d(np.array([x, y, z, w])).matrix()
        centre = -turn.T @ np.array([float(v) for v in f[5:8]])
        poses[Path(f[9]).name] = (centre, turn, focals[f[8]])
    return poses


@pytest.mark.integration
@pytest.mark.slow
@pytest.mark.parametrize("name", ["pipes", "kicker", "courtyard"])
def test_a_photo_only_model_is_accurate(data_dir, tmp_path, name):
    root = data_dir / "datasets" / "eth3d" / name
    if not (root / "images" / "dslr_images").is_dir():
        pytest.skip(f"ETH3D {name} not under {data_dir}")
    poses = _truth(root)
    sources = sorted((root / "images" / "dslr_images").glob("*.JPG"))
    images = []
    for path in sources:
        meta = camera_meta.read(path)
        with Image.open(path) as im:
            im.draft("RGB", (LONG_SIDE, LONG_SIDE))
            small = im.convert("RGB")
            small.thumbnail((LONG_SIDE, LONG_SIDE))
        images.append(tmp_path / path.name)
        small.save(images[-1], quality=95, exif=camera_meta.to_exif(meta))
    got = sfm.build_from_images(images, tmp_path / "model", features=4000)

    rec = pycolmap.Reconstruction(tmp_path / "model" / "sparse" / "0")
    found = {sources[int(Path(i.name).stem)].name: i for i in rec.images.values()}
    names = sorted(found)
    true_c = np.array([poses[n][0] for n in names])
    own_c = np.array([found[n].projection_center() for n in names])
    sim = pycolmap.estimate_sim3d(own_c, true_c)
    turn = sim.rotation.matrix()
    size = float(np.max(np.linalg.norm(true_c[:, None] - true_c[None], axis=2)))
    off = np.linalg.norm(
        np.array([sim.scale * turn @ c + sim.translation for c in own_c]) - true_c, axis=1
    )
    mine = np.array([found[n].cam_from_world().rotation.matrix().T for n in names])
    theirs = np.array([poses[n][1].T for n in names])
    onto = align_orientations(mine, theirs)
    cos = (np.einsum("nij,nij->n", onto @ mine, theirs) - 1) / 2
    angles = np.degrees(np.arccos(np.clip(cos, -1, 1)))
    focal_errors = [
        abs(
            rec.cameras[found[n].camera_id].params[0]
            / (poses[n][2] * max(rec.cameras[found[n].camera_id].width,
                                 rec.cameras[found[n].camera_id].height))
            - 1
        )
        for n in names
    ]  # fmt: skip
    measured = {
        "centre_median": 100 * float(np.median(off)) / size,
        "centre_max": 100 * float(off.max()) / size,
        "rotation_median": float(np.median(angles)),
        "rotation_max": float(angles.max()),
        "focal": 100 * float(np.median(focal_errors)),
    }
    print(
        f"\n{name}: {len(names)}/{len(images)} placed, focal {got['focal']['state']},"
        f" { {k: round(v, 3) for k, v in measured.items()} }"
    )
    assert len(names) >= 0.9 * len(images)
    over = {k: measured[k] for k, bound in BOUNDS.items() if measured[k] >= bound}
    if over or got["focal"]["state"] != "determined":
        print(_keep(data_dir, tmp_path / "model", name, rec))
    assert got["focal"]["state"] == "determined"
    assert all(c["centre"]["refined"] for c in got["cameras"])
    for key, bound in BOUNDS.items():
        assert measured[key] < bound, (key, measured[key])


def _keep(data_dir: Path, model: Path, name: str, rec: pycolmap.Reconstruction) -> str:
    """A run over a bound is kept with its database, and what the agreement check saw is said: one
    failure in about 140 runs (2026-12-26) left a number and nothing to examine."""
    kept = data_dir / "kept" / "sfm-accuracy" / f"{name}-{time.strftime('%Y%m%dT%H%M%S')}"
    shutil.copytree(model, kept)
    shares = {}
    for db in model.rglob("*.db"):
        agree: dict[str, int] = {}
        total: dict[str, int] = {}
        for a, b, ok, n in sfm._agreeing(rec, db):
            for photo in (a, b):
                agree[photo] = agree.get(photo, 0) + ok
                total[photo] = total.get(photo, 0) + n
        shares = {photo: round(agree[photo] / total[photo], 3) for photo in total if total[photo]}
    lowest = sorted(shares.items(), key=lambda item: item[1])[:3]
    return f"{name}: over a bound; the run is kept in {kept}; lowest agreeing shares {lowest}"
