"""The files of the Studio's home that are read back, checked once at start.

Each has a behaviour when it cannot be read, and none loses anything without a word:
`tokens.json`, `servers.json` and `catalogs.json` are kept aside and the Studio starts without
them (their own readers do it), the projects folder then being the one catalog listed; the rest
stay as they are, what they held is passed over, and a notice names them."""

from __future__ import annotations

import json
from pathlib import Path

from recon.service.notices import Notices

# What a reader moved out of the way, and what that costs.
_ASIDE = (
    ("catalogs.json.damaged-*", "The list of catalogs could not be read: add what it lacks"),
    ("tokens.json.damaged-*", "The list of paired phones could not be read: pair them again"),
    ("servers.json.damaged*", "The list of linked servers could not be read: link them again"),
)
_JSON = (
    ("first_run.json", "The record of the first start cannot be read"),
    ("studio_settings.json", "The Studio's settings cannot be read: each is off"),
    ("workflows/*.json", "A workflow cannot be read and is not listed"),
    ("develop-presets/*.json", "A develop preset cannot be read and is not listed"),
    (
        "moves/*.json",
        "The record of a storage move cannot be read: that move cannot be resumed or discarded",
    ),
)


def _readable(path: Path) -> bool:
    try:
        return isinstance(json.loads(path.read_bytes()), dict)
    except (OSError, ValueError):
        return False


def _say(notices: Notices, title: str, detail: str) -> None:
    if any(n["detail"] == detail for n in notices.list(1000)["notices"]):
        return
    notices.add("home_file", "warning", title, detail, "/settings")


def check(home: Path, notices: Notices) -> None:
    for pattern, title in _ASIDE:
        for path in sorted(home.glob(pattern)):
            _say(notices, title, f"The file was kept as {path.name} in {home}.")
    for pattern, title in _JSON:
        for path in sorted(home.glob(pattern)):
            if not _readable(path):
                _say(notices, title, f"{path.name} in {path.parent} is left as it is.")


__all__ = ["check"]
