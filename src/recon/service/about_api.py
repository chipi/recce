"""What this Studio is and what it carries: the version a bug report needs, and every part with
its licence (ADR-0047). Nothing here names a host, an address or a person."""

from __future__ import annotations

import platform
import re
import threading
from contextlib import suppress
from pathlib import Path

from fastapi import APIRouter

from recon import __version__, licences, local, tools
from recon.service import gate, programs_api
from recon.service.pass_record import studio_build


def _programs(home: Path) -> list[dict]:
    listed = {k: v for k, v in programs_api.SOURCE.items() if k != "transport"}
    with suppress(tools.ProgramError):  # a damaged list of programs hides none of the rest
        return [
            {"name": p.name, "title": p.title, "version": p.version}
            for p in tools.state(home, **listed).values()
            if p.installed
        ]
    return []


def _numbers(text: str) -> str:
    found = re.match(r"\d+(\.\d+){0,2}", text)
    return found[0] if found else ""


_IDENTITY = re.compile(r"[a-z0-9._-]{1,32}")


def _system() -> dict:
    """The system and its versions, never the kernel build's own words: a build can end in the
    machine's name."""
    system = platform.system()
    release, kernel = "", _numbers(platform.release())
    if system == "Darwin":
        release = platform.mac_ver()[0]
    elif system == "Linux":
        with suppress(OSError):
            said = platform.freedesktop_os_release()
            # A custom image can write anything here: only a plain identifier is told.
            found = (said.get(k, "") for k in ("ID", "VERSION_ID"))
            release = " ".join(v for v in found if _IDENTITY.fullmatch(v))
    elif system == "Windows":
        release, kernel = _numbers(platform.version()), ""  # its version is its kernel's
    return {"system": system, "release": release, "kernel": kernel}


def add_routes(api: APIRouter, home: Path, owner: list, ui_dir: Path | None) -> None:
    kept: dict = {}
    reading = threading.Lock()

    @api.get("/licences", dependencies=owner)
    def licence_list() -> dict:
        with reading:  # from source every file of the environment is looked at: once is enough
            if not kept:
                kept.update(licences.inventory(ui_dir))
        return kept

    @api.get("/about", dependencies=owner)
    def about() -> dict:
        listed = licences.shipped_list()
        packaged = licences.packaged(listed)
        computer = local.status(home)
        return {
            "version": __version__,
            "build": studio_build(),
            "packaged": packaged,
            "installed": listed is not None and not packaged,
            "python": platform.python_version(),
            **_system(),
            "machine": platform.machine(),
            "licence": {
                # As the build wrote it: a server's holds no part under the GPL and says none.
                "package": listed["package"] if listed else None,
                "source": licences.SOURCE_LICENCE,
            },
            "api": gate.PHONE_API,
            "min_app_api": gate.MIN_APP_API,
            # Not `detail`: it can name a folder, and with it a person.
            "this_computer": {k: computer[k] for k in ("state", "reason")},
            "programs": _programs(home),
        }
