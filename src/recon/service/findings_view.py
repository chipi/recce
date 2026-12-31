"""The coach's facts and findings of the latest full pass as the Studio shows them, with no model
and without running the coach by hand.

The analysis and its kept copy are the coach's own (`agent_view.Coaching`), so the Studio and an
agent read the same findings."""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from pathlib import Path

from fastapi import APIRouter, HTTPException

from recon.coach.actions import ACTIONS
from recon.project import Project
from recon.project.layout import LocationError
from recon.service import agent_view, measure_api, passes, products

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

# The measured findings shown without being asked for. One shown by default costs more when false
# than it gains when true: an id is added after it has been looked at on real sets, and the commit
# that adds it records by whom. The first ones stand on what the pass itself counted or stated;
# `mesh-misses-points` and `several-lenses` were held against four real sets on 2026-12-29.
SHOWN_BY_DEFAULT = frozenset(
    {
        "photographs-not-placed",
        "photographs-left-out",
        "model-in-pieces",
        "too-few-photographs",
        "size-unknown",
        "size-not-checked",
        "mesh-misses-points",
        "several-lenses",
    }
)

# The oldest `sfm/colmap` version from which the fact under a finding can be trusted: the focal
# length's test and the file's focal length it is held against (ADR-0014, ADR-0015, ADR-0017).
TRUSTED_FROM = {"focal-length-undetermined": 19, "focal-length-off-prior": 19}
_RERUN = (
    "This pass was made with an older camera solve: run it again to see whether its focal"
    " length is determined."
)

# What the coach says it could not assess (`what`, `why`), said to a person: a name, and the
# first sentence whose pattern is found in the coach's reason.
_UNREAD = (r"(\d+) (?:photographs )?could not be read", r"\1 of the photographs could not be read.")
NOT_ASSESSED: dict[str, tuple[str, tuple[tuple[str, str], ...]]] = {
    "the strength of the matching": (
        "How well the photographs hold together",
        (("", "This pass does not record the figures for it."),),
    ),
    "how much light there was": (
        "How much light there was",
        (("", "The photographs' files do not state ISO or aperture."),),
    ),
    "the heights of the cameras": (
        "Whether the photographs were taken from one height",
        (
            ("which way is up", "This pass cannot tell which way is up."),
            ("", "There is no distance to compare the heights with."),
        ),
    ),
    "the model's size": ("The model's size", (("", "This pass states nothing about its size."),)),
    "cost": ("Time taken", (("", "The Studio does not keep how long each step takes."),)),
    "peak memory against the node's allowance": (
        "Memory used",
        (("", "The render node's memory limit is not recorded."),),
    ),
    "blur and exposure": (
        "Blur and exposure",
        (("", "There are no measurements of the photographs, and no photographs to measure."),),
    ),
    "blur and exposure of some photographs": ("Blur and exposure of some photographs", (_UNREAD,)),
    "a covered or veiled lens, and movement blur": (
        "A covered lens, and blur from movement",
        (_UNREAD, ("", "The original photographs are not there.")),
    ),
    "how the photographs were taken": (
        "Camera settings",
        (("", "The original photographs are not there."),),
    ),
    "the expected smear of each photograph": (
        "Blur expected from shutter time and movement",
        (
            ("capture time", "The files do not state capture times finely enough."),
            ("", "No two neighbouring photographs are close enough in time."),
        ),
    ),
    "how many photographs see each part": (
        "How many photographs see each part",
        (("", "There is no mesh, or too few camera positions."),),
    ),
    "surface agreement": (
        "Whether the mesh follows what the photographs locate",
        (
            (
                "sparse points",
                "A pass made from a phone's positions has no points to hold the mesh against.",
            ),
            ("", "There is no mesh, or too little to compare it with."),
        ),
    ),
    "the mesh": ("The mesh", (("", "Its file cannot be read."),)),
    "coverage": (
        "How much of each photograph has surface",
        (
            ("no cameras", "The camera positions are not kept."),
            ("", "This pass has no mesh."),
        ),
    ),
    "coverage of the subject": (
        "Holes in the subject itself",
        (("", "The subject cannot be told apart from what is behind it."),),
    ),
    "where the cameras stood": (
        "Where the cameras stood",
        (("", "This pass keeps no camera positions."),),
    ),
    "the gap list": (
        "Places to photograph again",
        (("", "Only the live preview works these out, and there is none for this pass."),),
    ),
    "which photographs the pictures did not confirm": (
        "Which photographs are not confirmed",
        (
            (
                r"counts (\d+), the live preview names (\d+)",
                r"The pass counts \1 and the live preview names \2, so they are not listed.",
            ),
        ),
    ),
    "which photographs were not placed": (
        "Which photographs were not placed",
        (("", "This is an older pass that does not keep its camera positions."),),
    ),
    "the scorecard's figures": (
        "Earlier measurements of this model",
        (("", "They belong to another pass or an older version."),),
    ),
    "repeatability": (
        "Whether another run gives the same result",
        (("", "That needs a second run of the same photographs."),),
    ),
    "which photographs are weakly tied into the model": (
        "Which photographs are weakly tied to the others",
        (("", "The pass does not record which photographs see the same points."),),
    ),
    "the places the live preview marked to shoot again": (
        "Places the live preview marked",
        (
            (
                r"marked (\d+ places?); (\d+) could be checked .* and (\d+) (has|have) surface",
                r"The preview marked \1; of the \2 this pass can check, \3 now \4 surface.",
            ),
        ),
    ),
    "why the dark parts of some photographs are grey": (
        "Why some dark parts look grey",
        ((r"from (.+) on this pass", r"This pass cannot tell it apart from \1."),),
    ),
    "blank or glossy surfaces as a cause of holes": (
        "Whether blank or glossy surfaces cause the holes",
        ((r"from (.+) on this pass", r"This pass cannot tell it apart from \1."),),
    ),
}


