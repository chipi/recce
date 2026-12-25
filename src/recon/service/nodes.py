"""The Studio's link to its Recce server: the saved connection, and the render nodes through it.

The Studio keeps one server (address, token and, over TLS, its certificate pin) in `server.json`
in its home, readable by its owner only, so a full pass needs no token typed and the Nodes page
can show and steer the server's render nodes (RFC-0020). Nothing here reaches a node: pausing,
resuming and
unpairing go to the server, and a node learns of them the next time it asks for work.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import httpx

from recon.tlspin import same_server, server_client


class NoServerError(Exception):
    """No Recce server is saved yet."""


def path(home: Path) -> Path:
    return home / "server.json"


def load(home: Path) -> dict | None:
    p = path(home)
    if not p.is_file():
        return None
    try:
        data = json.loads(p.read_text())
    except (OSError, json.JSONDecodeError):
        return None
    return data if data.get("server") and data.get("token") else None


def save(home: Path, server: str, token: str, pin: str = "") -> None:
    p = path(home)
    p.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        link = {"server": server.rstrip("/"), "token": token}
        json.dump(link | ({"pin": pin} if pin else {}), f)


def forget(home: Path) -> None:
    path(home).unlink(missing_ok=True)


def linked(home: Path, server: str) -> tuple[str, str]:
    """The address and pin to reach `server` by: the saved link's when it is that server."""
    saved = load(home)
    if saved and saved.get("pin") and same_server(server, saved["server"]):
        return saved["server"], saved["pin"]
    return server, ""


def loopback(server: str) -> str:
    """The same server on this machine's loopback: pairing codes start only from there."""
    parts = urlsplit(server)
    host = f"127.0.0.1:{parts.port}" if parts.port else "127.0.0.1"
    return urlunsplit((parts.scheme or "http", host, "", "", ""))


def pair_code(server: str, pin: str = "", timeout: float = 5.0) -> dict:
    """A pairing code for a new node, when the server runs on this machine; else an error that
    says to run `recon server pair-code` on the server's machine."""
    try:
        with server_client(server, pin, timeout=timeout) as client:
            r = client.post(loopback(server) + "/server/v1/pairing/start")
    except httpx.HTTPError as exc:
        raise NoServerError(
            "The Recce server is not on this machine: run `recon server pair-code` where it runs."
        ) from exc
    if r.status_code != 200:
        raise NoServerError(f"The server refused a pairing code: HTTP {r.status_code}")
    return r.json()
