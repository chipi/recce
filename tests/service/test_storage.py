"""Storage in Settings (ADR-0004, ADR-0006): the locations, moving them and the catalog, what
refuses a move, interrupted moves, and the staging nothing came of."""

import io
import json
import os
import shutil
import sqlite3
import threading
import time
import zipfile
from contextlib import closing
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from svc_helpers import AUTH, HEADER, make_app, upload

from recon.project import layout, mounts, moves
from recon.service import catalogs_api

API = "/api/v1"


@pytest.fixture(autouse=True)
def counted_anew(monkeypatch):
    monkeypatch.setattr(catalogs_api, "SIZE_TTL_S", 0.0)


@pytest.fixture
def copying(monkeypatch):
    """Every target is another disk."""
    monkeypatch.setattr(mounts, "same_device", lambda a, b: False)


@pytest.fixture
def disk_b(tmp_path):
    folder = tmp_path / "disk-b"
    folder.mkdir()
    return folder


class Crash(BaseException):
    """The process dies: nothing after it runs, and the journal keeps what it says."""


class Stops:
    """A checkpoint that holds a move at a step, or kills it there."""

    def __init__(self) -> None:
        self.at: tuple[str, str] | None = None
        self.crash = False
        self.held = threading.Event()
        self.go = threading.Event()

    def __call__(self, phase: str, detail: str) -> None:
        if self.at is None or phase != self.at[0] or not detail.startswith(self.at[1]):
            return
        self.at = None
        self.held.set()
        if self.crash:
            raise Crash
        assert self.go.wait(20)


@pytest.fixture
def stops():
    return Stops()


def start(tmp_path, stops=None, **kw):
    app = make_app(tmp_path, move_checkpoint=stops, **kw)
    return app, TestClient(app, headers=AUTH)


@pytest.fixture
def studio(tmp_path, stops):
    return start(tmp_path, stops)


@pytest.fixture
def app(studio):
    return studio[0]


@pytest.fixture
def client(studio):
    with studio[1] as c:
        yield c


def captured(client, name="Room", count=3, ended=True) -> tuple[str, str]:
    pid = client.post(f"{API}/projects", json={"name": name}).json()["id"]
    body = {"kind": "capture_set", "device": "test", "manifest": HEADER}
    run = client.post(f"{API}/projects/{pid}/runs", json=body).json()["run_id"]
    for i in range(1, count + 1):
        assert upload(client, pid, run, i).status_code == 202
    if ended:
        assert client.post(f"{API}/projects/{pid}/runs/{run}/end").status_code == 200
    return pid, run


def open_catalog(client) -> str:
    return client.get(f"{API}/catalogs").json()["open"]


def place(client, tmp_path, folder: Path, new: str | None = None) -> dict:
    """A browsed target: `folder` is under tmp_path, the named place of the test app."""
    places = client.get(f"{API}/import/places").json()["places"]
    root = next(p["root"] for p in places if p["kind"] == "folder" and p["label"] == tmp_path.name)
    rel = "" if folder == tmp_path else folder.relative_to(tmp_path).as_posix()
    return {"root": root, "rel": rel, "new_folder": new}


def put(client, kind, to, check=False, catalog=None):
    catalog = catalog or open_catalog(client)
    body = {"to": to, "check": check}
    return client.put(f"{API}/catalogs/{catalog}/locations/{kind}", json=body)


def move_catalog(client, to, check=False, catalog=None):
    catalog = catalog or open_catalog(client)
    return client.patch(f"{API}/catalogs/{catalog}", json={"to": to, "check": check})


def finished(client, app, move: dict) -> dict:
    app.state.moves.wait(30)
    return client.get(f"{API}/moves/{move['id']}").json()


def storage(client) -> dict:
    return client.get(f"{API}/storage").json()


def originals(client, pid) -> dict[str, bytes]:
    """The photographs as the Studio hands them out."""
    resp = client.get(f"{API}/projects/{pid}/export")
    assert resp.status_code == 200, resp.text
    with zipfile.ZipFile(io.BytesIO(resp.content)) as z:
        return {n.split("/", 1)[1]: z.read(n) for n in z.namelist() if "/images/" in n}


