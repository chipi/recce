"""A running full pass as the Studio steers it: its thread's stop flag, and cancelling."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable

import httpx

from recon.project import Project
from recon.service.fullpass import (
    ClientFactory,
    JobCancelledError,
    ServerError,
    cancel_server_job,
)
from recon.service.notices import Notices
from recon.service.runtime import ProjectRuntime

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
    """Cancel an unfinished job; returns the state it is in. Raises ServerError when the server
    keeps running it."""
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
        if state != "cancelled":
            # It finished first: the job's thread brings the result home.
            if control is not None:
                control.asked.clear()
            return state
    if control is not None:
        control.asked.set()
    mark_cancelled(project, rt, job_id, REQUESTED)
    return "cancelled"
