"""A catalog's locations, moving them, and the staging nothing came of (ADR-0004, ADR-0006)."""

from __future__ import annotations

import os
import shutil
import sqlite3
import time
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from recon import limits
from recon.project import forgotten, layout, mounts
from recon.service import home, pending
from recon.service.home import Catalog, Catalogs
from recon.service.moving import CATALOG, UNREACHABLE_S, MoveError, Moves

EXPORT_AGE_S = 24 * 3600


@dataclass
class Staging:
    """What the running Studio still uses of a catalog's staging."""

    live_uploads: Callable[[], set[str]]
    importing: Callable[[Path], bool]
    archiving: Callable[[Path], bool]
    # Forgets an upload unless it is being sent or finished; False: it is in use.
    claim: Callable[[str], bool]
    # Held while staging is removed, so that no import starts on it.
    lock: AbstractContextManager
    # Takes up the import of an upload's staged copies; False when nothing records it.
    finish: Callable[[Path, str], bool]
    # Keeps an unfinished import's files as they are and ends it; False when nothing records it.
    put_aside: Callable[[Path, str], bool]


class Target(BaseModel):
    root: str
    rel: str = ""
    new_folder: str | None = None


class LocationBody(BaseModel):
    to: Target | None
    check: bool = False


class CatalogPatch(BaseModel):
    name: str | None = None
    to: Target | None = None
    check: bool = False


class AdoptBody(BaseModel):
    confirm: str


class ClearBody(BaseModel):
    ids: list[str]


class FinishBody(BaseModel):
    id: str


class AbandonBody(BaseModel):
    confirm: str
    disk: str


class ConfirmBody(BaseModel):
    confirm: str


class KeepBody(BaseModel):
    cause: str | None = None


class ForgetBody(BaseModel):
    confirm: str = ""
    check: bool = False


class LeftoverBody(BaseModel):
    path: str
    confirm: str


@contextmanager
def move_errors() -> Iterator[None]:
    try:
        yield
    except MoveError as exc:
        raise HTTPException(exc.status, str(exc)) from exc
    except home.UnknownCatalogError as exc:
        raise HTTPException(404, str(exc)) from exc
    except layout.LocationError as exc:
        raise HTTPException(409, str(exc)) from exc
    except OSError as exc:
        raise HTTPException(422, f"{exc.filename}: {exc.strerror}") from exc
    except sqlite3.OperationalError as exc:  # a full or read-only disk under a database
        raise HTTPException(409, f"a database of the catalog cannot be written: {exc}") from exc


def start_move(moves: Moves, catalog_id: str, kind: str, to: Target | None, check: bool):
    with move_errors():
        folder = None if to is None else moves.target(to.root, to.rel, to.new_folder)
        spec = moves.spec(catalog_id, kind, folder)
        if check:
            return moves.check(spec)
        return JSONResponse(moves.start(spec), 202)


def _disk(folder: Path) -> dict | None:
    try:
        usage = shutil.disk_usage(folder)
    except OSError:
        return None
    return {"free_bytes": usage.free, "total_bytes": usage.total}


def location_rows(catalog: Catalog, parts: dict[str, int] | None) -> dict[str, dict]:
    there = catalog.path.is_dir()
    config = layout.read_config(catalog.path) if there else layout.Config(None, {})
    trees = {kind: t for t in (layout.trees(catalog.path) if there else []) for kind in t.kinds}
    rows = {}
    for kind in (CATALOG, *layout.KINDS):
        at = config.locations.get(kind)
        path = at or catalog.path
        tree = trees.get(kind)
        state = tree.state if tree else ("ok" if path.is_dir() else "missing")
        if state == "ok" and not os.access(path, os.W_OK):
            state = "read_only"
        connected = state != "missing"
        mount = mounts.mount_of(path) if connected else {"local": None, "name": None}
        rows[kind] = {
            "path": str(path),
            "default": at is None,
            "state": state,
            "local": mount["local"],
            "disk_name": mount["name"] or "",
            "disk": _disk(path) if connected else None,
            "bytes": parts[kind] if parts and connected else None,
        }
        if tree and state == "moved":
            rows[kind]["owner"] = str(tree.owner)
    return rows


