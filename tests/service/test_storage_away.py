"""What a move must not do with a disk that is away, or a file it does not know (the second review
of the move code; ADR-0004, ADR-0006)."""

import os
import shutil
from pathlib import Path

import pytest
from svc_helpers import png_bytes
from test_storage import (
    API,
    captured,
    finished,
    move_catalog,
    place,
    put,
    start,
    storage,
)
from test_storage_recovery import AnyPhase, die_at
from test_storage_stuck import abandon, disk, old_copies
from test_videos import write_video

from recon.project import Project, layout, mounts, moves
from recon.service import moving, pending


@pytest.fixture
def copying(monkeypatch):
    monkeypatch.setattr(mounts, "same_device", lambda a, b: False)


@pytest.fixture
def stops():
    return AnyPhase()


def project_folder(catalog: Path) -> Path:
    return next(p.parent.parent for p in catalog.glob("*/recce/project.json"))


def set_aside(catalog: Path, run: str, name="broken.jpg", data=b"not a photograph") -> Path:
    """A file the Studio could not read, kept as the Studio keeps it."""
    staged = catalog.parent / name
    staged.write_bytes(data)
    project = Project(project_folder(catalog))
    relative = pending.set_aside(project, run, staged, name, "not a photograph", None)
    return project.originals_dir(run) / relative


# B2: files set aside


def test_a_file_set_aside_moves_with_the_photographs(tmp_path, copying):
    target = disk(tmp_path, "disk-b")
    app, client = start(tmp_path)
    with client as c:
        pid, run = captured(c)
        kept = set_aside(tmp_path / "projects", run)
        move = put(c, "originals", place(c, tmp_path, target)).json()
        assert finished(c, app, move)["phase"] == "done"
        assert not kept.exists()
        (found,) = target.rglob("broken.jpg")
        assert found.read_bytes() == b"not a photograph"
        row = storage(c)["catalog"]["locations"]["originals"]
        assert row["bytes"] >= found.stat().st_size
        # Deleting the run takes it to the trash with the rest.
        assert c.delete(f"{API}/projects/{pid}/runs/{run}").status_code == 200
        (trashed,) = target.rglob("broken.jpg")
        assert ".trash" in trashed.parts


def test_a_file_set_aside_and_left_in_the_project_is_found(tmp_path, copying):
    target = disk(tmp_path, "disk-b")
    app, client = start(tmp_path)
    with client as c:
        pid, run = captured(c)
        layout.configure(tmp_path / "projects", {"originals": disk(tmp_path, "disk-a")})
        for path in project_folder(tmp_path / "projects").glob("runs/*/images"):
            uid = layout.read_config(tmp_path / "projects").uid
            there = tmp_path / "disk-a" / uid / pid / path.parent.relative_to(path.parents[2])
            shutil.copytree(path.parent / "images", there / "images", dirs_exist_ok=True)
            shutil.rmtree(path)
        # As a move made before the folder was known would have left it.
        left = project_folder(tmp_path / "projects") / "runs" / run / "unreadable" / "old.jpg"
        left.parent.mkdir(parents=True)
        left.write_bytes(b"left behind")
    app, client = start(tmp_path)
    with client as c:
        move = put(c, "originals", place(c, tmp_path, target)).json()
        assert finished(c, app, move)["phase"] == "done", move
        (found,) = target.rglob("old.jpg")
        assert found.read_bytes() == b"left behind" and not left.exists()


# Folders under a run or a project that the Studio keeps as records, in the catalog's own folder.
_RECORD_FOLDERS = {"recce/imports", "recce/jobs", "recce/calibrations", ".trash/photos"}