def _plain(entry: dict) -> dict:
    name, sentences = NOT_ASSESSED.get(entry["what"], (entry["what"], ()))
    for pattern, sentence in sentences:
        if found := re.search(pattern, entry["why"]):
            return {"what": name, "why": found.expand(sentence)}
    return {"what": name, "why": "This pass cannot tell."}


def solve_version(folder: Path) -> int | None:
    """The `sfm/colmap` version the pass in `folder` was made with; None where it is not kept."""
    versions = products.document(folder / products.MADE_WITH).get("versions")
    try:
        return int(versions["sfm/colmap"])
    except (KeyError, TypeError, ValueError):
        return None


def _instruction(finding: dict) -> str | None:
    if not finding["plan"] or finding["id"] in agent_view.IN_THE_BLOCK:
        return None
    action = finding["plan"][0]
    if action in agent_view.ASKING:
        return None
    return finding.get("said", {}).get(action) or ACTIONS[action]["do"]


def _shown(finding: dict) -> dict:
    return {
        "id": finding["id"],
        "severity": finding["severity"],
        "title": finding["title"],
        "because": finding["because"],
        "instruction": _instruction(finding),
        # A cause guessed for a photograph is the coach's to say, not the Studio's.
        "evidence": [
            e for e in agent_view.explanation(finding)["evidence"] if not e.get("guessed_cause")
        ],
        "photographs": finding["photographs"],
        "more": finding["more"],
        "weak": WEAK.get(finding["id"]),
    }


def view(document: dict, sized_by_reference: bool = False, solve: int | None = None) -> dict:
    """`measured` are the measured findings shown by default, `unchecked` the other measured
    ones, and `possible` everything else the coach gives (a hypothesis, an estimate that rests on
    guessed limits), never to be shown as fact. Each keeps the coach's order. A finding whose
    facts could not be had is not in the document, and `not_computed` says what was not.

    `solve` is the pass's `sfm/colmap` version, None counting as older than any: a finding whose
    fact was corrected since is left out, and `rerun` says so."""
    found = [
        f for f in document["findings"] if not (sized_by_reference and f["id"] in _UNTIL_SIZED)
    ]
    old = [f for f in found if f["id"] in TRUSTED_FROM and (solve or 0) < TRUSTED_FROM[f["id"]]]
    found = [f for f in found if f not in old]
    measured = [f for f in found if f["kind"] == "measured"]
    return {
        "measured": [_shown(f) for f in measured if f["id"] in SHOWN_BY_DEFAULT],
        "unchecked": [_shown(f) for f in measured if f["id"] not in SHOWN_BY_DEFAULT],
        "possible": [_shown(f) for f in found if f["kind"] != "measured"],
        "not_computed": [_plain(n) for n in document["not_assessed"]],
        "rerun": _RERUN if old else None,
    }


def add_routes(
    api: APIRouter,
    *,
    owner: list,
    project_of: Callable[[str], Project],
    coaching: agent_view.Coaching,
) -> None:
    @api.get("/projects/{project_id}/findings", dependencies=owner)
    def findings(project_id: str, reconstruction: str | None = None) -> dict:
        project = project_of(project_id)
        folder = passes.folder_of(project, reconstruction)
        if folder is None or not (folder / "datasheet.json").is_file():
            raise HTTPException(404, "no finished full pass yet")
        try:
            project.layout.require("results")
            project.layout.require("originals")
        except LocationError as exc:
            raise HTTPException(503, "the project's files are not there") from exc
        try:
            found = coaching.of(
                folder,
                lambda: agent_view.runs_of(project),
                agent_view.photo_ids(project),
                catalog=project.path.parent,
            )
        except agent_view.CoachError as exc:
            raise HTTPException(500, "the analysis of this pass failed") from exc
        except Exception as exc:  # whatever a damaged file raises: the answer names no path
            log.warning("no findings for %s", folder.name, exc_info=True)
            raise HTTPException(500, "the analysis of this pass failed") from exc
        head = {"reconstruction": folder.name}
        if found is None:
            return head | {"state": "computing", "retry_after_s": agent_view.COACH_RETRY_S}
        sized = measure_api.Scales(project).effective(folder.name, serve=False)["state"] in (
            "from-reference",
            "from-points",
            "from-bars",
        )
        return head | {"state": "ready"} | view(found, sized, solve_version(folder))
