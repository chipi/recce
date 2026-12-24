"""The Studio's notifications (recon.service.notices)."""

import threading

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
