"""The Studio engine's HTTP API (build plan, contract 2)."""

import asyncio
import errno
import gc
import hashlib
import io
import itertools
import json
import logging
import os
import shutil
import signal
import socket
import sqlite3
import tempfile
import threading
import time
import zipfile
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import asynccontextmanager, contextmanager, nullcontext, suppress
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Annotated
from urllib.parse import urljoin

import httpx
from fastapi import (
    APIRouter,
    Depends,
    FastAPI,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    UploadFile,
)
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from PIL import Image
from pydantic import BaseModel, ConfigDict, Field

from recon import __version__, decode, develop, limits, local, markers, pointcloud
from recon import advice as advice_mod
from recon import capture_set as cs
from recon import export as model_export_mod
from recon import video as video_mod
from recon import workflows as wf
from recon.local.supervisor import LocalCompute
from recon.project import (
    Project,
    ProjectError,
    ProjectStore,
    empty_runs,
    forgotten,
    imported,
    inventory,
    layout,
    library,
    measure,
    new_id,
    placement,
)
from recon.project.layout import LocationError
from recon.project.moves import flush_to_drive
from recon.project.store import (
    PROTECTED,
    CopyMismatchError,
    DamagedProjectError,
    ProtectedError,
    atomic_write,
    flush,
)
from recon.safe import UnsafeNameError, errors_without_input, safe_name
from recon.server import addresses
from recon.service import (
    about_api,
    activity,
    adding,
    agent_view,
    backup_api,
    bars_api,
    browse,
    catalogs_api,
    check_points,
    client_json,
    develop_api,
    downloads,
    findings_view,
    holdings,
    home_files,
    import_api,
    importing,
    install,
    integrity,
    library_api,
    local_api,
    login,
    marks_api,
    measure_api,
    next_pass,
    pass_cameras,
    pass_record,
    passes,
    pending,
    phone_address,
    phone_copies,
    phone_passes,
    photo_views,
    programs_api,
    renditions,
    retry,
    runs_on,
    servers,
    servers_api,
    setup_api,
    shape_jobs,
    shapes_api,
    sheet_look,
    stopping,
    storage_api,
    stray,
    studio_settings,
    taking,
    thumbnails,
    videos,
    view_copies,
)
from recon.service import gate as gate_mod
from recon.service import home as home_mod
from recon.service import jobs as jobs_mod
from recon.service import products as products_mod
from recon.service import share as share_mod
from recon.service.auth import CODE_TTL_S, LOGIN_ROUTE, Auth, PairingLockedError
from recon.service.browse import Places
from recon.service.events import EventBus
from recon.service.fullpass import (
    WORKING_LONG_SIDE,
    ClientFactory,
    JobCancelledError,
    ServerError,
    default_client_factory,
    follow_job,
    full_side,
    job_products,
    nodes_view,
    pass_size,
    put_blob,
    run_full_pass,
    takes,
)
from recon.service.gate import Gate
from recon.service.home import CatalogError, Catalogs, is_project, same_folder, studio_home
from recon.service.importing import (
    IMPORT_SUFFIXES,
    NO_CALIBRATION,
    TooManyFilesError,
    capture_time,
    default_source_roots,
    gps_entry,
    group_runs,
    iso,
    sniff_format,
    too_broad,
    walk_photographs,
)
from recon.service.moving import Host, Moves, Quiet
from recon.service.network import ANY_HOSTS, is_loopback_host, plan_addresses
from recon.service.notices import Notices, watch_nodes
from recon.service.own_cert import OwnCertificate
from recon.service.pairing import build_pair_url, qr_svg
from recon.service.preview_api import (
    PreviewFactory,
    default_preview_factory,
    engine_pose,
    normalize_convention,
)
from recon.service.runtime import ProjectRuntime
from recon.service.servers_api import SHORT
from recon.service.thumbnails import LARGE_THUMB_PX, THUMB_PX
from recon.service.tls import TlsIdentity

try:  # HEIC needs the opener; PNG and JPEG do not
    import pi_heif

    pi_heif.register_heif_opener()
except ImportError:  # pragma: no cover
    pass

log = logging.getLogger("recon.service")

MAX_UPLOAD_BYTES = limits.PHOTOGRAPH_BYTES
MAX_IMPORT_PHOTOS = limits.PHOTOGRAPHS
# The most file names a result lists.
MAX_LISTED = 100
# While a check of a project's files runs, a byte this often keeps the connection alive.
VERIFY_HEARTBEAT_S = 10.0
MAX_WORKFLOW_BYTES = 1 << 20
# What a file that was read and not stored is in the inventory, and why.
_SKIPPED = {"duplicates": ("duplicate", None), "deleted": ("dropped", library.DELETED_REASON)}

BROKEN_OFF = "the import broke off: import it again from {}"
# How long until an import that could not be taken up (a move, a disk, another Studio) is tried
# again.
RETRY_S = 30.0
# How long a shutdown waits for the imports that are running.
SHUTDOWN_WAIT_S = stopping.IMPORTS_S
STOPPED_TWICE = "reading it stopped the Studio twice: it was not read again"
STAGED_CHANGED = "the staged copy changed: it is not what was received"


# What says nothing about the file that was being stored: it is tried again however often.
_PASSING = (errno.ENOSPC, errno.EDQUOT, errno.EROFS, errno.ENODEV, errno.ENXIO, errno.ESTALE)


def _passing(exc: Exception) -> bool:
    if isinstance(exc, OSError):
        return exc.errno in _PASSING
    return isinstance(exc, LocationError | sqlite3.OperationalError)


def _failed_again(record: dict, name: str) -> int:
    entry = next(f for f in record["files"] if f["file"] == name)
    entry["failures"] = entry.get("failures", 0) + 1
    return entry["failures"]


def _after_file(path: Path) -> None:
    """Called between the files of an import; a test stops one here."""


def _refuse_forgotten(project: Project) -> None:
    """A pass does not quietly go on without the photographs of a forgotten folder."""
    gone = inventory.gone(project, forgotten.GONE)
    if not gone:
        return
    kept = {(p["run"], p["id"]) for p in project.photos() if p["flag"] != "rejected"}
    lacking = {
        (run, photo): folder
        for (run, photo, role), folder in gone.items()
        if role == "image" and (run, photo) in kept
    }
    if lacking:
        folders = ", ".join(sorted(set(lacking.values())))
        many = "1 photograph" if len(lacking) == 1 else f"{len(lacking)} photographs"
        raise HTTPException(
            409,
            f"{many} of this project cannot be read, missing since {folders} was forgotten:"
            " add them again from a card, or reject them",
        )


def _say_was_on(project: Project, found: dict) -> None:
    """The missing files of a check that went with a forgotten folder, said to have."""
    gone = inventory.gone(project, forgotten.GONE)
    for entry in found["missing"]:
        if was_on := gone.get((entry["run"], entry["id"], entry["role"])):
            entry["was_on"] = was_on


def _damaged_row(fault: DamagedProjectError) -> dict:
    """A project that cannot be opened, as a row of the list."""
    return {
        "id": fault.id,
        "name": fault.name,
        "created_at": "",
        "photo_count": 0,
        "rejected": 0,
        "latest_photo": None,
        "tags": [],
        "archived": False,
        "thumbnail": None,
        "damaged": {"reason": fault.reason, "path": str(fault.path)},
    }


class UploadRoomError(HTTPException):
    """A sender's staged files do not all fit: which of its unfinished uploads hold the room."""

    def __init__(self, held: list[dict], sender: str, what: str = "upload") -> None:
        detail = f"the Studio's disk is too full for this {what}"
        total = sum(u["bytes"] for u in held)
        if held:
            many = "1 unfinished upload" if len(held) == 1 else f"{len(held)} unfinished uploads"
            holds = "holds" if len(held) == 1 else "hold"
            detail += f": {many} from this {sender} {holds} {_size_words(total)}"
        super().__init__(507, detail)
        self.said = {"detail": detail, "unfinished_bytes": total, "unfinished_uploads": held}


def _size_words(size: int) -> str:
    return f"{size / 1e9:.1f} GB" if size >= 1e8 else f"{size / 1e6:.1f} MB"


class _Tally:
    """What became of the files of one run's import."""

    def __init__(
        self,
        project: Project,
        run_id: str,
        names: dict[Path, str],
        staged: bool,
        base: Path | None,
        owner: str | None = None,
    ) -> None:
        self.project, self.run_id, self.names = project, run_id, names
        self.staged, self.base, self.owner = staged, base, owner
        self.counts = {"stored": 0, "duplicates": 0, "unreadable": 0, "failed": 0}
        self.listed: dict[str, list[str]] = {"unreadable": [], "failed": []}
        self.unread: list[tuple[Path, str]] = []

    def account_gone(self, gone: list[tuple[Path, str]]) -> None:
        for path, state in gone:
            self.gone(path, state)

    def gone(self, path: Path, state: str) -> None:
        """A file of the import that is no longer staged: where the account finds it."""
        name = self.names.get(path, path.name)
        if state == "stored":
            self.counts["stored"] += 1
        elif state == "dropped":
            self.counts["deleted"] = self.counts.get("deleted", 0) + 1
        elif state == "aside":
            self.counts["unreadable"] += 1
            self.listed["unreadable"].append(name)
        else:
            self.lost("failed", path, "missing", "its staged copy is gone")

    def note(self, path: Path, status: str, sha: str | None = None, why: str | None = None):
        # The path in the folder chosen; a staged copy's own numbered name.
        item_id = path.relative_to(self.base).as_posix() if self.base else path.name
        if self.staged and status == "rejected":
            item_id = f"unreadable/{path.name}"
        entry = inventory.row(item_id, "image", status, sha, reason=why)
        try:
            with self.project.db() as conn:
                inventory.add(conn, "import", self.run_id, [entry])
        except Exception:
            log.exception("recording what the import into %s did not store failed", self.run_id)

    def lost(self, outcome: str, path: Path, status: str, why: str) -> None:
        self.counts[outcome] += 1
        self.listed[outcome].append(self.names.get(path, path.name))
        if outcome == "unreadable":
            self.unread.append((path, why))
        self.note(path, status, why=why)

    def not_imported(self) -> dict:
        """The header's list of the unreadable, each with why."""
        if not self.unread:
            return {}
        listed = [
            {"name": self.names.get(path, path.name), "reason": why}
            for path, why in self.unread[:MAX_LISTED]
        ]
        return {"not_imported_files": listed}

    def set_aside(self) -> int:
        """The staged copies that were not taken, out of the staging; how many could not be."""
        stuck = 0
        for path, why in self.unread if self.staged else []:
            if not path.is_file():
                continue
            try:
                name = self.names.get(path, path.name)
                pending.set_aside(self.project, self.run_id, path, name, why, self.owner)
            except OSError:
                log.exception("setting %s aside failed", path)
                stuck += 1  # so that its staged copy is not removed
        return stuck


def _twin(
    path: Path, outcome: str, extra_of: tuple, expected: dict[Path, str], counted: set[str]
) -> tuple[str, tuple]:
    """The second of two files with one hash is a duplicate, also when a run that is taken up
    again finds both stored."""
    if outcome != "stored":
        return outcome, extra_of
    sha = expected.get(path) or cs.sha256_file(path)
    if sha in counted:
        return "duplicates", (sha, False)
    counted.add(sha)
    return outcome, extra_of


def _clip_failed(
    project: Project, run_id: str, job: videos.Job, state: str, owner: str | None
) -> int:
    """1 when a video's staged copy is still to be dealt with: it failed, or it is refused and
    could not be set aside."""
    if state == "refused" and job.key is None and job.path.is_file():
        try:
            said = project.run(run_id)["header"].get("import", {}).get("video", {})
            why = said.get("reason") or "not a video that can be used"
            pending.set_aside(project, run_id, job.path, job.name, why, owner)
        except OSError:
            log.exception("setting %s aside failed", job.path)
            return 1
    return int(state == "failed")


def _extras(repaired: int, not_supported: list[dict]) -> dict:
    """What an import's answer says only when there is something to say."""
    out: dict = {"repaired": repaired} if repaired else {}
    if not_supported:
        out["not_supported"] = not_supported[:MAX_LISTED]
        out["not_supported_count"] = len(not_supported)
    return out


# Beside a share's link when its address is not one of the internet's (owner, 2026-12-26).
NETWORK_ONLY = "Opens only on your network or Tailscale"


def _deleted(project: Project) -> set[str]:
    with project.db() as conn:
        return set(imported.deleted(conn))


def _walked(folder: Path, skip: Callable[[Path], bool]) -> tuple[list[Path], int, list[dict]]:
    """A folder import's files, how many folders could not be read, and what is not taken."""
    others: list[tuple[Path, str]] = []
    try:
        found, refused = walk_photographs(folder, skip, others)
    except TooManyFilesError as exc:
        raise HTTPException(422, str(exc)) from exc
    except OSError as exc:
        raise HTTPException(422, f"{folder} cannot be read: {exc.strerror}") from exc
    not_supported = [
        {"name": path.relative_to(folder).as_posix(), "why": why} for path, why in sorted(others)
    ]
    if not found:
        beside = ""
        if not_supported:
            first = ", ".join(e["name"] for e in not_supported[:3])
            beside = f"; {len(not_supported)} not supported, among them {first}"
        raise HTTPException(
            422,
            f"{folder} holds no photographs or videos (JPEG, PNG, HEIC, RAW, MP4 or MOV)" + beside,
        )
    return found, refused, not_supported


def _planned_stills(groups: list[dict], origin: dict, chosen: dict | None, device: str) -> list:
    """The runs an import's photographs go into, before they are made."""
    what = f"importing from {origin.get('folder') or origin['source']}"
    planned = []
    for group in groups:
        header: dict = {**origin, "import": {"found": len(group["files"])}}
        if group["from"] is None:
            header["undated"] = True
        else:
            header["captured"] = {"from": iso(group["from"]), "to": iso(group["to"])}
        if chosen:
            header["workflow"] = chosen
        when = {k: header[k] for k in ("captured", "undated") if k in header}
        planned.append(
            {"run_id": None, "header": header, "device": device, "what": what, "when": when}
            | {"members": group["files"]}
        )
    return planned


def _planned_clips(
    clips: list[videos.Job], origin: dict, chosen: dict | None, first: dict
) -> list[dict]:
    """The runs of an import's videos; `first` is the header's extra of the first of them."""
    planned = []
    for job in clips:
        reading = {"name": job.name, "state": "waiting", "looked": 0, "kept": 0}
        reading |= {"settings": job.settings, "defaults": job.defaults}
        header = {**origin, "import": {"found": 0, **first, "video": reading}}
        first = {}
        if chosen:
            header["workflow"] = chosen
        planned.append(
            {"run_id": None, "header": header, "job": job}
            | {"device": f"video: {job.name}"[:60], "what": f"taking frames from {job.name}"}
        )
    return planned


def _upload_record(
    upload_id: str,
    names: dict[Path, str],
    statuses: dict[Path, str],
    hashes: dict[Path, str],
    planned: list[dict],
    read: list[dict],
) -> dict:
    """An upload's plan as `recon.service.pending` keeps it: names, not paths."""
    return {
        "id": upload_id,
        "kind": "upload",
        "state": "importing",
        "staging": f".uploads/{upload_id}",
        # As received: what a later read of the staging is compared with.
        "files": [
            {"file": path.name, "name": name, "status": statuses.get(path, "unverified")}
            | {"sha256": hashes[path], "bytes": path.stat().st_size}
            for path, name in names.items()
        ],
        "runs": [
            {k: v for k, v in g.items() if k != "members"}
            | {"files": [p.name for p in g["members"]]}
            for g in planned
        ],
        "clips": [
            {k: v for k, v in g.items() if k != "job"}
            | {"file": g["job"].path.name, "name": g["job"].name, "status": g["job"].status}
            | {"settings": g["job"].settings, "defaults": g["job"].defaults}
            for g in read
        ],
    }


def _all_arrived(entry: dict, held: dict, refused: dict, partial: bool) -> int:
    """How many of an upload's files never arrived; 409 for them unless `partial`."""
    declared = entry["count"]
    missing = 0 if declared is None else max(0, declared - len(held) - len(refused))
    if missing and not partial:
        detail = {
            "message": f"{missing} of {declared} photographs have not arrived: send them, or"
            " finish with partial=true",
            "declared": declared,
            "received": len(held),
            "missing": missing,
        }
        seen = [*held, *refused]
        if entry["items"] or (seen and all(k[0] == "index" for k in seen)):
            got = {k[1] for k in seen if k[0] == "index"}
            wanted = sorted(entry["items"]) or range(1, declared + 1)
            absent = (i for i in wanted if i not in got)
            detail["missing_indices"] = list(itertools.islice(absent, MAX_LISTED))
        raise HTTPException(409, detail)
    if not held:
        raise HTTPException(422, "the upload holds no photographs")
    return missing


def _unstored_rows(items: list[dict], probed: set[str]) -> list[dict]:
    """The inventory's lines for what did not arrive; those `probed` and found unreadable get
    theirs when their bytes are set aside."""
    return [
        inventory.row(
            item["name"] if item["index"] is None else f"{item['index']}:{item['name']}",
            "image",
            item["status"],
            reason=item.get("reason"),
        )
        for item in items
        if item["status"] in ("rejected", "mismatch", "missing")
        and not (item["status"] == "rejected" and item["name"] in probed)
    ]


def _remember(project: Project, path_key: tuple | None, edge: str | None, sha: str) -> None:
    if path_key is None:
        return
    try:
        adding.remember(project, [(path_key, sha, edge)])
    except Exception:  # without it the file is only read again
        log.exception("recording what was read from a folder failed")


def _all(riders: dict | None) -> list[Path]:
    return [path for listed in (riders or {}).values() for path in listed]


def _join(groups: list[dict], riders: dict[Path | None, list[Path]]) -> None:
    """Each rider into the run of the file it is listed under, else into the first run."""
    for group in groups:
        group["files"] = [f for p in group["files"] for f in (p, *riders.get(p, []))]
    groups[0]["files"] += riders.get(None, [])


def _riders(found: adding.Sorted, files: list[Path]) -> dict[Path | None, list[Path]]:
    """The files recorded beside the ones added: their twins, and those that cannot be read."""
    out: dict[Path | None, list[Path]] = {p: found.twins[p] for p in files if p in found.twins}
    out[None] = [path for path, _ in found.unreadable]
    return out


def _said_unreadable(found: adding.Sorted, base: Path | None, names: dict | None = None) -> dict:
    """The files that cannot be read, by name, for the answer: a run may not be made."""
    listed = [
        {"name": (names or {}).get(p) or p.relative_to(base).as_posix(), "reason": why}
        for p, why in found.unreadable[:MAX_LISTED]
    ]
    return {"unreadable": len(found.unreadable), "not_imported_files": listed}


def _unread_rows(
    unreadable: list[tuple[Path, str]], base: str | Path | None, names: dict | None = None
) -> list[dict]:
    """The inventory's lines for files that were refused before any run was made."""
    return [
        inventory.row(
            path.relative_to(base).as_posix() if base else (names or {}).get(path, path.name),
            "image",
            "rejected",
            reason=why,
        )
        for path, why in unreadable
    ]


def _not_taken(name: str, size: int | None, moving: bool) -> tuple[int, str] | None:
    """Why an upload's file is not taken by its route, from its name and size: (status, why)."""
    shown = name or "the file"
    if moving:
        if not video_mod.is_video(name):
            return 422, f"{shown} is not a video (MP4, MOV, M4V, MKV or AVI)"
        if size is not None and size > limits.VIDEO_BYTES:
            most = limits.VIDEO_BYTES / 1024**3
            return 413, f"{name} is larger than {most:g} GB, the most for one video"
        return None
    if Path(name).suffix.lower() not in IMPORT_SUFFIXES:
        return 422, f"{shown} is not a photograph (JPEG, PNG, HEIC or RAW)"
    if size is not None and size > MAX_UPLOAD_BYTES:
        most = MAX_UPLOAD_BYTES >> 20
        return 413, f"{name} is larger than {most} MB, the most for one photograph"
    return None


def default_hosts(bind_host: str) -> list[str]:
    """The hosts the phone can try on this machine: MagicDNS first, then LAN, no bridges."""
    return plan_addresses(bind_host)[0]


def cached(fn: Callable[[], list[str]], ttl_s: float = 30.0) -> Callable[[], list[str]]:
    """Look the hosts up at most every `ttl_s`: a request must not run `tailscale` each time."""
    state: list = []

    def get() -> list[str]:
        now = time.monotonic()
        if not state or now - state[0] > ttl_s:
            state[:] = [now, fn()]
        return state[1]

    return get


class PairBody(BaseModel):
    code: str
    client_name: str = "client"


class WorkflowRef(BaseModel):
    id: str
    version: int | None = None  # none: the latest


class ProjectBody(BaseModel):
    name: str
    workflow: WorkflowRef | None = None


class WorkflowBody(BaseModel):
    name: str
    source: WorkflowRef | None = Field(None, alias="from")


class WorkflowSave(BaseModel):
    name: str | None = None
    description: str | None = None
    steps: dict
    server: str | None = None  # left out: as it was; null: the Studio's default


class RunBody(BaseModel):
    kind: str = "capture_set"
    device: str | None = None
    manifest: dict = {}


class EndBody(BaseModel):
    manifest: dict = {}
    cameras: dict = {}


class FullPassBody(BaseModel):
    # A request that names a server is refused: the workflow says which linked one.
    model_config = ConfigDict(extra="forbid")

    # mesh_textured, mesh_dense (OpenMVS) and splat (Brush); none: the project's workflow says.
    products: list[str] | None = None
    # Catalogue steps (fused, dense, splat) switched on for this one job: what a person adds to a
    # project that has a pass.
    add: list[str] | None = None
    # Every stage is computed again: nothing is taken from an earlier pass. Not with `add`.
    from_scratch: bool = False
    # "auto", or a render node's key: remembered for the project. None: what it remembers.
    node: str | None = Field(default=None, min_length=1, max_length=64)


class ImportBody(BaseModel):
    # A place (recon.service.browse), or a folder's own path that lies inside one.
    root: str | None = None
    rel: str = ""
    folder: str | None = None
    workflow: WorkflowRef | None = None  # for this import's photographs; none: the project's
    include_deleted: bool = False  # bring back what a person deleted from the project


class ShareBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: str = "anonymous"
    password: str | None = None
    expires_in_s: int | None = None


def _added(body: FullPassBody) -> list[str]:
    """The steps a request adds to the last pass; 422 for what cannot be added."""
    add = list(dict.fromkeys(body.add or []))
    if unknown := [s for s in add if s not in products_mod.ADDABLE]:
        raise HTTPException(422, f"add: {unknown} is not an optional product step")
    if add and body.from_scratch:
        why = "adding a product keeps that pass's cameras, so it cannot be from scratch"
        raise HTTPException(422, why)
    return add


def _record_from_scratch(project: Project, job_id: str, body: FullPassBody) -> None:
    if body.from_scratch:
        products_mod.remember(project, job_id, from_scratch=True)
        project.log(f"full pass {job_id}: computed from scratch")


def _refused(reasons: dict[str, str]) -> dict:
    listed = dict(list(reasons.items())[:MAX_LISTED])
    return {"refused_reasons": listed} if listed else {}


def _staged_name(number: int, name: str) -> str:
    """Where an uploaded file waits: numbered, with its own name when that is a plain one (the
    import keeps the name it was given either way). The end of a long one keeps its suffix."""
    try:
        return safe_name(f"{number:06d}-{name[-150:]}", max_len=160)
    except UnsafeNameError:
        return f"{number:06d}{Path(name).suffix.lower()}"


# How many of an export's missing files its answer names.
MISSING_NAMED = 5


def _write_model(
    data: bytes, cloud: Path | None, name: str, mm_per_unit: float | None, out: Path
) -> None:
    """The model's zip at `out`, with the dense points added where they were asked for."""
    if cloud is None:
        atomic_write(out, data)
        return
    part = out.with_name(f"{out.name}.part")
    part.write_bytes(data)
    model_export_mod.add_cloud(part, cloud, name, mm_per_unit)
    part.replace(out)


def _check_print(fill: str, size_mm: float, wall_mm: float) -> None:
    if fill not in ("shell", "down", "enclosed") or not 10 <= size_mm <= 2000:
        raise HTTPException(422, "fill: shell, down or enclosed; size_mm from 10 to 2000")
    if not 0.2 <= wall_mm <= 20:
        raise HTTPException(422, "wall_mm from 0.2 to 20")


def _print_bed(bed_mm: str | None) -> tuple[float, float, float] | None:
    if not bed_mm:
        return None
    try:
        x, y, z = (float(v) for v in bed_mm.lower().split("x"))
    except ValueError as exc:
        raise HTTPException(422, "bed_mm as 220x220x250") from exc
    if not all(10 <= v <= 10_000 for v in (x, y, z)):
        raise HTTPException(422, "bed_mm: each side from 10 to 10000")
    return x, y, z


def _mm_per_unit(project: Project, rec: str, ratio: int) -> float:
    """Millimetres of a print at 1:`ratio` to one model unit; 409 while the size is unknown."""
    factor = measure_api.Scales(project).effective(rec, serve=False)["factor"]
    if factor is None:
        why = "the size is unknown: give the model a size first: measure a known distance"
        raise HTTPException(409, why)
    return factor * 1000 / ratio


