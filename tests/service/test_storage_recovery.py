"""What an interrupted move must never cost: the findings of the review of the move code, and every
step a move can die at, followed by Resume and by Discard (ADR-0004, ADR-0006)."""

import gc
import hashlib
import itertools
import os
import shutil
import sqlite3
import sys
import threading
import time
import unicodedata
from contextlib import closing
from pathlib import Path

import pytest
from svc_helpers import HEADER, png_bytes
from test_storage import (
    API,
    Crash,
    Stops,
    captured,
    finished,
    move_catalog,
    open_catalog,
    originals,
    place,
    put,
    start,
    storage,
)

from recon import limits
from recon.project import Project, layout, mounts, moves
from recon.service import integrity, moving, pending
from recon.service.runtime import ProjectRuntime


@pytest.fixture
def copying(monkeypatch):
    monkeypatch.setattr(mounts, "same_device", lambda a, b: False)


@pytest.fixture
def disk_b(tmp_path):
    (tmp_path / "disk-b").mkdir()
    return tmp_path / "disk-b"


class AnyPhase(Stops):
    """A phase of None holds at the step in whatever phase the engine takes it."""

    def __call__(self, phase: str, detail: str) -> None:
        if self.at and self.at[0] is None and detail.startswith(self.at[1]):
            self.at = (phase, self.at[1])
        super().__call__(phase, detail)


@pytest.fixture
def stops():
    return AnyPhase()


def die_at(app, stops, phase, detail, start_it):
    """Runs `start_it`, which starts or resumes a move, and kills it at the step."""
    stops.at, stops.crash = (phase, detail), True
    stops.held.clear()
    resp = start_it()
    assert resp.status_code == 202, resp.text
    assert stops.held.wait(10)
    app.state.moves.wait(10)
    stops.crash = False
    return resp.json()["id"]


def interrupted_originals(tmp_path, disk_b, stops):
    """A copy move of the photographs that died while copying; (project, move)."""
    app, client = start(tmp_path, stops)
    with client as c:
        pid, _ = captured(c)
        move = die_at(
            app,
            stops,
            "copying",
            "after copy",
            lambda: put(c, "originals", place(c, tmp_path, disk_b)),
        )
    return pid, move


def make_late(folder: Path, name="late.jpg", data=b"made after the interruption") -> Path:
    path = folder / "runs" / "late" / "images" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def moved_late(disk_b: Path, catalog: Path, pid: str) -> Path:
    uid = layout.read_config(catalog).uid
    return disk_b / uid / pid / "runs" / "late" / "images" / "late.jpg"


def settle(c, app) -> None:
    """Resume whatever is still open."""
    for _ in range(3):
        move = storage(c)["move"]
        if move is None:
            return
        resp = c.post(f"{API}/moves/{move['id']}/resume")
        assert resp.status_code == 202, resp.text
        app.state.moves.wait(30)


# 1. Files made during an interrupted move


def test_late_files_survive_a_death_as_the_move_is_closed(tmp_path, disk_b, copying, stops):
    pid, move = interrupted_originals(tmp_path, disk_b, stops)
    catalog = tmp_path / "projects"
    make_late(catalog / "Room")
    app, client = start(tmp_path, stops)
    with client as c:
        die_at(app, stops, "done", "", lambda: c.post(f"{API}/moves/{move}/resume"))
    app, client = start(tmp_path)
    with client as c:
        settle(c, app)
        assert moved_late(disk_b, catalog, pid).read_bytes() == b"made after the interruption"


def test_late_files_that_cannot_be_listed_keep_the_move_open(tmp_path, disk_b, copying, stops):
    pid, move = interrupted_originals(tmp_path, disk_b, stops)
    catalog = tmp_path / "projects"
    make_late(catalog / "Room")
    stray = make_late(catalog / "Room", "other.jpg" + moves.PART, b"half")
    app, client = start(tmp_path)
    with client as c:
        done = finished(c, app, c.post(f"{API}/moves/{move}/resume").json())
        assert done["phase"] != "done" and "everything was moved" not in str(done["message"])
        assert storage(c)["move"] is not None
        stray.unlink()
        settle(c, app)
        assert storage(c)["move"] is None
        assert moved_late(disk_b, catalog, pid).is_file()