def test_every_file_a_project_holds_is_of_a_kind_and_moves_with_it(tmp_path):
    """Fails when a writer starts a folder that nothing classifies: what is kept somewhere the
    moves do not list is left behind, without a word."""
    app, client = start(tmp_path)
    places = {kind: disk(tmp_path, kind) for kind in layout.KINDS}
    catalog = tmp_path / "projects"
    with client as c:
        c.post(f"{API}/projects", json={"name": "seed"})
        layout.configure(catalog, places)
        pid, run = captured(c)
        app.state.drain(pid)
        # An upload with a file that is no photograph, and a video.
        started = c.post(f"{API}/projects/{pid}/uploads", json={"device": "d"}).json()["run_id"]
        url = f"{API}/projects/{pid}/uploads/{started}"
        for name, data in (("a.png", png_bytes((9, 9, 9))), ("bad.jpg", b"nonsense")):
            c.post(f"{url}/files", files={"file": (name, data, "image/jpeg")})
        clip = write_video(tmp_path / "clip.mp4")
        c.post(f"{url}/videos", files={"file": ("clip.mp4", clip.read_bytes(), "video/mp4")})
        c.post(f"{url}/finish")
        rt = app.state.runtime(app.state.store.get(pid))
        with rt.import_lock:
            pass
        project = app.state.store.get(pid)
        set_aside(catalog, run)
        c.get(f"{API}/projects/{pid}/thumbs/{run}/000001.png")
        c.get(f"{API}/projects/{pid}/export")
        _rec_id, rec = project.new_reconstruction("full")
        (rec / "products").mkdir(parents=True, exist_ok=True)
        (rec / "products" / "mesh.ply").write_bytes(b"ply")
        c.delete(f"{API}/projects/{pid}/runs/{started}")

    uid = layout.read_config(catalog).uid
    folder = project_folder_named(catalog, "Room")
    roots = {folder: "catalog", **{places[k] / uid / pid: k for k in places}}
    held: dict[str, Path] = {}
    for root in roots:
        for path in root.rglob("*"):
            if path.is_file():
                held[path.relative_to(root).as_posix()] = root
    shared = project.layout
    wrong = {
        rel: str(root)
        for rel, root in held.items()
        if shared.root(layout.kind_of(rel)).resolve() != root.resolve()
    }
    assert not wrong, f"kept where their kind does not live: {wrong}"
    for rel in held:
        parts = rel.split("/")
        if parts[0] == "runs" and len(parts) > 3:
            assert parts[2] in layout.ORIGINAL_FOLDERS, f"a new folder under a run: {rel}"
        if parts[0] == "recce" and len(parts) > 2:
            known = {"recce/reconstructions", *_RECORD_FOLDERS}
            known |= {f"recce/{n}" for n in layout.CACHE_FOLDERS}
            assert "/".join(parts[:2]) in known, f"a new folder under recce: {rel}"
    present = {k for k in layout.KINDS if any(layout.kind_of(r) == k for r in held)}
    assert present == set(layout.KINDS), "the writers no longer make every kind"

    listed = moving.Spec(
        app.state.catalogs.get(app.state.catalogs.open_id),
        "originals",
        None,
        tmp_path / "elsewhere",
    )
    for kind in layout.KINDS:
        spec = moving.Spec(listed.catalog, kind, places[kind], tmp_path / "elsewhere")
        found = {
            path.relative_to(source).as_posix()
            for source, _, names in moving._location_roots(spec, uid, renumber=False)
            if source == places[kind] / uid / pid
            for name in names
            for path in ([source / name, *(source / name).rglob("*")])
            if path.is_file()
        }
        expected = {r for r, root in held.items() if root == places[kind] / uid / pid}
        assert found == expected, kind


def project_folder_named(catalog: Path, name: str) -> Path:
    return catalog / name


def test_the_studios_lock_stays_in_the_catalog_when_the_caches_move(tmp_path, copying):
    target = disk(tmp_path, "disk-b")
    app, client = start(tmp_path)
    with client as c:
        captured(c)
        lock = tmp_path / "projects" / ".uploads" / "studio.lock"
        lock.parent.mkdir(exist_ok=True)
        lock.touch()
        move = put(c, "caches", place(c, tmp_path, target)).json()
        assert finished(c, app, move)["phase"] == "done"
        assert lock.is_file() and not list(target.rglob("studio.lock"))


# M1: the new disk dies before the switch


