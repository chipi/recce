"""What the desktop shell waits before it kills the Studio is longer than the Studio's own worst
case, and each number is kept in one place."""

import re
import threading
import time
from pathlib import Path

from recon.local import supervisor
from recon.local.supervisor import LocalCompute
from recon.preview import session
from recon.service import agent_view, app, programs_api, stopping

DESKTOP = Path(__file__).resolve().parents[2] / "apps" / "desktop"


def shell_stop_s() -> float:
    said = (DESKTOP / "lib" / "limits.mjs").read_text()
    return int(re.search(r"export const STOP_MS = ([\d_]+);", said).group(1)) / 1000


def test_the_worst_case_is_the_sum_of_what_a_stop_waits_for():
    assert app.SHUTDOWN_WAIT_S == stopping.IMPORTS_S
    assert agent_view.CLOSE_S == stopping.COACH_S
    assert programs_api.CLOSE_S == stopping.PROGRAMS_S
    assert session.PREVIEW_S == stopping.PREVIEW_S
    assert (supervisor.NODE_STOP_S, supervisor.SERVER_STOP_S, supervisor.THREAD_WAIT_S) == (
        stopping.NODE_STOP_S,
        stopping.SERVER_STOP_S,
        stopping.THREAD_WAIT_S,
    )
    assert stopping.WORST_CASE_S == sum(
        (
            stopping.REQUESTS_S,
            stopping.THREAD_WAIT_S,
            stopping.NODE_STOP_S,
            stopping.SERVER_STOP_S,
            stopping.COACH_S,
            stopping.IMPORTS_S,
            stopping.PROGRAMS_S,
            stopping.PREVIEW_S,
        )
    )


def test_the_shell_waits_longer_than_the_studio_can_take():
    assert stopping.WORST_CASE_S < stopping.ORPHAN_GRACE_S < shell_stop_s()
    main = (DESKTOP / "main.mjs").read_text()
    assert "STOP_MS =" not in main, "the shell's limit is in lib/limits.mjs alone"


def test_the_launcher_gives_a_killed_shells_studio_the_same_time():
    launcher = (DESKTOP / "python" / "supervised.py").read_text()
    assert "watch_parent(grace_s=ORPHAN_GRACE_S)" in launcher


def test_a_stop_does_not_wait_for_a_supervisor_that_hangs(tmp_path, monkeypatch):
    """A request the thread is in cannot be broken off: the stop goes on without it, and the
    thread starts nothing afterwards."""
    monkeypatch.setattr(supervisor, "THREAD_WAIT_S", 0.3)
    hung, release = threading.Event(), threading.Event()
    refused = []

    def stuck(self):
        hung.set()
        release.wait(30)
        try:
            self._spawn("node", [], {})
        except BaseException as exc:
            refused.append(type(exc).__name__)
            raise

    monkeypatch.setattr(LocalCompute, "_bring_up", stuck)
    one = LocalCompute(tmp_path, "Test Studio")
    one.start()
    assert hung.wait(5)
    began = time.monotonic()
    one.stop()
    assert time.monotonic() - began < 5
    release.set()
    one._thread.join(5)
    assert refused == ["_StoppingError"] and not one.pids()
