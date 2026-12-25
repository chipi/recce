"""The catalog and storage routes: the list, what each catalog holds and the room on its disk."""

from __future__ import annotations

import logging
import os
import shutil
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from recon.project import layout
from recon.service import home, storage_api
from recon.service.home import Catalog, Catalogs
from recon.service.moving import CATALOG, Moves

log = logging.getLogger("recon.service")

# How long one answer waits for a count, and how long a count stands before it is made again.
SIZE_WAIT_S = 2.0
SIZE_TTL_S = 30.0
PARTS = ("originals", "results", "caches", "catalog")


def _part(rel: tuple[str, ...]) -> str:
    """Which part of a catalog a file is, by its path inside the catalog folder."""
    if rel[0] in (".uploads", ".exports"):
        return "caches"
    if rel[0] == ".trash":
        rel = rel[1:]
    inside = rel[1:]
    # runs/<run>/<folder>/<file>: the photographs and depth maps; beside them, the run's records.
    if inside[:1] == ("runs",) and len(inside) > 3:
        return "originals"
    if inside[:2] == ("recce", "reconstructions"):
        return "results"
    if inside[:2] in (("recce", "renditions"), ("recce", "thumbs")):
        return "caches"
    return "catalog"


def measure(folder: Path) -> dict[str, int]:
    """The bytes of each part under `folder`; links are not followed."""
    parts = dict.fromkeys(PARTS, 0)
    for where, _, files in os.walk(folder):
        rel = Path(where).relative_to(folder).parts
        for name in files:
            try:
                size = os.lstat(os.path.join(where, name)).st_size
            except OSError:  # gone since it was listed
                continue
            parts[_part((*rel, name))] += size
    for tree in _trees(folder):
        _measure_tree(tree, parts)
    return parts


def _trees(folder: Path) -> list[Path]:
    """The catalog's folders in other locations that are connected."""
    try:
        return [t.path for t in layout.trees(folder) if t.state != "missing"]
    except layout.LocationError:
        return []


def _measure_tree(tree: Path, parts: dict[str, int]) -> None:
    for where, _, files in os.walk(tree):
        rel = Path(where).relative_to(tree).parts
        for name in files:
            if not rel:  # the location's marker
                continue
            try:
                size = os.lstat(os.path.join(where, name)).st_size
            except OSError:
                continue
            # `.uploads` and `.exports` are the catalog's; all else is under a project's id.
            inside = (*rel, name) if rel[0].startswith(".") else (*rel[1:], name)
            parts[layout.kind_of("/".join(inside))] += size


