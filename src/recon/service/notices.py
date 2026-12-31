"""The Studio's notifications: what happened that the person should know, kept and shown in the UI.

One JSON line per notice in `notices.jsonl` in the Studio's home; the newest `KEEP` are kept. A
notice has a kind (job_done, job_failed, node_offline, node_back, ...), a level (info, success,
warning, error), a title, an optional detail and link, and whether it was read.
In the Studio only: nothing is pushed to a phone (owner, 2026-12-24).
"""

from __future__ import annotations

import json
import logging
import secrets
import threading
import time
from pathlib import Path

KEEP = 200
log = logging.getLogger("recon.service")


class Notices:
    def __init__(self, home: Path, clock=time.time) -> None:
        self.path = home / "notices.jsonl"
        self.clock = clock
        self._lock = threading.Lock()

    def _read(self) -> list[dict]:
        if not self.path.is_file():
            return []
        out = []
        for line in self.path.read_text(errors="replace").splitlines():
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return out

    def _write(self, items: list[dict]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # A name of its own: a Studio that is closing may write while the next one starts.
        tmp = self.path.with_name(f".{self.path.name}.{secrets.token_hex(4)}.tmp")
        try:
            tmp.write_text("".join(json.dumps(i) + "\n" for i in items[-KEEP:]))
            tmp.replace(self.path)
        finally:
            tmp.unlink(missing_ok=True)

    def add(self, kind: str, level: str, title: str, detail: str = "", link: str = "") -> dict:
        """Never raises: what a notice tells of has happened, whether or not it can be kept."""
        notice = {
            "id": "ntc-" + secrets.token_hex(4),
            "at": self.clock(),
            "kind": kind,
            "level": level,
            "title": title,
            "detail": detail,
            "link": link,
            "read": False,
        }
        try:
            with self._lock:
                items = self._read()
                items.append(notice)
                self._write(items)
        except OSError as exc:
            log.warning("a notice was not kept (%s): %s", title, exc)
        return notice

    def withdraw(self, ids: list[str | None]) -> None:
        """Takes back notices of what did not happen after all. Never raises, as `add`."""
        try:
            with self._lock:
                self._write([i for i in self._read() if i.get("id") not in ids])
        except OSError as exc:
            log.warning("a notice could not be taken back: %s", exc)

    def list(self, limit: int = 50) -> dict:
        with self._lock:
            items = self._read()
        return {
            "notices": list(reversed(items))[:limit],
            "unread": sum(1 for i in items if not i.get("read")),
        }

    def mark_read(self, ids: list[str] | None = None) -> int:
        """Marks the given notices read, or all of them; returns how many changed."""
        with self._lock:
            items = self._read()
            changed = 0
            for i in items:
                if not i.get("read") and (ids is None or i["id"] in ids):
                    i["read"] = True
                    changed += 1
            self._write(items)
        return changed


def watch_nodes(notices: Notices, fetch, stop: threading.Event, every_s: float = 30.0) -> None:
    """Notices when a render node goes offline or comes back: `fetch` returns the node list, or
    raises when the server cannot be reached (then nothing is said, and the state is kept)."""
    last: dict[str, str] = {}
    while not stop.wait(every_s):
        try:
            nodes = fetch()
        except Exception as exc:  # no server: nothing to report, the last states are kept
            log.debug("node watch: %s", exc)
            continue
        for n in nodes:
            was, now = last.get(n["id"]), n["state"]
            last[n["id"]] = now
            if was is None or (was == "offline") == (now == "offline"):
                continue
            if now == "offline":
                notices.add("node_offline", "warning", f"Render node {n['name']} is offline",
                            "It stopped asking for work; its tasks pass to other nodes after a "
                            "minute.", "/nodes")  # fmt: skip
            else:
                title = f"Render node {n['name']} is back"
                notices.add("node_back", "success", title, "", "/nodes")