@pytest.mark.parametrize("how", ["cancel", "discard"])
def test_the_late_files_part_of_a_move_cannot_be_given_up(tmp_path, disk_b, copying, stops, how):
    pid, move = interrupted_originals(tmp_path, disk_b, stops)
    catalog = tmp_path / "projects"
    make_late(catalog / "Room")
    app, client = start(tmp_path, stops)
    with client as c:
        stops.at, stops.crash = (None, "before copy runs/late"), how == "discard"
        stops.held.clear()
        assert c.post(f"{API}/moves/{move}/resume").status_code == 202
        assert stops.held.wait(10)
        if how == "cancel":
            assert c.post(f"{API}/moves/{move}/cancel").status_code == 409
            stops.go.set()
        app.state.moves.wait(30)
    app, client = start(tmp_path)
    with client as c:
        if how == "discard" and storage(c)["move"]:
            open_move = storage(c)["move"]["id"]
            assert c.post(f"{API}/moves/{open_move}/discard").status_code == 409
        settle(c, app)
        assert moved_late(disk_b, catalog, pid).is_file()


def test_a_late_database_in_use_at_the_new_place_is_not_overwritten(
    tmp_path, disk_b, copying, stops
):
    app, client = start(tmp_path, stops)
    with client as c:
        captured(c)
        move = die_at(
            app, stops, "copying", "after copy", lambda: move_catalog(c, place(c, tmp_path, disk_b))
        )
    app, client = start(tmp_path, stops)
    with client as c:
        c.post(f"{API}/projects", json={"name": "Late"})
        die_at(
            app,
            stops,
            None,
            "after copy Late/recce/catalog.sqlite3",
            lambda: c.post(f"{API}/moves/{move}/resume"),
        )
    live = disk_b / "Late" / "recce" / "catalog.sqlite3"
    with closing(sqlite3.connect(live)) as db, db:
        db.execute("create table made_since (x)")
    app, client = start(tmp_path)
    with client as c:
        settle(c, app)
    with closing(sqlite3.connect(live)) as db:
        assert db.execute("select name from sqlite_master where name = 'made_since'").fetchone()


# 2. The pointer has switched and a disk is away


def switched_catalog_with_a_disk_away(tmp_path, disk_b, stops):
    """A catalog move that died after the pointer switched, one external disk then unplugged;
    (project, move, the live database, the disk's folder)."""
    app, client = start(tmp_path, stops)
    external = tmp_path / "external"
    external.mkdir()
    with client as c:
        pid, _ = captured(c)
        layout.configure(tmp_path / "projects", {"results": external})
        move = die_at(
            app,
            stops,
            "switching",
            "after switch",
            lambda: move_catalog(c, place(c, tmp_path, disk_b)),
        )
    live = disk_b / "Room" / "recce" / "catalog.sqlite3"
    with closing(sqlite3.connect(live)) as db, db:
        db.execute("create table made_since (x)")
    external.rename(tmp_path / "unplugged")
    return pid, move, live, external


def has_new_work(database: Path) -> bool:
    with closing(sqlite3.connect(database)) as db:
        return bool(
            db.execute("select name from sqlite_master where name = 'made_since'").fetchone()
        )


@pytest.mark.parametrize("mode", ["copy", "rename"])
def test_a_switched_move_is_not_discarded_because_a_disk_is_away(
    tmp_path, disk_b, stops, monkeypatch, mode
):
    if mode == "copy":
        monkeypatch.setattr(mounts, "same_device", lambda a, b: False)
    _, move, live, external = switched_catalog_with_a_disk_away(tmp_path, disk_b, stops)
    app, client = start(tmp_path)
    with client as c:
        resp = c.post(f"{API}/moves/{move}/discard")
        assert resp.status_code == 409, resp.text
        assert has_new_work(live)
        assert c.get(f"{API}/catalogs").json()["catalogs"][0]["path"] == str(disk_b)
        (tmp_path / "unplugged").rename(external)
        settle(c, app)
        assert storage(c)["move"] is None and has_new_work(live)


