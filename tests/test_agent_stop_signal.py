"""A node that is asked to stop ends through its own handler, so that a task being run is handed
back. pycolmap's logging library takes SIGTERM for itself when it is first loaded: a handler set
before that is lost, and the node dies with "*** Aborted" instead."""

import signal
import subprocess
import sys

import pytest

pytest.importorskip("pycolmap")

SCRIPT = """
import os, signal, sys, time
from recon.agent.__main__ import stop_hands_back
from recon.agent.capabilities import probe
stop_hands_back()
probe()
try:
    os.kill(os.getpid(), signal.SIGTERM)
    time.sleep(10)
    print("NOT STOPPED", flush=True)
finally:
    print("HANDED BACK", flush=True)
"""


def test_a_node_asked_to_stop_after_its_probe_ends_through_its_own_handler():
    done = subprocess.run(  # noqa: S603
        [sys.executable, "-c", SCRIPT], capture_output=True, text=True, timeout=120, check=False
    )
    assert "Aborted" not in done.stderr, done.stderr[-600:]
    assert done.stdout.split() == ["HANDED", "BACK"], done.stdout
    assert done.returncode == 0


WHILE_LOADING = """
import os, signal, sys, threading, time
from recon.supervised import hold_stop
hold_stop()  # before the import below starts the first threads, as `recon agent run` does
from recon.agent.__main__ import stop_hands_back
def stop_as_soon_as_it_loads():
    while "pycolmap" not in sys.modules:
        time.sleep(0.0005)
    os.kill(os.getpid(), signal.SIGTERM)
threading.Thread(target=stop_as_soon_as_it_loads, daemon=True).start()
stop_hands_back()
time.sleep(10)
print("NOT STOPPED", flush=True)
"""


def test_a_stop_that_arrives_while_pycolmap_loads_ends_the_node_at_once():
    done = subprocess.run(  # noqa: S603
        [sys.executable, "-c", WHILE_LOADING],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert "Aborted" not in done.stderr, done.stderr[-600:]
    assert "NOT STOPPED" not in done.stdout
    assert done.returncode == 0


ANOTHER_THREAD = """
import signal, threading, time
from recon.agent.__main__ import stop_hands_back
other = threading.Thread(target=time.sleep, args=(60,), daemon=True)
other.start()
stop_hands_back()
started = time.monotonic()
try:
    signal.pthread_kill(other.ident, signal.SIGTERM)
    time.sleep(30)
    print("NOT STOPPED", flush=True)
finally:
    print("HANDED BACK", round(time.monotonic() - started) <= 3, flush=True)
"""


@pytest.mark.skipif(not hasattr(signal, "pthread_kill"), reason="needs signals to a thread")
def test_a_stop_given_to_another_thread_wakes_the_sleeping_main_thread():
    done = subprocess.run(  # noqa: S603
        [sys.executable, "-c", ANOTHER_THREAD],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert done.stdout.split() == ["HANDED", "BACK", "True"], done.stdout + done.stderr[-400:]
    assert done.returncode == 0
