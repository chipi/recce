"""Solves a set's photographs as a pass does, into a folder of this prototype's own.

The set is read only. Which photographs go in: those the reference reconstruction placed.
Run with PYTHONPATH on the engine and RECCE_DATA_DIR inside the output folder.
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from recon import gps
from recon.service import fullpass, importing
from recon.stages import camera_meta, sfm_colmap

LONG_SIDE = 3200  # the working size of the reference passes


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("set", type=Path, help="a catalog set: holds runs/")
    ap.add_argument("reference", type=Path, help="the reference reconstruction's folder")
    ap.add_argument("out", type=Path)
    args = ap.parse_args()

    cameras = json.loads((args.reference / "cameras.json").read_text())["cameras"]
    wanted = {(c["run_id"], c["photo_id"]) for c in cameras}
    copies = args.out / "inputs"
    copies.mkdir(parents=True, exist_ok=True)
    inputs, fixes = {}, {}
    began = time.monotonic()
    for run, photo in sorted(wanted):
        original = args.set / "runs" / run / "images" / photo
        copy = copies / f"{run}__{photo}.jpg"
        if not copy.is_file():
            data = fullpass.working_copy(original, LONG_SIDE, camera_meta.read(original))
            if data is None:
                raise SystemExit(f"no working copy of {photo}")
            copy.write_bytes(data)
        inputs[f"image/{run}/{photo}"] = copy
        if fix := importing.gps_entry(original).get("gps"):
            fixes[run, photo] = fix
    copy_seconds = time.monotonic() - began

    said = {"working": {"long_side": LONG_SIDE, "jpeg_quality": 90, "depth": False}}
    inputs["preview"] = args.out / "preview.json"
    inputs["preview"].write_text(json.dumps(said))
    if found := gps.offsets(fixes):
        listed = [{"run_id": r, "photo_id": p, **at} for (r, p), at in found[0].items()]
        inputs["positions"] = args.out / "positions.json"
        inputs["positions"].write_text(json.dumps({"photos": listed}))

    work = args.out / "sfm"
    work.mkdir(exist_ok=True)
    began = time.monotonic()
    made = sfm_colmap.run(inputs, {}, work)
    seconds = time.monotonic() - began
    stats = json.loads(made["sfm_stats"].read_text())
    result = {
        "photographs": len(wanted),
        "placed": stats.get("registered", stats.get("images")),
        "copy_seconds": round(copy_seconds, 1),
        "sfm_seconds": round(seconds, 1),
    }
    (args.out / "solve.json").write_text(json.dumps(result))
    print(json.dumps(result))


if __name__ == "__main__":
    main()