def _newest(entry: Path) -> float:
    found = [entry.lstat().st_mtime]
    if entry.is_dir() and not entry.is_symlink():
        for where, _, names in os.walk(entry):
            for name in (".", *names):
                try:
                    found.append(os.lstat(os.path.join(where, name)).st_mtime)
                except OSError:
                    continue
    return max(found)


def _children(folder: Path) -> list[Path]:
    try:
        return sorted(folder.iterdir())
    except OSError:
        return []


def _staged(catalog: Path, studio: Staging) -> Iterator[tuple[str, str, Path]]:
    """(id, kind, path) of the uploads, frames and exports in the caches."""
    shared = layout.of_catalog(catalog)
    if not shared.available("caches", write=True):
        return
    root = shared.root("caches")
    importing, live = studio.importing(catalog), studio.live_uploads()
    unfinished = pending.uploads_of(catalog)
    for entry in _children(root / ".uploads"):
        if importing:
            break
        if entry.name.startswith("upl") and entry.name not in live:
            # A receipt and files still there: the import of them broke off.
            receipt = catalog / ".uploads" / "finished" / f"{entry.name}.json"
            kind = "unimported" if receipt.is_file() else "upload"
            if entry.name in unfinished:  # it is finished, never cleared
                kind = "pending"
            yield f"caches:.uploads/{entry.name}", kind, entry
        elif entry.name.startswith("video-"):
            yield f"caches:.uploads/{entry.name}", "video", entry
    if not importing:
        yield from _unstaged(root / ".uploads", unfinished.keys() - live)
    for entry in _children(root / ".exports"):
        if time.time() - _newest(entry) > EXPORT_AGE_S:
            yield f"caches:.exports/{entry.name}", "export", entry


def _unstaged(folder: Path, records: set[str]) -> Iterator[tuple[str, str, Path]]:
    """The unfinished imports whose staging is gone."""
    for upload_id in records - {p.name for p in _children(folder)}:
        yield f"caches:.uploads/{upload_id}", "pending", folder / upload_id


def _leftovers(catalog: Path, studio: Staging) -> Iterator[tuple[str, str, Path]]:
    places = [("catalog", catalog)]
    places += [(t.kinds[0], t.path) for t in layout.trees(catalog) if t.state == "ok"]
    archiving = studio.archiving(catalog)
    for where, folder in places:
        for entry in _children(folder):
            stale = entry.name.startswith(".importing-") and not archiving
            # A project is made in a moment: an old one of these is what a crash left.
            stale = stale or (
                entry.name.startswith(".creating-")
                and time.time() - _newest(entry) > limits.UPLOAD_IDLE_S
            )
            if stale:
                yield f"{where}:{entry.name}", "leftover", entry


