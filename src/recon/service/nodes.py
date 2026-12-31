"""The default server's link (recon.service.servers), and a pairing code for a new node.

Nothing here reaches a node: pausing, resuming and unpairing go to the server, and a node learns
of them the next time it asks for work (RFC-0020).
"""

from __future__ import annotations

from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import httpx

from recon.service import servers
from recon.tlspin import server_client


class NoServerError(Exception):
    """There is no server to ask, or it cannot give what was asked."""


def load(home: Path) -> dict | None:
    """The default server's link."""
    return servers.default(home)


def save(home: Path, server: str, token: str, pin: str = "") -> None:
    """Link a server and make it the default."""
    servers.add(home, server.rstrip("/"), token, pin, make_default=True)


def forget(home: Path) -> None:
    if entry := servers.default(home):
        servers.remove(home, entry["id"])


def linked(home: Path, server: str) -> tuple[str, str]:
    """The address and pin to reach `server` by: the saved link's when it is that server."""
    if entry := servers.find(home, server):
        return entry["server"], entry["pin"]
    return server, ""


def loopback(server: str) -> str:
    """The same server on this machine's loopback: pairing codes start only from there."""
    parts = urlsplit(server)
    host = f"127.0.0.1:{parts.port}" if parts.port else "127.0.0.1"
    return urlunsplit((parts.scheme or "http", host, "", "", ""))


def _owner(folder: Path | None) -> dict[str, str]:
    """The secret of a server on this machine, run by this user: what shows that the request is
    theirs and not another local user's. Empty where its data folder cannot be read. `folder` is
    that server's data folder; None for the installed server's."""
    # Here, not at the top: the server is not otherwise part of the Studio.
    from recon.server.access import OWNER_HEADER, OWNER_KEY
    from recon.server.service import data_dir

    try:
        return {OWNER_HEADER: (data_dir(folder) / OWNER_KEY).read_text().strip()}
    except (OSError, ValueError):
        return {}


def pair_code(
    server: str,
    pin: str = "",
    timeout: float = 5.0,
    folder: Path | None = None,
    role: str = "node",
) -> dict:
    """A pairing code for a new node (or, by `role`, a Studio), when the server runs on this
    machine; else an error that says to run `recon server pair-code` on the server's machine."""
    try:
        with server_client(server, pin, timeout=timeout) as client:
            url = loopback(server) + "/server/v1/pairing/start"
            r = client.post(url, headers=_owner(folder), json={"role": role})
    except httpx.HTTPError as exc:
        raise NoServerError(
            "The Recce server is not on this machine: run `recon server pair-code` where it runs."
        ) from exc
    if r.status_code == 403:
        raise NoServerError(
            "This Studio cannot read that server's data folder: run `recon server pair-code` as"
            " the user the server runs as."
        )
    if r.status_code != 200:
        raise NoServerError(f"The server refused a pairing code: HTTP {r.status_code}")
    return r.json()
