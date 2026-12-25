import ctypes
import errno
import hashlib
import os
import shutil
import stat
import sys
import threading

import pytest

from recon import limits
from recon.project import mounts, moves
from recon.project.moves import Move, MoveRefused, Pair

TREE = {
    "a.jpg": b"a" * 3000,
    "run/b.raw": b"b" * 5000,
    "run/deep/c.bin": b"c" * 100,
    "z.txt": b"",
}
# How many step boundaries a whole move of TREE has; test_crash_point_counts holds them.
POINTS = {"copy": 36, "rename": 19, "exdev": 46}


class Crash(BaseException):
    pass


def write(root, files):
    for name, data in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


def read(root):
    if not root.exists():
        return {}
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def sha(data):
    return hashlib.sha256(data).hexdigest()


class World:
    def __init__(self, base, tree=TREE):
        self.source = base / "old"
        self.target = base / "new" / "here"
        self.journal = base / "journal"
        self.pointer = base / "pointer"
        self.tree = tree
        write(self.source, tree)
        (self.source / "empty").mkdir()
        self.pointer.write_text("old")
        self.seen = []
        self.crash_at = None

    def callbacks(self, **more):
        return {
            "switch": lambda: self.pointer.write_text("new"),
            "is_switched": lambda: self.pointer.read_text() == "new",
            "checkpoint": self.checkpoint,
        } | more

    def checkpoint(self, phase, detail):
        self.seen.append((phase, detail))
        if self.crash_at is not None and len(self.seen) - 1 == self.crash_at:
            self.crash_at = None
            raise Crash

    def create(self, pairs=None, **more):
        pairs = pairs or [(self.source, self.target)]
        return Move.create(pairs, self.journal, **self.callbacks(**more))

    def reopen(self, **more):
        (journal,) = moves.open_moves(self.journal)
        return Move.open(self.journal, journal["id"], **self.callbacks(**more))

    def nothing_lost(self):
        held = {sha(d) for root in (self.source, self.target) for d in read(root).values()}
        assert {sha(d) for d in self.tree.values()} <= held

    def assert_moved(self):
        assert read(self.target) == self.tree
        assert (self.target / "empty").is_dir()
        assert not self.source.exists()
        assert self.pointer.read_text() == "new"
        assert moves.open_moves(self.journal) == []

    def assert_untouched(self):
        assert read(self.source) == self.tree
        assert (self.source / "empty").is_dir()
        assert not self.target.parent.exists()
        assert self.pointer.read_text() == "old"


def use(monkeypatch, mode):
    if mode != "rename":
        monkeypatch.setattr(mounts, "same_device", lambda a, b: mode == "exdev")
    if mode == "exdev":
        rename = os.rename
        calls = []

        def crossing(a, b):
            if "new" in str(b):
                calls.append(a)
                if len(calls) == 3:
                    raise OSError(errno.EXDEV, "across")
            rename(a, b)

        monkeypatch.setattr(moves.os, "rename", crossing)


@pytest.mark.parametrize("mode", ["copy", "rename", "exdev"])
def test_a_whole_move(tmp_path, monkeypatch, mode):
    use(monkeypatch, mode)
    world = World(tmp_path)
    move = world.create()
    done = move.run()
    assert done["phase"] == "done"
    assert done["mode"] == ("rename" if mode == "rename" else "copy")
    assert done["files_done"] == done["files_total"] == len(TREE)
    assert done["bytes_done"] == done["bytes_total"] == sum(map(len, TREE.values()))
    assert done["message"] == "everything was moved"
    world.assert_moved()


@pytest.mark.parametrize("mode", ["copy", "rename", "exdev"])
def test_crash_point_counts(tmp_path, monkeypatch, mode):
    use(monkeypatch, mode)
    world = World(tmp_path)
    world.create().run()
    assert len(world.seen) == POINTS[mode]


