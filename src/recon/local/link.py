"""What a Studio's home keeps of its own server and node, all under `<home>/local`."""

from __future__ import annotations

import json
import os
import secrets
import time
from pathlib import Path
from typing import IO

FOLDER = "local"
# Below what either system gives outgoing connections, so that a stored port stays free.
PORTS = range(20000, 30000)


def folder(home: Path) -> Path:
    return home / FOLDER


def server_dir(home: Path) -> Path:
    return folder(home) / "server"


def node_dir(home: Path) -> Path:
    return folder(home) / "node"


def agent_config(home: Path) -> Path:
    return folder(home) / "agent.toml"


def address(port: int) -> str:
    return f"https://127.0.0.1:{port}"


def read(home: Path) -> dict:
    """`link.json`: the server's port, the id of the Studio's link to it, the addresses it had
    before; empty where there is none."""
    try:
        said = json.loads((folder(home) / "link.json").read_text())
    except (OSError, ValueError):
        return {}
    return said if isinstance(said, dict) else {}


def write(home: Path, record: dict) -> None:
    target = folder(home) / "link.json"
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = target.with_name(f".link.{secrets.token_hex(4)}.tmp")
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
        json.dump(record, f)
    tmp.replace(target)


def is_local(home: Path, entry: dict) -> bool:
    record = read(home)
    port = record.get("port")
    return bool(port) and (
        entry["id"] == record.get("server_id") or entry["server"] == address(port)
    )


def moved(home: Path, server: str) -> str | None:
    """The link's id, when `server` is an address the local server had before."""
    record = read(home)
    return record.get("server_id") if server in record.get("earlier", []) else None


def hold(path: Path) -> IO[str]:
    """Locked until closed or the process ends, however it ends."""
    import fcntl

    held = os.fdopen(os.open(path, os.O_RDWR | os.O_CREAT, 0o600), "r+")
    fcntl.flock(held, fcntl.LOCK_EX)
    return held


def is_free(path: Path) -> bool:
    import fcntl

    with os.fdopen(os.open(path, os.O_RDWR | os.O_CREAT, 0o600), "r+") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except OSError:
            return False
    return True


def wait_free(path: Path, seconds: float, give_up=lambda: False) -> bool:
    deadline = time.monotonic() + seconds
    while not is_free(path):
        if time.monotonic() >= deadline or give_up():
            return False
        time.sleep(0.1)
    return True