def test_a_switched_move_resumed_with_a_disk_away_overwrites_nothing(
    tmp_path, disk_b, copying, stops
):
    _, move, live, external = switched_catalog_with_a_disk_away(tmp_path, disk_b, stops)
    log = live.parent.parent / "recce" / "reconstructions"
    log.mkdir(parents=True, exist_ok=True)
    app, client = start(tmp_path)
    with client as c:
        done = finished(c, app, c.post(f"{API}/moves/{move}/resume").json())
        assert done["phase"] != "done", done
        assert has_new_work(live) and (tmp_path / "projects" / "Room").is_dir()
        (tmp_path / "unplugged").rename(external)
        settle(c, app)
        assert has_new_work(live)


def test_a_switched_location_move_with_its_disk_away_is_not_discarded(
    tmp_path, disk_b, copying, stops
):
    app, client = start(tmp_path, stops)
    with client as c:
        captured(c)
        move = die_at(
            app,
            stops,
            "switching",
            "after switch",
            lambda: put(c, "originals", place(c, tmp_path, disk_b)),
        )
    disk_b.rename(tmp_path / "unplugged")
    app, client = start(tmp_path)
    with client as c:
        assert c.post(f"{API}/moves/{move}/discard").status_code == 409
        (tmp_path / "unplugged").rename(disk_b)
        settle(c, app)
        assert storage(c)["move"] is None


# 3. A folder that cannot be read


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads any folder")
@pytest.mark.parametrize("locked", ["runs/{run}", "runs", "."])
def test_a_folder_that_cannot_be_read_refuses_the_move(client_and, tmp_path, disk_b, locked):
    c = client_and
    _pid, run = captured(c)
    folder = tmp_path / "projects" / "Room" / locked.format(run=run)
    folder.chmod(0)
    try:
        checked = put(c, "originals", place(c, tmp_path, disk_b), check=True)
        real = put(c, "originals", place(c, tmp_path, disk_b))
    finally:
        folder.chmod(0o755)
    assert checked.status_code == 200 and str(folder) in checked.json()["refused"], checked.text
    assert real.status_code == 422 and str(folder) in real.json()["detail"], real.text
    assert storage(c)["catalog"]["locations"]["originals"]["default"] is True
    assert c.get(f"{API}/projects").status_code == 200


@pytest.fixture
def client_and(tmp_path):
    _, client = start(tmp_path)
    with client as c:
        yield c


# 4. The pointer reaches its own disk before the old files go


@pytest.mark.skipif(sys.platform != "darwin", reason="F_FULLFSYNC is macOS's full flush")
def test_the_pointer_is_flushed_to_its_disk_before_anything_is_removed(
    tmp_path, disk_b, copying, monkeypatch
):
    import fcntl

    events: list[tuple[str, int]] = []
    real_fcntl, real_unlink = fcntl.fcntl, Path.unlink

    def recorded(fd, command, *a):
        if command == fcntl.F_FULLFSYNC:
            events.append(("flush", os.fstat(fd).st_ino))
        return real_fcntl(fd, command, *a)

    def unlinked(path, *a, **k):
        if path.is_relative_to(tmp_path / "projects") and "images" in path.parts:
            events.append(("unlink", 0))
        return real_unlink(path, *a, **k)

    app, client = start(tmp_path)
    with client as c:
        captured(c)
        monkeypatch.setattr(fcntl, "fcntl", recorded)
        monkeypatch.setattr(Path, "unlink", unlinked)
        move = put(c, "originals", place(c, tmp_path, disk_b)).json()
        assert finished(c, app, move)["phase"] == "done"
    before = events[: events.index(("unlink", 0))]
    catalog = tmp_path / "projects"
    uid = layout.read_config(catalog).uid
    for path in (catalog / "catalog.json", disk_b / uid / layout.MARKER):
        assert ("flush", path.stat().st_ino) in before, path


