"""What an agent reads of the Studio (RFC-0024 sections B, D and E), and the logins it reads with.

The routes under `/agent-view` answer an agent login and the Studio's own token, never a phone.
They give figures and words: no picture, project file, path, address, share or login. A route of
another part of the API is not opened to agents, so what is added there does not reach one.

Every string that may hold words from a file, a person or another machine is sent as
`{"untrusted_text": ...}`, cut to a length and without control characters. Plain strings are the
Studio's own: ids, states, kinds and times."""

from __future__ import annotations

import contextlib
import functools
import hashlib
import json
import logging
import re
import shutil
import sqlite3
import threading
import time
from collections.abc import Callable
from concurrent.futures import CancelledError, Future, ThreadPoolExecutor
from concurrent.futures import TimeoutError as StillRunning
from concurrent.futures import wait as finished_within
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from recon import limits
from recon import workflows as wf
from recon.agent.capabilities import total_memory_gb
from recon.coach import COACH_VERSION
from recon.coach.actions import ACTIONS
from recon.project import Project, ProjectError, inventory, layout, library, measure
from recon.project.layout import LocationError
from recon.project.store import atomic_write
from recon.safe import UnsafeNameError, resolve_within
from recon.service import agent_logins, check_points, measure_api, phone_copies, servers
from recon.service.auth import Auth
from recon.service.gate import AGENT
from recon.service.moving import Quiet
from recon.service.photo_info import photo_info
from recon.service.servers_api import Links
from recon.service.stopping import COACH_S as CLOSE_S
from recon.stages import child, external, memory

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
# How long an answer waits for an analysis before it says one is being computed. It takes several
# seconds for a set of tens of photographs.
COACH_WAIT_S = 3.0
COACH_RETRY_S = 10
# The most of this computer's memory an analysis may take, and the longest it may run, at low
# priority on a machine that is in use.
COACH_MEMORY_SHARE = memory.USABLE_TIGHT
COACH_TIME_S = 1800.0
# Analyses that failed or could not be written, remembered.
MOST_REMEMBERED = 32
# The coach's sentences are longer than a name.
OWN_CHARS = 1000

_TOKEN = re.compile(r"[A-Za-z0-9_.:+/-]{1,64}")
# The fields whose strings are the program's own words; one that does not look like a word of it
# is marked all the same.
_PLAIN = frozenset(
    "kind state status scope level made_at created_at updated_at started_at ended_at taken up"
    " handedness units source reconstruction stage stages id run_id job_id device_kind flag why"
    " priority role offered_stages".split()
)
_PHRASES = frozenset({"waiting for a node", "lost contact", "model units"})
# Never sent, wherever they stand. `georeference` and `gps` are places on a map.
_DROPPED = frozenset("file path view_file view_path sha256 server url georeference gps".split())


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


def _own(text: str | None) -> str | None:
    """A sentence of the coach's own, from the fixed text of its package and its figures."""
    if text is None:
        return None
    return "".join(c if c.isprintable() else " " for c in text)[:OWN_CHARS]


def coach_view(document: dict) -> dict:
    """The analysis: the coach's own sentences as they are; whatever can hold words of a file, a
    person or another machine (evidence, photograph ids, the datasheet's values) marked."""

    def check(said: dict) -> dict:
        return {
            "what": _own(said["what"]),
            "now": safe(said["now"]),
            "should": _own(said["should"]),
            "unit": _own(said["unit"]),
        }

    def action(item: dict) -> dict:
        return {
            "id": safe(item["id"], "id"),
            "kind": safe(item["kind"], "kind"),
            "recce_can": item["recce_can"],
            "root_cause": bool(item.get("root_cause")),
            "harm": safe(item["harm"]),
            "answers": [
                {
                    "finding": safe(a["finding"], "id"),
                    "share": safe(a["share"]),
                    "severity": safe(a["severity"], "level"),
                    "check": check(a["check"]),
                }
                for a in item["answers"]
            ],
        } | {k: _own(item[k]) for k in ("do", "why", "cost", "how")}

    def found(x: dict) -> dict:
        return {
            "id": safe(x["id"], "id"),
            "kind": safe(x["kind"], "kind"),
            "severity": safe(x["severity"], "level"),
            "title": _own(x["title"]),
            "because": _own(x["because"]),
            "check": check(x["check"]),
            "evidence": safe(x["evidence"]),
            "photographs": [
                {"run_id": safe(p["run_id"], "run_id"), "photo_id": marked(p["photo_id"], ID_CHARS)}
                for p in x["photographs"]
            ],
            "more": x["more"],
            "plan": [safe(a, "id") for a in x["plan"]],
            "rests_on_guess": [safe(g, "id") for g in x["rests_on_guess"]],
            "share": safe(x["share"]),
            "root": bool(x.get("root")),
            "explains": [safe(i, "id") for i in x.get("explains", [])],
            "likely_consequence_of": [safe(i, "id") for i in x.get("likely_consequence_of", [])],
        } | ({"where": safe(x["where"])} if "where" in x else {})

    said = {}
    if "explains_note" in document:
        said["explains_note"] = _own(document["explains_note"])
    if line := document.get("light_line"):
        said["light_line"] = {
            "text": _own(line["text"]),
            "estimate": True,
            "basis": _own(line["basis"]),
        }
    return said | {
        "coach_version": document["coach_version"],
        "made_at": safe(document.get("made_at"), "made_at"),
        "plan": [action(a) for a in document["plan"]],
        "findings": [found(x) for x in document["findings"]],
        "not_assessed": [
            {"what": _own(n["what"]), "why": _own(n["why"])} for n in document["not_assessed"]
        ],
        "state": safe(document["state"]),
        "thresholds": safe(document["thresholds"]),
    }


