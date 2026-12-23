import sqlite3

from recon.project import store as st
from recon.project.store import ProjectStore


def test_a_reader_is_not_blocked_while_another_connection_writes(tmp_path, monkeypatch):
    # The Studio listed projects with "database is locked" while a capture was writing
    # (2026-12-23). A reader must never wait on a writer, however long the write takes.
    monkeypatch.setattr(st, "BUSY_TIMEOUT_S", 0.2)
    project = ProjectStore(tmp_path).create("Lock")
    run = project.create_run("phone", None, {})
    writer = sqlite3.connect(project.catalog_path, timeout=0.2)
    try:
        writer.execute("begin exclusive")
        writer.execute(
            "insert into runs (id, folder, kind, started_at)"
            " values ('run-x', 'runs/run-x', 'phone', 'now')"
        )
        assert project.photo_count() == 0
        assert project.run(run)["id"] == run
    finally:
        writer.rollback()
        writer.close()
