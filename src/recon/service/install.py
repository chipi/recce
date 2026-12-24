"""The Studio ships its own build to render nodes (owner, 2026-12-24): no node installs from the
repository, so every node runs what its Studio runs, checked by hash.

`make dist` writes `dist/agent/`: the Recce wheel; per platform a standalone Python, a tar of every
wheel Recce needs, their hashes and a `platform-<p>.env` naming them; `agent.sh`
(scripts/install-agent.sh) and `manifest.json` (build id and every file's sha256).
The Studio serves them without its token: they are the open-source build, and the pairing code is
what admits a node. `agent.sh` is served with the Studio's address and, over HTTPS, its certificate
key's pin filled in, so every later download is checked against the same key.
"""

from __future__ import annotations

import json
import os
import shlex
from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, PlainTextResponse

from .tls import TlsIdentity


def default_dist() -> Path:
    env = os.environ.get("RECCE_AGENT_DIST")
    if env:
        return Path(env).expanduser()
    return Path(__file__).resolve().parents[3] / "dist" / "agent"


def manifest(dist: Path) -> dict | None:
    try:
        return json.loads((dist / "manifest.json").read_text())
    except (OSError, ValueError):
        return None


def server_build(server: str, timeout: float = 3.0) -> str | None:
    """The agent build a Recce server serves, if any: a node that reaches the server but not the
    Studio installs from there."""
    try:
        r = httpx.get(server.rstrip("/") + "/install/agent/manifest.json", timeout=timeout)
        return r.json().get("build") if r.status_code == 200 else None
    except (httpx.HTTPError, ValueError):
        return None


def curl_pin(tls: TlsIdentity | None) -> str:
    """curl's --pinnedpubkey form of the Studio's pin ("sha256/<b64>" becomes "sha256//<b64>")."""
    return "sha256//" + tls.pin.split("/", 1)[1] if tls else ""


def install_line(studio: str, pin: str, server: str, code: str, name: str = "") -> str:
    curl = "curl -fsSL" + (f" --insecure --pinnedpubkey {pin}" if pin else "")
    tail = f" --name {shlex.quote(name)}" if name else ""
    return f"{curl} {studio}/install/agent.sh | sh -s -- {server} {code}{tail}"


def add_routes(app: FastAPI, dist: Path, tls: TlsIdentity | None) -> None:
    @app.get("/install/agent.sh", response_class=PlainTextResponse)
    def agent_script(request: Request) -> str:
        script = dist / "agent.sh"
        if manifest(dist) is None or not script.is_file():
            raise HTTPException(404, "this Studio has no agent build: run `make dist` beside it")
        studio = str(request.base_url).rstrip("/")
        pin = curl_pin(tls) if request.url.scheme == "https" else ""
        return script.read_text().replace("__STUDIO__", studio).replace("__PIN__", pin)

    @app.get("/install/agent/{name}")
    def agent_file(name: str) -> FileResponse:
        m = manifest(dist)
        if m is None or (name != "manifest.json" and name not in (m.get("files") or {})):
            raise HTTPException(404, "no such file in this Studio's agent build")
        return FileResponse(dist / name)
