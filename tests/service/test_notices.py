"""The Studio's notifications (recon.service.notices)."""

import threading
from pathlib import Path

from recon.service.notices import Notices, watch_nodes


def test_notices_are_kept_newest_first_and_marked_read(tmp_path):
    n = Notices(tmp_path)
    first = n.add("job_done", "success", "Full pass of Desk is done")
    n.add("job_failed", "error", "Full pass of Room failed", "no GPU")
    listed = n.list()
    assert [x["kind"] for x in listed["notices"]] == ["job_failed", "job_done"]
    assert listed["unread"] == 2
    assert n.mark_read([first["id"]]) == 1 and n.list()["unread"] == 1
    assert n.mark_read() == 1 and Notices(tmp_path).list()["unread"] == 0  # kept on disk


def test_a_node_going_offline_and_back_is_said_once_each(tmp_path):
    n = Notices(tmp_path)
    states = iter([
        [{"id": "a", "name": "x3", "state": "idle"}],
        [{"id": "a", "name": "x3", "state": "busy"}],
        [{"id": "a", "name": "x3", "state": "offline"}],
        [{"id": "a", "name": "x3", "state": "offline"}],
        [{"id": "a", "name": "x3", "state": "idle"}],
    ])  # fmt: skip
    stop = threading.Event()

    def fetch():
        try:
            return next(states)
        except StopIteration:
            stop.set()
            raise RuntimeError("done") from None

    watch_nodes(n, fetch, stop, every_s=0)
    assert [x["kind"] for x in n.list()["notices"]] == ["node_back", "node_offline"]


def test_two_studios_of_one_home_do_not_take_each_others_file(tmp_path, monkeypatch):
    """A Studio that is closing still writes while the next one starts."""
    first, second = Notices(tmp_path), Notices(tmp_path)
    real = Path.replace

    def meanwhile(self, target):
        monkeypatch.setattr(Path, "replace", real)
        second.add("job_done", "success", "the other")
        return real(self, target)

    monkeypatch.setattr(Path, "replace", meanwhile)
    first.add("job_done", "success", "mine")

    assert first.list()["notices"][0]["title"] == "mine"


def test_a_notice_that_cannot_be_kept_does_not_fail_what_it_tells_of(tmp_path):
    home = tmp_path / "home"
    home.write_text("a file where the folder should be")

    assert Notices(home).add("job_done", "success", "Full pass is done")["title"]
