"""The routes of "Add photographs" that read this computer's own disk: its places, a folder's
contents, small pictures of the photographs there, and what macOS asks about them."""

from __future__ import annotations

import os
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel

from recon.service import first_run
from recon.service.browse import PROTECTED, NotAPlaceError, Places, Thumbnails
from recon.service.importing import IMPORT_SUFFIXES

# How long one prompt may wait for its answer before the next folder is tried.
ANSWER_WAIT_S = 30.0


class PermissionsBody(BaseModel):
    skip: bool = False


def is_local(request: Request) -> bool:
    """Whether the browser is on the Studio's own computer."""
    host = request.client.host if request.client else ""
    return host == "::1" or host.removeprefix("::ffff:").startswith("127.")


def _due(places: Places, home: Path, request: Request) -> bool:
    """Whether the first-run question still waits for its answer."""
    return places.mac and is_local(request) and not first_run.permissions_asked(home)


def _touch(folder: Path) -> str:
    try:
        with os.scandir(folder) as found:
            next(found, None)
    except OSError:
        return "refused"
    return "allowed"


def _ask(places: Places) -> list[dict]:
    """Opens each folder macOS guards, one after another, so that its questions come together
    and at a moment the person chose."""
    wanted = [(name, places.home / name) for name in PROTECTED if name != "Documents"]
    volumes = places.volumes()
    wanted += [(v.label, v.path) for v in volumes if v.answers]
    answers = [{"label": v.label, "state": "not_answered"} for v in volumes if not v.answers]
    for label, folder in wanted:
        if folder.is_dir():
            done, state = places.slow.run(
                ("permission", str(folder)), lambda f=folder: _touch(f), ANSWER_WAIT_S
            )
            answers.append({"label": label, "state": state if done else "not_answered"})
    return answers


def _place(places: Places, root: str, rel: str) -> Path:
    try:
        return places.resolve(root, rel)[1]
    except NotAPlaceError as exc:
        raise HTTPException(404, str(exc)) from exc


def _permission_routes(router: APIRouter, places: Places, home: Path, owner: list) -> None:
    @router.get("/import/permissions", dependencies=owner)
    def permissions_due(request: Request) -> dict:
        return {"ask": _due(places, home, request)}

    @router.post("/import/permissions", dependencies=owner)
    def ask_permissions(body: PermissionsBody | None = None) -> dict:
        skip = not places.mac or (body is not None and body.skip)
        answers = [] if skip else _ask(places)
        first_run.record_asked(home, put_off=places.mac and skip)
        return {"places": answers}


def add_routes(router: APIRouter, places: Places, home: Path, owner: list) -> None:
    thumbnails = Thumbnails()

    @router.get("/import/places", dependencies=owner)
    def import_places(request: Request) -> dict:
        # Until the person has answered, no volume is opened: its question would come unasked.
        due = _due(places, home, request)
        return {"local": is_local(request), "ask": due, "places": places.places(names_only=due)}

    @router.get("/import/browse", dependencies=owner)
    def import_browse(root: str, rel: str = "") -> dict:
        try:
            return places.browse(root, rel)
        except NotAPlaceError as exc:
            raise HTTPException(404, str(exc)) from exc

    @router.get("/import/thumbnail", dependencies=owner)
    def import_thumbnail(root: str, rel: str) -> Response:
        path = _place(places, root, rel)
        made = None
        if path.suffix.lower() in IMPORT_SUFFIXES and path.is_file():
            made = thumbnails.get(path)
        if made is None:
            raise HTTPException(404, "no picture of that file")
        return Response(made, media_type="image/jpeg", headers={"Cache-Control": "no-store"})

    _permission_routes(router, places, home, owner)
