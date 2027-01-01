"""The Recce server's HTTP API (Contract 3 of the E2E-1 build plan)."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import io
import json
import logging
import os
import re
import secrets
import shutil
import sys
import time
import zipfile
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field, StrictBool, StrictInt

from .. import SERVER_PROTOCOL, __version__, decode, limits
from ..limits import LimitError
from ..safe import UnsafeNameError, errors_without_input, safe_name
from ..share.access import (
    MAX_PASSWORD_CHARS,
    MetaMissingError,
    hash_password,
    read_meta,
    read_views,
    remove_share_files,
)
from ..share.bundle import SHARE_ID_BYTES, BundleError, unpack_bundle
from ..share.gateway import create_gateway
from ..stages import STAGES, ParamError, check_job_params
from ..tlspin import TlsIdentity, cert_file_pin
from . import addresses, imagesize
from .access import OWNER_HEADER, OWNER_KEY, Guard, caller, declare
from .accounting import DIMENSIONS, month_start
from .config import ServerConfig
from .coordinator import (
    DENSE_PRODUCTS,
    PRODUCTS,
    SFM_JOB_PARAMS,
    Coordinator,
    ForbiddenError,
    JobError,
    LeaseError,
    LoginError,
    OutputError,
    recipe_stages,
)
from .housekeeping import CommandError
from .members import (
    OWNER,
    Claim,
    FailureLimit,
    PairingGuard,
    RemovedError,
    TooManyJobsError,
    address_problem,
    invitation_line,
)
from .store import BlobStore, HashMismatchError, StorageFullError, check_disk, is_sha256

_MAX_LISTED = 64  # stages, backends, outputs, node names: far above what there is
_MAX_TEXT = 500  # a reason
_MAX_ERROR = 4000
_SHARE_ID = re.compile(f"[0-9a-f]{{{SHARE_ID_BYTES * 2}}}")
MIN_SHARE_PASSWORD_CHARS = 8
MAX_SHARE_LIFETIME_S = 365 * 86400
_MAX_BYTES = 2**60
_MEMBER_LIMITS = ("weight", "max_running_jobs", "max_stored_gb", "max_open_jobs")
_CLOCK_TIME = r"^([01][0-9]|2[0-3]):[0-5][0-9]$"


log = logging.getLogger("recon.server")


class PairingStartBody(BaseModel):
    # What the code will pair. It is the code's to say, not the client's: whoever holds a node's
    # pairing line must not be able to ask for more.
    role: Literal["studio", "node"] = "node"


class PairBody(BaseModel):
    code: str
    client_name: str = "client"
    # A node or a Studio pairing again sends its old token, which this pairing replaces: one
    # login each, a node's pause kept.
    replaces: str | None = None


class ReplaceBody(BaseModel):
    replaces: str


class ProjectLabel(BaseModel):
    """What the Studio calls the project a job is of: shown back to its member alone."""

    id: str = Field(max_length=64)
    name: str = Field(default="", max_length=200)  # empty from a Studio that does not own it
    studio: str = Field(default="", max_length=64)


class JobBody(BaseModel):
    project: ProjectLabel | None = None
    kind: str
    inputs: dict[str, Any] = Field(default_factory=dict)
    recipe: str
    params: dict[str, Any] = Field(default_factory=dict)


class RegisterBody(BaseModel):
    name: str
    backends: list[str] = Field(default_factory=lambda: ["cpu"])
    memory_gb: float | None = None
    stages: list[str]
    # What the machine reported (OS, architecture, cores, memory, tools, version), for the Studio.
    machine: dict[str, Any] = Field(default_factory=dict)
    # {stage: version} of the stages offered; an agent that sends none is behind for all.
    versions: dict[str, str] = Field(default_factory=dict)


class NodeLimits(BaseModel):
    keep_results_h: int = Field(ge=0, le=_MAX_BYTES)
    cache_max_gb: float = Field(ge=0, le=1e9)
    cache_max_days: int = Field(ge=0, le=_MAX_BYTES)
    memory_gb: float | None = Field(default=None, ge=0, le=1e9)
    threads: int | None = Field(default=None, ge=0, le=_MAX_BYTES)


class HoldsBody(BaseModel):
    """What a node says it has on its disk."""

    cache_bytes: int = Field(ge=0, le=_MAX_BYTES)
    cache_cap_bytes: int = Field(ge=0, le=_MAX_BYTES)
    cache_entries: int = Field(ge=0, le=_MAX_BYTES)
    results: int = Field(ge=0, le=_MAX_BYTES)
    results_bytes: int = Field(ge=0, le=_MAX_BYTES)
    results_oldest_s: float | None = Field(default=None, ge=0)
    leftover_tasks: int = Field(ge=0, le=_MAX_BYTES)
    disk_free_bytes: int = Field(ge=0, le=_MAX_BYTES)
    running: bool = False
    limits: NodeLimits
    # What failed tasks left; None from a node that does not say.
    diagnosis: int | None = Field(default=None, ge=0, le=_MAX_BYTES)
    diagnosis_bytes: int | None = Field(default=None, ge=0, le=_MAX_BYTES)
    # The steps kept for a retry; None from a node that does not say.
    resume: int | None = Field(default=None, ge=0, le=_MAX_BYTES)
    resume_bytes: int | None = Field(default=None, ge=0, le=_MAX_BYTES)


class Outcome(BaseModel):
    id: str = Field(max_length=64)
    ok: bool
    freed_bytes: int | None = Field(default=None, ge=0, le=_MAX_BYTES)
    reason: str | None = Field(default=None, max_length=300)


class SaidByNode(BaseModel):
    holds: HoldsBody | None = None
    outcomes: list[Outcome] = Field(default_factory=list, max_length=10)


class LeaseBody(SaidByNode):
    agent_id: str
    # Why the node takes no work just now (ADR-0039); an older node never says.
    resting: str | None = Field(default=None, max_length=64)
    # It rests only for its battery, and takes what no other node can do (ADR-0045).
    battery_if_alone: bool = False


class HolderBody(BaseModel):
    agent_id: str


class HeartbeatBody(SaidByNode, HolderBody):
    on_battery: bool | None = None


class CommandBody(BaseModel):
    kind: str = Field(max_length=32)
    params: dict[str, Any] = Field(default_factory=dict, max_length=8)
    stop_task: StrictBool = False


class LateResultsBody(BaseModel):
    hours: StrictInt


class RemoveBody(BaseModel):
    member_id: str | None = Field(default=None, max_length=64)
    jobs: list[str] = Field(default_factory=list, max_length=10_000)
    shares: list[str] = Field(default_factory=list, max_length=10_000)
    older_than_days: float | None = Field(default=None, ge=0, le=100_000)
    uploads: StrictBool = False
    everything: StrictBool = False
    confirm: str = Field(default="", max_length=200)
    dry_run: StrictBool = False


class OutputBody(BaseModel):
    sha256: str
    bytes: int


class MeasuredBody(HolderBody):
    # The stage's peak resident memory, where the node measured it (an older one says nothing).
    peak_rss_bytes: int | None = Field(default=None, ge=0, le=_MAX_BYTES)


class CompleteBody(MeasuredBody):
    # The plain hash is what a node of one version behind sends.
    outputs: dict[str, str | OutputBody]


class MemoryBody(BaseModel):
    """The facts of a StageMemoryError; a field a node does not send is not known."""

    step: str | None = Field(default=None, max_length=64)
    limit_bytes: int | None = Field(default=None, gt=0, le=_MAX_BYTES)
    oom_confirmed: bool | None = None
    refused_before_start: bool | None = None
    need_gb: float | None = Field(default=None, gt=0, le=1e9, allow_inf_nan=False)


class FailBody(MeasuredBody):
    error: str
    retryable: bool = False
    # The node would not start it (over its own limit): another node's, and no attempt spent.
    not_this_node: bool = False
    memory: MemoryBody | None = None
    # What the stage recorded of each step it ran (ADR-0020).
    steps: list[dict[str, Any]] | None = Field(default=None, max_length=32)


class ShareBody(BaseModel):
    bundle: str
    kind: str = "anonymous"
    password: str | None = None
    expires_in_s: int | None = None


class InviteBody(BaseModel):
    name: str = ""
    # A member to give a new login to in place of the ones it has (a lost machine); no `name`.
    member_id: str | None = Field(default=None, max_length=64)
    # Where the friend's Studio is to reach this server: the owner's Studio knows, we do not.
    address: str = Field(max_length=_MAX_TEXT)


class ReserveBody(BaseModel):
    code: str = Field(max_length=_MAX_TEXT)


class PublicUrlBody(BaseModel):
    url: str | None = Field(default=None, max_length=_MAX_TEXT)


class ScoreSettingsBody(BaseModel):
    on: StrictBool


class RedeemBody(BaseModel):
    code: str = Field(max_length=_MAX_TEXT)
    name: str | None = None


class MemberSettingsBody(BaseModel):
    allows_owner_access: StrictBool


class MemberLimitsBody(BaseModel):
    weight: float | None = Field(default=None, ge=0.1, le=100, allow_inf_nan=False)
    max_running_jobs: int | None = Field(default=None, ge=1, le=1000)
    # None: the server's default (`settings/limits`).
    max_stored_gb: float | None = Field(default=None, ge=0, le=1e6, allow_inf_nan=False)
    max_open_jobs: int | None = Field(default=None, ge=0, le=100_000)


class LimitSettingsBody(BaseModel):
    max_stored_gb: float = Field(ge=0, le=1e6, allow_inf_nan=False)
    max_open_jobs: int = Field(ge=0, le=100_000)


class OwnerHoursBody(BaseModel):
    # The server's local time.
    start: str = Field(alias="from", pattern=_CLOCK_TIME)
    to: str = Field(pattern=_CLOCK_TIME)


class QueueSettingsBody(BaseModel):
    window_hours: float = Field(ge=1, le=720, allow_inf_nan=False)
    owner_hours: OwnerHoursBody | None


def _iso(ts: float | None) -> str | None:
    if ts is None:
        return None
    return datetime.fromtimestamp(ts, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _instant(text: str | None, what: str) -> float | None:
    """A date or a date and time, taken as UTC where it names no offset."""
    if not text:
        return None
    try:
        found = datetime.fromisoformat(text)
        return (found if found.tzinfo else found.replace(tzinfo=UTC)).timestamp()
    except (ValueError, OverflowError):
        raise HTTPException(422, f"{what} is a date (YYYY-MM-DD) or a date and time") from None


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


_PER_PHOTO = {
    "depth": "depth",
    "confidence": "confidence",
    "working_images": "image",
    # A second set of copies, developed for colour: texture and splat read them.
    "look_images": "look",
}
# `positions`: metres between the places the photographs were taken, never a place on a map.
# `solve`: what sfm/colmap reads in place of `preview` (ADR-0021).
_DOCUMENTS = ("intrinsics", "poses", "preview", "positions", "solve")
# The role of each input, by the start of its name (RFC-0022 section 1).
_ROLES = {"depth": "depth", "confidence": "confidence", "image": "working", "look": "look"}


class _RefusedError(ValueError):
    """A job's declarations disagree with each other or with what the server holds (422)."""


