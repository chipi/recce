"""A move that cannot finish: a disk gone for good, a left-over part file, and the late files'
progress (ADR-0004, ADR-0006)."""

import hashlib
import os
from pathlib import Path

import pytest
from test_storage import (
    API,
    captured,
    finished,
    move_catalog,
    open_catalog,
    place,
    put,
    start,
    storage,
)
from test_storage_recovery import AnyPhase, Crash, die_at

from recon.project import layout, mounts, moves


@pytest.fixture
def copying(monkeypatch):
    monkeypatch.setattr(mounts, "same_device", lambda a, b: False)


@pytest.fixture
def stops():
    return AnyPhase()


def disk(tmp_path: Path, name: str) -> Path:
    (tmp_path / name).mkdir(exist_ok=True)
    return tmp_path / name


def files_on(*roots: Path) -> dict[str, str]:
    """Every file under the folders, by path, with its hash; database logs apart."""
    return {
        str(p): hashlib.sha256(p.read_bytes()).hexdigest()
        for root in roots
        for p in sorted(root.rglob("*"))
        if p.is_file() and not p.name.endswith(("-wal", "-shm"))
    }


def abandon(c, move, name="Default", where=None):
    shown = c.get(f"{API}/moves/{move}").json().get("missing") or [""]
    body = {"confirm": name, "disk": str(where) if where else shown[0]}
    return c.post(f"{API}/moves/{move}/abandon", json=body)


def old_copies(c) -> list[dict]:
    return c.get(f"{API}/catalogs/{open_catalog(c)}/old-copies").json()["items"]


# 1. A disk that is gone for good


def test_a_disk_gone_for_good_is_given_up_and_the_catalog_is_released(tmp_path, stops, copying):
    external, target = disk(tmp_path, "external"), disk(tmp_path, "disk-b")
    app, client = start(tmp_path, stops)
    with client as c:
        pid, _ = captured(c)
        layout.configure(tmp_path / "projects", {"results": external})
        move = die_at(
            app,
            stops,
            "switching",
            "after switch",
            lambda: move_catalog(c, place(c, tmp_path, target)),
        )
    external.rename(tmp_path / "gone")
    app, client = start(tmp_path)
    with client as c:
        stuck = finished(c, app, c.post(f"{API}/moves/{move}/resume").json())
        assert stuck["phase"] != "done"
        assert c.delete(f"{API}/projects/{pid}", params={"confirm": "Room"}).status_code == 409
        seen = c.get(f"{API}/moves/{move}").json()
        assert seen["switched"] is True and seen["missing"] == [str(external)]

        before = files_on(tmp_path / "projects", target, tmp_path / "gone")
        assert abandon(c, move, name="wrong").status_code == 409
        assert abandon(c, move, where=tmp_path / "disk-b").status_code == 409
        resp = abandon(c, move)
        assert resp.status_code == 200, resp.text
        assert files_on(tmp_path / "projects", target, tmp_path / "gone") == before
        done = resp.json()
        assert done["phase"] == "abandoned"
        report = done["abandoned"]
        assert report["disk"] == str(external) and report["unconfirmed"] == [str(external)]
        assert report["kept_old"]["files"] > 0 and report["only_there"]["count"] == 0
        assert storage(c)["move"] is None
        assert c.delete(f"{API}/projects/{pid}", params={"confirm": "Room"}).status_code == 200


def test_files_only_on_the_missing_disk_are_named(tmp_path, stops, copying):
    target = disk(tmp_path, "disk-b")
    app, client = start(tmp_path, stops)
    with client as c:
        captured(c)
        move = die_at(
            app,
            stops,
            "removing",
            "after remove",
            lambda: put(c, "originals", place(c, tmp_path, target)),
        )
    target.rename(tmp_path / "gone")
    app, client = start(tmp_path)
    with client as c:
        before = files_on(tmp_path / "projects", tmp_path / "gone")
        resp = abandon(c, move)
        assert resp.status_code == 200, resp.text
        report = resp.json()["abandoned"]
        assert report["only_there"]["count"] == 1
        assert report["only_there"]["files"][0].startswith(str(target))
        assert report["kept_old"]["files"] >= 2
        assert files_on(tmp_path / "projects", tmp_path / "gone") == before
        # The new copies are not there: nothing old may be removed.
        assert all(item["files"] > 0 for item in old_copies(c))
        url = f"{API}/moves/{move}/old-copies/remove"
        assert c.post(url, json={"confirm": "Default"}).json()["removed"] == 0
        assert files_on(tmp_path / "projects", tmp_path / "gone") == before


