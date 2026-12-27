"""What an agent reads of the Studio (RFC-0024 sections B, D and E), and the logins it reads with.

The routes under `/agent-view` answer an agent login and the Studio's own token, never a phone.
They give figures and words: no picture, project file, path, address, share or login. A route of
another part of the API is not opened to agents, so what is added there does not reach one.

Every string that may hold words from a file, a person or another machine is sent as
`{"untrusted_text": ...}`, cut to a length and without control characters. Plain strings are the
Studio's own: ids, states, kinds and times."""

from __future__ import annotations

import contextlib
import logging
import re
import sqlite3
from collections.abc import Callable
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from recon import workflows as wf
from recon.project import Project, ProjectError, inventory, library, measure
from recon.project.layout import LocationError
from recon.service import agent_logins, measure_api, servers
from recon.service.auth import Auth
from recon.service.gate import AGENT
from recon.service.photo_info import photo_info
from recon.service.servers_api import Links

log = logging.getLogger("recon.service")

MARK = "untrusted_text"
TEXT_CHARS = 200
LONG_CHARS = 500
ID_CHARS = 255
MOST_PAGE = 100
MOST_GAPS = 50
MOST_RUNS = 20
MOST_JOBS = 10
MOST_LISTED = 100
MOST_EVIDENCE = 20

_TOKEN = re.compile(r"[A-Za-z0-9_.:+/-]{1,64}")
# The fields whose strings are the program's own words; one that does not look like a word of it
# is marked all the same.
_PLAIN = frozenset(
    "kind state status scope level made_at created_at updated_at started_at ended_at taken up"
    " handedness units source reconstruction stage stages id run_id job_id device_kind flag why"
    " priority role offered_stages".split()
)
_PHRASES = frozenset({"waiting for a node", "lost contact", "model units"})
# Never sent, wherever they stand.
_DROPPED = frozenset({"file", "path", "view_file", "view_path", "sha256", "server", "url"})


def marked(value: object, chars: int = TEXT_CHARS) -> dict | None:
    """Words that are data: from a file, a person or another machine."""
    if value is None:
        return None
    text = "".join(c if c.isprintable() else " " for c in str(value))
    return {MARK: text[:chars]} | ({"truncated": True} if len(text) > chars else {})


def safe(value: object, key: str = "", chars: int = LONG_CHARS) -> object:
    """`value`, a document of figures and words, with every word that is not the program's own
    marked, lists cut and keys that are not words dropped."""
    if isinstance(value, str):
        if key in _PLAIN and (_TOKEN.fullmatch(value) or value in _PHRASES):
            return value
        return marked(value, chars)
    if isinstance(value, dict):
        return {
            k: safe(v, k, chars)
            for k, v in list(value.items())[:MOST_LISTED]
            if isinstance(k, str) and _TOKEN.fullmatch(k) and k not in _DROPPED
        }
    if isinstance(value, list | tuple):
        return [safe(v, key, chars) for v in value[:MOST_LISTED]]
    if value is None or isinstance(value, bool | int | float):
        return value
    return marked(value, chars)


def _page(total: int, cursor: int, got: int) -> dict:
    after = cursor + got
    return {"total": total, "cursor": cursor, "next_cursor": after if after < total else None}


def _scale(found: dict | None) -> dict:
    """What a length of this answer is worth. `found` is `Scales.effective`."""
    found = found or {}
    factor = found.get("factor")
    if factor is None:
        lengths = "arbitrary model units, not metres: the size is unknown"
    elif factor == 1:
        lengths = "metres"
    else:
        lengths = "model units, not metres: multiply by metres_per_model_unit"
    return {
        "state": found.get("state") or "arbitrary",
        "metres_per_model_unit": factor,
        "uncertainty_rel": found.get("uncertainty"),
        "lengths": lengths,
    }


class NewLogin(BaseModel):
    name: str = Field(max_length=1000)
    scope: Literal["read", "act"]


def forgotten_said(reason: str | None) -> str | None:
    """A forgotten folder's name is a place on a disk."""
    if reason and reason.startswith("was on "):
        return "its folder was forgotten"
    return reason


