"""What a project has taken in from folders, and what a person deleted from it: an import of the
same card again reads no file twice and brings nothing deleted back."""

from __future__ import annotations

import hashlib
import sqlite3
from collections.abc import Iterable
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path

SCHEMA = """
create table if not exists imported_files (
  name text not null, size integer not null, mtime_ns integer not null, sha256 text not null,
  edge_sha256 text,
  edge_version integer,
  primary key (name, size, mtime_ns, sha256)
);
create table if not exists deleted_photos (
  sha256 text primary key, name text, bytes integer, edge_sha256 text, deleted_at text not null,
  edge_version integer
);
"""

# A file as a folder names it: its own name, size and time, wherever the card is mounted.
Key = tuple[str, int, int]
# How much of each end of a file its edge hash reads: a camera's header, with its serial number
# and clock, and the last of its picture.
EDGE_BYTES = 64 * 1024
# What the edge hash reads; a row made by an earlier one is compared by nothing but the whole
# file. 2 adds a block at each quarter.
EDGE_VERSION = 2


def edges(path: Path) -> tuple[str | None, str | None]:
    """A file's edge hash, and the one version 1 made (its size and both ends), from one read of
    the blocks, kept while the file's size and time are the same. None when it cannot be read."""
    try:
        found = path.stat()
        # ctime and the inode too: a file rewritten with its old size and time is another file.
        return _edges(str(path), found.st_size, found.st_mtime_ns, found.st_ctime_ns, found.st_ino)
    except OSError:
        return None, None


@lru_cache(maxsize=8192)
def _edges(path: str, size: int, *changed: int) -> tuple[str, str]:
    with open(path, "rb") as f:
        head = f.read(EDGE_BYTES)
        digest = hashlib.sha256(b"%d:" % size + head)
        for quarter in (1, 2, 3):
            f.seek(size * quarter // 4)
            digest.update(f.read(EDGE_BYTES))
        f.seek(max(len(head), size - EDGE_BYTES))
        tail = f.read(EDGE_BYTES)
    digest.update(tail)
    return digest.hexdigest(), hashlib.sha256(b"%d:" % size + head + tail).hexdigest()


def edge_sha256(path: Path) -> str | None:
    """A file's size, both its ends and a block at each quarter, hashed: two cameras' files of one
    name, size and time differ here. None when the file cannot be read."""
    return edges(path)[0]


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def migrate(conn: sqlite3.Connection) -> None:
    """The two tables; a catalog that gains them learns what was deleted before from the
    inventory, which kept each deleted photograph's hash."""
    had = conn.execute("select 1 from sqlite_master where name = 'deleted_photos'").fetchone()
    conn.executescript(SCHEMA)
    for table in ("imported_files", "deleted_photos"):
        if "edge_sha256" not in {r[1] for r in conn.execute(f"pragma table_info({table})")}:
            conn.execute(f"alter table {table} add column edge_sha256 text")
        if "edge_version" not in {r[1] for r in conn.execute(f"pragma table_info({table})")}:
            conn.execute(f"alter table {table} add column edge_version integer")
    if not had:
        conn.execute(
            "insert or ignore into deleted_photos (sha256, deleted_at)"
            " select sha256, at from inventory where scope = 'cull' and role = 'image'"
            " and sha256 is not null and sha256 not in (select sha256 from photos)"
        )


def remember(conn: sqlite3.Connection, key: Key, sha256: str, edge: str | None) -> None:
    conn.execute(
        "insert or replace into imported_files"
        " (name, size, mtime_ns, sha256, edge_sha256, edge_version) values (?, ?, ?, ?, ?, ?)",
        (*key, sha256, edge, EDGE_VERSION),
    )


def seen(conn: sqlite3.Connection) -> dict[Key, list[tuple[str, str | None]]]:
    """By name, size and time: the (sha256, edge hash) of each file taken in under them. A row
    with no edge hash says nothing about a file until that file is read in full."""
    out: dict[Key, list[tuple[str, str | None]]] = {}
    sql = (
        "select name, size, mtime_ns, sha256,"
        " case when edge_version = ? then edge_sha256 end from imported_files"
    )
    for r in conn.execute(sql, (EDGE_VERSION,)):
        out.setdefault((r[0], r[1], r[2]), []).append((r[3], r[4]))
    return out


def deleted(conn: sqlite3.Connection) -> dict[str, tuple[int | None, str | None]]:
    """The size and edge hash, by hash, of each photograph deleted and not held again. An edge
    hash of version 1 is marked `1:`: a file whose version 1 hash differs is another file, which
    spares reading it in full."""
    sql = (
        "select sha256, bytes, case when edge_version = ? then edge_sha256"
        " when edge_sha256 is not null then '1:' || edge_sha256 end"
        " from deleted_photos where sha256 not in (select sha256 from photos)"
    )
    return {r[0]: (r[1], r[2]) for r in conn.execute(sql, (EDGE_VERSION,))}


def forget_deleted(conn: sqlite3.Connection, hashes: Iterable[str]) -> None:
    conn.executemany("delete from deleted_photos where sha256 = ?", [(h,) for h in hashes])


def note_deleted(
    conn: sqlite3.Connection,
    sha256: str,
    name: str | None,
    size: int | None,
    edge: str | None,
) -> None:
    conn.execute(
        "insert or replace into deleted_photos"
        " (sha256, name, bytes, edge_sha256, deleted_at, edge_version) values (?, ?, ?, ?, ?, ?)",
        (sha256, name, size, edge, _now(), EDGE_VERSION),
    )