# Actions that ask for photographs. What to photograph is said by "Before the next pass" alone
# (recon.next_pass), so a finding explains and never asks.
ASKING = frozenset(a for a, said in ACTIONS.items() if said["kind"] == "capture") | {
    "print-markers"
}
# Findings the block has a task of its own for, whatever their action is.
IN_THE_BLOCK = ("photographs-left-out",)
# Evidence that says how to photograph, or how many.
_TOLD = ("photographs to add, at least", "the product's advice")


def explanation(finding: dict) -> dict:
    return finding | {"evidence": [e for e in finding["evidence"] if e["what"] not in _TOLD]}


def explaining(document: dict) -> dict:
    """The coach's analysis with nothing in it that is a second list of what to photograph."""
    asked = ASKING | {
        "from-scratch"
        for f in document["findings"]
        if f["id"] in IN_THE_BLOCK and "from-scratch" in f["plan"]
    }
    return document | {
        "plan": [a for a in document["plan"] if a["id"] not in asked],
        "findings": [explanation(f) for f in document["findings"]],
    }


def block_view(block: dict) -> dict:
    """The block "Before the next pass" in the Studio's own words and order; a file's name
    marked."""

    def thing(said: dict) -> dict:
        picture = said.get("picture")
        return {
            "number": said["number"],
            "state": said["state"],
            "places": len(said.get("places") or []),
            "photograph": {
                "run_id": safe(picture["run_id"], "run_id"),
                "photo_id": marked(picture["photo_id"], ID_CHARS),
            }
            if picture
            else None,
        } | {k: _own(said[k]) for k in ("do", "why", "where")}

    return {
        "state_of_analysis": "computing" if "more" in block else "ready",
        "things": [thing(t) for t in block["things"]],
        "fixed": [
            {"number": f["number"]} | {k: _own(f[k]) for k in ("do", "why")} for f in block["fixed"]
        ],
        "cannot_tell": [_own(s) for s in block["cannot_tell"]],
    } | {k: _own(block[k]) for k in ("title", "change", "added", "headline", "note")}


class CoachError(Exception):
    """An analysis that failed. It was logged when it did, and is not tried again for the same
    pass and photographs for `COACH_AGAIN_S`: a full disk or a moved folder passes."""


COACH_AGAIN_S = 3600.0


# The thread that runs analyses carries its Coaching's stop: `Coaching._analyse` has no more
# than the pass and its photographs.
_worker = threading.local()