# 5. A project deleted while a move stands interrupted


def test_what_would_take_files_from_an_open_move_is_refused(tmp_path, disk_b, copying, stops):
    pid, move = interrupted_originals(tmp_path, disk_b, stops)
    app, client = start(tmp_path)
    with client as c:
        run = app.state.store.get(pid).run_ids()[0]
        owner = [
            ("DELETE", f"projects/{pid}?confirm=Room", None),
            ("DELETE", f"projects/{pid}/runs/{run}", None),
            ("POST", f"projects/{pid}/photos/delete-rejected", {}),
            ("POST", f"projects/{pid}/trash/b/restore", {}),
            ("DELETE", f"projects/{pid}/trash/b", None),
            ("POST", f"projects/{pid}/import", {"root": "x"}),
        ]
        phone = [
            ("POST", f"projects/{pid}/runs", {"manifest": HEADER}),
            ("POST", f"projects/{pid}/uploads", {"device": "d"}),
        ]
        for expected, routes in ((409, owner), (503, phone)):
            for method, path, body in routes:
                resp = c.request(method, f"{API}/{path}", json=body)
                assert resp.status_code == expected, (path, resp.text)
                assert "move" in resp.json()["detail"] and resp.json()["move"] == move
        archive = c.post(f"{API}/projects/import-archive", files={"file": ("a.zip", b"x")})
        assert archive.status_code == 409
        assert c.get(f"{API}/projects").status_code == 200


def test_a_move_whose_project_has_gone_can_be_discarded(tmp_path, disk_b, copying, stops):
    _pid, move = interrupted_originals(tmp_path, disk_b, stops)
    # By hand: the Studio itself refuses now.
    shutil.rmtree(tmp_path / "projects" / "Room")
    held = sorted(p.read_bytes() for p in disk_b.rglob("*.png"))
    _app, client = start(tmp_path)
    with client as c:
        resp = c.post(f"{API}/moves/{move}/discard")
        assert resp.status_code == 200, resp.text
        assert storage(c)["move"] is None
    assert held and sorted(p.read_bytes() for p in disk_b.rglob("*.png")) == held


# 6. The gate and the preparation


def test_an_upload_into_a_catalog_that_was_left_waits_for_its_move(
    tmp_path, disk_b, copying, stops, monkeypatch
):
    app, client = start(tmp_path, stops)
    with client as c:
        pid, _ = captured(c)
        first = open_catalog(c)
        upload_id = c.post(f"{API}/projects/{pid}/uploads", json={"device": "d"}).json()["run_id"]
        other = c.post(f"{API}/catalogs", json={"name": "Other"}).json()["catalogs"][-1]
        assert c.post(f"{API}/catalogs/{other['id']}/open").status_code == 200
        files = {"file": ("a.png", png_bytes(), "image/png")}
        url = f"{API}/projects/{pid}/uploads/{upload_id}/files"
        # While it is being sent the move waits for it to finish.
        busy = put(c, "originals", place(c, tmp_path, disk_b), catalog=first)
        assert busy.status_code == 409 and "upload" in busy.json()["detail"]
        monkeypatch.setattr(limits, "UPLOAD_IDLE_S", 0)
        stops.at = ("copying", "before copy")
        move = put(c, "originals", place(c, tmp_path, disk_b), catalog=first)
        assert move.status_code == 202 and stops.held.wait(10), move.text
        resp = c.post(url, files=files)
        stops.go.set()
        app.state.moves.wait(30)
        assert resp.status_code == 503, resp.text


