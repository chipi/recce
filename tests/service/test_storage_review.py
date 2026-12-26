"""What the third review of the storage moves found (ADR-0006), one test each."""

import os
import shutil
import threading
import time
from pathlib import Path

import pytest
from test_storage import API, captured, finished, move_catalog, place, put, start
from test_storage_away import project_folder, set_aside
from test_storage_recovery import AnyPhase, Crash, die_at
from test_storage_stuck import disk, files_on, old_copies

from recon.project import Project, layout, library, mounts, moves
from recon.service import moving


@pytest.fixture
def copying(monkeypatch):
    monkeypatch.setattr(mounts, "same_device", lambda a, b: False)


@pytest.fixture
def stops():
    return AnyPhase()


def only_catalog(client) -> str:
    return client.get(f"{API}/catalogs").json()["catalogs"][0]["id"]


def removed_all_that_is_offered(client, cat: str) -> None:
    listed = client.get(f"{API}/catalogs/{cat}/old-copies")
    for item in listed.json().get("items", []):
        if item["removable"]:
            url = f"{API}/moves/{item['move']}/old-copies/remove"
            client.post(url, json={"confirm": "Default"})


# S2


def originals_move_dies(tmp_path, stops, phase="verifying", detail="after verify"):
    a, b = disk(tmp_path, "disk-a"), disk(tmp_path, "disk-b")
    app, client = start(tmp_path, stops)
    with client as c:
        captured(c)
        assert (
            finished(c, app, put(c, "originals", place(c, tmp_path, a)).json())["phase"] == "done"
        )
        move = die_at(app, stops, phase, detail, lambda: put(c, "originals", place(c, tmp_path, b)))
    return a, b, move


def test_a_refused_removal_leaves_the_move_and_the_originals(tmp_path, stops, copying):
    a, _, move = originals_move_dies(tmp_path, stops)
    before = files_on(a)
    (tmp_path / "projects").rename(tmp_path / "gone")
    _app, client = start(tmp_path)
    with client as c:
        cat = only_catalog(c)
        assert c.delete(f"{API}/catalogs/{cat}").status_code == 409
        assert c.get(f"{API}/moves/{move}").json()["phase"] == "verifying", "not forgotten"
        removed_all_that_is_offered(c, cat)
    assert files_on(a) == before


def test_nothing_is_spare_while_the_catalogs_record_cannot_be_seen(tmp_path, stops, copying):
    a, _, _move = originals_move_dies(tmp_path, stops)
    before = files_on(a)
    (tmp_path / "projects").rename(tmp_path / "gone")
    _app, client = start(tmp_path)
    with client as c:
        for journal in (tmp_path / "home" / "moves").glob("*.json"):
            text = journal.read_text().replace('"phase": "verifying"', '"phase": "abandoned"')
            journal.write_text(text.replace('"phase":"verifying"', '"phase":"abandoned"'))
        assert old_copies(c) == [] or not any(i["removable"] for i in old_copies(c))
        removed_all_that_is_offered(c, only_catalog(c))
    assert files_on(a) == before


def test_a_move_forgotten_with_its_catalog_offers_nothing(tmp_path, stops, copying):
    _a, _b, move = originals_move_dies(tmp_path, stops)
    app, client = start(tmp_path)
    with client as c:
        first = only_catalog(c)
        made = c.post(f"{API}/catalogs", json={"name": "Spare", "path": str(tmp_path / "spare")})
        c.post(f"{API}/catalogs/{made.json()['catalogs'][1]['id']}/open").raise_for_status()
        (tmp_path / "projects").rename(tmp_path / "gone")
        assert c.delete(f"{API}/catalogs/{first}").status_code == 200
    journal = app.state.moves._journal(move)
    assert journal["phase"] == "abandoned" and journal["dismissed"]


# S3


