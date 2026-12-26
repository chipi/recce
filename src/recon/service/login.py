"""Signing a browser in to the Studio without pasting a token.

The token is kept in the Studio's home (owner-only) across starts. A login link carries a
one-time code in the address's fragment, which a browser never sends: the page exchanges it for
the token. The codes are files in the home, each named by the code's hash and holding its end, so
`recon studio --login-link` makes one for a Studio that is already running: whoever can write
the home already has the Studio."""

from __future__ import annotations

import contextlib
import hashlib
import os
import secrets
import time
from pathlib import Path

CODE_TTL_S = 300
_TOKEN = "token"  # noqa: S105 - a file's name
_CODES = "login-codes"


def _write(path: Path, data: bytes) -> None:
    """Owner-only from the first byte, on the drive, and whole or not there."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as out:
        out.write(data)
        out.flush()
        os.fsync(out.fileno())
    os.replace(tmp, path)


def launch_token(home: Path, rotate: bool = False) -> str:
    """The Studio's own token: the one kept, or a new one kept from now on."""
    kept = home / _TOKEN
    if not rotate:
        with contextlib.suppress(OSError):
            found = kept.read_text().strip()
            if len(found) >= 32:
                kept.chmod(0o600)
                return found
    token = secrets.token_urlsafe(32)
    _write(kept, token.encode())
    return token


def _named(home: Path, code: str) -> Path:
    return home / _CODES / hashlib.sha256(code.encode()).hexdigest()


def new_code(home: Path, now: float | None = None) -> str:
    now = time.time() if now is None else now
    for old in (home / _CODES).glob("*"):
        with contextlib.suppress(OSError, ValueError):
            if float(old.read_text()) < now:
                old.unlink()
    code = secrets.token_urlsafe(24)
    _write(_named(home, code), str(now + CODE_TTL_S).encode())
    return code


def redeem(home: Path, code: str, now: float | None = None) -> bool:
    """Whether the code is one of this Studio's, unused and in time; it is used up."""
    path = _named(home, code)
    try:
        ends = float(path.read_text())
        path.unlink()  # only one of two takes it
    except (OSError, ValueError):
        return False
    return ends >= (time.time() if now is None else now)


def link(home: Path, host: str, port: int) -> str:
    """A login link to the pages the Studio serves over plain HTTP at `host`."""
    shown = f"[{host}]" if ":" in host else host
    return f"http://{shown}:{port}/#code={new_code(home)}"