def _check_one_frame(rec: Path, source: str, with_cloud: bool) -> None:
    """409 when what is asked at scale 1:N was not built in the frame the size is known in."""
    sheet = products_mod.document(rec / "datasheet.json")
    if (sheet.get("mesh") or {}).get("unit") != "m":
        return  # the size is the person's own, measured on what they see
    kinds = {Path(source).stem, *(["points"] if with_cloud else [])}
    for entry in sheet.get("products") or []:
        if entry.get("kind") in kinds and entry.get("unit") == "model units":
            name = "point cloud" if entry["kind"] == "points" else "dense mesh"
            why = f"the {name} was not built in the mesh's frame: its size is unknown"
            raise HTTPException(409, f"{why}, so it cannot be exported at a scale of 1:N")


def _tell_warnings(notices: Notices, project: Project, job_id: str) -> str | None:
    """A finished pass that fell short of its purpose says so in the bell: the notice's id."""
    if warnings := project.job(job_id)["warnings"]:
        told = notices.add(
            "job_warning",
            "warning",
            f"Full pass of {project.name}: {warnings[0]}",
            " ".join(warnings[1:])[:300],
            f"/projects/{project.id}/jobs",
        )
        return told["id"]
    return None


@contextmanager
def _done_bell(notices: Notices, project: Project, job_id: str, detail: str):
    """Rings before the job is stored as done, so that whoever sees it done and looks at the bell
    finds what it says; takes it back where the job ends failed after all."""
    title = f"Full pass of {project.name} is done"
    rung = [notices.add("job_done", "success", title, detail, f"/projects/{project.id}")["id"]]
    try:
        rung.append(_tell_warnings(notices, project, job_id))
        yield
    except BaseException:
        notices.withdraw(rung)
        raise


def _unshared(passed: bool) -> str:
    if passed:
        return "this full pass has no mesh to share: add a dense mesh to it first"
    return "no finished full reconstruction to share"


def _check_share_options(body: ShareBody) -> None:
    if body.kind not in ("anonymous", "protected"):
        raise HTTPException(422, "a share is anonymous or protected")
    if body.kind == "protected" and not 8 <= len(body.password or "") <= 256:
        raise HTTPException(422, "a protected share needs a password of 8 to 256 characters")
    if body.kind == "anonymous" and body.password is not None:
        raise HTTPException(422, "only a protected share takes a password")
    if body.expires_in_s is not None and not 0 < body.expires_in_s <= 365 * 86400:
        raise HTTPException(422, "the lifetime is between 1 second and 365 days")


@contextmanager
def _workflow_errors() -> Iterator[None]:
    try:
        yield
    except wf.UnknownWorkflowError as exc:
        raise HTTPException(404, str(exc)) from exc
    except wf.SystemWorkflowError as exc:
        raise HTTPException(403, str(exc)) from exc
    except wf.WorkflowError as exc:
        raise HTTPException(422, str(exc)) from exc


def _chosen(workflows: wf.WorkflowStore, ref: WorkflowRef | None) -> dict | None:
    """The workflow a request body names, with its version pinned; 422 when there is none."""
    if ref is None:
        return None
    try:
        found = workflows.get(ref.id, ref.version)
    except wf.WorkflowError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {"id": found["id"], "version": found["version"]}


def _described(workflows: wf.WorkflowStore, row: dict) -> dict:
    """A project's row or detail with its workflow's names; both null when it is gone."""
    if (ref := row["workflow"]) is None:
        return row
    try:
        latest = workflows.get(ref["id"])
    except wf.UnknownWorkflowError:
        return row
    try:
        name = workflows.get(ref["id"], ref["version"])["name"]
    except wf.UnknownWorkflowError:
        name = latest["name"]
    row["workflow"] = {**ref, "name": name, "latest_version": latest["version"]}
    return row


def _from_workflow(
    workflows: wf.WorkflowStore,
    ref: dict,
    add: tuple[str, ...] | list[str] = (),
    project: Project | None = None,
    off: tuple[str, ...] = (),
) -> tuple[list[str], dict, dict]:
    """A full pass's products and job params from the project's workflow at its version, with the
    steps of `off` switched off and then those of `add` on; and the workflow as resolved."""
    try:
        resolved = wf.resolve(workflows.get(ref["id"], ref["version"]))
    except wf.WorkflowError as exc:
        raise HTTPException(
            409, f"the project's workflow cannot be used ({exc}): choose another"
        ) from exc
    for step in off:
        resolved[step]["on"] = False
    for step in add:
        resolved[step]["on"] = True
    products, targets = wf.products_and_targets(resolved)
    params = {**resolved["fused"]["settings"], "workflow": ref}
    # Each node stage reads its own settings; a step that is off sends none.
    for step in ("dense", "splat"):
        if resolved[step]["on"]:
            params |= {k: v for k, v in resolved[step]["settings"].items() if v is not None}
    # Off is not said: a server from before the setting refuses a parameter.
    if params.get("crop_to_subject") == "off":
        del params["crop_to_subject"]
    # Only when it says something: a server from before the setting refuses a parameter.
    camera = resolved["sfm"]["settings"]
    # Without depth the cameras are solved whatever is on, and are told the same each time.
    solved = not resolved["fused"]["on"] and project is not None
    solved = solved and not any(p["depth_file"] for p in project.photos())
    if solved or resolved["dense"]["on"] or resolved["splat"]["on"]:
        said = {"port": camera["port"], "lens": camera["lens"]}
        if camera["sift"] != "standard":
            said["sift"] = camera["sift"]
        params |= {key: value for key, value in said.items() if value not in (None, "auto")}
    # The Studio's own: it makes the copies, and the server is not told (run_full_pass).
    if size := camera["working_size"]:
        photos = project.photos() if size == wf.FULL_SIZE and project else []
        params["working_size"] = full_side(photos) if size == wf.FULL_SIZE else int(size)
    return products, params | ({"targets": targets} if targets else {}), resolved


def _recorded_as(
    workflows: wf.WorkflowStore, workflow_id: str | None, ref: dict, params: dict
) -> tuple[dict, dict]:
    """A job's workflow and params; those of `workflow_id` where the job is recorded as its."""
    if workflow_id is None:
        return ref, params
    found = workflows.get(workflow_id)
    ref = {"id": found["id"], "version": found["version"]}
    return ref, {**params, "workflow": ref}


def _num(d: dict, key: str) -> float:
    v = d.get(key)
    if isinstance(v, bool) or not isinstance(v, int | float):
        raise HTTPException(422, f"intrinsics.{key} must be a number")
    return float(v)


def _image_size(data: bytes) -> tuple[int, int] | None:
    try:
        if limits.is_heif(data):
            width, height = decode.header_of(data)["size"]
            return width, height
        with Image.open(io.BytesIO(data), formats=limits.IN_PROCESS_FORMATS) as im:
            return im.size
    except Exception:  # an unreadable image is reported by the caller
        return None


def read_parts(**uploads: UploadFile | None) -> dict[str, bytes]:
    """The files of one photograph by role, each read to just past the limit."""
    return {
        role: up.file.read(MAX_UPLOAD_BYTES + 1) for role, up in uploads.items() if up is not None
    }


def _check_maps(extras: dict[str, bytes], size: tuple[int, int]) -> None:
    """A depth or confidence map is no larger than its photograph, nor than any sensor's."""
    most = min(max(size[0] * size[1], 1 << 20), limits.DEPTH_PIXELS)
    for label, blob in extras.items():
        try:
            found = limits.check_pixels(blob, what=f"the {label} map", most=most)
        except limits.LimitError as exc:
            raise HTTPException(422, str(exc)) from exc
        if not found:
            raise HTTPException(422, f"the {label} map cannot be read")


def _check_record(record: dict, data: bytes, convention: dict | None) -> tuple[int, int]:
    """Validate intrinsics and pose; returns the image size."""
    k = record.get("intrinsics")
    if not isinstance(k, dict):
        raise HTTPException(422, "meta.intrinsics is required")
    for key in ("fx", "fy", "cx", "cy"):
        _num(k, key)
    if record.get("pose"):
        if convention is None:
            raise HTTPException(422, "the run declared no pose_convention; poses are refused")
        try:
            engine_pose(record["pose"], convention)
        except (KeyError, TypeError, ValueError, cs.CaptureSetError) as exc:
            raise HTTPException(422, f"meta.pose is malformed: {exc!r}") from exc
    size = (int(k["width"]), int(k["height"])) if "width" in k and "height" in k else None
    size = size or _image_size(data)
    if size is None:
        raise HTTPException(422, "the image size is unknown: send intrinsics.width and height")
    return size


Upload = tuple[dict, bytes, str, str, tuple[int, int], dict[str, bytes]]


def parse_meta(meta: str) -> dict:
    try:
        record = json.loads(meta)
    except json.JSONDecodeError as exc:
        raise HTTPException(422, f"meta is not JSON: {exc}") from exc
    if not isinstance(record, dict):
        raise HTTPException(422, "meta must be one images.json record")
    return record


def parse_upload(meta: dict, parts: dict[str, bytes], sha: str, convention: dict | None) -> Upload:
    """Check one photo upload; returns (record, bytes, format, sha256, size, depth/confidence)."""
    try:
        record = client_json.photo_record(meta)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    data = parts["image"]
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "image too large")
    fmt = sniff_format(data)
    if fmt is None:
        raise HTTPException(422, "image must be HEIC, JPEG or PNG")
    try:
        limits.check_pixels(data, what="the photograph")
    except limits.LimitError as exc:
        raise HTTPException(422, str(exc)) from exc
    extras = {role: blob for role, blob in parts.items() if role != "image"}
    for role, blob in extras.items():
        if sniff_format(blob) != "png":
            raise HTTPException(422, f"{role} must be a PNG")
    size = _check_record(record, data, convention)
    _check_maps(extras, size)
    return record, data, fmt, sha, size, extras


def build_manifest(project: Project, run: dict, client_manifest: dict) -> dict:
    photos = project.photos(run["id"])
    manifest: dict = {"manifest": 1, **run["header"], "lossy": any(p["lossy"] for p in photos)}
    if any(p["depth_file"] for p in photos):
        manifest.setdefault("depth", {"registration": "aligned"})
    # The run's declared convention stands: a later manifest cannot reinterpret poses already read.
    protected = ("manifest", "run_id", "pose_convention")
    manifest.update({k: v for k, v in client_manifest.items() if k not in protected})
    manifest["run_id"] = run["id"]
    return manifest


def listed_hashes(listing: object) -> set[str] | None:
    """The sha256s a manifest lists, from a list of strings or records, or a mapping; None when
    it is no such list."""
    items = list(listing.values()) if isinstance(listing, dict) else listing
    if not isinstance(items, list) or len(items) > limits.PHOTOGRAPHS:
        return None
    out = set()
    for item in items:
        sha = item.get("sha256") if isinstance(item, dict) else item
        if not isinstance(sha, str):
            return None
        out.add(sha)
    return out


def build_cameras(project: Project, run_id: str, client_cameras: dict) -> dict:
    cameras = dict(client_cameras)
    for p in project.photos(run_id):
        sensor = p["sensor"] or "cam0"
        if sensor in cameras:
            continue
        k = p["record"].get("intrinsics")
        if not k:  # an imported photograph carries none
            continue
        cameras[sensor] = {
            "model": "pinhole",
            "width": p["width"],
            "height": p["height"],
            **{key: k[key] for key in ("fx", "fy", "cx", "cy")},
        }
    return cameras


def _detail(resp: httpx.Response) -> str | None:
    try:
        body = resp.json()
    except ValueError:
        return None
    return body.get("detail") if isinstance(body, dict) else None


def photograph_header(path: Path) -> tuple[str, tuple[int, int]] | None:
    """A file's format and size from its header alone, or None when it is too large or not a
    photograph. Raises OSError when it cannot be read, LimitError over the pixel limit and
    DecodeError when the decoder crashed or hung on it."""
    if path.stat().st_size > MAX_UPLOAD_BYTES:
        return None
    if develop.is_raw(path):
        limits.check_pixels(path, what="the photograph")
        try:
            return path.suffix.lower()[1:], renditions.upright_size(path)
        except (decode.DecodeTimeoutError, decode.DecodeCrashError):
            raise
        except decode.DecodeUnavailableError:
            raise
        except Exception:  # LibRaw's errors have no common base with OSError
            return None
    found = importing.describe(path)
    if found is None:
        return None
    limits.refuse_over(found["pixels"], "the photograph")
    if not found["format"] or not found["size"]:
        return None
    return found["format"], (found["size"][0], found["size"][1])


def read_photograph(path: Path) -> tuple[bytes, str, tuple[int, int]] | None:
    """A file's bytes, format and size, or None as `photograph_header`, which raises as this."""
    head = photograph_header(path)
    return None if head is None else (path.read_bytes(), *head)


def why_unreadable(path: Path) -> str | None:
    """Why an import would not take this file, found without reading it through."""
    try:
        head = photograph_header(path)
    except (limits.LimitError, decode.DecodeError) as exc:
        return str(exc)
    except OSError as exc:
        return f"could not be read: {exc.strerror or exc}"[:300]
    return None if head else "not a photograph that can be read"


def _intrinsics(path: Path) -> dict | None:
    """From the file's EXIF, else from the preview a RAW file carries; read in the worker."""
    said = importing.describe(path)
    return said and said["intrinsics"]


def _check_same_maps(project: Project, run_id: str, photo_id: str, extras: dict) -> None:
    """A photograph already held answers "duplicate" for its maps only when they are those
    held: the sender deletes its copy on that word."""
    held = next(p for p in project.photos(run_id) if p["id"] == photo_id)
    known = {}
    for role, relative, sha in inventory.photo_files(held):
        path = project.stored(run_id, relative)
        if path is not None and path.is_file():
            known[role] = sha or cs.sha256_file(path)
    for role, blob in extras.items():
        if known.get(role) != hashlib.sha256(blob).hexdigest():
            message = f"the photograph is stored with another {role} map, or with none"
            raise HTTPException(409, {"code": "map_conflict", "role": role, "message": message})


def store_upload(
    project: Project,
    rt: ProjectRuntime,
    run_id: str,
    record: dict,
    up: Upload,
    scope: str = "run",
    statuses: dict[str, str] | None = None,
    read_back: bool = False,
    source: tuple[str, int] | None = None,
) -> tuple[dict, bool]:
    """Store one checked photograph in a run: (photo, new). Bytes the run already holds are
    answered with the held photograph, as a phone's retry after a lost answer needs; so are
    a capture's bytes that the person has since deleted from the run."""
    _, data, fmt, sha, size, extras = up
    with rt.upload_lock:
        keys = project.photo_keys(run_id)
        for _, held_sha, held_id in keys:
            if held_sha == sha:
                _check_same_maps(project, run_id, held_id, extras)
                return {"photo_id": held_id, "sha256": sha}, False
        # An import leaves out what was deleted before it gets here, unless it is asked back.
        if scope == "run" and (gone := library.culled_photo(project, run_id, sha)):
            return {"photo_id": gone, "sha256": sha}, False
        idx = record.get("index")
        if not isinstance(idx, int) or isinstance(idx, bool) or idx < 0:
            used = max((k[0] for k in keys), default=0)
            idx = max(used, library.highest_culled_index(project, run_id)) + 1
        if any(k[0] == idx for k in keys):
            raise HTTPException(409, f"index {idx} is taken by another photograph")
        if len(keys) >= limits.PHOTOGRAPHS:
            raise HTTPException(422, f"a run holds at most {limits.PHOTOGRAPHS} photographs")
        record = {**record, "format": fmt, "width": size[0], "height": size[1]}
        stored = project.store_photo(
            run_id,
            idx,
            fmt,
            data,
            sha,
            record,
            size[0],
            size[1],
            extras.get("depth"),
            extras.get("confidence"),
            scope=scope,
            statuses=statuses,
            read_back=read_back,
            source=source,
        )
    return {**stored, "sha256": sha}, True


def finish_run(
    project: Project,
    rt: ProjectRuntime,
    run: dict,
    client_manifest: dict | None = None,
    client_cameras: dict | None = None,
) -> None:
    manifest = build_manifest(project, run, client_manifest or {})
    cameras = build_cameras(project, run["id"], client_cameras or {})
    project.end_run(run["id"], manifest, cameras)
    project.write_images_json(run["id"])
    project.log(f"ended run {run['id']}")
    rt.submit_end(run["id"])


def close_taken_run(project: Project, run_id: str) -> None:
    """Ends a run made for photographs taken in: nothing captures it and no preview waits."""
    run = project.run(run_id)
    project.end_run(run_id, build_manifest(project, run, {}), build_cameras(project, run_id, {}))
    project.write_images_json(run_id)


class SpoolOnCatalog:
    """Python's temporary folder for this process, kept on the open catalog's disk: a multipart
    body is spooled there before its handler runs, and the system's may be a RAM disk."""

    def __init__(self, root: Callable[[], Path], held: Callable[[Path], bool]) -> None:
        self._root, self._held = root, held
        self._lock = threading.Lock()
        self._cleaned: set[Path] = set()
        self._users = 0  # each listener serving the app starts and stops it
        self._before: str | None = None

    def start(self) -> None:
        with self._lock:
            if not self._users:
                self._before = tempfile.tempdir
            self._users += 1
        self.point()

    def stop(self) -> None:
        with self._lock:
            self._users -= 1
            if not self._users:
                tempfile.tempdir = self._before

    def point(self) -> None:
        with self._lock:
            if not self._users:
                return
            root = self._root()
            if self._held(root):  # it is being moved: nothing may be written in it
                tempfile.tempdir = self._before
                return
            try:
                shared = layout.of_catalog(root)
                folder = shared.where(".uploads/tmp")
                if not root.is_dir():  # its disk is out: the routes answer 503
                    raise FileNotFoundError(root)
                shared.require("caches", write=True)
                if folder not in self._cleaned:
                    shutil.rmtree(folder, ignore_errors=True)  # a killed Studio's leftovers
                    self._cleaned.add(folder)
                folder.mkdir(parents=True, exist_ok=True)
                tempfile.tempdir = str(folder)
            except (OSError, LocationError):
                log.warning("uploads cannot spool under %s", root, exc_info=True)
                tempfile.tempdir = self._before


class SpoolGuard:
    """Re-points the folder before an upload is parsed, in case it was emptied meanwhile."""

    def __init__(self, app, spool: SpoolOnCatalog) -> None:
        self.app, self.spool = app, spool

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] == "http" and any(
            k == b"content-type" and v.startswith(b"multipart/") for k, v in scope["headers"]
        ):
            self.spool.point()
        await self.app(scope, receive, send)


class OpenStore:
    """The open catalog's ProjectStore: what the routes hold, so a switch is one assignment."""

    def __init__(self, current: ProjectStore) -> None:
        self.current = current

    def __getattr__(self, name: str):
        return getattr(self.current, name)


def end_streams_on_stop(*buses: EventBus) -> None:
    """An event stream never ends by itself, and the server waits for it before it runs the
    app's own shutdown: the streams end on the signal that stops the server."""
    if threading.current_thread() is not threading.main_thread():
        return
    loop = asyncio.get_running_loop()

    def end() -> None:
        for bus in buses:
            bus.close()

    for sig in (signal.SIGINT, signal.SIGTERM):
        before = signal.getsignal(sig)
        if not callable(before):
            continue

        def stop(number, frame, before=before) -> None:
            loop.call_soon_threadsafe(end)  # not from the handler: a bus has a lock
            before(number, frame)

        signal.signal(sig, stop)


