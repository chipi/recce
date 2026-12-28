"""The coach's facts and findings of the latest full pass as the Studio shows them, with no model
and without running the coach by hand.

The analysis and its kept copy are the coach's own (`agent_view.Coaching`), so the Studio and an
agent read the same findings."""

from __future__ import annotations

import logging
from collections.abc import Callable

from fastapi import APIRouter, HTTPException

from recon.coach.actions import ACTIONS
from recon.project import Project
from recon.project.layout import LocationError
from recon.service import agent_view, measure_api

log = logging.getLogger("recon.service")

# What a finding says of one photograph it names. A finding that is not here concerns the set, and
# its list of photographs is no reason any one of them is weak.
WEAK = {
    "photographs-not-placed": "Not placed by the full pass",
    "photographs-not-confirmed": "Not confirmed by the pictures",
    "photographs-left-out": "Could not be prepared for the full pass",
    "blurred-photographs": "Looks soft or blurred",
    "dark-photographs": "Mostly black",
    "blown-photographs": "Mostly blown out",
    "lens-partly-covered": "A corner of the lens looks covered",
    "shutter-too-slow": "Expected to be smeared: a slow shutter for the movement",
    "grey-dark-parts": "Its dark parts are grey",
}
# Say that nothing has sized or checked the model: no longer so once a distance has.
_UNTIL_SIZED = ("size-unknown", "size-not-checked")


def _instruction(finding: dict) -> str | None:
    if not finding["plan"]:
        return None
    action = finding["plan"][0]
    return finding.get("said", {}).get(action) or ACTIONS[action]["do"]


def _shown(finding: dict) -> dict:
    return {
        "id": finding["id"],
        "severity": finding["severity"],
        "title": finding["title"],
        "because": finding["because"],
        "instruction": _instruction(finding),
        "evidence": finding["evidence"],
        "photographs": finding["photographs"],
        "more": finding["more"],
        "weak": WEAK.get(finding["id"]),
    }


def view(document: dict, sized_by_reference: bool = False) -> dict:
    """`measured` are findings the coach states as measured; `possible` is everything else it
    gives (a hypothesis, an estimate that rests on guessed limits), never to be shown as fact.
    Each keeps the coach's order. A finding whose facts could not be had is not in the document,
    and `not_computed` says what was not."""
    found = [
        f for f in document["findings"] if not (sized_by_reference and f["id"] in _UNTIL_SIZED)
    ]
    return {
        "measured": [_shown(f) for f in found if f["kind"] == "measured"],
        "possible": [_shown(f) for f in found if f["kind"] != "measured"],
        "not_computed": document["not_assessed"],
    }


def add_routes(
    api: APIRouter,
    *,
    owner: list,
    project_of: Callable[[str], Project],
    coaching: agent_view.Coaching,
) -> None:
    @api.get("/projects/{project_id}/findings", dependencies=owner)
    def findings(project_id: str) -> dict:
        project = project_of(project_id)
        folder = project.latest_reconstruction("full", status="done")
        if folder is None or not (folder / "datasheet.json").is_file():
            raise HTTPException(404, "no finished full pass yet")
        try:
            project.layout.require("results")
            project.layout.require("originals")
        except LocationError as exc:
            raise HTTPException(503, "the project's files are not there") from exc
        try:
            found = coaching.of(folder, lambda: agent_view.runs_of(project))
        except Exception as exc:  # whatever a damaged file raises: the answer names no path
            log.warning("no findings for %s", folder.name, exc_info=True)
            raise HTTPException(500, "the analysis of this pass failed") from exc
        head = {"reconstruction": folder.name}
        if found is None:
            return head | {"state": "computing", "retry_after_s": agent_view.COACH_RETRY_S}
        sized = measure_api.Scales(project).effective(folder.name)["state"] == "from-reference"
        return head | {"state": "ready"} | view(found, sized)