def abandoned(catalog: Path, studio: Staging) -> list[dict]:
    """The staging nothing is coming for. `.uploads/finished` is never among it."""
    if not catalog.is_dir():
        return []
    found = [*_staged(catalog, studio), *_leftovers(catalog, studio)]
    out = []
    for item, kind, path in found:
        try:
            there = os.path.lexists(path)
            newest = _newest(path) if there else time.time()
            at = datetime.fromtimestamp(newest, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
            size = home._size(path) if there else 0
            row = {"id": item, "kind": kind, "name": path.name, "bytes": size, "at": at}
            idle = time.time() - newest
            if kind == "upload" and idle > limits.UPLOAD_EXPIRY_S:
                row |= {"expired": True, "idle_days": int(idle // 86400)}
            out.append(row | {"path": path})
        except OSError:  # gone since it was listed
            continue
    return sorted(out, key=lambda i: not i.get("expired"))


def forgotten_view(catalog: Path, moves: Moves, deadline: float) -> tuple[list[dict], str | None]:
    """What of the forgotten disks can be brought back, and "measuring" or "unreachable" while
    that is not known."""

    def look() -> list[dict]:
        if not catalog.is_dir() or not forgotten.waiting(catalog):
            return []
        return forgotten.returned(catalog, moves.projects_of(catalog))

    key = ("forgotten", catalog)
    found = moves.looks.get(key, look, deadline)
    if moves.looks.running_for(key) > UNREACHABLE_S:
        return [], "unreachable"
    return (found, None) if found is not None else ([], "measuring")


def staging_view(catalog: Path, studio: Staging) -> dict:
    items = [{k: v for k, v in i.items() if k != "path"} for i in abandoned(catalog, studio)]
    return {"bytes": sum(i["bytes"] for i in items), "items": items}


def clear(catalog: Path, studio: Staging, ids: list[str]) -> dict:
    """Removes the items named, each only while it is still listed."""
    removed = size = 0
    with studio.lock:
        for item in abandoned(catalog, studio):
            if item["id"] not in ids or item["kind"] == "pending":
                continue
            path: Path = item["path"]
            if item["kind"] in ("upload", "unimported") and not studio.claim(path.name):
                continue
            if path.is_dir() and not path.is_symlink():
                shutil.rmtree(path)
                pending.forget_sender(path)
            else:
                path.unlink()
            removed, size = removed + 1, size + item["bytes"]
    return {"removed": removed, "bytes": size}


def add_routes(  # noqa: C901 - a route table
    router: APIRouter,
    catalogs: Catalogs,
    moves: Moves,
    studio: Staging,
    owner_only: Callable[..., None],
) -> None:
    owner = [Depends(owner_only)]

    def still(catalog_id: str) -> None:
        if moves.open_of(catalog_id):
            raise HTTPException(409, "a move of this catalog is not over: resume or discard it")

    @router.put("/catalogs/{catalog_id}/locations/{kind}", dependencies=owner)
    def location_move(catalog_id: str, kind: str, body: LocationBody):
        if kind == CATALOG:
            raise HTTPException(422, "the catalog itself is moved by PATCH /catalogs/{id}")
        return start_move(moves, catalog_id, kind, body.to, body.check)

    @router.post("/catalogs/{catalog_id}/locations/{kind}/adopt", dependencies=owner)
    def location_adopt(catalog_id: str, kind: str, body: AdoptBody) -> dict:
        if kind not in layout.KINDS:
            raise HTTPException(422, "a location is originals, results or caches")
        with move_errors():
            still(catalog_id)
            catalog = catalogs.get(catalog_id)
            tree = next((t for t in layout.trees(catalog.path) if kind in t.kinds), None)
            if tree is None or tree.state != "moved":
                raise HTTPException(409, "there is nothing to confirm for this folder")
            if body.confirm != str(tree.owner):
                raise HTTPException(409, "confirm with the old path as it is shown")
            layout.adopt(catalog.path, kind)
            return location_rows(catalog, None)[kind]

    @router.post("/catalogs/{catalog_id}/locations/{kind}/forget", dependencies=owner)
    def location_forget(catalog_id: str, kind: str, body: ForgetBody) -> dict:
        with move_errors():
            return moves.forget_location(catalog_id, kind, body.confirm, body.check)

    @router.post("/catalogs/{catalog_id}/forgotten/{entry}/bring-back", dependencies=owner)
    def forgotten_bring_back(catalog_id: str, entry: str) -> dict:
        with move_errors(), moves.returning(catalog_id) as folder:
            try:
                said = forgotten.bring_back(folder, entry, moves.projects_of(folder))
                moves.looks.clear()
                return said
            except KeyError:
                raise HTTPException(404, "there is nothing to bring back from there") from None
            except forgotten.NoRoomError as exc:
                raise HTTPException(507, str(exc)) from exc

    @router.post("/catalogs/{catalog_id}/forgotten/{entry}/leave", dependencies=owner)
    def forgotten_leave(catalog_id: str, entry: str) -> dict:
        with move_errors(), moves.returning(catalog_id) as folder:
            try:
                forgotten.leave(folder, entry)
            except KeyError:
                raise HTTPException(404, "there is nothing forgotten by that name") from None
            moves.looks.clear()
            return {"left": entry}

    @router.get("/catalogs/{catalog_id}/delete-preview", dependencies=owner)
    def delete_preview(catalog_id: str) -> dict:
        try:
            return catalogs.delete_preview(catalog_id)
        except home.UnknownCatalogError as exc:
            raise HTTPException(404, str(exc)) from exc
        except (home.CatalogError, OSError) as exc:
            raise HTTPException(409, str(exc)) from exc

    @router.get("/moves/{move_id}", dependencies=owner)
    def move_get(move_id: str) -> dict:
        with move_errors():
            return moves.get(move_id)

    @router.post("/moves/{move_id}/cancel", dependencies=owner)
    def move_cancel(move_id: str) -> dict:
        with move_errors():
            return moves.cancel(move_id)

    @router.post("/moves/{move_id}/resume", dependencies=owner, status_code=202)
    def move_resume(move_id: str) -> dict:
        with move_errors():
            return moves.resume(move_id)

    @router.post("/moves/{move_id}/discard", dependencies=owner)
    def move_discard(move_id: str) -> dict:
        with move_errors():
            return moves.discard(move_id)

    @router.post("/moves/{move_id}/abandon", dependencies=owner)
    def move_abandon(move_id: str, body: AbandonBody) -> dict:
        with move_errors():
            return moves.abandon(move_id, body.confirm, body.disk)

    @router.get("/catalogs/{catalog_id}/old-copies", dependencies=owner)
    def old_copies(catalog_id: str) -> dict:
        with move_errors():
            return moves.old_copies(catalog_id)

    @router.post("/moves/{move_id}/old-copies/remove", dependencies=owner)
    def old_copies_remove(move_id: str, body: ConfirmBody) -> dict:
        with move_errors():
            return moves.remove_old_copies(move_id, body.confirm)

    @router.post("/moves/{move_id}/old-copies/keep", dependencies=owner)
    def old_copies_keep(move_id: str, body: KeepBody | None = None) -> dict:
        with move_errors():
            moves.keep_old_copies(move_id, body.cause if body else None)
            return {"kept": move_id}

    @router.post("/moves/{move_id}/old-copies/take-in", dependencies=owner)
    def old_copies_take_in(move_id: str) -> dict:
        with move_errors():
            return moves.take_in(move_id)

    @router.post("/catalogs/{catalog_id}/leftover", dependencies=owner)
    def leftover_remove(catalog_id: str, body: LeftoverBody) -> dict:
        with move_errors():
            moves.remove_leftover(catalog_id, body.path, body.confirm)
            return {"removed": body.path}

    @router.post("/storage/staging/finish", dependencies=owner)
    def staging_finish(body: FinishBody, catalog: str | None = None) -> dict:
        with move_errors():
            found = catalogs.get(catalog or catalogs.open_id)
            still(found.id)
            listed = {i["id"]: i for i in abandoned(found.path, studio) if i["kind"] == "pending"}
            if body.id not in listed or not studio.finish(found.path, listed[body.id]["name"]):
                raise HTTPException(404, "there is no unfinished import of that")
            return {"finishing": body.id}

    @router.post("/storage/staging/put-aside", dependencies=owner)
    def staging_put_aside(body: FinishBody, catalog: str | None = None) -> dict:
        with move_errors():
            found = catalogs.get(catalog or catalogs.open_id)
            still(found.id)
            listed = {i["id"]: i for i in abandoned(found.path, studio) if i["kind"] == "pending"}
            if body.id not in listed or not studio.put_aside(found.path, listed[body.id]["name"]):
                raise HTTPException(404, "there is no unfinished import of that")
            return {"put_aside": body.id}

    @router.post("/storage/staging/clear", dependencies=owner)
    def staging_clear(body: ClearBody, catalog: str | None = None) -> dict:
        with move_errors():
            found = catalogs.get(catalog or catalogs.open_id)
            still(found.id)
            return clear(found.path, studio, body.ids)


__all__ = [
    "CatalogPatch",
    "Staging",
    "add_routes",
    "forgotten_view",
    "location_rows",
    "move_errors",
    "staging_view",
    "start_move",
]
