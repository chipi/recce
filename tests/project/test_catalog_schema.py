import json
import sqlite3
from pathlib import Path

from recon.project import store as st
from recon.project.store import ProjectStore

# The catalog as it was before jobs gained `stages` and shares gained `revoked_at`.
OLD = """
drop table jobs; drop table shares;
create table jobs (
  id text primary key, kind text not null, state text not null, progress real not null,
  result text, error text, created_at text not null, server text
);
create table shares (
  id text primary key, url text not null, kind text not null, created_at text not null,
  reconstruction text
);
insert into jobs values
  ('job-old', 'full_pass', 'done', 1, null, null, '2026-12-01T00:00:00Z', 'http://s');
insert into shares values
  ('shr-old', 'http://s/s/x/', 'anonymous', '2026-12-01T00:00:00Z', 'rec-1');
"""


def old_catalog(tmp_path):
    project = ProjectStore(tmp_path).create("Old")
    project.catalog_path.unlink()
    for suffix in ("-wal", "-shm"):
        project.catalog_path.with_name(project.catalog_path.name + suffix).unlink(missing_ok=True)
    project.init_catalog()
    conn = sqlite3.connect(project.catalog_path)
    conn.executescript(OLD)
    conn.close()
    st._migrated.clear()  # a fresh process opening the old file
    return project.id


def test_an_old_catalog_gains_the_new_columns_on_open(tmp_path):
    pid = old_catalog(tmp_path)
    project = ProjectStore(tmp_path).get(pid)
    old = project.job("job-old")
    assert old["stages"] == [] and old["server"] == "http://s"
    assert project.shares()[0]["revoked_at"] is None
    assert project.shares()[0]["expires_at"] is None and project.shares()[0]["expired"] is False
    project.add_share("shr-new", "http://s/s/y/", "protected", None, None, "2026-12-01T00:00:00Z")
    project.add_share("shr-far", "http://s/s/z/", "anonymous", None, None, "2999-01-01T00:00:00Z")
    by_id = {x["share_id"]: x for x in project.shares()}
    assert by_id["shr-new"]["expired"] is True and by_id["shr-far"]["expired"] is False
    assert by_id["shr-new"]["kind"] == "protected"
    project.revoke_share("shr-new")
    assert {x["share_id"]: x for x in project.shares()}["shr-new"]["expired"] is False  # removed
    project.update_job("job-old", "running", 0.5, stages=[{"stage": "a", "state": "done"}])
    assert project.job("job-old")["stages"] == [{"stage": "a", "state": "done"}]
    assert project.revoke_share("shr-old")
    assert {x["share_id"]: x for x in project.shares()}["shr-old"]["revoked_at"]


def test_migrating_twice_is_harmless(tmp_path):
    pid = old_catalog(tmp_path)
    store = ProjectStore(tmp_path)
    store.get(pid)
    store.get(pid).init_catalog()
    with store.get(pid).db() as conn:
        cols = [r["name"] for r in conn.execute("pragma table_info(jobs)")]
    assert cols.count("stages") == 1


def test_detail_lists_runs_oldest_first_and_history_newest_first(tmp_path):
    project = ProjectStore(tmp_path).create("Detail")
    assert project.detail()["latest_photo"] is None
    first = project.create_run("capture_set", "phone", {})
    second = project.create_run("capture_set", "import", {})
    rec = {"intrinsics": {"fx": 1, "fy": 1, "cx": 1, "cy": 1}}
    project.store_photo(first, 1, "png", b"a", "a" * 64, rec, 4, 3)
    project.store_photo(second, 1, "png", b"b", "b" * 64, rec, 4, 3)
    project.store_photo(first, 2, "png", b"c", "c" * 64, rec, 4, 3)
    for i in range(60):
        project.log(f"event {i}")
    d = project.detail()
    assert [r["run_id"] for r in d["runs"]] == [first, second]
    assert [r["photos"] for r in d["runs"]] == [2, 1]
    assert set(d["runs"][0]) == {
        "run_id",
        "kind",
        "device",
        "started_at",
        "ended_at",
        "photos",
        "rejected",
    }
    assert d["photo_count"] == 3
    assert d["latest_photo"] == {"run_id": first, "photo_id": "000002.png"}
    assert len(d["history"]) == 50 and d["history"][0]["what"] == "event 59"
    assert set(d["history"][0]) == {"at", "who", "what"}
    assert project.summary()["latest_photo"] == d["latest_photo"]


def test_another_process_adding_the_column_first_is_harmless(tmp_path, monkeypatch):
    # Two processes open the same old catalog: both see the column missing, one adds it, and
    # the other's alter fails with "duplicate column". That used to stop the project opening.
    pid = old_catalog(tmp_path)
    (path,) = tmp_path.glob("*/recce/catalog.sqlite3")
    st._migrated.clear()
    real_connect = sqlite3.connect

    class Racing(sqlite3.Connection):
        def execute(self, sql, *args):
            if sql.startswith("alter table"):
                other = real_connect(path)
                other.execute(sql)
                other.commit()
                other.close()
            return super().execute(sql, *args)

    monkeypatch.setattr(
        st.sqlite3, "connect", lambda *a, **kw: real_connect(*a, **kw, factory=Racing)
    )
    project = ProjectStore(tmp_path).get(pid)
    monkeypatch.undo()
    assert project.shares()[0]["revoked_at"] is None
    with project.db() as conn:
        cols = [r["name"] for r in conn.execute("pragma table_info(shares)")]
    assert cols.count("server") == 1 and cols.count("revoked_at") == 1
    assert cols.count("expires_at") == 1