def half_renamed_and_gone(tmp_path, stops):
    ssd = disk(tmp_path, "disk-a")
    app, client = start(tmp_path, stops)
    with client as c:
        _pid, run = captured(c)
        set_aside(tmp_path / "projects", run)
        made = c.post(f"{API}/catalogs", json={"name": "Spare", "path": str(tmp_path / "spare")})
        first, spare = (x["id"] for x in made.json()["catalogs"][:2])
        one = place(c, tmp_path, ssd, "one")
        assert finished(c, app, put(c, "originals", one).json())["phase"] == "done"
        two = place(c, tmp_path, ssd, "two")
        move = die_at(app, stops, "renaming", "after rename", lambda: put(c, "originals", two))
    (tmp_path / "projects").rename(tmp_path / "gone")
    ssd.rename(tmp_path / "gone-a")
    return ssd, move, first, spare


def test_a_half_renamed_move_is_not_forgotten_by_accident(tmp_path, stops):
    _ssd, _move, first, spare = half_renamed_and_gone(tmp_path, stops)
    _app, client = start(tmp_path)
    with client as c:
        c.post(f"{API}/catalogs/{spare}/open").raise_for_status()
        refused = c.delete(f"{API}/catalogs/{first}")
        assert refused.status_code == 409 and "connect" in refused.json()["detail"]
        assert len(c.get(f"{API}/catalogs").json()["catalogs"]) == 2


@pytest.mark.parametrize("restart", [False, True])
def test_a_half_renamed_move_given_up_comes_back_with_its_catalog(tmp_path, stops, restart):
    ssd, move, first, spare = half_renamed_and_gone(tmp_path, stops)
    app, client = start(tmp_path)
    with client as c:
        c.post(f"{API}/catalogs/{spare}/open").raise_for_status()
        got = c.delete(f"{API}/catalogs/{first}", params={"give_up_move": True})
        assert got.status_code == 200, got.text
        (tmp_path / "gone").rename(tmp_path / "projects")
        (tmp_path / "gone-a").rename(ssd)
        if restart:
            c.__exit__(None, None, None)
            app, c = start(tmp_path)
            c.__enter__()

        def listed() -> dict | None:
            rows = c.get(f"{API}/catalogs").json()["catalogs"]
            return next((x for x in rows if x["path"] == str(tmp_path / "projects")), None)

        if listed() is None:  # a start lists its own projects folder again by itself
            body = {"name": "Back", "path": str(tmp_path / "projects")}
            made = c.post(f"{API}/catalogs", json=body)
            assert made.status_code == 200, made.text
        back = listed()
        c.post(f"{API}/catalogs/{back['id']}/open").raise_for_status()
        row = next(x for x in c.get(f"{API}/catalogs").json()["catalogs"] if x["id"] == back["id"])
        status = app.state.moves._journal(move)
        if row["move"] is None:  # recovered at the start: everything is where it was
            assert status["phase"] == "failed" and status["rolled_back"]
        else:
            resumed = c.post(f"{API}/moves/{move}/resume")
            assert resumed.status_code == 202, resumed.text
            assert finished(c, app, resumed.json())["rolled_back"]
        where = layout.read_config(tmp_path / "projects").locations["originals"]
        assert where == ssd / "one"
        assert not [p for p in (ssd / "two").rglob("*") if p.is_file() and p.suffix != ".json"]
        assert list((ssd / "one").rglob("broken.jpg"))


# S4


def test_with_the_catalog_away_only_its_folder_is_missing(tmp_path, stops, copying):
    _, _, move = originals_move_dies(tmp_path, stops, "removing", "")
    (tmp_path / "projects").rename(tmp_path / "gone")
    _app, client = start(tmp_path)
    with client as c:
        said = c.get(f"{API}/moves/{move}").json()
        assert said["missing"] == [str(tmp_path / "projects")]


# S5