def files(folder: Path, part: str = "") -> list[str]:
    return sorted(
        p.relative_to(folder).as_posix()
        for p in folder.rglob("*")
        if p.is_file() and part in p.as_posix()
    )


# What the settings show


def test_storage_says_where_each_part_is_and_the_room_on_its_disk(client, tmp_path):
    captured(client)
    body = storage(client)
    rows = body["catalog"]["locations"]
    assert set(rows) == {"catalog", "originals", "results", "caches"}
    for row in rows.values():
        assert row["path"] == str(tmp_path / "projects")
        assert row["default"] is True and row["state"] == "ok"
        assert row["disk"]["total_bytes"] >= row["disk"]["free_bytes"] > 0
    assert rows["originals"]["bytes"] > 0 and body["move"] is None
    assert body["catalog"]["staging"] == {"bytes": 0, "items": []}
    other = client.post(f"{API}/catalogs", json={"name": "Other"}).json()["catalogs"][-1]
    named = client.get(f"{API}/storage", params={"catalog": other["id"]}).json()
    assert named["catalog"]["id"] == other["id"]


def test_the_new_routes_are_the_studios_own(app, client):
    code = client.post(f"{API}/pairing/start").json()["code"]
    phone = client.post(f"{API}/pair", json={"code": code, "client_name": "p"}).json()["token"]
    cat = open_catalog(client)
    bare = TestClient(app, headers={"Authorization": f"Bearer {phone}"})
    assert bare.get(f"{API}/storage").status_code == 200
    for method, path in (
        ("PUT", f"catalogs/{cat}/locations/originals"),
        ("POST", f"catalogs/{cat}/locations/originals/adopt"),
        ("GET", f"catalogs/{cat}/delete-preview"),
        ("GET", "moves/x"),
        ("POST", "moves/x/cancel"),
        ("POST", "moves/x/resume"),
        ("POST", "moves/x/discard"),
        ("POST", "storage/staging/clear"),
    ):
        assert bare.request(method, f"{API}/{path}", json={}).status_code == 403, path


# Refusals


@pytest.mark.parametrize(
    ("where", "why"),
    [
        ("full", "not empty"),
        ("file-target", "not a folder"),
        ("other-location", "of the catalog Other"),
        (".", "holds"),
    ],
)
def test_a_target_that_will_not_do_is_refused(client, tmp_path, where, why):
    captured(client)
    (tmp_path / "full").mkdir()
    (tmp_path / "full" / "letter.txt").write_text("mine")
    (tmp_path / "file-target").write_text("a file")
    made = client.post(f"{API}/catalogs", json={"name": "Other"}).json()["catalogs"][-1]
    (tmp_path / "other-location").mkdir()
    layout.configure(Path(made["path"]), {"originals": tmp_path / "other-location"})
    if where == "file-target":
        to = place(client, tmp_path, tmp_path, "file-target")
    else:
        to = place(client, tmp_path, tmp_path / where if where != "." else tmp_path)
    if where == "other-location":
        # The other catalog's folder in the location is not browsed; the location is.
        assert to["rel"] == "other-location"
    checked = put(client, "originals", to, check=True)
    real = put(client, "originals", to)
    if where == "file-target":
        assert checked.status_code == real.status_code == 422
        assert why in real.json()["detail"]
        return
    assert why in checked.json()["refused"]
    assert real.status_code == 422 and why in real.json()["detail"]
    assert not moves.open_moves(tmp_path / "home" / "moves")


def test_the_catalog_the_home_and_another_catalog_are_not_places(client, tmp_path, disk_b):
    captured(client)
    other = client.post(f"{API}/catalogs", json={"name": "Other"}).json()["catalogs"][-1]
    for folder in (tmp_path / "projects", tmp_path / "home", Path(other["path"])):
        to = place(client, tmp_path, tmp_path, folder.name)
        resp = put(client, "originals", to)
        assert resp.status_code == 422, folder
    # A catalog may not move into a folder that is not empty.
    ((disk_b / "x").mkdir(), (disk_b / "x" / ".trash").mkdir())
    refused = move_catalog(client, place(client, tmp_path, disk_b / "x"), check=True)
    assert "not empty" in refused.json()["refused"]


