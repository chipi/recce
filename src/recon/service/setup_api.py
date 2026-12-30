"""The setup offered after a Studio's first start: where projects live, what macOS asks about,
which server renders, its render nodes, a phone.

A step's state is what the Studio holds, merged with what was chosen; nothing here links, pairs
or creates: the routes that do are the ones every other page uses.
"""

from __future__ import annotations

import logging
import os
import shlex
import shutil
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from recon import local
from recon.project import layout, moves
from recon.service import first_run, home, install, servers
from recon.service.auth import Auth
from recon.service.browse import Places
from recon.service.import_api import is_local
from recon.service.servers_api import Links
from recon.service.tls import TlsIdentity

log = logging.getLogger("recon.service")

STEPS = ("catalog", "permissions", "rendering", "nodes", "phone")
# What Recce writes into a catalog's folder beside its projects. A file under any of these, or a
# project, is earlier work; empty folders are not.
_WRITTEN = (".trash", ".exports", ".uploads", ".studio", "imports", layout.CONFIG)
_STAGING = (".creating-", ".importing-")


class StepBody(BaseModel):
    state: Literal["done", "skipped"]
    # The catalog that was open until another folder was chosen in the setup.
    replaces: str | None = None


def _holds_projects(folder: Path) -> bool | None:
    """None where the folder cannot be looked into."""
    try:
        return any(home.is_project(p) for p in folder.iterdir() if not p.name.startswith("."))
    except OSError:
        return None


def _files(path: Path) -> bool:
    """Whether anything but folders is at or under `path`; what cannot be read counts."""
    if path.is_symlink() or not path.is_dir():
        return path.name != ".DS_Store"
    try:
        return any(_files(p) for p in path.iterdir())
    except OSError:
        return True


def _unused(folder: Path) -> bool:
    try:
        entries = list(folder.iterdir())
    except OSError:  # a disk that is away: nothing is known of it
        return False
    return not any(
        home.is_project(p) or ((p.name in _WRITTEN or p.name.startswith(_STAGING)) and _files(p))
        for p in entries
    )


def _remove_empty(folder: Path) -> None:
    """The folder and the empty folders in it; `rmdir` refuses whatever has come to hold more."""
    if folder.is_symlink() or _files(folder):
        return
    try:
        for where, _, names in os.walk(folder, topdown=False):
            for name in names:  # only .DS_Store, or _files said otherwise
                os.unlink(os.path.join(where, name))
            os.rmdir(where)
    except OSError:
        log.info("%s is left where it is", folder, exc_info=True)


def drop_unused_default(catalogs: home.Catalogs, catalog_id: str) -> None:
    """Takes the home's own "Default" off the list once another folder was chosen instead and
    nothing was ever done in it."""
    first = catalogs.all()[0]
    if (first.id, first.name) != (catalog_id, "Default") or first.id == catalogs.open_id:
        return
    journals = moves.open_moves(catalogs.home / "moves")
    if any(j.get("subject", {}).get("catalog") == first.id for j in journals):
        return
    if not _unused(first.path):
        return
    catalogs.remove(first.id)
    _remove_empty(first.path)


def recon_command() -> str:
    """How a person's own shell starts `recon`: a program found only inside this Studio's
    environment is named by its path."""
    found = shutil.which("recon")
    if found is None:
        return f"{shlex.quote(sys.executable)} -m recon.cli"
    return shlex.quote(found) if Path(found).is_relative_to(sys.prefix) else "recon"


