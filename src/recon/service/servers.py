"""The Recce servers this Studio is linked to: `servers.json` in its home, readable by its owner
only (RFC-0021). A Studio talks to no server that is not listed here.

`server.json` stays beside it as a copy of the default link, so that a Studio from before the list
still starts with a server.
"""

from __future__ import annotations

import json
import logging
import os
import secrets
import threading
from pathlib import Path
from urllib.parse import urlsplit

from recon import local
from recon.project.store import new_id, now_iso
from recon.tlspin import forget_turned, normal_pin, normal_server, same_server

log = logging.getLogger("recon.service")

_LOCK = threading.RLock()
VERSION = 1
MAX_LABEL_CHARS = 100


class LinkError(ValueError):
    """What was given cannot be a link; the message says why."""


def path(home: Path) -> Path:
    return home / "servers.json"


def mirror(home: Path) -> Path:
    return home / "server.json"


def address(server: str, pin: str = "") -> tuple[str, str]:
    """A server's address and pin as they are stored; LinkError when they cannot be used."""
    server = server.strip()
    try:
        parts = urlsplit(server)
        parts.port  # noqa: B018 -- raises for a port that is no number
    except ValueError as exc:
        raise LinkError("the server's address is not a URL") from exc
    if parts.scheme.lower() not in ("http", "https") or not parts.hostname:
        raise LinkError("server must be an http(s) URL")
    if parts.username or parts.password or parts.query or parts.fragment:
        raise LinkError("a server's address holds no user, query or fragment")
    if not server.isprintable() or any(c.isspace() for c in server):
        raise LinkError("an address has no spaces or control characters")
    server, pin = normal_server(server), pin.strip()
    if pin:
        if not server.startswith("https://"):
            raise LinkError("a certificate pin needs an https:// address")
        try:
            pin = normal_pin(pin)
        except ValueError as exc:
            raise LinkError(str(exc)) from exc
    return server, pin


def _place(server: str) -> str:
    """Host, port and path: one link each, whichever scheme."""
    return normal_server(server).split("://", 1)[1]


def _write_private(target: Path, data: dict) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f".{target.name}.{secrets.token_hex(4)}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(data, f)
        tmp.replace(target)
    finally:
        tmp.unlink(missing_ok=True)


def _write(home: Path, doc: dict) -> None:
    servers = doc["servers"]
    if not any(s["id"] == doc["default"] for s in servers):
        doc["default"] = servers[0]["id"] if servers else None
    _write_private(path(home), doc)
    chosen = next((s for s in servers if s["id"] == doc["default"]), None)
    if chosen is None:
        mirror(home).unlink(missing_ok=True)
        return
    pin = {"pin": chosen["pin"]} if chosen["pin"] else {}
    _write_private(mirror(home), {"server": chosen["server"], "token": chosen["token"]} | pin)


def _entry(server: str, token: str, pin: str, role: str, label: str, member_id: str | None) -> dict:
    said = {
        "id": new_id("srv"),
        "label": label or urlsplit(server).netloc,
        "server": server,
        "token": token,
        "pin": pin,
        "role": role,
        "joined_at": now_iso(),
    }
    return said | ({"member_id": member_id} if member_id else {})


def _json(target: Path) -> dict | None:
    try:
        data = json.loads(target.read_text())
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _migrated(home: Path) -> dict:
    """The one link a Studio kept before the list, as its first entry."""
    old = _json(mirror(home))
    doc: dict = {"version": VERSION, "default": None, "servers": []}
    if not old or not old.get("server") or not old.get("token"):
        return doc
    first = _entry(old["server"].rstrip("/"), old["token"], old.get("pin", ""), "owner", "", None)
    doc["servers"], doc["default"] = [first], first["id"]
    _write(home, doc)
    return doc


def _read(home: Path) -> dict:
    target = path(home)
    if not target.is_file():
        return _migrated(home)
    doc = _json(target)
    if doc is None or not isinstance(doc.get("servers"), list):
        # Kept aside: the next write would otherwise end every token in it.
        log.warning("%s is damaged: it is moved aside and no server is linked", target)
        stamp = f"{now_iso().replace(':', '').replace('-', '')}-{secrets.token_hex(2)}"
        target.replace(target.with_name(f"servers.json.damaged-{stamp}"))
        return {"version": VERSION, "default": None, "servers": []}
    return doc