def test_a_network_share_takes_originals_and_not_results(client, app, tmp_path, monkeypatch):
    captured(client)
    (tmp_path / "share").mkdir()
    real = mounts.mount_of

    def networked(path):
        found = real(path)
        return found | {"local": False} if "share" in str(path) else found

    monkeypatch.setattr(mounts, "mount_of", networked)
    to = place(client, tmp_path, tmp_path / "share")
    for kind in ("results",):
        assert "network share" in put(client, kind, to, check=True).json()["refused"]
        assert put(client, kind, to).status_code == 422
    assert "network share" in move_catalog(client, to, check=True).json()["refused"]
    moved = put(client, "originals", to)
    assert moved.status_code == 202, moved.text
    assert finished(client, app, moved.json())["phase"] == "done"
    assert storage(client)["catalog"]["locations"]["originals"]["local"] is False


def test_a_disk_of_unknown_kind_is_allowed_with_a_note(client, tmp_path, disk_b, monkeypatch):
    captured(client)
    real = mounts.mount_of
    monkeypatch.setattr(mounts, "mount_of", lambda p: real(p) | {"local": None})
    answer = put(client, "results", place(client, tmp_path, disk_b), check=True).json()
    assert answer["refused"] is None and "cannot tell" in answer["note"]


def test_no_room_is_507(client, tmp_path, disk_b, copying, monkeypatch):
    captured(client)
    monkeypatch.setattr(mounts, "disk", lambda p: {"free_bytes": 10, "total_bytes": 100})
    to = place(client, tmp_path, disk_b)
    assert "not enough room" in put(client, "originals", to, check=True).json()["refused"]
    resp = put(client, "originals", to)
    assert resp.status_code == 507 and "not enough room" in resp.json()["detail"]
    # Nothing is left held.
    assert client.get(f"{API}/projects").status_code == 200


def test_what_runs_refuses_a_move_and_is_named(client, app, tmp_path, disk_b):
    pid, run = captured(client, ended=False)
    to = place(client, tmp_path, disk_b)
    resp = put(client, "originals", to)
    assert resp.status_code == 409 and run in resp.json()["detail"]
    assert client.post(f"{API}/projects/{pid}/runs/{run}/end").status_code == 200

    project = app.state.store.get(pid)
    lock = app.state.runtime(project).import_lock
    with lock:
        said = put(client, "originals", to).json()["detail"]
        assert "import" in said and "Room" in said
    job = project.create_job("full_pass", "http://server")
    assert "full pass" in put(client, "originals", to).json()["detail"]
    project.update_job(job, "failed", 0.0, error="x")

    started = client.post(f"{API}/projects/{pid}/uploads", json={"device": "d"}).json()
    assert "upload" in put(client, "originals", to).json()["detail"]
    assert client.delete(f"{API}/projects/{pid}/uploads/{started['run_id']}").status_code == 200
    assert put(client, "originals", to, check=True).json()["refused"] is None


# Moving


