"""A running full pass as the Studio steers it: its thread's stop flag, and cancelling."""

from __future__ import annotations

import json
import logging
import threading
from collections.abc import Callable
from contextlib import nullcontext
from pathlib import Path

import httpx

from recon import limits
from recon.project import Project
from recon.project.store import atomic_write
from recon.service.fullpass import (
    ClientFactory,
    JobCancelledError,
    LapsedError,
    ServerError,
    cancel_server_job,
)
from recon.service.notices import Notices
from recon.service.runtime import ProjectRuntime
from recon.service.servers_api import SHORT

log = logging.getLogger("recon.service")

REQUESTED = "Cancelled on request"


class JobControl:
    """One job's thread: the flag that stops it and the server it talks to."""

    def __init__(
        self,
        project: Project,
        rt: ProjectRuntime,
        job_id: str,
        server: str,
        token: str,
        linked: Callable[[], bool],
    ) -> None:
        self.project, self.rt, self.job_id = project, rt, job_id
        self.server, self.token, self.linked = server, token, linked
        self.asked = threading.Event()
        # Held while a cancel is put to the server and while the thread records a failure, so
        # that neither overtakes the other.
        self.lock = threading.Lock()

    def check(self) -> None:
        if self.asked.is_set():
            raise JobCancelledError(REQUESTED)
        if not self.linked():
            raise ServerError(
                f"{self.server} is no longer linked to this Studio: the job is not followed"
            )

    def posted(self, client, server_job: str, notices: Notices) -> None:
        """The server has the job now. A cancel asked for while it was being posted goes there."""
        self.project.set_server_job(self.job_id, server_job)
        if not self.asked.is_set():
            return
        try:
            cancel_server_job(client, server_job, retry=True)
        except ServerError as exc:
            log.warning("cancelled %s still runs on the server: %s", self.job_id, exc)
            notices.add(
                "job_failed",
                "error",
                f"{self.project.name}: the cancel did not reach the server",
                str(exc)[:300],
                f"/projects/{self.project.id}/jobs",
            )
        raise JobCancelledError(REQUESTED)

    def swallows(self, exc: Exception) -> bool:
        """Whether what ended the thread is a cancel rather than a failure."""
        if self.asked.is_set():
            return True  # whoever asked has marked the job
        if isinstance(exc, JobCancelledError):
            mark_cancelled(self.project, self.rt, self.job_id, str(exc))
            return True
        return False


# A job that lapsed leases alone failed is noted in the project: {"at": when the Studio saw it,
# "hours": how long its server takes a late result, "cancel": true once it is not to be followed
# and the server has yet to be told}.


def _late_hours(said: object) -> int:
    """A server's late-result window; the default for one that says none or nonsense."""
    low, high = limits.RESULT_KEPT_H_RANGE
    known = isinstance(said, int) and low <= said <= high
    return said if known else limits.RESULT_KEPT_H


def _lapse_file(project: Project, job_id: str) -> Path:
    return project.recce_dir / "jobs" / f"{job_id}.lapsed"