def test_a_move_to_a_disk_that_died_is_discarded_and_its_copies_listed(tmp_path, stops, copying):
    target = disk(tmp_path, "disk-b")
    app, client = start(tmp_path, stops)
    with client as c:
        captured(c)
        move = die_at(
            app,
            stops,
            "copying",
            "after copy",
            lambda: put(c, "originals", place(c, tmp_path, target)),
        )
    target.rename(tmp_path / "gone")
    app, client = start(tmp_path)
    with client as c:
        seen = c.get(f"{API}/moves/{move}").json()
        assert "discard" in seen["actions"] and "abandon" not in seen["actions"]
        resp = c.post(f"{API}/moves/{move}/discard")
        assert resp.status_code == 200, resp.text
        assert storage(c)["move"] is None and old_copies(c) == []
        (tmp_path / "gone").rename(target)
        (item,) = old_copies(c)
        assert item["removable"] and item["cause"] == "discarded" and item["files"] >= 1
        url = f"{API}/moves/{move}/old-copies/remove"
        assert c.post(url, json={"confirm": "Default"}).json()["removed"] >= 1
        assert old_copies(c) == []


# M2: the renamed catalog's disk away at its switch: no marker can be read or written


def test_a_renamed_catalog_is_not_switched_to_while_a_disk_is_away(tmp_path, stops):
    external, target = disk(tmp_path, "external"), disk(tmp_path, "disk-b")
    app, client = start(tmp_path, stops)
    with client as c:
        captured(c)
        layout.configure(tmp_path / "projects", {"results": external})
        move = die_at(
            app,
            stops,
            "switching",
            "before switch",
            lambda: move_catalog(c, place(c, tmp_path, target)),
        )
    target.rename(tmp_path / "gone")
    app, client = start(tmp_path)
    app.state.moves.wait(30)
    with client as c:
        seen = c.get(f"{API}/moves/{move}").json()
        assert seen["switched"] is False, "switched to a folder that is not there"
    (tmp_path / "gone").rename(target)
    app, client = start(tmp_path)
    with client as c:
        seen = c.get(f"{API}/moves/{move}").json()
        if seen["phase"] != "done":
            finished(c, app, c.post(f"{API}/moves/{move}/resume").json())
        assert c.get(f"{API}/moves/{move}").json()["phase"] == "done"
        assert storage(c)["catalog"]["locations"]["results"]["state"] == "ok"


# M3: the catalog's own folder away during a move back into the projects


def test_a_move_back_is_not_taken_for_switched_while_the_catalog_is_away(tmp_path, stops, copying):
    outside = disk(tmp_path, "disk-a")
    app, client = start(tmp_path, stops)
    with client as c:
        captured(c)
        moved = put(c, "originals", place(c, tmp_path, outside)).json()
        assert finished(c, app, moved)["phase"] == "done"
        move = die_at(app, stops, "copying", "after copy", lambda: put(c, "originals", None))
    catalog = tmp_path / "projects"
    catalog.rename(tmp_path / "gone")
    app, client = start(tmp_path)
    with client as c:
        c.post(f"{API}/moves/{move}/resume")
        app.state.moves.wait(30)
        journal = c.get(f"{API}/moves/{move}").json()
        assert journal["phase"] not in ("switched", "removing", "done"), journal
        assert journal["switched"] is False
    catalog.mkdir(exist_ok=True)
    catalog.rmdir()
    (tmp_path / "gone").rename(catalog)
    app, client = start(tmp_path)
    with client as c:
        resp = c.post(f"{API}/moves/{move}/discard")
        assert resp.status_code == 200, resp.text


# m1, m2, m4, m5


def test_a_disk_is_given_up_while_the_catalog_folder_is_away(tmp_path, stops, copying):
    outside = disk(tmp_path, "disk-b")
    app, client = start(tmp_path, stops)
    with client as c:
        captured(c)
        move = die_at(
            app,
            stops,
            "removing",
            "",
            lambda: put(c, "caches", place(c, tmp_path, outside)),
        )
    (tmp_path / "projects").rename(tmp_path / "gone")
    app, client = start(tmp_path)
    with client as c:
        resp = abandon(c, move)
        assert resp.status_code == 200, resp.text
        assert resp.json()["abandoned"]["unlisted"] is True