def test_while_a_move_runs_the_catalogs_routes_answer_503(
    client, app, tmp_path, disk_b, copying, stops
):
    pid, run = captured(client)
    other = client.post(f"{API}/catalogs", json={"name": "Other"}).json()["catalogs"][-1]
    stops.at = ("copying", "before copy")
    started = put(client, "originals", place(client, tmp_path, disk_b))
    assert started.status_code == 202, started.text
    move = started.json()
    assert stops.held.wait(10)
    for method, path in (
        ("GET", "projects"),
        ("GET", f"projects/{pid}"),
        ("GET", f"projects/{pid}/thumbs/{run}/000001.png"),
        ("GET", f"projects/{pid}/events"),
        ("POST", "projects"),
    ):
        resp = client.request(method, f"{API}/{path}", json={"name": "n"})
        assert resp.status_code == 503, (path, resp.text)
        assert resp.json()["move"] == move["id"] and "moving" in resp.json()["detail"]
    now = client.get(f"{API}/moves/{move['id']}").json()
    assert now["running"] is True and now["phase"] == "copying" and now["files_total"] >= 3
    assert storage(client)["move"]["id"] == move["id"]
    assert client.get(f"{API}/catalogs").json()["catalogs"][0]["move"]["id"] == move["id"]
    assert client.post(f"{API}/catalogs/{other['id']}/open").status_code == 409
    assert put(client, "results", place(client, tmp_path, tmp_path, "r")).status_code == 409
    assert client.post(f"{API}/moves/{move['id']}/discard").status_code == 409
    assert client.post(f"{API}/moves/{move['id']}/cancel").status_code == 200
    stops.go.set()
    assert finished(client, app, move)["phase"] == "cancelled"
    assert client.get(f"{API}/projects").status_code == 200
    assert storage(client)["catalog"]["locations"]["originals"]["default"] is True
    assert files(disk_b) == []


def test_the_photographs_move_to_another_disk_and_back(client, app, tmp_path, disk_b, copying):
    pid, run = captured(client)
    before = originals(client, pid)
    assert len(before) == 3
    to = place(client, tmp_path, disk_b, "photos")
    checked = put(client, "originals", to, check=True).json()
    assert checked["refused"] is None and checked["mode"] == "copy" and checked["files"] >= 3
    assert not (disk_b / "photos").exists() and not (tmp_path / "projects/catalog.json").exists()

    done = finished(client, app, put(client, "originals", to).json())
    assert done["phase"] == "done" and done["damaged"] == [] and done["kept"] == []
    assert done["target"] == str(disk_b / "photos") and done["message"] == "everything was moved"
    assert files(tmp_path / "projects", "/images/") == []
    assert len(files(disk_b / "photos", "/images/")) == 3
    assert originals(client, pid) == before
    assert client.get(f"{API}/projects/{pid}/thumbs/{run}/000001.png").status_code == 200
    row = storage(client)["catalog"]["locations"]["originals"]
    assert row["path"] == str(disk_b / "photos") and row["default"] is False and row["bytes"] > 0

    # To a third folder: the second one's own folder goes.
    (tmp_path / "disk-c").mkdir()
    again = put(client, "originals", place(client, tmp_path, tmp_path / "disk-c")).json()
    assert finished(client, app, again)["phase"] == "done"
    assert list((disk_b / "photos").iterdir()) == [] and originals(client, pid) == before

    back = put(client, "originals", None)
    assert back.status_code == 202, back.text
    assert finished(client, app, back.json())["phase"] == "done"
    assert originals(client, pid) == before
    assert files(tmp_path / "disk-c") == []
    assert storage(client)["catalog"]["locations"]["originals"]["default"] is True


def test_caches_take_the_staging_and_the_trash_with_them(client, app, tmp_path, disk_b, copying):
    pid, run = captured(client)
    assert client.get(f"{API}/projects/{pid}/thumbs/{run}/000001.png").status_code == 200
    catalog = tmp_path / "projects"
    for name in (".uploads/upl-old/1-a.jpg", ".uploads/finished/upl-done.json", ".exports/a.zip"):
        (catalog / name).parent.mkdir(parents=True, exist_ok=True)
        (catalog / name).write_bytes(b"x")
    moved = put(client, "caches", place(client, tmp_path, disk_b)).json()
    assert finished(client, app, moved)["phase"] == "done"
    uid = layout.read_config(catalog).uid
    assert (disk_b / uid / ".uploads/upl-old/1-a.jpg").read_bytes() == b"x"
    assert (disk_b / uid / ".exports/a.zip").is_file()
    assert (catalog / ".uploads/finished/upl-done.json").is_file()
    assert files(disk_b / uid, "/thumbs/") and not files(catalog, "/thumbs/")


