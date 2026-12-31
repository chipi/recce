"""Trying a failed or stopped full pass again with what it was started with.

The request is kept with the job as it starts, so the new pass asks for the same: the workflow at
its version, the products, additions and from-scratch choice, and the capture's description. What it
cannot repeat is refused in words: other photographs or develop settings make another model."""

from __future__ import annotations

import hashlib
import json

from fastapi import HTTPException

from recon import workflows as wf
from recon.project import Project, ProjectError, library
from recon.service import products as products_mod
from recon.service import renditions

STATES = ("failed", "cancelled")
_UNKEPT = "this job was started before Recce kept what it asked for: start a full pass"
_NEWER = "there is a newer pass than the one this addition was for: add it to that pass instead"
_CHANGED = (
    "the photographs or their develop settings changed since this job was started, so the same pass"
    " cannot be made: start a full pass"
)


def _made_from(project: Project) -> str:
    """The photographs that go into a pass and the recipes they are read through, as one hash."""
    photos = sorted(
        (p["run"], p["id"], p["sha256"]) for p in project.photos() if library.goes_in(p)
    )
    said = json.dumps([photos, renditions.used_recipes(project)], sort_keys=True)
    return hashlib.sha256(said.encode()).hexdigest()


def keep(project: Project, job_id: str, **asked: object) -> None:
    said = asked | {"made_from": _made_from(project)}
    products_mod.remember(project, job_id, asked=said)


def offer(project: Project, job: dict) -> dict:
    """`{"retry": {"from_scratch"}}` for a job that may be tried again, else nothing."""
    if job["kind"] != "full_pass" or job["state"] not in STATES:
        return {}
    asked = products_mod.recall(project, job["job_id"]).get("asked")
    return {"retry": {"from_scratch": bool(asked.get("from_scratch"))}} if asked else {}


def asked_of(
    project: Project, workflows: wf.WorkflowStore, job_id: str
) -> tuple[dict, dict | None]:
    """What the job asked for and the capture description it sent (None where it failed before
    it had one); 404 for no such job, 409 where it cannot be asked again."""
    try:
        job = project.job(job_id)
    except ProjectError as exc:
        raise HTTPException(404, str(exc)) from exc
    if job["kind"] != "full_pass" or job["state"] not in STATES:
        raise HTTPException(409, "only a failed or cancelled full pass can be tried again")
    record = products_mod.recall(project, job_id)
    if not (asked := record.get("asked")):
        raise HTTPException(409, _UNKEPT)
    # A record from before a field existed is read without it.
    if "workflow" not in asked or "made_from" not in asked:
        raise HTTPException(409, _UNKEPT)
    if asked["made_from"] != _made_from(project):
        raise HTTPException(409, _CHANGED)
    if asked.get("add") and ("onto" in asked or "previous" in record):
        newest = products_mod.latest_sheet(project)[0]
        if asked.get("onto", record.get("previous")) != (newest.name if newest else None):
            raise HTTPException(409, _NEWER)
    try:
        workflows.get(asked["workflow"]["id"], asked["workflow"]["version"])
    except wf.WorkflowError as exc:
        why = f"the workflow this job was made with cannot be used ({exc}): start a full pass"
        raise HTTPException(409, why) from exc
    return asked, record.get("snapshot")
