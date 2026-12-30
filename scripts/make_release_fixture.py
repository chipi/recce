#!/usr/bin/env python
"""Make the files a release leaves on a person's machines, for every later version to open.

    PYTHONPATH=src python scripts/make_release_fixture.py --release 0.2

Run it once, on the release's own code, and commit what it writes:
`tests/fixtures/releases/<release>/fixture.tar.xz`, holding a project with a preview and a finished
pass with its record, the server's database and a node's settings file. The photographs are
rendered here (tests/preview/synthetic_scene.py); none is real. The pass is run by a real server
and a real render agent in this process. A fixture that is in the repository is not made again:
`tests/test_release_fixtures.py` must go on opening it.

It needs what a render node needs for the mesh (Open3D) and no dataset, network or GPU."""

from __future__ import annotations

import argparse
import getpass
import hashlib
import io
import json
import logging
import os
import platform
import shutil
import sqlite3
import sys
import tarfile
import threading
import time
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests" / "preview"))

import synthetic_scene as scene  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image  # noqa: E402

from recon import __version__, decode  # noqa: E402
from recon.agent import settings  # noqa: E402
from recon.agent.runner import Agent  # noqa: E402
from recon.server import ServerConfig  # noqa: E402
from recon.server import create_app as create_server  # noqa: E402
from recon.service import create_app as create_studio  # noqa: E402
from recon.service import phone_copies  # noqa: E402

# Made up, for a server that exists only in this fixture: the database holds their hashes.
STUDIO_TOKEN = "release-fixture-studio"  # noqa: S105
NODE_TOKEN = "release-fixture-node"  # noqa: S105
SERVER = "http://recce.test:9000"
NODE = "fixture-node"
STAGES = ["mesh/tsdf", "mesh/textured", "datasheet/full"]
AZIMUTHS = (25, 33, 41, 49, 57, 65)
# The rendered room at this share of its size, so that the pass's meshes stay small.
SCALE = 0.4
API = "/api/v1"
HOST = platform.node()  # the real one, before `make` puts another in its place
HEADER = {
    "pose_convention": {
        "direction": "camera_to_world",
        "camera_axes": "opengl",
        "world_up": "+y",
        "handedness": "right",
    },
    "frame": {"name": "arkit"},
    "clock": {"epoch": "test"},
    "depth": {"registration": "aligned"},
}


def _png(array) -> bytes:
    buf = io.BytesIO()
    Image.fromarray(array).save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def _photograph(i: int, azimuth: float) -> tuple[dict, str]:
    centre = scene.arc_centre(azimuth)
    jpeg = io.BytesIO()
    Image.fromarray(scene.render(centre)).save(jpeg, format="JPEG", quality=70)
    depth = (scene.render_depth(centre) * SCALE).round().astype("uint16")
    confidence = (depth > 0).astype("uint8") * 2
    files = {
        "image": (f"{i:06d}.jpg", jpeg.getvalue(), "image/jpeg"),
        "depth": ("d.png", _png(depth), "image/png"),
        "confidence": ("c.png", _png(confidence), "image/png"),
    }
    size = {"width": scene.W, "height": scene.H}
    intrinsics = {"fx": scene.FOCAL, "fy": scene.FOCAL, "cx": scene.CX, "cy": scene.CY}
    pose = scene.arkit_record(centre) | {"frame": "arkit", "source": "belief"}
    pose["position"] = {axis: at * SCALE for axis, at in pose["position"].items()}
    meta = {
        "index": i,
        "sensor": "cam0",
        "pose": pose,
        "intrinsics": intrinsics | size,
        "tracking_state": "normal",
    }
    return files, json.dumps(meta)


def _until(what, said: str, timeout_s: float = 600):
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if found := what():
            return found
        time.sleep(0.1)
    raise SystemExit(f"waited {timeout_s:.0f} s for {said}")


def _decoders_gone() -> bool:
    """The Studio's decode workers work in the folder that goes next."""
    decode.shutdown()
    return not any(t.name == "decode-worker" for t in threading.enumerate())