def test_the_catalog_moves_and_the_old_start_command_does_not_bring_it_back(
    client, app, tmp_path, disk_b, copying
):
    pid, _ = captured(client)
    before = originals(client, pid)
    old = tmp_path / "projects"
    (old / "letter.txt").write_text("not Recce's")
    (tmp_path / "caches").mkdir()
    layout.configure(old, {"caches": tmp_path / "caches"})
    moved = move_catalog(client, place(client, tmp_path, disk_b, "Mine"))
    assert moved.status_code == 202, moved.text
    done = finished(client, app, moved.json())
    new = disk_b / "Mine"
    assert done["phase"] == "done"
    assert done["kept"] == [{"path": str(old / "letter.txt"), "why": "not Recce's: it stays"}]
    assert f"--projects-dir {new}" in done["message"]
    assert sorted(p.name for p in old.iterdir()) == ["letter.txt"]
    assert client.get(f"{API}/catalogs").json()["catalogs"][0]["path"] == str(new)
    assert originals(client, pid) == before
    assert storage(client)["catalog"]["locations"]["caches"]["state"] == "ok"

    restarted, other = start(tmp_path)
    with other as c:
        listed = c.get(f"{API}/catalogs").json()["catalogs"]
        assert [r["path"] for r in listed] == [str(new)]
        assert c.get(f"{API}/projects").json()[0]["id"] == pid
    assert any(str(new) in w for w in restarted.state.catalogs.warnings)


def test_a_trashed_project_sharing_an_id_does_not_meet_the_live_one(
    client, app, tmp_path, disk_b, copying
):
    pid, _ = captured(client)
    before = originals(client, pid)
    archive = client.get(f"{API}/projects/{pid}/export").content
    assert client.delete(f"{API}/projects/{pid}", params={"confirm": "Room"}).status_code == 200
    back = client.post(f"{API}/projects/import-archive", files={"file": ("a.zip", archive)})
    assert back.status_code == 200 and back.json()["id"] == pid
    move = put(client, "originals", place(client, tmp_path, disk_b)).json()
    assert finished(client, app, move)["phase"] == "done"
    assert originals(client, pid) == before
    assert len(files(disk_b, "/images/")) == 6
    assert files(tmp_path / "projects", "/images/") == []


# Interrupted moves


def interrupted(tmp_path, disk_b, stops, phase, detail) -> tuple[str, str, dict, str]:
    """A location move of the photographs that died at a step; (project, run, before, move)."""
    app, client = start(tmp_path, stops)
    with client as c:
        pid, run = captured(c)
        before = originals(c, pid)
        stops.at, stops.crash = (phase, detail), True
        move = put(c, "originals", place(c, tmp_path, disk_b)).json()["id"]
        assert stops.held.wait(10)
        app.state.moves.wait(10)
    return pid, run, before, move


@pytest.mark.parametrize(
    ("phase", "detail"),
    [("copying", "after copy"), ("verifying", "before verify"), ("removing", "after remove")],
)
def test_an_interrupted_move_is_resumed_by_the_next_start(
    tmp_path, disk_b, copying, stops, phase, detail
):
    pid, _, before, move = interrupted(tmp_path, disk_b, stops, phase, detail)
    app, client = start(tmp_path)
    with client as c:
        found = storage(c)["move"]
        assert found["id"] == move and found["running"] is False
        # Usable meanwhile, at the old place or the new.
        assert originals(c, pid) == before
        assert put(c, "results", place(c, tmp_path, tmp_path, "r")).status_code == 409
        cat = open_catalog(c)
        assert c.delete(f"{API}/catalogs/{cat}").status_code == 409
        resumed = c.post(f"{API}/moves/{move}/resume")
        assert resumed.status_code == 202, resumed.text
        done = finished(c, app, resumed.json())
        assert done["phase"] == "done", done
        assert originals(c, pid) == before
        assert storage(c)["catalog"]["locations"]["originals"]["path"] == str(disk_b)
        assert files(tmp_path / "projects", "/images/") == []
        assert storage(c)["move"] is None


