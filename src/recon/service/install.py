"""The Studio ships its own build to render nodes (owner, 2026-12-24): no node installs from the
repository, so every node runs what its Studio runs, checked by hash.

`make dist` writes `dist/agent/`: the Recce wheel; per platform a standalone Python, a tar of every
wheel Recce needs, their hashes and a `platform-<p>.env` naming them; `agent.sh`
(scripts/install-agent.sh) and `manifest.json` (build id and every file's sha256).
`dist/server/` is the same for a Recce server on a machine of its own, with `server.sh`
(scripts/install-server.sh) and only what a server imports; it is served under `/install/server/`.
The Studio serves them without its token: they are the open-source build, and the pairing code is
what admits a node. `agent.sh` is served with the Studio's address and, over HTTPS, its certificate
key's pin filled in, so every later download is checked against the same key.
"""

from __future__ import annotations

import json
import os
import re
import shlex
from collections.abc import Callable, Iterable
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, PlainTextResponse

from recon.tlspin import server_client

from . import auth
from .tls import TlsIdentity


def default_dist() -> Path:
    env = os.environ.get("RECCE_AGENT_DIST")
    if env:
        return Path(env).expanduser()
    return Path(__file__).resolve().parents[3] / "dist" / "agent"


def server_dist(agent_dist: Path) -> Path:
    env = os.environ.get("RECCE_SERVER_DIST")
    return Path(env).expanduser() if env else agent_dist.parent / "server"


def manifest(dist: Path) -> dict | None:
    try:
        return json.loads((dist / "manifest.json").read_text())
    except (OSError, ValueError):
        return None


def server_build(server: str, pin: str = "", timeout: float = 3.0) -> str | None:
    """The agent build a Recce server serves, if any: a node that reaches the server but not the
    Studio installs from there."""
    try:
        with server_client(server, pin, timeout=timeout) as client:
            r = client.get(server.rstrip("/") + "/install/agent/manifest.json")
        return r.json().get("build") if r.status_code == 200 else None
    except (httpx.HTTPError, ValueError):
        return None


def curl_form(pin: str) -> str:
    """curl's --pinnedpubkey form of a pin ("sha256/<b64>" becomes "sha256//<b64>")."""
    return "sha256//" + pin.split("/", 1)[1] if pin else ""


def curl_pin(tls: TlsIdentity | None) -> str:
    return curl_form(tls.pin) if tls else ""


def install_line(
    studio: str, pin: str, server: str, code: str, name: str = "", server_pin: str = ""
) -> str:
    """`pin` checks the download (curl's form); `server_pin` is what the node pairs with."""
    curl = "curl -fsSL" + (f" --insecure --pinnedpubkey {pin}" if pin else "")
    tail = f" --name {shlex.quote(name)}" if name else ""
    tail += f" --pin {shlex.quote(server_pin)}" if server_pin else ""
    script = shlex.quote(f"{studio}/install/agent.sh")
    return f"{curl} {script} | sh -s -- {shlex.quote(server)} {code}{tail}"


def server_install_line(studio: str, pin: str, host: str = "", port: int = 8711) -> str:
    """The line that installs a Recce server from `studio`; `pin` checks the download (curl's
    form). Without `host` the server listens on its own machine only."""
    curl = "curl -fsSL" + (f" --insecure --pinnedpubkey {pin}" if pin else "")
    args = f" --host {shlex.quote(host)}" if host else ""
    args += f" --port {int(port)}" if port != 8711 else ""
    script = shlex.quote(f"{studio}/install/server.sh")
    return f"{curl} {script} | sh" + (f" -s --{args}" if args else "")


# What an address may hold before it is written into a shell script.
_HOST = re.compile(r"[A-Za-z0-9._-]+|[0-9A-Fa-f:.]+")


def is_host(address: str) -> bool:
    return bool(_HOST.fullmatch(address)) and not address.startswith("-")


def own_address(request: Request, known: Callable[[], Iterable[str]] | None) -> str:
    """The address the script names: built from a host this server knows itself by, never
    copied from the request's Host header. 421 for any other. Without `known` (a Recce server,
    which has no list of its names) the host is held to the characters of an address."""
    refused = HTTPException(421, "this server does not know itself by that host name")
    try:
        said = urlsplit("//" + request.headers.get("host", ""))
        host, port = said.hostname or "", said.port
    except ValueError:
        raise refused from None
    if known is not None:
        host = next((name for name in known() if name.lower() == host), "")
    if not _HOST.fullmatch(host):
        raise refused
    host = f"[{host}]" if ":" in host else host
    return f"{request.url.scheme}://{host}" + (f":{port}" if port else "")


def add_routes(
    app: FastAPI,
    dist: Path,
    tls: TlsIdentity | None,
    hosts: Callable[[], Iterable[str]] | None = None,
) -> None:
    _package_routes(app, "agent", dist, tls, hosts)
    # A Studio (it has `hosts`) refuses a route its policy does not declare.
    if hosts is None or ("GET", "/install/server.sh") in auth.ROUTES:
        _package_routes(app, "server", server_dist(dist), tls, hosts)


def _package_routes(
    app: FastAPI,
    kind: str,
    dist: Path,
    tls: TlsIdentity | None,
    hosts: Callable[[], Iterable[str]] | None,
) -> None:
    @app.get(f"/install/{kind}.sh", response_class=PlainTextResponse, name=f"{kind}_script")
    def install_script(request: Request) -> str:
        script = dist / f"{kind}.sh"
        if manifest(dist) is None or not script.is_file():
            raise HTTPException(404, f"this Studio has no {kind} build: run `make dist` beside it")
        studio = own_address(request, hosts)
        pin = curl_pin(tls) if request.url.scheme == "https" else ""
        return script.read_text().replace("__STUDIO__", studio).replace("__PIN__", pin)

    @app.get(f"/install/{kind}/{{name}}", name=f"{kind}_file")
    def build_file(name: str) -> FileResponse:
        m = manifest(dist)
        if m is None or (name != "manifest.json" and name not in (m.get("files") or {})):
            raise HTTPException(404, f"no such file in this Studio's {kind} build")
        return FileResponse(dist / name)