class Coaching:
    """Analyses being computed: one at a time, off the request, each in a process of its own, so
    that what it holds in memory ends with it."""

    def __init__(self, quiet: Quiet | None = None) -> None:
        self._quiet = quiet
        self._stop = threading.Event()
        self._pool = ThreadPoolExecutor(
            max_workers=1,
            thread_name_prefix="coach",
            initializer=lambda: setattr(_worker, "stop", self._stop),
        )
        self._lock = threading.Lock()
        self._running: dict[str, Future] = {}
        self._failed: dict[str, tuple[str, float]] = {}  # why, and when
        # Computed while its catalog could not be written.
        self._held: dict[str, dict] = {}
        self._moves = 0

    def of(
        self,
        folder: Path,
        runs_of: Callable[[], object],
        photos: list[str],
        wait: float | None = None,
        catalog: Path | None = None,
    ) -> dict | None:
        """The analysis of the reconstruction in `folder`, or None while it is being computed,
        after `wait` seconds (COACH_WAIT_S when not given). `catalog` is the folder a move of
        which holds back writing.

        The kept copy is named by the coach's version and by what was read: the reconstruction,
        its datasheet and the project's `photos`. A copy of anything else is left where it is."""
        try:
            sheet = hashlib.sha256((folder / "datasheet.json").read_bytes()).hexdigest()
        except OSError:
            sheet = ""
        read = json.dumps([folder.name, sheet, sorted(photos)]).encode()
        kept = folder / f"coach-{COACH_VERSION}-{hashlib.sha256(read).hexdigest()[:16]}.json"
        key = str(kept)
        with self._lock:
            with contextlib.suppress(OSError, ValueError):
                found = json.loads(kept.read_bytes())
                if isinstance(found, dict) and found.get("coach_version") == COACH_VERSION:
                    return found
            if key in self._failed:
                why, at = self._failed[key]
                if time.monotonic() - at < COACH_AGAIN_S:
                    raise CoachError(why)
                del self._failed[key]
            if (held := self._held.get(key)) is not None:
                if self._write(folder, kept, held, catalog):
                    del self._held[key]
                return held
            job = self._running.get(key)
            fresh = job is None
            if fresh:
                job = self._running[key] = self._pool.submit(self._job, folder, key, runs_of())
            moves = self._moves
        settle = functools.partial(self._settle, folder, kept, catalog, moves)
        if fresh:  # written when it is done, whether or not anybody asks again
            job.add_done_callback(settle)
        try:
            found = job.result(timeout=COACH_WAIT_S if wait is None else wait)
        except (StillRunning, CancelledError):
            return None
        settle(job)
        return found

    def busy(self) -> bool:
        with self._lock:
            return bool(self._running)

    def moved(self) -> None:
        """Files of a catalog are about to be moved: what is being computed now is not written,
        as its folder may be an old copy by the time it is done."""
        with self._lock:
            self._moves += 1

    def close(self) -> None:
        """Ends the analysis that runs and forgets those that wait."""
        self._stop.set()
        with self._lock:
            jobs = list(self._running.values())
        for job in jobs:
            job.cancel()
        finished_within(jobs, timeout=CLOSE_S)
        with self._lock:
            self._running.clear()
        self._stop.clear()

    def _job(self, folder: Path, key: str, runs: object) -> dict | None:
        try:
            return self._analyse(folder, runs)
        except external.StoppedError:
            return None
        except Exception as exc:  # whatever a damaged file raises, and a child that was killed
            log.warning("the coach failed on %s", folder.name, exc_info=True)
            with self._lock:
                _bounded(self._failed, key, (str(exc), time.monotonic()))
                self._running.pop(key, None)
            raise CoachError(str(exc)) from exc

    def _settle(
        self, folder: Path, kept: Path, catalog: Path | None, moves: int, job: Future
    ) -> None:
        """Keeps what `job` found, once: the thread that computed it or a request that was
        waiting for it, whichever is first."""
        if job.cancelled() or job.exception() is not None:
            return
        key, found = str(kept), job.result()
        with self._lock:
            if self._running.get(key) is not job:
                return
            if found is not None and moves == self._moves:
                if not self._write(folder, kept, found, catalog):
                    _bounded(self._held, key, found)
            del self._running[key]

    def _write(self, folder: Path, kept: Path, found: dict, catalog: Path | None) -> bool:
        """False: not written, and worth writing later."""
        quiet = self._quiet if catalog is not None else None
        if quiet is not None and quiet.enter(catalog, "coach"):
            return False
        try:
            if folder.is_dir():
                atomic_write(kept, json.dumps(found, allow_nan=False).encode())
            return True
        except OSError:
            log.warning("the coach's analysis of %s was not kept", folder.name, exc_info=True)
            return False
        finally:
            if quiet is not None:
                quiet.leave(catalog, "coach")

    @staticmethod
    def _analyse(folder: Path, runs: object) -> dict:
        total = total_memory_gb()
        work = phone_copies.work_folder()
        try:
            made = child.run(
                "coach",
                {"reconstruction": folder, "records": runs.folder, "originals": runs.originals},
                {},
                work,
                memory_gb=total * COACH_MEMORY_SHARE if total else None,
                time_s=COACH_TIME_S,
                stop=getattr(_worker, "stop", None),
                entry="recon.coach.job:make",
            )
            return json.loads(made["out"].read_bytes())
        finally:
            shutil.rmtree(work, ignore_errors=True)


def _bounded(kept: dict, key: str, value: object) -> None:
    kept[key] = value
    while len(kept) > MOST_REMEMBERED:
        del kept[next(iter(kept))]


def runs_of(project: Project) -> object:
    from recon.coach.facts import ProjectRuns

    return ProjectRuns(project.runs_dir, project.layout.root("originals") / "runs")


def photo_ids(project: Project) -> list[str]:
    return [f"{p['run']}/{p['id']}" for p in project.photos()]


def _page(total: int, cursor: int, got: int) -> dict:
    after = cursor + got
    return {"total": total, "cursor": cursor, "next_cursor": after if after < total else None}


# The Studio shows a "±" of two standard deviations (recon.project.scale.SHOWN_SIGMAS).
_UNCERTAINTY_IS = (
    "one standard deviation, as a fraction of a length; a ± that the Studio shows is twice it;"
    " null: not known"
)


