"""ETH3D `kicker`, fed one photograph at a time: the preview on real 24 MP DSLR frames.

Skipped unless `$RECCE_DATA_DIR/datasets/eth3d/kicker` exists. Run it with `-s` to see the numbers.
"""

import time
from pathlib import Path

import pytest

from recon.preview import PhotoMeta, PreviewSession

N_PHOTOS = 20


def _kicker(data_dir: Path) -> Path:
    root = data_dir / "datasets" / "eth3d" / "kicker"
    if not (root / "images" / "dslr_images").is_dir():
        pytest.skip(f"ETH3D kicker not under {data_dir}")
    return root


def _intrinsics(root: Path) -> tuple[int, int, float, float, float, float]:
    for line in (root / "dslr_calibration_jpg" / "cameras.txt").read_text().splitlines():
        if line and not line.startswith("#"):
            f = line.split()
            w, h = int(f[2]), int(f[3])
            fx, fy, cx, cy = (float(v) for v in f[4:8])
            return w, h, fx, fy, cx, cy
    raise AssertionError("no camera in cameras.txt")


@pytest.mark.integration
@pytest.mark.slow
def test_kicker_registers_one_photo_at_a_time(data_dir, tmp_path):
    root = _kicker(data_dir)
    w, h, fx, fy, cx, cy = _intrinsics(root)
    images = sorted((root / "images" / "dslr_images").glob("*.JPG"))[:N_PHOTOS]
    assert len(images) == N_PHOTOS

    session = PreviewSession(tmp_path / "work", working_long_side=1600)
    # The calibration is COLMAP's own, so its principal point already counts from the corner.
    session.start_run("run-a", {"intrinsics": {"pixel_origin": "corner"}})
    seconds = []
    for i, path in enumerate(images):
        meta = PhotoMeta(
            photo_id=path.name, run_id="run-a", sha256=f"{i:064x}", width=w, height=h,
            fx=fx, fy=fy, cx=cx, cy=cy,
        )  # fmt: skip
        t = time.monotonic()
        session.add_photo(path, meta)
        seconds.append(time.monotonic() - t)
    live = sum(c["registered"] for c in session.snapshot()["cameras"])
    session.end_run("run-a")

    cams = [c for c in session.snapshot()["cameras"] if c["registered"]]
    q = session.quality()
    lat = q["latency"]
    print(
        f"\nkicker: {len(cams)}/{N_PHOTOS} registered at the end, "
        f"{live} before end_run; "
        f"{sum(seconds) / len(seconds):.1f} s per photo (add_photo wall time, "
        f"max {max(seconds):.1f} s); points {session.snapshot()['points']['count']}; "
        f"reprojection mean {q['reprojection']['mean_px']:.2f} px; "
        f"received to registered median {lat['received_to_registered']['median_s']:.1f} s; "
        f"gaps {sorted({g['kind'] for g in session.gaps()['gaps']})}"
    )
    assert len(cams) >= 15
    assert q["reprojection"]["mean_px"] < 2.0
    assert session.snapshot()["scale_state"] == "arbitrary"
