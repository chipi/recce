"""RFC-0022 on the render agent and in the stages: what a server or a file may make a node do."""

from __future__ import annotations

import hashlib
import io
import json
import os
import subprocess
import tarfile
from pathlib import Path

import httpx
import numpy as np
import pytest
import scene
from PIL import Image

from recon.agent import Agent
from recon.stages import STAGES, mesh_openmvs, sfm_colmap

B = "/server/v1"
TSDF = STAGES["mesh/tsdf"]


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class FakeServer:
    """A server that hands out one task exactly as written, and records what comes back."""

    def __init__(self, inputs: dict, params: dict | None = None, extra: dict | None = None):
        self.blobs: dict[str, bytes] = {}
        self.said: list[tuple[str, dict]] = []
        self.asked: list[str] = []
        self.task = {
            "task_id": "tsk-1",
            "stage": "mesh/tsdf",
            "version": TSDF.version,
            "inputs": inputs,
            "params": params or {},
            "lease_s": 60,
            **(extra or {}),
        }

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.asked.append(f"{request.method} {path}")
        if path == f"{B}/tasks/lease":
            task, self.task = self.task, None
            return httpx.Response(200, json=task) if task else httpx.Response(204)
        if path.startswith(f"{B}/blobs/"):
            sha = path.rsplit("/", 1)[1]
            if request.method == "PUT":
                self.blobs[sha] = request.read()
                return httpx.Response(201)
            found = self.blobs.get(sha)
            return httpx.Response(404) if found is None else httpx.Response(200, content=found)
        if path.endswith(("/complete", "/fail")):
            self.said.append((path.rsplit("/", 1)[1], json.loads(request.read())))
        return httpx.Response(200, json={"ok": True, "lease_s": 60})


def _agent(server: FakeServer, tmp_path: Path, **kw) -> Agent:
    client = httpx.Client(transport=httpx.MockTransport(server), base_url="http://server")
    agent = Agent(client, cache_dir=tmp_path / "agent", in_process=True, **kw)
    agent.agent_id = "agt-1"
    return agent


def _ran(monkeypatch, outputs=("mesh_ply", "mesh_glb"), fn=None):
    seen: list[dict] = []

    def stage(inputs, params, workdir):
        seen.append(inputs)
        for name in outputs:
            (workdir / name).write_bytes(name.encode())
        return {name: workdir / name for name in outputs}

    monkeypatch.setitem(STAGES, "mesh/tsdf", type(TSDF)(**{**vars(TSDF), "fn": fn or stage}))
    return seen


def _refused(server: FakeServer) -> str:
    ((verb, body),) = server.said
    assert verb == "fail" and body["retryable"] is False, server.said
    return body["error"]


def test_an_input_hash_that_is_not_a_hash_never_names_a_file(tmp_path, monkeypatch):
    seen = _ran(monkeypatch)
    server = FakeServer({"preview": "../../../escaped"})
    assert _agent(server, tmp_path).run_once()
    assert "not a sha256" in _refused(server) and not seen
    assert not any("escaped" in a for a in server.asked)


@pytest.mark.parametrize("key", ["depth/../../x", "/etc/passwd", "image//a", "depth/.a", ".."])
def test_a_task_with_a_bad_input_key_is_failed_for_good(tmp_path, monkeypatch, key):
    seen = _ran(monkeypatch)
    server = FakeServer({key: _sha(b"d")})
    server.blobs[_sha(b"d")] = b"d"
    assert _agent(server, tmp_path).run_once()
    assert key in _refused(server) and not seen


def test_an_output_outside_the_task_folder_is_not_uploaded(tmp_path, monkeypatch):
    secret = tmp_path / "secret"
    secret.write_bytes(b"the owner's")

    def stage(inputs, params, workdir):
        (workdir / "mesh_ply").symlink_to(secret)
        return {"mesh_ply": workdir / "mesh_ply"}

    _ran(monkeypatch, fn=stage)
    server = FakeServer({})
    assert _agent(server, tmp_path).run_once()
    assert "outside the task folder" in _refused(server) and not server.blobs