@pytest.mark.parametrize(
    ("phase", "detail"), [("copying", "after copy"), ("verifying", "before verify")]
)
def test_an_interrupted_move_can_be_discarded(tmp_path, disk_b, copying, stops, phase, detail):
    pid, _, before, move = interrupted(tmp_path, disk_b, stops, phase, detail)
    _, client = start(tmp_path)
    with client as c:
        resp = c.post(f"{API}/moves/{move}/discard")
        assert resp.status_code == 200, resp.text
        assert resp.json()["phase"] == "cancelled"
        assert originals(c, pid) == before and storage(c)["move"] is None
        assert files(disk_b) == []
        assert c.post(f"{API}/moves/{move}/resume").status_code == 409


def test_what_was_made_while_a_move_stood_is_moved_too(tmp_path, disk_b, copying, stops):
    pid, _, before, move = interrupted(tmp_path, disk_b, stops, "copying", "after copy")
    app, client = start(tmp_path)
    with client as c:
        # A run cannot be started now; a project can, and files can still appear in one.
        other = c.post(f"{API}/projects", json={"name": "Later"}).json()["id"]
        for name in ("Room", "Later"):
            images = tmp_path / "projects" / name / "runs" / "late" / "images"
            images.mkdir(parents=True)
            (images / "000007.png").write_bytes(name.encode())
        done = finished(c, app, c.post(f"{API}/moves/{move}/resume").json())
        assert done["phase"] == "done", done
        assert storage(c)["move"] is None
        assert originals(c, pid) == before | {"runs/late/images/000007.png": b"Room"}
        assert originals(c, other) == {"runs/late/images/000007.png": b"Later"}
        assert files(tmp_path / "projects", "/images/") == []
        assert len(files(disk_b, "/images/")) == 5


def test_a_live_log_in_the_new_place_is_not_taken_for_a_stale_one(tmp_path, disk_b, copying, stops):
    app, client = start(tmp_path, stops)
    with client as c:
        captured(c)
        # A database no request opens, as a preview's.
        folder = next((tmp_path / "projects").glob("*/recce")) / "reconstructions" / "rec-x"
        folder.mkdir(parents=True)
        with closing(sqlite3.connect(folder / "database.db")) as db:
            db.execute("create table t (x)")
        # The pointer switched; the process died before the journal said so.
        stops.at, stops.crash = ("switching", "after switch"), True
        move = move_catalog(c, place(c, tmp_path, disk_b)).json()["id"]
        assert stops.held.wait(10)
        app.state.moves.wait(10)
    app, client = start(tmp_path)
    live = next(disk_b.glob("*/recce/reconstructions/rec-x")) / "database.db-wal"
    with client as c:
        assert c.get(f"{API}/catalogs").json()["catalogs"][0]["path"] == str(disk_b)
        live.write_bytes(b"written since the switch")
        resumed = c.post(f"{API}/moves/{move}/resume")
        assert resumed.status_code == 202, resumed.text
        assert finished(c, app, resumed.json())["phase"] == "done"
        assert live.read_bytes() == b"written since the switch"


def test_a_move_caught_between_renames_is_put_back_before_any_catalog_opens(tmp_path, stops):
    app, client = start(tmp_path, stops)
    disk = tmp_path / "disk-b"
    with client as c:
        pid, _ = captured(c)
        before = originals(c, pid)
        stops.at, stops.crash = ("renaming", "after rename"), True
        move = move_catalog(c, place(c, tmp_path, tmp_path, "disk-b")).json()["id"]
        assert stops.held.wait(10)
        app.state.moves.wait(10)
    _, client = start(tmp_path)
    with client as c:
        found = c.get(f"{API}/moves/{move}").json()
        assert found["phase"] == "failed" and "back where it was" in found["error"]
        assert storage(c)["move"] is None and originals(c, pid) == before
        assert files(disk) == []