@pytest.mark.parametrize("refused", ["before the switch", "nothing missing"])
def test_a_move_is_abandoned_only_after_the_switch_with_a_disk_away(
    tmp_path, stops, copying, refused
):
    target = disk(tmp_path, "disk-b")
    app, client = start(tmp_path, stops)
    with client as c:
        captured(c)
        step = ("copying", "after copy")
        if refused == "nothing missing":
            step = ("removing", "after remove")
        move = die_at(app, stops, *step, lambda: put(c, "originals", place(c, tmp_path, target)))
    if refused == "before the switch":
        target.rename(tmp_path / "gone")
    app, client = start(tmp_path)
    with client as c:
        resp = abandon(c, move, where=target)
        assert resp.status_code == 409, resp.text
        expected = "Discard" if refused == "before the switch" else "Resume"
        assert expected in resp.json()["detail"]
        assert storage(c)["move"]["id"] == move


def old_disk_gone(tmp_path, stops) -> tuple[str, str]:
    """Originals from disk-a to disk-b, switched, then disk-a unplugged and the move given up;
    (project, move)."""
    first, second = disk(tmp_path, "disk-a"), disk(tmp_path, "disk-b")
    app, client = start(tmp_path, stops)
    with client as c:
        pid, _ = captured(c)
        moved = put(c, "originals", place(c, tmp_path, first)).json()
        assert finished(c, app, moved)["phase"] == "done"
        move = die_at(
            app,
            stops,
            "switching",
            "after switch",
            lambda: put(c, "originals", place(c, tmp_path, second)),
        )
    first.rename(tmp_path / "gone")
    app, client = start(tmp_path)
    with client as c:
        resp = abandon(c, move)
        assert resp.status_code == 200, resp.text
        assert resp.json()["abandoned"]["on_missing"]["files"] >= 3
        assert old_copies(c) == []  # the disk is away
    return pid, move


def test_old_copies_on_a_disk_that_returns_are_removed_only_when_asked(tmp_path, stops, copying):
    _pid, move = old_disk_gone(tmp_path, stops)
    (tmp_path / "gone").rename(tmp_path / "disk-a")
    _app, client = start(tmp_path)
    with client as c:
        old = sorted((tmp_path / "disk-a").rglob("*.png"))
        new = sorted((tmp_path / "disk-b").rglob("*.png"))
        assert len(old) == len(new) >= 3
        (item,) = old_copies(c)
        assert item["move"] == move and item["disk"] == str(tmp_path / "disk-a")
        assert item["files"] >= len(old) and item["bytes"] > 0
        url = f"{API}/moves/{move}/old-copies/remove"
        assert c.post(url, json={"confirm": "wrong"}).status_code == 409
        assert sorted((tmp_path / "disk-a").rglob("*.png")) == old  # nothing by itself

        # One old copy changed, and one new copy changed: both old files stay.
        old[0].write_bytes(bytes(old[0].stat().st_size))
        new[1].write_bytes(bytes(new[1].stat().st_size))
        resp = c.post(url, json={"confirm": "Default"})
        assert resp.status_code == 200, resp.text
        assert resp.json()["removed"] == item["files"] - 2 and resp.json()["kept"] == 2
        assert sorted((tmp_path / "disk-a").rglob("*.png")) == old[:2]
        assert all(p.is_file() for p in new)


def test_old_copies_can_be_kept(tmp_path, stops, copying):
    _, move = old_disk_gone(tmp_path, stops)
    (tmp_path / "gone").rename(tmp_path / "disk-a")
    _app, client = start(tmp_path)
    with client as c:
        before = files_on(tmp_path / "disk-a")
        assert c.post(f"{API}/moves/{move}/old-copies/keep").status_code == 200
        assert old_copies(c) == [] and files_on(tmp_path / "disk-a") == before


# 2. A left-over part file