@pytest.mark.parametrize("after", ["resume", "discard"])
@pytest.mark.parametrize(("mode", "point"), [(m, k) for m, n in POINTS.items() for k in range(n)])
def test_crash_at_every_step(tmp_path, monkeypatch, mode, point, after):
    use(monkeypatch, mode)
    world = World(tmp_path)
    world.crash_at = point
    move = world.create()
    with pytest.raises(Crash):
        move.run()
    world.nothing_lost()
    if not moves.open_moves(world.journal):
        world.assert_moved()  # the crash came after the last word was written
        return
    switched = world.pointer.read_text() == "new"
    again = world.reopen()
    if after == "discard" and again.discard():
        assert not switched
        world.assert_untouched()
        assert moves.open_moves(world.journal) == []
        return
    if after == "discard":
        assert switched
    state = again.resume()
    world.nothing_lost()
    if state["phase"] == "failed":
        # Interrupted renames are put back rather than carried on.
        assert mode != "copy" and state["rolled_back"]
        world.assert_untouched()
    else:
        assert state["phase"] == "done", state
        world.assert_moved()


@pytest.mark.parametrize("after", ["resume", "discard"])
@pytest.mark.parametrize("stop_after", [0, 1, 3000, 5000])
def test_crash_in_the_middle_of_a_file(tmp_path, monkeypatch, stop_after, after):
    use(monkeypatch, "copy")
    world = World(tmp_path)
    real = moves._copy_bytes
    written = [0]

    def torn(source, part, progress):
        data = source.read_bytes()
        if written[0] + len(data) >= stop_after:
            part.write_bytes(data[: stop_after - written[0]])
            raise Crash
        written[0] += len(data)
        return real(source, part, progress)

    monkeypatch.setattr(moves, "_copy_bytes", torn)
    with pytest.raises(Crash):
        world.create().run()
    world.nothing_lost()
    monkeypatch.setattr(moves, "_copy_bytes", real)
    if after == "discard":
        assert world.reopen().discard()
        world.assert_untouched()
    else:
        assert world.reopen().resume()["phase"] == "done"
        world.assert_moved()


@pytest.mark.parametrize("point", range(10))
def test_crash_while_discarding_at_the_switch(tmp_path, monkeypatch, point):
    use(monkeypatch, "copy")
    world = World(tmp_path)

    def stop(phase, detail):
        _raise_on(detail == "before switch")

    with pytest.raises(Crash):
        world.create(checkpoint=stop).run()
    world.crash_at = point
    with pytest.raises(Crash):
        world.reopen().discard()
    world.nothing_lost()
    if not moves.open_moves(world.journal):
        world.assert_untouched()
        return
    assert world.reopen().resume()["phase"] == "done"
    world.assert_moved()


def _raise_on(condition):
    if condition:
        raise Crash


def test_a_corrupted_copy_is_copied_again(tmp_path, monkeypatch):
    use(monkeypatch, "copy")
    world = World(tmp_path)

    def flip(phase, detail):
        if detail == "before verify a.jpg" and not flipped:
            flipped.append(True)
            (world.target / "a.jpg").write_bytes(b"x" * 3000)

    flipped = []
    assert world.create(checkpoint=flip).run()["phase"] == "done"
    assert flipped
    world.assert_moved()


def test_a_copy_that_never_reads_back_fails(tmp_path, monkeypatch):
    use(monkeypatch, "copy")
    world = World(tmp_path)

    def flip(phase, detail):
        if detail in ("before verify a.jpg", "after copy a.jpg") and phase == "verifying":
            (world.target / "a.jpg").write_bytes(b"x" * 3000)

    state = world.create(checkpoint=flip).run()
    assert state["phase"] == "failed"
    assert "does not read back" in state["error"]
    assert read(world.source) == TREE
    assert world.pointer.read_text() == "old"