def test_a_move_that_stopped_offers_resume_at_every_moment(tmp_path, stops, copying):
    target = disk(tmp_path, "disk-b")
    app, client = start(tmp_path, stops)
    with client as c:
        captured(c)
        host, seen = app.state.moves.host, []
        real = host.reopen
        entered, release = threading.Event(), threading.Event()

        def reopen(catalog_id):
            seen.append(app.state.moves.get(move_id[0]))
            entered.set()
            release.wait(10)
            real(catalog_id)

        move_id = [None]
        host.reopen = reopen
        stops.at, stops.crash = ("copying", "after copy"), True
        move_id[0] = put(c, "originals", place(c, tmp_path, target)).json()["id"]
        assert entered.wait(10)
        polled = c.get(f"{API}/moves/{move_id[0]}").json()
        release.set()
        app.state.moves.wait(10)
        host.reopen = real
        for said in (*seen, polled):
            assert said["running"] or "resume" in said["actions"], said["actions"]
        after = c.get(f"{API}/moves/{move_id[0]}").json()
        assert not after["running"] and "resume" in after["actions"]


# S6


def test_a_part_file_on_a_disk_that_was_away_is_listed_and_goes(
    tmp_path, stops, copying, monkeypatch
):
    target = disk(tmp_path, "disk-b")
    app, client = start(tmp_path, stops)
    with client as c:
        captured(c)
        real = moves._copy_bytes

        def cut_short(source, part, progress):
            part.write_bytes(b"half")
            raise Crash("pulled")

        monkeypatch.setattr(moves, "_copy_bytes", cut_short)
        move = put(c, "originals", place(c, tmp_path, target)).json()["id"]
        app.state.moves.wait(10)
        monkeypatch.setattr(moves, "_copy_bytes", real)
        assert list(target.rglob("*.recce-part"))
        target.rename(tmp_path / "gone")
        assert c.post(f"{API}/moves/{move}/discard").status_code == 200
        (tmp_path / "gone").rename(target)
        [item] = [i for i in old_copies(c) if i["removable"]]
        url = f"{API}/moves/{item['move']}/old-copies/remove"
        assert c.post(url, json={"confirm": "Default"}).status_code == 200
        assert not list(target.rglob("*.recce-part"))
        again = put(c, "originals", place(c, tmp_path, target))
        assert again.status_code == 202, again.text
        assert finished(c, app, again.json())["phase"] == "done"


# S7


@pytest.mark.parametrize("gone", ["originals", "results", "caches"])
def test_a_catalog_switch_writes_every_marker_or_none(tmp_path, gone):
    catalog = tmp_path / "projects"
    catalog.mkdir()
    places = {kind: disk(tmp_path, kind) for kind in layout.KINDS}
    layout.configure(catalog, places)
    uid = layout.read_config(catalog).uid
    (places[gone] / uid / layout.MARKER).unlink()
    markers = [places[k] / uid / layout.MARKER for k in layout.KINDS if k != gone]
    before = [m.read_bytes() for m in markers]
    new = tmp_path / "moved"
    shutil.copytree(catalog, new)
    with pytest.raises(moves.MoveRefused):
        moving._write_markers(new, new)
    assert [m.read_bytes() for m in markers] == before


# S8


def test_a_cancel_renames_nothing_back_onto_another_disk(tmp_path, monkeypatch):
    source, target, journals = tmp_path / "from", tmp_path / "to", tmp_path / "journals"
    source.mkdir()
    (source / "a.bin").write_bytes(b"a")
    (source / "b.bin").write_bytes(b"b")
    disks = {"other": False}

    def table():
        point = os.path.realpath(target) if disks["other"] else os.path.realpath(tmp_path)
        entry = {"fs_type": "apfs", "source": "x", "local": True}
        return [{"mount_point": "/", **entry}, {"mount_point": point, **entry}]

    monkeypatch.setattr(mounts, "mount_table", table)

    def checkpoint(phase, detail):
        if detail == "after rename a.bin":
            disks["other"] = True
            move.cancel()

    move = moves.Move.create(
        [moves.Pair(source, target, ("a.bin", "b.bin"))],
        journals,
        kind="originals",
        subject={},
        switch=lambda: None,
        is_switched=lambda: False,
        checkpoint=checkpoint,
    )
    status = move.run()
    assert (target / "a.bin").is_file(), "renamed back without looking at the disk"
    assert status["phase"] != "cancelled" and "disk" in status["error"]