def test_a_move_waits_for_a_project_still_being_closed(tmp_path, disk_b, monkeypatch):
    app, client = start(tmp_path)
    with client as c:
        pid, _ = captured(c)
        app.state.drain(pid)
        first = open_catalog(c)
        other = c.post(f"{API}/catalogs", json={"name": "Other"}).json()["catalogs"][-1]
        closing_now, let_go = threading.Event(), threading.Event()
        real = ProjectRuntime.shutdown

        def slow(self):
            closing_now.set()
            assert let_go.wait(20)
            real(self)

        monkeypatch.setattr(ProjectRuntime, "shutdown", slow)
        assert c.post(f"{API}/catalogs/{other['id']}/open").status_code == 200
        assert closing_now.wait(10)
        answer: list = []
        to = place(c, tmp_path, disk_b)
        thread = threading.Thread(
            target=lambda: answer.append(put(c, "originals", to, catalog=first))
        )
        thread.start()
        thread.join(0.5)
        waited = thread.is_alive()
        let_go.set()
        thread.join(20)
        app.state.moves.wait(30)
        assert waited and answer[0].status_code == 202


def test_a_catalog_being_prepared_for_a_move_is_not_removed(tmp_path, disk_b, monkeypatch):
    app, client = start(tmp_path)
    with client as c:
        other = c.post(f"{API}/catalogs", json={"name": "Other"}).json()["catalogs"][-1]
        preparing, let_go = threading.Event(), threading.Event()
        real = moving._expected_hashes

        def slow(catalog):
            preparing.set()
            assert let_go.wait(20)
            return real(catalog)

        monkeypatch.setattr(moving, "_expected_hashes", slow)
        to = place(c, tmp_path, disk_b)
        thread = threading.Thread(target=put, args=(c, "originals", to, False, other["id"]))
        thread.start()
        assert preparing.wait(10)
        resp = c.delete(f"{API}/catalogs/{other['id']}")
        let_go.set()
        thread.join(20)
        app.state.moves.wait(30)
        assert resp.status_code == 409, resp.text


def test_staging_of_an_upload_being_finished_is_not_cleared(tmp_path, monkeypatch):
    app, client = start(tmp_path)
    with client as c:
        pid = c.post(f"{API}/projects", json={"name": "Room"}).json()["id"]
        upload_id = c.post(f"{API}/projects/{pid}/uploads", json={"device": "d"}).json()["run_id"]
        url = f"{API}/projects/{pid}/uploads/{upload_id}"
        sent = c.post(f"{url}/files", files={"file": ("a.png", png_bytes(), "image/png")})
        assert sent.status_code == 200, sent.text
        finishing, let_go = threading.Event(), threading.Event()
        real = integrity.save_finished

        def slow(*a, **k):
            finishing.set()
            assert let_go.wait(20)
            return real(*a, **k)

        monkeypatch.setattr(integrity, "save_finished", slow)
        monkeypatch.setattr(limits, "UPLOAD_IDLE_S", 0)
        thread = threading.Thread(target=c.post, args=(f"{url}/finish",))
        thread.start()
        assert finishing.wait(10)
        ids = {"ids": [f"caches:.uploads/{upload_id}"]}
        cleared: list = []
        clearing = threading.Thread(
            target=lambda: cleared.append(c.post(f"{API}/storage/staging/clear", json=ids))
        )
        clearing.start()
        clearing.join(1)
        let_go.set()
        thread.join(20)
        clearing.join(20)
        deadline = time.monotonic() + 10
        while app.state.runtime(app.state.store.get(pid)).import_lock.locked():
            assert time.monotonic() < deadline
            time.sleep(0.02)
        assert len(originals(c, pid)) == 1


def test_names_that_differ_only_by_normalisation(tmp_path, disk_b, copying):
    composed = unicodedata.normalize("NFC", "café.jpg")
    decomposed = unicodedata.normalize("NFD", composed)
    app, client = start(tmp_path)
    with client as c:
        captured(c)
        images = make_late(tmp_path / "projects" / "Room", composed, b"one").parent
        (images / decomposed).write_bytes(b"two")
        two = len([n for n in os.listdir(images)]) == 2
        to = place(c, tmp_path, disk_b)
        if two:
            assert "differ only" in put(c, "originals", to, check=True).json()["refused"]
            return
        # One name on this disk: it arrives, under either spelling.
        move = put(c, "originals", to).json()
        assert finished(c, app, move)["phase"] == "done"
        uid = layout.read_config(tmp_path / "projects").uid
        (found,) = disk_b.glob(f"{uid}/*/runs/late/images/*")
        assert found.read_bytes() == b"two"


