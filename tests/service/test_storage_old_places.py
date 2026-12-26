"""Old places of a catalog (ADR-0006): what is taken in is listed, and looking at one never holds
an answer up."""

import errno
import io
import json
import os
import shutil
import threading
import time

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from svc_helpers import AUTH, make_app, png_bytes
from test_storage import API, captured, finished, move_catalog, place, put, start
from test_storage_away import project_folder
from test_storage_recovery import AnyPhase, die_at
from test_storage_review import moved_originals
from test_storage_stuck import disk, old_copies

from recon import decode
from recon.project import Project, forgotten, inventory, library, mounts
from recon.service import app as app_mod
from recon.service import catalogs_api, moving, pending, taking
from recon.service.background import Background


@pytest.fixture
def copying(monkeypatch):
    monkeypatch.setattr(mounts, "same_device", lambda a, b: False)


def test_a_photograph_taken_in_is_listed_at_once_and_only_once(tmp_path):
    target = disk(tmp_path, "disk-b")
    app, client = start(tmp_path)
    with client as c:
        _pid, run = captured(c)
        room = project_folder(tmp_path / "projects")
        move = moved_originals(tmp_path, c, app, target)
        late = room / "runs" / run / "images" / "late.png"
        late.parent.mkdir(parents=True)
        late.write_bytes(png_bytes((200, 100, 50)))
        url = f"{API}/moves/{move}/old-copies/take-in"
        assert c.post(url).json() == {"taken": 1, "stayed": 0}

        photos = Project(room).photos(run)
        assert [p["name"] for p in photos][-1] == "late.png" and len(photos) == 4
        stored = Project(room).stored(run, photos[-1]["record"]["file"])
        assert stored.read_bytes() == png_bytes((200, 100, 50)) and not late.exists()
        assert stored.is_relative_to(target)
        assert c.post(url).json() == {"taken": 0, "stayed": 0}
        assert len(Project(room).photos(run)) == 4


def test_a_taken_in_photograph_overwrites_no_file_that_has_no_row(tmp_path):
    target = disk(tmp_path, "disk-b")
    app, client = start(tmp_path)
    with client as c:
        _pid, run = captured(c)
        room = project_folder(tmp_path / "projects")
        move = moved_originals(tmp_path, c, app, target)
        stray = Project(room).originals_dir(run) / "images" / "000004.png"
        stray.write_bytes(b"a file no row names")
        late = room / "runs" / run / "images" / "late.png"
        late.parent.mkdir(parents=True)
        late.write_bytes(png_bytes((1, 2, 3)))
        assert c.post(f"{API}/moves/{move}/old-copies/take-in").json()["taken"] == 1
        assert stray.read_bytes() == b"a file no row names"
        assert Project(room).photos(run)[-1]["record"]["file"] == "images/000005.png"


def test_a_project_made_in_an_old_place_is_taken_in_whole(tmp_path, copying):
    app = make_app(tmp_path / "elsewhere")
    with TestClient(app, headers=AUTH) as c:
        other_pid, _run = captured(c)
    made = project_folder(tmp_path / "elsewhere" / "projects")

    app, client = start(tmp_path)
    with client as c:
        pid, _run = captured(c)
        old = tmp_path / "projects"
        where = place(c, tmp_path, disk(tmp_path, "disk-a"), "moved")
        move = move_catalog(c, where).json()
        assert finished(c, app, move)["phase"] == "done"
        shutil.copytree(made, old / made.name)  # the same folder name, another project
        [item] = old_copies(c)
        assert item["takeable"] == item["files"]
        url = f"{API}/moves/{move['id']}/old-copies/take-in"
        got = c.post(url)
        assert got.status_code == 200 and got.json()["stayed"] == 0, got.text

        listed = {p["id"] for p in c.get(f"{API}/projects").json()}
        assert listed == {pid, other_pid}
        now = tmp_path / "disk-a" / "moved"
        [taken] = [p for p in now.iterdir() if (p / "recce").is_dir() and p.name != made.name]
        assert Project(taken).id == other_pid and len(Project(taken).photos()) == 3
        assert all(Project(taken).stored(p["run"], p["record"]["file"]).is_file()
                   for p in Project(taken).photos())  # fmt: skip
        assert not (old / made.name).exists() and old_copies(c) == []
        assert c.post(url).json() == {"taken": 0, "stayed": 0}
        assert {p["id"] for p in c.get(f"{API}/projects").json()} == listed


def asked(client, path: str) -> tuple[dict, float]:
    began = time.monotonic()
    answer = client.get(f"{API}{path}")
    assert answer.status_code == 200, answer.text
    return answer.json(), time.monotonic() - began