def test_a_left_over_part_file_is_named_and_removed_by_its_name(tmp_path):
    target = disk(tmp_path, "disk-b")
    app, client = start(tmp_path)
    with client as c:
        captured(c)
        app.state.drain(c.get(f"{API}/projects").json()[0]["id"])
        images = next((tmp_path / "projects").glob("*/runs/*/images"))
        stray = images / f"000009.png{moves.PART}"
        stray.write_bytes(b"half")
        checked = put(c, "originals", place(c, tmp_path, target), check=True).json()
        assert str(stray) in checked["refused"] and checked["leftover"] == str(stray)
        url = f"{API}/catalogs/{open_catalog(c)}/leftover"
        assert c.post(url, json={"path": str(stray), "confirm": "x"}).status_code == 409
        other = tmp_path / f"elsewhere{moves.PART}"
        other.write_bytes(b"x")
        outside = {"path": str(other), "confirm": other.name}
        assert c.post(url, json=outside).status_code == 422 and other.is_file()
        photograph = next(images.glob("*.png"))
        not_one = {"path": str(photograph), "confirm": photograph.name}
        assert c.post(url, json=not_one).status_code == 422 and photograph.is_file()
        resp = c.post(url, json={"path": str(stray), "confirm": stray.name})
        assert resp.status_code == 200, resp.text
        assert not stray.exists()
        assert put(c, "originals", place(c, tmp_path, target), check=True).json()["refused"] is None


def test_a_part_file_that_stops_a_resume_is_offered_with_the_move(tmp_path, stops, copying):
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
    images = next((tmp_path / "projects").glob("*/runs/*/images"))
    stray = images / f"000009.png{moves.PART}"
    stray.write_bytes(b"half")
    app, client = start(tmp_path)
    with client as c:
        stopped = finished(c, app, c.post(f"{API}/moves/{move}/resume").json())
        assert stopped["phase"] == "failed" and stopped["leftover"] == str(stray)
        url = f"{API}/catalogs/{open_catalog(c)}/leftover"
        assert c.post(url, json={"path": str(stray), "confirm": stray.name}).status_code == 200
        done = finished(c, app, c.post(f"{API}/moves/{move}/resume").json())
        assert done["phase"] == "done" and done["leftover"] is None


# 3. Late files: the progress, and no room needed on one disk


class World:
    def __init__(self, base: Path) -> None:
        self.source, self.target = base / "old", base / "new"
        self.journal = base / "journal"
        self.pointer = base / "pointer"
        (self.source / "kept").mkdir(parents=True)
        (self.source / "kept" / "a.jpg").write_bytes(b"a" * 100)
        self.pointer.write_text("old")

    def callbacks(self, checkpoint=None) -> dict:
        def late():
            names = tuple(sorted(os.listdir(self.source))) if self.source.is_dir() else ()
            return [moves.Pair(self.source, self.target, names)]

        return {
            "switch": lambda: self.pointer.write_text("new"),
            "is_switched": lambda: self.pointer.read_text() == "new",
            "late": late,
            "checkpoint": checkpoint,
        }

    def switched_with_late_files(self) -> moves.Move:
        def die(phase, detail):
            if phase == "switched":
                raise Crash

        move = moves.Move.create(
            [(self.source, self.target, ("kept",))], self.journal, **self.callbacks(die)
        )
        with pytest.raises(Crash):
            move.run()
        (self.source / "late").mkdir(parents=True)
        (self.source / "late" / "b.jpg").write_bytes(b"b" * 300)
        (self.source / "late" / "c.jpg").write_bytes(b"c" * 200)
        return moves.Move.open(self.journal, move.id, **self.callbacks())


def test_late_files_are_counted_into_the_totals(tmp_path, copying):
    move = World(tmp_path).switched_with_late_files()
    done = move.resume()
    assert done["phase"] == "done" and done["late_files"] == 2
    assert done["files_total"] == done["files_done"] == 3
    assert done["bytes_total"] == done["bytes_done"] == 600


def test_late_files_are_renamed_where_the_move_renamed(tmp_path):
    world = World(tmp_path)
    move = world.switched_with_late_files()
    assert move.status()["mode"] == "rename"
    inode = (world.source / "late" / "b.jpg").stat().st_ino
    assert move.resume()["phase"] == "done"
    assert (world.target / "late" / "b.jpg").stat().st_ino == inode
    assert not (world.source / "late").exists()


def test_a_part_file_the_move_wrote_goes_with_its_discard(tmp_path, copying):
    world = World(tmp_path)

    def die(phase, detail):
        if detail.startswith("after copy"):
            raise Crash

    move = moves.Move.create(
        [(world.source, world.target, ("kept",))], world.journal, **world.callbacks(die)
    )
    with pytest.raises(Crash):
        move.run()
    part = world.target / "kept" / f"a.jpg{moves.PART}"
    part.write_bytes(b"half")
    # The source changed since, so the finished copy stays; the part is only a part.
    (world.source / "kept" / "a.jpg").write_bytes(b"A" * 101)
    again = moves.Move.open(world.journal, move.id, **world.callbacks())
    assert again.discard()
    assert not part.exists() and (world.source / "kept" / "a.jpg").is_file()