# Every step a move can die at
#
# Hundreds of deaths: what a case needs and no assertion looks at is made cheap.


@pytest.fixture(scope="module")
def template(tmp_path_factory):
    """(a catalog's folder holding one ended capture, its project, its photographs, the bytes of
    every file no move may lose), made once and copied for each death. One small result in place
    of the preview's reconstructions, a thumbnail and a file set aside: each kind, few files."""
    base = tmp_path_factory.mktemp("template")
    app, client = start(base)
    with client as c:
        pid, run = captured(c, count=1)
        app.state.drain(pid)
        assert c.get(f"{API}/projects/{pid}/thumbs/{run}/000001.png").status_code == 200
        staged = base / "broken.jpg"
        staged.write_bytes(b"no photograph, and the only copy")
        project = Project(base / "projects" / "Room")
        pending.set_aside(project, run, staged, staged.name, "not a photograph", None)
        photographs = originals(c, pid)
    shutil.rmtree(base / "projects" / ".exports")
    shutil.rmtree(base / "projects" / "Room" / "recce" / "reconstructions")
    result = base / "projects" / "Room" / "recce" / "reconstructions" / "rec-1" / "mesh.ply"
    result.parent.mkdir(parents=True)
    result.write_bytes(b"a result")
    binary = [p for p in (base / "projects").rglob("*") if p.suffix in (".png", ".jpg", ".ply")]
    kept = {hashlib.sha256(p.read_bytes()).hexdigest() for p in binary}
    return base / "projects", pid, photographs, kept


@pytest.fixture
def cheap(monkeypatch):
    """No full flush (a dying process loses no cached write; the flush has its own test above,
    and is counted here so that it cannot drop out unseen), the machine's mounts read once, and
    no collector pass for databases the fake preview never opens."""
    flushed: list[Path] = []
    table = mounts.mount_table()
    monkeypatch.setattr(os, "fsync", lambda fd: None)
    monkeypatch.setattr(moves, "_flush_drive", flushed.append)
    monkeypatch.setattr(mounts, "mount_table", lambda: table)
    monkeypatch.setattr(gc, "collect", lambda *a: 0)
    return flushed


def contents(root: Path) -> set[str]:
    """The hash of every whole file under a folder, database logs and part files apart."""
    return {
        hashlib.sha256(p.read_bytes()).hexdigest()
        for p in root.rglob("*")
        if p.is_file() and not p.name.endswith(("-wal", "-shm", moves.PART))
    }


def pointed(client, kind: str) -> dict[str, Path]:
    """Where the Studio now looks for the catalog and for the kind moved."""
    catalog = Path(client.get(f"{API}/catalogs").json()["catalogs"][0]["path"])
    row = storage(client)["catalog"]["locations"]["originals" if kind == "catalog" else kind]
    return {"catalog": catalog, "moved": Path(row["path"])}


_LATE = {
    "results": "recce/reconstructions/late/late.ply",
    "caches": "recce/thumbs/late/late.jpg",
}