def _role(key: str) -> str:
    return _ROLES.get(key.split("/")[0], "document")


def _document_inputs(inputs: dict[str, Any], keep: Callable[[str, bytes], None]) -> dict[str, str]:
    named: dict[str, str] = {}
    for key in _DOCUMENTS:
        value = inputs.get(key)
        if isinstance(value, dict):
            data = json.dumps(value, sort_keys=True).encode()
            value = hashlib.sha256(data).hexdigest()
            keep(value, data)
        if value is not None:
            if not isinstance(value, str):
                raise ValueError(f"inputs.{key} must be a blob hash or an object")
            named[key] = value
    return named


def _photo_inputs(inputs: dict[str, Any], max_photos: int) -> dict[str, str]:
    named: dict[str, str] = {}
    twice: list[str] = []
    for key, prefix in _PER_PHOTO.items():
        entries = inputs.get(key, [])
        if not isinstance(entries, list):
            raise ValueError(f"inputs.{key} must be a list")
        if len(entries) > max_photos:
            raise LimitError(f"inputs.{key} lists over {max_photos} photographs")
        for i, entry in enumerate(entries):
            if not (
                isinstance(entry, dict)
                and entry.get("photo_id")
                and isinstance(entry.get("sha256"), str)
            ):
                raise ValueError(f"{key}[{i}] needs a photo_id and a sha256")
            # A photo id is unique only within its run (000001.png in every run).
            uid = safe_name(entry["photo_id"], what=f"{key}[{i}].photo_id")
            if entry.get("run_id"):
                uid = f"{safe_name(entry['run_id'], what=f'{key}[{i}].run_id')}/{uid}"
            name = f"{prefix}/{uid}"
            if name in named:
                twice.append(name)
            named[name] = entry["sha256"]
    if twice:
        raise _RefusedError(f"two inputs under one key: {sorted(set(twice))[:20]}")
    return named


def _task_inputs(
    inputs: dict[str, Any],
    max_photos: int,
    keep: Callable[[str, bytes], None],
    held: Callable[[list[str]], set[str]],
) -> tuple[dict[str, str], dict]:
    """Map a job's inputs (Amendment 1, item 3) to the first task's named blob hashes.

    `intrinsics`, `poses` and `preview` are JSON documents, given as a blob hash or inline (an
    inline one is stored here). Depth, confidence and working images are `[{photo_id, sha256}]`.
    `held` gives those of the hashes the caller may use: the answer for the others is the same
    whether the server holds them or not.
    """
    named = _document_inputs(inputs, keep) | _photo_inputs(inputs, max_photos)
    if not inputs.get("depth") and not inputs.get("working_images"):
        raise ValueError("inputs need depth or photographs: there is nothing to build from")
    if inputs.get("depth") and "preview" not in named and "poses" not in named:
        raise ValueError("inputs need a preview or poses: depth alone has no camera")
    bad = sorted(h[:80] for h in named.values() if not is_sha256(h))
    if bad:
        raise ValueError(f"not sha256 hashes: {bad[:20]}")
    usable = held(list(named.values()))
    missing = sorted(h for h in named.values() if h not in usable)
    if missing:
        raise ValueError(f"blobs not uploaded: {missing[:20]}")
    counts = {
        "photos": max(len(inputs.get("depth", [])), len(inputs.get("working_images", []))),
        "depth_maps": len(inputs.get("depth", [])),
        "confidence_maps": len(inputs.get("confidence", [])),
        "working_images": len(inputs.get("working_images", [])),
    }
    return named, counts


def _item_problem(key: str, item: dict, named: dict[str, str], store: BlobStore) -> str | None:
    sha, size, source = item.get("sha256"), item.get("bytes"), item.get("source_sha256")
    if key not in named:
        return "not among the job's inputs"
    if sha != named[key]:
        return "another sha256 than in the job's lists"
    if item.get("role") != _role(key):
        return f"its role is {_role(key)}"
    if type(size) is not int or size != store.size(sha):
        return f"{str(size)[:20]} bytes declared, {store.size(sha)} held"
    if source is not None and not is_sha256(source):
        return "source_sha256 is not a sha256"
    return None


def _declared_items(items: object, named: dict[str, str], store: BlobStore) -> list[dict]:
    """`inputs.items` checked against the per-role lists and the blobs held; only the fields of
    an item are kept."""
    if not isinstance(items, list) or len(items) > len(named):
        raise _RefusedError("inputs.items must list the job's inputs, each once")
    found: dict[str, dict] = {}
    wrong: list[str] = []
    for i, item in enumerate(items):
        key = item.get("key") if isinstance(item, dict) else None
        if not isinstance(key, str):
            raise _RefusedError(f"inputs.items[{i}] needs a key")
        if key in found:
            wrong.append(f"{key[:200]}: listed twice")
        elif problem := _item_problem(key, item, named, store):
            wrong.append(f"{key[:200]}: {problem}")
        else:
            found[key] = {"key": key, "role": _role(key)} | {
                k: item[k] for k in ("bytes", "sha256", "source_sha256") if item.get(k) is not None
            }
    # The documents may be left out; a photograph's files may not.
    listed = {item.get("key") for item in items}
    wrong += [f"{k}: no item" for k in named if k not in listed and _role(k) != "document"]
    if wrong:
        raise _RefusedError("inputs.items disagrees: " + "; ".join(wrong[:20]))
    return list(found.values())


def _omitted(omitted: object, max_photos: int) -> list[dict]:
    if not isinstance(omitted, list) or len(omitted) > max_photos:
        raise _RefusedError("inputs.omitted must be a list of {id, reason}")
    found = []
    for i, entry in enumerate(omitted):
        what = f"inputs.omitted[{i}]"
        if not (
            isinstance(entry, dict)
            and isinstance(entry.get("id"), str)
            and isinstance(entry.get("reason"), str)
        ):
            raise _RefusedError(f"{what} needs an id and a reason")
        # An id may carry its run, as an input's name does.
        for part in entry["id"].split("/", 1):
            safe_name(part, what=f"{what}.id")
        found.append({"id": entry["id"], "reason": _printable(entry["reason"], _MAX_TEXT)})
    return found


def _labelled(project: ProjectLabel | None) -> dict:
    """The job's `project` entry, printable and without what is empty; none where the Studio sent
    none."""
    if project is None:
        return {}
    said = project.model_dump()
    return {"project": {k: _printable(v, 200) for k, v in said.items() if v}}


def _printable(text: str, max_len: int) -> str:
    """Free text from a peer as it is stored and shown: one line, no control characters."""
    return "".join(c if c.isprintable() else " " for c in text[:max_len])