def _ok(response) -> dict:
    if response.status_code >= 300:
        url = response.request.url
        raise SystemExit(f"{url}: {response.status_code} {response.text}")
    return response.json()


def _capture(studio: TestClient) -> str:
    pid = _ok(studio.post(f"{API}/projects", json={"name": "Release fixture"}))["id"]
    _ok(studio.patch(f"{API}/projects/{pid}", json={"workflow": {"id": "iphone"}}))
    run = _ok(studio.post(f"{API}/projects/{pid}/runs", json={"manifest": HEADER}))["run_id"]
    for i, azimuth in enumerate(AZIMUTHS, 1):
        files, meta = _photograph(i, azimuth)
        url = f"{API}/projects/{pid}/runs/{run}/photos"
        _ok(studio.post(url, files=files, data={"meta": meta}))
    _ok(studio.post(f"{API}/projects/{pid}/runs/{run}/end"))
    return pid


def _previewed(studio: TestClient, pid: str) -> bool:
    cameras = _ok(studio.get(f"{API}/projects/{pid}/preview")).get("cameras") or []
    return sum(1 for c in cameras if c.get("registered")) >= len(AZIMUTHS) - 1


def _full_pass(studio: TestClient, agent: Agent, pid: str) -> str:
    link = {"server": SERVER, "token": STUDIO_TOKEN}
    _ok(studio.post(f"{API}/server", json=link))
    job = _ok(studio.post(f"{API}/projects/{pid}/full-pass", json={}))["job_id"]
    url = f"{API}/projects/{pid}/jobs/{job}"

    def over():
        state = _ok(studio.get(url))["state"]
        if state in ("done", "failed"):
            return state
        agent.run_once()
        return None

    if _until(over, "the pass") != "done":
        raise SystemExit(_ok(studio.get(url)))
    return job


def _distance(studio: TestClient, pid: str) -> str:
    """A distance given and a measurement taken: what a person adds to a pass."""
    project = f"{API}/projects/{pid}"
    rec = _ok(studio.get(f"{project}/scale"))["reconstruction"]
    ends = {"reconstruction": rec, "a": [0.2, 0.2, 0.0], "b": [0.6, 0.2, 0.0]}
    said = ends | {"distance": "0.40", "unit": "m"}
    _ok(studio.put(f"{project}/scale-reference", json=said))
    _ok(studio.post(f"{project}/measurements", json=ends))
    return rec


def _database(source: Path, target: Path) -> None:
    """A database as one file, with nothing left in its free pages."""
    target.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(source)) as held, closing(sqlite3.connect(target)) as made:
        held.backup(made)
        made.execute("pragma journal_mode = delete")
        made.execute("vacuum")


def _project_files(project: Path, out: Path) -> None:
    # What the Studio makes again on demand stays out, as it does in an export; so does the
    # preview's matching database, which is its working file.
    skip = ("recce/renditions", "recce/thumbs", ".trash")
    for path in sorted(project.rglob("*")):
        relative = path.relative_to(project).as_posix()
        if not path.is_file() or relative.startswith(skip):
            continue
        if path.name == "database.db" or path.name.endswith(("-wal", "-shm", ".lock")):
            continue
        target = out / relative
        if path.suffix == ".sqlite3":
            _database(path, target)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)


def _nothing_of_this_machine(folder: Path, work: Path) -> None:
    """The repository is public: no path, name or host of the machine that made the files."""
    private = {str(Path.home()), str(work), str(ROOT), getpass.getuser()}
    private |= {HOST, HOST.partition(".")[0]}
    for path in sorted(p for p in folder.rglob("*") if p.is_file()):
        data = path.read_bytes()
        for word in (w for w in private if len(w) > 3):
            if word.encode() in data:
                raise SystemExit(f"{path.relative_to(folder)} names this machine; nothing kept")


