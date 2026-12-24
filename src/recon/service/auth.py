"""Pairing codes and bearer tokens.

A code is six digits, single use, valid 300 s. A paired client gets a random bearer token; only
its SHA-256 is kept on disk, so a copied tokens file cannot be replayed.

Two kinds of token. The launch token is the Studio's own; a paired token is a phone's. A route
answers 403 to a phone when it reads this machine's disk, changes where photographs go, admits or
removes devices, or destroys. 401 is a token that is unknown or removed.

| A paired phone may | Only the Studio's own token may |
|---|---|
| read `/projects`, a project, its preview, gaps, advice | delete, export, import a project |
| create a project and a run; send photos, end a run | import a folder; list `/import/sources` |
| upload files and finish an upload | save or forget the server (`/server`) |
| read events (project and Studio) | name a server in a full pass or a share |
| read `/workflows` and one workflow | create, save, import, delete workflows |
| read `/catalogs` | create, open, rename, remove catalogs |
| | pause, resume, unpair nodes; a node pair code |
| | start phone pairing (and its QR); list, remove phones |
| preview a develop recipe; read a white balance | rename, tag, archive a project; set its picture |
| | start or cancel a full pass; publish or remove a share |
| | save, import, delete develop presets; change or reset a recipe |
| | mark notifications read |
"""

import hashlib
import hmac
import json
import logging
import os
import secrets
import threading
import time
from collections.abc import Callable
from pathlib import Path

log = logging.getLogger("recon.service")

CODE_TTL_S = 300
MAX_OUTSTANDING_CODES = 5
MAX_FAILURES = 5
LOCKOUT_S = 60
# last_used_at is written to disk at most this often: every request passes through here.
LAST_USED_SAVE_S = 60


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
        self._used_saved: dict[str, float] = {}
        if tokens_file.is_file():
            self._tokens = json.loads(tokens_file.read_text())
        # A pairing kept before they were listed has no id and no dates.
        for digest, entry in self._tokens.items():
            entry.setdefault("id", digest[:12])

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
            digest = _digest(token)
            self._tokens[digest] = {
                "id": digest[:12],
                "client_name": client_name[:100],
                "paired_at": now,
            }
            self._save()
            return token

    def valid(self, token: str | None) -> bool:
        """Whether a request may pass; a phone's use of its token is noted."""
        if not token:
            return False
        if self.is_launch(token):
            return True
        digest = _digest(token)
        with self._lock:
            entry = self._tokens.get(digest)
            if entry is None:
                return False
            now = self._clock()
            entry["last_used_at"] = now
            if now - self._used_saved.get(digest, 0.0) >= LAST_USED_SAVE_S:
                self._used_saved[digest] = now
                try:
                    self._save()
                except OSError:  # a full disk must not refuse the phone
                    log.warning("could not record when a phone was last seen", exc_info=True)
        return True

    def known(self, token: str | None) -> bool:
        """As `valid`, noting nothing: for a stream that is already open."""
        return bool(token) and (self.is_launch(token) or _digest(token) in self._tokens)

    def pairings(self) -> list[dict]:
        with self._lock:
            return [
                {
                    "id": e["id"],
                    "client_name": e["client_name"],
                    "paired_at": e.get("paired_at"),
                    "last_used_at": e.get("last_used_at"),
                }
                for e in self._tokens.values()
            ]

    def remove(self, pairing_id: str) -> bool:
        with self._lock:
            found = [d for d, e in self._tokens.items() if e["id"] == pairing_id]
            if not found:
                return False
            kept = {d: self._tokens.pop(d) for d in found}
            try:
                self._save()
            except OSError:
                # Not on disk means back after a restart: say so rather than claim it is gone.
                self._tokens.update(kept)
                raise
        return True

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
