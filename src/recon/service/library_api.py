"""The Library: every photograph of a project, the person's flag on it, and the project's trash
(recon.project.library holds what is on disk)."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from recon.project import Project, ProjectError, empty_runs, library
from recon.project.layout import LocationError
from recon.project.store import PROTECTED
from recon.service import pending, turn, videos
from recon.service.importing import capture_time, iso
from recon.service.photo_info import photo_info
from recon.service.runtime import ProjectRuntime
from recon.service.thumbnails import LARGE_THUMB_PX

log = logging.getLogger("recon.service")

PAGE = 200
MOST_PAGE = 1000
MOST_FLAGGED = 50_000
_FILL_BATCH = 200

Status = Literal[
    "verified", "duplicate", "unverified", "mismatch", "rejected", "omitted", "missing",
    "dropped", "held", "attention", "unplaced",
]  # fmt: skip
Flag = Literal["rejected", "none"]


class PhotoRef(BaseModel):
    run_id: str = Field(max_length=128)
    photo_id: str = Field(max_length=255)


class Selection(BaseModel):
    """The list's filters, naming everything it would show."""

    model_config = {"extra": "forbid"}  # a misspelt filter must not select everything

    run: str | None = Field(None, max_length=128)
    flag: Flag | None = None
    status: Status | None = None
    q: str | None = Field(None, max_length=255)


class FlagBody(BaseModel):
    photos: list[PhotoRef] | None = Field(None, max_length=MOST_FLAGGED)
    select: Selection | None = None
    flag: Literal["rejected"] | None  # required: null takes the flag off


class IncludeBody(BaseModel):
    photos: list[PhotoRef] = Field(max_length=MOST_FLAGGED)


class DeleteBody(BaseModel):
    model_config = {"extra": "forbid"}  # a misspelt `run` must not delete from every run

    run: str | None = Field(None, max_length=128)


class _Filler:
    """Capture time and size of photographs stored before the catalog kept them: read from the
    files on a thread of its own, never in a request."""

    def __init__(self) -> None:
        self.threads: dict[str, threading.Thread] = {}
        self._lock = threading.Lock()

    def start(self, project: Project) -> None:
        key = str(project.path)
        with self._lock:
            if (found := self.threads.get(key)) is not None and found.is_alive():
                return
            with project.db() as conn:
                missing = "select 1 from photos where taken is null or bytes is null limit 1"
                if conn.execute(missing).fetchone() is None:
                    return
            thread = threading.Thread(
                target=self._fill, args=(project,), name=f"fill-{project.id}", daemon=True
            )
            self.threads[key] = thread
            thread.start()

    def _fill(self, project: Project) -> None:
        try:
            with project.db() as conn:
                rows = conn.execute(
                    "select run, id, json_extract(record, '$.file') as file, taken, bytes"
                    " from photos where taken is null or bytes is null"
                ).fetchall()
            for start in range(0, len(rows), _FILL_BATCH):
                found = [self._read(project, r) for r in rows[start : start + _FILL_BATCH]]
                with project.db() as conn:
                    conn.executemany(
                        "update photos set taken = ?, bytes = ? where run = ? and id = ?", found
                    )
        except Exception:  # a project moved or a disk taken out: the next list tries again
            log.warning("filling the photograph list of %s stopped", project.id, exc_info=True)

    @staticmethod
    def _read(project: Project, row) -> tuple:
        taken, size = row["taken"], row["bytes"]
        path = project.stored(row["run"], str(row["file"]))
        there = path is not None and path.is_file()
        if taken is None:
            taken = (iso(capture_time(path)) if there else None) or ""
        if size is None:
            size = path.stat().st_size if there else 0
        return taken, size, row["run"], row["id"]