def test_resume_copies_again_what_no_longer_matches(tmp_path, monkeypatch):
    use(monkeypatch, "copy")
    world = World(tmp_path)

    def stop(phase, detail):
        _raise_on(detail == "before verify a.jpg")

    with pytest.raises(Crash):
        world.create(checkpoint=stop).run()
    (world.target / "a.jpg").write_bytes(b"x" * 3000)
    assert world.reopen().resume()["phase"] == "done"
    world.assert_moved()


def test_a_damaged_source_keeps_its_old_copy(tmp_path, monkeypatch):
    use(monkeypatch, "copy")
    world = World(tmp_path)

    def expected(source_dir, relpath):
        assert source_dir == world.source
        return sha(b"what it was") if relpath == "run/b.raw" else None

    state = world.create(expected_sha256=expected).run()
    assert state["phase"] == "done"
    assert state["damaged"] == [str(world.source / "run/b.raw")]
    assert "old copies were kept" in state["message"]
    assert read(world.source) == {"run/b.raw": TREE["run/b.raw"]}
    assert read(world.target) == TREE


def test_a_damaged_source_stays_known_after_a_crash(tmp_path, monkeypatch):
    use(monkeypatch, "copy")
    world = World(tmp_path)

    def stop(phase, detail):
        _raise_on(detail == "before switch")

    expected = lambda d, r: "0" * 64 if r == "a.jpg" else None  # noqa: E731
    with pytest.raises(Crash):
        world.create(expected_sha256=expected, checkpoint=stop).run()
    state = world.reopen().resume()
    assert state["damaged"] == [str(world.source / "a.jpg")]
    assert read(world.source) == {"a.jpg": TREE["a.jpg"]}


def test_a_full_disk_leaves_the_old_location_whole(tmp_path, monkeypatch):
    use(monkeypatch, "copy")
    world = World(tmp_path)
    real = moves._copy_bytes

    def full(source, part, progress):
        if source.name == "b.raw":
            part.write_bytes(b"bb")
            raise OSError(errno.ENOSPC, "No space left on device")
        return real(source, part, progress)

    monkeypatch.setattr(moves, "_copy_bytes", full)
    state = world.create().run()
    assert state["phase"] == "failed"
    assert "No space" in state["error"]
    assert read(world.source) == TREE
    assert not list(world.target.rglob("*.recce-part"))
    monkeypatch.setattr(moves, "_copy_bytes", real)
    assert [j["phase"] for j in moves.open_moves(world.journal)] == ["failed"]
    assert world.reopen().discard()
    world.assert_untouched()


@pytest.mark.parametrize("error", [errno.ENOSPC, errno.EACCES])
def test_a_rename_that_fails_puts_everything_back(tmp_path, monkeypatch, error):
    world = World(tmp_path)
    rename = os.rename

    def fail(a, b):
        if str(b).endswith("here/run"):
            raise OSError(error, "refused")
        rename(a, b)

    monkeypatch.setattr(moves.os, "rename", fail)
    state = world.create().run()
    assert state["phase"] == "failed" and state["rolled_back"]
    world.assert_untouched()
    assert moves.open_moves(world.journal) == []


def test_nesting_is_refused_both_ways(tmp_path):
    world = World(tmp_path)
    for source, target in (
        (world.source, world.source / "inner"),
        (world.source / "run", world.source),
        (world.source, world.source),
    ):
        found = moves.plan([(source, target)], world.journal)
        assert "inside" in found["refusal"]
    with pytest.raises(MoveRefused):
        world.create([(world.source, world.source / "inner")])


def test_a_link_to_the_source_is_not_another_folder(tmp_path):
    world = World(tmp_path)
    (tmp_path / "alias").symlink_to(world.source)
    found = moves.plan([(world.source, tmp_path / "alias" / "sub")], world.journal)
    assert "inside" in found["refusal"]


@pytest.mark.parametrize("where", ["run/link", "link"])
def test_a_symlink_in_the_source_is_refused(tmp_path, where):
    world = World(tmp_path)
    (world.source / where).symlink_to(world.source / "a.jpg")
    refusal = moves.plan([(world.source, world.target)], world.journal)["refusal"]
    assert str(world.source / where) in refusal and "symbolic link" in refusal


