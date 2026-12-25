"""`first_run.json` in the Studio's home: what this computer has been asked and what of the first
setup is done. Kept there, not in a browser."""

from __future__ import annotations

import json
import logging
import threading
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from recon.project.store import atomic_write

log = logging.getLogger("recon.service")

FILE = "first_run.json"
_lock = threading.Lock()


def stamp() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def read(home: Path) -> dict:
    try:
        found = json.loads((home / FILE).read_text())
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def permissions_asked(home: Path) -> bool:
    """A file that cannot be read counts as an answer: the question is not put twice."""
    found = read(home)
    return "asked_at" in found if found else (home / FILE).is_file()


def change(home: Path, edit: Callable[[dict], None]) -> None:
    """Read, edit and write as one step: two requests must not drop each other's answer."""
    with _lock:
        held = read(home)
        edit(held)
        try:
            atomic_write(home / FILE, json.dumps(held).encode())
        except OSError:
            log.warning("could not write %s", FILE, exc_info=True)


def answer_permissions(held: dict, put_off: bool) -> None:
    held["asked_at"] = stamp()
    held["put_off"] = put_off


def record_asked(home: Path, put_off: bool) -> None:
    change(home, lambda held: answer_permissions(held, put_off))