def entries(home: Path) -> list[dict]:
    with _LOCK:
        return _read(home)["servers"]


def get(home: Path, server_id: str) -> dict | None:
    return next((s for s in entries(home) if s["id"] == server_id), None)


def default(home: Path) -> dict | None:
    with _LOCK:
        doc = _read(home)
    return next((s for s in doc["servers"] if s["id"] == doc["default"]), None)


def find(home: Path, server: str | None) -> dict | None:
    """The link for an address a job or a share recorded: the same address, that address now
    over https, or one this computer's own server had before it moved to another port."""
    if not server:
        return None
    found = next((s for s in entries(home) if same_server(server, s["server"])), None)
    if found is None and (moved := local.link.moved(home, server)):
        return get(home, moved)
    return found


def at_place(home: Path, server: str) -> dict | None:
    return next((s for s in entries(home) if _place(s["server"]) == _place(server)), None)


def _distinct(others: list[dict], entry: dict, label: str) -> str:
    """Two servers with one name (every server's default) are told apart by address."""
    if not any(s["label"] == label and s["id"] != entry["id"] for s in others):
        return label[:MAX_LABEL_CHARS]
    netloc = urlsplit(entry["server"]).netloc
    return f"{label[: MAX_LABEL_CHARS - len(netloc) - 3]} ({netloc})"


def name(home: Path, server_id: str, label: str) -> dict | None:
    """Give a new link the server's own name."""
    with _LOCK:
        doc = _read(home)
        for entry in doc["servers"]:
            if entry["id"] == server_id:
                entry["label"] = _distinct(doc["servers"], entry, label)
                _write(home, doc)
                return entry
    return None


def add(
    home: Path,
    server: str,
    token: str,
    pin: str = "",
    *,
    role: str = "owner",
    label: str = "",
    member_id: str | None = None,
    make_default: bool = False,
) -> dict:
    """Link a server; one already listed at that host and port is replaced and keeps its id."""
    forget_turned(server)
    with _LOCK:
        doc = _read(home)
        new = _entry(server, token, pin, role, label[:MAX_LABEL_CHARS], member_id)
        for i, old in enumerate(doc["servers"]):
            if _place(old["server"]) == _place(server):
                new["id"] = old["id"]
                new["label"] = label[:MAX_LABEL_CHARS] or old["label"]
                doc["servers"][i] = new
                break
        else:
            new["label"] = _distinct(doc["servers"], new, new["label"])
            doc["servers"].append(new)
        if make_default or doc["default"] is None:
            doc["default"] = new["id"]
        _write(home, doc)
    return new


def update(home: Path, server_id: str, **changes: object) -> dict | None:
    with _LOCK:
        doc = _read(home)
        for entry in doc["servers"]:
            if entry["id"] == server_id:
                entry.update(changes)
                _write(home, doc)
                return entry
    return None


def set_default(home: Path, server_id: str) -> bool:
    with _LOCK:
        doc = _read(home)
        if not any(s["id"] == server_id for s in doc["servers"]):
            return False
        doc["default"] = server_id
        _write(home, doc)
    return True


def remove(home: Path, server_id: str) -> None:
    with _LOCK:
        doc = _read(home)
        doc["servers"] = [s for s in doc["servers"] if s["id"] != server_id]
        _write(home, doc)


def chosen(home: Path, server_id: str | None) -> tuple[dict | None, str | None]:
    """The server a workflow names, else the default; and what to tell when the named one is
    gone."""
    if server_id and (named := get(home, server_id)):
        return named, None
    entry = default(home)
    if server_id and entry:
        said = f"the server this workflow names is no longer linked: it runs on {entry['label']}"
        return entry, said
    return entry, None


def for_share(home: Path, ran_on: str | None) -> dict | None:
    """Where a new share goes: the default server; the server the last pass ran on when that is
    this Studio's own, or when the default is someone else's too (a member shares what a server
    made through that server only)."""
    usual, ran = default(home), find(home, ran_on)
    if ran is None or usual is None:
        return usual
    if ran["role"] == "owner" or usual["role"] == "member":
        return ran
    return usual