def test_other_refusals(tmp_path):
    world = World(tmp_path)
    journal = world.journal
    assert "not there" in moves.plan([(tmp_path / "gone", world.target)], journal)["refusal"]
    assert "journal" in moves.plan([(world.source, world.target)], world.source / "j")["refusal"]
    pair = Pair(world.source, world.target, ("../x",))
    assert "not a path inside" in moves.plan([pair], journal)["refusal"]
    write(world.target, {"other": b"o"})
    assert "not empty" in moves.plan([(world.source, world.target)], journal)["refusal"]
    listed = Pair(world.source, world.target, ("a.jpg",))
    assert moves.plan([listed], journal)["refusal"] is None
    write(world.target, {"a.jpg": b"theirs"})
    assert "already there" in moves.plan([listed], journal)["refusal"]
    other = Pair(world.source, tmp_path / "other", ("a.jpg",))
    twice = [Pair(world.source, tmp_path / "third", ("a.jpg",)), other]
    assert "twice" in moves.plan(twice, journal)["refusal"]
    write(world.source, {"x.recce-part": b"p"})
    assert "part file" in moves.plan([(world.source, tmp_path / "t")], journal)["refusal"]


def test_names_that_differ_only_in_case_are_refused(tmp_path, monkeypatch):
    world = World(tmp_path)
    scan = moves._scan

    def two(pairs):
        dirs, files = scan(pairs)
        return dirs, [*files, {**files[0], "rel": files[0]["rel"].upper()}]

    monkeypatch.setattr(moves, "_scan", two)
    assert "only in case" in moves.plan([(world.source, world.target)], world.journal)["refusal"]


def test_an_unfinished_move_holds_its_folders(tmp_path):
    world = World(tmp_path)
    world.create()
    found = moves.plan([(world.source, tmp_path / "elsewhere")], world.journal)
    assert "unfinished" in found["refusal"]


def test_plan_and_free_space(tmp_path, monkeypatch):
    world = World(tmp_path)
    found = moves.plan([(world.source, world.target)], world.journal)
    assert (found["mode"], found["files"], found["bytes"]) == ("rename", 4, 8100)
    assert found["free_bytes"] > 0 and found["refusal"] is None
    monkeypatch.setattr(limits, "FREE_RESERVE_BYTES", 10**18)
    assert moves.plan([(world.source, world.target)], world.journal)["refusal"] is None
    use(monkeypatch, "copy")
    refused = moves.plan([(world.source, world.target)], world.journal)
    assert "not enough room" in refused["refusal"]
    assert not world.target.parent.exists()


@pytest.mark.parametrize("mode", ["copy", "rename"])
def test_listed_paths_to_two_places(tmp_path, monkeypatch, mode):
    use(monkeypatch, mode)
    world = World(tmp_path)
    one, two = tmp_path / "one", tmp_path / "two"
    write(one, {"unrelated": b"u"})
    pairs = [Pair(world.source, one, ("run/deep",)), Pair(world.source, two, ("a.jpg", "absent"))]
    move = world.create(pairs)
    assert move.run()["phase"] == "done"
    assert read(one) == {"unrelated": b"u", "run/deep/c.bin": TREE["run/deep/c.bin"]}
    assert read(two) == {"a.jpg": TREE["a.jpg"]}
    assert read(world.source) == {"run/b.raw": TREE["run/b.raw"], "z.txt": b""}
    assert not (world.source / "run" / "deep").exists()
    assert move.status()["left"] == []


