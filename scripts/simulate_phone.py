"""Replay an ARKitScenes scan to a running Studio engine, one photograph at a time.

    python -m recon.service --port 8710 --pair
    python scripts/simulate_phone.py --studio http://127.0.0.1:8710 --code 123456 \
        --scene 42444515 --rate 2 --limit 20

The scan is read from `$RECCE_DATA_DIR/datasets/arkitscenes/raw/{Training,Validation}/<scene>/`
(ARKitScenes is non-commercial; it is used locally and never committed). Per photograph the
simulator sends the still (a PNG as it came), its pose, the intrinsics from the `.pincam` file,
the 16-bit depth in millimetres and the 8-bit confidence.

ARKitScenes writes `lowres_wide.traj` as `timestamp rx ry rz tx ty tz`: an axis-angle rotation
and a translation of the world-to-camera transform, OpenCV camera axes, z-up world (checked on
disk: with this reading the camera's down axis averages to world -z; see also
prototypes/RC-P10-room/room.py). By default the run declares exactly that. With `--as-arkit` the
simulator re-expresses each pose as ARKit would write it (camera-to-world, OpenGL camera axes, +y
up world), so the engine's ingest of the phone's convention is exercised before the app exists.
With `--two-runs` the scan is split into two runs of one project.
"""

import argparse
import hashlib
import json
import os
import sys
import time
from pathlib import Path

import httpx
import numpy as np
from scipy.spatial.transform import Rotation, Slerp

from recon import capture_set as cs

TRAJ_CONVENTION = {"direction": "world_to_camera", "axes": "opencv", "up": "+z"}
ARKIT_CONVENTION = {"direction": "camera_to_world", "axes": "opengl", "up": "+y"}
# z-up to y-up: (x, y, z) -> (x, z, -y), the inverse of capture_set.YUP_TO_ZUP.
ZUP_TO_YUP = np.array(cs.transpose(cs.YUP_TO_ZUP))
CV_TO_GL = np.array(cs.GL_TO_CV)  # its own inverse
SOURCE_TOL_S = 0.05


def scene_dir(scene: str) -> Path:
    if Path(scene).is_dir():
        return Path(scene)
    base = Path(os.environ.get("RECCE_DATA_DIR", "~/.cache/recce")).expanduser()
    for split in ("Training", "Validation"):
        cand = base / "datasets" / "arkitscenes" / "raw" / split / scene
        if cand.is_dir():
            return cand
    raise SystemExit(f"scene {scene!r} not found under {base}/datasets/arkitscenes/raw")


def stamp(path: Path) -> float:
    return float(path.stem.split("_", 1)[1])


def read_pincam(path: Path) -> dict:
    w, h, fx, fy, cx, cy = path.read_text().split()
    return {
        "width": int(w),
        "height": int(h),
        "fx": float(fx),
        "fy": float(fy),
        "cx": float(cx),
        "cy": float(cy),
    }


class Trajectory:
    """Poses at the traj's timestamps, interpolated (slerp and linear) in between."""

    def __init__(self, path: Path) -> None:
        rows = np.loadtxt(path)
        self.t = rows[:, 0]
        w2c = Rotation.from_rotvec(rows[:, 1:4])
        self.c2w = w2c.inv()
        self.centres = -self.c2w.apply(rows[:, 4:7])
        self._slerp = Slerp(self.t, self.c2w)

    def covers(self, ts: float) -> bool:
        return bool(self.t[0] <= ts <= self.t[-1])

    def at(self, ts: float) -> tuple[np.ndarray, np.ndarray]:
        """Camera-to-world rotation matrix (OpenCV axes, z-up) and camera centre."""
        rot = self._slerp([ts]).as_matrix()[0]
        centre = np.array([np.interp(ts, self.t, self.centres[:, i]) for i in range(3)])
        return rot, centre


def _record(position: np.ndarray, rot: np.ndarray, frame: str) -> dict:
    x, y, z, w = cs.matrix_to_quat(tuple(tuple(float(v) for v in row) for row in rot))
    return {
        "position": {"x": float(position[0]), "y": float(position[1]), "z": float(position[2])},
        "orientation": {"x": x, "y": y, "z": z, "w": w},
        "frame": frame,
        "source": "belief",
    }


def traj_pose(rot_c2w: np.ndarray, centre: np.ndarray) -> dict:
    """The pose as the trajectory states it: world-to-camera, OpenCV axes, z-up."""
    rot_w2c = rot_c2w.T
    return _record(-rot_w2c @ centre, rot_w2c, "arkitscenes")


def arkit_pose(rot_c2w: np.ndarray, centre: np.ndarray) -> dict:
    """The pose as the capture app writes it: camera-to-world, OpenGL axes, y-up."""
    return _record(ZUP_TO_YUP @ centre, ZUP_TO_YUP @ rot_c2w @ CV_TO_GL, "arkit")


def nearest(files: dict[float, Path], ts: float) -> Path | None:
    if not files:
        return None
    best = min(files, key=lambda t: abs(t - ts))
    return files[best] if abs(best - ts) <= SOURCE_TOL_S else None


def plan(scene: Path, stride: int, limit: int | None) -> list[tuple[Path, float]]:
    traj = Trajectory(scene / "lowres_wide.traj")
    frames = sorted((stamp(p), p) for p in (scene / "vga_wide").glob("*.png"))
    usable = [(p, ts) for ts, p in frames if traj.covers(ts)][::stride]
    return usable[:limit] if limit else usable