def test_an_interrupted_catalog_copy_is_resumed(tmp_path, disk_b, copying, stops):
    app, client = start(tmp_path, stops)
    with client as c:
        pid, _ = captured(c)
        before = originals(c, pid)
        stops.at, stops.crash = ("copying", "after copy"), True
        move = move_catalog(c, place(c, tmp_path, disk_b)).json()["id"]
        assert stops.held.wait(10)
        app.state.moves.wait(10)
    app, client = start(tmp_path)
    with client as c:
        assert originals(c, pid) == before
        done = finished(c, app, c.post(f"{API}/moves/{move}/resume").json())
        assert done["phase"] == "done", done
        assert originals(c, pid) == before
        assert c.get(f"{API}/catalogs").json()["catalogs"][0]["path"] == str(disk_b)
        assert not (tmp_path / "projects").exists()


def test_a_catalog_move_caught_at_the_switch_is_finished_at_start(tmp_path, disk_b, stops):
    app, client = start(tmp_path, stops)
    with client as c:
        pid, _ = captured(c)
        before = originals(c, pid)
        stops.at, stops.crash = ("switching", "after switch"), True
        move = move_catalog(c, place(c, tmp_path, disk_b)).json()["id"]
        assert stops.held.wait(10)
        app.state.moves.wait(10)
    _, client = start(tmp_path)
    with client as c:
        assert c.get(f"{API}/moves/{move}").json()["phase"] == "done"
        assert c.get(f"{API}/catalogs").json()["catalogs"][0]["path"] == str(disk_b)
        assert originals(c, pid) == before


# Confirming, deleting, clearing


def test_a_catalog_moved_by_hand_is_confirmed(client, tmp_path, disk_b):
    captured(client)
    made = client.post(f"{API}/catalogs", json={"name": "Trips"}).json()["catalogs"][-1]
    folder = Path(made["path"])
    layout.configure(folder, {"originals": disk_b})
    url = f"{API}/catalogs/{made['id']}/locations/originals/adopt"
    assert client.post(url, json={"confirm": str(folder)}).status_code == 409
    moved = folder.with_name("trips-moved")
    folder.rename(moved)
    client.delete(f"{API}/catalogs/{made['id']}")
    again = client.post(f"{API}/catalogs", json={"name": "Trips", "path": str(moved)}).json()
    cat = again["catalogs"][-1]["id"]
    row = client.get(f"{API}/storage", params={"catalog": cat}).json()["catalog"]["locations"]
    assert row["originals"]["state"] == "moved" and row["originals"]["owner"] == str(folder)
    url = f"{API}/catalogs/{cat}/locations/originals/adopt"
    assert client.post(url, json={"confirm": "no"}).status_code == 409
    resp = client.post(url, json={"confirm": str(folder)})
    assert resp.status_code == 200 and resp.json()["state"] == "ok"


def test_deleting_a_catalog_lists_every_folder_first(client, tmp_path, disk_b):
    made = client.post(f"{API}/catalogs", json={"name": "Trips"}).json()["catalogs"][-1]
    folder = Path(made["path"])
    layout.configure(folder, {"originals": disk_b})
    uid = layout.read_config(folder).uid
    (disk_b / uid / "prj-1").mkdir()
    (disk_b / uid / "prj-1" / "a.jpg").write_bytes(b"a" * 100)
    (disk_b / "mine.txt").write_text("not the catalog's")
    (folder / "letter.txt").write_text("mine")
    body = client.get(f"{API}/catalogs/{made['id']}/delete-preview").json()
    paths = {f["path"]: f for f in body["folders"]}
    assert set(paths) == {str(folder), str(disk_b / uid)}
    assert paths[str(disk_b / uid)]["bytes"] >= 100 and paths[str(folder)]["state"] == "ok"
    assert [e["path"] for e in body["left_behind"]] == [str(folder / "letter.txt")]
    url = f"{API}/catalogs/{made['id']}"
    gone = client.delete(url, params={"delete_files": True, "confirm": "Trips"}).json()
    assert [d["path"] for d in gone["deleted"]] == [str(disk_b / uid)]
    assert (disk_b / "mine.txt").is_file() and not (disk_b / uid).exists()
    assert sorted(p.name for p in folder.iterdir()) == ["letter.txt"]


def old(path: Path) -> None:
    stamp = time.time() - 3 * 24 * 3600
    for found in [*path.rglob("*"), path]:
        os.utime(found, (stamp, stamp))