# S9


def moved_off_with_a_file_left(tmp_path, client, run, data: bytes) -> tuple[Path, Path]:
    away = disk(tmp_path, "disk-a")
    layout.configure(tmp_path / "projects", {"originals": away})
    left = project_folder(tmp_path / "projects") / "runs" / run / "unreadable" / "left.jpg"
    left.parent.mkdir(parents=True, exist_ok=True)
    left.write_bytes(data)
    return away, left


def test_a_set_aside_file_that_cannot_be_gathered_does_not_close_the_project(tmp_path, monkeypatch):
    _app, client = start(tmp_path)
    with client as c:
        _pid, run = captured(c)
        _, left = moved_off_with_a_file_left(tmp_path, c, run, b"the only copy")

        def full(*args, **kw):
            raise OSError(28, "No space left on device")

        monkeypatch.setattr(library.shutil, "copy2", full)
        project = Project(project_folder(tmp_path / "projects"))
        assert library.repair(project) is False
        assert left.read_bytes() == b"the only copy"


def test_a_differing_file_of_the_same_name_is_listed_with_the_set_aside(tmp_path):
    _app, client = start(tmp_path)
    with client as c:
        pid, run = captured(c)
        _away, left = moved_off_with_a_file_left(tmp_path, c, run, b"the project's")
        project = Project(project_folder(tmp_path / "projects"))
        there = project.originals_dir(run) / "unreadable" / "left.jpg"
        there.parent.mkdir(parents=True)
        there.write_bytes(b"another")
        library.repair(project)
        assert there.read_bytes() == b"another" and not left.exists()
        listed = c.get(f"{API}/projects/{pid}/set-aside")
        assert listed.status_code == 200, listed.text
        items = listed.json()["items"]
        assert [Path(i["path"]).read_bytes() for i in items] == [b"the project's"]
        library.repair(project)
        assert len(c.get(f"{API}/projects/{pid}/set-aside").json()["items"]) == 1


# What the widened model found


@pytest.mark.parametrize("stays", [False, True])
def test_a_disk_pulled_while_it_is_copied_to_gets_no_folder_and_no_switch(
    tmp_path, copying, monkeypatch, stays
):
    target = disk(tmp_path, "disk-b")
    real_table = mounts.mount_table

    def table():
        entry = {"fs_type": "apfs", "source": "x", "local": True}
        held = [] if not target.exists() or (target / "placeholder").exists() else [target]
        return real_table() + [{"mount_point": os.path.realpath(d), **entry} for d in held]

    monkeypatch.setattr(mounts, "mount_table", table)
    copied = []

    def checkpoint(phase, detail):
        if phase == "copying" and detail.startswith("after copy") and not copied:
            copied.append(detail)
            target.rename(tmp_path / "pulled")
            if stays:  # the mount point stays behind, empty
                target.mkdir()
                (target / "placeholder").touch()

    app, client = start(tmp_path, checkpoint)
    with client as c:
        captured(c)
        move = put(c, "originals", place(c, tmp_path, target)).json()["id"]
        app.state.moves.wait(10)
        assert copied
        written = [p for p in target.rglob("*") if p.name != "placeholder"] if stays else []
        assert stays or not target.exists(), "a folder was made where the disk was"
        assert not [p for p in written if p.is_file()] or stays
        assert layout.read_config(tmp_path / "projects").locations == {}, "switched to it"
        assert c.get(f"{API}/moves/{move}").json()["phase"] != "done"