@pytest.mark.parametrize("params", [{"voxel_length": 1e-6}, {"surprise": 1}])
def test_the_agent_checks_parameters_before_running(tmp_path, monkeypatch, params):
    seen = _ran(monkeypatch)
    server = FakeServer({}, params)
    assert _agent(server, tmp_path).run_once()
    assert next(iter(params)) in _refused(server) and not seen


@pytest.mark.parametrize("sized", [False, True])
def test_outputs_are_sent_in_the_form_the_server_reads(tmp_path, monkeypatch, sized):
    """An older server reads `{name: sha256}` only; it does not ask for sizes."""
    _ran(monkeypatch)
    server = FakeServer({}, extra={"sized_outputs": True} if sized else None)
    assert _agent(server, tmp_path).run_once()
    ((_, body),) = server.said
    ply = _sha(b"mesh_ply")
    assert body["outputs"]["mesh_ply"] == ({"sha256": ply, "bytes": 8} if sized else ply)


def test_the_cache_drops_the_least_recently_used_and_never_a_held_blob(tmp_path, monkeypatch):
    held = {name: bytes([i]) * 400 for i, name in enumerate(("preview", "poses", "intrinsics"))}
    server = FakeServer({n: _sha(d) for n, d in held.items()})
    server.blobs = {_sha(d): d for d in held.values()}
    agent = _agent(server, tmp_path, cache_max_gb=1500 / 1e9)
    for i, name in enumerate(("oldest", "older")):
        path = agent.cache / _sha(name.encode())
        path.write_bytes(b"c" * 400)
        os.utime(path, (1000 + i, 1000 + i))
    present = []

    def stage(inputs, params, workdir):
        present.extend(p.is_file() for p in inputs.values())
        for name in ("mesh_ply", "mesh_glb"):
            (workdir / name).write_bytes(name.encode())
        return {name: workdir / name for name in ("mesh_ply", "mesh_glb")}

    _ran(monkeypatch, fn=stage)
    assert agent.run_once()
    assert present == [True, True, True]
    left = {p.name for p in agent.cache.iterdir()}
    assert left == {_sha(d) for d in held.values()}


def test_folders_a_killed_agent_left_are_removed_at_start(tmp_path):
    root = tmp_path / "agent"
    old, mine, other = root / "recce-task-999999-abc", root / "blobs", root / "keep-me"
    stale, unowned = root / "recce-task-abc123", root / "recce-task-def456"
    for folder in (old, mine, other, stale, unowned):
        folder.mkdir(parents=True)
    os.utime(stale, (1000, 1000))
    (old / "half.ply").write_bytes(b"x")
    part = mine / f"{_sha(b'p')}.part-999999-2"
    part.write_bytes(b"x")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "file").write_bytes(b"x")
    (root / "recce-task-link").symlink_to(elsewhere)
    running = root / f"recce-task-{os.getpid()}-live"
    running.mkdir()
    agent = _agent(FakeServer({}), tmp_path)
    # Building an agent touches nothing; the long-running one cleans up when it starts.
    assert old.is_dir() and part.is_file()
    agent.loop(max_idle_s=0)
    assert not old.exists() and not stale.exists() and not part.exists()
    assert unowned.is_dir() and running.is_dir()
    assert other.is_dir() and (elsewhere / "file").is_file()


def test_the_cache_cap_is_a_setting(tmp_path):
    from recon.agent import settings

    assert settings.Settings().cache_max_gb == 20
    path = tmp_path / "agent.toml"
    settings.save(settings.Settings(server="http://x", cache_max_gb=5), path)
    assert settings.load(path).cache_max_gb == 5


# The stages


