"""GET /projects/{id}/next-pass: what to do before the next pass (recon.next_pass), from what the
Studio already holds of the newest finished full pass, the one before it and the live preview.

A paired phone reads it, so it holds no names, no paths and no words from a node or a file."""

from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query

from recon import next_pass
from recon.project import Project, library, placement
from recon.project.layout import LocationError
from recon.service import (
    agent_view,
    findings_view,
    measure_api,
    pass_cameras,
    passes,
    products,
    renditions,
)

log = logging.getLogger("recon.service")

# The findings whose places are shown: each is among `findings_view.SHOWN_BY_DEFAULT`.
_PLACED = {"too-few-photographs": "thin", "mesh-misses-points": "off"}
_SIZE = {"size-unknown": "unknown", "size-not-checked": "not checked"}
_NO_VIEWS = "how many photographs see each part"


def _points(finding: dict) -> list[list[float]]:
    positions = (finding.get("where") or {}).get("positions")
    return positions if isinstance(positions, list) else []


def _solved(project: Project, folder: Path, sheet: dict) -> tuple[list[dict], list]:
    """The pass's own cameras and sparse points; for a pass at the phone's poses without any,
    the phone's cameras."""
    try:
        found = pass_cameras.parse((folder / "cameras.json").read_bytes())
        return found["cameras"], found["points"] or []
    except FileNotFoundError:
        pass
    except (OSError, ValueError):
        log.warning("%s: its cameras are not used", folder.name, exc_info=True)
        return [], []
    if not pass_cameras.phones_frame(sheet):
        return [], []
    try:
        posed = [
            {
                "run_id": c.run_id,
                "photo_id": c.photo_id,
                "position": c.position.tolist(),
                "rotation": c.rotation.tolist(),
                **{k: getattr(c, k) for k in ("width", "height", "fx", "fy", "cx", "cy")},
            }
            for c in agent_view.runs_of(project).posed(None)
        ]
        return posed, []
    except (OSError, ValueError, KeyError, TypeError):
        log.warning("%s: the phone's poses are not used", folder.name, exc_info=True)
        return [], []


def _given(sheet: dict) -> set[tuple[str, str]]:
    inputs = sheet.get("inputs")
    listed = inputs.get("photos") if isinstance(inputs, dict) else None
    return {
        (p["run_id"], p["photo_id"])
        for p in (listed if isinstance(listed, list) else [])
        if isinstance(p, dict) and "run_id" in p and "photo_id" in p
    }


def _seen(project: Project, folder: Path, document: dict) -> next_pass.Seen:
    """One pass as `recon.next_pass` reads it; `document` is the coach's analysis of it."""
    sheet = products.document(folder / "datasheet.json")
    photos = project.photos()
    was = _given(sheet)
    # The catalog's order is the order of capture; a photograph rejected since is not spoken of.
    given = [
        (p["run"], p["id"]) for p in photos if library.goes_in(p) and (p["run"], p["id"]) in was
    ]
    placed = placement.placed(project, folder)
    said, _ = placement.account(project, folder)
    findings = {f["id"]: f for f in document["findings"] if f["kind"] == "measured"}
    shown = {k: v for k, v in findings.items() if k in findings_view.SHOWN_BY_DEFAULT}
    registration = sheet.get("registration")
    registration = registration if isinstance(registration, dict) else {}
    focal = sheet.get("focal") or (sheet.get("sfm") or {}).get("focal") or {}
    mesh = sheet.get("mesh") if isinstance(sheet.get("mesh"), dict) else {}
    pieces, count = registration.get("pieces"), registration.get("registered")
    total = registration.get("photos")
    omitted = (sheet.get("inputs") or {}).get("omitted")
    sized = measure_api.Scales(project).effective(folder.name)["state"] == "from-reference"
    size = None if sized else next((v for k, v in _SIZE.items() if k in shown), None)
    cameras, points = _solved(project, folder, sheet)
    return next_pass.Seen(
        name=folder.name,
        given=given,
        placed=count if type(count) is int else None,
        photos=total if type(total) is int else None,
        missing={
            k: (said.get(k) or {}).get("said") for k in given if placed and placed.get(k) is False
        },
        cameras=cameras,
        points=points,
        sensor_frame={(p["run"], p["id"]) for p in photos if renditions.from_phone(p)},
        up=pass_cameras.frame(sheet)["up"] == "+z",
        tilt=focal.get("state") == "undetermined",
        pieces=pieces if type(pieces) is int else 1,
        left_out=sum(
            o.get("reason") not in library.CHOSEN_REASONS
            for o in (omitted if isinstance(omitted, list) else [])
            if isinstance(o, dict)
        ),
        lenses="several-lenses" in shown,
        surface=bool(mesh.get("triangles"))
        and not any(n["what"] == _NO_VIEWS for n in document["not_assessed"]),
        size=size,
        **{name: _points(shown[fid]) for fid, name in _PLACED.items() if fid in shown},
    )