def test_a_move_pressed_on_a_read_only_disk_is_refused_in_words(tmp_path, stops, copying):
    _a, _, move = originals_move_dies(tmp_path, stops)
    _app, client = start(tmp_path)
    catalog = tmp_path / "projects"
    folders = [Path(f) for f, _, _ in os.walk(catalog)]
    with client as c:
        for folder in folders:
            folder.chmod(0o555)
        files = [p for p in catalog.rglob("*") if p.is_file()]
        for path in files:
            path.chmod(0o444)
        try:
            got = c.post(f"{API}/moves/{move}/resume")
            assert got.status_code in (409, 422), got.text
        finally:
            for folder in folders:
                folder.chmod(0o755)
            for path in files:
                path.chmod(0o644)


def test_a_catalog_move_is_discarded_while_a_location_disk_is_away(tmp_path, stops, copying):
    photographs, target = disk(tmp_path, "disk-a"), disk(tmp_path, "disk-b")
    app, client = start(tmp_path, stops)
    with client as c:
        captured(c)
        layout.configure(tmp_path / "projects", {"originals": photographs})
        where = place(c, tmp_path, target, "new")
        move = die_at(app, stops, "copying", "before copy", lambda: move_catalog(c, where))
    photographs.rename(tmp_path / "unplugged")
    app, client = start(tmp_path)
    with client as c:
        got = c.post(f"{API}/moves/{move}/discard")
        assert got.status_code == 200, got.text


@pytest.mark.parametrize("relative", ["recce/reconstructions/late/1.ply", ".uploads/upl-x/1.jpg"])
def test_a_file_written_into_the_old_place_after_the_last_sweep_is_listed(
    tmp_path, copying, relative
):
    """A writer that still held the old path, after the move looked there for the last time."""
    target = disk(tmp_path, "disk-b")
    catalog = tmp_path / "projects"
    written: list[Path] = []
    shared = relative.startswith(".uploads")

    def checkpoint(phase, detail):
        if phase == "removing" and detail.startswith("before rmdir") and not written:
            base = catalog if shared else project_folder(catalog)
            path = base / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"straggled")
            written.append(path)

    app, client = start(tmp_path, checkpoint)
    with client as c:
        captured(c)
        (catalog / ".uploads" / "upl-old").mkdir(parents=True)
        (catalog / ".uploads" / "upl-old" / "a.jpg").write_bytes(b"old")
        kind = "caches" if shared else "results"
        if not shared:
            made = project_folder(catalog) / "recce" / "reconstructions" / "one"
            made.mkdir(parents=True, exist_ok=True)
            (made / "1.ply").write_bytes(b"one")
        done = finished(c, app, put(c, kind, place(c, tmp_path, target)).json())
        assert done["phase"] == "done" and written[0].is_file()
        listed = [p for item in old_copies(c) for p in item["paths"]]
        assert str(written[0]) in listed, listed


def test_a_file_edited_after_the_switch_is_not_removed_though_its_size_and_time_are_kept(
    tmp_path, stops, copying
):
    target = disk(tmp_path, "disk-b")
    app, client = start(tmp_path, stops)
    with client as c:
        captured(c)
        move = die_at(
            app, stops, "switched", "", lambda: put(c, "originals", place(c, tmp_path, target))
        )
    edited = sorted(project_folder(tmp_path / "projects").glob("runs/*/images/*"))[0]
    before = edited.stat()
    edited.write_bytes(b"x" * before.st_size)
    os.utime(edited, ns=(before.st_atime_ns, before.st_mtime_ns))
    app, client = start(tmp_path)
    with client as c:
        done = finished(c, app, c.post(f"{API}/moves/{move}/resume").json())
        assert done["phase"] == "done"
        assert edited.is_file() and edited.read_bytes() == b"x" * before.st_size
        assert str(edited) in [k["path"] for k in done["kept"]]