def add_routes(  # noqa: C901 - one closure holds the route table
    api: APIRouter,
    *,
    auth: Auth,
    owner: list,
    bearer: Callable[[Request], str | None],
    store,
    project_of: Callable[[str], Project],
    runtime: Callable,
    runtimes: dict,
    workflows: wf.WorkflowStore,
    links: Links,
) -> None:
    def require_reader(request: Request) -> None:
        if not (request.scope.get(AGENT) or auth.is_launch(bearer(request))):
            raise HTTPException(403, "only an agent login or the Studio itself may do this")

    reader = [Depends(require_reader)]

    @api.get("/agent-logins", dependencies=owner)
    def login_list() -> dict:
        return {"logins": auth.agents.list()}

    @api.post("/agent-logins", dependencies=owner)
    def login_make(body: NewLogin) -> dict:
        try:
            login, token = auth.agents.make(body.name, body.scope)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        return {"login": login, "token": token}

    @api.delete("/agent-logins/{login_id}", dependencies=owner)
    def login_remove(login_id: str) -> dict:
        if not auth.agents.remove(login_id):
            raise HTTPException(404, "no such agent login")
        return {"removed": login_id}

    def looked(request: Request, project: Project) -> None:
        """The project's log names the login that read it, once a day."""
        login = request.scope.get(AGENT)
        if login is None or not auth.agents.read_due(login["id"], project.id):
            return
        named = agent_logins.clean_name(login["name"])
        with contextlib.suppress(sqlite3.Error, OSError):
            project.log(f"read by the agent login {named}", who="agent", client=named)

    def opened(request: Request, project_id: str) -> Project:
        project = project_of(project_id)
        looked(request, project)
        return project

    def running_preview(project: Project):
        return runtimes.get(str(project.path))

    def recon_of(project: Project, kind: str) -> str | None:
        found = project.latest_reconstruction(kind, status="done" if kind == "full" else None)
        return found.name if found else None

    def scales(project: Project) -> measure_api.Scales:
        rt = running_preview(project)
        return measure_api.Scales(project, rt.snapshot if rt is not None else None)

    def scale_of(project: Project, kind: str) -> dict:
        kept = scales(project)
        return _scale(kept.effective(kept.current()[kind] or measure.PREVIEW))

    def about(project: Project, kind: str | None, rec: str | None = None) -> dict:
        """Which project and reconstruction an answer describes; `kind` None: the best one."""
        kind = kind or ("full" if recon_of(project, "full") else "preview")
        rec = rec or recon_of(project, kind)
        return {
            "project_id": project.id,
            "project_name": marked(project.name),
            "reconstruction": rec,
            "reconstruction_kind": kind if rec else None,
            "scale": scale_of(project, kind),
        }

    def row_of(project: Project) -> dict:
        found = project.summary()
        workflow = found["workflow"]
        with contextlib.suppress(wf.WorkflowError):
            name = workflows.get(workflow["id"], workflow["version"])["name"]
            workflow = {**workflow, "name": name}
        return {
            "project_id": project.id,
            "name": marked(found["name"]),
            "tags": [marked(t) for t in found["tags"]],
            "archived": found["archived"],
            "photographs": found["photo_count"],
            "rejected": found["rejected"],
            "placed_share": found["placed_share"],
            "has_full_pass": found["has_full_pass"],
            "created_at": found["created_at"],
            "updated_at": found["updated_at"],
            "workflow": safe(workflow),
        }

    @api.get("/agent-view/projects", dependencies=reader)
    def projects(
        cursor: int = Query(0, ge=0, le=10**9),
        limit: int = Query(50, ge=1, le=MOST_PAGE),
    ) -> dict:
        found, damaged = store.survey()
        every: list[Project | None] = [*found, *([None] * len(damaged))]
        rows = []
        for i, project in enumerate(every[cursor : cursor + limit], start=cursor):
            if project is not None:
                with contextlib.suppress(sqlite3.DatabaseError):
                    rows.append(row_of(project))
                    continue
            broken = damaged[i - len(found)] if project is None else project
            rows.append(
                {"project_id": broken.id, "name": marked(broken.name), "cannot_be_opened": True}
            )
        return {"projects": rows} | _page(len(every), cursor, len(every[cursor : cursor + limit]))

    def server_label(address: str | None) -> dict | None:
        link = servers.find(links.home, address)
        return marked(link["label"]) if link else None

    def job_row(job: dict) -> dict:
        stages = [s for s in job.get("stages") or [] if isinstance(s, dict)]
        waiting = [
            {"stage": safe(s.get("stage"), "stage"), "reason": marked(s["reason"], LONG_CHARS)}
            for s in stages
            if s.get("reason") and s.get("state") not in ("running", "done", "failed")
        ]
        return {
            "job_id": job["job_id"],
            "kind": safe(job["kind"], "kind"),
            "state": job["state"],
            "progress": job["progress"],
            "created_at": job["created_at"],
            "server": server_label(job.get("server")),
            "error": marked(job.get("error"), LONG_CHARS),
            "waiting": waiting,
        }

    @api.get("/agent-view/projects/{project_id}", dependencies=reader)
    def project_state(request: Request, project_id: str) -> dict:
        project = opened(request, project_id)
        detail = project.detail()
        jobs = project.jobs()
        kept = ("run_id", "kind", "device", "started_at", "ended_at", "photos", "rejected")
        return {
            "about": about(project, None),
            "project": row_of(project),
            "runs": [
                safe({k: r[k] for k in kept}, chars=TEXT_CHARS) for r in detail["runs"][-MOST_RUNS:]
            ],
            "runs_total": len(detail["runs"]),
            "latest_full_pass": recon_of(project, "full"),
            "latest_preview": recon_of(project, "preview"),
            "running_job": project.running_job(),
            "jobs": [job_row(j) for j in jobs[:MOST_JOBS]],
            "jobs_total": len(jobs),
        }

    @api.get("/agent-view/projects/{project_id}/jobs/{job_id}", dependencies=reader)
    def job(request: Request, project_id: str, job_id: str) -> dict:
        project = opened(request, project_id)
        try:
            found = project.job(job_id)
        except ProjectError as exc:
            raise HTTPException(404, str(exc)) from exc
        with project.db() as conn:
            items = inventory.items(conn, ("job",), job_id)
        left = [i for i in items if i["status"] == "omitted"]
        kept = ("stage", "state", "attempts", "reason", "error", "warning", "assigned_because")
        return {
            "about": about(project, "full", found["result"].get("reconstruction")),
            "job": job_row(found)
            | {
                "warnings": [marked(w, LONG_CHARS) for w in found["warnings"][:MOST_LISTED]],
                "stages": [
                    safe({k: s[k] for k in kept if k in s})
                    for s in found["stages"]
                    if isinstance(s, dict)
                ],
                "left_out": {
                    "total": len(left),
                    "photographs": [
                        {
                            "photo": marked(i["id"], ID_CHARS),
                            "reason": marked(i.get("reason")),
                        }
                        for i in left[:MOST_LISTED]
                    ],
                },
            },
        }

    @api.get("/agent-view/projects/{project_id}/quality", dependencies=reader)
    def quality(request: Request, project_id: str) -> dict:
        project = opened(request, project_id)
        rt = runtime(project)
        sheet = rt.full_datasheet()
        kind = "full" if sheet else "preview"
        sheet = sheet or rt.preview_datasheet()
        if not sheet:
            raise HTTPException(404, "no datasheet yet")
        kept = measure_api.Scales(project, rt.snapshot)
        found = kept.effective(kept.current()[kind] or measure.PREVIEW)
        shown = measure_api.presented(sheet, found)
        # Not `provenance`: it names the server and the nodes. Not `sfm`, `inputs` or
        # `georeference`: per-photograph records, and where the photographs were taken.
        keys = (
            "datasheet reconstruction kind made_at frame registration coverage mesh texture focal"
            " failed products"
        ).split()
        statement = shown["scale"].get("statement")
        rec = sheet.get("reconstruction")
        return {
            "about": about(project, kind, rec if isinstance(rec, str) else None),
            "report": {k: safe(shown[k], k) for k in keys if k in shown},
            "scale_statement": marked(statement, LONG_CHARS),
            "statements": [
                marked(s, LONG_CHARS) for s in (shown.get("limits") or [])[:MOST_LISTED]
            ],
            "statements_total": len(shown.get("limits") or []),
        }

    def gap_row(gap: dict) -> dict:
        text = gap.get("text") or {}
        evidence = gap.get("evidence") or {}
        region = gap.get("region") or {}
        near = (gap.get("place") or {}).get("from")
        photos = evidence.get("photos") or []
        if one := evidence.get("photo"):
            photos = [one.get("id")]
        severity = gap.get("severity") or {}
        return {
            "id": safe(gap.get("id"), "id"),
            "kind": safe(gap.get("kind"), "kind"),
            "scope": safe(gap.get("scope"), "scope"),
            "severity": safe(severity.get("level"), "level"),
            "severity_score": safe(severity.get("score")),
            "status": safe((gap.get("status") or {}).get("state"), "state"),
            "region": {
                "centre": safe(region.get("centre")),
                "radius": safe(region.get("radius")),
            }
            if region
            else None,
            "instruction": marked(text.get("instruction"), LONG_CHARS),
            "title": marked(text.get("title")),
            "why": marked(text.get("why"), LONG_CHARS),
            "photographs": {
                "total": len(photos),
                "ids": [marked(p, ID_CHARS) for p in photos[:MOST_EVIDENCE]],
            },
            "nearest_photograph": {
                "photo": marked(near.get("photo_id"), ID_CHARS),
                "run_id": safe(near.get("run_id"), "run_id"),
                "distance": safe(near.get("distance_m")),
            }
            if near
            else None,
            "viewpoints": [
                {
                    "position": safe(v.get("position")),
                    "look_at": safe(v.get("look_at")),
                    "distance": safe(v.get("distance_m")),
                }
                for v in gap.get("viewpoints") or []
            ],
        }

    @api.get("/agent-view/projects/{project_id}/gaps", dependencies=reader)
    def gaps(
        request: Request,
        project_id: str,
        kind: str | None = Query(None, max_length=40),
        cursor: int = Query(0, ge=0, le=10**9),
        limit: int = Query(20, ge=1, le=MOST_GAPS),
    ) -> dict:
        project = opened(request, project_id)
        doc = runtime(project).gaps()
        listed = [g for g in doc.get("gaps") or [] if kind is None or g.get("kind") == kind]
        rows = [gap_row(g) for g in listed[cursor : cursor + limit]]
        frame = doc.get("frame") or {}
        rec = (doc.get("reconstruction") or {}).get("id")
        return {
            # The preview's list: none is computed from a full pass.
            "about": about(project, "preview", rec if isinstance(rec, str) else None),
            "frame": {
                "name": marked(frame.get("name")),
                "id": safe(frame.get("id"), "id"),
                "up": safe((frame.get("axes") or {}).get("up"), "up"),
                "scale_state": safe(frame.get("scale_state"), "state"),
            },
            "viewpoints_are": "candidates, never an order: Recce knows no free space",
            "gaps": rows,
        } | _page(len(listed), cursor, len(rows))

    @api.get("/agent-view/projects/{project_id}/advice", dependencies=reader)
    def advice(request: Request, project_id: str) -> dict:
        project = opened(request, project_id)
        return {
            "about": about(project, None),
            "advice": safe(runtime(project).advice(None)),
        }

    def held_of(project: Project) -> dict:
        rt = running_preview(project)
        return {} if rt is None else rt.held()

    def photo_row(row: dict) -> dict:
        attention = row.get("attention")
        # The forgotten folder's name is a place on a disk.
        if isinstance(attention, str) and attention.startswith("missing: was on"):
            attention = "missing: its folder was forgotten"
        return {
            "run_id": row["run_id"],
            "photo_id": marked(row["photo_id"], ID_CHARS),
            "name": marked(row["name"], ID_CHARS),
            "taken": safe(row["taken"], "taken"),
            "width": row["width"],
            "height": row["height"],
            "raw": row["raw"],
            "flag": row["flag"],
            "status": safe(row["status"], "status"),
            "placed": row["placed"],
            "held": marked(row.get("held")),
            "attention": marked(attention),
            # One of the engine's own words (recon.photo_reason).
            "why_not_placed": row.get("why"),
            "said": marked(row.get("said"), LONG_CHARS),
            "best_inliers": row.get("best_inliers"),
        }

    @api.get("/agent-view/projects/{project_id}/photos", dependencies=reader)
    def photos(
        request: Request,
        project_id: str,
        status: Literal["unplaced", "held", "attention"] | None = None,
        run: str | None = Query(None, max_length=128),
        cursor: int = Query(0, ge=0, le=10**9),
        limit: int = Query(50, ge=1, le=MOST_PAGE),
    ) -> dict:
        project = opened(request, project_id)
        sort = "why" if status == "unplaced" else "taken"
        filters = {"run": run, "status": status}
        found = library.listing(project, filters, cursor, limit, sort, held_of(project))
        rows = [photo_row(r) for r in found["photos"]]
        return {
            "about": about(project, "full"),
            # Which photographs are placed is the latest full pass's to say.
            "placement_known": found["unplaced"] is not None,
            "not_placed": found["unplaced"],
            "photographs": rows,
        } | _page(found["total"], cursor, len(rows))

    @api.get("/agent-view/projects/{project_id}/photos/{run_id}/{photo_id}", dependencies=reader)
    def photo(request: Request, project_id: str, run_id: str, photo_id: str) -> dict:
        project = opened(request, project_id)
        try:
            found = library.one(project, run_id, photo_id, held_of(project))
        except library.UnknownPhotoError as exc:
            raise HTTPException(404, str(exc)) from exc
        info = {}
        with contextlib.suppress(LocationError):
            path = project.stored(run_id, found["file"])
            if path is not None and path.is_file():
                try:
                    info = photo_info(path)
                except Exception:  # LibRaw's errors have no common base with OSError
                    log.warning("%s/%s cannot be read", run_id, photo_id, exc_info=True)
        rt = running_preview(project)
        said = None if rt is None else rt.states.get((run_id, photo_id))
        info.pop("name", None)
        return {
            "about": about(project, "full"),
            "photograph": photo_row(found["row"])
            | {
                "camera_and_exposure": safe(info),
                "preview": None
                if said is None
                else {"state": safe(said[0], "state"), "reason": marked(said[1])},
                "files": [
                    {
                        "role": marked(i["role"]),
                        "status": safe(i["status"], "status"),
                        "reason": marked(forgotten_said(i.get("reason"))),
                    }
                    for i in found["inventory"][:MOST_EVIDENCE]
                ],
            },
        }

    def node_row(node: dict) -> dict:
        task = node.get("task") if isinstance(node.get("task"), dict) else None
        return {
            "name": marked(node.get("name")),
            "state": safe(node.get("state"), "state"),
            "last_seen_s": safe(node.get("last_seen_s")),
            "offered_stages": safe(node.get("stages"), "stages"),
            "memory_gb": safe(node.get("memory_gb")),
            "behind": bool(node.get("behind")),
            "working_on": None
            if task is None
            else {
                "stage": safe(task.get("stage"), "stage"),
                "job_id": safe(task.get("job_id"), "job_id"),
            },
        }

    def queued_row(entry: dict) -> dict:
        return {
            "job_id": safe(entry.get("job_id"), "job_id"),
            "stage": safe(entry.get("stage"), "stage"),
            "waiting_s": safe(entry.get("waiting_s")),
            "need_gb": safe(entry.get("need_gb")),
            "can_run": [marked(n) for n in (entry.get("can_run") or [])[:MOST_LISTED]],
            "reason": marked(entry.get("reason"), LONG_CHARS),
        }

    @api.get("/agent-view/nodes", dependencies=reader)
    def nodes() -> dict:
        rows = links.all_nodes()
        return {
            "servers": [
                {
                    "label": marked(row["label"]),
                    "default": row["default"],
                    "reachable": row["reachable"],
                    # What went wrong may name the server's address.
                    "error": None if row["reachable"] else "this server did not answer",
                    "offered_stages": safe(row["offered_stages"], "offered_stages"),
                    "nodes": [
                        node_row(n) for n in row["nodes"][:MOST_LISTED] if isinstance(n, dict)
                    ],
                    "queue": [
                        queued_row(q) for q in row["queue"][:MOST_LISTED] if isinstance(q, dict)
                    ],
                }
                for row in rows
            ]
        }
