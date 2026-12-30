"""A whole pass on this computer's own server and node, with the real stages: synthetic
photographs with depth and pose, a camera solve, a textured mesh and the datasheet."""

import json
import sys
import time
from pathlib import Path

import cv2
import pytest
import rig
from fastapi.testclient import TestClient

from recon import local
from recon.service.app import create_app

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "preview"))

import synthetic_scene as scene3d

API = "/api/v1"

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="not on Windows yet")


def _record(i: int, centre) -> dict:
    pose = scene3d.arkit_record(centre) | {"frame": "arkit", "source": "belief"}
    k = {"fx": scene3d.FOCAL, "fy": scene3d.FOCAL, "cx": scene3d.CX, "cy": scene3d.CY}
    return {
        "index": i,
        "sensor": "cam0",
        "pose": pose,
        "intrinsics": k | {"width": scene3d.W, "height": scene3d.H},
        "tracking_state": "normal",
    }


def _png(array) -> bytes:
    return cv2.imencode(".png", array)[1].tobytes()


def test_a_full_pass_runs_on_this_computer(tmp_path, monkeypatch, studio_home_under_tmp):
    rig.isolate(monkeypatch, tmp_path)
    monkeypatch.delenv("RECCE_TEST_STANDIN")
    app = create_app(
        home=studio_home_under_tmp,
        projects_dir=tmp_path / "projects",
        launch_token="t",  # noqa: S106
        local_compute=True,
    )
    with TestClient(app, base_url="http://127.0.0.1") as client:
        client.headers["Authorization"] = "Bearer t"
        compute = local.active(studio_home_under_tmp)
        rig.until(lambda: compute.status()["state"] == "ready", message="not ready")
        project = client.post(f"{API}/projects", json={"name": "Corner"}).json()["id"]
        header = {
            "pose_convention": {"direction": "camera_to_world", "axes": "opengl", "up": "+y"},
            "frame": {"name": "arkit"},
            "clock": {"epoch": "test"},
            "depth": {"registration": "aligned"},
        }
        made = client.post(f"{API}/projects/{project}/runs", json={"manifest": header})
        run = made.json()["run_id"]
        for i, azimuth in enumerate(range(20, 75, 6)):
            centre = scene3d.arc_centre(azimuth)
            depth = scene3d.render_depth(centre)
            files = {
                "image": (f"{i}.png", _png(scene3d.render(centre)), "image/png"),
                "depth": ("d.png", _png(depth), "image/png"),
                "confidence": ("c.png", _png((depth > 0).astype("uint8") * 2), "image/png"),
            }
            meta = {"meta": json.dumps(_record(i, centre))}
            sent = client.post(
                f"{API}/projects/{project}/runs/{run}/photos", files=files, data=meta
            )
            assert sent.status_code == 202, sent.text
        assert client.post(f"{API}/projects/{project}/runs/{run}/end").status_code == 200

        started = time.monotonic()
        r = client.post(f"{API}/projects/{project}/full-pass", json={})
        assert r.status_code == 200, r.text

        def ended():
            job = client.get(f"{API}/projects/{project}/jobs").json()[0]
            return job if job["state"] not in ("queued", "running") else None

        job = rig.until(ended, 600, "the pass did not end")
        assert job["state"] == "done", job
        assert not [s for s in job["stages"] if s["state"] == "failed"], job["stages"]
        sizes = {
            name: sum(f.stat().st_size for f in folder.rglob("*") if f.is_file())
            for name, folder in (
                ("server", studio_home_under_tmp / "local" / "server" / "blobs"),
                ("node", studio_home_under_tmp / "local" / "node"),
                ("project", tmp_path / "projects"),
            )
        }
        stages = [s["stage"] for s in job["stages"]]
        print(f"pass of 10 photographs: {time.monotonic() - started:.0f} s, {stages}, {sizes}")
