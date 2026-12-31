"""macOS's mark on a downloaded file. A download by Python is not marked as a rule, but a marked
program is refused without a word, so the files Recce verified are looked at and cleared."""

from __future__ import annotations

import os
import sys
from collections.abc import Iterable
from pathlib import Path

from recon.tools.errors import QuarantinedError

_MARK = b"com.apple.quarantine"
_NOFOLLOW = 0x0001


def clear(paths: Iterable[Path]) -> None:
    if sys.platform != "darwin":
        return
    import ctypes

    libc = ctypes.CDLL(None, use_errno=True)
    libc.getxattr.restype = ctypes.c_ssize_t
    for path in paths:
        name = os.fsencode(path)

        def marked(name: bytes = name) -> bool:
            return libc.getxattr(name, _MARK, None, ctypes.c_size_t(0), 0, _NOFOLLOW) >= 0

        if marked():
            libc.removexattr(name, _MARK, _NOFOLLOW)
            if marked():
                raise QuarantinedError(str(path))