def _is_display_name(text: object) -> bool:
    """A node's or client's name: free text (never a path), so only its shape is held to."""
    return isinstance(text, str) and 0 < len(text) <= 128 and text.isprintable()


def _display_name(text: str, what: str) -> str:
    if not _is_display_name(text):
        raise HTTPException(422, f"{what} must be 1 to 128 printable characters")
    return text


class _Documents:
    """A job's inline documents, held in memory until the job is accepted: a refused job stores
    nothing, and the member's cap covers them (M5)."""

    def __init__(self, coord: Coordinator, store: BlobStore, member_id: str) -> None:
        self.coord, self.store, self.member_id = coord, store, member_id
        self.new: dict[str, bytes] = {}

    def keep(self, sha: str, data: bytes) -> None:
        self.coord.wanted([sha])
        if not (self.coord.granted(self.member_id, [sha]) and self.store.has(sha)):
            self.new[sha] = data

    def held(self, shas: list[str]) -> set[str]:
        self.coord.wanted(shas)
        stored = {h for h in self.coord.granted(self.member_id, shas) if self.store.has(h)}
        return stored | (set(shas) & set(self.new))

    def size(self, sha: str) -> int | None:
        return len(self.new[sha]) if sha in self.new else self.store.size(sha)

    def has(self, sha: str) -> bool:
        return sha in self.new or self.store.has(sha)

    def check_room(self) -> None:
        self.coord.check_room(self.member_id, sum(len(d) for d in self.new.values()))

    def write(self) -> None:
        """The bytes, before the job names them; the member's grant follows the job."""
        for sha, data in self.new.items():
            self.store.put(sha, data, compare=False)

    def grant(self) -> None:
        for sha in self.new:
            self.coord.keep_grant(self.member_id, sha)

    def drop(self) -> None:
        self.coord.discard(list(self.new))


def _owner_key(root: Path) -> str:
    """The server's secret, made once and readable by its user only."""
    path = root / OWNER_KEY
    with contextlib.suppress(FileExistsError):
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(secrets.token_urlsafe(32))
    return path.read_text().strip()


def _server_pin(cfg: ServerConfig) -> str | None:
    if cfg.tls_cert is None and cfg.tls_key is None:
        return None
    if cfg.tls_cert is None or cfg.tls_key is None or not cfg.tls_key.is_file():
        raise ValueError("TLS needs both a certificate and its key file")
    return cert_file_pin(cfg.tls_cert)


def _share_settings(body: ShareBody, member_id: str, now: float) -> dict[str, Any]:
    if body.kind not in ("anonymous", "protected"):
        raise HTTPException(400, "a share is anonymous or protected")
    settings: dict[str, Any] = {"kind": body.kind, "created_at": now, "member_id": member_id}
    if body.kind == "protected":
        if not body.password or not (
            MIN_SHARE_PASSWORD_CHARS <= len(body.password) <= MAX_PASSWORD_CHARS
        ):
            raise HTTPException(
                400,
                f"a protected share needs a password of {MIN_SHARE_PASSWORD_CHARS} to "
                f"{MAX_PASSWORD_CHARS} characters",
            )
        settings["password"] = hash_password(body.password)
    elif body.password is not None:
        raise HTTPException(400, "only a protected share takes a password")
    if body.expires_in_s is not None:
        if not 0 < body.expires_in_s <= MAX_SHARE_LIFETIME_S:
            raise HTTPException(400, "expires_in_s is between 1 second and 365 days")
        settings["expires_at"] = now + body.expires_in_s
    return settings


# Photographs in one call of the decoder: it has a time limit for each.
_SIZE_BATCH = 100


def _image_size(inputs: dict[str, str], store: BlobStore) -> tuple[int, int]:
    """The working photographs' long side and most pixels, from their headers, read by the
    decoder's process; 0 when none can be read."""
    paths = sorted({str(store.path(v)) for k, v in inputs.items() if k.startswith("image/")})
    side = pixels = 0
    for at in range(0, len(paths), _SIZE_BATCH):
        try:
            found = decode.call(imagesize.sizes, paths[at : at + _SIZE_BATCH])
        except (decode.DecodeError, decode.DecodeUnavailableError, OSError) as exc:
            log.warning("the photographs' size could not be read: %s", exc)
            continue
        side, pixels = max(side, found[0]), max(pixels, found[1])
    return side, pixels


def _check_targets(targets: object) -> None:
    """`{stage: [node name, ...]}`, each list with a name in it."""
    if not isinstance(targets, dict):
        raise ValueError("params.targets must be an object of stage to node names")
    if unknown := sorted(set(targets) - set(STAGES)):
        raise ValueError(f"params.targets: unknown stage {unknown}")
    for stage, names in targets.items():
        listed = isinstance(names, list) and 0 < len(names) <= _MAX_LISTED
        if not listed or not all(_is_display_name(n) for n in names):
            raise ValueError(f"params.targets[{stage}] must be a list of node names")


def _node_setting(params: dict) -> dict:
    """The render node the job names (ADR-0059), by its key."""
    if "node" not in params:
        return {}
    wanted = params.pop("node")
    if not isinstance(wanted, str) or not 0 < len(wanted) <= 64 or not wanted.isprintable():
        raise ParamError("params.node must be a node's key, as GET nodes lists it")
    return {"node": wanted}


def _job_settings(params: dict) -> dict:
    """What of a job's params is about the job, not about a stage: taken out of them, so that
    neither reaches a task's cache key."""
    found: dict = {}
    if "targets" in params:
        _check_targets(params["targets"])
        found["targets"] = params.pop("targets")
    found |= _node_setting(params)
    if "from_scratch" in params:
        wanted = params.pop("from_scratch")
        if not isinstance(wanted, bool):
            raise ParamError("params.from_scratch must be true or false")
        if wanted:
            found["from_scratch"] = True
    if "keep_cameras" in params:
        wanted = params.pop("keep_cameras")
        if not isinstance(wanted, bool):
            raise ParamError("params.keep_cameras must be true or false")
        if wanted:
            found["keep_cameras"] = True
    if "workflow" in params:
        ref = params.pop("workflow")
        if not (
            isinstance(ref, dict)
            and isinstance(ref.get("id"), str)
            and type(ref.get("version")) is int
        ):
            raise ValueError("params.workflow must be an id and a version")
        safe_name(ref["id"], what="params.workflow.id")
        found["workflow"] = {"id": ref["id"], "version": ref["version"]}
    return found


def _mark_extras(spec: dict, wanted: object) -> list[str]:
    """Put on the job the stages no pass waits for; what to say of those that cannot be. Such a
    stage is given up at once when no node could hold it. Which stages' failure the job survives
    is not the client's to say: the coordinator goes by the stage."""
    dense = list(DENSE_PRODUCTS.values())
    if not isinstance(wanted, list) or not all(s in dense for s in wanted):
        raise HTTPException(422, f"params.extras is a list of {' and '.join(dense)}")
    stages = recipe_stages(spec)
    found = [s for s in stages if s in wanted]
    if not found:
        return []
    if all(s in found for s in stages if s in dense):
        if "mesh/tsdf" not in stages:
            only = ", ".join(found)
            return [f"params.extras: {only} is the job's only product, so it is waited for"]
        found.append("sfm/colmap")  # nothing else needs the camera model
    spec["extras"] = found
    return []


def _unpacked_bytes(bundle: bytes) -> int:
    try:
        with zipfile.ZipFile(io.BytesIO(bundle)) as zf:
            return sum(i.file_size for i in zf.infolist())
    except zipfile.BadZipFile:
        return 0  # unpack_bundle says what is wrong


def _folder_bytes(folder) -> int:
    return sum(p.stat().st_size for p in folder.rglob("*") if p.is_file())


def _check_params(params: dict) -> None:
    """`check_job_params`, and `guided`: the server chooses it (`Coordinator._matching`), and a
    Studio that names it is obeyed."""
    rest = {k: v for k, v in params.items() if k != "guided"}
    if "guided" in params:
        STAGES["sfm/colmap"].params["guided"].check("guided", params["guided"])
    check_job_params(rest)


def _products(params: dict, has_depth: bool) -> list[str]:
    """The products a job asks for, checked against what its photographs allow."""
    products = params.pop("products", ["mesh_textured"] if has_depth else ["mesh_dense"])
    if not isinstance(products, list) or not all(isinstance(p, str) for p in products):
        raise HTTPException(400, "params.products must be a list of product names")
    unknown = sorted(set(products) - set(PRODUCTS))
    if unknown:
        raise HTTPException(400, f"params.products: unknown {unknown}; known {list(PRODUCTS)}")
    if not has_depth:
        if "mesh_textured" in products or "mesh" in products:
            raise HTTPException(400, "the fused mesh needs depth; these photographs have none")
    elif not products:
        raise HTTPException(400, f"params.products: ask for at least one of {list(PRODUCTS)}")
    return products


