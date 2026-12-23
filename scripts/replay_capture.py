"""Replay a stored phone run to a running Studio, as the phone sent it, and report the result.

    recon studio --port 8790 --token dev
    python scripts/replay_capture.py --token dev --run ~/.cache/recce/phone-runs/run-xej684

`--run` is a run folder as the Studio stores it (`manifest.json`, `images.json`, `images/`,
`depth/`, `confidence/`): the photographs and records the capture app sent, in ARKit's
convention. Runs live in the local data cache (`$RECCE_DATA_DIR`), never in git. `--pace
recorded` keeps the gaps between the phone's timestamps; a number sends that many photographs a
second. After the run ends the script waits for the Studio to settle and prints, from the preview
snapshot, how many photographs were confirmed, placed and held, and why. It speaks plain HTTP to
the Studio's loopback listener.
"""

import argparse
import collections
import json
import sys
import time
from pathlib import Path

import httpx


def load_run(folder: Path) -> tuple[dict, list[dict]]:
    manifest = json.loads((folder / "manifest.json").read_text())
    images = json.loads((folder / "images.json").read_text())["images"]
    return manifest, sorted(images, key=lambda r: r["index"])


def header_of(manifest: dict) -> dict:
    keep = ("pose_convention", "frame", "clock", "depth")
    return {k: manifest[k] for k in keep if k in manifest}


def meta_of(rec: dict) -> dict:
    """The record the app sent: images.json's record less the Studio's file bookkeeping."""
    drop = {"file", "depth", "confidence", "format", "width", "height"}
    return {k: v for k, v in rec.items() if k not in drop}


def files_of(folder: Path, rec: dict) -> dict:
    files = {"image": (Path(rec["file"]).name, (folder / rec["file"]).read_bytes(), "image/heic")}
    for field in ("depth", "confidence"):
        if rec.get(field) and (folder / rec[field]).exists():
            data = (folder / rec[field]).read_bytes()
            files[field] = (Path(rec[field]).name, data, "image/png")
    return files


def summary(http: httpx.Client, project_id: str, run_id: str) -> dict:
    snap = http.get(f"/projects/{project_id}/preview").json()
    cams = [c for c in snap.get("cameras", []) if c.get("run_id") == run_id]
    held = [h for h in snap.get("held", []) if h.get("run_id") == run_id]
    return {
        "placed": len(cams),
        "confirmed": sum(1 for c in cams if c.get("confirmed")),
        "held": len(held),
        "held_reasons": dict(collections.Counter(h.get("reason") for h in held)),
        "points": (snap.get("points") or {}).get("count"),
        "latency": snap.get("latency"),
    }


def send(http: httpx.Client, folder: Path, records: list[dict], pace: str, name: str) -> tuple:
    manifest = json.loads((folder / "manifest.json").read_text())
    project_id = http.post("/projects", json={"name": name}).raise_for_status().json()["id"]
    body = {"kind": "capture_set", "device": "replay", "manifest": header_of(manifest)}
    resp = http.post(f"/projects/{project_id}/runs", json=body).raise_for_status()
    run_id = resp.json()["run_id"]
    print(f"project {project_id} run {run_id}: {len(records)} photographs", flush=True)
    stamps = [r.get("timestamp_ns") or 0 for r in records]
    started, hashes = time.monotonic(), []
    for n, rec in enumerate(records):
        due = (stamps[n] - stamps[0]) / 1e9 if pace == "recorded" else n / float(pace)
        wait = started + due - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        meta = {"meta": json.dumps(meta_of(rec))}
        url = f"/projects/{project_id}/runs/{run_id}/photos"
        resp = http.post(url, files=files_of(folder, rec), data=meta).raise_for_status()
        hashes.append(resp.json()["sha256"])
        if (n + 1) % 25 == 0:
            print(f"{n + 1}/{len(records)} sent", flush=True)
    cameras = json.loads((folder / "cameras.json").read_text())
    end = {"manifest": {"manifest": 1, "sha256": hashes}, "cameras": cameras}
    http.post(f"/projects/{project_id}/runs/{run_id}/end", json=end).raise_for_status()
    print(f"run ended after {time.monotonic() - started:.0f} s", flush=True)
    return project_id, run_id


def settle(http: httpx.Client, project_id: str, run_id: str, seconds: float) -> dict:
    """The Studio keeps matching after the end: wait until the counts stop changing."""
    last, steady, deadline = None, 0, time.monotonic() + seconds
    while time.monotonic() < deadline:
        s = summary(http, project_id, run_id)
        key = (s["confirmed"], s["held"], s["placed"])
        steady = steady + 1 if key == last else 0
        last = key
        if steady >= 6:
            break
        time.sleep(5)
    return summary(http, project_id, run_id)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("--studio", default="http://127.0.0.1:8790")
    ap.add_argument("--token", required=True)
    ap.add_argument("--run", required=True, type=Path, help="a stored run folder")
    ap.add_argument("--pace", default="recorded", help="'recorded', or photographs a second")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--project", help="project name (default: the run folder's name)")
    ap.add_argument("--settle", type=float, default=600, help="seconds to wait after the end")
    ap.add_argument("--out", type=Path, help="write the summary as JSON here")
    args = ap.parse_args(argv)

    folder = args.run.expanduser()
    _, records = load_run(folder)
    records = records[: args.limit] if args.limit else records
    base = args.studio.rstrip("/") + "/api/v1"
    with httpx.Client(base_url=base, timeout=120) as http:
        http.headers["Authorization"] = f"Bearer {args.token}"
        project_id, run_id = send(http, folder, records, args.pace, args.project or folder.name)
        result = {"project": project_id, "run": run_id, "photographs": len(records)}
        result |= settle(http, project_id, run_id, args.settle)
    print(json.dumps({k: v for k, v in result.items() if k != "latency"}), flush=True)
    if args.out:
        args.out.write_text(json.dumps(result, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
