"""The Studio's link to its Recce server: the saved connection, and the render nodes through it.

The Studio keeps one server (address and token) in `.studio/server.json` under the projects
folder, readable by its owner only, so a full pass needs no token typed and the Nodes page can show
and steer the server's render nodes (RFC-0020). Nothing here reaches a node: pausing, resuming and
unpairing go to the server, and a node learns of them the next time it asks for work.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import httpx


class NoServerError(Exception):
    """No Recce server is saved yet."""


def path(root: Path) -> Path:
    return root / ".studio" / "server.json"


def load(root: Path) -> dict | None:
    p = path(root)
    if not p.is_file():
        return None
    try:
        data = json.loads(p.read_text())
    except (OSError, json.JSONDecodeError):
        return None
    return data if data.get("server") and data.get("token") else None


def save(root: Path, server: str, token: str) -> None:
    p = path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({"server": server.rstrip("/"), "token": token}, f)


def forget(root: Path) -> None:
    path(root).unlink(missing_ok=True)


def loopback(server: str) -> str:
    """The same server on this machine's loopback: pairing codes start only from there."""
    parts = urlsplit(server)
    host = f"127.0.0.1:{parts.port}" if parts.port else "127.0.0.1"
    return urlunsplit((parts.scheme or "http", host, "", "", ""))


def pair_code(server: str, timeout: float = 5.0) -> dict:
    """A pairing code for a new node, when the server runs on this machine; else an error that
    says to run `recon server pair-code` on the server's machine."""
    try:
        r = httpx.post(loopback(server) + "/server/v1/pairing/start", timeout=timeout)
    except httpx.HTTPError as exc:
        raise NoServerError(
            "The Recce server is not on this machine: run `recon server pair-code` where it runs."
        ) from exc
    if r.status_code != 200:
        raise NoServerError(f"The server refused a pairing code: HTTP {r.status_code}")
    return r.json()
