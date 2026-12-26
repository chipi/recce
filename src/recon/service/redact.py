"""This machine's paths, out of what a paired phone is answered.

A path is this machine's when its first folder is there at the root: `/api/v1/...` and the web
UI's own links are not. What is left is the last part, which is what a person reads."""

from __future__ import annotations

import json
import os
import re

# Two or more parts, not the middle of a word, a URL or a path already begun.
_PATH = re.compile(r"(?<![\w/.:\\-])(?:/[^/\n:\"']+){2,}/?")
_DRIVE = re.compile(r"(?<![\w/.\\-])[A-Za-z]:\\(?:[^\\\n:\"']+\\?)+")


def _name(found: re.Match) -> str:
    path = found[0]
    if not os.path.isdir(os.sep + path.split("/")[1]):
        return path
    return path.rstrip("/").rsplit("/", 1)[-1]


def text(value: str) -> str:
    value = _DRIVE.sub(lambda m: m[0].rstrip("\\").rsplit("\\", 1)[-1], value)
    value = _PATH.sub(_name, value)
    # A whole value that is one folder at the root.
    if value.startswith("/") and value.count("/") == 1 and os.path.isdir(value):
        return value[1:]
    return value


def plain(value: object) -> object:
    if isinstance(value, str):
        return text(value)
    if isinstance(value, list):
        return [plain(v) for v in value]
    if isinstance(value, dict):
        return {k: plain(v) for k, v in value.items()}
    return value


def body(data: bytes) -> bytes:
    try:
        found = json.loads(data)
    except (ValueError, UnicodeDecodeError):
        return data
    changed = plain(found)
    return data if changed == found else json.dumps(changed).encode()


def event(chunk: bytes) -> bytes:
    """A piece of a server-sent event stream: each `data:` line is JSON."""
    lines = chunk.split(b"\n")
    return b"\n".join(
        b"data: " + body(line[6:]) if line.startswith(b"data: ") else line for line in lines
    )


__all__ = ["body", "event", "plain", "text"]
