"""A child that ends when the pipe to its parent closes: the desktop app's Studio, and the server
and node the Studio runs (recon.local)."""

from __future__ import annotations

import os
import signal
import sys
import threading
import time
from collections.abc import Callable


def interpreter() -> list[str]:
    """This interpreter, started again as it was started. Never from the folder one happens to be
    in; the desktop app's is also isolated from the person's Python and writes no .pyc."""
    flags = ["-I" if sys.flags.isolated else "-P"]
    if sys.flags.dont_write_bytecode:
        flags.append("-B")
    return [sys.executable, *flags]


def watch_parent(
    grace_s: float = 20.0, fd: int = 0, before: Callable[[], None] | None = None
) -> None:
    """`before` is waited for between the parent's end and the request to stop."""

    def watch() -> None:
        # The kernel closes the pipe however the parent dies, SIGKILL included.
        while os.read(fd, 4096):
            pass
        if before is not None:
            before()
        if sys.platform == "win32":
            signal.raise_signal(signal.SIGTERM)
        else:
            # Raised in this thread it would not wake a main thread that is blocked.
            signal.pthread_kill(threading.main_thread().ident, signal.SIGTERM)
        time.sleep(grace_s)
        os._exit(1)

    threading.Thread(target=watch, name="watch-parent", daemon=True).start()