@pytest.fixture
def left_behind(tmp_path):
    """A Studio with a late file in an old place."""
    app, client = start(tmp_path)
    with client as c:
        _pid, run = captured(c)
        room = project_folder(tmp_path / "projects")
        moved_originals(tmp_path, c, app, disk(tmp_path, "disk-b"))
        late = room / "runs" / run / "images" / "late.jpg"
        late.parent.mkdir(parents=True)
        late.write_bytes(b"late")
        yield c, c.get(f"{API}/catalogs").json()["open"], late


def test_an_old_place_that_does_not_answer_holds_nothing_up(left_behind, monkeypatch):
    client, cat, late = left_behind
    release = threading.Event()
    walk = moving._files_in

    def asleep(root):
        release.wait(5)
        return walk(root)

    monkeypatch.setattr(moving, "_files_in", asleep)
    monkeypatch.setattr(moving, "LOOK_WAIT_S", 0.05, raising=False)
    url = f"/catalogs/{cat}/old-copies"
    said, took = asked(client, url)
    assert took < 2 and said["items"] == [] and len(said["measuring"]) == 1, (took, said)
    monkeypatch.setattr(moving, "UNREACHABLE_S", 0.0)
    said, took = asked(client, url)
    assert took < 2 and len(said["unreachable"]) == 1 and "measuring" not in said
    monkeypatch.setattr(moving, "UNREACHABLE_S", 60.0)
    release.set()
    monkeypatch.setattr(moving, "LOOK_WAIT_S", 5.0)
    said, _ = asked(client, url)
    assert said["items"][0]["paths"] == [str(late)] and set(said) == {"items"}


def test_an_old_place_that_fails_is_said_to_be_unreachable(left_behind, monkeypatch):
    client, cat, _late = left_behind

    def gone(root):
        raise OSError(errno.ENOTCONN, os.strerror(errno.ENOTCONN), str(root))

    monkeypatch.setattr(moving, "_files_in", gone)
    said, _ = asked(client, f"/catalogs/{cat}/old-copies")
    assert said["items"] == [] and len(said["unreachable"]) == 1


def test_a_forgotten_disk_that_does_not_answer_holds_storage_up_no_longer(tmp_path, monkeypatch):
    release = threading.Event()

    def asleep(catalog, projects):
        release.wait(5)
        return []

    monkeypatch.setattr(forgotten, "waiting", lambda catalog: [{}])
    monkeypatch.setattr(forgotten, "returned", asleep)
    monkeypatch.setattr(catalogs_api, "SIZE_WAIT_S", 0.05)
    _app, client = start(tmp_path)
    with client as c:
        said, took = asked(c, "/storage")
        assert took < 2 and said["catalog"]["forgotten_state"] == "measuring", took
        release.set()
        monkeypatch.setattr(catalogs_api, "SIZE_WAIT_S", 5.0)
        said, _ = asked(c, "/storage")
        assert said["catalog"]["forgotten"] == [] and "forgotten_state" not in said["catalog"]


@pytest.fixture
def moved_catalog(tmp_path, copying):
    """A Studio whose catalog moved, a project made elsewhere, and the old folder's path."""
    app = make_app(tmp_path / "elsewhere")
    with TestClient(app, headers=AUTH) as c:
        captured(c, name="Other")
    made = project_folder(tmp_path / "elsewhere" / "projects")
    app, client = start(tmp_path)
    with client as c:
        captured(c)
        where = place(c, tmp_path, disk(tmp_path, "disk-a"), "moved")
        move = move_catalog(c, where).json()
        assert finished(c, app, move)["phase"] == "done"
        old = tmp_path / "projects"
        old.mkdir(exist_ok=True)
        yield c, f"{API}/moves/{move['id']}/old-copies/take-in", made, old


def tree(folder) -> dict:
    return {
        p.relative_to(folder).as_posix(): p.read_bytes()
        for p in sorted(folder.rglob("*"))
        if p.is_file()
    }


def names(client) -> list[str]:
    return sorted(p["name"] for p in client.get(f"{API}/projects").json())


def test_a_linked_folder_in_an_old_place_is_not_followed(moved_catalog, tmp_path):
    client, url, made, old = moved_catalog
    outside = tmp_path / "outside"
    shutil.copytree(made, outside)
    before = tree(outside)
    (old / "Linked").symlink_to(outside)
    assert client.post(url).json()["taken"] == 0
    assert tree(outside) == before and names(client) == ["Room"]
    assert not taking.take_project(old / "Linked", tmp_path / "into")
    assert tree(outside) == before and not (tmp_path / "into").exists()