def test_after_giving_up_a_file_made_in_the_old_place_is_listed_when_its_disk_returns(
    tmp_path, stops, copying
):
    a, _, move = originals_move_dies(tmp_path, stops, "removing", "")
    a.rename(tmp_path / "unplugged")
    straggler = next((tmp_path / "unplugged").rglob("images")) / "late.jpg"
    straggler.write_bytes(b"made before the disk was lost")
    _app, client = start(tmp_path)
    with client as c:
        said = c.get(f"{API}/moves/{move}").json()
        body = {"confirm": "Default", "disk": said["missing"][0]}
        assert c.post(f"{API}/moves/{move}/abandon", json=body).status_code == 200
        (tmp_path / "unplugged").rename(a)
        listed = [p for item in old_copies(c) for p in item["paths"]]
        assert str(a / straggler.relative_to(tmp_path / "unplugged")) in listed, listed


def test_after_giving_up_a_catalog_move_a_file_in_a_projects_old_folder_is_listed(
    tmp_path, stops, copying
):
    """The project's record has gone to the new place: the old folder is no project now."""
    old = disk(tmp_path, "disk-a")
    target = disk(tmp_path, "disk-b")
    app, client = start(tmp_path, stops)
    with client as c:
        captured(c)
        made = c.post(f"{API}/catalogs", json={"name": "Old", "path": str(old / "cat")})
        cat = made.json()["catalogs"][1]["id"]
        c.post(f"{API}/catalogs/{cat}/open").raise_for_status()
        captured(c, name="Shed")
        move = die_at(
            app,
            stops,
            "removing",
            "before rmdir",
            lambda: c.patch(
                f"{API}/catalogs/{cat}", json={"to": place(c, tmp_path, target, "new")}
            ),
        )
    straggler = old / "cat" / "Shed" / "recce" / "late" / "1.bin"
    straggler.parent.mkdir(parents=True, exist_ok=True)
    straggler.write_bytes(b"late")
    assert not (old / "cat" / "Shed" / "recce" / "project.json").exists()
    old.rename(tmp_path / "unplugged")
    app, client = start(tmp_path)
    with client as c:
        said = c.get(f"{API}/moves/{move}").json()
        body = {"confirm": "Old", "disk": said["missing"][0]}
        got = c.post(f"{API}/moves/{move}/abandon", json=body)
        assert got.status_code == 200, got.text
        (tmp_path / "unplugged").rename(old)
        listed = c.get(f"{API}/catalogs/{cat}/old-copies").json()["items"]
        assert str(straggler) in [p for item in listed for p in item["paths"]], listed


def test_a_file_a_move_left_is_still_listed_after_the_catalog_has_moved(tmp_path, stops, copying):
    photographs, elsewhere = disk(tmp_path, "disk-a"), disk(tmp_path, "disk-b")
    app, client = start(tmp_path, stops)
    with client as c:
        captured(c)
        room = project_folder(tmp_path / "projects")
        image = sorted(room.glob("runs/*/images/*"))[0]
        move = die_at(
            app,
            stops,
            "switched",
            "",
            lambda: put(c, "originals", place(c, tmp_path, photographs)),
        )
        image.write_bytes(b"edited before the old copy went")
        done = finished(c, app, c.post(f"{API}/moves/{move}/resume").json())
        assert [k["path"] for k in done["kept"]] == [str(image)]
        where = place(c, tmp_path, elsewhere, "new")
        assert finished(c, app, move_catalog(c, where).json())["phase"] == "done"
        now = elsewhere / "new" / image.relative_to(tmp_path / "projects")
        assert now.read_bytes() == b"edited before the old copy went"
        listed = [p for item in old_copies(c) for p in item["paths"]]
        assert str(now) in listed, listed


