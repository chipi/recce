"""Children that fail as a real one can: for the tests of the shape jobs."""

import os
import signal
import time


def killed(inputs, params, workdir):
    os.kill(os.getpid(), signal.SIGKILL)


def hungry(inputs, params, workdir):
    held = []
    while True:
        held.append(bytearray(b"x" * 50_000_000))
        time.sleep(0.05)


def refused_memory(inputs, params, workdir):
    raise MemoryError("no")


def asleep(inputs, params, workdir):
    (workdir / "started").write_text("")
    time.sleep(600)
