"""A refused heartbeat stops the agent's work on a task (cancel a job, 2026-12-24)."""

import dataclasses
import hashlib
import os
import sys
import tarfile
import threading
import time
from pathlib import Path

import pytest
import scene
from fastapi.testclient import TestClient

from recon.agent import Agent
from recon.server import ServerConfig, create_app
from recon.stages import STAGES, mesh_openmvs, splat_brush

B = "/server/v1"
# Long enough to tell a stopped program from one that ran to its end.
PROGRAM_S = 8


@pytest.fixture
def server(tmp_path, clock):
    # A short lease for quick heartbeats; the frozen clock keeps it from lapsing.
    app = create_app(ServerConfig(root=tmp_path / "server", lease_s=1), clock)
    client = TestClient(app, base_url="http://testserver")
    bearer = "a-token-from-before-roles"
    app.state.coordinator.add_token(hashlib.sha256(bearer.encode()).hexdigest(), "t")
    client.headers["Authorization"] = f"Bearer {bearer}"
    return client


def _sent(server):
    seen: list[tuple[str, str]] = []
    server.event_hooks = {"request": [lambda r: seen.append((r.method, r.url.path))]}
    return seen


def _job(server):
    return server.post(f"{B}/jobs", json=scene.upload_scene(server)).json()["job_id"]


def _script(path: Path, body: str) -> Path:
    path.write_text(f"#!{sys.executable}\nimport os, signal, sys, time\n{body}")
    path.chmod(0o755)
    return path


def _sfm_tar(tmp_path: Path) -> Path:
    model = tmp_path / "model" / "undistorted"
    model.mkdir(parents=True)
    tar = tmp_path / "sfm.tar"
    with tarfile.open(tar, "w") as t:
        t.add(model, arcname="undistorted")
    return tar


def _stage(monkeypatch, fn):
    monkeypatch.setitem(STAGES, "mesh/tsdf", dataclasses.replace(STAGES["mesh/tsdf"], fn=fn))


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def _verdicts(seen):
    return [p for m, p in seen if m == "POST" and p.endswith(("/complete", "/fail"))]


def test_cancelling_terminates_the_stage_program(server, tmp_path, monkeypatch):
    pid_file, finished = tmp_path / "pid", tmp_path / "finished"
    brush = _script(
        tmp_path / "brush",
        f"open({str(pid_file)!r}, 'w').write(str(os.getpid()))\n"
        f"time.sleep({PROGRAM_S})\nopen({str(finished)!r}, 'w').write('x')\n",
    )
    monkeypatch.setattr(splat_brush, "tool_path", lambda name: brush)
    tar = _sfm_tar(tmp_path)
    job = _job(server)

    def stage(inputs, params, workdir):
        # Cancelled before the program has started, a loaded machine stops it before it writes
        # its pid, and nothing is left to check.
        def cancel_once_the_program_runs():
            deadline = time.monotonic() + PROGRAM_S
            while time.monotonic() < deadline:
                if pid_file.exists() and pid_file.read_text():
                    break
                time.sleep(0.02)
            server.post(f"{B}/jobs/{job}/cancel")

        threading.Thread(target=cancel_once_the_program_runs).start()
        return splat_brush.run({"sfm_tar": tar}, {}, workdir)

    _stage(monkeypatch, stage)
    seen = _sent(server)
    agent = Agent(server, cache_dir=tmp_path / "agent", in_process=True)
    assert agent.run_once()

    assert not finished.exists() and not _alive(int(pid_file.read_text()))
    assert _verdicts(seen) == []
    assert server.get(f"{B}/jobs/{job}").json()["state"] == "cancelled"
    assert not agent.run_once()


def test_cancelling_removes_the_openmvs_container_and_runs_no_further_step(
    server, tmp_path, monkeypatch
):
    log, pid_file, finished = tmp_path / "docker.log", tmp_path / "pid", tmp_path / "finished"
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    # `docker run` outlives a signal to its client, as a container's first process does.
    _script(
        bin_ / "docker",
        f"open({str(log)!r}, 'a').write(' '.join(sys.argv[1:]) + '\\n')\n"
        "if sys.argv[1] == 'run':\n"
        "    signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
        f"    open({str(pid_file)!r}, 'w').write(str(os.getpid()))\n"
        f"    time.sleep({PROGRAM_S})\n"
        f"    open({str(finished)!r}, 'w').write('x')\n"
        "elif sys.argv[1] == 'rm':\n"
        f"    os.kill(int(open({str(pid_file)!r}).read()), signal.SIGKILL)\n",
    )
    monkeypatch.setenv("PATH", f"{bin_}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setattr(mesh_openmvs.shutil, "which", lambda exe: None)
    monkeypatch.setattr(mesh_openmvs, "tool_path", lambda name: "recce/openmvs:develop")
    tar = _sfm_tar(tmp_path)
    job = _job(server)

    def stage(inputs, params, workdir):
        def cancel_once_the_container_runs():
            deadline = time.monotonic() + 5
            while not pid_file.exists() and time.monotonic() < deadline:
                time.sleep(0.02)
            server.post(f"{B}/jobs/{job}/cancel")

        threading.Thread(target=cancel_once_the_container_runs).start()
        return mesh_openmvs.run({"sfm_tar": tar}, {}, workdir)

    _stage(monkeypatch, stage)
    seen = _sent(server)
    assert Agent(server, cache_dir=tmp_path / "agent", in_process=True).run_once()

    calls = [line.split() for line in log.read_text().splitlines()]
    runs = [c for c in calls if c[0] == "run"]
    assert len(runs) == 1 and not finished.exists()
    name = runs[0][runs[0].index("--name") + 1]
    assert name.startswith("recce-openmvs-")
    assert ["rm", "-f", name] in calls
    assert _verdicts(seen) == []


def test_an_in_process_stage_runs_on_but_its_result_is_discarded(server, tmp_path, monkeypatch):
    job = _job(server)
    ran = []

    def stage(inputs, params, workdir):
        server.post(f"{B}/jobs/{job}/cancel")
        time.sleep(1.5)
        ran.append(True)
        out = workdir / "mesh.ply"
        out.write_bytes(b"a result nobody wants")
        return {"mesh_ply": out}

    _stage(monkeypatch, stage)
    seen = _sent(server)
    assert Agent(server, cache_dir=tmp_path / "agent", in_process=True).run_once()

    sha = scene.sha(b"a result nobody wants")
    assert ran and server.head(f"{B}/blobs/{sha}").status_code == 404
    assert _verdicts(seen) == []
