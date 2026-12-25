"""A server build that is not one: its Python is a shell script that writes down what it was
asked, so an install or an update runs whole without installing anything."""

import hashlib
import io
import json
import tarfile
import threading
from contextlib import contextmanager
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "install-server.sh"
PLATFORMS = ("linux-x86_64", "linux-aarch64", "macos-arm64")
FAKE_PYTHON = """#!/bin/sh
echo "$*" >> "$HOME/asked"
case "$*" in *"server check"*) [ ! -e "$HOME/refuse" ] || exit 1 ;; esac
"""


def _tar(path: Path, name: str, data: bytes, mode: str) -> None:
    with tarfile.open(path, mode) as tar:
        info = tarfile.TarInfo(name)
        info.size, info.mode = len(data), 0o755
        tar.addfile(info, io.BytesIO(data))


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fake_build(dist: Path, build: str, schema: int) -> Path:
    dist.mkdir(parents=True, exist_ok=True)
    wheel = dist / "recon-0.0.0-py3-none-any.whl"
    wheel.write_bytes(build.encode())
    for platform in PLATFORMS:
        python = dist / f"python-{platform}.tar.gz"
        _tar(python, "python/bin/python3", FAKE_PYTHON.encode(), "w:gz")
        wheels = dist / f"wheels-{platform}.tar"
        _tar(wheels, "dep.whl", b"dep", "w")
        req = dist / f"requirements-{platform}.txt"
        req.write_text("dep.whl\n")
        listed = {"PYTHON": python, "WHEELS": wheels, "REQUIREMENTS": req}
        (dist / f"platform-{platform}.env").write_text(
            "".join(f"{k}={p.name}\n{k}_SHA256={sha256(p)}\n" for k, p in listed.items())
        )
    (dist / "server.sh").write_bytes(SCRIPT.read_bytes())
    files = {
        p.name: sha256(p) for p in dist.iterdir() if p.name not in ("manifest.json", "server.sh")
    }
    manifest = {"build": build, "schema": schema, "wheel": wheel.name,
                "wheel_sha256": sha256(wheel), "files": files}  # fmt: skip
    (dist / "manifest.json").write_text(json.dumps(manifest, indent=1))
    return dist


class _Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *args) -> None:
        pass

    def translate_path(self, path: str) -> str:
        return super().translate_path(path.removeprefix("/install/server"))


@contextmanager
def serve_folder(folder: Path):
    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(_Quiet, directory=str(folder)))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()
