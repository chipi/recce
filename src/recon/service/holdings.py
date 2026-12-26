"""What a linked server holds, as this Studio shows it, and removing it from there.

The server knows jobs; the Studio knows which project each was made for, and says so: "here",
"gone" (no catalog of this Studio has the project), or "unknown" while a catalog or a project
cannot be read. Removal is the server's (recon.server.holdings); afterwards the Studio's record of
a project says what is no longer on the server. The project, its jobs and what came home of them
stay in the catalog.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import NamedTuple

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, StrictBool

from recon.project.store import DamagedProjectError, Project, ProjectStore
from recon.service import jobs as jobs_mod
from recon.service import servers
from recon.service.home import Catalogs
from recon.service.servers_api import Links

OLD_SERVER = "this server's build cannot list what it holds: update it"


class RemoveBody(BaseModel):
    member_id: str | None = Field(default=None, max_length=64)
    jobs: list[str] = Field(default_factory=list, max_length=10_000)
    shares: list[str] = Field(default_factory=list, max_length=10_000)
    older_than_days: float | None = Field(default=None, ge=0, le=100_000)
    uploads: StrictBool = False
    everything: StrictBool = False
    confirm: str = Field(default="", max_length=200)
    dry_run: StrictBool = False


class ProjectRemoveBody(BaseModel):
    shares: StrictBool = False
    dry_run: StrictBool = False


class Known(NamedTuple):
    """This Studio's projects: by id, and by the server's job id the Studio job made for it."""

    projects: dict[str, Project]
    jobs: dict[str, tuple[Project, str]]
    shares: dict[str, Project]
    complete: bool  # False: a catalog or a project could not be read


def known(catalogs: Catalogs) -> Known:
    projects, jobs, shares, complete = {}, {}, {}, True
    for catalog in catalogs.all():
        try:
            if not catalog.path.is_dir():
                complete = False
                continue
            found, damaged = ProjectStore(catalog.path, create=False).survey()
        except (OSError, ValueError):
            complete = False
            continue
        complete = complete and not damaged
        for project in found:
            try:
                for job in project.jobs():
                    if remote := project.server_job(job["job_id"]):
                        jobs[remote] = (project, job["job_id"])
                shares |= {s["share_id"]: project for s in project.shares()}
                projects[project.id] = project
            except (OSError, DamagedProjectError):
                complete = False
    return Known(projects, jobs, shares, complete)


def of_job(mine: Known, job: dict) -> dict:
    """Whose project a server's job is, in this Studio's words."""
    label = job.get("project") or {}
    found = mine.jobs.get(job["job_id"])
    project = found[0] if found else mine.projects.get(label.get("id"))
    if project is not None:
        return {"state": "here", "id": project.id, "name": project.name}
    return {
        "state": "gone" if mine.complete else "unknown",
        "id": label.get("id"),
        "name": label.get("name"),
    }


def add_routes(  # noqa: C901 -- one closure holds the route table
    api: APIRouter, links: Links, catalogs: Catalogs, project_of: Callable, owner: list
) -> None:
    def held(entry: dict, member_id: str | None = None) -> dict:
        params = {"member_id": member_id} if member_id else {}
        try:
            return links.relay(entry, "GET", "holdings", params=params)
        except HTTPException as exc:
            if exc.status_code == 404 and not member_id:
                raise HTTPException(409, OLD_SERVER) from exc
            raise

    def shown(mine: Known, said: dict, own: bool) -> dict:
        for job in said.get("jobs", []):
            if own:
                job["project"] = of_job(mine, job)
        for share in said.get("shares", []):
            if project := mine.shares.get(share.get("share_id")):
                share["project"] = {"id": project.id, "name": project.name}
        return said

    def remove(entry: dict, sent: dict, member_id: str | None) -> dict:
        """The server removes; then the Studio's own projects stop saying the server has them."""
        if sent["dry_run"]:
            return links.relay(entry, "POST", "holdings/delete", json=sent)
        before = held(entry, member_id)
        answer = links.relay(entry, "POST", "holdings/delete", json=sent)
        if member_id and member_id != before.get("member_id"):
            return answer
        after = held(entry, member_id)
        mine = known(catalogs)
        left = {j["job_id"] for j in after["jobs"]}
        for job in before["jobs"]:
            if job["job_id"] in left or job["job_id"] not in mine.jobs:
                continue
            project, job_id = mine.jobs[job["job_id"]]
            project.set_server_job(job_id, None)
            jobs_mod.forget_lapse(project, job_id)
            project.log(f"deleted job {job_id} from the server")
        still = {s.get("share_id") for s in after["shares"]}
        for share in before["shares"]:
            share_id = share.get("share_id")
            if share_id and share_id not in still and share_id in mine.shares:
                mine.shares[share_id].revoke_share(share_id)
                mine.shares[share_id].log(f"removed share {share_id}")
        return answer

    @api.get("/servers/{server_id}/holdings", dependencies=owner)
    def holdings(server_id: str, member_id: str | None = None) -> dict:
        said = held(links.entry(server_id), member_id)
        own = not member_id or all("project" in j for j in said.get("jobs", []))
        return shown(known(catalogs), said, own)

    @api.post("/servers/{server_id}/holdings/delete", dependencies=owner)
    def remove_holdings(server_id: str, body: RemoveBody) -> dict:
        entry = links.entry(server_id)
        if body.everything and not body.dry_run:
            if body.confirm != entry["label"]:
                raise HTTPException(409, "type the server's name to confirm")
            body.confirm = "everything"
        return remove(entry, body.model_dump(exclude_none=True), body.member_id)

    def of_project(project: Project) -> list[tuple[dict, list[str], list[str]]]:
        """By linked server: the server's job ids and the share ids of this project there."""
        found = []
        remote = {
            job["job_id"]: (project.server_job(job["job_id"]), job["server"])
            for job in project.jobs()
        }
        live = [s for s in project.shares() if not s["revoked_at"]]
        for entry in servers.entries(catalogs.home):
            here = servers.find(catalogs.home, entry["server"])
            jobs = [r for r, at in remote.values() if r and here and at == entry["server"]]
            shares = [s["share_id"] for s in live if s["server"] == entry["server"]]
            if jobs or shares:
                found.append((entry, jobs, shares))
        return found

    def on_server(entry: dict, jobs: list[str], shares: list[str]) -> tuple[list[str], list[str]]:
        said = held(entry)
        have = {j["job_id"] for j in said["jobs"]}
        linked = {s.get("share_id") for s in said["shares"]}
        return [j for j in jobs if j in have], [s for s in shares if s in linked]

    @api.get("/projects/{project_id}/holdings", dependencies=owner)
    def project_holdings(project_id: str) -> dict:
        out = []
        for entry, jobs, shares in of_project(project_of(project_id)):
            row = {"server_id": entry["id"], "label": entry["label"], "error": None}
            try:
                jobs, shares = on_server(entry, jobs, shares)
                if not jobs and not shares:
                    continue
                sent = {"jobs": jobs, "dry_run": True}
                would = links.relay(entry, "POST", "holdings/delete", json=sent)
                row |= {"jobs": len(jobs), "shares": len(shares), "bytes": would["freed_bytes"]}
            except HTTPException as exc:
                row["error"] = str(exc.detail)
            out.append(row)
        return {"servers": out}

    @api.post("/projects/{project_id}/holdings/delete", dependencies=owner)
    def remove_project_holdings(project_id: str, body: ProjectRemoveBody) -> dict:
        total = {"jobs": 0, "shares": 0, "freed_bytes": 0, "cancelled": 0}
        for entry, jobs, shares in of_project(project_of(project_id)):
            jobs, shares = on_server(entry, jobs, shares)
            sent = {"jobs": jobs, "shares": shares if body.shares else [], "dry_run": body.dry_run}
            if not sent["jobs"] and not sent["shares"]:
                continue
            answer = remove(entry, sent, None)
            total = {k: total[k] + answer.get(k, 0) for k in total}
        return total