class FolderSizes:
    """Counts made on their own threads: a large catalog never holds an answer up for long."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._held: dict[Path, tuple[float, dict[str, int]]] = {}
        self._counting: dict[Path, threading.Thread] = {}

    def get(self, folder: Path, deadline: float) -> dict[str, int] | None:
        """The last count, made anew when old; None while the first is still running."""
        with self._lock:
            held = self._held.get(folder)
            if held and time.monotonic() - held[0] < SIZE_TTL_S:
                return held[1]
            thread = self._counting.get(folder)
            if thread is None:
                thread = self._counting[folder] = threading.Thread(
                    target=self._count, args=(folder,), name="folder-size", daemon=True
                )
                thread.start()
        thread.join(max(0.0, deadline - time.monotonic()))
        with self._lock:
            held = self._held.get(folder)
        return held[1] if held else None

    def _count(self, folder: Path) -> None:
        try:
            parts = measure(folder)
            with self._lock:
                self._held[folder] = (time.monotonic(), parts)
        except Exception:
            log.exception("counting %s failed", folder)
        finally:
            with self._lock:
                self._counting.pop(folder, None)


def _disk(folder: Path) -> dict | None:
    try:
        usage = shutil.disk_usage(folder)
    except OSError:
        return None
    return {"free_bytes": usage.free, "total_bytes": usage.total}


def _projects(folder: Path) -> int | None:
    try:
        return sum(1 for p in folder.iterdir() if not p.name.startswith(".") and home.is_project(p))
    except OSError:
        return None


@contextmanager
def _catalog_errors() -> Iterator[None]:
    try:
        yield
    except home.UnknownCatalogError as exc:
        raise HTTPException(404, str(exc)) from exc
    except home.InvalidCatalogError as exc:
        raise HTTPException(422, str(exc)) from exc
    except home.CatalogError as exc:
        raise HTTPException(409, str(exc)) from exc


class NewCatalog(BaseModel):
    name: str
    path: str | None = None


def add_routes(  # noqa: C901 - a route table
    router: APIRouter,
    catalogs: Catalogs,
    open_catalog: Callable[[str], None],
    remove_catalog: Callable[[str, bool, str, bool], dict],
    owner_only: Callable[..., None],
    moves: Moves,
    studio: storage_api.Staging,
) -> None:
    sizes = FolderSizes()
    owner = [Depends(owner_only)]

    def row(catalog: Catalog, deadline: float) -> dict:
        exists = catalog.path.is_dir()
        parts = sizes.get(catalog.path, deadline) if exists else None
        return {
            "id": catalog.id,
            "name": catalog.name,
            "path": str(catalog.path),
            "exists": exists,
            "open": catalog.id == catalogs.open_id,
            "projects": _projects(catalog.path) if exists else None,
            "bytes": None if parts is None else sum(parts.values()),
            "disk": _disk(catalog.path) if exists else None,
            "move": moves.open_of(catalog.id),
        }

    def listing() -> dict:
        # One wait shared by all of them, not one each.
        deadline = time.monotonic() + SIZE_WAIT_S
        rows = [row(c, deadline) for c in catalogs.all()]
        return {"open": catalogs.open_id, "catalogs": rows}

    @router.get("/catalogs")
    def catalog_list() -> dict:
        with _catalog_errors():
            return listing()

    @router.post("/catalogs", dependencies=owner)
    def catalog_create(body: NewCatalog) -> dict:
        with _catalog_errors():
            if body.path and any(
                home.same_folder(Path(body.path).expanduser(), held)
                for held in moves.open_folders()
            ):
                raise HTTPException(409, "a move uses that folder")
            catalogs.create(body.name, body.path)
            moves.adopt_moves()  # one given up with this catalog is its again
            return listing()

    @router.post("/catalogs/{catalog_id}/open", dependencies=owner)
    def catalog_open(catalog_id: str) -> dict:
        with _catalog_errors():
            open_catalog(catalog_id)
            return listing()

    @router.patch("/catalogs/{catalog_id}", dependencies=owner)
    def catalog_change(catalog_id: str, body: storage_api.CatalogPatch):
        if body.name is None and body.to is None:
            raise HTTPException(422, "give a name or a place")
        with _catalog_errors():
            if body.name is not None and not body.check:
                catalogs.rename(catalog_id, body.name)
            if body.to is not None:
                return storage_api.start_move(moves, catalog_id, CATALOG, body.to, body.check)
            return listing()

    @router.delete("/catalogs/{catalog_id}", dependencies=owner)
    def catalog_remove(
        catalog_id: str, delete_files: bool = False, confirm: str = "", give_up_move: bool = False
    ) -> dict:
        with _catalog_errors():
            gone = remove_catalog(catalog_id, delete_files, confirm, give_up_move)
            # What was deleted outside the catalog's folder, and what could not be.
            return listing() | {k: v for k, v in gone.items() if v}

    def is_studio(request: Request) -> bool:
        try:
            owner_only(request)
        except HTTPException:
            return False
        return True

    @router.get("/storage")
    def storage(request: Request, catalog: str | None = None) -> dict:
        deadline = time.monotonic() + SIZE_WAIT_S
        with _catalog_errors():
            catalog = catalogs.get(catalog or catalogs.open_id)
        exists = catalog.path.is_dir()
        own = sizes.get(catalogs.home, deadline)
        parts = sizes.get(catalog.path, deadline) if exists else None
        return {
            "home": {
                "path": str(catalogs.home),
                "bytes": None if own is None else sum(own.values()),
                "disk": _disk(catalogs.home),
            },
            "catalog": {
                "id": catalog.id,
                "name": catalog.name,
                "path": str(catalog.path),
                "bytes": None if parts is None else sum(parts.values()),
                "disk": _disk(catalog.path) if exists else None,
                "parts": parts,
                "locations": storage_api.location_rows(catalog, parts),
                # Names uploads, which are their sender's: not for a phone.
                "staging": storage_api.staging_view(catalog.path, studio)
                if is_studio(request)
                else {"bytes": 0, "items": []},
                "forgotten": storage_api.forgotten_view(catalog.path, moves)
                if is_studio(request)
                else [],
            },
            "move": moves.open_of(catalog.id),
        }
