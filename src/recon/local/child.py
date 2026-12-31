"""`python -m recon.local.child <folder> server|agent [arguments]`: one of the local pair. It ends
when the Studio's pipe closes, and holds `<folder>/<role>.lock` while it runs."""

from __future__ import annotations

import os
import signal
import sys
from functools import partial
from pathlib import Path

from ..supervised import watch_parent
from . import link

# How long the server goes on for a node whose Studio died, so that the node can hand its task
# back to a server that still answers.
_HAND_BACK_S = 25.0


def main(argv: list[str]) -> int:
    local, role, rest = Path(argv[0]), argv[1], argv[2:]
    # The programs a node starts must not share the pipe: one that reads its input would block.
    pipe = os.dup(0)
    null = os.open(os.devnull, os.O_RDONLY)
    os.dup2(null, 0)
    os.close(null)
    before = None
    if role == "server":
        before = partial(link.wait_free, local / "node.lock", _HAND_BACK_S)
    elif hasattr(signal, "pthread_sigmask"):
        # Held until the node has set its handler (`stop_hands_back`), and before the thread below
        # exists: a stop taken while pycolmap loads ends in its crash handler, which can hang.
        signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGTERM})
    watch_parent(fd=pipe, before=before)
    with link.hold(local / f"{role}.lock"):
        if role == "server":
            from ..server.__main__ import main as server

            return server(rest)
        from ..agent.__main__ import main as agent

        agent(["run"])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