def _taken_params(stages: tuple[str, ...]) -> set[str]:
    """The job's parameters its stages use: a job that starts at the fusion hands its own on to
    it, and every job to its dense products and, for `SFM_JOB_PARAMS`, to the camera model."""
    taken = set(STAGES[stages[0]].params) if stages[0] != "sfm/colmap" else set()
    for stage in set(stages) & set(DENSE_PRODUCTS.values()):
        taken |= set(STAGES[stage].params)
    return taken | (set(SFM_JOB_PARAMS) if "sfm/colmap" in stages else set())


async def _claimed(coord: Coordinator, claim: Claim | None, chunks):
    """An upload's bytes. What it announced is held for it already, so that uploads side by side
    share the member's room; past that it asks for more as it grows."""
    total = 0
    async for chunk in chunks:
        total += len(chunk)
        if claim is not None and total > claim.bytes:
            await asyncio.to_thread(coord.claim_room, claim, total)
        yield chunk


def create_app(  # noqa: C901 -- one closure holds the route table
    config: ServerConfig | None = None, clock: Callable[[], float] = time.time
) -> FastAPI:
    cfg = config or ServerConfig()
    cfg.root.mkdir(parents=True, exist_ok=True)
    bundles_dir = cfg.bundles_dir or cfg.root / "bundles"
    store = BlobStore(cfg.root / "blobs")
    coord = Coordinator(
        cfg.root / "server.sqlite",
        clock,
        cfg.lease_s,
        cfg.max_attempts,
        store.size,
        store.get,
        store.remove,
    )
    coord.scores_allowed = cfg.score_nodes
    coord.guided_wait_s = cfg.guided_wait_s
    # A member's photographs are read in another process, never this one (M10).
    decode.isolate(True, scratch=cfg.root)

    def room(need: int) -> bool:
        try:
            check_disk(cfg.root, need)
        except StorageFullError:
            return False
        return True

    coord.room = room
    store.sweep_parts()
    coord.blob_hashes, coord.blob_mtime = store.hashes, store.mtime
    coord.blob_touch = store.touch
    pin = _server_pin(cfg)
    scheme = "https" if pin else "http"
    coord.identity = {
        "name": cfg.server_name,
        "pin": pin.removeprefix("sha256/")[:12] if pin else None,
    }
    coord.grant_stored_once(store.hashes)
    coord.collect_now_and_then()
    coord.size_shares(lambda share_id: _folder_bytes(bundles_dir / share_id))
    wrong_codes = FailureLimit(clock)
    codes = PairingGuard(coord, clock)

    app = FastAPI(title="Recce server", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.coordinator = coord
    app.state.store = store
    app.state.config = cfg
    app.state.pairing = codes.current

    def pairing_of(token: str) -> tuple[str, dict] | None:
        sha = _hash_token(token)
        found = coord.token(sha)
        if found is None:
            return None
        coord.note_use(sha, found["member_id"])
        return sha, found

    caps = {"json": cfg.max_json_bytes, "job": cfg.max_job_bytes}
    app.add_middleware(Guard, routes=app.router.routes, pairing_of=pairing_of, caps=caps)
    base = "/server/v1"

    @app.exception_handler(RequestValidationError)
    def unreadable(request: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse({"detail": errors_without_input(exc.errors())}, 422)

    @app.exception_handler(StorageFullError)
    def full(request: Request, exc: StorageFullError) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, 507)

    @app.exception_handler(TooManyJobsError)
    def too_many(request: Request, exc: TooManyJobsError) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, 429)

    @app.exception_handler(RemovedError)
    def removed_midway(request: Request, exc: RemovedError) -> JSONResponse:
        return JSONResponse({"detail": "missing or unknown bearer token"}, 401)

    @app.get(f"{base}/health")
    @caller("public")
    def health() -> dict:
        return {
            "ok": True,
            "name": cfg.server_name,
            "version": __version__,
            "protocol": SERVER_PROTOCOL,
            "features": [
                "members",
                "logins",
                "usage",
                "extras",
                "scores",
                "housekeeping",
                "holdings",
                "from_scratch",
                "positions",
                "precise_positions",
                "cameras_only",
                "rough_surface",
                "resting",
                "battery_if_alone",
                "splat_stats",
                "job_node",
            ],
            "scheme": scheme,
            "fingerprint": pin,
        }

    # Pairing: a code is shown on the server's own machine; exchanging it yields a bearer token.

    owner_key = _owner_key(cfg.root)

    def own_secret(request: Request) -> None:
        """For what makes its caller an admin: being on this machine is not enough."""
        if request.client and request.client.host == "testclient":  # no network is involved
            return
        if not secrets.compare_digest(
            request.headers.get(OWNER_HEADER, "").encode(), owner_key.encode()
        ):
            raise HTTPException(
                403, "only the server's own user may do this: use `recon server` as that user"
            )

    @app.post(f"{base}/pairing/start")
    @caller("owner")
    def pairing_start(request: Request, body: PairingStartBody | None = None) -> dict:
        # A node's code too: the node is given the owner's photographs.
        own_secret(request)
        code = f"{secrets.randbelow(10**6):06d}"
        role = (body or PairingStartBody()).role
        codes.start(code, role, cfg.pairing_ttl_s)
        # On a terminal only: a service's output is the log, which holds no code.
        if sys.stdout.isatty():
            print(f"recce-server pairing code: {code} (valid {cfg.pairing_ttl_s} s)", flush=True)
        log.info("pairing started (%s)", role)
        return {
            "code": code,
            "expires_in_s": cfg.pairing_ttl_s,
            "fingerprint": pin,
            "scheme": scheme,
            "role": role,
        }

    # The installer says its code before it downloads hundreds of megabytes: the code then lasts
    # the download. Guesses count as at /pair.
    @app.post(f"{base}/pair/reserve")
    @caller("public")
    def reserve(body: ReserveBody, request: Request) -> dict:
        source = request.client.host if request.client else ""
        with codes.lock:
            role, problem = codes.check(body.code, source)
            if role is None:
                log.info("pairing refused from %s: %s", source, problem[1])
                raise HTTPException(*problem)
            codes.reserve(body.code)
        return {"role": role}

    @app.post(f"{base}/pair")
    @caller("public")
    def pair(body: PairBody, request: Request) -> dict:
        source = request.client.host if request.client else ""
        with codes.lock:  # one code is spent once, and guesses do not run side by side
            role, problem = codes.check(body.code, source)
            if role is None:
                log.info("pairing refused from %s: %s", source, problem[1])
                raise HTTPException(*problem)
            client_name = _display_name(body.client_name, "client_name")
            old = _hash_token(body.replaces) if body.replaces else None
            # Refused before the code is spent: the Studio pairs again without `replaces`.
            if old and role == "studio" and not coord.is_studio_login(old, OWNER):
                raise HTTPException(409, "this code cannot replace that login: it is left as it is")
            codes.spend(body.code)
            token = secrets.token_urlsafe(32)
            coord.add_token(_hash_token(token), client_name, role)
            # A node's code takes no Studio's login with it, a member's no more than the owner's.
            if old and (role == "studio" or not coord.is_any_studio_login(old)):
                coord.replace_token(old, _hash_token(token))
        log.info("paired: %s as %s", client_name, role)
        return {
            "token": token,
            "server_name": cfg.server_name,
            "fingerprint": pin,
            "scheme": scheme,
            "role": role,
            "protocol": SERVER_PROTOCOL,
        }

    # Blobs: a member reads what it sent or what was made for it (a grant), the owner also what
    # a member opens to them; a node reads the inputs of the task it holds and writes while it
    # holds one.

    def may_read(request: Request, sha256: str) -> bool:
        who = request.state
        held = coord.holds_input(who.token_sha, sha256)
        if who.role == "node":
            if not held:
                raise HTTPException(403, "not an input of a task this node holds")
            return True
        return held or bool(coord.granted(who.member_id, [sha256]))

    def grants_uploads(request: Request) -> bool:
        who = request.state
        if who.role == "node":
            return False
        return who.role == "studio" or not coord.worked_for_others(who.token_sha)

    @app.put(f"{base}/blobs/{{sha256}}", status_code=201)
    @caller("paired", body="stream")
    async def put_blob(sha256: str, request: Request) -> Response:
        # Every call that takes the coordinator's lock is made off the event loop.
        who = request.state
        if who.role == "node" and not await asyncio.to_thread(coord.holds_a_task, who.token_sha):
            raise HTTPException(403, "a node uploads only while it holds a task")
        if not is_sha256(sha256):
            raise HTTPException(400, "not a lower-case hex sha256")
        # A token from before roles may be a node's.
        cap = cfg.max_studio_blob_bytes if who.role == "studio" else cfg.max_output_bytes
        said = request.headers.get("content-length", "")
        size = int(said) if said.isdigit() else 0
        if size > cap:
            raise HTTPException(413, f"the upload is over the limit of {cap} bytes")
        check_disk(store.root, size)
        member = who.member_id
        known = bool(member and await asyncio.to_thread(coord.granted, member, [sha256]))
        grants = await asyncio.to_thread(grants_uploads, request)
        claim = Claim(member, sha256) if grants and member and not known else None
        try:
            if claim is not None:
                await asyncio.to_thread(coord.claim_room, claim, size)
            chunks = _claimed(coord, claim, request.stream())
            try:
                await store.put_stream(sha256, chunks, cap, cfg.max_image_bytes, known)
            except HashMismatchError as exc:
                raise HTTPException(400, str(exc)) from exc
            except LimitError as exc:
                raise HTTPException(413, str(exc)) from exc
            # Sending the bytes proves the sender has them.
            kept = await asyncio.to_thread(
                coord.accept_upload, sha256, member, who.token_sha, grants, claim
            )
        finally:
            if claim is not None:
                coord.end_claim(claim)
        if not kept:
            raise HTTPException(403, "this token's uploads are taken only while it holds a task")
        return Response(status_code=201)

    @app.head(f"{base}/blobs/{{sha256}}")
    @caller("paired")
    def head_blob(sha256: str, request: Request) -> Response:
        # A Studio does not send what it is told is here, so the answer keeps the blob.
        size = coord.looked_up(sha256, lambda: may_read(request, sha256))
        if size is None:
            return Response(status_code=404)
        return Response(status_code=200, headers={"content-length": str(size)})

    @app.get(f"{base}/blobs/{{sha256}}")
    @caller("paired")
    def get_blob(sha256: str, request: Request) -> Response:
        allowed = may_read(request, sha256) or (
            request.state.admin and coord.opened_to_owner(sha256)
        )
        if not allowed or not store.has(sha256):
            raise HTTPException(404, "no such blob")
        return FileResponse(store.path(sha256), media_type="application/octet-stream")

    # Jobs

    def opened(request: Request, member_id: str) -> bool:
        """Whether the caller may see this member's results: their own, or the owner's Studio
        with the member's leave."""
        if member_id == request.state.member_id:
            return True
        return request.state.admin and coord.allows_owner(member_id)

    def job_member(request: Request, job_id: str) -> str:
        """Whose job it is, when the caller may know it exists."""
        member_id = coord.job_member(job_id)
        if member_id is None or (member_id != request.state.member_id and not request.state.admin):
            raise HTTPException(404, "no such job")
        return member_id

    @app.post(f"{base}/jobs")
    @caller("studio", body="job")
    def create_job(body: JobBody, request: Request) -> dict:
        if body.kind != "full_pass" or body.recipe != "e2e-1":
            raise HTTPException(400, "only kind=full_pass with recipe=e2e-1 is supported")
        params = dict(body.params)
        try:
            settings = _job_settings(params)
            products = _products(params, bool(body.inputs.get("depth")))
            extras_asked = params.pop("extras", [])
            _check_params(params)
            member = request.state.member_id
            check_disk(cfg.root)

            documents = _Documents(coord, store, member)
            mesh_inputs, counts = _task_inputs(
                body.inputs, cfg.max_photos, documents.keep, documents.held
            )
            items = body.inputs.get("items")
            if items is not None:
                items = _declared_items(items, mesh_inputs, documents)
            omitted = _omitted(body.inputs.get("omitted", []), cfg.max_photos)
        except (_RefusedError, ParamError, UnsafeNameError) as exc:
            raise HTTPException(422, str(exc)) from exc
        except LimitError as exc:
            raise HTTPException(413, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        warnings = []
        if items is None:
            warnings.append(
                "inputs.items was not sent: the sizes of the inputs are not checked (a Studio"
                " from before RFC-0022)"
            )
            items = [
                {"key": k, "role": _role(k), "bytes": documents.size(h), "sha256": h}
                for k, h in mesh_inputs.items()
                if _role(k) != "document"
            ]
        # Every one of them was found in the store above.
        inventory = {
            "declared": len(items),
            "verified": len(items),
            "items": items,
            "omitted": omitted,
        }
        spec = {"kind": body.kind, "recipe": body.recipe, "counts": counts, "products": products}
        spec |= settings | _labelled(body.project)
        # Empty only without depth (`_products`).
        spec |= {} if products else {"cameras_only": True}
        warnings += _mark_extras(spec, extras_asked)
        side, pixels = _image_size(mesh_inputs, store)
        if side:
            spec |= {"long_side": side, "image_pixels": pixels}
        stages = recipe_stages(spec)
        taken = _taken_params(stages)
        warnings += [f"params.{n} is not used by this job" for n in params if n not in taken]
        try:
            coord.check_targets(spec)
            documents.check_room()
            documents.write()
            job_id = coord.create_job_of_stored(spec, mesh_inputs, params, inventory, member)
        except JobError as exc:
            documents.drop()
            raise HTTPException(409, str(exc)) from exc
        except Exception:
            documents.drop()
            raise
        documents.grant()
        coord.collect_now_and_then()
        return {"job_id": job_id} | ({"warnings": warnings} if warnings else {})

    @app.get(f"{base}/jobs")
    @caller("studio")
    def list_jobs(request: Request) -> list[dict]:
        found = coord.job_summaries(None if request.state.admin else request.state.member_id)
        return [job | {"created_at": _iso(job["created_at"])} for job in found]

    @app.get(f"{base}/jobs/{{job_id}}")
    @caller("studio")
    def get_job(job_id: str, request: Request, items: bool = False) -> dict:
        if not opened(request, job_member(request, job_id)):
            summary = coord.job_summaries(job_id=job_id)[0]
            return summary | {"created_at": _iso(summary["created_at"])}
        return coord.job(job_id, items, viewer=request.state.member_id)

    @app.delete(f"{base}/jobs/{{job_id}}")
    @caller("studio")
    def delete_job(job_id: str, request: Request) -> dict:
        job_member(request, job_id)
        freed = coord.delete_job(job_id, request.state.member_id)
        return {"job_id": job_id, "freed_bytes": freed or 0}

    @app.post(f"{base}/jobs/{{job_id}}/cancel")
    @caller("studio")
    def cancel_job(job_id: str, request: Request) -> dict:
        job_member(request, job_id)
        return {"job_id": job_id, "state": coord.cancel_job(job_id)}

    @app.post(f"{base}/jobs/{{job_id}}/automatic")
    @caller("studio")
    def run_anywhere(job_id: str, request: Request) -> dict:
        job_member(request, job_id)
        if not coord.run_anywhere(job_id):
            raise HTTPException(409, "the job names no node")
        return {"job_id": job_id}

    # Agents and tasks

    def owner_of(request: Request) -> str | None:
        """Whose agents and tasks the caller may act on; None: any (a token from before roles)."""
        return None if request.state.role is None else request.state.token_sha

    @app.post(f"{base}/agents/register")
    @caller("node")
    def register(body: RegisterBody, request: Request) -> dict:
        _display_name(body.name, "name")
        if max(len(body.stages), len(body.backends), len(body.versions)) > _MAX_LISTED:
            raise HTTPException(422, f"at most {_MAX_LISTED} stages, backends and versions")
        return {"agent_id": coord.register_agent(
            body.name, body.backends, body.memory_gb, body.stages, body.machine,
            request.state.token_sha, body.versions)}  # fmt: skip

    # Nodes: what the Studio shows and steers. A node is one pairing; pausing and unpairing reach
    # it the next time it asks for work, as nothing reaches into a node (RFC-0020).

    @app.get(f"{base}/nodes")
    @caller("studio")
    def nodes(request: Request) -> dict:
        only = None if request.state.admin else request.state.member_id
        listed = coord.nodes(only)
        live = [n for n in listed if n["state"] in ("idle", "busy")]
        offered = sorted({s for n in live for s in set(n["stages"]) - set(n["behind"])})
        queued = coord.queue(only, viewer=request.state.member_id)
        return {"nodes": listed, "queue": queued, "offered_stages": offered,
                "live_s": coord.LIVE_S}  # fmt: skip

    @app.post(f"{base}/nodes/{{node_id}}/pause")
    @caller("admin")
    def pause_node(node_id: str) -> dict:
        if not coord.set_paused(node_id, True):
            raise HTTPException(404, "no such node")
        return {"node": node_id, "paused": True}

    @app.post(f"{base}/nodes/{{node_id}}/resume")
    @caller("admin")
    def resume_node(node_id: str) -> dict:
        if not coord.set_paused(node_id, False):
            raise HTTPException(404, "no such node")
        return {"node": node_id, "paused": False}

    @app.delete(f"{base}/nodes/{{node_id}}")
    @caller("admin")
    def unpair_node(node_id: str, request: Request) -> dict:
        if node_id == request.state.token_sha[:12]:
            raise HTTPException(409, "a client cannot unpair itself")
        if not coord.unpair(node_id):
            raise HTTPException(404, "no such node")
        return {"node": node_id, "unpaired": True}

    def node_said(request: Request, body: SaidByNode, agent_id: str, busy: bool) -> list:
        holds = body.holds.model_dump() if body.holds else None
        outcomes = [o.model_dump() for o in body.outcomes]
        for said in outcomes:
            said["reason"] = said["reason"] and _printable(said["reason"], 300)
        return coord.node_said(agent_id, owner_of(request), holds, outcomes, busy)

    @app.post(f"{base}/nodes/{{node_id}}/commands")
    @caller("admin")
    def command_node(node_id: str, body: CommandBody) -> dict:
        try:
            return coord.queue_command(node_id, body.kind, body.params, body.stop_task)
        except KeyError:
            raise HTTPException(404, "no such node") from None
        except CommandError as exc:
            raise HTTPException(409, str(exc)) from exc

    @app.post(f"{base}/tasks/lease", response_model=None)
    @caller("node")
    def lease(body: LeaseBody, request: Request) -> Response | dict:
        try:
            why = body.resting and _printable(body.resting, 64)
            coord.note_resting(body.agent_id, owner_of(request), why or None, body.battery_if_alone)
            # Before any task, and for a paused node too: it still takes housekeeping.
            if commands := node_said(request, body, body.agent_id, busy=False):
                return {"commands": commands}
            task = coord.lease(
                body.agent_id, owner_of(request), members=request.state.role == "node"
            )
        except KeyError:
            raise HTTPException(404, "unknown agent") from None
        except ForbiddenError as exc:
            raise HTTPException(403, str(exc)) from exc
        if task is None:
            return Response(status_code=204)
        return task

    def _lease_op(fn: Callable[[], Any]) -> Any:
        try:
            return fn()
        except KeyError:
            raise HTTPException(404, "no such task") from None
        except LeaseError as exc:
            raise HTTPException(409, str(exc)) from exc
        except ForbiddenError as exc:
            raise HTTPException(403, str(exc)) from exc
        except OutputError as exc:
            raise HTTPException(422, str(exc)) from exc

    # A node whose result was not taken (no room, an outage, its own restart) asks for the task
    # back before it sends it: 409 while another node is at it, 410 when nobody wants it.
    @app.post(f"{base}/tasks/{{task_id}}/claim")
    @caller("node")
    def claim(task_id: str, body: HolderBody, request: Request) -> dict:
        found = _lease_op(lambda: coord.claim(task_id, body.agent_id, owner_of(request)))
        if found != "held":
            raise HTTPException(409 if found == "busy" else 410, f"the task is {found}")
        return {"lease_s": cfg.lease_s}

    @app.post(f"{base}/tasks/{{task_id}}/heartbeat")
    @caller("node")
    def heartbeat(task_id: str, body: HeartbeatBody, request: Request) -> dict:
        owner = owner_of(request)
        said = {"lease_s": _lease_op(lambda: coord.heartbeat(task_id, body.agent_id, owner))}
        if body.on_battery is not None and coord.note_power(
            task_id, body.agent_id, body.on_battery
        ):
            said["on_battery"] = True
        if commands := node_said(request, body, body.agent_id, busy=True):
            said["commands"] = commands
        return said

    @app.post(f"{base}/tasks/{{task_id}}/complete")
    @caller("node")
    def complete(task_id: str, body: CompleteBody, request: Request) -> dict:
        if len(body.outputs) > _MAX_LISTED:
            raise HTTPException(422, f"at most {_MAX_LISTED} outputs")
        outputs, sizes = {}, {}
        for name, given in body.outputs.items():
            safe = _printable(name, 128)
            if isinstance(given, OutputBody):
                outputs[safe], sizes[safe] = given.sha256, given.bytes
            else:
                outputs[safe] = given
        if bad := sorted(n for n, h in outputs.items() if not is_sha256(h)):
            raise HTTPException(422, f"not sha256 hashes for outputs {bad}")
        owner = owner_of(request)
        uploader = request.state.token_sha if request.state.role == "node" else None
        foreign = _lease_op(
            lambda: coord.check_result(task_id, outputs, body.agent_id, owner, uploader)
        )
        absent = foreign or sorted(h for h in outputs.values() if not store.has(h))
        if absent:
            raise HTTPException(400, f"output blobs not uploaded: {absent}")
        if wrong := sorted(n for n, size in sizes.items() if size != store.size(outputs[n])):
            raise HTTPException(422, f"the blobs held are not the size declared for {wrong}")
        peak = body.peak_rss_bytes
        _lease_op(lambda: coord.complete(task_id, outputs, body.agent_id, owner, peak))
        if len(sizes) == len(outputs):
            return {"ok": True}
        return {
            "ok": True,
            "warnings": ["outputs without sizes (an agent from before RFC-0022): update the node"],
        }

    @app.post(f"{base}/tasks/{{task_id}}/fail")
    @caller("node")
    def fail(task_id: str, body: FailBody, request: Request) -> dict:
        owner = owner_of(request)
        error = body.error[:_MAX_ERROR]
        sha = request.state.token_sha
        _lease_op(
            lambda: coord.fail(
                task_id,
                error,
                body.agent_id,
                owner,
                body.retryable,
                sha,
                body.not_this_node,
                body.peak_rss_bytes,
                body.memory.model_dump() if body.memory else None,
                body.steps,
            )
        )
        return {"ok": True}

    # Shares. The member is written with the share's settings, which appear with the bundle, and
    # in the database, which survives a damaged settings file; a share from before members has
    # neither and is the owner's.

    def share_member(share_id: str) -> str:
        if found := coord.share_member(share_id):
            return found
        try:
            return read_meta(bundles_dir, share_id).get("member_id") or OWNER
        except (MetaMissingError, ValueError):
            return OWNER

    def share_ids() -> list[str]:
        children = bundles_dir.iterdir() if bundles_dir.is_dir() else []
        return [c.name for c in children if _SHARE_ID.fullmatch(c.name) and c.is_dir()]

    def take_down(share_id: str) -> None:
        log.info("share removed")
        # Renamed first: from then on it is not served, and a stop in the middle leaves a hidden
        # folder that the next start removes, never a row for files that are gone.
        folder = bundles_dir / share_id
        going = bundles_dir / f".removing-{share_id}"
        if folder.is_symlink():
            folder.unlink()
        else:
            os.replace(folder, going)
        remove_share_files(bundles_dir, share_id)
        coord.forget_share(share_id)
        shutil.rmtree(going, ignore_errors=True)

    for left in bundles_dir.glob(".removing-*") if bundles_dir.is_dir() else []:
        shutil.rmtree(left, ignore_errors=True)

    def public_url() -> str | None:
        return cfg.public_url or coord.public_url()

    def share_base(request: Request) -> str | None:
        """What a share link starts with: the address set for the server, else the one it was
        asked at."""
        if set_ := public_url() or cfg.share_base_url:
            return set_.rstrip("/")
        return addresses.normal(f"{request.url.scheme}://{request.headers.get('host', '')}")

    @app.get(f"{base}/settings/public-url")
    @caller("admin")
    def public_url_setting() -> dict:
        return {"url": public_url()}

    @app.put(f"{base}/settings/public-url")
    @caller("admin")
    def set_public_url(body: PublicUrlBody) -> dict:
        found = None
        if body.url:
            found = addresses.normal(body.url)
            if found is None:
                raise HTTPException(422, "an address like https://recce.example.org")
        coord.set_public_url(found)
        return {"url": public_url()}

    @app.post(f"{base}/shares")
    @caller("studio")
    def create_share(body: ShareBody, request: Request) -> dict:
        member = request.state.member_id
        link_base = share_base(request)
        if link_base is None:
            raise HTTPException(409, addresses.NO_ADDRESS)
        settings = _share_settings(body, member, clock())
        size = store.size(body.bundle) if coord.granted(member, [body.bundle]) else None
        if size is None:
            raise HTTPException(400, "bundle blob not uploaded")
        if size > cfg.max_bundle_bytes:  # before it is read into memory
            raise HTTPException(413, f"a bundle is at most {cfg.max_bundle_bytes} bytes")
        bundle = store.get(body.bundle)
        unpacked = _unpacked_bytes(bundle)
        check_disk(bundles_dir if bundles_dir.is_dir() else cfg.root, unpacked)
        coord.check_room(member, unpacked)
        try:
            share_id = unpack_bundle(bundle, bundles_dir, cfg.max_bundle_bytes, settings)
        except BundleError as exc:
            raise HTTPException(400, str(exc)) from exc
        try:
            coord.record_share(share_id, member, _folder_bytes(bundles_dir / share_id))
        except (RemovedError, StorageFullError):
            take_down(share_id)
            raise
        log.info("share made (%s) by %s", body.kind, member)
        return {
            "share_id": share_id,
            "url": f"{link_base}/s/{share_id}/",
            "reach": addresses.reach(link_base),
            "reach_words": addresses.WORDS[addresses.reach(link_base)],
            "kind": body.kind,
            "expires_at": _iso(settings.get("expires_at")),
        }

    @app.get(f"{base}/shares")
    @caller("studio")
    def list_shares(request: Request) -> list[dict]:
        out = []
        for share_id in share_ids():
            member = share_member(share_id)
            if not opened(request, member):
                continue
            try:
                meta = read_meta(bundles_dir, share_id)
            except MetaMissingError:
                meta = {"kind": "anonymous"}  # made before settings; the gateway adopts it
            except ValueError:
                continue  # a damaged file hides one share, it does not fail the listing
            expires = meta.get("expires_at")
            out.append(
                {
                    "share_id": share_id,
                    "member_id": member,
                    "kind": meta.get("kind", "anonymous"),
                    "created_at": _iso(meta.get("created_at")),
                    "expires_at": _iso(expires),
                    "expired": expires is not None and clock() >= expires,
                    "views": read_views(bundles_dir, share_id),
                }
            )
        return sorted(out, key=lambda x: x["created_at"] or "", reverse=True)

    @app.delete(f"{base}/shares/{{share_id}}")
    @caller("studio")
    def delete_share(share_id: str, request: Request) -> dict:
        # Only the shape unpack_bundle makes: nothing else ever names a directory here.
        if not _SHARE_ID.fullmatch(share_id):
            raise HTTPException(404, "no such share")
        if not (bundles_dir / share_id).is_dir() or not opened(request, share_member(share_id)):
            raise HTTPException(404, "no such share")
        member, size = share_member(share_id), share_size(share_id)
        take_down(share_id)
        coord.note_deletion(request.state.member_id, member, "shares", 1, size)
        return {"ok": True, "freed_bytes": size}

    # What the server holds and how it is removed. A member sees and removes its own; the
    # server's owner also anyone's, by id, without what names them.

    def share_size(share_id: str) -> int:
        found = coord.share_bytes(share_id)
        return _folder_bytes(bundles_dir / share_id) if found is None else found

    def handle(share_id: str) -> str:
        """Names a share to remove it without giving its link."""
        return hashlib.sha256(share_id.encode()).hexdigest()[:16]

    def target_member(request: Request, member_id: str | None) -> str:
        me = request.state.member_id
        if member_id in (None, me):
            return me
        if not request.state.admin:
            raise HTTPException(403, "only the server's owner sees another member's data")
        found = coord.member(member_id)
        if found is None or found["removed_at"] is not None:
            raise HTTPException(404, "no such member")
        return member_id

    def shares_of(member_id: str) -> list[str]:
        return [i for i in share_ids() if share_member(i) == member_id]

    def shown_share(request: Request, share_id: str, base_url: str | None) -> dict:
        try:
            meta = read_meta(bundles_dir, share_id)
        except (MetaMissingError, ValueError):
            meta = {}
        said = {
            "handle": handle(share_id),
            "bytes": share_size(share_id),
            "kind": meta.get("kind", "anonymous"),
            "created_at": _iso(meta.get("created_at")),
            "expires_at": _iso(meta.get("expires_at")),
            "views": read_views(bundles_dir, share_id),
            "reach": addresses.reach(base_url) if base_url else None,
        }
        if opened(request, share_member(share_id)):
            said["share_id"] = share_id
        return said

    @app.get(f"{base}/holdings")
    @caller("studio")
    def holdings(request: Request, member_id: str | None = None) -> dict:
        me, target = request.state.member_id, target_member(request, member_id)
        jobs = coord.held_jobs(target)
        for job in jobs:
            job["created_at"], job["ended_at"] = _iso(job["created_at"]), _iso(job["ended_at"])
            if target != me:
                del job["project"]
        base_url = share_base(request)
        shares = [shown_share(request, i, base_url) for i in shares_of(target)]
        said = {
            "member_id": target,
            "jobs": jobs,
            "shares": shares,
            "uploads": coord.held_uploads(target, time.time()),
            "bytes": coord.stored_bytes(target),
            "disk_free_bytes": shutil.disk_usage(cfg.root).free,
            "deletions": [
                d | {"at": _iso(d["at"])}
                for d in coord.deletions(None if request.state.admin else me)
            ],
        }
        if request.state.admin:
            count = Counter(share_member(i) for i in share_ids())
            said["members"] = [
                {
                    "member_id": m["member_id"],
                    "name": m["name"],
                    "jobs": len(coord.job_summaries(m["member_id"])),
                    "shares": count[m["member_id"]],
                    "bytes": coord.stored_bytes(m["member_id"]),
                }
                for m in coord.members()
                if m["removed_at"] is None
            ]
        return said

    @app.post(f"{base}/holdings/delete")
    @caller("studio")
    def remove_holdings(body: RemoveBody, request: Request) -> dict:
        me, target = request.state.member_id, target_member(request, body.member_id)
        if body.everything and not body.dry_run and body.confirm != "everything":
            raise HTTPException(409, "removing everything needs its confirmation")
        held = {j["job_id"] for j in coord.held_jobs(target)}
        if set(body.jobs) - held:
            raise HTTPException(404, "no such job")
        jobs = set(body.jobs)
        if body.older_than_days is not None:
            jobs |= set(coord.finished_before(target, body.older_than_days))
        theirs = shares_of(target)
        named = {i: i for i in theirs} | {handle(i): i for i in theirs}
        if set(body.shares) - set(named):
            raise HTTPException(404, "no such share")
        shares = {named[s] for s in body.shares}
        uploads = body.uploads or body.everything
        if body.everything:
            jobs, shares = held, set(theirs)
        sizes = {i: share_size(i) for i in shares}
        if body.dry_run:
            unfinished = [j for j in coord.held_jobs(target) if j["ended_at"] is None]
            return {
                "jobs": len(jobs),
                "shares": len(shares),
                "uploads": coord.held_uploads(target, time.time())["count"] if uploads else 0,
                "cancelled": sum(j["job_id"] in jobs for j in unfinished),
                "freed_bytes": coord.what_frees(target, jobs, uploads) + sum(sizes.values()),
            }
        ended, cancelled, freed = coord.remove_jobs(target, jobs, me)
        for share_id in shares:
            take_down(share_id)
        if shares:
            coord.note_deletion(me, target, "shares", len(shares), sum(sizes.values()))
        sent = 0
        if uploads:
            sent, more = coord.remove_uploads(target, me)
            freed += more
        coord.collect_garbage()
        return {
            "jobs": ended,
            "shares": len(shares),
            "uploads": sent,
            "cancelled": cancelled,
            "freed_bytes": freed + sum(sizes.values()),
        }

    @app.get(f"{base}/settings/late-results")
    @caller("admin")
    def late_results_setting() -> dict:
        return {"hours": coord.late_result_h()}

    @app.put(f"{base}/settings/late-results")
    @caller("admin")
    def set_late_results(body: LateResultsBody) -> dict:
        low, high = limits.RESULT_KEPT_H_RANGE
        if not low <= body.hours <= high:
            raise HTTPException(422, f"a whole number of hours from {low} to {high}")
        coord.set_late_result_h(body.hours)
        return {"hours": coord.late_result_h()}

    # Members and invitations (RFC-0021 sections 1 and 2)

    def take_down_of(member_id: str) -> int:
        found = [i for i in share_ids() if share_member(i) == member_id]
        for share_id in found:
            take_down(share_id)
        return len(found)

    def end_member(member_id: str, confirm: str | None) -> dict:
        member = coord.member(member_id)
        if member is None or member["removed_at"] is not None:
            raise HTTPException(404, "no such member")
        if confirm != member["name"]:
            raise HTTPException(
                409,
                "this deletes the member's jobs, shares and files for good: confirm with their"
                " name",
            )
        # The folders go before the rows: a folder nobody is named for would be the owner's.
        shares = take_down_of(member_id)
        deleted = coord.remove_member(member_id)
        if deleted is None:
            raise HTTPException(404, "no such member")
        shares += take_down_of(member_id)  # one published while the others were being removed
        coord.note_removed_shares(member_id, shares)
        return {"removed": True, "shares": shares} | deleted

    def shown(member: dict) -> dict:
        return {
            "member_id": member["member_id"],
            "name": member["name"],
            "role": member["role"],
            "created_at": _iso(member["created_at"]),
            "last_used": _iso(member["last_used"]),
            "removed_at": _iso(member["removed_at"]),
            "allows_owner_access": bool(member["allows_owner_access"]),
        } | (
            {}
            if member["removed_at"] is None
            else {
                "deleted": {k: member[f"removed_{k}"] for k in ("jobs", "shares", "blobs", "bytes")}
            }
        )

    @app.post(f"{base}/invitations")
    @caller("admin")
    def invite(body: InviteBody) -> dict:
        if body.member_id is None:
            name = _display_name(body.name, "name")
        else:
            member = coord.member(body.member_id)
            if body.member_id == OWNER or member is None or member["removed_at"] is not None:
                raise HTTPException(404, "no such member")
            name = member["name"]
        if pin is None:
            raise HTTPException(
                409, "this server has no certificate: start it with TLS to invite a Studio"
            )
        if problem := address_problem(body.address):
            raise HTTPException(422, problem)
        code, expires = coord.invite(name, body.member_id)
        return {"line": invitation_line(body.address, code, pin), "expires_at": _iso(expires)}

    @app.get(f"{base}/invitations")
    @caller("admin")
    def list_invitations() -> list[dict]:
        times = ("created_at", "expires_at", "used_at")
        return [i | {k: _iso(i[k]) for k in times} for i in coord.invitations()]

    @app.delete(f"{base}/invitations/{{invitation_id}}")
    @caller("admin")
    def withdraw_invitation(invitation_id: str) -> dict:
        if not coord.withdraw_invitation(invitation_id):
            raise HTTPException(404, "no such invitation")
        return {"ok": True}

    @app.post(f"{base}/invitations/redeem")
    @caller("public")
    def redeem(body: RedeemBody) -> dict:
        name = None if body.name is None else _display_name(body.name, "name")
        token = secrets.token_urlsafe(32)
        member_id = coord.redeem(body.code, name, _hash_token(token))
        if member_id is None:
            if wrong_codes.failed():
                raise HTTPException(429, "too many wrong codes: try again in a minute")
            log.info("invitation refused")
            raise HTTPException(403, "no such invitation: ask for a new one")
        log.info("invitation redeemed: %s", member_id)
        return {"token": token, "member_id": member_id, "server_name": cfg.server_name}

    @app.get(f"{base}/members")
    @caller("admin")
    def list_members() -> list[dict]:
        counts = coord.login_counts()
        month = coord.usage(since=month_start(clock()))["rows"]
        used = {r.pop("member_id"): r for r in month}
        nothing = coord.usage(since=clock(), until=clock())["totals"]
        out = []
        for m in coord.members():
            mine = used.get(m["member_id"], nothing)
            out.append(
                shown(m)
                | {
                    "logins": counts.get(m["member_id"], 0),
                    **{k: m[k] for k in _MEMBER_LIMITS},
                    "limits": coord.limits_of(m["member_id"]),
                    "stored_bytes": coord.stored_bytes(m["member_id"]),
                    "open_jobs": coord.open_jobs(m["member_id"]),
                    "usage_month": {k: v for k, v in mine.items() if k != "member"},
                }
            )
        return out

    @app.get(f"{base}/members/me")
    @caller("studio")
    def me(request: Request) -> dict:
        return shown(coord.member(request.state.member_id))

    @app.patch(f"{base}/members/me")
    @caller("studio")
    def set_me(body: MemberSettingsBody, request: Request) -> dict:
        coord.set_owner_access(request.state.member_id, body.allows_owner_access)
        return shown(coord.member(request.state.member_id))

    @app.post(f"{base}/members/me/leave")
    @caller("studio")
    def leave(request: Request, confirm: str | None = None) -> dict:
        if request.state.member_id == OWNER:
            raise HTTPException(409, "the server's owner cannot leave it")
        return end_member(request.state.member_id, confirm)

    @app.delete(f"{base}/members/{{member_id}}")
    @caller("admin")
    def remove_member(member_id: str, confirm: str | None = None) -> dict:
        if member_id == OWNER:
            raise HTTPException(409, "the server's owner cannot be removed")
        return end_member(member_id, confirm)

    @app.patch(f"{base}/members/{{member_id}}")
    @caller("admin")
    def set_member_limits(member_id: str, body: MemberLimitsBody) -> dict:
        changes = body.model_dump(exclude_unset=True)
        if "weight" in changes and changes["weight"] is None:
            raise HTTPException(422, "a weight is a number from 0.1 to 100")
        if not coord.set_member_limits(member_id, changes):
            raise HTTPException(404, "no such member")
        member = coord.member(member_id)
        return shown(member) | {k: member[k] for k in _MEMBER_LIMITS}

    # Usage and the queue (RFC-0021 sections 3 and 5)

    @app.get(f"{base}/usage")
    @caller("studio")
    def usage(
        request: Request,
        since: str | None = Query(None, alias="from"),
        to: str | None = None,
        by: str = "member",
    ) -> dict:
        dimensions = tuple(by.split(","))
        if unknown := [d for d in dimensions if d not in DIMENSIONS]:
            raise HTTPException(422, f"by is one or more of {', '.join(DIMENSIONS)}: {unknown}")
        only = None if request.state.admin else request.state.member_id
        found = coord.usage(_instant(since, "from"), _instant(to, "to"), dimensions, only)
        return {"from": since, "to": to, "by": by} | found

    @app.get(f"{base}/settings/queue")
    @caller("admin")
    def queue_settings() -> dict:
        return coord.queue_settings()

    @app.put(f"{base}/settings/queue")
    @caller("admin")
    def set_queue_settings(body: QueueSettingsBody) -> dict:
        hours = body.owner_hours
        if hours and hours.start == hours.to:
            raise HTTPException(422, "the owner's hours start and end at the same time")
        coord.set_queue_settings(
            body.window_hours, {"from": hours.start, "to": hours.to} if hours else None
        )
        return coord.queue_settings()

    # Whether tasks are placed by the nodes' scores (ADR-0008) or go to whoever asks first.
    @app.get(f"{base}/settings/scores")
    @caller("admin")
    def score_settings() -> dict:
        return {"on": coord.scores_on()}

    @app.put(f"{base}/settings/scores")
    @caller("admin")
    def set_score_settings(body: ScoreSettingsBody) -> dict:
        coord.set_scores(body.on)
        return {"on": coord.scores_on()}

    @app.get(f"{base}/settings/limits")
    @caller("admin")
    def limit_settings() -> dict:
        return coord.limit_defaults()

    @app.put(f"{base}/settings/limits")
    @caller("admin")
    def set_limit_settings(body: LimitSettingsBody) -> dict:
        coord.set_limit_defaults(body.max_stored_gb, body.max_open_jobs)
        return coord.limit_defaults()

    # Logins: the tokens of the owner's Studios and of the nodes, named by an id that is no part of
    # them. The `local` pair is for `recon server logins` on the server's own machine.

    def listed(current: str | None) -> list[dict]:
        times = ("created_at", "last_used")
        return [login | {k: _iso(login[k]) for k in times} for login in coord.logins(current)]

    def remove(login_id: str, current: str | None) -> dict:
        try:
            found = coord.remove_login(login_id, current)
        except LoginError as exc:
            raise HTTPException(409, str(exc)) from exc
        if not found:
            raise HTTPException(404, "no such login")
        return {"removed": True}

    @app.get(f"{base}/logins")
    @caller("admin")
    def list_logins(request: Request) -> list[dict]:
        return listed(request.state.token_sha)

    @app.delete(f"{base}/logins/{{login_id}}")
    @caller("admin")
    def remove_login(login_id: str, request: Request) -> dict:
        return remove(login_id, request.state.token_sha)

    @app.post(f"{base}/logins/replace")
    @caller("studio")
    def replace_login(body: ReplaceBody, request: Request) -> dict:
        """For a Studio linked again by a token: holding the old one is what entitles it."""
        if not coord.retire_replaced(_hash_token(body.replaces), request.state.token_sha):
            raise HTTPException(409, "this login cannot replace that one: it is left as it is")
        return {"removed": True}

    @app.get(f"{base}/local/logins")
    @caller("owner")
    def list_logins_here(request: Request) -> dict:
        own_secret(request)
        counts = coord.login_counts()
        members = [
            {"member_id": m["member_id"], "name": m["name"], "logins": counts[m["member_id"]]}
            for m in coord.members()
            if m["member_id"] != OWNER and m["member_id"] in counts
        ]
        # The folder tells the command that this is the server of the data it means.
        return {"folder": str(cfg.root.resolve()), "logins": listed(None), "members": members}

    @app.delete(f"{base}/local/logins/{{login_id}}")
    @caller("owner")
    def remove_login_here(login_id: str, request: Request) -> dict:
        own_secret(request)
        return remove(login_id, None)

    # The agent build, for a node that reaches this server but not the Studio (RFC-0020, step 6).
    # Over plain HTTP the script carries no pin: that is for a private network (a tailnet).
    # Here, not at the top: recon.service imports the whole Studio.
    from ..service import install

    identity = TlsIdentity(cfg.tls_cert, cfg.tls_key, pin) if pin else None
    install.add_routes(app, cfg.agent_dist or install.default_dist(), identity)
    # Shares, served by this server on its own port and certificate (B1).
    app.mount("/s", create_gateway(bundles_dir, clock, prefix=""))
    shares = app.router.routes[-1]
    shares.endpoint = lambda: None
    declare(shares.endpoint, "public", "stream")
    for route in app.routes:
        if route.path.startswith("/install/"):
            declare(route.endpoint, "public")
    return app
