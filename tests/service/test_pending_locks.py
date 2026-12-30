"""The lock that lets one Studio at a time write into a catalog."""

import os

from recon.service import pending


def test_a_lock_let_go_is_free_while_a_copy_of_its_file_is_open(tmp_path):
    """A program being started holds copies of the Studio's open files for a moment. Letting go by
    closing alone left the lock with the copy, and the next run was refused."""
    locks = pending.Locks(pending.CAPTURE)
    assert locks.hold(tmp_path)
    copy = os.dup(locks._held[tmp_path].fileno())
    try:
        locks.release(tmp_path)
        assert locks.hold(tmp_path)
        assert not pending.Locks(pending.CAPTURE).hold(tmp_path)  # another Studio still waits
    finally:
        os.close(copy)
        locks.end()


def test_a_replaced_lock_file_leaves_no_lock_on_the_old_one(tmp_path):
    locks = pending.Locks(pending.CAPTURE)
    assert locks.hold(tmp_path)
    path = tmp_path / pending.CAPTURE
    path.rename(path.with_suffix(".old"))
    assert locks.hold(tmp_path)
    assert path.is_file()
    locks.end()