def add_routes(  # noqa: C901 -- one closure holds the route table
    api: APIRouter,
    catalogs: home.Catalogs,
    auth: Auth,
    links: Links,
    places: Places,
    owner: list,
    *,
    studio_hosts: Callable[[], list[str]],
    scheme: str,
    port: int | None,
    tls: TlsIdentity | None,
    agent_dist: Path,
) -> None:
    folder = catalogs.home

    def used_before() -> bool:
        """Anything a Studio only has once somebody has used it."""
        listed = catalogs.all()
        return (
            len(listed) > 1
            or any(_holds_projects(c.path) is not False for c in listed)
            # What the app linked by itself at this very start is no sign of earlier use.
            or any(not local.link.is_local(folder, e) for e in servers.entries(folder))
            or bool(auth.pairings())
            or first_run.permissions_asked(folder)
        )

    def needed() -> bool:
        record = first_run.read(folder).get("setup", {})
        if record.get("closed_at"):
            return False
        if record.get("started_at"):
            return True
        if used_before():
            return False
        # Noted at once: what the person does in the setup would otherwise look like earlier use.
        first_run.change(folder, lambda held: _record(held).update(started_at=first_run.stamp()))
        return True

    def role() -> str | None:
        roles = {e["role"] for e in servers.entries(folder)}
        return "owner" if "owner" in roles else "member" if roles else None

    def catalog_step() -> tuple[str | None, str]:
        chosen = len(catalogs.all()) > 1 or bool(_holds_projects(catalogs.open.path))
        return "done" if chosen else None, str(catalogs.open.path)

    def permissions_step(request: Request) -> tuple[str | None, str]:
        if not (places.mac and is_local(request)):
            return "not_applicable", ""
        if not first_run.permissions_asked(folder):
            return None, ""
        return "skipped" if first_run.read(folder).get("put_off") else "done", ""

    def rendering_step() -> tuple[str | None, str]:
        linked = servers.entries(folder)
        said = ", ".join(f"{e['label']} ({e['role']})" for e in linked)
        return "done" if linked else None, said

    def nodes_step() -> tuple[str | None, str]:
        owned = [e for e in servers.entries(folder) if e["role"] == "owner"]
        if not owned:
            return "not_applicable", "the server owner's" if role() else ""
        usual = servers.default(folder)
        entry = next((e for e in owned if usual and e["id"] == usual["id"]), owned[0])
        found = links.nodes_of(entry)
        if not found["reachable"]:
            return None, "the server is not answering"
        live = sum(1 for n in found["nodes"] if n.get("state") != "offline")
        return ("done" if live else None), f"{live} node{'' if live == 1 else 's'} online"

    def phone_step() -> tuple[str | None, str]:
        paired = auth.pairings()
        said = f"{len(paired)} phone{'' if len(paired) == 1 else 's'} paired"
        return ("done", said) if paired else (None, "")

    def step(name: str, real: str | None, detail: str, chosen: dict) -> dict:
        said = chosen.get(name, {}).get("state")
        if real == "not_applicable":
            state = real
        elif name == "permissions":
            # The answer the system was asked for stands over an earlier "skip".
            state = "done" if "done" in (real, said) else said or real or "todo"
        else:
            state = "done" if "done" in (real, said) else said or "todo"
        return {"id": name, "state": state, "detail": detail}

    def view(request: Request) -> dict:
        due = needed()
        chosen = first_run.read(folder).get("setup", {}).get("steps", {})
        real = {
            "catalog": catalog_step(),
            "permissions": permissions_step(request),
            "rendering": rendering_step(),
            "nodes": nodes_step(),
            "phone": phone_step(),
        }
        return {
            "needed": due,
            "role": role(),
            "steps": [step(name, *real[name], chosen) for name in STEPS],
        }

    @api.get("/setup", dependencies=owner)
    def setup_view(request: Request) -> dict:
        return view(request)

    @api.post("/setup/reset", dependencies=owner)
    def setup_reset(request: Request) -> dict:
        # Asked for: offered until it is closed again, used Studio or not.
        first_run.change(folder, lambda held: held.update(setup={"started_at": first_run.stamp()}))
        return view(request)

    @api.post("/setup/{step_id}", dependencies=owner)
    def setup_record(step_id: str, body: StepBody, request: Request) -> dict:
        """One step done or skipped; `all` closes the setup, skipping what has no answer yet."""
        if step_id not in (*STEPS, "all"):
            raise HTTPException(404, "no such step")
        at = first_run.stamp()
        unasked = places.mac and is_local(request) and not first_run.permissions_asked(folder)

        def edit(held: dict) -> None:
            record = _record(held)
            done = record.setdefault("steps", {})
            if step_id == "all":
                record["closed_at"] = at
                if body.state == "skipped":
                    for name in STEPS:
                        done.setdefault(name, {"state": "skipped", "at": at})
            else:
                done[step_id] = {"state": body.state, "at": at}
            # A question put off in the setup is not asked again in a dialog of its own.
            if unasked and step_id in ("permissions", "all"):
                first_run.answer_permissions(held, put_off=True)

        first_run.change(folder, edit)
        if step_id == "catalog" and body.state == "done" and body.replaces:
            drop_unused_default(catalogs, body.replaces)
        return view(request)

    @api.get("/setup/server-line", dependencies=owner)
    def setup_server_line(request: Request, host: str = "") -> dict:
        """What to run for a server of one's own: the line for another machine, which listens on
        `host`, and the commands for this one."""
        host = host.strip()
        if host and not install.is_host(host):
            raise HTTPException(422, "an address is a name or numbers, without spaces")
        dist = install.server_dist(agent_dist)
        built = install.manifest(dist) is not None and (dist / "server.sh").is_file()
        used = port or request.url.port or 80
        lines = [
            install.server_install_line(f"{scheme}://{h}:{used}", install.curl_pin(tls), host)
            for h in studio_hosts()
        ]
        recon = recon_command()
        return {
            "lines": lines if built and host else [],
            "built": built,
            "local": [f"{recon} server install --start", f"{recon} server pair-code --studio"],
        }


def _record(held: dict) -> dict:
    record = held.get("setup")
    if not isinstance(record, dict):
        record = held["setup"] = {}
    return record
