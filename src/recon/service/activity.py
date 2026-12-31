"""What this Studio is working at on this computer, in every catalog: what a quit would cut."""

from __future__ import annotations

import logging
import re
import sqlite3
import threading
import time
from collections.abc import Callable
from itertools import count
from pathlib import Path

from fastapi import APIRouter

from recon import local
from recon.project import Project, ProjectStore

log = logging.getLogger("recon.service")

# How long a sender may be quiet between two files of an upload and still be sending it.
ARRIVING_S = 120.0
# And between two photographs of a capture that is still going on.
CAPTURE_S = 60.0

_PROJECT = r"/api/v1/projects/(?P<project>[^/]+)"
# The requests that are work for as long as they are answered: no thread or record shows them.
_REQUESTS = [
    (kind, method, re.compile(pattern))
    for kind, method, pattern in (
        ("upload_arriving", "POST", _PROJECT + r"/uploads/(?P<upload>[^/]+)/(files|videos)"),
        ("upload_arriving", "POST", _PROJECT + r"/runs/(?P<run>[^/]+)/photos"),
        ("export", "GET", _PROJECT + r"/(export|model-export)(/[^/]+)?"),
        ("share", "POST", _PROJECT + r"/shares"),
        ("archive_import", "POST", r"/api/v1/projects/import-archive"),
        ("take_in", "POST", r"/api/v1/moves/[^/]+/old-copies/take-in"),
    )
]
_PARTS = {"originals": "originals", "results": "results", "caches": "caches",
          "catalog": "the catalog folder"}  # fmt: skip