@pytest.mark.parametrize("how", ["cancel", "discard"])
def test_a_foreign_file_in_the_target_is_never_deleted(tmp_path, monkeypatch, how):
    use(monkeypatch, "copy")
    world = World(tmp_path)

    def act(phase, detail):
        if detail == "after copy a.jpg":
            write(world.target, {"mine.txt": b"mine", "run/mine": b"m"})
            if how == "cancel":
                assert move.cancel()
            else:
                raise Crash

    move = world.create(checkpoint=act)
    if how == "cancel":
        assert move.run()["phase"] == "cancelled"
    else:
        with pytest.raises(Crash):
            move.run()
        assert world.reopen().discard()
    assert read(world.target) == {"mine.txt": b"mine", "run/mine": b"m"}
    assert read(world.source) == TREE


def test_a_foreign_file_where_the_move_would_write_is_not_replaced(tmp_path, monkeypatch):
    use(monkeypatch, "copy")
    world = World(tmp_path)

    def act(phase, detail):
        if detail == "before copy run/b.raw" and not (world.target / "run/b.raw").exists():
            write(world.target, {"run/b.raw": b"theirs"})

    state = world.create(checkpoint=act).run()
    assert state["phase"] == "failed"
    assert "already there" in state["error"]
    assert world.reopen().discard()
    assert read(world.target) == {"run/b.raw": b"theirs"}


def test_discard_keeps_a_copy_whose_source_is_gone(tmp_path, monkeypatch):
    use(monkeypatch, "copy")
    world = World(tmp_path)

    def stop(phase, detail):
        _raise_on(detail == "before switch")

    with pytest.raises(Crash):
        world.create(checkpoint=stop).run()
    (world.source / "a.jpg").unlink()
    move = world.reopen()
    assert move.discard()
    assert read(world.target) == {"a.jpg": TREE["a.jpg"]}
    assert move.status()["strays"] == [str(world.target / "a.jpg")]


def test_discard_without_the_source_does_nothing(tmp_path, monkeypatch):
    use(monkeypatch, "copy")
    world = World(tmp_path)

    def stop(phase, detail):
        _raise_on(detail == "before switch")

    with pytest.raises(Crash):
        world.create(checkpoint=stop).run()
    world.source.rename(tmp_path / "unplugged")
    move = world.reopen()
    assert not move.discard()
    assert move.resume()["phase"] in ("switching", "failed")
    assert read(world.target) == TREE
    assert world.pointer.read_text() == "old"


def test_discard_keeps_a_copy_whose_source_was_cut_short(tmp_path, monkeypatch):
    use(monkeypatch, "copy")
    world = World(tmp_path)

    def stop(phase, detail):
        _raise_on(detail == "before switch")

    with pytest.raises(Crash):
        world.create(checkpoint=stop).run()
    (world.source / "a.jpg").write_bytes(b"")
    assert world.reopen().discard()
    assert read(world.target) == {"a.jpg": TREE["a.jpg"]}


def test_resume_reads_the_source_again(tmp_path, monkeypatch):
    use(monkeypatch, "copy")
    world = World(tmp_path)

    def stop(phase, detail):
        _raise_on(detail == "before verify a.jpg")

    with pytest.raises(Crash):
        world.create(checkpoint=stop).run()
    before = os.stat(world.source / "a.jpg")
    (world.source / "a.jpg").write_bytes(b"n" * 3000)
    os.utime(world.source / "a.jpg", ns=(before.st_atime_ns, before.st_mtime_ns))
    assert world.reopen().resume()["phase"] == "done"
    assert read(world.target) == TREE | {"a.jpg": b"n" * 3000}


def test_changes_before_the_switch_stop_the_move(tmp_path, monkeypatch):
    use(monkeypatch, "copy")
    world = World(tmp_path)

    def act(phase, detail):
        if detail == "before verify a.jpg" and not (world.source / "new.jpg").exists():
            write(world.source, {"new.jpg": b"new", "a.jpg": b"edited"})

    state = world.create(checkpoint=act).run()
    assert state["phase"] == "failed" and "changed" in state["error"]
    assert world.pointer.read_text() == "old"
    assert world.reopen().resume()["phase"] == "done"
    assert read(world.target) == TREE | {"new.jpg": b"new", "a.jpg": b"edited"}
    assert not world.source.exists()


