"""Backing up a catalog as one download, and bringing a backup into a catalog (ADR-0040).

Nothing is copied to the disk on the way out: the zip is written as the browser takes it. A
backup brought back arrives whole in the catalog's `.exports` first, since a zip is read from
its end, and each of its projects is then imported as a project's export is.
"""

from __future__ import annotations

import errno
import json
import logging
import os
import shutil
import threading
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse

from recon import limits
from recon import workflows as wf
from recon.project import ProjectStore, backup, layout, new_id
from recon.project.store import atomic_write, now_iso
from recon.service import home
from recon.service.develop_api import PresetStore
from recon.service.home import Catalog, Catalogs
from recon.service.moving import Moves

log = logging.getLogger("recon.service")

_BLOCK = 1 << 20
_FULL = "the Studio's disk is full"


class _Running:
    def __init__(self, made: backup.Backup) -> None:
        self.made, self.total = made, 0


class Backups:
    """The backups being downloaded, and when each catalog last had a whole one."""

    def __init__(self, studio_home: Path) -> None:
        self.record = studio_home / "backups.json"
        self.lock = threading.Lock()
        self.running: dict[str, _Running] = {}
        # catalog id -> how many downloads have ended since the Studio started, and the last one.
        self.ended: dict[str, dict] = {}

    def folders(self) -> list[Path]:
        """The catalogs being read now."""
        with self.lock:
            return [r.made.catalog for r in self.running.values()]

    def reading(self, folder: Path) -> bool:
        return any(home.same_folder(folder, held) for held in self.folders())

    def _saved(self) -> dict:
        try:
            found = json.loads(self.record.read_bytes())
            return found if isinstance(found, dict) else {}
        except (OSError, ValueError):
            return {}

    def status(self, catalog_id: str) -> dict:
        with self.lock:
            going = self.running.get(catalog_id)
            return {
                "last": self._saved().get(catalog_id),
                "running": going and {"sent": going.made.sent, "total": going.total},
                "ended": self.ended.get(catalog_id),
            }

    def start(self, catalog_id: str, made: backup.Backup) -> None:
        with self.lock:
            if catalog_id in self.running:
                raise HTTPException(409, "a backup of this catalog is being downloaded already")
            self.running[catalog_id] = _Running(made)

    def total(self, catalog_id: str, total: int) -> None:
        with self.lock:
            self.running[catalog_id].total = total

    def drop(self, catalog_id: str) -> None:
        """A backup that never began."""
        with self.lock:
            self.running.pop(catalog_id, None)

    def end(self, catalog_id: str) -> None:
        with self.lock:
            going = self.running.pop(catalog_id, None)
            if going is None:
                return
            made = going.made
            times = self.ended.get(catalog_id, {}).get("times", 0)
            self.ended[catalog_id] = {"times": times + 1, "whole": made.complete}
            if not made.complete:
                return
            lines = [*made.missing, *made.damaged, *made.left_out]
            said = {
                "at": now_iso(),
                "lean": made.lean,
                "bytes": made.sent,
                "projects": made.projects,
                "photographs": made.photographs,
                "missing": len(made.missing),
                "damaged": len(made.damaged),
                "left_out": len(made.left_out),
                "named": lines[: backup.NAMED],
                "more": max(len(lines) - backup.NAMED, 0),
            }
            try:
                atomic_write(self.record, json.dumps({**self._saved(), catalog_id: said}).encode())
            except OSError:
                log.warning("when the backup was made cannot be recorded", exc_info=True)