def lapse_note(project: Project, job_id: str) -> dict | None:
    try:
        note = json.loads(_lapse_file(project, job_id).read_bytes())
        return {
            "at": float(note["at"]),
            "cancel": bool(note.get("cancel")),
            "hours": _late_hours(note.get("hours")),
        }
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def _write_note(project: Project, job_id: str, note: dict) -> None:
    path = _lapse_file(project, job_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(path, json.dumps(note).encode())


def after_failure(project: Project, job_id: str, exc: Exception, client, now: float) -> None:
    """What a failed job leaves: one that lapses alone failed has nothing to stop on the server
    and is noted, since a node that comes back may yet finish it; any other is stopped there."""
    if isinstance(exc, LapsedError):
        _write_note(project, job_id, {"at": now, "hours": _late_hours(exc.hours)})
    else:
        give_up(project, job_id, client)


def forget_lapse(project: Project, job_id: str) -> None:
    _lapse_file(project, job_id).unlink(missing_ok=True)


def call_off(project: Project, job_id: str, link: dict | None, factory: ClientFactory) -> None:
    """A lapsed job that is not to be followed: its server is told to cancel it. A server that
    does not answer is told on a later look, and the job is not followed meanwhile."""
    note = lapse_note(project, job_id)
    server_job = project.server_job(job_id)
    if note is None:
        return
    if server_job is None:
        forget_lapse(project, job_id)
        return
    _write_note(project, job_id, note | {"cancel": True})
    if link is None:
        return
    try:
        _cancel_on_server(server_job, link["server"], link["token"], factory)
    except (ServerError, httpx.HTTPError, OSError, ValueError) as exc:
        log.warning("%s is still to be cancelled on its server: %s", job_id, exc)
        return
    forget_lapse(project, job_id)


def cancel_lapsed(server_job: str | None, link: dict | None, factory: ClientFactory) -> None:
    """One try, for a job nothing will look at again."""
    if server_job is None or link is None:
        return
    try:
        _cancel_on_server(server_job, link["server"], link["token"], factory)
    except (ServerError, httpx.HTTPError, OSError, ValueError) as exc:
        log.warning("a lapsed job of a deleted project is not cancelled: %s", exc)


def noted_folders(root: Path) -> list[Path]:
    """The project folders under `root` that hold a lapse note, found from the file names alone:
    a project without one is not opened, nor is its database."""
    try:
        folders = sorted(root.iterdir())
    except OSError:  # a catalog whose disk is away
        return []
    return [
        folder
        for folder in folders
        if not folder.name.startswith(".") and any((folder / "recce" / "jobs").glob("*.lapsed"))
    ]


def late_jobs(project: Project, now: float) -> tuple[list[dict], dict | None]:
    """(the lapsed jobs whose server is to be told to cancel them, the one that may still be
    followed). Only the latest pass is followed; a note past the time a node keeps a result is
    dropped, as the server takes nothing by then."""
    called_off, follow, latest = [], None, True
    for job in project.jobs():  # newest first
        if job["kind"] != "full_pass":
            continue
        newest, latest = latest, False
        note = lapse_note(project, job["job_id"])
        if note is None:
            continue
        server_job = project.server_job(job["job_id"])
        # One that runs or is done again is followed already.
        late = now - note["at"] > note["hours"] * 3600
        stale = late or job["state"] not in ("failed", "cancelled")
        if stale or not server_job:
            forget_lapse(project, job["job_id"])
            continue
        found = job | {"server_job": server_job}
        if note["cancel"] or not newest or job["state"] == "cancelled":
            called_off.append(found)
        else:
            follow = found
    return called_off, follow


def server_state(server_job: str, link: dict, client_factory: ClientFactory) -> str | None:
    """The job's state on its server; None when that cannot be asked."""
    try:
        with client_factory(link["server"], link["token"]) as client:
            resp = client.get(f"jobs/{server_job}", timeout=SHORT)
        return str(resp.json()["state"]) if resp.status_code == 200 else None
    except (httpx.HTTPError, OSError, ValueError, KeyError, TypeError):
        return None


def give_up(project: Project, job_id: str, client) -> None:
    """A job the Studio will not follow again is stopped on the server, where it would run on
    unseen; a finished one is unaffected."""
    server_job = project.server_job(job_id)
    if server_job is None or client is None:
        return
    try:
        cancel_server_job(client, server_job)
    except (ServerError, httpx.HTTPError) as exc:
        log.warning("%s still runs on the server: %s", job_id, exc)


def mark_cancelled(project: Project, rt: ProjectRuntime, job_id: str, reason: str) -> None:
    job = project.job(job_id)
    stages = [
        s if s["state"] in ("done", "failed") else {**s, "state": "cancelled"}
        for s in job["stages"]
    ]
    progress = job["progress"]
    project.update_job(job_id, "cancelled", progress, error=reason, stages=stages)
    rt.publish(
        "job_status",
        {"job_id": job_id, "state": "cancelled", "progress": progress, "stages": stages},
    )
    project.log(f"full pass {job_id} cancelled")


def _cancel_on_server(
    server_job: str, server: str, token: str, client_factory: ClientFactory
) -> str:
    client = client_factory(server, token)
    try:
        return cancel_server_job(client, server_job)
    finally:
        client.close()


def cancel(
    project: Project,
    rt: ProjectRuntime,
    job: dict,
    control: JobControl | None,
    saved: dict | None,
    client_factory: ClientFactory,
) -> str:
    """Cancel an unfinished job, or a lapsed one a node may still finish; returns the state it is
    in. Raises ServerError when the server keeps running it."""
    job_id = job["job_id"]
    with control.lock if control is not None else nullcontext():
        job = project.job(job_id)  # the thread may have settled it meanwhile
        if job["state"] == "failed" and lapse_note(project, job_id) is not None:
            call_off(project, job_id, saved, client_factory)
            mark_cancelled(project, rt, job_id, REQUESTED)
            return "cancelled"
        if job["state"] not in ("queued", "running"):
            return job["state"]
        return _cancel_unfinished(project, rt, job, control, saved, client_factory)


def _cancel_unfinished(
    project: Project,
    rt: ProjectRuntime,
    job: dict,
    control: JobControl | None,
    saved: dict | None,
    client_factory: ClientFactory,
) -> str:
    job_id = job["job_id"]
    link = (saved["server"], saved["token"]) if saved else None
    server_job = project.server_job(job_id)
    if server_job is None and control is not None:
        control.asked.set()
        server_job = project.server_job(job_id)  # the thread may have posted it meanwhile
    if server_job is not None:
        if link is None:
            raise ServerError(f"link the server {job['server']} again to cancel this job")
        try:
            state = _cancel_on_server(server_job, *link, client_factory)
        except ServerError:
            if control is not None:
                control.asked.clear()
            raise
        # One that failed meanwhile has nothing to bring home: the person's cancel stands.
        if state == "done":
            # It finished first: the job's thread brings the result home.
            if control is not None:
                control.asked.clear()
            return state
    if control is not None:
        control.asked.set()
    mark_cancelled(project, rt, job_id, REQUESTED)
    forget_lapse(project, job_id)
    return "cancelled"
