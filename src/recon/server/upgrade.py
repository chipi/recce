"""A server's database across builds: copied before a newer build changes its tables, and never
opened by an older one."""

from __future__ import annotations

import os
import shutil
import sqlite3
import time
from contextlib import closing
from pathlib import Path

from .coordinator import SCHEMA_VERSION, SchemaError


def db_schema(db: Path) -> int | None:
    """The database's schema; 1 for one from before the number existed, None for no database."""
    if not db.is_file():
        return None
    with closing(sqlite3.connect(db)) as con:
        tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not tables:
            return None
        if "meta" not in tables:
            return 1
        row = con.execute("SELECT value FROM meta WHERE key='schema'").fetchone()
    return int(row[0]) if row else 1


def backups(root: Path) -> list[Path]:
    return sorted(root.glob("server.sqlite.before-schema*"))


def how_to_restore(root: Path) -> str:
    found = backups(root)
    if not found:
        return f"there is no backup in {root}: run a build that knows the database's schema"
    return (
        "to go back to an older build, stop the server, restore the copy made before the upgrade"
        f" (`cp {found[-1]} {root / 'server.sqlite'}`, and remove server.sqlite-wal and"
        " server.sqlite-shm if they are there), then install the older build. What was done since"
        " that copy is not in it."
    )


def refuse_older_build(root: Path, schema: int) -> None:
    """SchemaError when a build of `schema` is too old for the database in `root`."""
    have = db_schema(root / "server.sqlite")
    if have is not None and schema < have:
        raise SchemaError(
            f"the database in {root} has schema {have} and that build knows up to {schema};"
            f" {how_to_restore(root)}"
        )


def backup_before_upgrade(root: Path, schema: int = SCHEMA_VERSION) -> Path | None:
    """A copy of an older database, made before this build first opens and changes it."""
    db = root / "server.sqlite"
    have = db_schema(db)
    if have is None or have >= schema:
        return None
    name = f"server.sqlite.before-schema{schema}-{time.strftime('%Y-%m-%d')}"
    target, n = root / name, 1
    while target.exists():
        target, n = root / f"{name}.{n}", n + 1
    part = root / f".{target.name}.part"
    # Private from the start: the database holds the pairings' hashes.
    os.close(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600))
    with closing(sqlite3.connect(db)) as source, closing(sqlite3.connect(part)) as copy:
        source.backup(copy)
    part.replace(target)
    return target


def backup(root: Path, out: Path) -> None:
    """The database, consistent while the server runs (sqlite's backup API), with what else a
    restore needs: the settings, keys and certificate. Not the blobs. Mode 700."""
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    source = sqlite3.connect(f"file:{root / 'server.sqlite'}?mode=ro", uri=True)
    target = sqlite3.connect(out / "server.sqlite")
    try:
        source.backup(target)
    finally:
        source.close()
        target.close()
    os.chmod(out / "server.sqlite", 0o600)
    for name in ("owner.key", "server.json"):
        if (root / name).is_file():
            shutil.copy2(root / name, out / name)
    if (root / "tls").is_dir():
        shutil.copytree(root / "tls", out / "tls")
