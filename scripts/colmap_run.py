"""Build the COLMAP model of a stored phone run at its device poses (recon.sfm, as sfm/colmap).

    python scripts/colmap_run.py ~/.cache/recce/phone-runs/run-xej684 ~/.cache/recce/colmap/desk

Reads the run as the Studio stores it (photographs, ARKit intrinsics and poses), converts the poses
to the engine's convention, and calls `recon.sfm.build`, which writes `undistorted/` (images,
`sparse/`, `sparse_txt/`) for OpenMVS and splat trainers. Prints the model's statistics and writes
`summary.json`. Runs stay in the local data cache, never in git.
"""

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np
from pi_heif import register_heif_opener

from recon import sfm
from recon.preview import compute
from recon.service.preview_api import engine_pose, normalize_convention

register_heif_opener()


def shots(folder: Path) -> list[sfm.Shot]:
    manifest = json.loads((folder / "manifest.json").read_text())
    convention = normalize_convention(manifest["pose_convention"])
    records = sorted(
        json.loads((folder / "images.json").read_text())["images"], key=lambda r: r["index"]
    )
    found = []
    for rec in records:
        rot, trans = engine_pose(rec["pose"], convention)
        k = rec["intrinsics"]
        found.append(
            sfm.Shot(
                Path(rec["file"]).stem + ".jpg",
                folder / rec["file"],
                (k["fx"], k["fy"], k["cx"], k["cy"]),
                np.asarray(rot, dtype=float),
                np.asarray(trans, dtype=float),
            )
        )
    return found


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("run", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--partners", type=int, default=20)
    ap.add_argument("--max-angle", type=float, default=60.0)
    ap.add_argument("--features", type=int, default=8000)
    ap.add_argument("--threads", type=int, help="CPU threads (default: every core but one)")
    args = ap.parse_args(argv)
    compute.configure(args.threads)
    out = args.out.expanduser()
    out.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    result = sfm.build(
        shots(args.run.expanduser()),
        out,
        features=args.features,
        partners=args.partners,
        max_angle=args.max_angle,
    )
    result["seconds"] = round(time.monotonic() - started)
    (out / "summary.json").write_text(json.dumps(result, indent=1))
    print(json.dumps(result), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
