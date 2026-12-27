"""The logins a person makes for their own agents (RFC-0024 section D).

One file a login, named by the SHA-256 of its token, so that `recon studio --agent-login` and the
running Studio never write over one another. What the Studio notes about a login's use is in a
second file beside it: a note written as a login is revoked leaves no login behind."""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import secrets
import threading
import time
from collections.abc import Callable
from pathlib import Path

from recon.project.store import atomic_write

log = logging.getLogger("recon.service")

SCOPES = ("read", "act")
NAME_CHARS = 60
MOST_LOGINS = 32
FOLDER = "agent-logins"
# last_used_at is written at most this often.
LAST_USED_SAVE_S = 60
# A project's log names a login's reading at most this often: the project page shows 50 entries.
READ_LOG_EVERY_S = 86_400


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def clean_name(name: str) -> str:
    """ValueError when nothing a person can read is left, or too much."""
    kept = "".join(c for c in name if c.isprintable()).strip()
    if not kept or len(kept) > NAME_CHARS:
        raise ValueError(f"the name must be 1 to {NAME_CHARS} characters")
    return kept


class AgentLogins:
    def __init__(self, folder: Path, clock: Callable[[], float] = time.time) -> None:
        self._folder = folder
        self._clock = clock
        self._lock = threading.Lock()

    def _read(self, path: Path) -> dict:
        try:
            found = json.loads(path.read_bytes())
        except (OSError, ValueError):
            return {}
        return found if isinstance(found, dict) else {}

    def _write(self, path: Path, doc: dict) -> None:
        self._folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        atomic_write(path, json.dumps(doc).encode(), 0o600)

    def _login(self, path: Path) -> dict | None:
        found = self._read(path)
        ok = (
            isinstance(found.get("id"), str)
            and isinstance(found.get("name"), str)
            and found.get("scope") in SCOPES
        )
        return found if ok else None

    def _all(self) -> list[tuple[Path, dict]]:
        return [
            (path, login)
            for path in sorted(self._folder.glob("*.json"))
            if (login := self._login(path)) is not None
        ]

    def make(self, name: str, scope: str) -> tuple[dict, str]:
        """(the login as listed, its token): the token is not kept and cannot be shown again."""
        name = clean_name(name)
        if scope not in SCOPES:
            raise ValueError(f"the scope is one of {', '.join(SCOPES)}")
        with self._lock:
            if len(self._all()) >= MOST_LOGINS:
                raise ValueError(f"at most {MOST_LOGINS} agent logins: revoke one first")
            token = secrets.token_urlsafe(32)
            digest = _digest(token)
            doc = {"id": digest[:12], "name": name, "scope": scope, "made_at": self._clock()}
            self._write(self._folder / f"{digest}.json", doc)
        return doc | {"last_used_at": None}, token

    def find(self, token: str | None) -> dict | None:
        """The login the token is of; None for any other token. Read each time, so that a login
        revoked or made by another process counts at the next request."""
        return None if not token else self._login(self._folder / f"{_digest(token)}.json")

    def _path(self, login_id: str) -> Path | None:
        return next((path for path, login in self._all() if login["id"] == login_id), None)

    def list(self) -> list[dict]:
        rows = [
            login | {"last_used_at": self._read(path.with_suffix(".used")).get("last_used_at")}
            for path, login in self._all()
        ]
        return sorted(rows, key=lambda row: (row["made_at"], row["id"]))

    def remove(self, login_id: str) -> bool:
        with self._lock:
            path = self._path(login_id)
            if path is None:
                return False
            path.unlink(missing_ok=True)
            path.with_suffix(".used").unlink(missing_ok=True)
        return True

    def _note(self, login_id: str, change: Callable[[dict, float], bool]) -> bool:
        with self._lock:
            path = self._path(login_id)
            if path is None:
                return False
            used = path.with_suffix(".used")
            doc = self._read(used)
            if not change(doc, self._clock()):
                return False
            try:
                self._write(used, doc)
            except OSError:  # a full disk must not refuse the agent
                log.warning("could not note an agent login's use", exc_info=True)
        return True

    def used(self, login_id: str) -> None:
        def change(doc: dict, now: float) -> bool:
            last = doc.get("last_used_at")
            if isinstance(last, float | int) and now - last < LAST_USED_SAVE_S:
                return False
            doc["last_used_at"] = now
            return True

        with contextlib.suppress(OSError):
            self._note(login_id, change)

    def read_due(self, login_id: str, project_id: str) -> bool:
        """Whether this reading of the project goes into its log; noted when it does."""

        def change(doc: dict, now: float) -> bool:
            read = doc.get("read")
            read = read if isinstance(read, dict) else {}
            last = read.get(project_id)
            if isinstance(last, float | int) and now - last < READ_LOG_EVERY_S:
                return False
            doc["read"] = read | {project_id: now}
            return True

        return self._note(login_id, change)