def create_app(  # noqa: C901 - a route table in one closure over the app's state
    preview_factory: PreviewFactory | None = None,
    projects_dir: Path | None = None,
    launch_token: str | None = None,
    server_client_factory: ClientFactory | None = None,
    poll_interval_s: float = 1.0,
    clock: Callable[[], float] = time.time,
    studio_name: str | None = None,
    bind_host: str = "127.0.0.1",
    port: int | None = None,
    ui_dir: Path | None = None,
    source_roots: list[Path] | None = None,
    import_from: list[Path] | None = None,
    tls: TlsIdentity | None = None,
    hosts: Callable[[], list[str]] | None = None,
    agent_dist: Path | None = None,
    home: Path | None = None,
    move_checkpoint: Callable[[str, str], None] | None = None,
    login_links: bool = False,
    network_port: int | None = None,
    own_cert: OwnCertificate | None = None,
    local_compute: bool = False,
) -> FastAPI:
    roots = default_source_roots() if source_roots is None else source_roots
    catalogs = Catalogs(home or studio_home())

    def recce_folders() -> list[Path]:
        found = [c.path for c in catalogs.all()]
        for catalog in list(found):
            with suppress(LocationError):  # an unreadable catalog.json: its routes say so
                found += [tree.path for tree in layout.trees(catalog)]
        return [catalogs.home, *found]

    catalogs.repair(projects_dir)  # before anything reads the list
    places = Places(roots, import_from or [], recce_folders)
    quiet = Quiet()
    moves = Moves(catalogs, places, quiet, projects_dir, move_checkpoint)
    moves.recover()  # before any catalog is opened
    store = OpenStore(ProjectStore(catalogs.start(projects_dir).path, create=False))
    moves.adopt_moves()
    presets = develop_api.PresetStore(catalogs.home)
    workflows = wf.WorkflowStore(catalogs.home, presets=presets.own_ids)
    # A hostile file must not take the Studio with it.
    decode.isolate(scratch=catalogs.home / "decode")
    auth = Auth(catalogs.home / "tokens.json", launch_token, clock)
    bus = EventBus()
    factory = preview_factory or default_preview_factory

    def pinned_factory(server: str, token: str) -> httpx.Client:
        entry = servers.find(catalogs.home, server)
        if entry is None:
            raise servers.LinkError(f"{server} is not a server this Studio is linked to")
        return default_client_factory(entry["server"], token, entry["pin"])

    client_factory = server_client_factory or pinned_factory
    links = servers_api.Links(catalogs.home, client_factory)
    name = studio_name or socket.gethostname()
    compute = LocalCompute(catalogs.home, name) if local_compute else None
    scheme = "https" if tls else "http"
    fingerprint = tls.pin if tls else None
    phone_hosts_now = hosts or cached(lambda: default_hosts(bind_host))
    # The port of the listener phones reach, where it differs from the loopback one.
    phone_port = network_port or port

    def offered_hosts() -> list[str]:
        found = phone_hosts_now()
        mine = phone_address.local_name(socket.gethostname()) if bind_host in ANY_HOSTS else None
        return [*found, mine] if mine and mine not in found else found

    def public_entry() -> tuple[phone_address.Address, int] | None:
        return (own_cert.public(), own_cert.port) if own_cert else None

    notices = Notices(catalogs.home, clock)
    servers.entries(catalogs.home)  # a list that cannot be read is moved aside now
    home_files.check(catalogs.home, notices)
    # By project folder, not id: two catalogs may hold copies of one project.
    runtimes: dict[str, ProjectRuntime] = {}
    runtimes_lock = threading.Lock()
    previews_shut = threading.Event()  # set under runtimes_lock: none is opened after it
    # Held while the open catalog changes and while work that pins it starts.
    switch_lock = threading.RLock()
    # The catalogs this Studio imports into, and whether it is shutting down.
    locks = pending.Locks()
    # Apart from the imports' lock, and let go when no run is open: capture is over then.
    writers = pending.Locks(pending.CAPTURE)
    closing = threading.Event()
    # The threads importing now; `killed` is a test's stand-in for a process that is gone.
    imports: list[threading.Thread] = []
    killed = threading.Event()
    # (project, run) still open when its catalog was left: a capture finishes where it started.
    carried: dict[tuple[str, str], Path] = {}
    studio_bus = EventBus()
    programs = programs_api.Programs(catalogs.home, links, studio_bus.publish)
    # The catalog folders an archive is being imported into.
    archiving: list[Path] = []
    backups = backup_api.Backups(catalogs.home)
    spool = SpoolOnCatalog(lambda: store.root, lambda root: quiet.blocked(root) is not None)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        shape_work.open()
        spool.start()
        closing.clear()
        previews_shut.clear()
        end_streams_on_stop(bus, studio_bus)
        if compute:
            compute.start()
        try:
            yield
        finally:
            closing.set()
            await run_in_threadpool(programs.close)
            if compute:  # first: a pass is handed back while there is time
                await run_in_threadpool(compute.stop)
            await run_in_threadpool(coaching.close)
            await run_in_threadpool(shape_work.close)  # before its catalog is let go of
            await run_in_threadpool(leave_catalogs)
            await run_in_threadpool(shut_previews)
            spool.stop()

    def shut_previews() -> None:
        """Every open project's preview is shut: its surface is let go of, and a Studio started
        again in this process opens its projects anew."""
        with runtimes_lock:
            previews_shut.set()
            open_now = list(runtimes.values())
            runtimes.clear()
        # Side by side: each may wait PREVIEW_S, and the stop allows that once.
        threads = [threading.Thread(target=rt.shutdown, daemon=True) for rt in open_now]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

    def importing_still() -> bool:
        me = threading.current_thread()
        return any(t.is_alive() and t is not me for t in list(imports))

    def leave_catalogs() -> None:
        """Waits for the imports that are running, as long as a shutdown may. A catalog is let
        go only when none writes into it: else the lock stays until the import ends, or the
        process does, and no second Studio takes up what this one is still doing."""
        if killed.is_set():
            return
        deadline = time.monotonic() + SHUTDOWN_WAIT_S
        for thread in list(imports):
            thread.join(max(deadline - time.monotonic(), 0))
        if not importing_still():
            locks.release()
        writers.release()

    def start_import(name: str, args: tuple) -> None:
        thread = threading.Thread(target=_import_thread, args=args, name=name, daemon=True)
        thread.project = args[0]  # for recon.service.activity
        imports[:] = [t for t in imports if t.is_alive()]
        imports.append(thread)
        thread.start()

    shape_work = shape_jobs.Work()
    app = FastAPI(title="Recce Studio engine", version=__version__, lifespan=lifespan)
    app.state.places = places
    app.add_middleware(SpoolGuard, spool=spool)
    traffic = activity.Traffic()
    app.add_middleware(activity.Watched, traffic=traffic)  # inside the gate: only what it let in
    tickets, exports = downloads.Tickets(), downloads.Exports()
    # Added last, so it is first: nothing is read of a request it refuses.
    app.add_middleware(
        Gate,
        api=app,
        auth=auth,
        catalog_root=lambda: store.root,
        quiet=quiet,
        unfinished=moves.unfinished_in,
        answers_for=lambda params: answers_for(params),
        also_public=frozenset([LOGIN_ROUTE] if login_links else []),
    )
    app.add_middleware(downloads.TicketGate, tickets=tickets)  # outside the gate

    @app.exception_handler(RequestValidationError)
    async def unreadable(_: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse({"detail": errors_without_input(exc.errors())}, 422)

    @app.exception_handler(UnsafeNameError)
    async def unsafe_name(_: Request, exc: UnsafeNameError) -> JSONResponse:
        log.warning("refused a name or a stored path: %s", exc)
        return JSONResponse({"detail": "no such file in the project"}, 404)

    def cannot_read(request: Request, detail: str) -> JSONResponse:
        # A phone tries a 503 again; what a 4xx refuses it drops.
        sends = request.method == "POST" and ("/runs" in request.url.path
                                              or "/uploads" in request.url.path)  # fmt: skip
        headers = {"Retry-After": "60"} if sends else None
        return JSONResponse({"detail": detail}, 503 if sends else 409, headers)

    @app.exception_handler(DamagedProjectError)
    async def damaged_project(request: Request, exc: DamagedProjectError) -> JSONResponse:
        return cannot_read(request, str(exc))

    @app.exception_handler(sqlite3.DatabaseError)
    async def database_fault(request: Request, exc: sqlite3.DatabaseError) -> JSONResponse:
        log.error("%s %s: %s", request.method, request.url.path, exc)
        if "disk is full" in str(exc):
            return JSONResponse({"detail": "the Studio's disk is full"}, 507)
        return cannot_read(request, f"a catalog cannot be read or written: {exc}")

    @app.exception_handler(UploadRoomError)
    async def no_room(_: Request, exc: UploadRoomError) -> JSONResponse:
        return JSONResponse(exc.said, exc.status_code)

    @app.exception_handler(LocationError)
    async def not_connected(_: Request, exc: LocationError) -> JSONResponse:
        # 503, not a 4xx: the phone drops what a 4xx refuses, and this ends with the disk back.
        return JSONResponse({"detail": str(exc)}, 503)

    @app.exception_handler(limits.LimitError)
    async def over_limit(_: Request, exc: limits.LimitError) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, 422)

    app.state.auth = auth
    app.state.store = store
    app.state.catalogs = catalogs
    app.state.moves = moves

    def workflow_record(workflow_id: str) -> dict | None:
        try:
            return workflows.get(workflow_id)
        except wf.WorkflowError:
            return None

    def runtime(project: Project) -> ProjectRuntime:
        key = str(project.path)
        with runtimes_lock:
            if key not in runtimes:
                # A preview opened now would never be shut (tests/service/test_stop_releases_*).
                if previews_shut.is_set():
                    raise HTTPException(
                        503, "the Studio is stopping: try again", headers={"Retry-After": "10"}
                    )
                runtimes[key] = ProjectRuntime(project, factory, bus, workflow_record)
            return runtimes[key]

    def drain(project_id: str) -> None:
        """Wait until every queued photograph has been through the preview (tests, full pass)."""
        runtime(project_of(project_id)).drain()

    app.state.drain = drain
    # What the system does to a killed Studio, for the tests that leave one frozen.
    app.state.die = lambda: (killed.set(), closing.set(), locks.end(), writers.end())
    app.state.runtime = runtime
    app.state.runtimes = runtimes
    app.state.bus = bus

    def bearer(request: Request) -> str | None:
        # Never from the query string: a token in a URL ends up in logs and browser history.
        header = request.headers.get("authorization", "")
        if header.lower().startswith("bearer "):
            return header[7:].strip()
        return None

    def phone_of(request: Request) -> str | None:
        """The pairing's id, as `auth.pairings` lists it; None for the Studio itself."""
        token = bearer(request)
        if auth.is_launch(token):
            return None
        return hashlib.sha256(str(token).encode()).hexdigest()[:12]

    def require_auth(request: Request) -> None:
        if not auth.valid(bearer(request)):
            raise HTTPException(
                401, "bearer token required", headers={"WWW-Authenticate": "Bearer"}
            )

    def require_owner(request: Request) -> None:
        if not auth.is_launch(bearer(request)):
            raise HTTPException(403, "only the Studio itself changes catalogs")

    def require_studio(request: Request) -> None:
        """The other routes a paired phone is refused (the table in recon.service.auth)."""
        if not auth.is_launch(bearer(request)):
            raise HTTPException(403, "only the Studio itself may do this")

    owner = [Depends(require_studio)]

    def require_folder() -> None:
        # 503, not a 4xx: the phone drops what a 4xx refuses, and this ends when the disk is back.
        if not store.root.is_dir():
            raise HTTPException(
                503, f"{catalogs.open.name}: its folder is not there: connect the disk"
            )

    def project_of(project_id: str) -> Project:
        try:
            return store.get(project_id)
        except DamagedProjectError:
            raise  # there, and it cannot be opened: not "no such project"
        except ProjectError as exc:
            require_folder()
            raise HTTPException(404, str(exc)) from exc

    def capture_project(project_id: str, run_id: str) -> Project:
        left = carried.get((project_id, run_id))
        if left is not None and is_project(left):
            return Project(left)
        return project_of(project_id)

    def open_catalog_id() -> dict:
        found = catalogs.open
        return {"id": found.id, "name": found.name}

    def run_of(project: Project, run_id: str) -> dict:
        try:
            return project.run(run_id)
        except ProjectError as exc:
            raise HTTPException(404, str(exc)) from exc

    api = APIRouter(prefix="/api/v1")
    protected = APIRouter(dependencies=[Depends(require_auth)])

    def agreed() -> dict:
        """What a phone app reads to know whether it and this Studio understand each other."""
        return {"api": gate_mod.PHONE_API, "min_app_api": gate_mod.MIN_APP_API}

    @api.get("/health")
    def health() -> dict:
        return {"ok": True, "version": __version__} | agreed()

    def pairing_answer(request: Request, code: str) -> dict:
        used_port = phone_port or request.url.port or 80
        found = phone_address.entries(offered_hosts(), used_port, public_entry())
        host_ports = [phone_address.host_port(a.host, p) for a, p in found]
        usable = [
            f"{scheme}://{h}"
            for h, (a, _) in zip(host_ports, found, strict=True)
            if a.works and not a.untried
        ]
        return {
            "code": code,
            "expires_in_s": CODE_TTL_S,
            "addresses": [f"{scheme}://{a}" for a in host_ports],
            "usable_addresses": usable if scheme == "https" else [],
            "fingerprint": fingerprint,
            "scheme": scheme,
            "studio_name": name,
            "pair_url": build_pair_url(code, name, fingerprint, host_ports),
            "catalog": open_catalog_id(),
        }

    @protected.post("/pairing/start", dependencies=owner)
    def pairing_start(request: Request) -> dict:
        return pairing_answer(request, auth.start_pairing())

    @protected.get("/pairing/qr", dependencies=owner)
    def pairing_qr(request: Request) -> Response:
        """The QR of the live pairing code; starts one when none is live."""
        code = auth.current_code() or auth.start_pairing()
        svg = qr_svg(pairing_answer(request, code)["pair_url"])
        return Response(svg, media_type="image/svg+xml", headers={"Cache-Control": "no-store"})

    @protected.get("/pairing/addresses", dependencies=owner)
    def pairing_addresses(request: Request) -> dict:
        warnings = own_cert.warnings() if own_cert else []
        return phone_address.reach(
            offered_hosts(),
            scheme,
            phone_port or request.url.port or 80,
            loopback_only=is_loopback_host(bind_host),
            public=public_entry(),
        ) | {"warnings": warnings}

    @protected.get("/pairings", dependencies=owner)
    def pairing_list() -> dict:
        return {"pairings": auth.pairings()}

    @protected.delete("/pairings/{pairing_id}", dependencies=owner)
    def pairing_remove(pairing_id: str) -> dict:
        if not auth.remove(pairing_id):
            raise HTTPException(404, "no such paired phone")
        return {"removed": pairing_id}

    class LoginBody(BaseModel):
        code: str

    def browser_login(body: LoginBody, request: Request) -> dict:
        """The one-time code of a login link for the Studio's token. From another computer only
        where the Studio was started for the network."""
        client = request.client.host if request.client else ""
        if is_loopback_host(bind_host) and not is_loopback_host(client):
            raise HTTPException(403, "sign in from the Studio's own computer")
        if not launch_token or not login.redeem(catalogs.home, body.code):
            raise HTTPException(403, "this link has been used or has expired: make a new one")
        return {"token": launch_token}

    if login_links:
        api.post("/login")(browser_login)

    @api.post("/pair")
    def pair(body: PairBody, request: Request):
        try:
            source = request.client.host if request.client else ""
            token = auth.pair(body.code, body.client_name, source)
        except PairingLockedError:
            return JSONResponse({"detail": "too many wrong codes; wait a minute"}, 429)
        if token is None:
            raise HTTPException(403, "the code is wrong, expired or already used")
        return {
            "token": token,
            "studio_name": name,
            "fingerprint": fingerprint,
            "scheme": scheme,
            "catalog": open_catalog_id(),
        } | agreed()

    @protected.get("/projects")
    def list_projects(request: Request) -> list[dict]:
        projects, damaged = store.survey()
        rows = []
        for project in projects:
            try:
                rows.append(_described(workflows, project.summary()))
            except sqlite3.DatabaseError as exc:  # damaged since it was opened
                log.warning("%s cannot be read: %s", project.path, exc)
                why = "its catalog cannot be read: restore its folder from a backup"
                damaged.append(DamagedProjectError(why, project.path, project.name, project.id))
        if phone_of(request):  # the app reads every row as a project it can capture into
            return rows
        return rows + [_damaged_row(fault) for fault in damaged]

    def receiving(project: Project) -> set[str]:
        """The runs a photograph arrived for lately. Held in memory: after a restart no open run
        is said to receive until one does."""
        return {run for pid, run in traffic.captured(activity.CAPTURE_S) if pid == project.id}

    @protected.get("/projects/{project_id}")
    def project_detail(project_id: str) -> dict:
        project = project_of(project_id)
        detail = project.detail()
        lately = receiving(project)
        for row in detail["runs"]:
            if row["ended_at"] is None:
                row["receiving"] = row["run_id"] in lately
        if lost := forgotten.lost_of(project):
            detail["lost"] = lost
        if (rt := runtimes.get(str(project.path))) is not None:
            detail["preview_stale"] = rt.stale(library.rejected_keys(project))
        else:
            detail["preview_stale"] = False
        # No runtime is made for a look at a project: without one the kept preview is read.
        live = rt.snapshot if rt is not None else None
        detail["scale"] = measure_api.Scales(project, live).answer()
        if strays := stray.standing(project):
            detail["strays"] = strays
        return _described(workflows, detail)

    # The catalog (owner, 2026-12-24): rename, tag, archive, delete, export and import.

    class ProjectEdit(BaseModel):
        name: str | None = None
        tags: list[str] | None = None
        archived: bool | None = None
        workflow: WorkflowRef | None = None
        protected: bool | None = None

    @protected.patch("/projects/{project_id}", dependencies=owner)
    def project_edit(project_id: str, body: ProjectEdit) -> dict:
        project = project_of(project_id)
        chosen = _chosen(workflows, body.workflow)
        try:
            project.update_meta(body.name, body.tags, body.archived, chosen, body.protected)
        except ProjectError as exc:
            raise HTTPException(422, str(exc)) from exc
        return _described(workflows, project.summary())

    def cancel_lapsed_jobs(project: Project) -> None:
        for job in project.jobs():
            if jobs_mod.lapse_note(project, job["job_id"]) is None:
                continue
            link = servers.find(catalogs.home, job["server"])
            threading.Thread(
                target=jobs_mod.cancel_lapsed,
                args=(project.server_job(job["job_id"]), link, client_factory),
                daemon=True,
            ).start()

    @protected.delete("/projects/{project_id}", dependencies=owner)
    def project_delete(project_id: str, confirm: str = "") -> dict:
        project = project_of(project_id)
        if project.protected:
            raise HTTPException(409, PROTECTED)
        if confirm != project.name:
            raise HTTPException(409, "confirm with the project's exact name")
        if project.running_job():
            raise HTTPException(409, "a full pass is running for this project")
        hold_catalog(project.path.parent)
        with switch_lock:  # no import starts while the folder moves
            live = runtimes.get(str(project.path))
            if live is not None and live.import_lock.locked():
                raise HTTPException(409, "an import is running for this project: let it end")
            if pending.of_project(project):
                raise HTTPException(
                    409,
                    "an import of this project did not finish: finish it in Settings, or put it"
                    " aside there, first",
                )
            with runtimes_lock:
                rt = runtimes.pop(str(project.path), None)
            if rt is not None:
                rt.shutdown()
            # Nothing looks at a deleted project: its lapsed jobs are cancelled now.
            cancel_lapsed_jobs(project)
            try:
                moved = ProjectStore(project.path.parent).remove(project.id)
            except ProtectedError as exc:  # switched on while this was under way
                raise HTTPException(409, str(exc)) from exc
        return {"deleted": project.id, "kept_in": str(moved)}

    # Scale markers to print (recon.markers): each sheet a fresh pair of IDs, so sheets in one
    # scene never share an ID; 25 sheets before the 4x4 dictionary's 50 IDs run out.
    @protected.get("/markers/sheet.pdf")
    def marker_sheet(first: int | None = None) -> Response:
        if first is None:
            counter = catalogs.home / "marker-sheets"
            counter.parent.mkdir(parents=True, exist_ok=True)
            used = int(counter.read_text() or 0) if counter.is_file() else 0
            first = (2 * used) % 50
            counter.write_text(str(used + 1))
        if first < 0 or first > 48 or first % 2:
            raise HTTPException(422, "first must be an even ID from 0 to 48")
        return Response(
            markers.sheet_pdf(first),
            media_type="application/pdf",
            headers={"Content-Disposition": f'inline; filename="recce-markers-{first}.pdf"'},
        )

    # The project's picture: the Studio takes it from the 3D view once a model is on screen.
    thumbnail_max = 2 << 20

    @protected.put("/projects/{project_id}/thumbnail", dependencies=owner)
    async def thumbnail_put(
        project_id: str, request: Request, pinned: bool = False, of: str = ""
    ) -> dict:
        """`of=preview`: the view shows no product, and does not replace a picture where a
        pass of the project has one."""
        project = project_of(project_id)
        body = bytearray()
        async for chunk in request.stream():
            body += chunk
            if len(body) > thumbnail_max:
                break
        if not body.startswith(b"\xff\xd8") or len(body) > thumbnail_max:
            raise HTTPException(422, "a JPEG of at most 2 MB")
        if of == "preview" and project.card_path.is_file() and placement.holds_products(project):
            raise HTTPException(409, "the project's picture shows a product: it stays")
        try:
            await run_in_threadpool(project.set_thumbnail, bytes(body), pinned)
        except ProjectError as exc:
            raise HTTPException(409, str(exc)) from exc
        return {"thumbnail": project.thumbnail_at(), "picture_pinned": project.picture_pinned}

    @protected.delete("/projects/{project_id}/thumbnail", dependencies=owner)
    def thumbnail_delete(project_id: str) -> dict:
        project = project_of(project_id)
        project.clear_thumbnail()
        return {"thumbnail": None, "picture_pinned": False}

    @protected.get("/projects/{project_id}/thumbnail")
    def thumbnail_get(project_id: str) -> FileResponse:
        project = project_of(project_id)
        path = project.card_path
        if not path.is_file():
            raise HTTPException(404, "no picture yet")
        return FileResponse(path, media_type="image/jpeg")

    # The model for other tools and for a printer (recon.export): a zip of the asked formats.
    model_files = {
        "mesh_textured": "mesh_textured.glb",
        "mesh_dense": "mesh_dense.glb",
        "mesh": "mesh.glb",
    }

    def measured(request: Request, project: Project, rec: str) -> str | None:
        """What was measured on the pass, with the owner's export alone."""
        return None if phone_of(request) else shapes_api.table(shapes_of(project), rec)

    @protected.get("/projects/{project_id}/model-export")
    def model_export(
        request: Request,
        project_id: str,
        formats: str = "obj",
        product: str | None = None,
        size_mm: float = 150.0,
        fill: str = "shell",
        wall_mm: float = 2.0,
        base: bool = True,
        bed_mm: str | None = None,
        scale_ratio: int | None = Query(None, ge=1, le=10_000),
        prepare: bool = False,
    ) -> Response:
        project = project_of(project_id)
        rec = project.latest_reconstruction("full", status="done")
        if rec is None:
            raise HTTPException(409, "an export needs a finished full pass")
        project.layout.require("results")
        products = rec / "products"
        names = [product] if product else list(model_files)
        source = next(
            (products / model_files[n] for n in names
             if n in model_files and (products / model_files[n]).is_file()),
            None,
        )  # fmt: skip
        if source is None:
            none = "this full pass has no mesh to export: add a dense mesh to it first"
            held = any((products / n).is_file() for n in model_files.values())
            raise HTTPException(404, "this full pass holds no such model" if held else none)
        asked = [f for f in formats.split(",") if f]
        known = (*model_export_mod.PLAIN, *model_export_mod.PRINT, "points")
        if not asked or any(f not in known for f in asked):
            raise HTTPException(422, f"formats: {', '.join(known)}")
        cloud = products / "points.ply" if "points" in asked else None
        if cloud is not None and not cloud.is_file():
            raise HTTPException(404, "this full pass holds no point cloud")
        _check_print(fill, size_mm, wall_mm)
        bed = _print_bed(bed_mm)
        if scale_ratio is not None:
            _check_one_frame(rec, source.name, cloud is not None)
        mm_per_unit = None if scale_ratio is None else _mm_per_unit(project, rec.name, scale_ratio)
        spec = model_export_mod.PrintSpec(
            size_mm=size_mm,
            base=base,
            bed_mm=bed,
            fill=fill,
            wall_mm=wall_mm,
            mm_per_unit=mm_per_unit,
            scale_ratio=scale_ratio,
        )
        try:
            said = None
            if cloud is not None:
                unit = "model units" if mm_per_unit is None else f"millimetres at 1:{scale_ratio}"
                said = {"points": {"count": pointcloud.header(cloud).count, "unit": unit}}
            meshes = [f for f in asked if f != "points"]
            placing = None
            if phone_of(request) is None:  # where the survey is stays with the Studio's owner
                kind = source.stem
                placing = check_points.export_placement(project, rec.name, mm_per_unit, kind)
            data, report = model_export_mod.export(
                source,
                project.path.name,
                meshes,
                spec,
                also=said,
                placement=placing,
                table=measured(request, project, rec.name),
            )
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        refused = (report.get("print") or {}).get("error")
        if refused and not any(f in (*model_export_mod.PLAIN, "points") for f in asked):
            raise HTTPException(422, f"no print file was made: {refused}")
        write = partial(_write_model, data, cloud, project.path.name, mm_per_unit)
        out = exports.make(project.path.parent, write)
        project.log(f"exported the model ({', '.join(asked)}): {json.dumps(report.get('print'))}")
        return exports.model(out, project, report, prepare)

    @protected.get("/projects/{project_id}/model-export/{key}")
    def model_export_file(project_id: str, key: str) -> FileResponse:
        found = exports.fetch(key, project_of(project_id).id)
        if found is None:
            raise HTTPException(404, "that export is no longer here: make it again")
        return found

    class DownloadBody(BaseModel):
        path: str

    @protected.post("/downloads")
    def download_ticket(body: DownloadBody, request: Request) -> dict:
        """An address the browser can fetch by itself, once, in place of the token."""
        address = tickets.issue(body.path, request.headers["authorization"])
        if address is None:
            raise HTTPException(422, "path: not something that is downloaded this way")
        return {"url": address}

    @protected.get("/projects/{project_id}/export", dependencies=owner)
    def project_export(project_id: str, results: bool = True, prepare: bool = False) -> Response:
        project = project_of(project_id)
        out, lost = exports.new(project.path.parent), []
        try:
            store_ = ProjectStore(project.path.parent)
            store_.export(project.id, out, results=results, missing=lost)
        except ProjectError as exc:
            exports.drop(out)
            raise HTTPException(409, str(exc)) from exc
        except BaseException:
            exports.drop(out)
            raise
        name, headers = f"{project.path.name}.recce.zip", {"X-Recce-Missing": str(len(lost))}
        if not prepare:
            return exports.send(out, name, headers=headers)
        # The browser is told what is missing before it saves the file.
        key = exports.prepare(out, name, project.id, headers)
        files = [entry["file"] for entry in lost[:MISSING_NAMED]]
        path = f"/projects/{project.id}/export/{key}"
        return JSONResponse({"missing": len(lost), "files": files, "download": path})

    @protected.get("/projects/{project_id}/export/{key}", dependencies=owner)
    def project_export_file(project_id: str, key: str) -> FileResponse:
        found = exports.fetch(key, project_of(project_id).id)
        if found is None:
            raise HTTPException(404, "that export is no longer here: make it again")
        return found

    @protected.post("/projects/import-archive", dependencies=owner)
    def project_import(file: UploadFile = File(...)) -> dict:  # noqa: B008
        into = archive_begins()
        try:
            shared = layout.of_catalog(into.root)
            shared.require("caches", write=True)
            tmp = shared.where(f".exports/upload-{new_id('imp')}.zip")
            tmp.parent.mkdir(parents=True, exist_ok=True)
            try:
                try:
                    with tmp.open("wb") as out:
                        shutil.copyfileobj(file.file, out, 1 << 20)
                    project = into.import_archive(tmp)
                except (ProjectError, zipfile.BadZipFile) as exc:
                    raise HTTPException(422, str(exc)) from exc
                except OSError as exc:
                    if exc.errno != errno.ENOSPC:
                        raise
                    raise HTTPException(507, "the Studio's disk is full") from exc
            finally:
                tmp.unlink(missing_ok=True)
        finally:
            archiving.remove(into.root)
        return _described(workflows, project.summary())

    def archive_begins() -> ProjectStore:
        with switch_lock:
            require_folder()
            into = store.current  # the catalog open when the archive was sent
            archiving.append(into.root)
            return into

    @protected.post("/projects")
    def create_project(body: ProjectBody) -> dict:
        chosen = _chosen(workflows, body.workflow)
        require_folder()
        try:
            return {"id": store.create(body.name, chosen).id}
        except ProjectError as exc:
            raise HTTPException(422, str(exc)) from exc

    @protected.post("/projects/{project_id}/runs")
    def create_run(project_id: str, body: RunBody, request: Request) -> dict:
        # A run made while the catalog changes would be missed by the switch's list of open runs.
        with switch_lock:
            hold_writing(project_of(project_id).path.parent)
            made = start_run(project_id, body)
            if phone := phone_of(request):
                with project_of(project_id).db() as conn:
                    sql = "update runs set notes = ? where id = ?"
                    conn.execute(sql, (empty_runs.made_by(phone), made["run_id"]))
            return made

    def start_run(project_id: str, body: RunBody) -> dict:
        project = project_of(project_id)
        if body.kind != "capture_set":
            raise HTTPException(422, "only kind 'capture_set' is supported")
        try:
            header = client_json.run_header(body.manifest)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        if "pose_convention" in header:
            try:
                header["pose_convention"] = normalize_convention(header["pose_convention"])
            except (TypeError, AttributeError, cs.CaptureSetError) as exc:
                raise HTTPException(422, f"pose_convention: {exc}") from exc
        rt = runtime(project)  # before the run is made: a Studio that is stopping makes none
        run_id = project.create_run(body.kind, body.device, header)
        conv = header.get("pose_convention")
        project.log(
            f"started run {run_id}; poses are converted on arrival from {conv} to"
            " camera_to_world, OpenCV axes, z up"
            if conv
            else f"started run {run_id}; no pose convention declared, poses are refused",
            client=body.device,
        )
        rt.submit_start(run_id, header)
        return {"run_id": run_id, "catalog": open_catalog_id()}

    def _room_for(
        project: Project, run_id: str, size: int, request: Request
    ) -> Callable[[], UploadRoomError]:
        """Refuses a capture's file that would leave the disk under the reserve: the catalog's
        database is on it. What is answered when it fills all the same."""
        token = str(bearer(request))

        def full() -> UploadRoomError:
            sender = hashlib.sha256(token.encode()).hexdigest()
            return holding(sender, Path(), auth.is_launch(token), "photograph")

        for folder in (project.path, project.originals_dir(run_id)):
            while not folder.is_dir():
                folder = folder.parent
            if shutil.disk_usage(folder).free - size < limits.FREE_RESERVE_BYTES:
                raise full()
        return full

    @protected.post("/projects/{project_id}/runs/{run_id}/photos", status_code=202)
    def upload_photo(
        project_id: str,
        run_id: str,
        request: Request,
        image: UploadFile = File(...),  # noqa: B008
        meta: str = Form(...),
        depth: UploadFile | None = File(None),  # noqa: B008
        confidence: UploadFile | None = File(None),  # noqa: B008
    ) -> dict:
        project = capture_project(project_id, run_id)
        hold_writing(project.path.parent)
        run = run_of(project, run_id)
        if run["ended_at"]:
            raise HTTPException(409, "the run has ended")
        parts = read_parts(image=image, depth=depth, confidence=confidence)
        hashes = {role: hashlib.sha256(data).hexdigest() for role, data in parts.items()}
        full = _room_for(project, run_id, sum(len(data) for data in parts.values()), request)
        rt = runtime(project)
        try:
            said = parse_meta(meta)
            statuses = integrity.check_declared(said, parts, hashes)
            up = parse_upload(said, parts, hashes["image"], run["pose_convention"])
            with project.first_photographs():
                photo, new = store_upload(project, rt, run_id, up[0], up, statuses=statuses)
                # Once it is stored, so that a refused one settles nothing; before the preview
                # has it.
                captured = "depth" in parts or run["pose_convention"] is not None
                name = image.filename or ""
                if wf.choose_first(project, workflows, [name], captured):
                    rt.follow_workflow()
        except OSError as exc:
            if exc.errno != errno.ENOSPC:
                raise
            raise full() from exc
        except sqlite3.OperationalError as exc:
            if "disk is full" not in str(exc):
                raise
            raise full() from exc
        except HTTPException as exc:
            if 400 <= exc.status_code < 500:
                suffix = sniff_format(parts["image"])
                integrity.record_refused(project, run_id, meta, suffix, parts, hashes, exc)
            raise
        if not new:
            statuses = dict.fromkeys(parts, "duplicate")
        else:
            rt.publish("photo_received", {"photo_id": photo["photo_id"]})
            rt.submit_photo(photo["path"], photo["record"], run_id, run["pose_convention"])
        # As verified as its weakest file.
        status = "verified" if set(statuses.values()) == {"verified"} else "unverified"
        return {
            "photo_id": photo["photo_id"],
            "sha256": photo["sha256"],
            "status": status if new else "duplicate",
            "files": integrity.answer_files(parts, hashes, statuses),
        }

    def drop_if_empty(project: Project, run_id: str, listed: object) -> dict | None:
        """A run ended with nothing in it, and nothing `listed` as sent, is removed."""
        rt = runtime(project)
        if listed or not rt.import_lock.acquire(blocking=False):
            return None
        try:
            with rt.upload_lock:
                if empty_runs.why_kept(project, run_id) or pending.waits_for(project, run_id):
                    return None
                answer = {"ok": True, "removed": True}
                answer["inventory"] = integrity.ended_inventory(project, run_id)
                empty_runs.remove(project, run_id)
        finally:
            rt.import_lock.release()
        rt.drop_run(run_id)
        return answer

    def hold_writing(catalog: Path) -> None:
        """One instance writes a catalog's captures at a time: two would give one index twice."""
        if not writers.hold(catalog):
            raise HTTPException(
                503,
                "another Studio is capturing into this catalog: end its run first",
                headers={"Retry-After": "30"},
            )

    def let_writing_go(catalog: Path) -> None:
        if not any(p.open_runs() for p in ProjectStore(catalog, create=False).list()):
            writers.release(catalog)

    def _may_end(run: dict, phone: str | None) -> None:
        """A run with no maker on record, one from before that was kept, is any phone's to end."""
        maker = str(run["notes"] or "")
        if (
            phone
            and maker.startswith(empty_runs.made_by(""))
            and maker != empty_runs.made_by(phone)
        ):
            why = "this phone did not start the run: only the Studio or its phone ends it"
            raise HTTPException(409, why)

    @protected.post("/projects/{project_id}/runs/{run_id}/end")
    def end_run(
        project_id: str, run_id: str, request: Request, body: EndBody | None = None
    ) -> dict:
        project = capture_project(project_id, run_id)
        hold_writing(project.path.parent)
        try:
            return ending(project, run_id, request, body)
        finally:
            let_writing_go(project.path.parent)

    def ending(project: Project, run_id: str, request: Request, body: EndBody | None) -> dict:
        if empty_runs.was_removed(project, run_id):
            return {"ok": True, "removed": True}
        run = run_of(project, run_id)
        _may_end(run, phone_of(request))
        if run["ended_at"]:
            return {"ok": True, "inventory": integrity.ended_inventory(project, run_id)}
        # What the Studio's page knows of a run is seconds old: a phone's run that is receiving
        # is not ended under it. The phone itself is never refused this way.
        by_a_phone = str(run["notes"] or "").startswith(empty_runs.made_by(""))
        if phone_of(request) is None and by_a_phone and run_id in receiving(project):
            raise HTTPException(409, "Photographs are still arriving for this run.")
        body = body or EndBody()
        try:
            manifest = client_json.end_manifest(body.manifest)
            cameras = client_json.cameras(body.cameras)
            listing = body.manifest.get("items")
            ledger = None if listing is None else client_json.ledger(listing)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        if done := drop_if_empty(project, run_id, ledger or manifest.get("sha256")):
            return done
        if ledger is not None:
            return end_with_ledger(project, run, ledger, manifest, cameras)
        if "sha256" in manifest:
            listed = listed_hashes(manifest["sha256"])
            if listed is None:
                raise HTTPException(422, "manifest.sha256 is a list of the photographs' hashes")
            stored = {p["sha256"] for p in project.photos(run_id)}
            # What the person deleted meanwhile arrived, and is not asked for again.
            listed -= {s for r, s in library.culled(project, run_id) if r == "image"} - stored
            if listed != stored:
                # The phone's queue survives a lost connection; this is where an unsent photo shows.
                raise HTTPException(
                    409,
                    {
                        "message": "the manifest's photographs differ from what was received",
                        "missing": sorted(listed - stored),
                        "unexpected": sorted(stored - listed),
                    },
                )
        finish_run(project, runtime(project), run, manifest, cameras)
        return {"ok": True}

    def end_with_ledger(
        project: Project, run: dict, ledger: list[dict], manifest: dict, cameras: dict
    ) -> dict:
        rt = runtime(project)
        with rt.upload_lock:
            found = inventory.reconcile(project, run["id"], ledger)
            scope = inventory.scope_of(run["header"])
            inventory.record_ledger(project, run["id"], scope, ledger, found)
            if found["missing"] or found["mismatch"]:
                wrong = len(found["missing"]) + len(found["mismatch"])
                raise HTTPException(
                    409,
                    {
                        "code": "incomplete",
                        "message": f"{wrong} of {len(ledger)} items have not arrived whole:"
                        " send them again, then end the run",
                        **{key: found[key] for key in ("missing", "mismatch", "unexpected")},
                    },
                )
            summary = integrity.end_summary(len(ledger), found["items"])
            # Before the run is marked ended: a sender that lost this answer asks again.
            integrity.save_end(project, run["id"], summary)
            finish_run(project, rt, run, manifest, cameras)
        return {"ok": True, "inventory": summary}

    def _import_file(
        project: Project,
        rt: ProjectRuntime,
        run_id: str,
        path: Path,
        source_name: str,
        known: set[str],
        reasons: dict[str, str],
        refused: set[str],
        source: tuple[str, int] | None = None,
        status: str = "verified",
        mine: frozenset[str] = frozenset(),
    ) -> tuple[str, dict | None, str | None]:
        """Store one file: ("stored" | "duplicates" | "deleted" | "unreadable", its calibration,
        its sha256). `refused` are the hashes of what a person deleted. The copy is read back
        before it counts as stored."""
        try:
            read = read_photograph(path)
        except (limits.LimitError, decode.DecodeError) as exc:
            log.warning("not importing %s: %s", path, exc)
            reasons[source_name] = str(exc)
            read = None
        if read is None:
            return "unreadable", None, None
        data, fmt, size = read
        sha = hashlib.sha256(data).hexdigest()
        if sha in mine:  # stored by this run before the import broke off
            return "stored", _intrinsics(path), sha
        if sha in known:
            return "duplicates", None, sha
        if sha in refused:
            return "deleted", None, sha
        record: dict = {"source_name": source_name, "taken": iso(capture_time(path)) or ""}
        record |= gps_entry(path)
        if source is not None:
            record["video"] = {"sha256": source[0], "frame": source[1]}
        k = _intrinsics(path)
        if k is not None:
            record["intrinsics"] = k
        else:
            # Kept in the catalog so a reload still lists it as not placed.
            record["held"] = NO_CALIBRATION
        photo, new = store_upload(
            project,
            rt,
            run_id,
            record,
            ({}, data, fmt, sha, size, {}),
            scope="import",
            statuses={"image": status},
            read_back=True,
            source=source,
        )
        known.add(sha)
        if not new:
            return "duplicates", None, sha
        rt.publish("photo_received", {"photo_id": photo["photo_id"]})
        if k is not None:
            rt.submit_photo(photo["path"], photo["record"], run_id, None)
        else:
            # No focal length in its EXIF: nothing the preview could place, so held here rather
            # than failed there.
            rt.publish(
                "photo_held",
                {"photo_id": photo["photo_id"], "run_id": run_id, "reason": NO_CALIBRATION},
            )
        return "stored", k, sha

    def _note_import(project: Project, run_id: str, rows: list[dict]) -> None:
        try:
            with project.db() as conn:
                inventory.add(conn, "import", run_id, rows)
        except Exception:
            log.exception("recording what the import into %s did not store failed", run_id)

    def _try_import(
        project: Project,
        rt: ProjectRuntime,
        run_id: str,
        path: Path,
        name: str,
        known: set[str],
        reasons: dict[str, str],
        refused: set[str],
        source: tuple[str, int] | None,
        status: str,
        mine: frozenset[str],
        expected: str | None,
    ) -> tuple[str, tuple]:
        """`_import_file`'s outcome with what goes with it: for a file that did not get in, its
        inventory status and why; else its sha256 and whether it carried a calibration.
        `expected` is a staged copy's sha256 as it was received; while such a copy is read its
        name is noted, for a start to know what the Studio stopped on."""
        staged = None if expected is None else path.parent
        try:
            if staged is not None:
                pending.reading(staged, path.name)
                if cs.sha256_file(path) != expected:
                    raise CopyMismatchError(STAGED_CHANGED)
            outcome, k, sha = _import_file(
                project, rt, run_id, path, name, known, reasons, refused, source, status, mine
            )
        except CopyMismatchError as exc:
            log.error("importing %s into %s: %s", path, run_id, exc)
            reasons[name] = str(exc)
            return "failed", ("mismatch", str(exc))
        except Exception as exc:
            # One photograph that cannot be stored does not end the import.
            log.exception("importing %s into %s failed", path, run_id)
            outcome = "blocked" if _passing(exc) else "failed"
            return outcome, ("missing", f"could not be stored: {exc}"[:300])
        finally:
            if staged is not None:
                pending.reading(staged, None)
        if outcome == "unreadable":
            why = reasons.get(name, "not a photograph that can be read")
            return outcome, ("rejected", why)
        return outcome, (sha, k is not None)

    def _weighed(
        project: Project, record: dict | None, path: Path, outcome: str, said: tuple
    ) -> tuple[str, tuple]:
        """A staged file that has failed as often as one may is set aside with its reason, so
        that the import can end. The decision is on disk before the file moves."""
        if outcome == "blocked":  # not the file's doing: not counted
            return "failed", said
        if outcome != "failed" or record is None:
            return outcome, said
        times = _failed_again(record, path.name)
        if times < pending.MOST_ATTEMPTS:
            return "failed", said
        why = f"{times} attempts failed: {said[1]}"[:300]
        record["rejected"][path.name] = why
        pending.save(project, record)
        return "unreadable", ("rejected", why)

    def _close_import(
        project: Project,
        run_id: str,
        counts: dict[str, int],
        listed: dict[str, list[str]],
        reasons: dict[str, str],
        calibrated: int,
        extra: dict,
        staging: Path | None,
    ) -> None:
        """What became of a run's files, in its header and the project's history."""
        held = counts["stored"] - calibrated
        result = {**counts, **extra, **_refused(reasons)}
        result.update({f"{k}_names": v[:MAX_LISTED] for k, v in listed.items() if v})
        if counts["failed"] and staging is not None:
            result["kept_in"] = str(staging)
        left = extra.get("not_imported")
        try:
            if not counts["stored"]:
                renditions.save_group(project, run_id, None)
            project.update_run_header(run_id, {"import": result})
            project.log(
                f"imported {counts['stored']} photographs into {run_id}"
                f" ({counts['duplicates']} already in the project)"
                + (f"; {calibrated} calibrated from EXIF" if calibrated else "")
                + (f"; {held} held for want of a focal length" if held else "")
                + (f"; {counts['deleted']} deleted earlier" if counts.get("deleted") else "")
                + (f"; {counts['unreadable']} unreadable" if counts["unreadable"] else "")
                + (f"; {counts['failed']} failed to store" if counts["failed"] else "")
                + (f"; {left} more were not imported" if left else "")
            )
        except Exception:
            log.exception("recording the import into %s failed", run_id)

    def _import_run(
        project: Project,
        rt: ProjectRuntime,
        run_id: str,
        files: list[Path],
        known: set[str],
        names: dict[Path, str],
        extra: dict,
        staging: Path | None,
        base: Path | None,
        refused: set[str],
        sources: dict[Path, tuple[str, int]] | None = None,
        statuses: dict[Path, str] | None = None,
        rejected: dict[Path, str] | None = None,
        gone: list[tuple[Path, str]] | None = None,
        record: dict | None = None,
    ) -> int:
        """Store one run's photographs and record what became of each file in its header;
        returns how many could not be stored. `rejected` are staged files already found
        unreadable, with why; `gone` those no longer staged, with where the account finds them."""
        gone, rejected = gone or [], rejected or {}
        owner = record.get("owner") if record else None
        tally = _Tally(project, run_id, names, staging is not None, base, owner)
        counts, listed = tally.counts, tally.listed
        counts["found"] = len(files) + len(gone)
        tally.account_gone(gone)
        expected = {staging / f["file"]: f["sha256"] for f in record["files"]} if record else {}
        counted: set[str] = set()  # twins: the second of one hash is a duplicate
        calibrated = done = 0
        reasons: dict[str, str] = {}  # why a file over a limit was not taken
        mine = frozenset(sha for _, sha, _ in project.photo_keys(run_id))

        def take(path: Path) -> bool:
            """One file in; True when it was stored with a calibration."""
            name = names.get(path, path.name)
            if path in rejected:
                tally.lost("unreadable", path, "rejected", rejected[path])
                return False
            # Before the file is read: one changed meanwhile is read again the next time.
            key = None if base is None else adding.file_key(path)
            edge = None if key is None else imported.edge_sha256(path)
            source = (sources or {}).get(path)
            status = (statuses or {}).get(path, "verified")
            outcome, extra_of = _try_import(
                project, rt, run_id, path, name, known, reasons, refused, source, status, mine,
                expected.get(path),
            )  # fmt: skip
            outcome, extra_of = _twin(path, outcome, extra_of, expected, counted)
            outcome, extra_of = _weighed(project, record, path, outcome, extra_of)
            if outcome in listed:
                tally.lost(outcome, path, *extra_of)
                return False
            counts[outcome] = counts.get(outcome, 0) + 1
            if outcome in _SKIPPED:
                status, why = _SKIPPED[outcome]
                tally.note(path, status, extra_of[0], why)
            _remember(project, key, edge, extra_of[0])
            return extra_of[1]

        try:
            if not mine:
                develop_api.import_group(project, run_id, files, workflows, presets)
            for path in files:
                # Only a video's frames stop here: the person asked for no more of them.
                if sources is not None and rt.import_stop.is_set():
                    done = len(files)
                    break
                calibrated += take(path)
                done += 1
        finally:
            for path in files[done:]:  # the import broke off: these were never tried
                tally.lost("failed", path, "missing", "the import broke off before this file")
            extra = extra | (tally.not_imported() if staging else {})
            _close_import(project, run_id, counts, listed, reasons, calibrated, extra, staging)
        return counts["failed"] + tally.set_aside()

    def _import_clip(
        project: Project,
        rt: ProjectRuntime,
        run_id: str,
        job: videos.Job,
        known: set[str],
        refused: set[str],
    ) -> str:
        """Read one video into its run; what became of it."""

        def store(frames: list[Path], sources: dict, sha: str) -> int:
            said = dict(project.run(run_id)["header"].get("import", {}))
            # So that the page can say how many of how many are stored.
            project.update_run_header(run_id, {"import": {**said, "found": len(frames)}})
            said.pop("found", None)
            taken = [capture_time(p) for p in (frames[0], frames[-1])]
            if None not in taken:
                captured = {"from": iso(taken[0]), "to": iso(taken[1])}
                project.update_run_header(run_id, {"captured": captured})
            return _import_run(
                project, rt, run_id, frames, known, {}, said, None, None, refused, sources
            )

        return videos.take(project, run_id, job, rt.import_stop, store)

    def _mark_strays(project: Project, run_ids: list[str]) -> None:
        try:
            stray.mark(project, run_ids)
        except Exception:  # without the mark the photograph goes into the pass, as any other
            log.exception("looking for stray pictures in %s failed", project.id)

    def _close_runs(project: Project, rt: ProjectRuntime, run_ids: list[str]) -> None:
        for run_id in run_ids:
            try:
                if run_id in project.open_runs():
                    finish_run(project, rt, project.run(run_id))
            except Exception:
                log.exception("ending the import run %s failed", run_id)

    def _give_up_on_clip(
        project: Project, record: dict | None, run_id: str, job: videos.Job, state: str
    ) -> str:
        """As `_give_up_on`, for a video that could be read and not imported."""
        staged = record is not None and job.key is None and job.path.is_file()
        if state != "failed" or not staged:
            return state
        said = project.run(run_id)["header"].get("import", {}).get("video", {})
        why = str(said.get("reason") or "")
        if "disk is too full" in why or "No space left" in why:
            return state
        if _failed_again(record, job.path.name) < pending.MOST_ATTEMPTS:
            return state
        record["rejected"][job.path.name] = why or "the video could not be imported"
        pending.save(project, record)
        return "refused"

    def _import_thread(
        project: Project,
        rt: ProjectRuntime,
        runs: list[tuple[str, list[Path], list[tuple[Path, str]]]],
        names: dict[Path, str],
        extra: dict,
        staging: Path | None,
        base: Path | None,
        refused: set[str],
        clips: list[tuple[str, videos.Job]],
        statuses: dict[Path, str],
        rejected: dict[Path, str],
        record: dict | None,
    ) -> None:
        owner = record.get("owner") if record else None
        # Every run of the import ends here, those with nothing left to do among them.
        every = [run[0] for run in (*runs, *clips)]
        if record is not None:
            every = [g["run_id"] for g in (*record["runs"], *record["clips"])]
        failed = stopped = 0
        complete = False
        try:
            with decode.for_import():
                known = project.known_hashes()
                for i, (run_id, files, gone) in enumerate(runs):
                    first = extra if i == 0 else {}
                    failed += _import_run(
                        project, rt, run_id, files, known, names, first, staging, base, refused,
                        None, statuses, rejected, gone, record,
                    )  # fmt: skip
                    if run_id != every[-1]:
                        _close_runs(project, rt, [run_id])
                for run_id, job in clips:
                    state = _import_clip(project, rt, run_id, job, known, refused)
                    state = _give_up_on_clip(project, record, run_id, job, state)
                    failed += _clip_failed(project, run_id, job, state, owner)
                    stopped += state == "cancelled"
                    if run_id != every[-1]:
                        _close_runs(project, rt, [run_id])
                complete = True
        finally:
            # Judged once, against every photograph of the project, before the last run ends.
            _mark_strays(project, every)
            # In this order, so that a stop between any two leaves a true state: what each run
            # got is in its header already, the record then goes or says what is left, and a run
            # found open with its counts written is only ended.
            if record is not None:
                state = "stopped" if complete and stopped and not failed else "failed"
                try:
                    pending.settle(project, record, state)
                except OSError:
                    log.exception("recording the end of the import %s failed", record["id"])
            # Freed before the last run is marked ended, so a client that sees it end may import
            # again; every run ends whatever happened above, or a client waiting for it waits
            # forever.
            rt.import_lock.release()
            _close_runs(project, rt, every)
        if record is not None:
            recover_imports()  # the next one of this project that broke off, one at a time
        if closing.is_set() and not killed.is_set() and not importing_still():
            locks.release()  # the shutdown did not wait for this one

    # Imports a quit or a crash left open.

    def break_off(project: Project, run_id: str) -> None:
        """A run of an import that nothing will finish: ended, and said how to complete it."""
        run = project.run(run_id)
        header = run["header"]
        said = dict(header.get("import", {}))
        video = said.get("video")
        if "stored" in said:  # its counts were written: it only missed being ended
            if video and video["state"] in ("waiting", "copying", "reading", "storing"):
                complete = header.get("video", {}).get("complete")
                said["video"] = video | {"state": "done" if complete else "failed"}
                project.update_run_header(run_id, {"import": said})
        else:
            stored = len(project.photo_keys(run_id))
            lost = max(said.get("found", 0) - stored, 0)
            why = BROKEN_OFF.format(header.get("folder") or "where it was read")
            if video:
                said["video"] = video | {"state": "failed", "reason": why}
            said |= {"stored": stored, "failed": lost, "broken_off": why}
            said |= {k: said.get(k, 0) for k in ("duplicates", "unreadable")}
            project.update_run_header(run_id, {"import": said})
            project.log(f"the import into {run_id} broke off after {stored} photographs; {why}")
        _mark_strays(project, [run_id])
        finish_run(project, runtime(project), run)

    def hold_catalog(catalog: Path) -> None:
        if not locks.hold(catalog):
            raise HTTPException(
                503,
                "another Studio has this catalog open for imports: close it there first",
                headers={"Retry-After": "30"},
            )

    def resume_upload(project: Project, record: dict, resumed: bool = True) -> bool:
        """Finish an upload's import from its staged copies; False when it is not taken up.
        Raises 503 while another import runs for the project."""
        # A disk that is out is not staging that is gone: the record waits for it.
        project.catalog_layout.require("caches", write=True)
        staging = project.catalog_layout.where(record["staging"])
        rt = hold_import(project)
        started = False
        try:
            if resumed:
                name = pending.was_reading(staging)
                if name is None:
                    record["resumes"] = record.get("resumes", 0) + 1
                    if record["resumes"] > pending.MOST_RESUMES:
                        pending.save(project, record | {"state": "failed"})
                        return False
                for entry in record["files"]:
                    if entry["file"] == name:
                        record["resumes"] = 0
                        entry["attempts"] = entry.get("attempts", 0) + 1
                        if entry["attempts"] >= pending.MOST_ATTEMPTS:
                            record["rejected"][name] = STOPPED_TWICE
                pending.save(project, record)
                pending.reading(staging, None)
            _start_recorded(project, rt, record | {"state": "importing"}, staging)
            started = True
        finally:
            if not started:
                rt.import_lock.release()
        return started

    def _made_run(project: Project, rt: ProjectRuntime, record: dict, group: dict) -> str:
        """The run a group of a record's files goes into, made now if it has none. Its id is
        written down before it exists, so that a stop between the two makes no second run."""
        if group["run_id"] in project.run_ids():
            return group["run_id"]
        if group["run_id"] is None or group.get("made"):  # none yet, or deleted since
            group["run_id"], group["made"] = new_id("run"), False
            pending.save(project, record)
        header = dict(group["header"])
        project.create_run("capture_set", group["device"], header, group["run_id"])
        group["made"] = True
        pending.save(project, record)
        project.log(f"started run {group['run_id']}; {group['what']}, no pose convention")
        rt.submit_start(group["run_id"], header)
        return group["run_id"]

    def _record_clip(
        project: Project, record: dict, group: dict, run_id: str, staging: Path, state: str
    ) -> videos.Job | None:
        """The video still to be read for a run, if any."""
        if state in ("stored", "aside", "dropped"):
            return None
        path = staging / group["file"]
        if not path.is_file():
            path = videos.video_path(project, run_id, group["name"])
        if not path.is_file():
            header = project.run(run_id)["header"]
            why = "its staged copy is gone"
            said = header.get("import", {}) | {"stored": 0, "failed": 1}
            said["video"] = said.get("video", {}) | {"state": "failed", "reason": why}
            project.update_run_header(run_id, {"import": said})
            entry = inventory.row(group["name"], "video", "missing", reason=why)
            _note_import(project, run_id, [entry])
            return None
        sha = next(f["sha256"] for f in record["files"] if f["file"] == group["file"])
        return videos.Job(
            path, group["name"], group["settings"], group["defaults"], None, group["status"], sha
        )

    def _start_recorded(
        project: Project, rt: ProjectRuntime, record: dict, staging: Path
    ) -> list[dict]:
        """The runs a record says, and the thread that fills them. Called with the project's
        import held, which the thread releases."""
        pending.save(project, record)
        names = {staging / f["file"]: f["name"] for f in record["files"]}
        statuses = {staging / f["file"]: f["status"] for f in record["files"]}
        rejected = {staging / name: why for name, why in record["rejected"].items()}
        first_ids = [g["run_id"] for g in (*record["runs"], *record["clips"]) if g.get("made")]
        for run_id in first_ids or [record["id"]]:
            for name in record["rejected"]:
                pending.adopt_stray(
                    project, run_id, name, record["rejected"][name], record.get("owner")
                )
        found = pending.account(project, record, verify=False)
        runs, clips, answer = [], [], []
        grouped: set[str] = set()
        for group in record["runs"]:
            run_id = _made_run(project, rt, record, group)
            grouped |= set(group["files"])
            files = [staging / f for f in group["files"] if (staging / f).is_file()]
            gone = [(staging / f, found[f]) for f in group["files"] if not (staging / f).is_file()]
            # One with nothing left staged and all of it counted already is only ended.
            said = project.run(run_id)["header"].get("import", {})
            if files or "stored" not in said or any(s == "missing" for _, s in gone):
                runs.append((run_id, files, gone))
            answer.append({"run_id": run_id, "found": len(group["files"]), **group["when"]})
        for group in record["clips"]:
            run_id = _made_run(project, rt, record, group)
            grouped.add(group["file"])
            job = _record_clip(project, record, group, run_id, staging, found[group["file"]])
            if job is not None:
                clips.append((run_id, job))
            answer.append({"run_id": run_id, "found": 0, "video": group["name"]})
        _keep_refused(project, record, staging, grouped, answer)
        _receipt(project, record, answer)
        refused = pending.kept_out(project, record)
        done = (record["extra"], staging, None, refused, clips, statuses, rejected)
        start_import(f"import-{record['id']}", (project, rt, runs, names, *done, record))
        return answer

    def _keep_refused(
        project: Project, record: dict, staging: Path, grouped: set[str], answer: list[dict]
    ) -> None:
        """Refused files that no run takes in (videos only, or nothing but refused ones) are set
        aside before anything else happens; what did not arrive is noted."""
        under = answer[0]["run_id"] if answer else record["id"]
        names = {f["file"]: f["name"] for f in record["files"]}
        for name, why in record["rejected"].items():
            if name not in grouped and (staging / name).is_file():
                owner = record.get("owner")
                pending.set_aside(project, under, staging / name, names[name], why, owner)
        if record["unstored"]:
            _note_import(project, under, record["unstored"])
            record["unstored"] = []
            pending.save(project, record)

    def _receipt(project: Project, record: dict, answer: list[dict]) -> None:
        """The finish's answer, from the record that was written in one step before it."""
        if (reply := record.get("reply")) is None:
            return
        said = reply | {"run_id": answer[0]["run_id"] if answer else None}
        said |= {"photos": sum(r["found"] for r in answer), "runs": answer}
        integrity.save_finished(project.path.parent, record["id"], project.id, said, clock)

    retry_lock = threading.Lock()
    retries: list[threading.Timer] = []

    def retry_later() -> None:
        with retry_lock:
            if retries or closing.is_set():
                return

            def again() -> None:
                with retry_lock:
                    retries.clear()
                if not closing.is_set():
                    recover_imports()

            retries.append(threading.Timer(RETRY_S, again))
            retries[0].daemon = True
            retries[0].start()

    def recover_imports() -> None:
        """Takes up every import a quit or a crash left: an upload's is finished from its staged
        copies, any other open run of an import is ended as broken off. A catalog a move is
        not over in, or that another Studio has, is left alone and looked at again later."""
        if closing.is_set():  # a Studio that is shutting down begins nothing
            return
        waiting = False
        for catalog in catalogs.all():
            try:
                if not catalog.path.is_dir():
                    continue
                if quiet.blocked(catalog.path) or moves.unfinished_in(catalog.path):
                    waiting = True
                    continue
                projects = ProjectStore(catalog.path, create=False).list()
                # One with no project has nothing to take up, and stays as the person left it.
                if projects and not locks.hold(catalog.path):
                    waiting = True
                    continue
            except Exception:
                log.exception("looking for unfinished imports in %s failed", catalog.path)
                waiting = True
                continue
            for project in projects:
                try:
                    _recover(project)
                except Exception:  # one broken project does not stop the rest
                    log.exception("recovering the imports of %s failed", project.name)
                    waiting = True
        if waiting:
            retry_later()

    def _recover(project: Project) -> None:
        with switch_lock:
            live = runtimes.get(str(project.path))
            if live is not None and live.import_lock.locked():
                return
            records = pending.of_project(project)
            waiting = [r for r in records if r["state"] == "importing"]
            theirs = {g["run_id"] for r in waiting for g in (*r["runs"], *r["clips"])}
            left = [
                run_id
                for run_id in project.open_runs()
                if run_id not in theirs and "import" in project.run(run_id)["header"]
            ]
            for run_id in left:
                break_off(project, run_id)
            for record in waiting:
                project.log(f"finishing the import of {record['id']}, which broke off")
                if resume_upload(project, record):
                    break  # one import of a project at a time; its end takes up the next

    def chosen_folder(body: ImportBody) -> tuple[browse.Root, Path]:
        """The folder an import asks for, when the Studio may read it."""
        if (body.root is None) == (body.folder is None):
            raise HTTPException(422, "say which folder: a place (root, rel) or a folder")
        try:
            if body.root is not None:
                root, path = places.resolve(body.root, body.rel)
            else:
                # Located before it is looked at: a folder on a dead disk would not return.
                found, rel = places.locate(Path(body.folder).expanduser())
                root, path = places.resolve(found.id, rel)
        except browse.NotAPlaceError as exc:
            raise HTTPException(422, f"{body.folder or body.rel or body.root}: {exc}") from exc
        if not path.is_dir():
            raise HTTPException(422, f"{path} is not a folder")
        return root, path

    def hold_import(project: Project) -> ProjectRuntime:
        """The project's one import, taken; whoever takes it releases it."""
        project.layout.require("originals", write=True)
        hold_catalog(project.path.parent)
        with switch_lock:
            rt = runtime(project)
            if not rt.import_lock.acquire(blocking=False):
                # 503, not 409: it ends by itself, and the phone tries a 503 again.
                raise HTTPException(
                    503,
                    "an import is already running for this project",
                    headers={"Retry-After": "10"},
                )
            rt.import_stop.clear()
        return rt

    def jobs_for(
        project: Project,
        chosen: dict | None,
        paths: list[Path],
        names: dict[Path, str],
        staged: bool = False,
    ) -> list[videos.Job]:
        """The videos to read, with how this import's workflow chooses their frames."""
        ref = chosen or project.workflow
        try:
            found = workflows.get(ref["id"], ref["version"])
        except wf.WorkflowError:
            found = None
        settings, defaults = wf.video_settings(found)
        return [
            videos.Job(
                path,
                names.get(path, path.name),
                settings,
                defaults,
                None if staged else adding.file_key(path),
            )
            for path in paths
        ]

    @protected.post("/projects/{project_id}/import/cancel", dependencies=owner)
    def cancel_import(project_id: str) -> dict:
        """No more video is read; what is stored stays."""
        rt = runtime(project_of(project_id))
        running = rt.import_lock.locked()
        if running:
            rt.import_stop.set()
        return {"cancelling": running}

    @protected.post("/projects/{project_id}/import", dependencies=owner)
    def import_folder(project_id: str, body: ImportBody) -> dict:
        project = project_of(project_id)
        root, folder = chosen_folder(body)
        if too_broad(folder):
            raise HTTPException(
                422,
                f"{folder} is too much to search: choose the folder the photographs are in",
            )
        found, refused_folders, not_supported = _walked(folder, places.skipper(root))
        chosen = _chosen(workflows, body.workflow)
        # Held from here: what is new must not change before the runs are made of it.
        rt = hold_import(project)
        started = False
        try:
            repaired = adding.repair(project, found)
            found = [p for p in found if p not in repaired]
            stills = [p for p in found if not video_mod.is_video(p)]
            moving = [p for p in found if video_mod.is_video(p)]
            with decode.for_import():
                sorted_ = adding.sort_files(
                    project, stills, body.include_deleted, why_unreadable, limit=MAX_IMPORT_PHOTOS
                )
            clips = videos.sort_videos(project, moving, body.include_deleted)
            files, left = sorted_.add, sorted_.left
            unread = adding.Sorted(unreadable=[*sorted_.unreadable, *clips.unreadable])
            said = {
                "not_imported": left,
                "unreadable_folders": refused_folders,
                "already": len(sorted_.already) + len(clips.already),
                "deleted": len(sorted_.deleted) + len(clips.deleted),
                **_extras(len(repaired), not_supported),
                **_said_unreadable(unread, folder),
            }
            if not_supported:
                project.log(f"{len(not_supported)} files in {folder} are not supported")
            if not files and not clips.add:
                return {"found": 0, "runs": [], **said}
            extra = {"not_imported": left} if left else {}
            if refused_folders:
                extra["unreadable_folders"] = refused_folders
            # Before the videos' jobs: the workflow says how their frames are taken.
            if told := wf.choose_first(project, workflows, [*files, *clips.add], named=chosen):
                said["workflow_chosen"] = told
            started = True
            answer = begin_import(
                project,
                rt,
                files,
                chosen,
                {"source": "folder", "folder": str(folder)},
                extra=extra,
                riders=_riders(sorted_, files),
                refused=set() if body.include_deleted else sorted_.gone,
                clips=jobs_for(project, chosen, clips.add, {}),
                unstored=_unread_rows(clips.unreadable, folder),
            )
        finally:
            if not started:
                rt.import_lock.release()
        answer |= said
        if left:
            answer["message"] = (
                f"{left} more were not imported: one import holds at most {MAX_IMPORT_PHOTOS}."
                " Add them again to take the next ones."
            )
        return answer

    def begin_import(
        project: Project,
        rt: ProjectRuntime,
        files: list[Path],
        chosen: dict | None,
        origin: dict,
        device: str = "import",
        staging: Path | None = None,
        names: dict[Path, str] | None = None,
        extra: dict | None = None,
        unstored: list[dict] | None = None,
        refused: set[str] | None = None,
        riders: dict[Path | None, list[Path]] | None = None,
        clips: list[videos.Job] | None = None,
        statuses: dict[Path, str] | None = None,
        rejected: dict[Path, str] | None = None,
        upload: dict | None = None,
    ) -> dict:
        """Runs for these files, grouped by capture session, imported on a thread. `staging` is a
        folder of uploaded copies, removed when all of them are in; `names` their own names.
        `riders` join the run of the file they are listed under, or the first run: they are
        recorded, and make no run of their own. `upload` is what an upload's record adds: its
        id, the hashes received, its owner and what to answer. That record, with the receipt of
        the finish, is on disk before this returns. Called with the project's import held, which
        this releases."""
        names, rejected = names or {}, rejected or {}
        try:
            groups = group_runs(
                files,
                {p: None if p in rejected else capture_time(p) for p in files},
                order=lambda p: f"{names[p]}/{p}" if p in names else str(p),
            )
            if groups:
                _join(groups, riders or {})
            else:  # no run of photographs: what cannot be read is recorded on a video's
                left = [
                    (p, "not a photograph that can be read") for p in (riders or {}).get(None, [])
                ]
                unstored = [*(unstored or []), *_unread_rows(left, origin.get("folder"), names)]
            planned = _planned_stills(groups, origin, chosen, device)
            read = _planned_clips(clips or [], origin, chosen, {} if planned else dict(extra or {}))
            if staging is not None:
                record = _upload_record(
                    upload["id"], names, statuses or {}, upload["hashes"], planned, read
                ) | {
                    "owner": upload["owner"],
                    "reply": upload["reply"],
                    "replaces": upload.get("replaces"),
                    "extra": extra or {},
                    "unstored": unstored or [],
                    "refused": sorted(refused or ()),
                    "rejected": {p.name: why for p, why in rejected.items()},
                    "deleted_then": sorted(_deleted(project)),
                }
                answer = _start_recorded(project, rt, record, staging)
            else:
                made, jobs, answer = [], [], []
                for group in (*planned, *read):
                    header = group["header"]
                    run_id = project.create_run("capture_set", group["device"], header)
                    project.log(f"started run {run_id}; {group['what']}, no pose convention")
                    rt.submit_start(run_id, header)
                    if "job" in group:
                        jobs.append((run_id, group["job"]))
                        answer.append({"run_id": run_id, "found": 0, "video": group["job"].name})
                    else:
                        made.append((run_id, group["members"], []))
                        found = {"run_id": run_id, "found": len(group["members"])}
                        answer.append(found | group["when"])
                if unstored:  # what was refused before any run: on the first
                    _note_import(project, answer[0]["run_id"], unstored)
                base = Path(origin["folder"]) if "folder" in origin else None
                done = (extra or {}, None, base, refused or set(), jobs, {}, {}, None)
                start_import(f"import-{answer[0]['run_id']}", (project, rt, made, names, *done))
        except BaseException:
            rt.import_lock.release()
            raise
        found = sum(r["found"] for r in answer)
        return {"run_id": answer[0]["run_id"], "found": found, "runs": answer}

    # Photographs sent file by file: from the phone's library, a card reader on the phone, or the
    # browser's own computer (owner, 2026-12-24). They are staged, then imported like a folder.
    uploads: dict[str, dict] = {}
    uploads_lock = threading.Lock()

    class UploadItem(BaseModel):
        index: int = Field(ge=0, le=10**9)
        name: str = Field(max_length=255)
        bytes: int = Field(ge=0)

    class UploadStart(BaseModel):
        workflow: WorkflowRef | None = None
        device: str = "upload"
        count: int | None = Field(None, ge=0)
        items: list[UploadItem] | None = None

    def upload_of(project_id: str, upload_id: str) -> dict:
        with uploads_lock:
            entry = uploads.get(upload_id)
        if entry is None or entry["project"] != project_id:
            raise HTTPException(404, "no such upload")
        if not entry["folder"].is_dir() and not entry["path"].parent.is_dir():
            raise HTTPException(503, "the catalog's folder is not there: connect the disk")
        return entry

    def may_use(owner_of: str | None, request: Request) -> None:
        """An upload is its sender's, and the Studio's own."""
        token = bearer(request)
        if owner_of is None or auth.is_launch(token):
            return
        if hashlib.sha256(str(token).encode()).hexdigest() != owner_of:
            raise HTTPException(404, "no such upload")

    def owned_upload(project_id: str, upload_id: str, request: Request) -> dict:
        entry = upload_of(project_id, upload_id)
        may_use(entry["owner"], request)
        return entry

    def closed() -> HTTPException:
        return HTTPException(409, "the upload is being finished: send this in a new one")

    def in_progress(owner_of: str) -> int:
        """This token's uploads touched lately; an abandoned one stops counting. Called with
        `uploads_lock` held."""
        since = time.monotonic() - limits.UPLOAD_IDLE_S
        return sum(1 for u in uploads.values() if u["owner"] == owner_of and u["touched"] > since)

    @protected.post("/projects/{project_id}/uploads")
    def upload_start(project_id: str, body: UploadStart, request: Request) -> dict:
        project = project_of(project_id)
        chosen = _chosen(workflows, body.workflow)
        items, count = {}, body.count
        if body.items is not None:
            items = {i.index: {"name": Path(i.name).name, "bytes": i.bytes} for i in body.items}
            count = len(body.items)
            if len(items) != count or body.count not in (None, count):
                raise HTTPException(422, "items have one index each, and count is their number")
        if count is not None and count > limits.PHOTOGRAPHS:
            raise HTTPException(422, f"an upload holds at most {limits.PHOTOGRAPHS} photographs")
        upload_id = new_id("upl")
        hold_catalog(project.path.parent)
        project.layout.require("originals", write=True)
        project.catalog_layout.require("caches", write=True)
        folder = project.catalog_layout.where(f".uploads/{upload_id}")
        # The token's hash: whose upload it is, without keeping the token.
        owner_of = hashlib.sha256(str(bearer(request)).encode()).hexdigest()
        with uploads_lock:
            if in_progress(owner_of) >= limits.OPEN_UPLOADS:
                raise HTTPException(
                    429,
                    f"{limits.OPEN_UPLOADS} uploads are already open: finish one first",
                    headers={"Retry-After": "60"},
                )
            folder.mkdir(parents=True)
            pending.note_sender(folder, owner_of, project.id)
            uploads[upload_id] = {
                "owner": owner_of, "studios": auth.is_launch(bearer(request)),
                "touched": time.monotonic(), "bytes": 0,
                "project": project.id, "path": project.path, "folder": folder, "workflow": chosen,
                "device": body.device.strip()[:60] or "upload", "count": count,
                # By the phone's index, else by name and content: a retry counts once.
                "files": {}, "refused": {}, "staged": 0,
                "items": items, "mismatched": {}, "finishing": threading.Lock(),
                "closed": False,
            }  # fmt: skip
        return {"run_id": upload_id}

    def stage(source, target: Path) -> tuple[str, int]:
        """Copy an uploaded file into staging; (sha256, bytes)."""
        part = target.with_name(target.name + ".part")
        digest, size = hashlib.sha256(), 0
        try:
            with part.open("wb") as out:
                while chunk := source.read(1 << 20):
                    out.write(chunk)
                    digest.update(chunk)
                    size += len(chunk)
                out.flush()
                os.fsync(out.fileno())
            part.replace(target)
        except OSError as exc:
            part.unlink(missing_ok=True)
            if exc.errno == errno.ENOSPC:
                raise HTTPException(507, "the Studio's disk is full") from exc
            raise
        return digest.hexdigest(), size

    def still_wanted(entry: dict) -> None:
        """A cancelled upload keeps nothing of a file that was on its way."""
        if entry.get("cancelled"):
            shutil.rmtree(entry["folder"], ignore_errors=True)
            raise HTTPException(404, "no such upload")

    def stage_in(entry: dict, source, target: Path) -> tuple[str, int]:
        try:
            return stage(source, target)
        except OSError:
            still_wanted(entry)
            raise

    # A plain def: the copy runs on a worker thread, not on the event loop.
    @protected.post("/projects/{project_id}/uploads/{upload_id}/files")
    def upload_file(
        project_id: str,
        upload_id: str,
        request: Request,
        file: UploadFile = File(...),  # noqa: B008
        index: int | None = Form(None),
        sha256: str | None = Form(None),
    ) -> dict:
        entry = owned_upload(project_id, upload_id, request)
        return take_upload(entry, file, index, sha256, False)

    # A video has a route of its own, so that only it may send a body of its size.
    @protected.post("/projects/{project_id}/uploads/{upload_id}/videos")
    def upload_video(
        project_id: str,
        upload_id: str,
        request: Request,
        file: UploadFile = File(...),  # noqa: B008
        index: int | None = Form(None),
        sha256: str | None = Form(None),
    ) -> dict:
        entry = owned_upload(project_id, upload_id, request)
        return take_upload(entry, file, index, sha256, True)

    def unfinished_of(owner_of: str, but: Path | None = None) -> list[dict]:
        """A sender's uploads that hold files and that nothing has taken up, in every catalog
        whose staging can be seen."""
        found = []
        for catalog in catalogs.all():
            shared = layout.of_catalog(catalog.path)
            try:
                if catalog.path.is_dir() and shared.available("caches"):
                    staging = shared.where(".uploads")
                    found += pending.unfinished_of(staging, catalog.path, owner_of)
            except LocationError:
                continue
        return [u for u in found if u["folder"] != but]

    def holding(owner_of: str, but: Path, studios: bool, what: str = "upload") -> UploadRoomError:
        held = [
            {k: v for k, v in u.items() if k != "folder"}
            | {"at": datetime.fromtimestamp(u["at"], UTC).strftime("%Y-%m-%dT%H:%M:%SZ")}
            for u in unfinished_of(owner_of, but)
            if u["bytes"]
        ]
        return UploadRoomError(held, "browser" if studios else "phone", what)

    def reserve(entry: dict, size: int) -> int:
        """Room for one more file of an upload, and its number there."""
        # The import copies what is staged, so all of it has to fit again.
        shared = layout.of_catalog(entry["path"].parent)
        shared.require("caches", write=True)
        shared.require("originals", write=True)
        free = shutil.disk_usage(entry["folder"]).free
        if originals := shared.location("originals"):
            free = min(free, shutil.disk_usage(originals).free)
        aside = sum(
            row["bytes"]
            for row in pending.set_aside_rows(Project(entry["path"]))
            if row["owner"] == entry["owner"]
        )
        with uploads_lock:
            if entry["closed"]:
                raise closed()
            # Every upload of this sender has to fit again when it is imported, beside what of
            # theirs is set aside.
            staged = sum(u["bytes"] for u in uploads.values() if u["owner"] == entry["owner"])
            full = staged + aside + size > free - limits.FREE_RESERVE_BYTES
        if full:  # outside the lock: it looks through the disk
            raise holding(entry["owner"], entry["folder"], entry["studios"])
        with uploads_lock:
            if entry["closed"]:
                raise closed()
            entry["touched"] = time.monotonic()
            if len(entry["files"]) >= MAX_IMPORT_PHOTOS:
                raise HTTPException(422, f"an upload holds at most {MAX_IMPORT_PHOTOS} photographs")
            entry["staged"] += 1
            entry["bytes"] += size  # taken now, set right when the file is staged
            return entry["staged"]

    def take_upload(
        entry: dict, file: UploadFile, index: int | None, sha256: str | None, moving: bool
    ) -> dict:
        name = Path(file.filename or "").name
        refusal_key = ("index", index) if index is not None else ("name", name)

        def refuse(status: int, why: str) -> HTTPException:
            with uploads_lock:
                entry["refused"][refusal_key] = (name or "the file", why)
            return HTTPException(status, why)

        said = integrity.declared_hash(sha256, "sha256")

        if wrong := _not_taken(name, file.size, moving):
            raise refuse(*wrong)
        promised = file.size or 0
        number = reserve(entry, promised)
        try:
            return keep_staged(entry, file, name, number, index, said, refusal_key)
        finally:
            with uploads_lock:
                entry["bytes"] -= promised

    def keep_staged(
        entry: dict,
        file: UploadFile,
        name: str,
        number: int,
        index: int | None,
        said: str | None,
        refusal_key: tuple,
    ) -> dict:
        # Numbered: two cameras both have a DSC_0001. The end of a long name keeps its suffix.
        target = entry["folder"] / _staged_name(number, name)
        sha, size = stage_in(entry, file.file, target)
        check_staged(entry, refusal_key, name, target, index, said, sha, size)
        identity = ("index", index) if index is not None else ("file", name, sha)
        status = "verified" if said else "unverified"
        with uploads_lock:
            still_wanted(entry)
            if entry["closed"]:
                target.unlink(missing_ok=True)
                raise closed()
            held = entry["files"].get(identity)
            if held is not None and held[2] == sha:
                target.unlink()
                if said:
                    entry["files"][identity] = (*held[:3], "verified")
                status = "duplicate"
            else:
                if held is not None:
                    held[0].unlink(missing_ok=True)
                entry["files"][identity] = (target, name, sha, status)
                entry["bytes"] += size
            entry["refused"].pop(refusal_key, None)
            entry["mismatched"].pop(refusal_key, None)
        return {"photo_id": name, "sha256": sha, "bytes": size, "status": status}

    def check_staged(
        entry: dict,
        key: tuple,
        name: str,
        target: Path,
        index: int | None,
        said: str | None,
        sha: str,
        size: int,
    ) -> None:
        """A file that is not what its sender declared has not arrived: it is sent again."""
        declared = entry["items"].get(index)
        wrong = None
        if said and said != sha:
            wrong = integrity.Mismatch("hash_mismatch", "image", said, sha)
        elif declared and declared["bytes"] != size:
            wrong = integrity.Mismatch("size_mismatch", "image", declared["bytes"], size)
        if wrong:
            target.unlink(missing_ok=True)
            with uploads_lock:
                entry["mismatched"][key] = (name, wrong.reason)
            raise wrong

    @protected.post("/projects/{project_id}/uploads/{upload_id}/finish")
    def upload_finish(
        project_id: str,
        upload_id: str,
        request: Request,
        partial: bool = False,
        only_new: bool = False,
    ) -> dict:
        with uploads_lock:
            entry = uploads.get(upload_id)
        if entry:
            may_use(entry["owner"], request)
        # One finish at a time: the second finds the first one's answer.
        with entry["finishing"] if entry else nullcontext():
            folders = [c.path for c in catalogs.all()]
            done = integrity.load_finished(folders, upload_id, project_id, clock)
            if done is None and entry is None:
                # A stop between the record and the receipt: the record says the same.
                recorded = pending.find(folders, project_id, upload_id)
                done = recorded and recorded.get("reply")
                if done is not None:
                    done = done | {"run_id": None, "photos": 0, "runs": []}
            if done:
                may_use(done.pop("owner", None), request)
                return done
            if entry:
                with uploads_lock:  # what arrives from here on is refused, not lost
                    entry["closed"] = True
            try:
                return finish_staged(project_id, upload_id, partial, only_new)
            finally:
                if entry:
                    with uploads_lock:
                        entry["closed"] = upload_id not in uploads

    def probe_staged(held: dict) -> dict:
        """By identity, (name, why) of the staged files that are not what their suffix says:
        their sender is not told they are verified."""
        bad = {}
        for key, (path, name, _, _) in held.items():
            check = videos.why_unreadable if video_mod.is_video(name) else why_unreadable
            try:
                with decode.for_import():
                    why = check(path)
            except decode.DecodeUnavailableError as exc:
                raise HTTPException(
                    503, f"the files cannot be checked now: {exc}", headers={"Retry-After": "10"}
                ) from exc
            if why:
                bad[key] = (name, why)
        return bad

    def sort_staged(project: Project, held: dict) -> tuple[dict, list[Path], dict]:
        """(what an upload's answer says was left out, the files to add, those beside them)."""
        names = {path: name for path, name, _, _ in held.values()}
        indices = {path: key[1] for key, (path, *_) in held.items() if key[0] == "index"}
        hashes = {path: sha for path, _, sha, _ in held.values()}
        stills = [p for p in sorted(names) if not video_mod.is_video(names[p])]
        found = adding.sort_files(project, stills, False, why_unreadable, hashes=hashes)
        moving = [p for p in sorted(names) if video_mod.is_video(names[p])]
        clips = videos.sort_videos(project, moving, False, hashes=hashes)
        already = [*found.already, *clips.already]
        deleted = [*found.deleted, *clips.deleted]
        unread = adding.Sorted(unreadable=[*found.unreadable, *clips.unreadable])
        said = {
            "already": len(already),
            "already_indices": sorted(indices[p] for p in already if p in indices),
            "deleted": len(deleted),
            "deleted_indices": sorted(indices[p] for p in deleted if p in indices),
            **_said_unreadable(unread, None, names),
        }
        riders = _riders(found, found.add)
        return said, [*found.add, *clips.add], riders, _unread_rows(clips.unreadable, None, names)

    def zip_hashes(held: dict) -> tuple[list[Path], dict[Path, str]]:
        hashes = {path: sha for path, _, sha, _ in held.values()}
        return list(hashes), hashes

    def flush_staged(folder: Path, files: list[Path]) -> None:
        """What the answer calls held is on the drive, its name too."""
        flush(folder)
        flush(folder.parent)
        if files:
            flush_to_drive(files[0])

    def _left_out(project: Project, good: dict, skipped: dict, taken: set[Path]) -> set[str]:
        """The hashes of what a browser's upload leaves out as deleted earlier."""
        if not skipped["deleted"]:
            return set()
        return {v[2] for v in good.values() if v[0] not in taken} - project.known_hashes()

    def _nothing_to_import(project: Project, staging: Path, record: dict) -> None:
        """The same record, and the same one place that lets the staging go once every file is
        accounted for."""
        pending.save(project, record)
        _keep_refused(project, record, staging, set(), [])
        _receipt(project, record, [])
        pending.settle(project, record, "failed")

    def finish_staged(project_id: str, upload_id: str, partial: bool, only_new: bool) -> dict:
        entry = upload_of(project_id, upload_id)
        if not is_project(entry["path"]):
            raise HTTPException(404, f"no project {project_id}")
        project = Project(entry["path"])
        with uploads_lock:
            held = dict(entry["files"])
            refused = dict(entry["refused"])
            mismatched = dict(entry["mismatched"])
        missing = _all_arrived(entry, held, refused, partial)
        bad = probe_staged(held)
        good = {key: value for key, value in held.items() if key not in bad}
        items = integrity.finish_items(entry["items"], good, mismatched, refused | bad)
        unstored = _unstored_rows(items, {name for name, _ in bad.values()})
        # Asked for by a browser: a phone deletes its copy on the word of the items, so what it
        # sends is taken, deleted earlier or not.
        names = {path: name for path, name, _, _ in held.values()}
        statuses = {path: status for path, _, _, status in held.values()}
        hashes = {path: sha for path, _, sha, _ in held.values()}
        rejected = {held[key][0]: why for key, (_, why) in bad.items()}
        rt = hold_import(project)
        skipped, files, riders, started = {}, [], None, False
        try:
            flush_staged(entry["folder"], list(names))
            repaired = adding.repair(project, *zip_hashes(good))
            good = {k: v for k, v in good.items() if v[0] not in repaired}
            files = sorted(v[0] for v in good.values())
            left_out: set[str] = set()
            if only_new:
                skipped, files, riders, refused_videos = sort_staged(project, good)
                unstored += refused_videos
                unread = skipped["not_imported_files"]
                unread += [{"name": name, "reason": why} for name, why in bad.values()]
                skipped["unreadable"] += len(bad)
                left_out = _left_out(project, good, skipped, {*files, *_all(riders)})
            elif bad:
                skipped = {
                    "unreadable": len(bad),
                    "not_imported_files": [{"name": n, "reason": w} for n, w in bad.values()],
                }
            reply = {
                **skipped,
                "missing": missing,
                "refused": sorted(name for name, _ in (refused | bad).values())[:MAX_LISTED],
                **_extras(len(repaired), []),
                "items": items,
                "owner": entry["owner"],
            }
            upload = {"id": upload_id, "owner": entry["owner"], "hashes": hashes, "reply": reply}
            if files:
                told = wf.choose_first(
                    project, workflows, [names[p] for p in files], named=entry["workflow"]
                )
                if told:
                    reply["workflow_chosen"] = told
                started = True
                stills = [p for p in files if not video_mod.is_video(names[p])]
                moving = [p for p in files if video_mod.is_video(names[p])]
                extra_riders = dict(riders or {})
                if stills:
                    extra_riders[None] = [*extra_riders.get(None, []), *sorted(rejected)]
                jobs = jobs_for(project, entry["workflow"], moving, names, staged=True)
                for job in jobs:
                    job.status = statuses[job.path]
                made = begin_import(
                    project, rt, stills, entry["workflow"], {"source": "upload"},
                    device=entry["device"], staging=entry["folder"], names=names,
                    unstored=unstored, riders=extra_riders, clips=jobs, statuses=statuses,
                    rejected=rejected, refused=left_out, upload=upload,
                )  # fmt: skip
            else:
                made = {"run_id": None, "runs": []}
                record = _upload_record(upload_id, names, statuses, hashes, [], []) | {
                    "extra": {},
                    "owner": entry["owner"],
                    "reply": reply,
                    "unstored": unstored,
                    "refused": sorted(left_out),
                    "rejected": {p.name: why for p, why in rejected.items()},
                    "deleted_then": sorted(_deleted(project)),
                }
                _nothing_to_import(project, entry["folder"], record)
        finally:
            if not started:
                rt.import_lock.release()
        answer = {k: v for k, v in reply.items() if k != "owner"}
        answer |= {"run_id": made["run_id"], "runs": made["runs"]}
        answer["photos"] = sum(r["found"] for r in made["runs"])
        with uploads_lock:
            uploads.pop(upload_id, None)
        return answer

    @protected.delete("/projects/{project_id}/uploads/{upload_id}")
    def upload_cancel(project_id: str, upload_id: str, request: Request) -> dict:
        owner_of = hashlib.sha256(str(bearer(request)).encode()).hexdigest()
        with uploads_lock:
            entry = uploads.get(upload_id)
        if entry is None:  # one from before a restart, or that a move dropped
            return cancel_left(project_id, upload_id, owner_of)
        if entry["project"] != project_id or entry["owner"] != owner_of:
            raise HTTPException(404, "no such upload")
        with entry["finishing"]:
            with uploads_lock:
                if uploads.pop(upload_id, None) is None:
                    raise HTTPException(404, "no such upload")
                entry["cancelled"] = True
            shutil.rmtree(entry["folder"], ignore_errors=True)
            pending.forget_sender(entry["folder"])
        return {"ok": True}

    def cancel_left(project_id: str, upload_id: str, owner_of: str) -> dict:
        """The sender's own word on an upload nothing else will finish."""
        with switch_lock:
            for found in unfinished_of(owner_of):
                if (found["upload_id"], found["project_id"]) == (upload_id, project_id):
                    shutil.rmtree(found["folder"])
                    pending.forget_sender(found["folder"])
                    return {"ok": True}
        raise HTTPException(404, "no such upload")

    # What arrived whole (RFC-0022 section 3), and whether it still is.

    @protected.get("/projects/{project_id}/runs/{run_id}/inventory")
    def run_inventory(project_id: str, run_id: str, request: Request, items: bool = True) -> dict:
        project = capture_project(project_id, run_id)
        run = run_of(project, run_id)
        with project.db() as conn:
            found = inventory.items(conn, ("run", "import"), run_id)
        token = bearer(request)
        if not auth.is_launch(token):
            # What was set aside is named after its sender's files: only its sender's to see.
            mine = hashlib.sha256(str(token).encode()).hexdigest()
            theirs = {
                (row["run_id"], row["file"])
                for row in pending.set_aside_rows(project)
                if row["owner"] == mine
            }
            found = [
                i
                for i in found
                if not i["id"].startswith("unreadable/") or (run_id, i["id"]) in theirs
            ]
        return integrity.report(inventory.scope_of(run["header"]), run_id, found, items)

    @protected.get("/projects/{project_id}/jobs/{job_id}/inventory")
    def job_inventory(project_id: str, job_id: str, items: bool = True) -> dict:
        project = project_of(project_id)
        try:
            project.job(job_id)
        except ProjectError as exc:
            raise HTTPException(404, str(exc)) from exc
        with project.db() as conn:
            found = inventory.items(conn, ("job",), job_id)
        return integrity.report("job", job_id, found, items)

    verifying: set[str] = set()

    @protected.post("/projects/{project_id}/verify", dependencies=owner)
    def verify(project_id: str) -> StreamingResponse:
        """One JSON answer, after however long the files take to read: blank space, which JSON
        allows before it, is sent meanwhile so that no client gives up on a silent socket."""
        project = project_of(project_id)
        project.layout.require("originals")
        rt = runtime(project)
        key = str(project.path)
        with runtimes_lock:
            if key in verifying:
                raise HTTPException(409, "this project is being checked already")
            verifying.add(key)
        answer: dict = {}

        def progress(done: int, total: int) -> None:
            if done == total or done % 25 == 0:
                rt.publish("verify_progress", {"checked": done, "total": total})

        def work() -> None:
            try:
                found = inventory.verify_files(project, progress)
                inventory.record_verification(project, found)
                _say_was_on(project, found)
                if aside := pending.check_set_aside(project):
                    found["set_aside"] = aside
                bad = len(found["mismatch"]) + len(found["missing"])
                project.log(f"checked {found['checked']} stored files: {bad} wrong or gone")
                answer.update(found)
            except Exception as exc:
                log.exception("checking the files of %s failed", project.id)
                answer["detail"] = f"the check failed: {exc}"
            finally:
                verifying.discard(key)

        thread = threading.Thread(target=work, name=f"verify-{project.id}", daemon=True)
        thread.start()

        def body() -> Iterator[str]:
            while thread.is_alive():
                thread.join(VERIFY_HEARTBEAT_S)
                if thread.is_alive():
                    yield " "
            yield json.dumps(answer)

        return StreamingResponse(body(), media_type="application/json")

    def aside_row(project: Project, item: int) -> dict:
        for row in pending.set_aside_rows(project):
            if row["id"] == item and pending.set_aside_path(project, row).is_file():
                return row
        raise HTTPException(404, "no such file")

    @protected.get("/projects/{project_id}/set-aside", dependencies=owner)
    def set_aside_list(project_id: str) -> dict:
        found = pending.set_aside_view(project_of(project_id))
        return {"items": found, "count": len(found), "bytes": sum(i["bytes"] for i in found)}

    @protected.delete("/projects/{project_id}/set-aside/{item}", dependencies=owner)
    def set_aside_delete(project_id: str, item: int) -> dict:
        project = project_of(project_id)
        if project.protected:
            raise HTTPException(409, PROTECTED)
        row = aside_row(project, item)
        pending.forget_set_aside(project, row, delete_file=True)
        project.log(f"deleted {row['name']}, which could not be read")
        return {"ok": True}

    @protected.post("/projects/{project_id}/set-aside/{item}/retry", dependencies=owner)
    def set_aside_retry(project_id: str, item: int) -> dict:
        """Imports a file that could not be read, as it is now: a copy of it is staged and goes
        the way of any upload; the set-aside one goes when it is stored."""
        project = project_of(project_id)
        row = aside_row(project, item)
        source = pending.set_aside_path(project, row)
        moving = video_mod.is_video(row["name"])
        check = videos.why_unreadable if moving else why_unreadable
        if why := check(source):
            raise HTTPException(422, why)
        upload_id = new_id("upl")
        rt = hold_import(project)
        started = False
        try:
            folder = project.catalog_layout.where(f".uploads/{upload_id}")
            folder.mkdir(parents=True)
            path = folder / source.name
            shutil.copyfile(source, path)
            flush(path)
            sha = cs.sha256_file(path)
            names = {path: row["name"]}
            jobs = jobs_for(project, None, [path], names, staged=True) if moving else []
            for job in jobs:
                job.status = "unverified"
            upload = {"id": upload_id, "owner": row["owner"], "hashes": {path: sha}}
            upload |= {"reply": None, "replaces": row["id"]}
            started = True
            made = begin_import(
                project, rt, [] if moving else [path], None, {"source": "upload"},
                device="retry", staging=folder, names=names, clips=jobs,
                statuses={path: "unverified"}, upload=upload,
            )  # fmt: skip
        finally:
            if not started:
                rt.import_lock.release()
        return made

    def put_aside(catalog: Path, upload_id: str) -> bool:
        """ "Put aside" on an unfinished import: nothing more is imported, and every file of it
        that is not stored is kept with what could not be read. False when nothing records it."""
        found = pending.uploads_of(catalog).get(upload_id)
        if found is None:
            return False
        project, record = found
        if project.path.parent != catalog:
            raise HTTPException(409, "its project was deleted: restore it first")
        rt = hold_import(project)
        try:
            staging = project.catalog_layout.where(record["staging"])
            under = next(
                (g["run_id"] for g in (*record["runs"], *record["clips"]) if g.get("made")),
                upload_id,
            )
            why = "put aside: its import was not finished"
            names = {f["file"]: f["name"] for f in record["files"]}
            state = pending.account(project, record)
            for name, where in state.items():
                if where in ("staged", "changed"):
                    pending.set_aside(
                        project, under, staging / name, names[name], why, record.get("owner")
                    )
            for group in record["clips"]:
                kept = videos.video_path(project, group["run_id"] or under, group["name"])
                if state[group["file"]] == "missing" and kept.is_file():
                    pending.set_aside(project, under, kept, group["name"], why, record.get("owner"))
            for run_id in project.open_runs():
                if run_id in {g["run_id"] for g in (*record["runs"], *record["clips"])}:
                    break_off(project, run_id)
            pending.remove(project, upload_id)
            if staging.is_dir() and not [
                p
                for p in staging.iterdir()
                if p.suffix != ".part" and p.name not in pending.OWN_FILES
            ]:
                shutil.rmtree(staging)
            project.log(f"put aside the unfinished import {upload_id}")
        finally:
            rt.import_lock.release()
        return True

    @protected.get("/projects/{project_id}/preview")
    def preview(project_id: str) -> dict:
        rt = runtime(project_of(project_id))
        # Read first: an event numbered above it may or may not be in the snapshot, none at or
        # below it is missing.
        seq = bus.last_seq(project_id)
        return {**rt.snapshot(), "seq": seq}

    @protected.get("/projects/{project_id}/gaps")
    def gaps(project_id: str) -> dict:
        rt = runtime(project_of(project_id))
        seq = bus.last_seq(project_id)
        return {**rt.gaps(), "seq": seq}

    # Workflows (recon.workflows): the system set and a person's own.

    def used_by() -> dict[str, dict[str, list[dict]]]:
        """The open catalog's projects by workflow and version: ids are unique only within one."""
        out: dict[str, dict[str, list[dict]]] = {}
        for p in [] if quiet.blocked(store.root) else store.list():
            if p.workflow is None:
                continue
            versions = out.setdefault(p.workflow["id"], {})
            versions.setdefault(str(p.workflow["version"]), []).append({"id": p.id, "name": p.name})
        return out

    def one_workflow(wid: str, version: int | None = None) -> dict:
        doc = workflows.get(wid, version)
        keys = ("id", "name", "system", "version", "description", "based_on")
        return {
            **{k: doc[k] for k in keys},
            "server": doc.get("server"),
            "versions": workflows.versions(wid),
            "steps": wf.resolve(doc),
        }

    @protected.get("/workflows")
    def workflow_list() -> dict:
        """The workflows are the Studio's; `used_by` counts the open catalog's projects."""
        uses = used_by()
        elsewhere: Counter[str] = Counter()
        for catalog in catalogs.all():
            if catalog.id == catalogs.open_id:
                continue
            try:
                elsewhere.update(wid for _, wid in home_mod.recorded_workflows(catalog.path))
            except OSError:  # not counted; deleting says so
                pass
        keys = ("id", "name", "system", "version", "description")
        return {
            "catalogue": wf.catalogue(presets.own_ids()),
            "workflows": [
                {
                    **{k: w[k] for k in keys},
                    "used_by": uses.get(w["id"], {}),
                    "used_elsewhere": elsewhere[w["id"]],
                }
                for w in workflows.latest()
            ],
        }

    @protected.post("/workflows", dependencies=owner)
    def workflow_create(body: WorkflowBody) -> dict:
        source = _chosen(workflows, body.source)
        with _workflow_errors():
            return one_workflow(workflows.create(body.name, source)["id"])

    @protected.post("/workflows/import", dependencies=owner)
    def workflow_import(file: UploadFile = File(...)) -> dict:  # noqa: B008
        data = file.file.read(MAX_WORKFLOW_BYTES + 1)
        if len(data) > MAX_WORKFLOW_BYTES:
            raise HTTPException(422, "a workflow file is at most 1 MB")
        try:
            doc = json.loads(data)
        except ValueError as exc:
            raise HTTPException(422, f"not a JSON file: {exc}") from exc
        with _workflow_errors():
            return one_workflow(workflows.import_document(doc)["id"])

    @protected.get("/workflows/{workflow_id}")
    def workflow_get(workflow_id: str, version: int | None = None) -> dict:
        with _workflow_errors():
            return one_workflow(workflow_id, version)

    @protected.put("/workflows/{workflow_id}", dependencies=owner)
    def workflow_save(workflow_id: str, body: WorkflowSave) -> dict:
        with _workflow_errors():
            chosen = {"server": body.server} if "server" in body.model_fields_set else {}
            named = chosen.get("server")
            if named and named != workflows.get(workflow_id).get("server"):
                if servers.get(catalogs.home, named) is None:
                    raise HTTPException(422, "server: no server of this Studio has that id")
            workflows.save(workflow_id, body.steps, body.name, body.description, **chosen)
            return one_workflow(workflow_id)

    @protected.delete("/workflows/{workflow_id}", dependencies=owner)
    def workflow_delete(workflow_id: str, force: bool = False) -> dict:
        with _workflow_errors():
            if not workflows.get(workflow_id)["system"]:
                check_unused(workflow_id, force)
            workflows.delete(workflow_id)
        return {"deleted": workflow_id}

    def check_unused(workflow_id: str, force: bool) -> None:
        """Refuses while a project of any catalog records this workflow. `force` passes over the
        catalogs that are not there, never over a use that is found."""
        using, unchecked = [], []
        for catalog in catalogs.all():
            try:
                if quiet.blocked(catalog.path):
                    unchecked.append(f"cannot check {catalog.name}: it is being moved")
                    continue
                found = home_mod.recorded_workflows(catalog.path)
            except OSError:
                why = "cannot be read" if catalog.path.is_dir() else "is not there"
                unchecked.append(f"cannot check {catalog.name}: its folder {why}")
                continue
            using += [f"{n} (catalog {catalog.name})" for n, wid in found if wid == workflow_id]
        if using:
            raise HTTPException(
                409, f"the workflow is used by {', '.join(using)}: move them to another first"
            )
        if unchecked and not force:
            raise HTTPException(409, "; ".join(unchecked))

    @protected.get("/workflows/{workflow_id}/export")
    def workflow_export(workflow_id: str, version: int | None = None) -> Response:
        with _workflow_errors():
            doc = workflows.export(workflow_id, version)
        name = f"{doc['id']}.recce-workflow.json"
        return Response(
            json.dumps(doc, indent=2),
            media_type="application/json",
            headers={"Content-Disposition": f'attachment; filename="{name}"'},
        )

    @protected.get("/notifications")
    def notifications(limit: int = 50) -> dict:
        return notices.list(limit)

    class ReadBody(BaseModel):
        ids: list[str] | None = None  # none: all

    @protected.post("/notifications/read", dependencies=owner)
    def notifications_read(body: ReadBody) -> dict:
        return {"marked": notices.mark_read(body.ids), **notices.list(0)}

    @protected.get("/projects/{project_id}/advice")
    def capture_advice(project_id: str, kind: str | None = None) -> dict:
        """What to change in the next capture (recon.advice), for the Studio and the phone."""
        if kind is not None and kind not in advice_mod.KINDS:
            raise HTTPException(422, f"kind must be one of {list(advice_mod.KINDS)}")
        return runtime(project_of(project_id)).advice(kind)

    earlier_refused = "only the Studio itself opens an earlier pass"

    def named_pass(request: Request, project: Project, rec: str | None) -> Path | None:
        """`passes.folder_of`, for the routes a phone reads too: it follows the newest alone."""
        if rec is not None and phone_of(request) is not None:
            raise HTTPException(403, earlier_refused)
        return passes.folder_of(project, rec)

    def phone_may_read(request: Request, project: Project, folder: str) -> None:
        """A phone's product files are the newest finished full pass's: no other
        reconstruction's, a preview's included."""
        if phone_of(request) is None:
            return
        newest = passes.folder_of(project, None)
        if newest is None or newest.name != folder:
            raise HTTPException(403, earlier_refused)

    @protected.get("/projects/{project_id}/datasheet")
    def datasheet(request: Request, project_id: str, reconstruction: str | None = None) -> dict:
        rt = runtime(project_of(project_id))
        folder = named_pass(request, rt.project, reconstruction)
        sheet = rt.full_datasheet(folder)
        kind = "full" if sheet else "preview"
        # A named pass without a datasheet is not answered with the preview's.
        sheet = sheet or (None if reconstruction else rt.preview_datasheet())
        if not sheet:
            raise HTTPException(404, "no datasheet yet")
        scales = measure_api.Scales(rt.project, rt.snapshot)
        rec = reconstruction or scales.current()[kind] or measure.PREVIEW
        shown = measure_api.presented(sheet, scales.effective(rec))
        judged_on = None
        if kind == "full":
            judged_on = folder or rt.project.latest_reconstruction("full", status="done")
        shown = check_points.in_sheet(rt.project, judged_on, shown)
        if kind == "full" and (found := placement.stated(sheet)):
            shown["outcome"] = found
        if kind == "full" and phone_of(request) is None:
            rec_dir = folder or rt.project.latest_reconstruction("full", status="done")
            view_copies.offer(rt.project, rec_dir, shown)
            if job := products_mod.job_of_pass(rt.project, folder):
                shown["job"] = job
        frame = shown.get("frame")
        if phone_of(request) is not None and isinstance(frame, dict):
            # Where the capture was, on a map: not for a paired phone.
            shown["frame"] = {k: v for k, v in frame.items() if k != "georeference"}
        states = shown.get("product_states")
        if phone_of(request) is not None and isinstance(states, list):
            shown["product_states"] = [
                {k: v for k, v in state.items() if k != "previous"}
                for state in states
                if isinstance(state, dict)
            ]
        return shown

    @protected.get("/projects/{project_id}/full-pass/cameras")
    def full_pass_cameras(
        request: Request, project_id: str, reconstruction: str | None = None
    ) -> dict:
        """The latest full pass's cameras and points, or the named one's, in its frame, and the
        preview's frame mapped onto it."""
        project = project_of(project_id)
        rec = named_pass(request, project, reconstruction)
        if rec is not None:
            project.layout.require("results")
        if rec is None or not (rec / "datasheet.json").is_file():
            raise HTTPException(404, "no full pass yet")
        sheet = json.loads((rec / "datasheet.json").read_text())
        found = {"cameras": [], "points": None}
        if (rec / "cameras.json").is_file():
            try:
                found = pass_cameras.parse((rec / "cameras.json").read_bytes())
            except ValueError as exc:  # a folder that came in with an archive
                log.warning("%s: its cameras are not used: %s", rec, exc)
        photos = {(p["run"], p["id"]): p for p in project.photos()}
        for cam in found["cameras"]:
            photo = photos.get((cam["run_id"], cam["photo_id"]))
            cam["upright"] = photo is not None and not renditions.from_phone(photo)
        own = pass_cameras.own_frame(sheet)
        return {
            "reconstruction": rec.name,
            "frame": pass_cameras.frame(sheet),
            "own_frame": own,
            "cameras": found["cameras"],
            "points": found["points"],
            "from_preview": pass_cameras.from_preview(
                runtime(project).snapshot()["cameras"], found["cameras"], own
            ),
            "photographs": placement.standing(project, rec),
        }

    def event_stream(source: EventBus, key: str, token: str | None) -> StreamingResponse:
        queue = source.subscribe(key)

        async def stream():
            try:
                yield ": connected\n\n"
                while True:
                    try:
                        frame = await asyncio.wait_for(queue.get(), 15)
                    except TimeoutError:
                        frame = ": keepalive\n\n"
                    if frame is None:  # the Studio is stopping
                        return
                    if not auth.known(token):  # the phone was removed while it listened
                        return
                    yield frame
            finally:
                source.unsubscribe(key, queue)

        return StreamingResponse(
            stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @api.get("/projects/{project_id}/events", dependencies=[Depends(require_auth)])
    async def events(project_id: str, request: Request) -> StreamingResponse:
        project_of(project_id)
        return event_stream(bus, project_id, bearer(request))

    @api.get("/events", dependencies=[Depends(require_auth)])
    async def studio_events(request: Request) -> StreamingResponse:
        return event_stream(studio_bus, "studio", bearer(request))

    running: dict[str, jobs_mod.JobControl] = {}

    def start_job(project: Project, rt: ProjectRuntime, job_id: str, link: dict, **kw):
        def linked() -> bool:
            return servers.find(catalogs.home, link["server"]) is not None

        control = running[job_id] = jobs_mod.JobControl(
            project, rt, job_id, link["server"], link["token"], linked
        )
        threading.Thread(
            target=_job_thread, args=(control,), kwargs=kw, name=f"fullpass-{job_id}", daemon=True
        ).start()

    def tell_omitted(project: Project, job_id: str, said: str) -> None:
        project.log(f"full pass {job_id}: {said}")
        notices.add(
            "job_omitted",
            "warning",
            f"Full pass of {project.name}: {said}",
            "The job's inventory names them.",
            f"/projects/{project.id}/jobs",
        )

    def _job_thread(
        control: jobs_mod.JobControl,
        products: list[str] | None = None,
        resume: str | None = None,
        params: dict | None = None,
        leave_out: bool = False,
        snapshot: dict | None = None,
        from_scratch: bool = False,
        keep_cameras: bool = False,
    ):
        """Run a full pass, or with `resume` (the server's job id) follow one already started."""
        project, rt, job_id = control.project, control.rt, control.job_id
        stages: list[dict] = []

        def publish(
            state: str,
            progress: float,
            result: dict | None = None,
            error: str | None = None,
            new_stages: list[dict] | None = None,
        ):
            nonlocal stages
            stages = stages if new_stages is None else new_stages
            project.update_job(job_id, state, progress, result, error, new_stages)
            rt.publish(
                "job_status",
                {"job_id": job_id, "state": state, "progress": progress, "stages": stages}
                | ({"error": error} if error else {}),
            )

        client = None
        reached = 0.0
        try:
            client = client_factory(control.server, control.token)

            def told(state, progress, new_stages=None):
                nonlocal reached
                control.check()
                reached = progress
                publish(state, progress, new_stages=new_stages)

            if resume:
                result = follow_job(
                    project,
                    client,
                    resume,
                    told,
                    poll_interval_s,
                    check=control.check,
                    job_id=job_id,
                    on_silent=lambda said: publish("running", reached, error=said),
                )
            else:
                told("running", 0.0)
                rt.drain()
                result = run_full_pass(
                    project,
                    client,
                    snapshot or rt.snapshot(),
                    told,
                    poll_interval_s,
                    products=products,
                    leave_out=leave_out,
                    on_started=lambda sj: control.posted(client, sj, notices),
                    check=control.check,
                    params=params,
                    job_id=job_id,
                    on_omitted=partial(tell_omitted, project, job_id),
                    on_silent=lambda said: publish("running", reached, error=said),
                    from_scratch=from_scratch,
                    keep_cameras=keep_cameras,
                )
            if used := project.job_workflow(job_id).get("develop"):
                renditions.record_provenance(project, result["reconstruction"], used)
            kinds = ("mesh_textured", "mesh_dense", "points", "splat")
            made = [k for k in kinds if result.get(k)]
            none = "mesh" if result.get("mesh") else "the cameras and their points"
            with _done_bell(notices, project, job_id, "Products: " + (", ".join(made) or none)):
                publish("done", 1.0, result)
                project.log(f"full pass {job_id} done: {result['reconstruction']}")
        except (ServerError, JobCancelledError, httpx.HTTPError, OSError, KeyError,
                ValueError, LocationError) as exc:  # fmt: skip
            with control.lock:
                if control.swallows(exc):
                    return
                # Of a server's refusal the words are enough; of anything else, the place.
                place = not isinstance(exc, (ServerError, JobCancelledError, httpx.HTTPError))
                log.warning("full pass %s failed: %r", job_id, exc, exc_info=place)
                jobs_mod.after_failure(project, job_id, exc, client, clock())
                publish("failed", 0.0, error=str(exc) or exc.__class__.__name__)
            notices.add("job_failed", "error", f"Full pass of {project.name} failed",
                        (str(exc) or exc.__class__.__name__)[:300],
                        f"/projects/{project.id}/jobs")  # fmt: skip
        except Exception as exc:
            # Anything else, such as a locked catalog, would end the thread with the job still
            # "running" for ever; the job fails with the reason and the traceback is logged.
            with control.lock:
                if control.swallows(exc):
                    return
                log.exception("full pass %s failed unexpectedly", job_id)
                jobs_mod.give_up(project, job_id, client)
                publish("failed", 0.0, error=f"{exc.__class__.__name__}: {exc}")
        finally:
            running.pop(job_id, None)
            if client is not None:
                client.close()

    late_look = threading.Lock()

    def follow_late() -> None:
        """Follows again a job that lapsed leases failed, once its server has taken it up: the
        same server job, never a new one."""
        if closing.is_set() or not late_look.acquire(blocking=False):
            return
        try:
            if quiet.blocked(store.root):
                return
            for folder in jobs_mod.noted_folders(store.root):
                # Counted in like a request: a move that starts now waits for this, and one that
                # has the catalog already is not written under.
                if quiet.enter(folder.parent, "late-results"):
                    continue
                try:
                    _follow_late(Project(folder))
                except Exception:  # one broken project does not stop the rest
                    log.exception("looking for a late result in %s failed", folder)
                finally:
                    quiet.leave(folder.parent, "late-results")
        finally:
            late_look.release()

    def _follow_late(project: Project) -> None:
        called_off, job = jobs_mod.late_jobs(project, clock())
        for old in called_off:
            link = servers.find(catalogs.home, old["server"])
            jobs_mod.call_off(project, old["job_id"], link, client_factory)
        # One whose thread has not ended yet is looked at the next time.
        if job is None or job["job_id"] in running:
            return
        link = servers.find(catalogs.home, job["server"])
        if link is None:
            return
        state = jobs_mod.server_state(job["server_job"], link, client_factory)
        if state not in ("queued", "running", "done"):
            return
        # A new pass starts under the same lock: the catalog and the project are looked at again.
        with switch_lock:
            if closing.is_set() or project.path.parent != store.root or not project.path.is_dir():
                return
            if quiet.blocked(store.root) or jobs_mod.late_jobs(project, clock())[1] != job:
                return
            job_id = job["job_id"]
            project.update_job(job_id, "running", job["progress"])
            jobs_mod.forget_lapse(project, job_id)
            project.log(f"full pass {job_id}: the server took it up again")
            start_job(project, runtime(project), job_id, link, resume=job["server_job"])

    app.state.follow_late = follow_late

    def check_answers(link: dict) -> None:
        """A pass is not started against a server that does not answer."""
        try:
            with client_factory(link["server"], link["token"]) as client:
                r = client.get("health", timeout=SHORT)
            why = None if r.status_code == 200 else f"HTTP {r.status_code}"
        except (httpx.HTTPError, ValueError, OSError) as exc:
            why = str(exc) or exc.__class__.__name__
        if why:
            raise HTTPException(
                502, f"the server {link['label']} does not answer, so nothing was started: {why}"
            )

    def check_takes_cameras_alone(project: Project, wanted: list[str], link: dict) -> None:
        has_depth = any(p["depth_file"] for p in project.photos())
        if job_products(wanted, has_depth):
            return
        with client_factory(link["server"], link["token"]) as client:
            if takes(client, "cameras_only"):
                return
        raise HTTPException(
            409,
            f"the server {link['label']} is older than a pass of cameras alone and would refuse"
            " it, so nothing was started: update the server, or switch a product on",
        )

    def check_computes_from_scratch(body: FullPassBody, link: dict) -> None:
        if not body.from_scratch:
            return
        with client_factory(link["server"], link["token"]) as client:
            if takes(client, "from_scratch"):
                return
        raise HTTPException(
            409,
            f"the server {link['label']} is older than this option and would reuse an earlier"
            " result, so nothing was started: update the server",
        )

    def server_of(ref: dict) -> tuple[dict, str | None]:
        """The server the project's workflow runs on, and what to tell when it is gone."""
        named = workflows.get(ref["id"], ref["version"]).get("server")
        link, said = servers.chosen(catalogs.home, named)
        if link is None:
            raise HTTPException(409, "no Recce server linked: add one in Settings")
        if why := local.why_not(catalogs.home, link):
            raise HTTPException(409, why)
        return link, said

    @protected.post("/projects/{project_id}/full-pass", dependencies=owner)
    def full_pass(project_id: str, body: FullPassBody, request: Request) -> dict:
        with switch_lock:
            return start_full_pass(project_id, body, here=import_api.is_local(request))

    def start_full_pass(
        project_id: str,
        body: FullPassBody,
        off: tuple[str, ...] = (),
        recorded: str | None = None,
        here: bool = False,
        ref: dict | None = None,
        snapshot: dict | None = None,
    ) -> dict:
        """`off`: product steps of the project's workflow this job goes without; an addition
        sets its own. `recorded`: the shipped workflow the job is of, where that is not the
        project's. `ref` and `snapshot`: a job tried again keeps its workflow version and its
        description of the capture."""
        project = project_of(project_id)
        if project.photo_count() == 0:
            raise HTTPException(409, "the project has no photographs")
        if project.photo_count() == project.rejected_count():
            raise HTTPException(409, "every photograph of the project is rejected")
        if project.running_job():
            raise HTTPException(409, "a job is already running for this project")
        project.layout.require("originals")
        project.layout.require("results", write=True)
        _refuse_forgotten(project)
        ref = dict(ref or project.workflow)
        add = _added(body)
        # An addition makes what was named and what the pass holds, not all the workflow has on.
        has_depth = any(p["depth_file"] for p in project.photos())
        off = phone_passes.base_off(has_depth) if add else off
        products, params, resolved = _from_workflow(workflows, ref, project=project, off=off)
        link, gone = server_of(ref)
        check_answers(link)
        check_computes_from_scratch(body, link)
        adding = _adding(project, ref, add, link, off) if add else {}
        if add:
            steps = adding["steps"]
            products, params, resolved = _from_workflow(workflows, ref, steps, project, off)
        # Read now: the workflow may be saved again or deleted while the pass runs.
        used_workflow = workflows.get(ref["id"], ref["version"])
        asked = {"workflow": {"id": ref["id"], "version": ref["version"]}, "recorded": recorded}
        asked |= {"off": list(off), **body.model_dump()}
        # The pass an addition is for: tried again, it is for that one or none.
        asked["onto"] = adding.get("onto")
        ref, params = _recorded_as(workflows, recorded, ref, params)
        wanted = products if body.products is None else body.products
        check_takes_cameras_alone(project, wanted, link)
        programs.require(
            link, project, wanted, params, here=here,
            extras_may_go=body.products is None, adding=bool(add),
        )  # fmt: skip
        check_fits(project, link, wanted, params, adding=bool(add))
        node, keeps, unchosen = _chosen_node(project, body.node, link)
        params = params | ({"node": node} if node else {})
        rt = runtime(project)
        used = renditions.used_recipes(project)
        job_id = project.create_job(
            "full_pass", link["server"], ref | ({"develop": used} if used else {})
        )
        _keep_choice(project, keeps, unchosen)
        _record_from_scratch(project, job_id, body)
        retry.keep(project, job_id, **asked)
        products_mod.remember(project, job_id, server={"id": link["id"]})
        chosen = pass_record.begin(project, ref, used_workflow, resolved)
        products_mod.remember(project, job_id, chosen=chosen)
        if previous := adding.get("previous"):
            products_mod.remember(project, job_id, previous=previous)
        if adding.get("had_pass"):
            products_mod.remember(project, job_id, add=add)
        said_first = [said for said in (gone, unchosen) if said]
        if notes := [*said_first, *adding.get("dropped", [])]:
            products_mod.remember(project, job_id, notes=notes)
            project.set_job_warnings(job_id, notes)
            for said in notes:
                project.log(f"full pass {job_id}: {said}")
        start_job(
            project,
            rt,
            job_id,
            link,
            products=wanted,
            params=params,
            leave_out=body.products is None,
            snapshot=adding.get("snapshot") or snapshot,
            from_scratch=body.from_scratch,
            keep_cameras="previous" in adding,
        )
        # An earlier pass that lapsed is cancelled on its server, not on this request's time.
        moves.beside(follow_late, "late-results")
        if not add:
            return {"job_id": job_id}
        return {"job_id": job_id, "redo": adding["redo"]}

    def nodes_of(link: dict, timeout: tuple | None = None) -> dict | None:
        client = client_factory(link["server"], link["token"])
        try:
            return programs.as_if_installed(link, nodes_view(client, timeout))
        finally:
            client.close()

    def _chosen_node(
        project: Project, asked: str | None, link: dict
    ) -> tuple[str | None, dict | None, str | None]:
        """`runs_on.resolve` for this project on this server."""
        wanted = asked if asked is not None else (project.runs_on or {}).get("key")
        if wanted in (None, runs_on.AUTOMATIC):
            return runs_on.resolve(asked, project.runs_on, None, True, link["label"])
        with client_factory(link["server"], link["token"]) as client:
            takes_it = takes(client, runs_on.FEATURE)
        return runs_on.resolve(asked, project.runs_on, nodes_of(link), takes_it, link["label"])

    def _keep_choice(project: Project, keeps: dict | None, unchosen: str | None) -> None:
        """Remember the computer chosen; one that cannot be used is said."""
        if keeps != project.runs_on:
            project.set_runs_on(keeps)
        if unchosen:
            notices.add(
                "job_omitted",
                "warning",
                f"Full pass of {project.name}: {unchosen}",
                "Choose a computer again where you start a pass.",
                f"/projects/{project.id}",
            )

    @protected.get("/projects/{project_id}/runs-on", dependencies=owner)
    def runs_on_choice(project_id: str, add: Annotated[list[str] | None, Query()] = None) -> dict:
        """What the confirm step offers: the computers, each with what it cannot make of this
        pass (`add`: of these products added to the last one)."""
        project = project_of(project_id)
        kept = project.runs_on
        found = {"options": [], "chosen": runs_on.AUTOMATIC, "said": None}
        try:
            link, _ = server_of(dict(project.workflow))
            view = nodes_of(link, SHORT)
            steps = _added(FullPassBody(add=add)) if add else []
            has_depth = any(p["depth_file"] for p in project.photos())
            off = phone_passes.base_off(has_depth) if steps else ()
            made, params, _ = _from_workflow(workflows, dict(project.workflow), steps, project, off)
            size = pass_size(project, params.get("working_size"))
        except (HTTPException, ServerError):
            return found  # the start says why
        with client_factory(link["server"], link["token"]) as client:
            takes_it = takes(client, runs_on.FEATURE)
        if takes_it:
            stages = phone_passes.stages_of(job_products(made, has_depth), has_depth)
            if steps:
                stages = [products_mod.STAGE_OF[step] for step in steps]
            needs = {s: products_mod.need_gb(s, size, params) for s in stages}
            full = {}
            if "mesh/openmvs" in stages:
                full["mesh/openmvs"] = products_mod.full_gb(size, params, has_depth)
            found["options"] = runs_on.options(view, needs, params.get("targets") or {}, full)
        if kept:
            node = runs_on.find(view, kept["key"])
            if view is not None and node is None:
                found["said"] = runs_on.gone(kept["name"])
            elif takes_it:
                found["chosen"] = kept["key"] if node is None else runs_on.key_of(node)
        return found

    @protected.post("/projects/{project_id}/jobs/{job_id}/automatic", dependencies=owner)
    def continue_on_automatic(project_id: str, job_id: str) -> dict:
        """The running pass stops waiting for its computer: any node takes what is left."""
        project = project_of(project_id)
        try:
            job = project.job(job_id)
        except ProjectError as exc:
            raise HTTPException(404, str(exc)) from exc
        link = servers.find(catalogs.home, job["server"])
        remote = project.server_job(job_id)
        if job["state"] not in ("queued", "running") or link is None or not remote:
            raise HTTPException(409, "this pass is not waiting on a server")
        try:
            with client_factory(link["server"], link["token"]) as client:
                resp = client.post(f"jobs/{remote}/automatic")
        except (httpx.HTTPError, OSError, ValueError) as exc:
            raise HTTPException(502, f"the server did not answer: {exc}") from exc
        if resp.status_code != 200:
            raise HTTPException(409, _detail(resp) or f"HTTP {resp.status_code}")
        project.log(f"full pass {job_id}: continued on Automatic")
        return {"job_id": job_id}

    def check_fits(
        project: Project, link: dict, wanted: list[str], params: dict, adding: bool
    ) -> None:
        """409 when no node could ever hold a stage the pass cannot do without."""
        if (view := nodes_of(link)) is None:
            return
        has_depth = any(p["depth_file"] for p in project.photos())
        try:
            size = pass_size(project, params.get("working_size"))
        except ServerError as exc:
            raise HTTPException(422, str(exc)) from exc
        wanted = job_products(wanted, has_depth)
        if why := products_mod.too_large(wanted, has_depth, params, view, size, adding):
            raise HTTPException(409, why)

    def _adding(
        project: Project, ref: dict, add: list[str], link: dict, off: tuple[str, ...]
    ) -> dict:
        """What a job that adds products to the last pass runs with; 409 when what was asked
        for cannot be made."""
        # With steps switched off, what the pass holds is switched on again: it is compared too.
        held_on = products_mod.held_steps(products_mod.latest_sheet(project)[1])
        _, params, resolved = _from_workflow(workflows, ref, [*add, *held_on], project, off)
        if "fused" in add and not any(p["depth_file"] for p in project.photos()):
            raise HTTPException(409, "The fused mesh needs depth; these photographs have none")
        view = nodes_of(link)
        of = {"size": pass_size(project, params.get("working_size")), "params": params}
        if view is not None and (why := products_mod.refusal(add, resolved, view, **of)):
            raise HTTPException(409, why)
        previous, sheet = products_mod.latest_sheet(project)
        why = previous and products_mod.why_stale(project, sheet, previous, params)
        # What the pass holds is asked for again (a cache hit) where a listed node can make it,
        # and else is carried over as it is stored. A server that lists no nodes may have none:
        # then only a pass that is made again, with nothing to carry, asks.
        if view is None:
            held = products_mod.held_steps(sheet) if why else []
        else:
            held = [
                s
                for s in products_mod.held_steps(sheet)
                if not products_mod.refusal([s], resolved, view, **of)
            ]
        steps = [*add, *held]
        if previous is None:
            return {"steps": steps, "redo": False}
        had = {"had_pass": True, "onto": previous.name}
        if why:
            dropped = products_mod.not_kept(sheet, steps, why, resolved, view or {}, **of)
            return had | {"steps": steps, "redo": True, "dropped": dropped}
        return had | {
            "steps": steps,
            "redo": False,
            "snapshot": products_mod.kept_snapshot(previous),
            "previous": previous.name,
        }

    def phone_start(project_id: str, what: str | None = None, add: str | None = None) -> dict:
        if add:
            return start_full_pass(project_id, FullPassBody(add=[add]))
        if what == phone_passes.FIRST_LOOK:
            return start_full_pass(
                project_id,
                FullPassBody(),
                off=phone_passes.PRODUCT_STEPS,
                recorded=phone_passes.CAMERAS_WORKFLOW,
            )
        return start_full_pass(project_id, FullPassBody())

    def phone_nodes(project: Project) -> dict | None:
        link, _ = server_of(dict(project.workflow))
        return nodes_of(link, SHORT)

    def with_label(job: dict) -> dict:
        link = servers.find(catalogs.home, job["server"])
        return job | {"server_label": link["label"] if link else None}

    def job_outcome(project: Project, job: dict) -> dict:
        if job["kind"] != "full_pass" or job["state"] != "done":
            return {}
        rec = project.job(job["job_id"])["result"].get("reconstruction")
        folder = project.reconstruction(rec) if isinstance(rec, str) else None
        return placement.passed(folder)

    @protected.get("/projects/{project_id}/jobs")
    def jobs(project_id: str) -> list[dict]:
        project = project_of(project_id)
        return [
            with_label(j)
            | {"on_server": bool(project.server_job(j["job_id"]))}
            | job_outcome(project, j)
            | retry.offer(project, j)
            for j in project.jobs()
        ]

    @protected.post("/projects/{project_id}/jobs/{job_id}/retry", dependencies=owner)
    def retry_job(project_id: str, job_id: str, request: Request) -> dict:
        with switch_lock:
            asked, snapshot = retry.asked_of(project_of(project_id), workflows, job_id)
            # The computer is the project's choice of today, not the failed job's.
            again = [k for k in FullPassBody.model_fields if k in asked and k != "node"]
            body = FullPassBody(**{k: asked[k] for k in again})
            return start_full_pass(
                project_id,
                body,
                off=tuple(asked.get("off") or ()),
                recorded=asked.get("recorded"),
                here=import_api.is_local(request),
                ref=asked["workflow"],
                snapshot=snapshot,
            )

    @protected.delete("/projects/{project_id}/jobs/{job_id}/server", dependencies=owner)
    def delete_server_job(project_id: str, job_id: str) -> dict:
        """What a finished job left on its server is deleted there; the project keeps the job
        and what came home of it."""
        project = project_of(project_id)
        try:
            job = project.job(job_id)
        except ProjectError as exc:
            raise HTTPException(404, str(exc)) from exc
        return {"freed_bytes": _forget_remote(project, job)}

    @protected.get("/projects/{project_id}/jobs/{job_id}")
    def job(project_id: str, job_id: str) -> dict:
        project = project_of(project_id)
        try:
            return with_label(project.job(job_id))
        except ProjectError as exc:
            raise HTTPException(404, str(exc)) from exc

    @protected.post("/projects/{project_id}/jobs/{job_id}/cancel", dependencies=owner)
    def cancel_job(project_id: str, job_id: str) -> dict:
        project = project_of(project_id)
        try:
            job = project.job(job_id)
        except ProjectError as exc:
            raise HTTPException(404, str(exc)) from exc
        state = job["state"]
        lapsed = state == "failed" and jobs_mod.lapse_note(project, job_id) is not None
        if state in ("queued", "running") or lapsed:
            try:
                state = jobs_mod.cancel(project, runtime(project), job, running.get(job_id),
                                        servers.find(catalogs.home, job["server"]),
                                        client_factory)  # fmt: skip
            except ServerError as exc:
                raise HTTPException(502, str(exc)) from exc
        return {"job_id": job_id, "state": state}

    def _forget_remote(project: Project, job: dict) -> int:
        if job["state"] in ("queued", "running"):
            raise HTTPException(409, "the job is still running: cancel it first")
        remote = project.server_job(job["job_id"])
        if not remote:
            raise HTTPException(409, "nothing of this job is on a server any more")
        link = servers.find(catalogs.home, job["server"])
        if link is None:
            raise HTTPException(
                409, f"the job ran on {job['server']}, which is not linked: link it in Settings"
            )
        # Cancelled first: deleted or not, it is not to be taken up again.
        jobs_mod.call_off(project, job["job_id"], link, client_factory)
        try:
            with client_factory(link["server"], link["token"]) as client:
                resp = client.delete(f"jobs/{remote}")
            # The server's own "no such job" means it is gone already. Any other 404 is a server
            # without the route, and everything of the job is still there.
            gone = resp.status_code == 404 and _detail(resp) == "no such job"
            if resp.status_code != 200 and not gone:
                said = _detail(resp) or f"HTTP {resp.status_code}"
                raise HTTPException(502, f"the server did not delete the job: {said}")
            freed = resp.json().get("freed_bytes", 0) if resp.status_code == 200 else 0
        except (httpx.HTTPError, OSError, ValueError) as exc:
            raise HTTPException(502, f"the server did not delete the job: {exc}") from exc
        project.set_server_job(job["job_id"], None)
        jobs_mod.forget_lapse(project, job["job_id"])
        project.log(f"deleted job {job['job_id']} from the server")
        return freed if isinstance(freed, int) else 0

    def _who_opens(url: str, judged: str | None = None) -> dict:
        """Who can follow a share link: the server's word, else the link's own address."""
        reach = judged if judged in addresses.WORDS else addresses.reach(url)
        words = NETWORK_ONLY if reach == "network" else addresses.WORDS[reach]
        return {"reach": reach, "reach_words": words}

    def share_link(server: str | None) -> dict | None:
        """The link to the server a share records; a share from before that is the default's."""
        if not server:
            return servers.default(catalogs.home)
        return servers.find(catalogs.home, server)

    def last_ran_on(project: Project) -> str | None:
        return next((j["server"] for j in project.jobs() if j["state"] == "done"), None)

    @protected.get("/projects/{project_id}/shares")
    def list_shares(project_id: str) -> list[dict]:
        project = project_of(project_id)
        shares = project.shares()
        # Views are the gateway's, read through the server. Unknown (null) when there is no token
        # for the server a share lives on, or the server is too old to list.
        found = {x["share_id"]: share_link(x["server"]) for x in shares}
        used = {sid: link and (link["server"], link["token"]) for sid, link in found.items()}
        views: dict[str, int] = {}
        for link in {used[x["share_id"]] for x in shares if not x["revoked_at"]} - {None}:
            client = client_factory(*link)
            try:
                resp = client.get("shares")
                if resp.status_code == 200:
                    views.update({x["share_id"]: x["views"] for x in resp.json()})
            except (httpx.HTTPError, OSError, ValueError, KeyError, TypeError):
                pass
            finally:
                client.close()
        for x in shares:
            x["views"] = views.get(x["share_id"]) if used[x["share_id"]] else None
            # Who can follow the link, judged from its address as the server judges its own.
            x |= _who_opens(x["url"])
        return shares

    @protected.delete("/projects/{project_id}/shares/{share_id}", dependencies=owner)
    def revoke_share(project_id: str, share_id: str) -> dict:
        project = project_of(project_id)
        share = next((x for x in project.shares() if x["share_id"] == share_id), None)
        if share is None:
            raise HTTPException(404, f"no share {share_id}")
        if share["revoked_at"]:
            return {"ok": True, "revoked_at": share["revoked_at"]}
        link = share_link(share["server"])
        if link is None:
            if not share["server"]:
                raise HTTPException(409, "no Recce server linked: add one in Settings")
            raise HTTPException(
                409,
                f"the share lives on {share['server']}, which is not linked: link it in Settings"
                " and remove it then",
            )
        server = (link["server"], link["token"])
        client = client_factory(*server)
        try:
            resp = client.delete(f"shares/{share_id}")
            # The server's own "no such share" means it is gone already. Any other 404 is a
            # server without the route, and the share is still public.
            gone = resp.status_code == 404 and _detail(resp) == "no such share"
            if resp.status_code not in (200, 204) and not gone:
                raise HTTPException(
                    502, f"the server did not remove the share: HTTP {resp.status_code}"
                )
        except (httpx.HTTPError, OSError) as exc:
            raise HTTPException(502, f"the server failed to remove the share: {exc}") from exc
        finally:
            client.close()
        revoked_at = project.revoke_share(share_id)
        project.log(f"removed share {share_id}")
        return {"ok": True, "revoked_at": revoked_at}

    @protected.post("/projects/{project_id}/shares", dependencies=owner)
    def create_share(project_id: str, body: ShareBody) -> dict:
        project = project_of(project_id)
        rt = runtime(project)
        _check_share_options(body)
        link = servers.for_share(catalogs.home, last_ran_on(project))
        if link is None:
            raise HTTPException(409, "no Recce server linked: add one in Settings")
        server = (link["server"], link["token"])
        rec = project.latest_reconstruction("full", status="done")
        if rec is not None:
            project.layout.require("results")
        mesh = share_mod.share_mesh_path(rec / "products") if rec else None
        sheet = rt.full_datasheet()
        if rec is None or mesh is None or sheet is None:
            raise HTTPException(409, _unshared(rec is not None and sheet is not None))
        numbers = {p["id"]: p["idx"] for p in project.photos()}
        # The size as it stands now: a distance its author gave since the pass is part of it.
        found = measure_api.Scales(project, rt.snapshot).effective(rec.name)
        own = str((sheet.get("scale") or {}).get("statement") or "")
        if said := share_mod.scale_sentence(found, own):
            sheet = {**sheet, "scale": {"statement": said}}
            if found["state"] in ("from-reference", "from-bars", "from-points"):
                sheet["limits"] = measure_api.sized_limits(sheet.get("limits"))
        sheet = check_points.in_sheet(project, rec, sheet)
        try:
            glb = share_mod.to_glb(mesh.read_bytes(), mesh.suffix)
        except share_mod.MeshError as exc:
            raise HTTPException(422, str(exc)) from exc
        bundle = share_mod.build_bundle(glb, sheet, numbers)
        client = client_factory(*server)
        try:
            sha = put_blob(client, bundle)
            options = {"password": body.password, "expires_in_s": body.expires_in_s}
            resp = client.post(
                "shares",
                json={"bundle": sha, "kind": body.kind, **{k: v for k, v in options.items() if v}},
            )
            if resp.status_code not in (200, 201):
                raise HTTPException(502, f"the server refused the share: HTTP {resp.status_code}")
            answer = resp.json()
            if body.expires_in_s and not answer.get("expires_at"):
                # A server that predates expiry ignored the lifetime: the link would never end.
                # Take it down rather than leave a link that outlives what was asked.
                client.delete(f"shares/{answer['share_id']}")
                raise HTTPException(502, "the server does not enforce expiry; update it first")
        except (ServerError, httpx.HTTPError, KeyError, ValueError) as exc:
            raise HTTPException(502, f"the server failed the share: {exc}") from exc
        finally:
            client.close()
        url = urljoin(server[0].rstrip("/") + "/", answer["url"])
        share_id = answer.get("share_id") or new_id("shr")
        project.add_share(share_id, url, body.kind, rec.name, server[0], answer.get("expires_at"))
        project.log(f"published a share of {rec.name}")
        # Who can open it, as the server judges its own address; else judged from the link.
        said = _who_opens(url, answer.get("reach"))
        return {"url": url, "share_id": answer.get("share_id"), **said}

    @api.get(
        "/projects/{project_id}/thumbs/{run_id}/{photo_id}", dependencies=[Depends(require_auth)]
    )
    def thumb(project_id: str, run_id: str, photo_id: str, size: int = THUMB_PX) -> Response:
        """A small JPEG of one photograph; made on this machine at first request, cached."""
        if size not in (THUMB_PX, LARGE_THUMB_PX):
            raise HTTPException(422, f"a thumbnail is {THUMB_PX} or {LARGE_THUMB_PX} px")
        project = project_of(project_id)
        # Only names the catalog holds: never a path built from the request.
        run_of(project, run_id)
        if not project.has_photo(run_id, photo_id):
            raise HTTPException(404, "no such photograph")
        try:
            developed = renditions.developed_path(
                project, run_id, photo_id, long_side=WORKING_LONG_SIDE
            )
        except LocationError:
            raise
        except Exception as exc:  # LibRaw's errors have no common base with OSError
            raise HTTPException(404, "the photograph cannot be read") from exc
        recipe = None if developed is None else developed.parent.parent.name.split("-")[0]
        source = developed or renditions.original_path(project, run_id, photo_id)
        upright = thumbnails.stored_turned(source) and not renditions.from_phone(
            project.photo(run_id, photo_id)
        )
        stem = Path(photo_id).stem + ("_up" if upright else "")
        named = f"recce/thumbs/{run_id}/{thumbnails.name_of(stem, size, recipe)}"
        out = project.layout.where(named)
        if not (project.layout.available("caches") and out.is_file()):
            if not project.layout.available("caches", write=True):
                # Made again for each request until the caches can be written.
                made = thumbnails.render(source, size, upright)
                fresh = {"Cache-Control": "no-cache"}
                return Response(made, media_type="image/jpeg", headers=fresh)
            thumbnails.make(source, out, size, upright)
        # The address stays when the recipe changes, so a developed one is asked for again.
        headers = {"Cache-Control": "no-cache"} if developed else None
        return FileResponse(out, media_type="image/jpeg", headers=headers)

    @api.get("/projects/{project_id}/files/{path:path}", dependencies=[Depends(require_auth)])
    def files(request: Request, project_id: str, path: str):
        project = project_of(project_id)
        # Only products leave this route: never originals, catalogs or notes.
        if layout.kind_of(path) != "results":
            raise HTTPException(404, "no such file")
        project.layout.require("results")
        target = project.layout.where(path).resolve()
        allowed = project.layout.where("recce/reconstructions").resolve()
        try:
            rel = target.relative_to(allowed)
        except ValueError:
            raise HTTPException(404, "no such file") from None
        if len(rel.parts) < 3 or rel.parts[1] != "products":
            raise HTTPException(404, "no such file")
        phone_may_read(request, project, rel.parts[0])
        if not target.is_file():
            raise HTTPException(404, "no such file")
        return FileResponse(target)

    def left_open(rt: ProjectRuntime) -> bool:
        """Whether a runtime still has a capture, an upload or an import coming to it."""
        path = rt.project.path
        with uploads_lock:
            uploading = any(u["path"] == path for u in uploads.values())
        try:
            capturing = bool(rt.project.open_runs())
        except sqlite3.Error:  # its folder is no longer there
            return False
        return uploading or capturing or rt.import_lock.locked()

    def close(rt: ProjectRuntime) -> None:
        # What is queued for the preview lands first.
        rt.drain()
        rt.shutdown()
        for pool in (rt.placer, rt.executor, rt.surfacer):
            pool.shutdown(wait=True)

    # Projects being closed: no longer in `runtimes`, their files still open.
    closing_now: list[tuple[Path, threading.Thread]] = []

    def close_idle_runtimes() -> None:
        with runtimes_lock:
            idle = [key for key, rt in runtimes.items() if not left_open(rt)]
            closing = [runtimes.pop(key) for key in idle]
        closing_now[:] = [(path, t) for path, t in closing_now if t.is_alive()]
        for rt in closing:
            thread = threading.Thread(target=close, args=(rt,), name="close-project", daemon=True)
            closing_now.append((rt.project.path, thread))
            thread.start()

    def open_catalog(catalog_id: str) -> None:
        with switch_lock:
            target = catalogs.get(catalog_id)
            if target.id == catalogs.open_id:
                return
            if moves.running(target.id, catalogs.open_id):
                raise CatalogError("a move is running: open another catalog when it ends")
            if not target.path.is_dir():
                raise CatalogError(f"{target.path} is not there: is its disk connected?")
            if store.root in archiving:
                raise CatalogError("an import is running: open another catalog when it ends")
            # A catalog a move left half is not read: its projects are in two places.
            projects = [] if quiet.blocked(store.root) else store.list()
            for project in projects:
                rt = runtimes.get(str(project.path))
                work = "a full pass" if project.running_job() else None
                if work is None and rt is not None and rt.import_lock.locked():
                    work = "an import"
                if work:
                    raise CatalogError(
                        f"{work} is running for {project.name}: open another catalog when it ends"
                    )
            for project in projects:
                carried.update({(project.id, run): project.path for run in project.open_runs()})
            opened = ProjectStore(target.path, create=False)
            catalogs.set_open(target.id)
            store.current = opened
            spool.point()
            close_idle_runtimes()
            recover_imports()
            try:
                resume_jobs()
            except Exception:  # a broken project must not undo the switch
                log.exception("resuming unfinished jobs failed")
            studio_bus.publish("studio", "catalog_opened", open_catalog_id())

    def remove_catalog(
        catalog_id: str, delete_files: bool, confirm: str, give_up_move: bool = False
    ) -> dict:
        with switch_lock:
            folder = catalogs.get(catalog_id).path
            stuck = False
            if moves.running(catalog_id) or moves.open_of(catalog_id):
                # A catalog whose folder is gone may leave the list: nothing of it is touched.
                if moves.running(catalog_id) or delete_files or folder.is_dir():
                    why = "a move of this catalog is not over: resume or discard it first"
                    raise CatalogError(why)
                if moves.half_done(catalog_id) and not give_up_move:
                    raise CatalogError(
                        "a move of this catalog renamed some files and did not finish: connect"
                        " its disk first, or confirm giving it up"
                    )
                stuck = True
            with runtimes_lock:
                inside = {k: rt for k, rt in runtimes.items() if rt.project.path.parent == folder}
            if delete_files and any(rt.import_lock.locked() for rt in inside.values()):
                raise CatalogError("an import is still running in this catalog")
            if catalog_id != catalogs.open_id:  # remove() refuses the open one itself
                check_idle(folder, delete_files)
            locks.release(folder)
            writers.release(folder)
            gone = catalogs.remove(catalog_id, delete_files, confirm)
            if stuck:  # after every refusal: a catalog that stays keeps its move
                moves.forget(catalog_id)
            if not delete_files:
                return gone
            with runtimes_lock:
                for key, rt in inside.items():
                    runtimes.pop(key, None)
                    rt.shutdown()
            return gone

    def check_idle(folder: Path, delete_files: bool) -> None:
        """Refuses while something may still be written into a catalog that was left."""
        for project in ProjectStore(folder, create=False).list():
            try:
                still_open = project.open_runs()
            except sqlite3.Error as exc:
                raise CatalogError(f"cannot check {project.name}: {exc}") from exc
            if still_open:
                raise CatalogError(f"a run is still open for {project.name}: end it first")
        if not delete_files:
            return
        if backups.reading(folder):
            raise CatalogError("a backup of this catalog is being downloaded")
        if any(same_folder(root, folder) for root in archiving):
            raise CatalogError("an import is still running in this catalog")
        with uploads_lock:
            if any(same_folder(u["path"].parent, folder) for u in uploads.values()):
                raise CatalogError("an upload into this catalog is not finished")

    holdings.add_routes(protected, links, catalogs, project_of, owner)
    servers_api.add_routes(
        protected,
        links,
        owner,
        studio_name=name,
        phone_hosts=phone_hosts_now,
        machine_hosts=hosts or cached(lambda: default_hosts("0.0.0.0")),  # noqa: S104
        scheme=scheme,
        port=phone_port,
        tls=tls,
        agent_dist=agent_dist,
        more_of_nodes=programs_api.for_nodes,
    )

    def inside(catalog: Path, project: Path) -> bool:
        return catalog in (project.parent, project.parent.parent)

    def answers_for(params: dict[str, str]) -> Path | None:
        """The catalog a request belongs to when it is not the open one."""
        if upload_id := params.get("upload_id"):
            with uploads_lock:
                held = uploads.get(upload_id)
            path = held["path"] if held else dropped.get(upload_id)
        else:
            path = carried.get((params.get("project_id"), params.get("run_id")))
        return None if path is None else path.parent

    # Idle uploads a move forgot: a late file of one is told to wait while the move runs.
    dropped: dict[str, Path] = {}

    def loaded(catalog: Path) -> list[ProjectRuntime]:
        with runtimes_lock:
            return [rt for rt in runtimes.values() if inside(catalog, rt.project.path)]

    def live_uploads() -> set[str]:
        since = time.monotonic() - limits.UPLOAD_IDLE_S
        with uploads_lock:
            return {i for i, u in uploads.items() if u["touched"] > since}

    def working(folder: Path) -> str | None:
        """A thread at work in a catalog's files, or None."""
        if any(same_folder(root, folder) for root in archiving):
            return "an archive is being imported"
        if backups.reading(folder):
            return "a backup of it is being downloaded"
        if any(t.endswith("export") for t in quiet.answering(folder)):
            return "an export is running"
        for project in ProjectStore(folder, create=False).list():
            rt = runtimes.get(str(project.path))
            if str(project.path) in verifying:
                return f"the stored files of {project.name} are being checked"
            if rt is not None and rt.import_lock.locked():
                return f"an import is running for {project.name}"
            if any(c.project.path == project.path for c in list(running.values())):
                return f"a full pass is running for {project.name}"
        return None

    def move_busy(folder: Path) -> str | None:
        """What runs or is open in a catalog that a move must wait for, or None."""
        if why := working(folder):
            return why
        for project in ProjectStore(folder, create=False).list():
            if project.running_job():
                return f"a full pass is running for {project.name}"
            if still_open := project.open_runs():
                return f"the run {still_open[0]} of {project.name} has not ended"
        with uploads_lock:
            since = time.monotonic() - limits.UPLOAD_IDLE_S
            for held in uploads.values():
                if inside(folder, held["path"]) and held["touched"] > since:
                    return "an upload into this catalog is not finished"
        return None

    def close_projects(folder: Path) -> None:
        for rt in loaded(folder):
            rt.drain()  # outside the lock: a preview worker may want it
            with library._lock(rt.project):  # also the trash's
                rt.shutdown()
                for pool in (rt.placer, rt.executor, rt.surfacer):
                    pool.shutdown(wait=True)
            with runtimes_lock:
                runtimes.pop(str(rt.project.path), None)
        gc.collect()  # the preview's databases close with their objects

    def move_stop(folder: Path, move_id: str) -> None:
        """Closes what holds files of a catalog open: its previews and its idle uploads."""
        coaching.moved()
        locks.release(folder)
        writers.release(folder)
        for path, thread in list(closing_now):
            if inside(folder, path):
                thread.join()
        close_projects(folder)
        with uploads_lock:
            # Idle: their staging stays, listed for the person to clear.
            for upload_id in [i for i, u in uploads.items() if inside(folder, u["path"])]:
                dropped[upload_id] = uploads.pop(upload_id)["path"]
        shared = layout.of_catalog(folder)
        if shared.available("caches", write=True):
            shutil.rmtree(shared.where(".uploads/tmp"), ignore_errors=True)
        spool.point()
        if folder == store.root:  # other pages learn that it is moving
            studio_bus.publish("studio", "catalog_opened", open_catalog_id())

    def move_reopen(catalog_id: str) -> None:
        with switch_lock:
            if catalog_id == catalogs.open_id:
                store.current = ProjectStore(catalogs.open.path, create=False)
                spool.point()
                studio_bus.publish("studio", "catalog_opened", open_catalog_id())
        retry_later()  # what the move held up

    def finish_left(catalog: Path, upload_id: str) -> bool:
        """ "Finish importing" on a left-over upload; False when no record names it."""
        with switch_lock:
            found = pending.uploads_of(catalog).get(upload_id)
            if found is None:
                return False
            resume_upload(*found, resumed=False)
            return True

    def claim_upload(upload_id: str) -> bool:
        with uploads_lock:
            held = uploads.get(upload_id)
            if held is None:
                return True
            idle = held["touched"] <= time.monotonic() - limits.UPLOAD_IDLE_S
            if not idle or held["finishing"].locked():
                return False
            uploads.pop(upload_id)
            return True

    moves.host = Host(
        busy=move_busy,
        stop=move_stop,
        reopen=move_reopen,
        working=working,
        close=close_projects,
        adopt=partial(taking.Photographs, read_photograph, close_taken_run),
    )
    staging = storage_api.Staging(
        live_uploads=live_uploads,
        importing=lambda folder: any(rt.import_lock.locked() for rt in loaded(folder)),
        archiving=lambda folder: any(same_folder(root, folder) for root in archiving),
        claim=claim_upload,
        lock=switch_lock,
        finish=finish_left,
        put_aside=put_aside,
    )
    catalogs_api.add_routes(
        protected, catalogs, open_catalog, remove_catalog, require_owner, moves, staging
    )
    storage_api.add_routes(protected, catalogs, moves, staging, require_owner)
    backup_api.add_routes(
        protected,
        backups,
        catalogs=catalogs,
        moves=moves,
        store_of=lambda catalog: (
            store.current
            if catalog.id == catalogs.open_id
            else ProjectStore(catalog.path, create=False)
        ),
        switch_lock=switch_lock,
        archiving=archiving,
        workflows=workflows,
        presets=presets,
        owner=owner,
    )
    develop_api.add_routes(protected, project_of, workflows, presets, owner)
    library_api.add_routes(protected, project_of, runtime, runtimes, switch_lock, owner, phone_of)
    import_api.add_routes(protected, places, catalogs.home, owner)
    measure_api.add_routes(protected, project_of, runtime, owner, named_pass)
    shapes_of = shapes_api.add_routes(protected, project_of, runtime, owner, phone_of, shape_work)
    check_points.add_routes(
        protected, project_of, runtime, owner, named_pass, lambda request: phone_of(request) is None
    )
    sheet_look.add_routes(protected, project_of, named_pass, owner)
    photo_views.add_routes(protected, project_of, named_pass, owner)
    marks_api.add_routes(protected, project_of, runtime, owner, named_pass)
    bars_api.add_routes(protected, project_of, runtime, owner, named_pass)
    passes_of_phones = phone_passes.Studio(
        home=catalogs.home,
        project_of=project_of,
        sheet_of=lambda project: runtime(project).full_datasheet(),
        from_workflow=lambda project, add, off: _from_workflow(
            workflows, dict(project.workflow), add, project, off
        ),
        workflow_name=lambda project: workflows.get(
            project.workflow["id"], project.workflow["version"]
        )["name"],
        nodes=phone_nodes,
        start=phone_start,
        stop=cancel_job,
        pairings=auth.pairings,
        runs_on=lambda project: project.runs_on,
    )
    phone_passes.add_routes(protected, passes_of_phones, switch_lock, phone_of)
    phone_copies.add_routes(
        protected,
        project_of,
        runtime,
        catalogs.home / "phone-staging",
        partial(phone_passes.offered, passes_of_phones),
    )
    local_api.add_routes(protected, catalogs.home, owner)
    about_api.add_routes(protected, catalogs.home, owner, ui_dir)
    programs_api.add_routes(protected, programs, owner)
    studio_settings.add_routes(protected, catalogs.home, owner)
    setup_api.add_routes(
        protected,
        catalogs,
        auth,
        links,
        places,
        owner,
        studio_hosts=phone_hosts_now,
        scheme=scheme,
        port=phone_port,
        tls=tls,
        agent_dist=agent_dist or install.default_dist(),
    )

    activity.add_routes(
        protected,
        owner,
        traffic=traffic,
        catalogs=catalogs,
        moves=moves,
        runtimes=runtimes,
        runtimes_lock=runtimes_lock,
        imports=imports,
        uploads=uploads,
        uploads_lock=uploads_lock,
        archiving=archiving,
        backing_up=backups.folders,
        verifying=verifying,
        passes=running,
        open_root=lambda: store.root,
        downloading=programs.downloading,
    )

    coaching = agent_view.Coaching(quiet)
    findings_view.add_routes(protected, owner=owner, project_of=project_of, coaching=coaching)
    next_pass.add_routes(protected, project_of=project_of, coaching=coaching)
    passes.add_routes(protected, owner=owner, project_of=project_of, workflows=workflows)
    agent_view.add_routes(
        api,
        auth=auth,
        owner=owner,
        bearer=bearer,
        store=store,
        project_of=project_of,
        runtime=runtime,
        runtimes=runtimes,
        workflows=workflows,
        links=links,
        coaching=coaching,
        next_block=lambda pid, project: next_pass.answer(pid, project, coaching),
    )

    api.include_router(protected)
    app.include_router(api)

    def own_hosts() -> list[str]:
        loopback = ["127.0.0.1", "localhost", "::1"]
        public = [own_cert.host] if own_cert else []
        return [*offered_hosts(), *public, *loopback, socket.gethostname()]

    install.add_routes(app, agent_dist or install.default_dist(), tls, own_hosts)
    if ui_dir is not None:
        mount_ui(app, ui_dir)

    def count_expired() -> None:
        """One line to the owner when expired uploads pile up, at most once a week."""
        expired = []
        for catalog in catalogs.all():
            try:
                if not quiet.blocked(catalog.path):
                    listed = storage_api.abandoned(catalog.path, staging)
                    expired += [i for i in listed if i.get("expired")]
            except (OSError, LocationError):
                log.warning("%s cannot be counted", catalog.path, exc_info=True)
        total = sum(i["bytes"] for i in expired)
        if total <= limits.EXPIRED_NOTICE_BYTES:
            return
        stamp = catalogs.home / "expired-notice.json"
        try:
            last = float(json.loads(stamp.read_bytes())["at"])
        except (OSError, ValueError, KeyError, TypeError):
            last = 0.0
        if clock() - last < limits.EXPIRED_NOTICE_EVERY_S:
            return
        many = "1 upload" if len(expired) == 1 else f"{len(expired)} uploads"
        notices.add(
            "uploads_expired",
            "warning",
            f"Uploads that never finished hold {_size_words(total)}",
            f"{many} idle for over {limits.UPLOAD_EXPIRY_S // 86400} days. Settings lists what"
            " is left over; nothing is removed by itself.",
            "/settings",
        )
        atomic_write(stamp, json.dumps({"at": clock()}).encode())

    def count_daily(stop: threading.Event) -> None:
        wait = 3600.0
        while not stop.wait(wait):
            wait = 24 * 3600.0
            try:
                count_expired()
            except Exception:
                log.exception("counting the expired uploads failed")

    # Render nodes going offline or coming back become notices while a server is linked.
    app.state.notices = notices
    app.state.watched_nodes = links.watched_nodes
    app.state.node_watch_stop = threading.Event()

    def watched() -> list[dict]:
        # A node that comes back is what finishes a lapsed job: looked for on the same beat.
        follow_late()
        return links.watched_nodes()

    threading.Thread(
        target=watch_nodes, args=(notices, watched, app.state.node_watch_stop),
        name="node-watch", daemon=True,
    ).start()  # fmt: skip
    app.state.count_expired = count_expired
    looking = threading.Lock()

    def look_again() -> None:
        """One notice when files have appeared in a folder a move had left."""
        with looking:
            stamp = catalogs.home / "left-behind.json"
            try:
                told = set(json.loads(stamp.read_bytes()))
            except (OSError, ValueError, TypeError):
                told = set()
            found = moves.new_arrivals()
            new = [(name, path) for name, path in found if path not in told]
            if not new:
                return
            many = "1 file" if len(new) == 1 else f"{len(new)} files"
            notices.add(
                "left_behind",
                "warning",
                f"{many} appeared in a folder a move had left",
                f"In the catalog {new[0][0]}. Settings lists them, to take in or leave.",
                "/settings",
            )
            atomic_write(stamp, json.dumps([path for _, path in found]).encode())

    app.state.look_again = look_again
    threading.Thread(target=look_again, name="look-again", daemon=True).start()
    threading.Thread(target=count_daily, args=(closing,), name="expired-count", daemon=True).start()

    # A Studio that restarts mid-pass follows its unfinished jobs again through the server they
    # were sent to; one it cannot follow fails with the reason instead of showing "running".
    def resume_jobs() -> None:
        if quiet.blocked(store.root):  # a move left it half: followed after the resume
            return
        for project in store.list():
            for job in project.unfinished_jobs():
                if job["kind"] != "full_pass" or job["job_id"] in running:
                    continue
                link = servers.find(catalogs.home, job["server"])
                if not job.get("server_job") or link is None:
                    project.update_job(
                        job["job_id"], "failed", 0.0,
                        error="The Studio restarted and cannot follow this job ("
                        + ("its server job was not recorded" if not job.get("server_job")
                           else "its server is no longer linked")
                        + "); start the full pass again: finished stages are reused.",
                    )  # fmt: skip
                    continue
                start_job(project, runtime(project), job["job_id"], link, resume=job["server_job"])
        # It asks the servers: not on the start's time.
        moves.beside(follow_late, "late-results")

    recover_imports()
    try:
        resume_jobs()
    except Exception:  # a broken catalog must not stop the Studio from starting
        log.exception("resuming unfinished jobs failed")

    return app


def mount_ui(app: FastAPI, ui_dir: Path) -> None:
    """Serve the built web UI at /; any path that is not a file gets index.html (UI routes)."""
    root = ui_dir.resolve()
    index = root / "index.html"
    if not index.is_file():
        raise FileNotFoundError(f"no built UI at {root}; run npm run build in apps/studio")

    @app.get("/{path:path}", include_in_schema=False)
    def ui(path: str) -> FileResponse:
        target = (root / path).resolve()
        if target.is_relative_to(root) and target.is_file():
            return FileResponse(target)
        return FileResponse(index)