def test_a_late_file_that_stayed_is_listed_until_it_is_acted_on(tmp_path, stops, copying):
    outside = disk(tmp_path, "disk-b")
    app, client = start(tmp_path, stops)
    with client as c:
        pid, _run = captured(c)
        move = die_at(
            app,
            stops,
            "switching",
            "after switch",
            lambda: put(c, "originals", place(c, tmp_path, outside)),
        )
    uid = layout.read_config(tmp_path / "projects").uid
    name = Path("runs") / "late" / "images" / "x.jpg"
    mine = project_folder(tmp_path / "projects") / name
    theirs = outside / uid / pid / name
    for path, data in ((mine, b"one"), (theirs, b"another")):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    app, client = start(tmp_path)
    with client as c:
        assert finished(c, app, c.post(f"{API}/moves/{move}/resume").json())["phase"] == "done"
        (item,) = old_copies(c)
        assert item["cause"] == "kept" and item["removable"] is False
        assert item["paths"] == [str(mine)] and item["files"] == 1
        assert c.post(f"{API}/moves/{move}/old-copies/keep").status_code == 200
        assert old_copies(c) == [] and mine.read_bytes() == b"one"


def test_a_late_file_in_a_listed_project_is_taken_after_its_record_is_gone(
    tmp_path, stops, copying
):
    target = disk(tmp_path, "disk-b")
    app, client = start(tmp_path, stops)
    with client as c:
        captured(c)
        move = die_at(
            app,
            stops,
            "removing",
            "after remove Room/recce/project.json",
            lambda: move_catalog(c, place(c, tmp_path, target)),
        )
    late = tmp_path / "projects" / "Room" / "runs" / "late" / "images" / "x.jpg"
    late.parent.mkdir(parents=True, exist_ok=True)
    late.write_bytes(b"after the switch")
    app, client = start(tmp_path)
    with client as c:
        assert finished(c, app, c.post(f"{API}/moves/{move}/resume").json())["phase"] == "done"
        assert (target / "Room" / "runs" / "late" / "images" / "x.jpg").is_file()


def test_a_refused_discard_leaves_a_half_move_held(tmp_path, stops):
    app, client = start(tmp_path, stops)
    with client as c:
        captured(c)
        move = die_at(
            app,
            stops,
            "renaming",
            "after rename",
            lambda: move_catalog(c, place(c, tmp_path, disk(tmp_path, "disk-b"))),
        )
    # The disk it was going to is away, so the start cannot finish or undo it.
    (tmp_path / "disk-b").rename(tmp_path / "gone")
    app, client = start(tmp_path)
    with client as c:
        assert c.get(f"{API}/projects").status_code == 503
        app.state.moves.host.busy = lambda folder: "something is running"
        assert c.post(f"{API}/moves/{move}/discard").status_code == 409
        assert c.get(f"{API}/projects").status_code == 503


# The flush before anything is removed, on every system


@pytest.mark.parametrize("kind", ["originals", "catalog"])
def test_every_pointer_is_synced_with_its_folder_before_the_first_removal(
    tmp_path, copying, monkeypatch, kind
):
    target = disk(tmp_path, "disk-b")
    catalog = tmp_path / "projects"
    synced: set[int] = set()
    missing: list[str] = []
    seen: list[Path] = []
    real_fsync, real_unlink = os.fsync, Path.unlink

    def fsync(fd):
        synced.add(os.fstat(fd).st_ino)
        real_fsync(fd)

    def unlink(path, *a, **k):
        if not seen and path.parent.name == "images" and path.is_relative_to(catalog):
            seen.append(path)
            uid_folder = next(target.glob("*/.recce-location.json"), None)
            if kind == "originals":
                wanted = [catalog / "catalog.json", uid_folder]
            else:
                wanted = [tmp_path / "home" / "catalogs.json", target / "catalog.json"]
            wanted += [max((tmp_path / "home" / "moves").glob("*.json"), key=os.path.getmtime)]
            for found in wanted:
                for each in (found, found.parent):
                    if each.stat().st_ino not in synced:
                        missing.append(str(each))
        return real_unlink(path, *a, **k)

    app, client = start(tmp_path)
    with client as c:
        captured(c)
        monkeypatch.setattr(os, "fsync", fsync)
        monkeypatch.setattr(Path, "unlink", unlink)
        if kind == "catalog":
            move = move_catalog(c, place(c, tmp_path, target)).json()
        else:
            move = put(c, "originals", place(c, tmp_path, target)).json()
        assert finished(c, app, move)["phase"] == "done"
    assert seen and not missing


