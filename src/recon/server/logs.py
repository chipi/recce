"""What the server writes to its log, and how that stays small (M7 of the first closing review).

A line per change of state. Never a token, a code, a share's id (it is its link) or a path of a
file.
"""

from __future__ import annotations

import logging
import re
import shutil
from pathlib import Path

LOG_FILE = "server.log"
MAX_BYTES = 10 * 1024**2
_PATH = re.compile(r"(?:[A-Za-z]:)?(?:[\\/][^\s'\":;,]+){2,}")
_MAX_SAID = 300
# Asked every few seconds by each node and Studio; a share's path holds its id.
_POLLS = ("/tasks/lease", "/heartbeat", "/claim", "/health")


def said(text: str) -> str:
    """Another machine's words as one short line, with the paths taken out."""
    line = "".join(c if c.isprintable() else " " for c in text)
    return _PATH.sub("<path>", line)[:_MAX_SAID]


class QuietPolls(logging.Filter):
    """Keeps polls and share links out of the access log."""

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if not isinstance(args, tuple) or len(args) < 3:
            return True
        path = str(args[2]).partition("?")[0]
        return not (path.startswith("/s/") or path.endswith(_POLLS))


def rotate(path: Path, max_bytes: int = MAX_BYTES) -> None:
    """Copy and empty, as the service holds the file open for appending; one old file is kept."""
    try:
        if path.stat().st_size <= max_bytes:
            return
        shutil.copyfile(path, path.with_name(f"{path.name}.1"))
        with path.open("r+b") as f:
            f.truncate(0)
    except OSError:
        return


class _Rotating(logging.StreamHandler):
    def __init__(self, path: Path) -> None:
        super().__init__()
        self.path = path

    def emit(self, record: logging.LogRecord) -> None:
        rotate(self.path)
        super().emit(record)


def setup(root: Path) -> None:
    """For `recon server`: the server's lines go to stderr, which the service appends to the log
    in `root`."""
    handler = _Rotating(root / LOG_FILE)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logger = logging.getLogger("recon.server")
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logging.getLogger("uvicorn.access").addFilter(QuietPolls())
