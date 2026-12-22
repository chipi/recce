import importlib.util
from pathlib import Path

import httpx
import numpy as np
import pytest
from PIL import Image
from scipy.spatial.transform import Rotation
from svc_helpers import AUTH, TOKEN, LiveServer, depth_png, make_app

from recon import capture_set
from recon.service.preview_api import engine_pose, normalize_convention

API = "/api/v1"
SCRIPT = Path(__file__).parents[2] / "scripts" / "simulate_phone.py"


@pytest.fixture(scope="module")
def sim():
    spec = importlib.util.spec_from_file_location("simulate_phone", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def scene(tmp_path):
    """A synthetic scan in ARKitScenes' layout: 30 Hz frames, a 10 Hz trajectory."""
    root = tmp_path / "scan" / "99999"
    for sub in ("vga_wide", "vga_wide_intrinsics", "lowres_depth", "confidence"):
        (root / sub).mkdir(parents=True)
    rows = []
    for k in range(14):  # 10.0 .. 11.3 s, a camera sliding along x and turning about z
        rot = Rotation.from_euler("z", 5 * k, degrees=True) * Rotation.from_euler(
            "x", 180, degrees=True
        )
        c2w = rot  # OpenCV axes with the camera looking down, then yawing
        centre = np.array([0.1 * k, 0.0, 1.0])
        w2c = c2w.inv()
        t = -w2c.apply(centre)
        rows.append([10.0 + 0.1 * k, *w2c.as_rotvec(), *t])
    np.savetxt(root / "lowres_wide.traj", rows)
    for k in range(40):
        name = f"99999_{10.0 + k / 30:.3f}"
        Image.new("RGB", (64, 48), (k * 5, 30, 60)).save(root / "vga_wide" / f"{name}.png")
        (root / "vga_wide_intrinsics" / f"{name}.pincam").write_text("64 48 50.0 50.0 32.0 24.0")
        (root / "lowres_depth" / f"{name}.png").write_bytes(depth_png(1000 + k))
        (root / "confidence" / f"{name}.png").write_bytes(depth_png(2))
    return root


def centre_of(meta) -> list[float]:
    q, t = meta.pose.quaternion, meta.pose.translation
    rot = capture_set.quat_to_matrix(q["x"], q["y"], q["z"], q["w"])
    return [round(c, 5) for c in capture_set.camera_centre(rot, (t["x"], t["y"], t["z"]))]


def test_both_conventions_describe_the_same_camera(sim):
    rot = Rotation.from_euler("zyx", [30, -20, 10], degrees=True).as_matrix()
    centre = np.array([1.0, -2.0, 0.5])
    for name, convention, pose in (
        ("traj", sim.TRAJ_CONVENTION, sim.traj_pose(rot, centre)),
        ("arkit", sim.ARKIT_CONVENTION, sim.arkit_pose(rot, centre)),
    ):
        w2c, t = engine_pose(pose, normalize_convention(convention))
        assert capture_set.camera_centre(w2c, t) == pytest.approx(tuple(centre), abs=1e-9), name
        assert np.array(capture_set.transpose(w2c)) == pytest.approx(rot, abs=1e-9), name


def test_replay_pairs_sends_and_ends(sim, scene, tmp_path, capsys):
    app = make_app(tmp_path)
    sessions = app.state.sessions
    with LiveServer(app) as live:
        code = httpx.post(f"{live.url}{API}/pairing/start", headers=AUTH).json()["code"]
        rc = sim.main(
            [
                "--studio", live.url, "--code", code, "--scene", str(scene),
                "--rate", "1000", "--limit", "5", "--stride", "3", "--project", "Replay",
            ]
        )  # fmt: skip
        assert rc == 0
        listed = httpx.get(f"{live.url}{API}/projects", headers=AUTH).json()
        assert [(p["name"], p["photo_count"]) for p in listed] == [("Replay", 5)]
        app.state.drain(listed[0]["id"])
        # The one-time code is spent.
        again = httpx.post(f"{live.url}{API}/pair", json={"code": code})
        assert again.status_code == 403
    out = capsys.readouterr().out
    assert "paired with" in out and "run ended" in out
    run_dir = next((tmp_path / "projects" / "Replay" / "runs").iterdir())
    cset = capture_set.load(run_dir)
    assert len(cset.frames) == 5
    assert cset.convention.direction == "world_to_camera" and cset.convention.world_up == "+z"
    assert (run_dir / "depth" / "000001.png").is_file()
    assert (run_dir / "confidence" / "000001.png").is_file()
    assert len(sessions[0].metas) == 5
    # Frame 1 sits at t=10.0: the camera is at the trajectory's first centre.
    assert centre_of(sessions[0].metas[0]) == pytest.approx([0.0, 0.0, 1.0], abs=1e-4)


def test_as_arkit_and_two_runs(sim, scene, tmp_path):
    app = make_app(tmp_path)
    with LiveServer(app) as live:
        common = ["--studio", live.url, "--token", TOKEN, "--scene", str(scene), "--rate", "1000"]
        common += ["--limit", "6", "--stride", "3", "--no-depth"]
        assert sim.main([*common, "--project", "Traj"]) == 0
        assert sim.main([*common, "--project", "Ark", "--as-arkit", "--two-runs"]) == 0
        projects = {
            p["name"]: p["id"] for p in httpx.get(f"{live.url}{API}/projects", headers=AUTH).json()
        }
        for pid in projects.values():
            app.state.drain(pid)
    traj_session, ark_session = app.state.sessions
    ark = np.array([centre_of(m) for m in ark_session.metas])
    traj = np.array([centre_of(m) for m in traj_session.metas])
    assert ark.shape == (6, 3) and np.allclose(ark, traj, atol=1e-4)
    assert len(ark_session.started) == 2 and len(ark_session.ended) == 2
    assert ark_session.started[0][1]["pose_convention"]["world_up"] == "+y"
    runs = sorted((tmp_path / "projects" / "Ark" / "runs").iterdir())
    assert [len(capture_set.load(r).frames) for r in runs] == [3, 3]
    assert not (runs[0] / "depth").exists()
