"""`recon server status`: what the installed server is and holds, read without changing it."""

from __future__ import annotations

import shutil
import sqlite3
import time
from contextlib import closing
from pathlib import Path

from . import service
from .coordinator import STUDIO_LOGIN, Coordinator
from .upgrade import db_schema


def _counts(db: Path, now: float) -> dict:
    out = {"owner_logins": 0, "members": 0, "nodes": 0, "nodes_live": 0, "running": 0, "queued": 0}
    with closing(sqlite3.connect(f"{db.resolve().as_uri()}?mode=ro", uri=True)) as con:

        def one(sql: str, *args: object) -> int:
            try:
                return con.execute(sql, args).fetchone()[0]
            except sqlite3.OperationalError:
                return 0  # a table or column an older database does not have yet

        out["owner_logins"] = one(
            f"SELECT COUNT(*) FROM tokens t WHERE t.member_id='owner' AND {STUDIO_LOGIN}"  # noqa: S608
        )
        out["members"] = one("SELECT COUNT(*) FROM members WHERE removed_at IS NULL")
        out["nodes"] = one("SELECT COUNT(*) FROM tokens WHERE role='node'")
        out["nodes_live"] = one(
            "SELECT COUNT(DISTINCT t.token_sha256) FROM tokens t JOIN agents a"
            " ON a.token_sha256 = t.token_sha256"
            " WHERE t.role='node' AND COALESCE(a.last_seen, a.registered_at) >= ?",
            now - Coordinator.LIVE_S,
        )
        out["running"] = one("SELECT COUNT(*) FROM jobs WHERE state='running'")
        out["queued"] = one("SELECT COUNT(*) FROM jobs WHERE state='queued'")
    return out


def report(root: Path, installed: service.Installed | None, now: float | None = None) -> str:
    lines = [f"service: {service.service_state()}"]
    if installed:
        here = service.Installed(installed.host, installed.port, str(root))
        lines.append(f"address: {', '.join(service.addresses(here))}")
    pin = service.pin_of(root)
    lines.append(f"TLS: on, certificate pin {pin}" if pin else "TLS: off (plain HTTP)")
    lines.append(f"data folder: {root}")
    db = root / "server.sqlite"
    schema = db_schema(db)
    if schema is None:
        lines.append("no database yet: the server has not run here")
        return "\n".join(lines)
    c = _counts(db, time.time() if now is None else now)
    blobs = service.folder_bytes(root / "blobs")
    lines += [
        f"schema: {schema}",
        f"members: {c['members']}",
        f"owner's Studio logins: {c['owner_logins']}",
        f"render nodes: {c['nodes']} paired, {c['nodes_live']} live",
        f"jobs: {c['running']} running, {c['queued']} queued",
        f"blobs: {blobs / 1e9:.2f} GB; free on this disk: {shutil.disk_usage(root).free / 1e9:.1f}"
        " GB",
    ]
    return "\n".join(lines)