def _scale(found: dict | None) -> dict:
    """What a length of this answer is worth. `found` is `Scales.effective`."""
    found = found or {}
    factor = found.get("factor")
    by_gps = found.get("gps") and found.get("state") == "metric-from-priors"
    if factor is None:
        lengths = "arbitrary model units, not metres: the size is unknown"
    elif factor == 1:
        lengths = "metres"
    else:
        lengths = "model units, not metres: multiply by metres_per_model_unit"
    return {
        "state": found.get("state") or "arbitrary",
        "metres_per_model_unit": factor,
        # GPS's figure is how far positions and model disagree, not the error of the size.
        "uncertainty_rel": None if by_gps else found.get("uncertainty"),
        "uncertainty_rel_is": _UNCERTAINTY_IS,
        "lengths": lengths,
    }


class NewLogin(BaseModel):
    name: str = Field(max_length=1000)
    scope: Literal["read", "act"]


_NOT_TASKS = (
    "These are the live preview's places, not the finished full pass's. What to photograph is"
    " capture_advice's Before the next pass."
)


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
    coaching: Coaching,
    next_block: Callable[[str, Project], dict],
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
        if workflow := found["workflow"]:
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

    def condition_of(job: dict, stage: dict) -> str | None:
        """What a stage says of the computer it needs: the server's fixed words and no others.
        A job that is no longer followed keeps its last stages, so only a live one says it."""
        said = stage.get("condition")
        live = job["state"] in ("queued", "running")
        return said if live and said in limits.CONDITIONS else None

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
            "condition": next(filter(None, (condition_of(job, s) for s in stages)), None),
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
                    | ({"condition": said} if (said := condition_of(found, s)) else {})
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
        judged_on = project.latest_reconstruction("full", "done") if kind == "full" else None
        shown = check_points.in_sheet(project, judged_on, shown)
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
        # Once a finished pass stands, "Before the next pass" says what to do, and these do not.
        seen = full_pass_of(project, None) is not None
        if seen:
            rows = [row | {"instruction": None} for row in rows]
        frame = doc.get("frame") or {}
        rec = (doc.get("reconstruction") or {}).get("id")
        return (
            {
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
            }
            | _page(len(listed), cursor, len(rows))
            | ({"not_tasks": _NOT_TASKS} if seen else {})
        )

    @api.get("/agent-view/projects/{project_id}/advice", dependencies=reader)
    def advice(request: Request, project_id: str) -> dict:
        project = opened(request, project_id)
        block = next_block(project_id, project)
        if block["state"] == "none":
            return {"about": about(project, None), "advice": safe(runtime(project).advice(None))}
        return {
            "about": about(project, "full", block["reconstruction"]),
            "before_the_next_pass": block_view(block),
        }

    def full_pass_of(project: Project, rec: str | None) -> Path | None:
        """The folder of a finished full pass of this project: the latest, or the one named."""
        if rec is None:
            return project.latest_reconstruction("full", status="done")
        with project.db() as conn:
            row = conn.execute(
                "select folder from reconstructions where id = ? and kind = 'full'"
                " and status = 'done'",
                (rec,),
            ).fetchone()
        if row is None:
            return None
        root = project.layout.root(layout.kind_of(row["folder"]))
        try:
            return resolve_within(root, row["folder"])
        except UnsafeNameError:
            return None

    @api.get("/agent-view/projects/{project_id}/coach", dependencies=reader)
    def coach(
        request: Request,
        project_id: str,
        reconstruction: str | None = Query(None, max_length=128),
    ) -> dict:
        project = opened(request, project_id)
        folder = full_pass_of(project, reconstruction)
        if folder is None or not (folder / "datasheet.json").is_file():
            raise HTTPException(404, "no finished full pass to analyse")
        try:
            project.layout.require("results")
            project.layout.require("originals")
        except LocationError as exc:
            raise HTTPException(503, "the project's files are not there") from exc

        head = {"about": about(project, "full", folder.name)}
        try:
            found = coaching.of(
                folder, lambda: runs_of(project), photo_ids(project), catalog=project.path.parent
            )
        except CoachError as exc:
            raise HTTPException(500, "the analysis of this pass failed") from exc
        except Exception as exc:  # whatever a damaged file raises: the answer names no path
            log.warning("the coach failed on %s", folder.name, exc_info=True)
            raise HTTPException(500, "the analysis of this pass failed") from exc
        if found is None:
            return head | {"state_of_analysis": "computing", "retry_after_s": COACH_RETRY_S}
        return head | {"state_of_analysis": "ready", **coach_view(explaining(found))}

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
        resting = {"resting": marked(node["resting"])} if node.get("resting") else {}
        return resting | {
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
