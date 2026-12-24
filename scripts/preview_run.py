"""Run a stored phone run through the preview engine in-process; report each photograph's verdict.

    python scripts/preview_run.py ~/.cache/recce/phone-runs/run-xej684 --out verdicts.json

No Studio, no HTTP: the run folder (as the Studio stores it) is read, each photograph placed and
matched in order, and the run ended, as the Studio does once the matcher keeps up. `--backlog N`
matches as if N photographs always waited, to reproduce a busy Studio. Prints the counts by reason
and, per photograph, the verdict's tracks and median reprojection error, so a change to the
engine can be measured on real captures. Runs live in the local data cache, never in git.
"""

import argparse
import collections
import json
import statistics
import sys
import tempfile
import time
from pathlib import Path

import numpy as np

from recon.preview import PreviewSession, compute, device_model
from recon.preview import session as session_mod
from recon.service.preview_api import make_meta, normalize_convention


def forward(rec: dict) -> np.ndarray:
    """The camera's view direction in ARKit's world (its -z axis)."""
    q = rec["pose"]["orientation"]
    x, y, z, w = q["x"], q["y"], q["z"], q["w"]
    return -np.array([2 * (x * z + w * y), 2 * (y * z - w * x), 1 - 2 * (x * x + y * y)])


def perturb(
    records: list[dict], count: int, metres: float, seed: int = 7, across: bool = False
) -> set[int]:
    """Moves `count` recorded poses by `metres`, in ARKit's y-up world: sideways to the walk
    (horizontal, perpendicular to the motion between neighbours), or with `across` horizontally
    across the camera's view, where one photograph sees a pose error best; returns the indices."""
    rng = np.random.default_rng(seed)
    pos = np.array([[r["pose"]["position"][a] for a in "xyz"] for r in records])
    chosen = sorted(rng.choice(np.arange(5, len(records) - 5), size=count, replace=False).tolist())
    for i in chosen:
        motion = forward(records[i]) if across else pos[i + 1] - pos[i - 1]
        side = np.cross(motion, [0.0, 1.0, 0.0])
        if np.linalg.norm(side) < 1e-6:
            side = np.array([1.0, 0.0, 0.0])
        side = side / np.linalg.norm(side) * metres
        for a, d in zip("xyz", side, strict=True):
            records[i]["pose"]["position"][a] += float(d)
    return {records[i]["index"] for i in chosen}


def run(
    folder: Path, work: Path, backlog: int = 0, moved: tuple = (0, 0.0, False)
) -> tuple[PreviewSession, list, set[int]]:
    manifest = json.loads((folder / "manifest.json").read_text())
    records = sorted(
        json.loads((folder / "images.json").read_text())["images"], key=lambda r: r["index"]
    )
    header = {
        k: manifest[k] for k in ("pose_convention", "frame", "clock", "depth") if k in manifest
    }
    convention = normalize_convention(header["pose_convention"])
    count, metres, across = moved
    shifted = perturb(records, count, metres, across=across) if count else set()
    session = PreviewSession(work)
    run_id = folder.name
    session.start_run(run_id, header)
    metas = []
    for rec in records:
        photo_id = Path(rec["file"]).name
        meta = make_meta(rec, photo_id, run_id, folder, convention)
        session.place(folder / rec["file"], meta)
        session.match(meta.uid, behind=backlog)
        metas.append(meta)
    session.end_run(run_id)
    return session, metas, shifted


def verdicts(session: PreviewSession, metas: list) -> list[dict]:
    reasons = {v["photo_id"]: v["reason"] for v in session.quality()["images"]}
    out = []
    for m in metas:
        v = session._verdicts.get(m.uid)
        out.append(
            {
                "photo_id": m.photo_id,
                "reason": reasons.get(m.photo_id),
                "tracks": getattr(v, "tracks", None),
                "observed": getattr(v, "observed", None),
                "median_px": getattr(v, "median_px", None),
            }
        )
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("run", type=Path)
    ap.add_argument("--backlog", type=int, default=0)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--move", type=int, default=0, help="move this many poses sideways")
    ap.add_argument("--by", type=float, default=0.10, help="metres to move them")
    ap.add_argument("--limit-deg", type=float, help="override the confirmation limit, in degrees")
    ap.add_argument("--across", action="store_true", help="move them across the camera's view")
    ap.add_argument("--threads", type=int, help="CPU threads (default: every core but one)")
    ap.add_argument("--first-octave", type=int, help="override SIFT's first octave (-1 upsamples)")
    ap.add_argument("--features", type=int, help="override the most SIFT features per photograph")
    ap.add_argument("--partners-by", choices=("centre", "look_at"), help="how partners are chosen")
    args = ap.parse_args(argv)
    compute.configure(args.threads)
    if args.first_octave is not None:
        session_mod.SIFT_FIRST_OCTAVE = args.first_octave
    if args.features:
        session_mod.MAX_FEATURES = args.features
    if args.partners_by:
        session_mod.PARTNERS_BY = args.partners_by
    if args.limit_deg:
        device_model.CONFIRM_MAX_REPROJ_DEG = args.limit_deg
    started = time.monotonic()
    with tempfile.TemporaryDirectory(dir=Path.home() / ".cache" / "recce") as tmp:
        moved = (args.move, args.by, args.across)
        folder = args.run.expanduser()
        session, metas, shifted = run(folder, Path(tmp) / "work", args.backlog, moved)
        rows = verdicts(session, metas)
        snap = session.snapshot()
        laps = session._latency.values()
        steps = [r["match_steps_s"] for r in laps if r.get("match_steps_s")]
    counts = collections.Counter(r["reason"] or "confirmed" for r in rows)
    med = {
        reason: round(
            statistics.median(
                x["median_px"] for x in rows if x["reason"] == reason and x["median_px"]
            ),
            2,
        )
        for reason in counts
        if any(x["reason"] == reason and x["median_px"] for x in rows)
    }
    index = {m.photo_id: i for i, m in enumerate(metas, start=1)}
    flagged = {r["photo_id"] for r in rows if r["reason"]}
    moved_ids = {r["photo_id"] for r in rows if index[r["photo_id"]] in shifted}
    result = {
        "run": args.run.name,
        "photographs": len(rows),
        "counts": dict(counts),
        "median_px_by_reason": med,
        "points": (snap.get("points") or {}).get("count"),
        "seconds": round(time.monotonic() - started),
        "match_steps_median_s": {
            k: round(statistics.median(x[k] for x in steps), 3) for k in (steps[0] if steps else {})
        },
        "match_steps_total_s": {
            k: round(sum(x[k] for x in steps), 1) for k in (steps[0] if steps else {})
        },
        "moved": len(moved_ids),
        "moved_flagged": len(moved_ids & flagged),
        "clean_flagged": len(flagged - moved_ids),
        "moved_reasons": dict(
            collections.Counter(r["reason"] for r in rows if r["photo_id"] in moved_ids)
        ),
    }
    print(json.dumps(result), flush=True)
    if args.out:
        args.out.write_text(json.dumps({**result, "photos": rows}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
