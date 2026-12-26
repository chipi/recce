"""`recon` as a child of the desktop shell: it ends when the pipe to its parent closes."""

import os
import signal
import sys
import threading
import time


def watch_parent(grace_s: float = 20.0) -> None:
    def watch() -> None:
        # The kernel closes the pipe however the parent dies, SIGKILL included.
        while os.read(0, 4096):
            pass
        if sys.platform == "win32":
            signal.raise_signal(signal.SIGTERM)
        else:
            # Raised in this thread it would not wake a main thread that is blocked.
            signal.pthread_kill(threading.main_thread().ident, signal.SIGTERM)
        time.sleep(grace_s)
        os._exit(1)

    threading.Thread(target=watch, name="watch-parent", daemon=True).start()


if __name__ == "__main__":
    from recon.cli import main

    watch_parent()
    raise SystemExit(main(sys.argv[1:]))