@pytest.mark.parametrize("name", [pending.IMPORTS, pending.CAPTURE])
def test_a_folder_another_studio_holds_is_not_taken(moved_catalog, name):
    client, url, made, old = moved_catalog
    shutil.copytree(made, old / "Made")
    theirs = pending.Locks(name)
    assert theirs.hold(old)
    before = tree(old)
    got = client.post(url)
    assert got.status_code == 409 and "another Studio" in got.json()["detail"], got.text
    assert tree(old) == before and names(client) == ["Room"]
    theirs.release()
    assert client.post(url).json()["stayed"] == 0
    assert names(client) == ["Other", "Room"]


def test_a_file_that_only_looks_like_a_database_does_not_hold_a_project_back(
    moved_catalog, tmp_path
):
    client, url, made, old = moved_catalog
    shutil.copytree(made, old / "Made")
    (old / "Made" / "Thumbs.db").write_bytes(b"\xd0\xcf\x11\xe0 not a database")
    assert client.post(url).json()["stayed"] == 0
    assert names(client) == ["Other", "Room"]
    taken = tmp_path / "disk-a" / "moved" / "Made"
    assert (taken / "Thumbs.db").read_bytes() == b"\xd0\xcf\x11\xe0 not a database"


def jpeg() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (64, 48), (90, 10, 10)).save(buf, format="JPEG")
    return buf.getvalue()


@pytest.fixture
def late_run(tmp_path):
    """Two photographs late in the folder of a run the project does not have."""
    app, client = start(tmp_path)
    with client as c:
        _pid, _run = captured(c)
        room = project_folder(tmp_path / "projects")
        move = moved_originals(tmp_path, c, app, disk(tmp_path, "disk-b"))
        images = room / "runs" / "run-late" / "images"
        images.mkdir(parents=True)
        (images / "a.png").write_bytes(png_bytes((5, 5, 5)))
        (images / "b.jpg").write_bytes(jpeg())
        yield c, f"{API}/moves/{move}/old-copies/take-in", room, images


def ended(room) -> dict:
    project = Project(room)
    assert "run-late" not in project.open_runs()
    return json.loads((project.run_dir("run-late") / "manifest.json").read_text())


def test_a_run_made_by_take_in_is_ended_from_all_its_photographs(late_run):
    client, url, room, _images = late_run
    assert client.post(url).json() == {"taken": 2, "stayed": 0}
    assert ended(room)["lossy"] is True
    assert len(Project(room).photos("run-late")) == 2


@pytest.mark.parametrize("where", ["store_photo", "_flush_folders"])
def test_a_take_in_that_fails_midway_ends_its_run_and_can_be_made_again(
    late_run, monkeypatch, where
):
    client, url, room, images = late_run
    real, calls = getattr(Project, where), []

    def once(self, *args, **kwargs):
        calls.append(1)
        if len(calls) == 2:
            raise OSError(errno.ENOSPC, "no room", "disk")
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Project, where, once)
    assert client.post(url).status_code == 422
    assert ended(room)["lossy"] is False and (images / "b.jpg").is_file()
    stored = Project(room).originals_dir("run-late") / "images"
    assert [p.name for p in stored.iterdir()] == ["000001.png"], "no file without a row"
    assert client.post(url).json() == {"taken": 1, "stayed": 0}
    assert ended(room)["lossy"] is True and len(Project(room).photos("run-late")) == 2


@pytest.mark.parametrize("name", ["000005.png", "late.png"])
def test_a_deleted_photographs_number_is_not_given_to_one_taken_in(tmp_path, name):
    app, client = start(tmp_path)
    with client as c:
        _pid, run = captured(c)
        room = project_folder(tmp_path / "projects")
        move = moved_originals(tmp_path, c, app, disk(tmp_path, "disk-b"))
        with Project(room).db() as conn:
            gone = inventory.row("000005.png", "image", "dropped")
            inventory.put(conn, library.CULL, run, [gone])
        late = room / "runs" / run / "images" / name
        late.parent.mkdir(parents=True)
        late.write_bytes(png_bytes((8, 8, 8)))
        assert c.post(f"{API}/moves/{move}/old-copies/take-in").json()["taken"] == 1
        assert Project(room).photos(run)[-1]["record"]["file"] == "images/000006.png"