def send_run(http: httpx.Client, project_id: str, steps, scene: Path, args, label: str) -> None:
    traj = Trajectory(scene / "lowres_wide.traj")
    depth_files = {stamp(p): p for p in (scene / "lowres_depth").glob("*.png")}
    conf_files = {stamp(p): p for p in (scene / "confidence").glob("*.png")}
    convention = ARKIT_CONVENTION if args.as_arkit else TRAJ_CONVENTION
    pose_of = arkit_pose if args.as_arkit else traj_pose
    header = {
        "pose_convention": convention,
        "frame": {"name": "arkit" if args.as_arkit else "arkitscenes"},
        "clock": {"epoch": "scan"},
    }
    if not args.no_depth:
        header["depth"] = {"registration": "aligned"}
    resp = http.post(
        f"/projects/{project_id}/runs",
        json={"kind": "capture_set", "device": args.client_name, "manifest": header},
    )
    resp.raise_for_status()
    run_id = resp.json()["run_id"]
    print(f"{label}: run {run_id}, {len(steps)} photographs at {args.rate}/s")

    period = 1.0 / args.rate if args.rate > 0 else 0.0
    started = time.monotonic()
    hashes, first_intrinsics = [], None
    for n, (png, ts) in enumerate(steps, start=1):
        intr = read_pincam(scene / "vga_wide_intrinsics" / f"{png.stem}.pincam")
        first_intrinsics = first_intrinsics or intr
        rot, centre = traj.at(ts)
        image = png.read_bytes()
        hashes.append(hashlib.sha256(image).hexdigest())
        record = {
            "index": n,
            "sensor": "cam0",
            "sha256": hashes[-1],
            "pose": pose_of(rot, centre),
            "intrinsics": intr,
            "tracking_state": "normal",
        }
        files = {"image": (f"{n:06d}.png", image, "image/png")}
        depth = None if args.no_depth else nearest(depth_files, ts)
        conf = None if args.no_depth else nearest(conf_files, ts)
        if depth:
            files["depth"] = (f"{n:06d}.png", depth.read_bytes(), "image/png")
            if conf:
                files["confidence"] = (f"{n:06d}.png", conf.read_bytes(), "image/png")
        resp = http.post(
            f"/projects/{project_id}/runs/{run_id}/photos",
            files=files,
            data={"meta": json.dumps(record)},
        )
        resp.raise_for_status()
        print(f"{label} {n}/{len(steps)} {resp.status_code} {resp.json()['photo_id']}")
        wait = started + n * period - time.monotonic()
        if wait > 0 and n < len(steps):
            time.sleep(wait)

    resp = http.post(
        f"/projects/{project_id}/runs/{run_id}/end",
        json={
            "manifest": {"manifest": 1, "sha256": hashes, "site": f"arkitscenes-{scene.name}"},
            "cameras": {"cam0": {"model": "pinhole", **first_intrinsics}},
        },
    )
    resp.raise_for_status()
    print(f"{label}: run ended {resp.json()}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("--studio", default="http://127.0.0.1:8710", help="the Studio engine's URL")
    ap.add_argument("--code", help="a pairing code from the Studio")
    ap.add_argument("--token", help="a bearer token, instead of pairing")
    ap.add_argument("--scene", required=True, help="an ARKitScenes scene id or folder")
    ap.add_argument("--rate", type=float, default=2.0, help="photographs per second")
    ap.add_argument("--limit", type=int, help="stop after this many photographs")
    ap.add_argument("--stride", type=int, default=15, help="use every Nth frame (30 Hz source)")
    ap.add_argument("--project", default="ARKitScenes replay", help="name of the new project")
    ap.add_argument("--project-id", help="add the run to this existing project instead")
    ap.add_argument("--client-name", default="phone-simulator")
    ap.add_argument("--no-depth", action="store_true")
    ap.add_argument("--as-arkit", action="store_true", help="send poses in ARKit's convention")
    ap.add_argument("--two-runs", action="store_true", help="split the scan into two runs")
    args = ap.parse_args(argv)
    if not (args.code or args.token):
        ap.error("give --code or --token")

    scene = scene_dir(args.scene)
    steps = plan(scene, max(args.stride, 1), args.limit)
    if not steps:
        raise SystemExit("no frames fall inside the trajectory")

    with httpx.Client(base_url=args.studio.rstrip("/") + "/api/v1", timeout=60) as http:
        token = args.token
        if not token:
            resp = http.post("/pair", json={"code": args.code, "client_name": args.client_name})
            resp.raise_for_status()
            token = resp.json()["token"]
            print(f"paired with {resp.json()['studio_name']}")
        http.headers["Authorization"] = f"Bearer {token}"
        project_id = args.project_id
        if not project_id:
            resp = http.post("/projects", json={"name": args.project})
            resp.raise_for_status()
            project_id = resp.json()["id"]
        print(f"project {project_id}")
        halves = [steps[: len(steps) // 2], steps[len(steps) // 2 :]] if args.two_runs else [steps]
        for i, part in enumerate(halves, start=1):
            if part:
                send_run(http, project_id, part, scene, args, f"run {i}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