def test_changes_after_the_switch_are_kept_and_reported(tmp_path, monkeypatch):
    use(monkeypatch, "copy")
    world = World(tmp_path)

    def act(phase, detail):
        if detail == "after switch":
            (world.source / "a.jpg").write_bytes(b"longer" * 1000)
            os.utime(world.source / "run/b.raw", ns=(1, 1))
            write(world.source, {"late.jpg": b"late"})

    state = world.create(checkpoint=act).run()
    assert state["phase"] == "done"
    assert set(read(world.source)) == {"a.jpg", "run/b.raw", "late.jpg"}
    assert {k["path"] for k in state["kept"]} == {
        str(world.source / "a.jpg"),
        str(world.source / "run/b.raw"),
    }
    assert str(world.source / "late.jpg") in state["left"]
    assert "3 files are still in the old location" in state["message"]


def test_a_target_that_vanished_keeps_the_old_copy(tmp_path, monkeypatch):
    use(monkeypatch, "copy")
    world = World(tmp_path)

    def stop(phase, detail):
        _raise_on(detail == "before remove a.jpg")

    with pytest.raises(Crash):
        world.create(checkpoint=stop).run()
    shutil.rmtree(world.target)
    state = world.reopen().resume()
    assert state["phase"] == "removing" and "nothing was removed" in state["error"]
    assert read(world.source) == TREE


def test_removal_waits_for_the_pointer(tmp_path, monkeypatch):
    use(monkeypatch, "copy")
    world = World(tmp_path)

    def stop(phase, detail):
        _raise_on(detail == "before remove a.jpg")

    with pytest.raises(Crash):
        world.create(checkpoint=stop).run()
    world.pointer.write_text("old")
    state = world.reopen().resume()
    assert state["phase"] == "removing" and "nothing was removed" in state["error"]
    assert read(world.source) == TREE


def test_another_disk_at_the_same_place_is_refused(tmp_path, monkeypatch):
    use(monkeypatch, "copy")
    world = World(tmp_path)
    move = world.create()
    monkeypatch.setattr(moves, "_mount_point", lambda path, table: "/elsewhere")
    state = move.run()
    assert state["phase"] == "failed" and "not the one" in state["error"]
    assert read(world.source) == TREE


def test_cancel_before_the_switch(tmp_path, monkeypatch):
    use(monkeypatch, "copy")
    world = World(tmp_path)

    def act(phase, detail):
        if detail == "after verify a.jpg":
            thread = threading.Thread(target=lambda: answers.append(move.cancel()))
            thread.start()
            thread.join()

    answers = []
    move = world.create(checkpoint=act)
    assert move.run()["phase"] == "cancelled"
    assert answers == [True]
    world.assert_untouched()
    assert moves.open_moves(world.journal) == []


def test_cancel_of_renames_puts_them_back(tmp_path):
    world = World(tmp_path)

    def act(phase, detail):
        if detail == "after rename a.jpg":
            move.cancel()

    move = world.create(checkpoint=act)
    assert move.run()["phase"] == "cancelled"
    world.assert_untouched()


def test_cancel_after_the_switch_is_refused(tmp_path, monkeypatch):
    use(monkeypatch, "copy")
    world = World(tmp_path)

    def act(phase, detail):
        if detail in ("before switch", "before remove a.jpg"):
            answers.append(move.cancel())

    answers = []
    move = world.create(checkpoint=act)
    assert move.run()["phase"] == "done"
    assert answers == [False, False]
    world.assert_moved()


@pytest.mark.parametrize("switched", [True, False])
def test_resume_while_switching(tmp_path, monkeypatch, switched):
    use(monkeypatch, "copy")
    world = World(tmp_path)
    calls = []

    def stop(phase, detail):
        _raise_on(detail == ("after switch" if switched else "before switch"))

    def switch():
        calls.append(True)
        world.pointer.write_text("new")

    with pytest.raises(Crash):
        world.create(checkpoint=stop, switch=switch).run()
    calls.clear()
    assert world.reopen(switch=switch).resume()["phase"] == "done"
    assert len(calls) == (0 if switched else 1)
    world.assert_moved()


