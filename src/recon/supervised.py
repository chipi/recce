"""A child that ends when the pipe to its parent closes: the desktop app's Studio, and the server
and node the Studio runs (recon.local)."""

from __future__ import annotations

import os
import signal
import socket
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


# pycolmap's logging library takes SIGTERM for itself while it is loaded, and its handler can hang.
# A process that will load pycolmap and wants its own handler holds the signal from before its
# first thread until that handler is set. A stop that arrives in between ends the process at once:
# it has nothing to hand back yet.
_held: tuple[threading.Event, threading.Thread] | None = None


def hold_stop() -> None:
    global _held
    if _held is not None or not hasattr(signal, "pthread_sigmask"):
        return
    signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGTERM})
    done = threading.Event()

    def watch() -> None:
        while not done.wait(0.05):
            if signal.SIGTERM in signal.sigpending():
                os._exit(0)

    thread = threading.Thread(target=watch, name="early-stop", daemon=True)
    thread.start()
    _held = (done, thread)


def release_stop() -> None:
    """After the process has set its handler: a stop goes to it from here on."""
    global _held
    if _held is not None:
        done, thread = _held
        done.set()
        thread.join()
        _held = None
    if hasattr(signal, "pthread_sigmask"):
        signal.pthread_sigmask(signal.SIG_UNBLOCK, {signal.SIGTERM})


_woken: list = []  # the sockets and the thread of `stop_wakes_main`, kept for the process's life


def stop_wakes_main(stop: Callable[[], None]) -> None:
    """`stop` runs in the main thread as soon as SIGTERM arrives. Called in the main thread.

    The system may give the signal to any thread, and Python runs a handler only when the main
    thread next runs: a main thread asleep in a wait would go on sleeping. So a thread watches for
    the signal's arrival and passes it to the main thread, which interrupts that wait."""
    last = float("-inf")

    def once(*_: object) -> None:
        # The signal passed on below arrives a second time, a moment after the first.
        nonlocal last
        now = time.monotonic()
        if now - last > 1.0:
            last = now
            stop()

    signal.signal(signal.SIGTERM, once)
    if not hasattr(signal, "pthread_kill"):
        return
    heard, told = socket.socketpair()
    told.setblocking(False)
    signal.set_wakeup_fd(told.fileno(), warn_on_full_buffer=False)
    main = threading.main_thread().ident

    def pass_on() -> None:
        while data := heard.recv(64):
            if signal.SIGTERM in data:
                signal.pthread_kill(main, signal.SIGTERM)
                return

    thread = threading.Thread(target=pass_on, name="stop-wakes-main", daemon=True)
    thread.start()
    _woken[:] = [heard, told, thread]