def test_the_openmvs_container_has_no_network_and_cannot_write_its_inputs(tmp_path, monkeypatch):
    monkeypatch.setattr(mesh_openmvs.shutil, "which", lambda exe: None)
    monkeypatch.setattr(mesh_openmvs, "tool_path", lambda name: "recce/openmvs:develop")
    prefix, _ = mesh_openmvs._runner(tmp_path)
    flags = " ".join(prefix)
    assert "--network none" in flags and "--cap-drop ALL" in flags
    assert "--security-opt no-new-privileges" in flags
    mounts = [prefix[i + 1] for i, a in enumerate(prefix) if a == "-v"]
    assert mounts == [
        f"{tmp_path}:/w:ro",
        f"{tmp_path / 'sparse_txt'}:/w/sparse:ro",
        f"{tmp_path / 'mvs'}:/w/mvs",
    ]


@pytest.mark.parametrize("stage", ["mesh/tsdf", "mesh/textured"])
def test_a_stage_refuses_an_image_with_too_many_pixels(tmp_path, monkeypatch, stage):
    from recon import limits

    monkeypatch.setattr(limits, "IMAGE_PIXELS", 100)
    monkeypatch.setattr(limits, "DEPTH_PIXELS", 100)
    files = {"poses": {"000000.jpg": scene.pose(0)}, "intrinsics": {"000000.jpg": scene.INTRINSICS}}
    inputs = {}
    for name, doc in files.items():
        inputs[name] = tmp_path / name
        inputs[name].write_text(json.dumps(doc))
    huge = io.BytesIO()
    Image.fromarray(np.zeros((48, 64), dtype=np.uint16)).save(huge, "PNG")
    for name in ("depth/000000.jpg", "image/000000.jpg", "mesh_ply"):
        path = tmp_path / name.replace("/", "-")
        path.write_bytes(huge.getvalue())
        inputs[name] = path
    if stage == "mesh/textured":
        del inputs["depth/000000.jpg"]
    (tmp_path / "out").mkdir()
    with pytest.raises(limits.LimitError):
        STAGES[stage].fn(inputs, {}, tmp_path / "out")


@pytest.mark.parametrize("cap", [{"MAX_TAR_BYTES": 10}, {"MAX_TAR_MEMBERS": 2}])
def test_a_model_tar_over_the_caps_is_not_unpacked(tmp_path, monkeypatch, cap):
    from recon import limits

    und = tmp_path / "undistorted"
    und.mkdir()
    for i in range(5):
        (und / f"{i}.jpg").write_bytes(b"x" * 100)
    tar = tmp_path / "sfm.tar"
    with tarfile.open(tar, "w") as t:
        t.add(und, arcname="undistorted")
    for name, value in cap.items():
        monkeypatch.setattr(sfm_colmap, name, value)
    into = tmp_path / "into"
    into.mkdir()
    with pytest.raises(limits.LimitError):
        sfm_colmap.unpack(tar, into)
    assert not list(into.iterdir())


def test_a_camera_model_from_the_preview_is_one_colmap_has(tmp_path):
    preview = tmp_path / "preview"
    preview.write_text(json.dumps({"working": {"camera_model": "; rm -rf"}}))
    images = {}
    for i in range(3):
        images[f"image/{i:06d}.jpg"] = tmp_path / f"{i}.jpg"
        Image.new("RGB", (32, 24)).save(images[f"image/{i:06d}.jpg"])
    with pytest.raises(ValueError, match="camera_model"):
        STAGES["sfm/colmap"].fn({"preview": preview, **images}, {}, tmp_path)


def test_the_installer_passes_its_options_through_unsplit(tmp_path):
    script = Path(__file__).resolve().parents[2] / "scripts" / "install-agent.sh"
    (line,) = [x for x in script.read_text().splitlines() if "recon.cli agent pair" in x]
    fake = tmp_path / "python" / "bin" / "python3"
    fake.parent.mkdir(parents=True)
    fake.write_text('#!/bin/sh\nfor a in "$@"; do printf "[%s]\\n" "$a"; done\n')
    fake.chmod(0o755)
    (tmp_path / "a-match").write_text("")
    done = subprocess.run(  # noqa: S603
        ["/bin/sh", "-c", line, "sh", "--name", "my node", "a-*"],
        env={"DIR": str(tmp_path), "SERVER": "http://s", "CODE": "1"},
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=True,
    )
    assert done.stdout.splitlines()[-3:] == ["[--name]", "[my node]", "[a-*]"]