def test_unswitched_with_newer_files_copies_them_first(tmp_path, monkeypatch):
    use(monkeypatch, "copy")
    world = World(tmp_path)

    def stop(phase, detail):
        _raise_on(detail == "before switch")

    with pytest.raises(Crash):
        world.create(checkpoint=stop).run()
    write(world.source, {"later.jpg": b"later"})
    assert world.reopen().resume()["phase"] == "done"
    assert read(world.target) == TREE | {"later.jpg": b"later"}
    assert not world.source.exists()


def test_a_switch_that_raises_is_tried_again(tmp_path):
    world = World(tmp_path)

    def broken():
        raise OSError("read-only home")

    state = world.create(switch=broken).run()
    assert state["phase"] == "switching" and state["error"] == "read-only home"
    assert world.reopen().resume()["phase"] == "done"
    world.assert_moved()


def test_times_and_permissions_are_kept(tmp_path, monkeypatch):
    use(monkeypatch, "copy")
    world = World(tmp_path)
    os.chmod(world.source / "a.jpg", 0o440)
    os.utime(world.source / "a.jpg", ns=(10**18, 10**18))
    os.chmod(world.source / "run", 0o700)
    world.create().run()
    found = os.stat(world.target / "a.jpg")
    assert (found.st_mode & 0o777, found.st_mtime_ns) == (0o440, 10**18)
    assert os.stat(world.target / "run").st_mode & 0o777 == 0o700


def test_seconds_left(tmp_path, monkeypatch):
    use(monkeypatch, "copy")
    world = World(tmp_path)
    clock = [0.0]
    monkeypatch.setattr(moves.time, "monotonic", lambda: clock[0])
    seen = {}

    def act(phase, detail):
        if detail == "after copy a.jpg":
            seen["early"] = move.status()
            clock[0] = 10.0
            seen["later"] = move.status()

    move = world.create(checkpoint=act)
    assert move.status()["seconds_left"] is None
    move.run()
    assert seen["early"]["seconds_left"] is None
    assert seen["early"]["current"] == "a.jpg"
    assert seen["later"]["seconds_left"] == pytest.approx(10 * 5100 / 3000)


def test_a_cut_manifest_line_is_passed_over(tmp_path, monkeypatch):
    use(monkeypatch, "copy")
    world = World(tmp_path)

    def stop(phase, detail):
        _raise_on(detail == "after copy a.jpg")

    move = world.create(checkpoint=stop)
    with pytest.raises(Crash):
        move.run()
    with open(world.journal / f"{move.id}.manifest.jsonl", "ab") as out:
        out.write(b'{"t": "cla')
    assert world.reopen().resume()["phase"] == "done"
    world.assert_moved()


@pytest.mark.parametrize("stop_at", ["before switch", "after switch", "before remove a.jpg"])
def test_a_later_run_reads_the_new_copy_before_removing(tmp_path, monkeypatch, stop_at):
    use(monkeypatch, "copy")
    world = World(tmp_path)

    def stop(phase, detail):
        _raise_on(detail == stop_at)

    with pytest.raises(Crash):
        world.create(checkpoint=stop).run()
    target = world.target / "a.jpg"
    before = os.stat(target)
    target.write_bytes(b"x" * 3000)
    os.utime(target, ns=(before.st_atime_ns, before.st_mtime_ns))
    state = world.reopen().resume()
    assert state["phase"] == "done"
    assert state["damaged"] == [str(world.source / "a.jpg")]
    assert "old copies were kept" in state["message"]
    assert str(world.source / "a.jpg") in state["message"]
    assert read(world.source) == {"a.jpg": TREE["a.jpg"]}