def test_abandoned_staging_is_listed_and_cleared_by_the_person(client, app, tmp_path):
    pid, _ = captured(client)
    live = client.post(f"{API}/projects/{pid}/uploads", json={"device": "d"}).json()["run_id"]
    catalog = tmp_path / "projects"
    made = {
        ".uploads/upl-old/1-a.jpg": b"a" * 10,
        ".uploads/upl-broke/1-b.jpg": b"b" * 10,
        ".uploads/finished/upl-broke.json": b"{}",
        ".uploads/video-run1/f.jpg": b"c" * 10,
        ".exports/stale.zip": b"d" * 10,
        ".exports/new.zip": b"e",
        ".importing-x/a": b"f",
        ".creating-new/a": b"g",
        ".creating-old/a": b"h",
    }
    for name, data in made.items():
        (catalog / name).parent.mkdir(parents=True, exist_ok=True)
        (catalog / name).write_bytes(data)
    old(catalog / ".exports/stale.zip")
    old(catalog / ".creating-old")
    listed = storage(client)["catalog"]["staging"]
    found = {i["name"]: i for i in listed["items"]}
    assert {n: i["kind"] for n, i in found.items()} == {
        "upl-old": "upload",
        "upl-broke": "unimported",
        "video-run1": "video",
        "stale.zip": "export",
        ".importing-x": "leftover",
        ".creating-old": "leftover",
    }
    assert listed["bytes"] == sum(i["bytes"] for i in listed["items"]) and live not in found
    assert found["upl-old"]["bytes"] == 10 and found["upl-old"]["at"].endswith("Z")

    # While an import runs, what it reads is not listed.
    with app.state.runtime(app.state.store.get(pid)).import_lock:
        names = {i["name"] for i in storage(client)["catalog"]["staging"]["items"]}
        assert not names & {"upl-old", "upl-broke", "video-run1"}

    ids = [i["id"] for i in listed["items"]]
    ids += [f"caches:.uploads/{live}", "caches:.uploads/finished", "catalog:catalog.json"]
    resp = client.post(f"{API}/storage/staging/clear", json={"ids": ids})
    assert resp.json() == {"removed": 6, "bytes": listed["bytes"]}
    assert (catalog / ".uploads" / live).is_dir()
    assert (catalog / ".uploads/finished/upl-broke.json").is_file()
    assert (catalog / ".exports/new.zip").is_file() and (catalog / ".creating-new").is_dir()


def test_a_copy_of_a_catalog_clears_nothing_of_the_originals_staging(client, tmp_path, disk_b):
    made = client.post(f"{API}/catalogs", json={"name": "Trips"}).json()["catalogs"][-1]
    folder = Path(made["path"])
    layout.configure(folder, {"caches": disk_b})
    uid = layout.read_config(folder).uid
    (disk_b / uid / ".uploads" / "upl-x").mkdir(parents=True)
    copy = folder.with_name("trips-copy")
    shutil.copytree(folder, copy)
    cat = client.post(f"{API}/catalogs", json={"name": "Copy", "path": str(copy)}).json()
    cat = cat["catalogs"][-1]["id"]
    shown = client.get(f"{API}/storage", params={"catalog": cat}).json()["catalog"]
    assert shown["locations"]["caches"]["state"] == "copy" and shown["staging"]["items"] == []
    ids = {"ids": ["caches:.uploads/upl-x"]}
    resp = client.post(f"{API}/storage/staging/clear", params={"catalog": cat}, json=ids)
    assert resp.json()["removed"] == 0 and (disk_b / uid / ".uploads" / "upl-x").is_dir()


def test_the_journal_is_json_in_the_home(client, app, tmp_path, disk_b):
    captured(client)
    move = put(client, "originals", place(client, tmp_path, disk_b)).json()
    assert finished(client, app, move)["mode"] == "rename"
    journal = json.loads((tmp_path / "home/moves" / f"{move['id']}.json").read_text())
    assert journal["subject"]["kind"] == "originals"
