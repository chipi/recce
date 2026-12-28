"""A project's finished full passes: the list of them, and which one a route reads.

The project shows its newest pass; the earlier ones stay and can be opened, read-only. Only the
routes a person looks with take a pass's name. What the phone, a share and an export follow is the
newest, and they take none."""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from pathlib import Path

from fastapi import APIRouter, HTTPException

from recon import workflows as wf
from recon.project import Project, placement
from recon.service import products

_REFUSED = "no such full pass of this project"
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
            }
        )
    return out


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