def test_a_change_never_starts_a_second_walker_beside_one_still_at_work():
    looks, release, begun = Background("test"), threading.Event(), []

    def work():
        begun.append(threading.current_thread())
        number = len(begun)
        if number == 1:
            release.wait(10)
        return number

    assert looks.get("k", work, time.monotonic()) is None
    for _ in range(3):
        looks.clear()
        assert looks.get("k", work, time.monotonic()) is None
    assert len(begun) == 1
    release.set()
    assert looks.get("k", work, time.monotonic() + 10) in (2, 3)
    assert begun[1] is begun[0], "the stale walk is made again on the same thread"


@pytest.mark.parametrize("kind", ["originals", "catalog"])
def test_the_moves_of_a_catalog_are_still_its_own_after_a_damaged_list(tmp_path, copying, kind):
    app, client = start(tmp_path)
    with client as c:
        _pid, run = captured(c)
        room = project_folder(tmp_path / "projects")
        was = c.get(f"{API}/catalogs").json()["open"]
        if kind == "originals":
            move = moved_originals(tmp_path, c, app, disk(tmp_path, "disk-b"))
        else:
            where = place(c, tmp_path, disk(tmp_path, "shelf"), "projects-2")
            moved = move_catalog(c, where).json()
            assert finished(c, app, moved)["phase"] == "done"
            move = moved["id"]
    (tmp_path / "home" / "catalogs.json").write_bytes(b"{")
    app, client = start(tmp_path)
    with client as c:
        if kind == "catalog":  # found where it was moved to, and added by the person
            body = {"name": "Back", "path": str(tmp_path / "shelf" / "projects-2")}
            listed = c.post(f"{API}/catalogs", json=body).json()["catalogs"]
            assert [x["id"] for x in listed][-1] == was
        else:
            assert c.get(f"{API}/catalogs").json()["open"] == was
            late = room / "runs" / run / "images" / "late.jpg"
            late.parent.mkdir(parents=True)
            late.write_bytes(b"late")
            assert [i["move"] for i in old_copies(c)] == [move]


def test_an_interrupted_move_can_be_resumed_after_a_damaged_list(tmp_path, copying):
    stops = AnyPhase()
    app, client = start(tmp_path, stops)
    with client as c:
        captured(c)
        was = c.get(f"{API}/catalogs").json()["open"]
        where = place(c, tmp_path, disk(tmp_path, "disk-b"))
        move = die_at(app, stops, "verifying", "after verify", lambda: put(c, "originals", where))
    (tmp_path / "home" / "catalogs.json").write_bytes(b"{")
    app, client = start(tmp_path)
    with client as c:
        assert c.get(f"{API}/catalogs").json()["open"] == was
        got = c.post(f"{API}/moves/{move}/resume")
        assert got.status_code == 202, got.text
        assert finished(c, app, got.json())["phase"] == "done"


def late_photograph(tmp_path, c, app, name="late.png", run=None):
    """A catalog whose originals moved, and a file that arrived in the old place since."""
    _pid, made = captured(c)
    room = project_folder(tmp_path / "projects")
    move = moved_originals(tmp_path, c, app, disk(tmp_path, "disk-b"))
    late = room / "runs" / (run or made) / "images" / name
    late.parent.mkdir(parents=True, exist_ok=True)
    late.write_bytes(png_bytes((200, 100, 50)))
    return room, run or made, late, f"{API}/moves/{move}/old-copies/take-in"


def writes_on(path, real):
    """`real`, after which the file at `path` has had more written into it, once."""
    done = []

    def then(*args, **kwargs):
        found = real(*args, **kwargs)
        if not done:
            done.append(True)
            with path.open("ab") as out:
                out.write(b"the rest of the copy")
        return found

    return then


@pytest.mark.parametrize("run_of", [None, "run-late"])
@pytest.mark.parametrize("when", ["read", "stored"])
def test_a_file_still_being_written_is_not_removed_nor_kept_cut_short(
    tmp_path, monkeypatch, when, run_of
):
    app, client = start(tmp_path)
    with client as c:
        room, run, late, url = late_photograph(tmp_path, c, app, run=run_of)
        whole = late.read_bytes() + b"the rest of the copy"
        held = Project(room).photos()
        with monkeypatch.context() as m:
            if when == "read":
                m.setattr(taking, "_record", writes_on(late, taking._record))
            else:
                m.setattr(Project, "store_photo", writes_on(late, Project.store_photo))
            said = c.post(url).json()
        assert (said["taken"], said["stayed"]) == (0, 1)
        [why] = said["why"]
        assert why["path"] == str(late) and "changed" in why["why"]
        assert late.read_bytes() == whole
        project = Project(room)
        assert [p["sha256"] for p in project.photos()] == [p["sha256"] for p in held]
        images = project.originals_dir(run) / "images"
        stored = {p["record"]["file"].split("/")[1] for p in project.photos(run)}
        assert {p.name for p in images.glob("*")} == stored, "no file without a row"
        assert c.post(url).json() == {"taken": 1, "stayed": 0}
        assert Project(room).stored(run, Project(room).photos(run)[-1]["record"]["file"]).is_file()