def _earlier(project: Project, folder: Path) -> Path | None:
    """The newest finished full pass before `folder` that was given other photographs: a product
    added to a pass is no new look at the subject."""
    with project.db() as conn:
        rows = conn.execute(
            "select id from reconstructions where kind = 'full' and status = 'done'"
            " order by rowid desc"
        ).fetchall()
    folders = [f for row in rows if (f := project.reconstruction(row["id"])) is not None]
    if folder not in folders:
        return None
    given = _given(products.document(folder / "datasheet.json"))
    for older in folders[folders.index(folder) + 1 :]:
        was = _given(products.document(older / "datasheet.json"))
        if was and was != given:
            return older
    return None


def add_routes(
    api: APIRouter,
    *,
    project_of: Callable[[str], Project],
    runtime: Callable[[Project], object],
    coaching: agent_view.Coaching,
) -> None:
    def coached(project: Project, folder: Path) -> dict | None:
        return coaching.of(
            folder, lambda: agent_view.runs_of(project), agent_view.photo_ids(project)
        )

    @api.get("/projects/{project_id}/next-pass")
    def next_pass_block(project_id: str, plan: bool = Query(False, alias="map")) -> dict:
        project = project_of(project_id)
        folder = passes.folder_of(project, None)
        if folder is None or not (folder / "datasheet.json").is_file():
            return {"state": "none"}
        try:
            project.layout.require("results")
            project.layout.require("originals")
        except LocationError as exc:
            raise HTTPException(503, "the project's files are not there") from exc
        try:
            older = _earlier(project, folder)
            found = coached(project, folder)
            before = coached(project, older) if older and found is not None else None
            if found is None or (older and before is None):
                return {"state": "computing", "retry_after_s": agent_view.COACH_RETRY_S}
            seen = _seen(project, folder, found)
            standing = placement.standing(project, folder)
            seen.added = (standing or {}).get("added", 0)
            preview = runtime(project)
            snapshot, gaps = preview.snapshot(), preview.gaps()
            named = {(c.get("run_id"), c.get("photo_id")) for c in snapshot.get("cameras") or []}
            if named & set(seen.given):
                seen.gaps = gaps.get("gaps") or []
                seen.advice = preview.advice(None)["items"]
                own = pass_cameras.own_frame(products.document(folder / "datasheet.json"))
                seen.preview_fit = pass_cameras.from_preview(snapshot["cameras"], seen.cameras, own)
            last = fit = None
            if older:
                last = _seen(project, older, before)
                fit = passes.alignment(folder, older)["fit"]
            block = next_pass.block(seen, last, fit)
            if plan:
                frame = pass_cameras.frame(products.document(folder / "datasheet.json"))
                block |= {"frame": frame, "map": next_pass.plan_map(seen)}
        except Exception as exc:  # whatever a damaged file raises: the answer names no path
            log.warning("no next-pass block for %s", folder.name, exc_info=True)
            raise HTTPException(500, "the analysis of this pass failed") from exc
        return {"state": "ready"} | block
