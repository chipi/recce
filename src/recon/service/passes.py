"""A project's finished full passes: the list of them, and which one a route reads.

The project shows its newest pass; the earlier ones stay and can be opened, read-only. Only the
routes a person looks with take a pass's name. What the phone, a share and an export follow is the
newest, and they take none."""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, Response
from starlette.concurrency import run_in_threadpool

from recon import workflows as wf
from recon.project import Project, placement
from recon.project.store import atomic_write
from recon.service import pass_cameras, products

log = logging.getLogger("recon.service")

_REFUSED = "no such full pass of this project"
# The view of a pass's model, as the Studio took it: beside the datasheet, not under `products`, so
# that nothing that reads products finds it.
PICTURE = placement.CARD_VIEW
PICTURE_MAX = 2 << 20
# The products a pass from before `product_states` says it made, by the datasheet's kinds.
_STEP_OF_KIND = {
    kind: step for step, (*_, kinds) in products.PRODUCT_STEPS.items() for kind in kinds
}


def folder_of(project: Project, named: str | None) -> Path | None:
    """The one answer to "which pass": the folder of the newest finished full pass, or of the one
    `named`. None when none is named and there is none; 404 when what is named is not a finished
    full pass of this project.

    The name only selects a row of the project's own catalog; the folder is the row's."""
    if named is None:
        return project.latest_reconstruction("full", status="done")
    with project.db() as conn:
        sql = "select 1 from reconstructions where id = ? and kind = 'full' and status = 'done'"
        ours = conn.execute(sql, (named,)).fetchone() is not None
    if ours:
        project.layout.require("results")
        folder = project.reconstruction(named)
        if folder is not None and folder.is_dir():
            return folder
    raise HTTPException(404, _REFUSED)


def _bytes(folder: Path) -> int:
    """The files of a pass. One that two passes share (a carried product) counts in both."""
    total = 0
    try:
        with os.scandir(folder) as entries:
            for entry in entries:
                if entry.is_dir(follow_symlinks=False):
                    total += _bytes(Path(entry.path))
                elif entry.is_file(follow_symlinks=False):
                    total += entry.stat(follow_symlinks=False).st_size
    except OSError:
        pass
    return total


def _newest_product(folder: Path) -> int:
    newest = 0
    try:
        with os.scandir(folder / "products") as entries:
            for entry in entries:
                # A viewing copy made later is not a new product.
                made = entry.name.endswith((".glb", ".ply")) and entry.is_file()
                if made and entry.name not in (products.MESH_VIEW_FILE, products.SPLAT_VIEW_FILE):
                    newest = max(newest, entry.stat().st_mtime_ns)
    except OSError:
        pass
    return newest


def picture_of(folder: Path) -> dict:
    """When the pass's picture was taken, and whether a product has been added to it since."""
    try:
        taken = (folder / PICTURE).stat().st_mtime_ns
    except OSError:
        return {"picture": None, "picture_stale": False}
    at = datetime.fromtimestamp(taken / 1e9, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"picture": at, "picture_stale": _newest_product(folder) > taken}


def keep_picture(folder: Path, jpeg: bytes) -> dict:
    """The first picture stays; only one older than the pass's newest product gives way."""
    found = picture_of(folder)
    if found["picture"] is None or found["picture_stale"]:
        atomic_write(folder / PICTURE, jpeg)
        found = picture_of(folder)
    return {"picture": found["picture"]}


def _made(folder: Path, sheet: dict) -> list[dict]:
    """What became of each product; for a pass from before that was kept, what it made."""
    if isinstance(sheet.get("product_states"), list):
        return placement.product_states(sheet)
    listed = sheet.get("products")
    kinds = (
        [p.get("kind") for p in listed if isinstance(p, dict)] if isinstance(listed, list) else []
    )
    steps = {_STEP_OF_KIND[k] for k in kinds if isinstance(k, str) and k in _STEP_OF_KIND}
    if (folder / "products" / "mesh_textured.glb").is_file():
        steps.add("textured")
    return [{"step": s, "state": "made"} for s in products.PRODUCT_STEPS if s in steps]


def _block(sheet: dict, name: str, field: str, kind: type) -> object:
    found = sheet.get(name)
    value = found.get(field) if isinstance(found, dict) else None
    if type(value) is not kind:
        return None
    return value[:60] if isinstance(value, str) else value


def _workflows_of(project: Project) -> dict[str, dict]:
    """The workflow each reconstruction's job was recorded to run with."""
    out = {}
    with project.db() as conn:
        rows = conn.execute("select result, workflow from jobs where result is not null").fetchall()
    for row in rows:
        try:
            result, ref = json.loads(row["result"]), json.loads(row["workflow"] or "null")
            out[result["reconstruction"]] = {"id": str(ref["id"]), "version": int(ref["version"])}
        except (ValueError, KeyError, TypeError):
            continue
    return out