# Renames are one code path whatever the kind: results and caches are copied only.
@pytest.mark.parametrize("after", ["resume", "discard"])
@pytest.mark.parametrize(
    ("kind", "mode"),
    [
        *itertools.product(["originals", "catalog"], ["copy", "rename"]),
        ("results", "copy"),
        ("caches", "copy"),
    ],
)
def test_a_move_that_dies_at_any_step_loses_nothing(
    tmp_path, monkeypatch, template, cheap, kind, mode, after
):
    if mode == "copy":
        monkeypatch.setattr(mounts, "same_device", lambda a, b: False)
    made_once, pid, photographs, kept = template
    for point in itertools.count():
        base = tmp_path / str(point)
        disk = base / "disk-b"
        disk.mkdir(parents=True)
        shutil.copytree(made_once, base / "projects")
        seen = itertools.count()

        def die(phase, detail, point=point, seen=seen):
            if next(seen) == point:
                raise Crash(f"{phase}: {detail}")

        app, client = start(base, die)
        with client as c:
            app.state.drain(pid)  # a preview for the move to close
            to = place(c, base, disk)
            resp = move_catalog(c, to) if kind == "catalog" else put(c, kind, to)
            assert resp.status_code == 202, resp.text
            app.state.moves.wait(30)
        crashed = next(seen) > point + 0
        app, client = start(base)
        with client as c:
            at = pointed(c, kind)
            relative = _LATE.get(kind, "runs/late/images/late.jpg")
            late = at["catalog"] / "Room" / relative
            if at["moved"] != at["catalog"]:
                late = at["moved"] / layout.read_config(at["catalog"]).uid / pid / relative
            late.parent.mkdir(parents=True, exist_ok=True)
            late.write_bytes(f"late {point}".encode())
            made = c.post(f"{API}/projects", json={"name": "Later"}).json()["id"]
            move = storage(c)["move"]
            if move:
                if after == "discard":
                    resp = c.post(f"{API}/moves/{move['id']}/discard")
                    assert resp.status_code in (200, 409), resp.text
                settle(c, app)
            where = f"step {point}"
            assert storage(c)["move"] is None, where
            held = {k: v for k, v in originals(c, pid).items() if not k.startswith("runs/late/")}
            assert held == photographs, where
            assert made in [p["id"] for p in c.get(f"{API}/projects").json()], where
            at = pointed(c, kind)
            found = contents(at["catalog"]) | contents(at["moved"])
            assert hashlib.sha256(f"late {point}".encode()).hexdigest() in found, where
            assert kept <= found, where
        if not crashed:
            break
    assert point > 5


@pytest.mark.parametrize("kind", ["originals", "catalog", "catalog after the switch"])
def test_a_resume_that_dies_at_any_step_after_the_switch_is_resumed_again(
    tmp_path, monkeypatch, template, cheap, kind
):
    """The late files are taken across here, with nothing journalled about them: a death between
    any two steps must leave them to be found again."""
    monkeypatch.setattr(mounts, "same_device", lambda a, b: False)
    made_once, pid, _, _ = template
    late_after = kind.endswith("after the switch")
    kind = kind.split()[0]
    for point in itertools.count():
        base = tmp_path / str(point)
        disk = base / "disk-b"
        disk.mkdir(parents=True)
        shutil.copytree(made_once, base / "projects")
        stops = AnyPhase()
        app, client = start(base, stops)
        with client as c:
            app.state.drain(pid)  # a preview for the move to close
            to = place(c, base, disk)
            move = die_at(
                app,
                stops,
                "removing" if late_after else "copying",
                "after remove Room/recce/project.json" if late_after else "after copy",
                lambda c=c, to=to: (
                    move_catalog(c, to) if kind == "catalog" else put(c, "originals", to)
                ),
            )

        steps = itertools.count()

        def die(phase, detail, point=point, steps=steps):
            if phase == "removing" and next(steps) == point:
                raise Crash(detail)

        app, client = start(base, die)
        with client as c:
            made = c.post(f"{API}/projects", json={"name": "Later"}).json()["id"]
            names = ("Room",) if late_after else ("Room", "Later")
            for name in names:
                make_late(base / "projects" / name, data=name.encode())
            assert c.post(f"{API}/moves/{move}/resume").status_code == 202
            app.state.moves.wait(30)
        crashed = next(steps) > point
        app, client = start(base)
        with client as c:
            settle(c, app)
            where = f"step {point}"
            assert storage(c)["move"] is None, where
            assert made in [p["id"] for p in c.get(f"{API}/projects").json()], where
            for project, name in ((pid, "Room"), (made, "Later")):
                if name in names:
                    got = originals(c, project)["runs/late/images/late.jpg"]
                    assert got == name.encode(), where
            assert not list((base / "projects").rglob("late.jpg")), where
        if not crashed:
            break
    assert point > 5