def make(release: str, out: Path, work: Path) -> Path:
    platform.node = lambda: NODE  # what a node reports of its host goes into the server's database
    server_root, projects = work / "server", work / "projects"
    server = create_server(ServerConfig(root=server_root, bundles_dir=work / "bundles"))
    coordinator = server.state.coordinator
    coordinator.add_token(hashlib.sha256(STUDIO_TOKEN.encode()).hexdigest(), "studio")
    coordinator.add_token(hashlib.sha256(NODE_TOKEN.encode()).hexdigest(), NODE)

    def client(token: str, base: str = f"{SERVER}/server/v1/") -> TestClient:
        return TestClient(server, base_url=base, headers={"Authorization": f"Bearer {token}"})

    node = settings.Settings(
        server=SERVER, token=NODE_TOKEN, name=NODE, stages=STAGES, node_id="0123456789abcdef"
    )
    agent = Agent(
        client(NODE_TOKEN, SERVER),
        cache_dir=work / "cache",
        name=node.name,
        allowed=node.stages,
        node_id=node.node_id,
    )
    agent.register()
    studio_app = create_studio(
        projects_dir=projects,
        home=work / "home",
        launch_token="release-fixture-launch",  # noqa: S106
        server_client_factory=lambda _server, _token: client(STUDIO_TOKEN),
        poll_interval_s=0.05,
        source_roots=[],
        import_from=[],
    )
    auth = {"Authorization": "Bearer release-fixture-launch"}
    with TestClient(studio_app, headers=auth) as studio:
        pid = _capture(studio)
        _until(lambda: _previewed(studio, pid), "the preview")
        job = _full_pass(studio, agent, pid)
        rec = _distance(studio, pid)
        # The light copies are made beside the pass, in the work folder.
        for copy in list(phone_copies._making.values()):
            copy.done.wait()

    made = work / "fixture"
    (project,) = [p for p in projects.iterdir() if (p / "recce").is_dir()]
    _project_files(project, made / "projects" / project.name)
    _database(server_root / "server.sqlite", made / "server" / "server.sqlite")
    settings.save(node, made / "node" / "agent.toml")
    about = {
        "release": release,
        "recce": __version__,
        "project": pid,
        "pass": rec,
        "job": job,
        "photographs": len(AZIMUTHS),
    }
    (made / "release.json").write_text(json.dumps(about, indent=2) + "\n")
    _nothing_of_this_machine(made, work)

    target = out / release / "fixture.tar.xz"
    target.parent.mkdir(parents=True, exist_ok=True)

    def anonymous(info: tarfile.TarInfo) -> tarfile.TarInfo:
        info.uid = info.gid = 0
        info.uname = info.gname = ""
        return info

    with tarfile.open(target, "w:xz") as tar:
        for path in sorted(p for p in made.rglob("*") if p.is_file()):
            tar.add(path, path.relative_to(made).as_posix(), filter=anonymous)
    return target


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.partition("\n")[0])
    parser.add_argument("--release", required=True, help="the release, such as 0.3")
    parser.add_argument("--out", type=Path, default=ROOT / "tests" / "fixtures" / "releases")
    parser.add_argument("--replace", action="store_true", help="only before the release is out")
    args = parser.parse_args()
    if (args.out / args.release / "fixture.tar.xz").exists() and not args.replace:
        raise SystemExit(f"{args.release} has its fixture; a released one is never made again")
    # Inside the checkout, not in the system's temporary folder.
    work = ROOT / ".pytest-tmp" / f"release-{args.release}"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    logging.basicConfig(level=logging.WARNING)
    try:
        target = make(args.release, args.out, work)
    finally:
        _until(_decoders_gone, "the Studio's decoders to end")
        shutil.rmtree(work, ignore_errors=True)
    print(f"{target.relative_to(ROOT)}: {target.stat().st_size / 1000:.0f} KB", flush=True)
    # Open3D's count of memory still held, at exit, would end a successful run with status 1.
    os._exit(0)


if __name__ == "__main__":
    main()
