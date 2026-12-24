"""Pairing codes and bearer tokens.

A code is six digits, single use, valid 300 s. A paired client gets a random bearer token; only
its SHA-256 is kept on disk, so a copied tokens file cannot be replayed.
"""

import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from collections.abc import Callable
from pathlib import Path

CODE_TTL_S = 300
MAX_OUTSTANDING_CODES = 5
MAX_FAILURES = 5
LOCKOUT_S = 60


class PairingLockedError(Exception):
    """Too many wrong codes; pairing refuses everything until the lockout ends."""


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class Auth:
    def __init__(
        self,
        tokens_file: Path,
        launch_token: str | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._file = tokens_file
        self._clock = clock
        self._lock = threading.Lock()
        self._codes: dict[str, float] = {}
        self._failures = 0
        self._locked_until = 0.0
        self.launch_token = launch_token
        self._tokens: dict[str, dict] = {}
        if tokens_file.is_file():
            self._tokens = json.loads(tokens_file.read_text())

    def start_pairing(self) -> str:
        with self._lock:
            now = self._clock()
            self._codes = {c: exp for c, exp in self._codes.items() if exp > now}
            while len(self._codes) >= MAX_OUTSTANDING_CODES:
                del self._codes[min(self._codes, key=self._codes.__getitem__)]
            while True:
                code = f"{secrets.randbelow(10**6):06d}"
                if code not in self._codes:
                    break
            self._codes[code] = now + CODE_TTL_S
            return code

    def current_code(self) -> str | None:
        """The newest live code, or None."""
        with self._lock:
            now = self._clock()
            live = {c: exp for c, exp in self._codes.items() if exp > now}
            return max(live, key=live.__getitem__) if live else None

    def pair(self, code: str, client_name: str) -> str | None:
        """Exchange a live code for a token; None for a wrong, expired or used code."""
        with self._lock:
            now = self._clock()
            if now < self._locked_until:
                raise PairingLockedError
            self._codes = {c: exp for c, exp in self._codes.items() if exp > now}
            match = next((c for c in self._codes if hmac.compare_digest(c, code)), None)
            if match is None:
                self._failures += 1
                if self._failures >= MAX_FAILURES:
                    self._codes.clear()
                    self._failures = 0
                    self._locked_until = now + LOCKOUT_S
                return None
            del self._codes[match]
            self._failures = 0
            token = secrets.token_urlsafe(32)
            self._tokens[_digest(token)] = {"client_name": client_name[:100]}
            self._save()
            return token

    def valid(self, token: str | None) -> bool:
        if not token:
            return False
        return self.is_launch(token) or _digest(token) in self._tokens

    def is_launch(self, token: str | None) -> bool:
        """The Studio's own token, not a paired phone's."""
        if not token or not self.launch_token:
            return False
        return hmac.compare_digest(token, self.launch_token)

    def _save(self) -> None:
        self._file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._file.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as fh:
            json.dump(self._tokens, fh)
        tmp.replace(self._file)