def test_keep_on_one_line_leaves_the_other_line_of_the_move_listed(tmp_path, stops, copying):
    a, _, move = originals_move_dies(tmp_path, stops, "removing", "")
    before = {str(p) for p in a.rglob("*.png")}
    a.rename(tmp_path / "unplugged")
    _app, client = start(tmp_path)
    with client as c:
        said = c.get(f"{API}/moves/{move}").json()
        body = {"confirm": "Default", "disk": said["missing"][0]}
        assert c.post(f"{API}/moves/{move}/abandon", json=body).status_code == 200
        (tmp_path / "unplugged").rename(a)
        late = next(a.rglob("images")) / "late.jpg"
        late.write_bytes(b"made before the disk was lost")
        lines = {i["cause"]: i for i in old_copies(c)}
        assert set(lines) == {"abandoned", "kept"} and set(lines["abandoned"]["paths"]) <= before
        url = f"{API}/moves/{move}/old-copies/keep"
        assert c.post(url, json={"cause": "abandoned"}).status_code == 200
        [left] = old_copies(c)
        assert left["cause"] == "kept" and left["paths"] == [str(late)]
        assert c.post(url, json={"cause": "kept"}).status_code == 200
        assert old_copies(c) == []


# What was still open after the third review


def moved_originals(tmp_path, client, app, to: Path) -> str:
    move = put(client, "originals", place(client, tmp_path, to)).json()
    assert finished(client, app, move)["phase"] == "done"
    return move["id"]


def listed_paths(client) -> list[str]:
    return [p for item in old_copies(client) for p in item["paths"]]


def test_a_file_written_into_an_old_place_after_the_move_is_listed_and_taken_in(tmp_path):
    target = disk(tmp_path, "disk-b")
    app, client = start(tmp_path)
    with client as c:
        _pid, run = captured(c)
        room = project_folder(tmp_path / "projects")
        move = moved_originals(tmp_path, c, app, target)
        assert old_copies(c) == []
        late = room / "runs" / run / "images" / "late.jpg"
        late.parent.mkdir(parents=True)
        late.write_bytes(b"written after the move was over")
        wal = room / "runs" / run / "images" / "stray.sqlite3-wal"
        wal.write_bytes(b"a database's log is never taken in")
        [item] = old_copies(c)
        assert item["cause"] == "kept" and set(item["paths"]) == {str(late), str(wal)}
        assert item["takeable"] == 1

        url = f"{API}/moves/{move}/old-copies/take-in"
        got = c.post(url)
        assert got.status_code == 200, got.text
        assert got.json() == {"taken": 1, "stayed": 1}
        [there] = target.rglob("late.jpg")
        assert there.read_bytes() == b"written after the move was over" and not late.exists()
        assert listed_paths(c) == [str(wal)] and wal.is_file()


def test_taking_in_overwrites_nothing_and_leaving_stops_the_listing(tmp_path):
    target = disk(tmp_path, "disk-b")
    app, client = start(tmp_path)
    with client as c:
        _pid, run = captured(c)
        room = project_folder(tmp_path / "projects")
        move = moved_originals(tmp_path, c, app, target)
        [kept] = target.rglob("images/000001.png")
        late = room / "runs" / run / "images" / "000001.png"
        late.parent.mkdir(parents=True)
        late.write_bytes(b"another file of that name")
        before = kept.read_bytes()
        got = c.post(f"{API}/moves/{move}/old-copies/take-in").json()
        assert got == {"taken": 0, "stayed": 1}
        assert kept.read_bytes() == before and late.read_bytes() == b"another file of that name"
        url = f"{API}/moves/{move}/old-copies/keep"
        assert c.post(url, json={"cause": "kept"}).status_code == 200
        assert old_copies(c) == [] and late.is_file()
        new = late.with_name("newer.png")
        new.write_bytes(b"after the leaving")
        assert listed_paths(c) == [str(new)]


def test_a_start_says_that_an_old_place_has_new_files(tmp_path):
    target = disk(tmp_path, "disk-b")
    app, client = start(tmp_path)
    with client as c:
        _pid, run = captured(c)
        room = project_folder(tmp_path / "projects")
        moved_originals(tmp_path, c, app, target)
    late = room / "runs" / run / "images" / "late.jpg"
    late.parent.mkdir(parents=True)
    late.write_bytes(b"late")

    def said(client) -> int:
        found = client.get(f"{API}/notifications").json()["notices"]
        return sum(n["kind"] == "left_behind" for n in found)

    for _ in range(2):
        app, client = start(tmp_path)
        with client as c:
            app.state.look_again()
            assert said(c) == 1


