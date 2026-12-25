"""A disk that is away while a move runs, resumes or is discarded (the second review of the move
code). "Away" here is as the system shows it: the mount is gone from the table and the folder is
not there."""

import os
import shutil

import pytest

from recon.project import mounts, moves
from recon.project.moves import Move


class Die(BaseException):
    pass


@pytest.fixture
def disk(tmp_path, monkeypatch):
    """A second disk that can be taken out and put back."""

    class Disk:
        path = tmp_path / "disk"
        away = False

        def unplug(self):
            self.path.rename(tmp_path / "unplugged")
            self.away = True

        def plug(self):
            # Empty folders may have been made where the disk was; never a file.
            if self.path.exists():
                assert not [p for p in self.path.rglob("*") if p.is_file()]
                shutil.rmtree(self.path)
            (tmp_path / "unplugged").rename(self.path)
            self.away = False

        def files(self):
            return sorted(
                p.relative_to(self.path).as_posix() for p in self.path.rglob("*") if p.is_file()
            )

    found = Disk()
    found.path.mkdir()
    entry = {"fs_type": "apfs", "local": True}
    table = [
        {"mount_point": "/", "source": "a", **entry},
        {"mount_point": os.path.realpath(found.path), "source": "b", **entry},
    ]
    monkeypatch.setattr(mounts, "mount_table", lambda: table[:1] if found.away else table)
    return found


def two_folders(disk):
    for name, data in (("a/1", "1"), ("b/2", "2")):
        path = disk.path / "old" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(data)


CALLBACKS = {"switch": lambda: None, "is_switched": lambda: False}


def die_at(step):
    def checkpoint(phase, detail):
        if detail.startswith(step):
            raise Die

    return checkpoint


def test_a_half_renamed_move_with_its_disk_away_stays_open(tmp_path, disk):
    two_folders(disk)
    journal = tmp_path / "journal"
    move = Move.create(
        [(disk.path / "old", disk.path / "new")],
        journal,
        checkpoint=die_at("after rename"),
        **CALLBACKS,
    )
    with pytest.raises(Die):
        move.run()
    disk.unplug()
    said = Move.open(journal, move.id, **CALLBACKS).resume()
    assert said["rolled_back"] is False and said["error"]
    assert [j["id"] for j in moves.open_moves(journal)] == [move.id]
    disk.plug()
    Move.open(journal, move.id, **CALLBACKS).resume()
    assert disk.files() == ["old/a/1", "old/b/2"]
    assert moves.open_moves(journal) == []


def test_a_disk_taken_out_between_renames_leaves_the_move_open(tmp_path, disk):
    two_folders(disk)
    journal = tmp_path / "journal"

    def pull(phase, detail):
        if detail.startswith("after rename"):
            disk.unplug()

    move = Move.create(
        [(disk.path / "old", disk.path / "new")], journal, checkpoint=pull, **CALLBACKS
    )
    said = move.run()
    assert said["rolled_back"] is False
    assert [j["id"] for j in moves.open_moves(journal)] == [move.id]
    disk.plug()
    Move.open(journal, move.id, **CALLBACKS).resume()
    assert disk.files() == ["old/a/1", "old/b/2"]


@pytest.mark.parametrize("when", ["copying", "after verify"])
def test_an_unswitched_move_to_a_disk_that_is_gone_can_be_discarded(
    tmp_path, disk, monkeypatch, when
):
    monkeypatch.setattr(mounts, "same_device", lambda a, b: False)
    source = tmp_path / "source"
    source.mkdir()
    (source / "f").write_text("f")
    (source / "g").write_text("gg")
    journal = tmp_path / "journal"
    step = "after copy" if when == "copying" else "after verify"
    move = Move.create([(source, disk.path / "t")], journal, checkpoint=die_at(step), **CALLBACKS)
    with pytest.raises(Die):
        move.run()
    disk.unplug()
    again = Move.open(journal, move.id, **CALLBACKS)
    assert again.discard(gone_ok=True), again.status()["error"]
    assert moves.open_moves(journal) == [] and (source / "f").read_text() == "f"
    # What is on the disk is remembered, and can be seen and removed once it is back.
    disk.plug()
    closed = Move.open(journal, move.id, **CALLBACKS)
    left = [str(path) for path, _, _ in closed.old_copies()]
    assert str(disk.path / "t" / "f") in left
    closed.remove_old_copies()
    assert disk.files() == [] or (disk.files() == ["t/g"] and when == "copying")
    assert (source / "f").is_file() and (source / "g").is_file()
