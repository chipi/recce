"""The server's database: a reader does not wait for a writer, nor a small save for the disk."""

import sqlite3
import time
from contextlib import closing

import pytest

from recon.server import upgrade
from recon.server.coordinator import SCHEMA_VERSION, Coordinator


def test_the_database_is_read_while_the_server_writes(tmp_path):
    db = tmp_path / "server.sqlite"
    coord = Coordinator(db, time.time)
    coord._db.execute("BEGIN EXCLUSIVE")
    try:
        with closing(sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=0)) as reader:
            row = reader.execute("SELECT value FROM meta WHERE key='schema'").fetchone()
    finally:
        coord._db.rollback()

    assert int(row[0]) == SCHEMA_VERSION


def test_a_save_waits_for_the_disk_only_at_checkpoints(tmp_path):
    coord = Coordinator(tmp_path / "server.sqlite", time.time)

    assert coord._db.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    assert coord._db.execute("PRAGMA synchronous").fetchone()[0] == 1  # NORMAL


def test_a_database_of_an_older_build_is_switched_and_keeps_its_rows(tmp_path):
    db = tmp_path / "server.sqlite"
    Coordinator(db, time.time)._db.close()
    with closing(sqlite3.connect(db)) as old, old:
        old.execute("PRAGMA journal_mode=delete")
        old.execute("INSERT INTO meta (key, value) VALUES ('mark', 'kept')")

    coord = Coordinator(db, time.time)

    assert coord._db.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    assert coord._db.execute("SELECT value FROM meta WHERE key='mark'").fetchone()[0] == "kept"


def test_a_switch_that_finds_a_reader_waits_for_a_later_start(tmp_path):
    db = tmp_path / "server.sqlite"
    coord = Coordinator(db, time.time)
    coord._db.execute("PRAGMA journal_mode=delete")
    coord._db.execute("PRAGMA busy_timeout=50")
    with closing(sqlite3.connect(db)) as reader:
        reader.execute("BEGIN")
        reader.execute("SELECT * FROM meta").fetchall()

        coord._write_ahead()

        assert coord._db.execute("PRAGMA journal_mode").fetchone()[0] == "delete"
        assert coord._db.execute("SELECT value FROM meta WHERE key='schema'").fetchone()


def test_a_backup_holds_what_is_still_in_the_log(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    coord = Coordinator(root / "server.sqlite", time.time)
    with coord._db:
        coord._db.execute("INSERT INTO meta (key, value) VALUES ('mark', 'kept')")

    upgrade.backup(root, tmp_path / "out")

    with closing(sqlite3.connect(tmp_path / "out" / "server.sqlite")) as copy:
        assert copy.execute("SELECT value FROM meta WHERE key='mark'").fetchone()[0] == "kept"


@pytest.mark.parametrize(
    "end",
    [
        lambda c: c.unpair("n" * 12),
        lambda c: c.set_paused("n" * 12, True),
        lambda c: c.replace_token("n" * 64, "m" * 64),
        lambda c: c.drop_stored_code(),
        lambda c: c.retire_all_logins(),
    ],
    ids=["unpair", "pause", "replace", "code", "logins"],
)
def test_what_a_power_cut_must_not_bring_back_is_on_the_disk(tmp_path, end):
    coord = Coordinator(tmp_path / "server.sqlite", time.time)
    coord.add_token("n" * 64, "node", "node")
    coord.add_token("m" * 64, "node", "node")
    coord.keep_pairing_code("123456", "node", 300)
    said = []
    coord._db.set_trace_callback(said.append)

    end(coord)

    saved = [s for s in said if s == "COMMIT" or s.startswith("PRAGMA synchronous")]
    assert saved == ["PRAGMA synchronous=full", "COMMIT", "PRAGMA synchronous=normal"]