def test_old_copies_follow_a_catalog_that_moves_twice(tmp_path, stops, copying):
    target = disk(tmp_path, "disk-a")
    app, client = start(tmp_path, stops)
    with client as c:
        captured(c)
        move = die_at(
            app, stops, "removing", "", lambda: put(c, "originals", place(c, tmp_path, target))
        )
    target.rename(tmp_path / "unplugged")
    app, client = start(tmp_path)
    with client as c:
        said = c.get(f"{API}/moves/{move}").json()
        body = {"confirm": "Default", "disk": said["missing"][0]}
        assert c.post(f"{API}/moves/{move}/abandon", json=body).status_code == 200
        (tmp_path / "unplugged").rename(target)
        for name in ("second", "third"):
            where = place(c, tmp_path, disk(tmp_path, "shelf"), name)
            assert finished(c, app, move_catalog(c, where).json())["phase"] == "done"
        now = tmp_path / "shelf" / "third"
        [item] = [i for i in old_copies(c) if i["removable"]]
        assert all(Path(p).is_relative_to(now) and Path(p).is_file() for p in item["paths"])
        url = f"{API}/moves/{item['move']}/old-copies/remove"
        got = c.post(url, json={"confirm": "Default"})
        assert got.status_code == 200 and got.json()["removed"] == item["files"], got.text
        assert not list(now.rglob("images/*.png"))


def test_two_kinds_moved_out_of_one_folder_are_each_looked_for_there(tmp_path):
    app, client = start(tmp_path)
    with client as c:
        _pid, run = captured(c)
        room = project_folder(tmp_path / "projects")
        moved_originals(tmp_path, c, app, disk(tmp_path, "disk-a"))
        made = room / "recce" / "reconstructions" / "one"
        made.mkdir(parents=True, exist_ok=True)
        (made / "1.ply").write_bytes(b"one")
        time.sleep(1.1)  # a move's start is kept to the second: this one is the later
        move = put(c, "results", place(c, tmp_path, disk(tmp_path, "disk-b"))).json()
        assert finished(c, app, move)["phase"] == "done"
        late = room / "runs" / run / "images" / "late.jpg"
        late.parent.mkdir(parents=True)
        late.write_bytes(b"a photograph written after its move")
        assert str(late) in listed_paths(c)


def test_nothing_is_offered_to_take_in_while_a_move_is_open(tmp_path, stops, copying):
    app, client = start(tmp_path, stops)
    with client as c:
        _pid, run = captured(c)
        room = project_folder(tmp_path / "projects")
        move = moved_originals(tmp_path, c, app, disk(tmp_path, "disk-a"))
        late = room / "runs" / run / "images" / "late.jpg"
        late.parent.mkdir(parents=True)
        late.write_bytes(b"late")
        die_at(
            app,
            stops,
            "copying",
            "before copy",
            lambda: put(c, "originals", place(c, tmp_path, disk(tmp_path, "disk-b"))),
        )
        [item] = old_copies(c)
        assert item["takeable"] == 0 and item["paths"] == [str(late)]
        assert c.post(f"{API}/moves/{move}/old-copies/take-in").status_code == 409
        assert late.is_file()


def test_a_new_file_at_a_path_that_was_left_is_listed(tmp_path):
    app, client = start(tmp_path)
    with client as c:
        _pid, run = captured(c)
        room = project_folder(tmp_path / "projects")
        move = moved_originals(tmp_path, c, app, disk(tmp_path, "disk-a"))
        late = room / "runs" / run / "images" / "late.jpg"
        late.parent.mkdir(parents=True)
        late.write_bytes(b"first")
        url = f"{API}/moves/{move}/old-copies/keep"
        assert c.post(url, json={"cause": "kept"}).status_code == 200
        assert old_copies(c) == []
        late.write_bytes(b"another file, written later under the same name")
        assert listed_paths(c) == [str(late)]