def listed(project: Project, name_of: Callable[[str, int], str | None]) -> list[dict]:
    """Every finished full pass, newest first. `name_of` names a workflow at a version."""
    with project.db() as conn:
        rows = conn.execute(
            "select id, created_at from reconstructions"
            " where kind = 'full' and status = 'done' order by rowid desc"
        ).fetchall()
    if not rows:
        return []
    project.layout.require("results")
    shown = project.latest_reconstruction("full", status="done")
    ran = _workflows_of(project)
    defaults = {k: v for step in wf.resolve({}).values() for k, v in step["settings"].items()}
    out = []
    for row in rows:
        folder = project.reconstruction(row["id"])
        if folder is None or not folder.is_dir():
            continue
        sheet = products.document(folder / "datasheet.json")
        made_at = sheet.get("made_at")
        ref = ran.get(row["id"])
        if ref:
            ref = ref | {"name": name_of(ref["id"], ref["version"])}
        out.append(
            {
                "id": row["id"],
                "made_at": made_at if isinstance(made_at, str) else row["created_at"],
                "shown": folder == shown,
                "workflow": ref,
                "settings": products.changed_settings(folder, defaults),
                "outcome": placement.stated(sheet),
                "placed": _block(sheet, "registration", "registered", int),
                "total": _block(sheet, "registration", "photos", int),
                "products": _made(folder, sheet),
                "bytes": _bytes(folder),
                "scale": _block(sheet, "scale", "state", str),
                "focal": _block(sheet, "focal", "state", str),
                "points": _block(sheet, "points", "count", int),
                **picture_of(folder),
            }
        )
    return out


def _cameras(folder: Path) -> list[dict]:
    """A pass's cameras; none when it kept none that can be used."""
    try:
        return pass_cameras.parse((folder / "cameras.json").read_bytes())["cameras"]
    except FileNotFoundError:
        return []
    except (OSError, ValueError) as exc:  # a folder that came in with an archive
        log.warning("%s: its cameras are not used: %s", folder, exc)
        return []


def alignment(a: Path, b: Path) -> dict:
    """How pass `b` lies in pass `a`'s frame, and which way is up in that frame."""
    sheets = [products.document(f / "datasheet.json") for f in (a, b)]
    said = pass_cameras.between(_cameras(a), _cameras(b))
    if said["fit"] is None and all(pass_cameras.phones_frame(sheet) for sheet in sheets):
        said |= {"fit": pass_cameras.in_place(said["shared"]), "why": None, "same_frame": True}
    up_of = [pass_cameras.frame(sheet)["up"] for sheet in sheets]
    up = None
    if up_of[0] == "+z":
        up = [0.0, 0.0, 1.0]
    elif up_of[1] == "+z" and said["fit"]:
        up = [row[2] for row in said["fit"]["rotation"]]
    return {"a": a.name, "b": b.name, **said, "up": up}


def add_routes(
    api: APIRouter,
    *,
    owner: list,
    project_of: Callable[[str], Project],
    workflows: wf.WorkflowStore,
) -> None:
    def name_of(wid: str, version: int) -> str | None:
        try:
            return workflows.get(wid, version)["name"]
        except wf.WorkflowError:
            return None

    @api.get("/projects/{project_id}/passes", dependencies=owner)
    def passes(project_id: str) -> list[dict]:
        return listed(project_of(project_id), name_of)

    @api.get("/projects/{project_id}/passes/alignment", dependencies=owner)
    def passes_alignment(project_id: str, a: str, b: str) -> dict:
        project = project_of(project_id)
        return alignment(folder_of(project, a), folder_of(project, b))

    _add_picture_routes(api, owner=owner, project_of=project_of)


def _add_picture_routes(
    api: APIRouter, *, owner: list, project_of: Callable[[str], Project]
) -> None:
    @api.put("/projects/{project_id}/passes/{reconstruction}/picture", dependencies=owner)
    async def picture_put(project_id: str, reconstruction: str, request: Request) -> dict:
        project = project_of(project_id)
        folder = folder_of(project, reconstruction)
        body = bytearray()
        async for chunk in request.stream():
            body += chunk
            if len(body) > PICTURE_MAX:
                break
        if not body.startswith(b"\xff\xd8") or len(body) > PICTURE_MAX:
            raise HTTPException(422, "a JPEG of at most 2 MB")
        project.layout.require("results", write=True)
        return await run_in_threadpool(keep_picture, folder, bytes(body))

    @api.get("/projects/{project_id}/passes/{reconstruction}/picture", dependencies=owner)
    def picture_get(project_id: str, reconstruction: str, request: Request) -> Response:
        path = folder_of(project_of(project_id), reconstruction) / PICTURE
        try:
            stamp = path.stat().st_mtime_ns
        except OSError:
            raise HTTPException(404, "no picture yet") from None
        headers = {"Cache-Control": "private, no-cache", "ETag": f'"{stamp:x}"'}
        if request.headers.get("if-none-match") == headers["ETag"]:
            return Response(status_code=304, headers=headers)
        return FileResponse(path, media_type="image/jpeg", headers=headers)