class Traffic:
    """The requests of those kinds that are being answered now."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._inside: dict[int, tuple[str, dict]] = {}
        self._ids = count()
        # (project, run) -> when the last photograph of it was answered.
        self._photographs: dict[tuple[str, str], float] = {}

    def captured(self, within: float) -> list[tuple[str, str]]:
        """The runs that had a photograph in the last `within` seconds."""
        since = time.monotonic() - within
        with self._lock:
            return [run for run, at in self._photographs.items() if at > since]

    def inside(self) -> list[tuple[str, dict]]:
        with self._lock:
            return list(self._inside.values())


class Watched:
    """A plain ASGI layer: it counts while the body arrives, which a route cannot see."""

    def __init__(self, app, traffic: Traffic) -> None:
        self.app, self.traffic = app, traffic

    async def __call__(self, scope, receive, send) -> None:
        found = self._match(scope) if scope["type"] == "http" else None
        if found is None:
            return await self.app(scope, receive, send)
        t = self.traffic
        with t._lock:
            key = next(t._ids)
            t._inside[key] = found
        try:
            await self.app(scope, receive, send)
        finally:
            with t._lock:
                t._inside.pop(key, None)
                if run := found[1].get("run"):
                    t._photographs[found[1]["project"], run] = time.monotonic()

    @staticmethod
    def _match(scope) -> tuple[str, dict] | None:
        path = scope["path"].removeprefix(scope.get("root_path", ""))
        for kind, method, pattern in _REQUESTS:
            if scope["method"] == method and (found := pattern.fullmatch(path)):
                return kind, found.groupdict()
        return None


def add_routes(  # noqa: C901 - one closure over what the Studio keeps of its work
    router: APIRouter,
    owner: list,
    *,
    traffic: Traffic,
    catalogs,
    moves,
    runtimes: dict,
    runtimes_lock: threading.Lock,
    imports: list,
    uploads: dict,
    uploads_lock: threading.Lock,
    archiving: list,
    backing_up,
    verifying: set,
    passes: dict,
    open_root: Callable[[], Path],
    downloading: Callable[[], list[str]] = list,
) -> None:
    def catalog_of(folder: Path):
        for catalog in catalogs.all():
            if catalog.path in (folder, folder.parent, folder.parent.parent):
                return catalog
        return None

    def at(folder: Path) -> Project | None:
        try:
            return Project(folder)
        except Exception:  # gone or damaged: the work is still said
            log.debug("%s cannot be read", folder, exc_info=True)
            return None

    def named(project: Project | None) -> str:
        try:
            return project.name if project else "a project"
        except (OSError, ValueError, KeyError, sqlite3.Error):
            return "a project"

    def by_id(project_id: str) -> Project | None:
        with runtimes_lock:
            for rt in runtimes.values():
                if rt.project.id == project_id:
                    return rt.project
        for root in [open_root(), *(c.path for c in catalogs.all())]:
            try:
                return ProjectStore(root, create=False).get(project_id)
            except Exception:  # not in this one, or it cannot be read
                log.debug("no %s under %s", project_id, root, exc_info=True)
        return None

    def sent_by_upload(project: Project | None) -> bool:
        if project is None:
            return False
        try:
            return any(
                project.run(r)["header"].get("source") == "upload" for r in project.open_runs()
            )
        except (OSError, ValueError, KeyError, sqlite3.Error):
            return False

    def of_server_job(server_job: str) -> tuple[Project, str] | None:
        for catalog in catalogs.all():
            try:
                for project in ProjectStore(catalog.path, create=False).list():
                    for job in project.jobs():
                        if project.server_job(job["job_id"]) == server_job:
                            return project, job["job_id"]
            except Exception:  # its disk is away, or it cannot be read
                log.debug("%s cannot be looked through", catalog.path, exc_info=True)
        return None

    def found() -> list[dict]:  # noqa: C901 - one branch for each kind of work
        items: dict[tuple, dict] = {}

        def add(kind: str, text: str, project: Project | None = None, catalog=None) -> None:
            if project is not None and catalog is None:
                catalog = catalog_of(project.path)
            where = catalog.name if catalog else "a catalog"
            label = text.format(project=named(project), catalog=where)
            items[kind, project and project.id, catalog and catalog.id, label] = {
                "kind": kind,
                "label": label,
                "project": {"id": project.id, "name": named(project)} if project else None,
                "catalog": {"id": catalog.id, "name": catalog.name} if catalog else None,
            }

        requests = traffic.inside()
        with uploads_lock:
            since = time.monotonic() - ARRIVING_S
            finishing = {u["path"] for u in uploads.values() if u["finishing"].locked()}
            arriving = [
                u["path"]
                for u in uploads.values()
                if not u["finishing"].locked() and not u["closed"] and u["touched"] > since
            ]

        # Imports: the lock while a thread stores, and the thread until its runs are ended.
        with runtimes_lock:
            loaded = list(runtimes.values())
        working = {rt.project.path: rt.project for rt in loaded if rt.import_lock.locked()}
        for thread in list(imports):
            if thread.is_alive():
                working.setdefault(thread.project.path, thread.project)
        for path in finishing - set(working):
            working[path] = at(path)
        for path, project in working.items():
            if path in finishing or sent_by_upload(project):
                add("upload_intake", "Taking in an upload into {project}", project)
            else:
                add("import", "An import into {project}", project)

        arriving_text = "Files are arriving for {project}"
        for path in arriving:
            add("upload_arriving", arriving_text, at(path))
        for kind, params in requests:
            project = by_id(params["project"]) if params.get("project") else None
            if kind == "upload_arriving":
                add(kind, arriving_text, project)
            elif kind == "export":
                add(kind, "An export of {project} is being written", project)
            elif kind == "share":
                add(kind, "A share of {project} is being published", project)

        # A phone between two photographs has no request here: an open run that had one lately.
        for project_id, run_id in traffic.captured(CAPTURE_S):
            project = by_id(project_id)
            if project is None or any(p.get("run") == run_id for _, p in requests):
                continue
            try:
                still_open = run_id in project.open_runs()
            except (OSError, sqlite3.Error):
                continue
            if still_open:
                add("capture_open", "A capture into {project} is open", project)

        archived = "An archive is being imported into the catalog {catalog}"
        roots = list(archiving)
        if not roots and any(kind == "archive_import" for kind, _ in requests):
            roots = [open_root()]  # still arriving: it goes into the catalog that is open
        for root in roots:
            add("archive_import", archived, catalog=catalog_of(root))

        taking_in = any(kind == "take_in" for kind, _ in requests)
        for catalog in catalogs.all():
            view = moves.open_of(catalog.id)
            if view and view["running"]:
                part = _PARTS.get(view["kind"], view["kind"])
                add("move", f"A move between disks: {part} of the catalog {{catalog}}",
                    catalog=catalog)  # fmt: skip
            elif moves.running(catalog.id):
                if taking_in:
                    add("take_in", "Files are being taken in to the catalog {catalog}",
                        catalog=catalog)  # fmt: skip
                else:
                    add("move", "Files are being moved or copied in the catalog {catalog}",
                        catalog=catalog)  # fmt: skip

        for root in backing_up():
            add("backup", "A backup of the catalog {catalog} is being downloaded",
                catalog=catalog_of(root))  # fmt: skip

        for key in list(verifying):
            add("check", "A check of the stored files of {project}", at(Path(key)))

        for control in list(passes.values()):
            try:
                job = control.project.job(control.job_id)
                sending = job["state"] in ("queued", "running") and not (
                    control.project.server_job(control.job_id)
                )
            except Exception:  # its project is gone or cannot be read
                log.debug("the job %s cannot be read", control.job_id, exc_info=True)
                continue
            if sending:
                add("full_pass_send", "Sending a full pass of {project} to its server",
                    control.project)  # fmt: skip

        for title in downloading():
            add("program_download", f"Recce is downloading {title}")

        # Asked of the server itself: it holds passes of catalogs that are not open here.
        compute = local.active(catalogs.home)
        here = []
        for server_job, progress in (compute.passes() if compute else None) or []:
            project = (of_server_job(server_job) or (None,))[0]
            catalog = project and catalog_of(project.path)
            name = named(project) if project else None
            here.append(
                {
                    "kind": "local_pass",
                    "label": f"A full pass of {name or 'a project'} is running on this computer",
                    "project": {"id": project.id, "name": name} if project else None,
                    "catalog": {"id": catalog.id, "name": catalog.name} if catalog else None,
                    "progress": progress,
                }
            )
        return [*items.values(), *here]

    @router.get("/activity", dependencies=owner)
    def activity() -> dict:
        return {"items": found()}