def test_a_project_being_created_is_not_listed_half_made(tmp_path, monkeypatch):
    # An upload listed the projects while the capture app created one: the new folder had its
    # project.json and an empty catalog, and opening it failed with "no such table: jobs", so
    # the upload to another project answered 500 (2026-12-23).
    store = ProjectStore(tmp_path)
    store.create("Already here")
    seen: list[list[str]] = []
    real = st.Project.init_catalog

    def init_catalog(self):
        sqlite3.connect(self.catalog_path).close()  # the file exists before its schema
        seen.append([p.name for p in store.list()])
        real(self)

    monkeypatch.setattr(st.Project, "init_catalog", init_catalog)
    made = store.create("Being made")
    assert seen == [["Already here"]]
    assert sorted(p.name for p in store.list()) == ["Already here", "Being made"]
    assert store.get(made.id).path == made.path


def test_an_older_project_gains_the_list_columns_on_open_filled_from_its_records(tmp_path):
    made = ProjectStore(tmp_path).create("Before the list")
    run = made.create_run("capture_set", "phone", {})
    made.store_photo(run, 1, "png", b"abc", "a" * 64, {"wall_ns": 1_767_225_600 * 10**9}, 4, 3)
    made.store_photo(run, 2, "png", b"de", "b" * 64, {"source_name": "DSC_1.png"}, 4, 3)
    with made.db() as conn:
        for column in ("flag", "name", "taken", "bytes"):
            conn.execute(f"alter table photos drop column {column}")
    meta = made.recce_dir / "project.json"
    meta.write_text(json.dumps({**json.loads(meta.read_text()), "project": 2}))
    st._migrated.clear()
    project = ProjectStore(tmp_path).get(made.id)
    first, second = project.photos(run)
    assert (first["name"], first["bytes"], first["flag"]) == ("000001.png", 3, None)
    assert first["taken"] == "2026-01-01T00:00:00Z"
    # An import's capture time is in its file, not its record: left for the background pass.
    assert (second["name"], second["bytes"], second["taken"]) == ("DSC_1.png", 2, None)
    assert json.loads(meta.read_text())["project"] == st.PROJECT_SCHEMA == 5


def test_an_older_project_gains_the_inventory_table_on_open(tmp_path):
    made = ProjectStore(tmp_path).create("Before inventory")
    with made.db() as conn:
        conn.execute("drop table inventory")
    st._migrated.clear()
    project = ProjectStore(tmp_path).get(made.id)
    with project.db() as conn:
        assert conn.execute("select count(*) from inventory").fetchone()[0] == 0


def test_every_column_a_migration_adds_survives_another_process_adding_it_first(
    tmp_path, monkeypatch
):
    project = ProjectStore(tmp_path).create("Old")
    added = [(t, c) for t, columns in st._ADDED_COLUMNS.items() for c in columns]
    assert {("inventory", "was"), ("inventory", "source_frame")} <= set(added)
    assert {("deleted_photos", "edge_version"), ("imported_files", "edge_sha256")} <= set(added)
    with project.db() as conn:
        for table, column in added:
            conn.execute(f"alter table {table} drop column {column}")
    path = project.catalog_path
    st._migrated.clear()
    real_connect, raced = sqlite3.connect, []

    class Racing(sqlite3.Connection):
        def execute(self, sql, *args):
            if sql.startswith("alter table"):
                other = real_connect(path)
                other.execute(sql)
                other.commit()
                other.close()
                raced.append((sql.split()[2], sql.split()[5]))
            return super().execute(sql, *args)

    monkeypatch.setattr(
        st.sqlite3, "connect", lambda *a, **kw: real_connect(*a, **kw, factory=Racing)
    )
    ProjectStore(tmp_path).get(project.id)
    monkeypatch.undo()
    assert sorted(raced) == sorted(added)  # every step ran, and met a column already there


def test_no_migration_adds_a_column_past_the_one_that_tolerates_the_race():
    source = Path(st.__file__).parent
    found = [
        f"{module.name}:{number}"
        for module in source.glob("*.py")
        for number, line in enumerate(module.read_text().splitlines(), 1)
        if "add column" in line.lower()
    ]
    assert len(found) == 1, found


def test_a_catalog_made_anew_is_migrated_though_its_file_was_seen_before(tmp_path):
    # Linux gives a new file the inode of the one just removed, so path and inode say nothing.
    project = ProjectStore(tmp_path).create("Again")
    with project.db() as conn:
        conn.execute("alter table inventory drop column was")
    project.init_catalog()
    with project.db() as conn:
        assert "was" in {r["name"] for r in conn.execute("pragma table_info(inventory)")}