def test_a_copy_already_held_is_not_removed_once_it_has_changed(tmp_path, monkeypatch):
    app, client = start(tmp_path)
    with client as c:
        room, run, late, url = late_photograph(tmp_path, c, app)
        assert c.post(url).json()["taken"] == 1
        late.parent.mkdir(parents=True, exist_ok=True)
        late.write_bytes(png_bytes((200, 100, 50)))
        monkeypatch.setattr(taking, "_held", writes_on(late, taking._held))
        assert c.post(url).json()["taken"] == 0
        assert late.read_bytes().endswith(b"the rest of the copy")
        assert len(Project(room).photos(run)) == 4


@pytest.mark.parametrize("fault", [decode.DecodeTimeoutError, decode.DecodeCrashError])
def test_a_photograph_the_decoder_could_not_get_through_stays(tmp_path, monkeypatch, fault):
    app, client = start(tmp_path)
    with client as c:
        room, run, late, url = late_photograph(tmp_path, c, app)
        with monkeypatch.context() as m:
            m.setattr(app_mod, "photograph_header", raises(fault("the decoder gave up")))
            said = c.post(url).json()
        assert (said["taken"], said["stayed"]) == (0, 1)
        assert said["why"] == [{"path": str(late), "why": "the decoder gave up"}]
        assert late.is_file()
        assert not (Project(room).originals_dir(run) / "images" / "late.png").exists()
        assert c.post(url).json() == {"taken": 1, "stayed": 0}


def raises(exc):
    def fail(*_args, **_kwargs):
        raise exc

    return fail


@pytest.mark.parametrize("name", ["bad.png", "bad.txt"])
def test_one_file_that_cannot_be_read_holds_nothing_else_up(tmp_path, monkeypatch, name):
    app, client = start(tmp_path)
    with client as c:
        room, run, late, url = late_photograph(tmp_path, c, app)
        bad = late.with_name(name)
        bad.write_bytes(png_bytes((3, 3, 3)) if name.endswith(".png") else b"field notes")
        no = PermissionError(errno.EACCES, "Permission denied")
        header, copy_in = app_mod.photograph_header, forgotten.copy_in

        def unreadable(real):
            def then(path, *args):
                if path == bad:
                    raise no
                return real(path, *args)

            return then

        if name.endswith(".png"):
            monkeypatch.setattr(app_mod, "photograph_header", unreadable(header))
        else:
            monkeypatch.setattr(forgotten, "copy_in", unreadable(copy_in))
        answer = c.post(url)
        assert answer.status_code == 200, answer.text
        assert (answer.json()["taken"], answer.json()["stayed"]) == (1, 1)
        assert answer.json()["why"] == [{"path": str(bad), "why": "Permission denied"}]
        assert bad.is_file() and not late.exists() and len(Project(room).photos(run)) == 4


@pytest.mark.parametrize("run_of", [None, "run-late"])
def test_a_photograph_with_depth_maps_stays_with_them(tmp_path, run_of):
    app, client = start(tmp_path)
    with client as c:
        room, run, late, url = late_photograph(tmp_path, c, app, "000001.png", run_of or "run-b")
        maps = [late.parents[1] / role / "000001.png" for role in ("depth", "confidence")]
        for path in maps:
            path.parent.mkdir(parents=True)
            path.write_bytes(png_bytes((9, 9, 9)))
        said = c.post(url).json()
        assert (said["taken"], said["stayed"]) == (0, 3)
        assert {w["path"] for w in said["why"]} == {str(p) for p in (late, *maps)}
        assert all(p.is_file() for p in (late, *maps))
        originals = Project(room).originals_dir(run)
        assert not originals.exists() or not [p for p in originals.rglob("*") if p.is_file()]


def test_a_depth_map_no_photograph_names_stays_where_it_is(tmp_path):
    """The number may be another photograph's here: moved, it would read as that one's depth."""
    app, client = start(tmp_path)
    with client as c:
        _room, _run, late, url = late_photograph(tmp_path, c, app)
        stray = late.parents[1] / "depth" / "000009.png"
        stray.parent.mkdir(exist_ok=True)
        stray.write_bytes(png_bytes((9, 9, 9)))
        said = c.post(url).json()
        assert (said["taken"], said["stayed"]) == (1, 1) and stray.is_file()