def test_a_late_file_is_flushed_at_the_new_place_before_the_old_one_goes(
    tmp_path, stops, copying, monkeypatch
):
    target = disk(tmp_path, "disk-b")
    app, client = start(tmp_path, stops)
    with client as c:
        pid, _ = captured(c)
        move = die_at(
            app,
            stops,
            "switching",
            "after switch",
            lambda: put(c, "originals", place(c, tmp_path, target)),
        )
    uid = layout.read_config(tmp_path / "projects").uid
    name = Path("runs") / "late" / "images" / "x.jpg"
    old, new = project_folder(tmp_path / "projects") / name, target / uid / pid / name
    for path in (old, new):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"copied by a run that died before it removed")
    flushed: list[Path] = []
    order: list[bool] = []
    real_unlink = Path.unlink

    def unlink(path, *a, **k):
        if path == old:
            order.append(new in flushed)
        return real_unlink(path, *a, **k)

    app, client = start(tmp_path)
    monkeypatch.setattr(moves, "_flush_drive", lambda path: flushed.append(Path(path)))
    monkeypatch.setattr(Path, "unlink", unlink)
    with client as c:
        assert finished(c, app, c.post(f"{API}/moves/{move}/resume").json())["phase"] == "done"
    assert order == [True]


# Found by the model: the old place gone for good before the switch


def test_a_move_from_a_disk_that_died_before_the_switch_can_be_given_up(tmp_path, stops, copying):
    first, second = disk(tmp_path, "disk-a"), disk(tmp_path, "disk-b")
    app, client = start(tmp_path, stops)
    with client as c:
        captured(c)
        moved = put(c, "originals", place(c, tmp_path, first)).json()
        assert finished(c, app, moved)["phase"] == "done"
        move = die_at(
            app,
            stops,
            "verifying",
            "after verify",
            lambda: put(c, "originals", place(c, tmp_path, second)),
        )
    first.rename(tmp_path / "gone")
    app, client = start(tmp_path)
    with client as c:
        seen = c.get(f"{API}/moves/{move}").json()
        assert "abandon" in seen["actions"] and "discard" not in seen["actions"], seen
        resp = abandon(c, move)
        assert resp.status_code == 200, resp.text
        assert resp.json()["abandoned"]["unswitched"] is True
        assert storage(c)["move"] is None
        assert storage(c)["catalog"]["locations"]["originals"]["path"] == str(first)
        # The copies made so far may be the only ones: listed, and not removed.
        (item,) = old_copies(c)
        url = f"{API}/moves/{move}/old-copies/remove"
        assert item["files"] >= 1
        assert c.post(url, json={"confirm": "Default"}).json()["removed"] == 0
        assert list(second.rglob("*.png"))


def test_a_rename_cut_short_on_a_disk_that_died_can_be_given_up(tmp_path, stops):
    first = disk(tmp_path, "disk-a")
    app, client = start(tmp_path, stops)
    with client as c:
        captured(c)
        moved = put(c, "originals", place(c, tmp_path, first, "one")).json()
        assert finished(c, app, moved)["phase"] == "done"
        move = die_at(
            app,
            stops,
            "renaming",
            "after rename",
            lambda: put(c, "originals", place(c, tmp_path, first, "two")),
        )
    first.rename(tmp_path / "gone")
    app, client = start(tmp_path)
    with client as c:
        resp = abandon(c, move)
        assert resp.status_code == 200, resp.text
        assert storage(c)["move"] is None
        assert c.get(f"{API}/projects").status_code == 200
        (tmp_path / "gone").rename(first)
        # Split between the two folders: what was renamed across is named.
        (item,) = old_copies(c)
        assert item["cause"] == "kept" and item["files"] >= 1
        assert all(str(first / "two") in p for p in item["paths"])