class _Download(StreamingResponse):
    """Tells the end of the answer, however it ends: a browser that goes away among others."""

    def __init__(self, chunks: Iterator[bytes], ended: Callable[[], None], **kwargs) -> None:
        super().__init__(chunks, **kwargs)
        self.chunks, self.ended = chunks, ended

    async def __call__(self, scope, receive, send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            try:
                self.chunks.close()
            finally:
                self.ended()


def _settings(studio_home: Path, catalog: Path) -> list[tuple[str, bytes]]:
    """The person's own workflows that a project of the catalog is set to, with every version,
    and the develop presets those name. A workflow's server is this Studio's own, and stays."""
    used = {wid for _, wid in home.recorded_workflows(catalog)}
    out: list[tuple[str, bytes]] = []
    named: set[str] = set()

    def names(value: object) -> None:
        if isinstance(value, str):
            named.add(value)
        for inner in value.values() if isinstance(value, dict) else []:
            names(inner)

    for path in sorted((studio_home / "workflows").glob("*.json")):
        if path.stem not in used:
            continue
        try:
            doc = json.loads(path.read_bytes())
            versions = [{k: v for k, v in d.items() if k != "server"} for d in doc["versions"]]
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue
        names({str(i): v for i, v in enumerate(versions)})
        said = json.dumps({"id": path.stem, "versions": versions}, indent=2)
        out.append((f"workflows/{path.name}", said.encode()))
    for path in sorted((studio_home / "develop-presets").glob("*.json")):
        if path.stem in named:
            try:
                out.append((f"develop-presets/{path.name}", path.read_bytes()))
            except OSError:
                continue
    return out


def _file_name(catalog: str) -> str:
    safe = "".join(c for c in catalog if c.isprintable() and c not in '\\/:*?"<>|').strip()
    return f"Recce backup {safe or 'catalog'} {datetime.now(UTC):%Y-%m-%d}.zip"


def _attachment(name: str) -> str:
    plain = name.encode("ascii", "replace").decode().replace("?", "_")
    return f"attachment; filename=\"{plain}\"; filename*=utf-8''{quote(name)}"


@contextmanager
def _errors() -> Iterator[None]:
    try:
        yield
    except home.UnknownCatalogError as exc:
        raise HTTPException(404, str(exc)) from exc
    except (backup.BackupError, layout.LocationError) as exc:
        raise HTTPException(409, str(exc)) from exc
    except OSError as exc:
        raise HTTPException(409, f"{exc.filename}: {exc.strerror}") from exc


def add_routes(  # noqa: C901 - a route table
    router: APIRouter,
    backups: Backups,
    *,
    catalogs: Catalogs,
    moves: Moves,
    store_of: Callable[[Catalog], ProjectStore],
    switch_lock: AbstractContextManager,
    archiving: list[Path],
    workflows: wf.WorkflowStore,
    presets: PresetStore,
    owner: list,
) -> None:
    def settled(catalog_id: str) -> Catalog:
        """The catalog, when no move has its files half in one place and half in another."""
        catalog = catalogs.get(catalog_id)
        if moves.open_of(catalog_id) or moves.running(catalog_id):
            raise HTTPException(409, "the catalog is moving: wait for the move, or end it")
        return catalog

    @router.get("/catalogs/{catalog_id}/backup", dependencies=owner)
    def backup_status(catalog_id: str) -> dict:
        with _errors():
            catalogs.get(catalog_id)
        return backups.status(catalog_id)

    @router.get("/catalogs/{catalog_id}/backup/contents", dependencies=owner)
    def backup_contents(catalog_id: str) -> dict:
        with _errors():
            return backup.contents(settled(catalog_id).path)

    @router.get("/catalogs/{catalog_id}/backup/file", dependencies=owner)
    def backup_file(catalog_id: str, what: Literal["everything", "lean"] = "everything"):
        with _errors():
            catalog = settled(catalog_id)
            made = backup.Backup(catalog.path, catalog.name, what == backup.LEAN)
            backups.start(catalog_id, made)
            try:
                settled(catalog_id)  # no move began before this one was on record
                backups.total(catalog_id, backup.contents(catalog.path)[what]["bytes"])
                made.settings = _settings(catalogs.home, catalog.path)
            except BaseException:
                backups.drop(catalog_id)
                raise
        return _Download(
            made.chunks(),
            lambda: backups.end(catalog_id),
            media_type="application/zip",
            headers={
                "Content-Disposition": _attachment(_file_name(catalog.name)),
                "Cache-Control": "no-store",
            },
        )

    def begin(catalog_id: str) -> Catalog:
        with _errors(), switch_lock:
            catalog = settled(catalog_id)
            if not catalog.path.is_dir():
                raise HTTPException(409, "the catalog's folder is not there: connect the disk")
            shared = layout.of_catalog(catalog.path)
            for kind in layout.KINDS:
                shared.require(kind, write=True)
            if not os.access(catalog.path, os.W_OK):
                raise HTTPException(409, "the catalog cannot be written to: it is read-only")
            archiving.append(catalog.path)  # a move waits, and staging is not cleared
            return catalog

    async def received(request: Request, to: Path) -> None:
        def room(size: int) -> None:
            if shutil.disk_usage(to.parent).free - size < limits.FREE_RESERVE_BYTES:
                raise HTTPException(507, _FULL)

        held = bytearray()
        with to.open("wb") as out:
            async for chunk in request.stream():
                held += chunk
                if len(held) >= _BLOCK:
                    room(len(held))
                    await run_in_threadpool(out.write, held)
                    held = bytearray()
            room(len(held))
            await run_in_threadpool(out.write, held)

    def brought(catalog: Catalog, archive: Path) -> dict:
        with backup.opened(archive) as z:
            added = 0
            for kind, restore in (
                ("develop-presets", presets.restore),
                ("workflows", workflows.restore),
            ):
                for doc in backup.settings_of(z, kind):
                    added += restore(doc)
            return {"projects": backup.restore(store_of(catalog), z), "settings": added}

    @router.post("/catalogs/{catalog_id}/backup/import", dependencies=owner)
    async def backup_import(catalog_id: str, request: Request) -> dict:
        catalog = await run_in_threadpool(begin, catalog_id)
        upload = None
        try:
            with _errors():
                shared = layout.of_catalog(catalog.path)
                upload = shared.where(f".exports/upload-{new_id('imp')}.zip")
                upload.parent.mkdir(parents=True, exist_ok=True)
                try:
                    await received(request, upload)
                    return await run_in_threadpool(brought, catalog, upload)
                except backup.BackupError as exc:
                    raise HTTPException(422, str(exc)) from exc
                except OSError as exc:
                    if exc.errno != errno.ENOSPC:
                        raise
                    raise HTTPException(507, _FULL) from exc
        finally:
            if upload is not None:
                upload.unlink(missing_ok=True)
            archiving.remove(catalog.path)