def add_routes(  # noqa: C901 - a route table in one closure
    router: APIRouter,
    project_of: Callable[[str], Project],
    runtime: Callable[[Project], ProjectRuntime],
    runtimes: dict[str, ProjectRuntime],
    switch_lock: threading.RLock,
    owner: list,
    phone_of: Callable[[Request], str | None],
) -> None:
    filler = _Filler()

    def held_by_preview(project: Project) -> dict:
        rt = runtimes.get(str(project.path))
        return {} if rt is None else rt.held()

    def with_thumbs(project: Project, rows: list[dict]) -> list[dict]:
        turns = turn.of_rows(project, rows)
        return [with_thumb(project, r, t) for r, t in zip(rows, turns, strict=True)]

    def with_thumb(project: Project, row: dict, turned: int) -> dict:
        path = f"{quote(row['run_id'])}/{quote(row['photo_id'])}"
        thumb = f"/api/v1/projects/{project.id}/thumbs/{path}"
        large = f"{thumb}?size={LARGE_THUMB_PX}"
        return row | {"thumb": thumb, "thumb_large": large, "turn": turned}

    def run_of(project: Project, run_id: str) -> dict:
        try:
            return project.run(run_id)
        except ProjectError as exc:
            raise HTTPException(404, str(exc)) from exc

    def keep_protected(project: Project) -> None:
        """What would lose a protected project's photographs is refused."""
        if project.protected:
            raise HTTPException(409, PROTECTED)

    @contextmanager
    def nothing_running(project: Project) -> Iterator[ProjectRuntime]:
        """Holds off imports, uploads and full passes while files are moved; 409 when an import
        or a pass is under way."""
        with switch_lock:
            rt = runtime(project)
            if not rt.import_lock.acquire(blocking=False):
                raise HTTPException(409, "an import is running for this project")
            try:
                if project.running_job():
                    raise HTTPException(409, "a full pass is running for this project")
                with rt.upload_lock:
                    yield rt
            finally:
                rt.import_lock.release()

    def binned(project: Project, batch: dict, rt: ProjectRuntime) -> dict:
        rt.forget({(e["run"], e["id"]) for e in batch["photos"]})
        return {
            "deleted": len(batch["photos"]),
            "bytes": batch["bytes"],
            "trash": f".trash/photos/{batch['id']}",
        }

    @router.get("/projects/{project_id}/photos")
    def photo_list(
        project_id: str,
        run: str | None = None,
        flag: Flag | None = None,
        status: Status | None = None,
        q: str | None = Query(None, max_length=255),
        offset: int = Query(0, ge=0, le=10**12),
        limit: int = Query(PAGE, ge=1, le=MOST_PAGE),
        sort: Literal["taken", "name", "run", "why"] = "taken",
    ) -> dict:
        project = project_of(project_id)
        filler.start(project)
        filters = {"run": run, "flag": flag, "status": status, "q": q}
        held = held_by_preview(project)
        found = library.listing(project, filters, offset, limit, sort, held)
        found["photos"] = with_thumbs(project, found["photos"])
        return found

    @router.get("/projects/{project_id}/photos/{run_id}/{photo_id}")
    def photo_detail(project_id: str, run_id: str, photo_id: str) -> dict:
        project = project_of(project_id)
        try:
            found = library.one(project, run_id, photo_id, held_by_preview(project))
        except library.UnknownPhotoError as exc:
            raise HTTPException(404, str(exc)) from exc
        (row,) = with_thumbs(project, [found["row"]])
        try:
            path = project.stored(run_id, found["file"])
        except LocationError:  # the row is still worth showing
            path = None
        info = {}
        if path is not None and path.is_file():
            try:
                info = photo_info(path)
            except Exception:  # LibRaw's errors have no common base with OSError
                log.warning("%s/%s cannot be read", run_id, photo_id, exc_info=True)
        rt = runtimes.get(str(project.path))
        said = None if rt is None else rt.states.get((run_id, photo_id))
        if row["held"] is not None:
            said = ("held", row["held"])
        preview = None if said is None else {"state": said[0], "reason": said[1]}
        return row | {"info": info, "inventory": found["inventory"], "preview": preview}

    @router.patch("/projects/{project_id}/photos", dependencies=owner)
    def photo_flag(project_id: str, body: FlagBody) -> dict:
        project = project_of(project_id)
        if (body.photos is None) == (body.select is None):
            raise HTTPException(422, "name the photographs with `photos` or with `select`")
        named = None
        if body.photos is not None:
            named = [(p.run_id, p.photo_id) for p in body.photos]
        chosen = None if body.select is None else body.select.model_dump()
        held = held_by_preview(project)
        try:
            changed, counts = library.set_flag(
                project, body.flag, named, chosen, held, MOST_FLAGGED
            )
        except library.UnknownPhotoError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        if changed:
            done = "rejected" if body.flag else "took the rejection off"
            project.log(f"{done}: {changed} photographs")
        return {"changed": changed, "counts": counts}

    @router.post("/projects/{project_id}/photos/include", dependencies=owner)
    def photo_include(project_id: str, body: IncludeBody) -> dict:
        """Takes the stray mark off (recon.service.stray)."""
        project = project_of(project_id)
        try:
            changed = library.include(project, [(p.run_id, p.photo_id) for p in body.photos])
        except library.UnknownPhotoError as exc:
            raise HTTPException(404, str(exc)) from exc
        if changed:
            project.log(f"included: {changed} photographs left out as strays")
        return {"changed": changed}

    @router.post("/projects/{project_id}/photos/delete-rejected", dependencies=owner)
    def delete_rejected(project_id: str, body: DeleteBody | None = None) -> dict:
        project = project_of(project_id)
        run_id = body.run if body else None
        if run_id is not None:
            run_of(project, run_id)
        keep_protected(project)
        with nothing_running(project) as rt:
            batch = library.delete_rejected(project, run_id)
            if batch is None:
                return {"deleted": 0, "bytes": 0, "trash": None}
            answer = binned(project, batch, rt)
        project.log(f"deleted {answer['deleted']} rejected photographs into the trash")
        return answer

    @router.delete("/projects/{project_id}/runs/{run_id}")
    def delete_run(project_id: str, run_id: str, request: Request) -> dict:
        """The Studio deletes any run; a paired phone only an empty one of its own."""
        project = project_of(project_id)
        phone = phone_of(request)
        with nothing_running(project) as rt:
            run = run_of(project, run_id)
            kept = empty_runs.why_kept(project, run_id)
            if kept is None and pending.waits_for(project, run_id):
                kept = "an upload still has files for this run"
            if phone is not None:
                if run["notes"] != empty_runs.made_by(phone):
                    why = "this phone did not start the run: only the Studio removes it"
                    raise HTTPException(409, why)
                if kept is not None:
                    raise HTTPException(409, kept)
            if kept is None:
                empty_runs.remove(project, run_id)
                rt.drop_run(run_id)
                return {"deleted": 0, "bytes": 0, "trash": None}
            keep_protected(project)  # an empty run, removed above, loses nothing
            if run["ended_at"] is None:
                raise HTTPException(409, "the run is still open: end it first")
            videos.rehome(project, run_id)
            answer = binned(project, library.delete_run(project, run_id), rt)
        project.log(f"deleted run {run_id} into the trash")
        return answer

    @router.get("/projects/{project_id}/trash", dependencies=owner)
    def trash_list(project_id: str) -> dict:
        return {"batches": library.batches(project_of(project_id))}

    @router.post("/projects/{project_id}/trash/{batch}/restore", dependencies=owner)
    def trash_restore(project_id: str, batch: str) -> dict:
        project = project_of(project_id)
        try:
            with runtime(project).upload_lock:
                answer = library.restore(project, batch)
        except library.UnknownPhotoError as exc:
            raise HTTPException(404, str(exc)) from exc
        project.log(f"restored {answer['restored']} photographs from the trash")
        return answer

    @router.delete("/projects/{project_id}/trash/{batch}", dependencies=owner)
    def trash_purge(project_id: str, batch: str) -> dict:
        project = project_of(project_id)
        keep_protected(project)
        try:
            freed = library.purge(project, batch)
        except library.UnknownPhotoError as exc:
            raise HTTPException(404, str(exc)) from exc
        project.log(f"removed a batch from the trash for good: {freed} bytes")
        return {"removed": batch, "bytes": freed}