def test_the_run_that_verified_does_not_read_twice(tmp_path, monkeypatch):
    use(monkeypatch, "copy")
    world = World(tmp_path)
    real = moves._hash_from_disk
    read_back = []
    monkeypatch.setattr(moves, "_hash_from_disk", lambda p: read_back.append(p) or real(p))
    assert world.create().run()["phase"] == "done"
    assert len(read_back) == len(TREE)
    world.assert_moved()


def test_attributes_that_cannot_be_copied_are_counted(tmp_path, monkeypatch):
    use(monkeypatch, "copy")
    world = World(tmp_path)

    def refuse(*args, **kwargs):
        raise OSError(errno.ENOTSUP, "not supported")

    monkeypatch.setattr(moves.shutil, "copystat", refuse)
    state = world.create().run()
    assert state["phase"] == "done"
    assert state["metadata_lost"] == len(TREE)
    assert "without some of their attributes" in state["message"]
    world.assert_moved()


@pytest.mark.skipif(not hasattr(os, "setxattr"), reason="Python has no xattr calls here")
def test_an_extended_attribute_survives(tmp_path, monkeypatch):
    use(monkeypatch, "copy")
    world = World(tmp_path)
    try:
        os.setxattr(world.source / "a.jpg", "user.recce", b"kept")
    except OSError:
        pytest.skip("this filesystem takes no user attributes")
    assert world.create().run()["metadata_lost"] == 0
    assert os.getxattr(world.target / "a.jpg", "user.recce") == b"kept"


@pytest.mark.skipif(not hasattr(os, "chflags"), reason="no file flags here")
def test_file_flags_survive(tmp_path, monkeypatch):
    use(monkeypatch, "copy")
    world = World(tmp_path)
    os.chflags(world.source / "a.jpg", stat.UF_HIDDEN)
    assert world.create().run()["metadata_lost"] == 0
    assert os.stat(world.target / "a.jpg").st_flags & stat.UF_HIDDEN


def _libc():
    libc = ctypes.CDLL(None, use_errno=True)
    args = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_void_p, ctypes.c_size_t]
    libc.setxattr.argtypes = [*args, ctypes.c_uint32, ctypes.c_int]
    libc.getxattr.argtypes = [*args, ctypes.c_uint32, ctypes.c_int]
    libc.getxattr.restype = ctypes.c_ssize_t
    return libc


@pytest.mark.skipif(sys.platform != "darwin", reason="copyfile(3) is macOS")
@pytest.mark.parametrize("mode", [0o644, 0o440])
def test_a_mac_extended_attribute_survives(tmp_path, monkeypatch, mode):
    use(monkeypatch, "copy")
    world = World(tmp_path)
    source = os.fsencode(world.source / "a.jpg")
    libc = _libc()
    assert libc.setxattr(source, b"user.recce", b"kept", 4, 0, 0) == 0
    os.chmod(world.source / "a.jpg", mode)
    assert world.create().run()["metadata_lost"] == 0
    target = os.fsencode(world.target / "a.jpg")
    value = ctypes.create_string_buffer(16)
    size = libc.getxattr(target, b"user.recce", value, 16, 0, 0)
    assert value.raw[: max(size, 0)] == b"kept"
    assert os.stat(world.target / "a.jpg").st_mode & 0o777 == mode


@pytest.mark.parametrize("failure", ["no library", "refused"])
def test_a_failing_copyfile_is_counted_not_fatal(tmp_path, monkeypatch, failure):
    use(monkeypatch, "copy")
    world = World(tmp_path)

    class Library:
        def __init__(self, *args, **kwargs):
            if failure == "no library":
                raise OSError("not found")
            self.copyfile = lambda *a: -1

    monkeypatch.setattr(moves.sys, "platform", "darwin")
    monkeypatch.setattr(moves.ctypes, "CDLL", Library)
    monkeypatch.setattr(mounts, "mount_table", lambda: [])
    state = world.create().run()
    assert state["phase"] == "done"
    assert state["metadata_lost"] == len(TREE)
    world.assert_moved()
