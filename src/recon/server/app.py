"""The Recce server's HTTP API (Contract 3 of the E2E-1 build plan)."""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import shutil
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from ..share.access import (
    MAX_PASSWORD_CHARS,
    MetaMissingError,
    hash_password,
    read_meta,
    read_views,
    remove_share_files,
)
from ..share.bundle import SHARE_ID_BYTES, BundleError, unpack_bundle
from ..stages import STAGES
from .config import ServerConfig
from .coordinator import PRODUCTS, Coordinator, JobError, LeaseError
from .store import BlobStore, HashMismatchError, is_sha256

_LOOPBACK = {"127.0.0.1", "::1", "localhost", "testclient"}
_MAX_PAIR_FAILURES = 5
_SHARE_ID = re.compile(f"[0-9a-f]{{{SHARE_ID_BYTES * 2}}}")
MIN_SHARE_PASSWORD_CHARS = 8
MAX_SHARE_LIFETIME_S = 365 * 86400


class PairBody(BaseModel):
    code: str
    client_name: str = "client"
    # A node pairing again (its installer run twice) sends its old token, which this pairing
    # replaces: one entry per node, its pause kept.
    replaces: str | None = None


class JobBody(BaseModel):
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


class LeaseBody(BaseModel):
    agent_id: str


class HolderBody(BaseModel):
    agent_id: str | None = None


class CompleteBody(HolderBody):
    outputs: dict[str, str]


class FailBody(HolderBody):
    error: str


class ShareBody(BaseModel):
    bundle: str
    kind: str = "anonymous"
    password: str | None = None
    expires_in_s: int | None = None


def _iso(ts: float | None) -> str | None:
    if ts is None:
        return None
    return datetime.fromtimestamp(ts, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


_PER_PHOTO = {"depth": "depth", "confidence": "confidence", "working_images": "image"}


def _document_inputs(inputs: dict[str, Any], store: BlobStore) -> dict[str, str]:
    named: dict[str, str] = {}
    for key in ("intrinsics", "poses", "preview"):
        value = inputs.get(key)
        if isinstance(value, dict):
            data = json.dumps(value, sort_keys=True).encode()
            value = hashlib.sha256(data).hexdigest()
            store.put(value, data)
        if value is not None:
            named[key] = value
    return named


def _photo_inputs(inputs: dict[str, Any]) -> dict[str, str]:
    named: dict[str, str] = {}
    for key, prefix in _PER_PHOTO.items():
        for i, entry in enumerate(inputs.get(key, [])):
            if not entry.get("photo_id") or not isinstance(entry.get("sha256"), str):
                raise ValueError(f"{key}[{i}] needs a photo_id and a sha256")
            # A photo id is unique only within its run (000001.png in every run).
            pid = entry["photo_id"]
            uid = f"{entry['run_id']}/{pid}" if entry.get("run_id") else pid
            named[f"{prefix}/{uid}"] = entry["sha256"]
    return named


def _task_inputs(inputs: dict[str, Any], store: BlobStore) -> tuple[dict[str, str], dict]:
    """Map a job's inputs (Amendment 1, item 3) to the first task's named blob hashes.

    `intrinsics`, `poses` and `preview` are JSON documents, given as a blob hash or inline (an
    inline one is stored here). Depth, confidence and working images are `[{photo_id, sha256}]`.
    """
    named = _document_inputs(inputs, store) | _photo_inputs(inputs)
    if not inputs.get("depth") and not inputs.get("working_images"):
        raise ValueError("inputs need depth or photographs: there is nothing to build from")
    if inputs.get("depth") and "preview" not in named and "poses" not in named:
        raise ValueError("inputs need a preview or poses: depth alone has no camera")
    bad = sorted(h for h in named.values() if not is_sha256(h))
    if bad:
        raise ValueError(f"not sha256 hashes: {bad}")
    missing = sorted(h for h in named.values() if not store.has(h))
    if missing:
        raise ValueError(f"blobs not uploaded: {missing}")
    counts = {
        "photos": max(len(inputs.get("depth", [])), len(inputs.get("working_images", []))),
        "depth_maps": len(inputs.get("depth", [])),
        "confidence_maps": len(inputs.get("confidence", [])),
        "working_images": len(inputs.get("working_images", [])),
    }
    return named, counts


def _check_targets(targets: object) -> None:
    """`{stage: [node name, ...]}`, each list with a name in it."""
    if not isinstance(targets, dict):
        raise ValueError("params.targets must be an object of stage to node names")
    if unknown := sorted(set(targets) - set(STAGES)):
        raise ValueError(f"params.targets: unknown stage {unknown}")
    for stage, names in targets.items():
        if (
            not isinstance(names, list)
            or not names
            or not all(isinstance(n, str) and n for n in names)
        ):
            raise ValueError(f"params.targets[{stage}] must be a list of node names")


def _job_settings(params: dict) -> dict:
    """What of a job's params is about the job, not about a stage: taken out of them, so that
    neither reaches a task's cache key."""
    found: dict = {}
    if "targets" in params:
        _check_targets(params["targets"])
        found["targets"] = params.pop("targets")
    if "workflow" in params:
        ref = params.pop("workflow")
        if not (
            isinstance(ref, dict)
            and isinstance(ref.get("id"), str)
            and type(ref.get("version")) is int
        ):
            raise ValueError("params.workflow must be an id and a version")
        found["workflow"] = {"id": ref["id"], "version": ref["version"]}
    return found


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
        if not products:
            raise HTTPException(400, "without depth, ask for mesh_dense or splat")
    elif not products:
        raise HTTPException(400, f"params.products: ask for at least one of {list(PRODUCTS)}")
    return products


def create_app(  # noqa: C901 -- one closure holds the route table
    config: ServerConfig | None = None, clock: Callable[[], float] = time.time
) -> FastAPI:
    cfg = config or ServerConfig()
    cfg.root.mkdir(parents=True, exist_ok=True)
    bundles_dir = cfg.bundles_dir or cfg.root / "bundles"
    store = BlobStore(cfg.root / "blobs")
    coord = Coordinator(cfg.root / "server.sqlite", clock, cfg.lease_s, cfg.max_attempts)
    pairing: dict[str, Any] = {"code": None, "expires": 0.0, "failures": 0}

    app = FastAPI(title="Recce server", docs_url=None, redoc_url=None)
    app.state.coordinator = coord
    app.state.store = store
    app.state.config = cfg
    app.state.pairing = pairing

    def require_token(request: Request) -> None:
        header = request.headers.get("authorization", "")
        scheme, _, token = header.partition(" ")
        if scheme.lower() != "bearer" or not coord.has_token(_hash_token(token)):
            raise HTTPException(401, "missing or unknown bearer token")

    auth = [Depends(require_token)]
    base = "/server/v1"

    @app.get(f"{base}/health")
    def health() -> dict:
        return {"ok": True, "name": cfg.server_name}

    # Pairing: a code is shown on the server's own machine; exchanging it yields a bearer token.

    @app.post(f"{base}/pairing/start")
    def pairing_start(request: Request) -> dict:
        host = request.client.host if request.client else ""
        if host not in _LOOPBACK:
            raise HTTPException(403, "pairing can only be started from the server's own machine")
        code = f"{secrets.randbelow(10**6):06d}"
        pairing.update(code=code, expires=clock() + cfg.pairing_ttl_s, failures=0)
        print(f"recce-server pairing code: {code} (valid {cfg.pairing_ttl_s} s)", flush=True)
        return {
            "code": code,
            "expires_in_s": cfg.pairing_ttl_s,
            "fingerprint": None,
            "scheme": "http",
        }

    @app.post(f"{base}/pair")
    def pair(body: PairBody) -> dict:
        code = pairing["code"]
        if code is None or clock() > pairing["expires"]:
            raise HTTPException(403, "no valid pairing code")
        if not secrets.compare_digest(code, body.code):
            pairing["failures"] += 1
            if pairing["failures"] >= _MAX_PAIR_FAILURES:
                pairing["code"] = None
            raise HTTPException(403, "wrong pairing code")
        pairing["code"] = None  # single use
        token = secrets.token_urlsafe(32)
        coord.add_token(_hash_token(token), body.client_name)
        if body.replaces:
            coord.replace_token(_hash_token(body.replaces), _hash_token(token))
        return {
            "token": token,
            "server_name": cfg.server_name,
            "fingerprint": None,
            "scheme": "http",
        }

    # Blobs

    @app.put(f"{base}/blobs/{{sha256}}", status_code=201, dependencies=auth)
    async def put_blob(sha256: str, request: Request) -> Response:
        if not is_sha256(sha256):
            raise HTTPException(400, "not a lower-case hex sha256")
        try:
            await store.put_stream(sha256, request.stream())
        except HashMismatchError as exc:
            raise HTTPException(400, str(exc)) from exc
        return Response(status_code=201)

    @app.head(f"{base}/blobs/{{sha256}}", dependencies=auth)
    def head_blob(sha256: str) -> Response:
        return Response(status_code=200 if store.has(sha256) else 404)

    @app.get(f"{base}/blobs/{{sha256}}", dependencies=auth)
    def get_blob(sha256: str) -> Response:
        if not store.has(sha256):
            raise HTTPException(404, "no such blob")
        return FileResponse(store.path(sha256), media_type="application/octet-stream")

    # Jobs

    @app.post(f"{base}/jobs", dependencies=auth)
    def create_job(body: JobBody) -> dict:
        if body.kind != "full_pass" or body.recipe != "e2e-1":
            raise HTTPException(400, "only kind=full_pass with recipe=e2e-1 is supported")
        if body.params.get("poses", "preview") not in ("preview", "prior"):
            raise HTTPException(400, "params.poses must be 'preview' or 'prior'")
        params = dict(body.params)
        try:
            settings = _job_settings(params)
            mesh_inputs, counts = _task_inputs(body.inputs, store)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        # Photographs without depth (an action camera, a DSLR) make the dense products only.
        has_depth = bool(body.inputs.get("depth"))
        products = _products(params, has_depth)
        spec = {"kind": body.kind, "recipe": body.recipe, "counts": counts, "products": products}
        spec |= settings
        try:
            return {"job_id": coord.create_job(spec, mesh_inputs, params)}
        except JobError as exc:
            raise HTTPException(409, str(exc)) from exc

    @app.get(f"{base}/jobs/{{job_id}}", dependencies=auth)
    def get_job(job_id: str) -> dict:
        job = coord.job(job_id)
        if job is None:
            raise HTTPException(404, "no such job")
        return job

    @app.post(f"{base}/jobs/{{job_id}}/cancel", dependencies=auth)
    def cancel_job(job_id: str) -> dict:
        state = coord.cancel_job(job_id)
        if state is None:
            raise HTTPException(404, "no such job")
        return {"job_id": job_id, "state": state}

    # Agents and tasks

    def _token_sha(request: Request) -> str:
        return _hash_token(request.headers.get("authorization", "").partition(" ")[2])

    @app.post(f"{base}/agents/register", dependencies=auth)
    def register(body: RegisterBody, request: Request) -> dict:
        return {"agent_id": coord.register_agent(
            body.name, body.backends, body.memory_gb, body.stages, body.machine,
            _token_sha(request))}  # fmt: skip

    # Nodes: what the Studio shows and steers. A node is one pairing; pausing and unpairing reach
    # it the next time it asks for work, as nothing reaches into a node (RFC-0020).

    @app.get(f"{base}/nodes", dependencies=auth)
    def nodes() -> dict:
        listed = coord.nodes()
        offered = sorted({s for n in listed if n["state"] in ("idle", "busy") for s in n["stages"]})
        return {"nodes": listed, "queue": coord.queue(), "offered_stages": offered,
                "live_s": coord.LIVE_S}  # fmt: skip

    @app.post(f"{base}/nodes/{{node_id}}/pause", dependencies=auth)
    def pause_node(node_id: str) -> dict:
        if not coord.set_paused(node_id, True):
            raise HTTPException(404, "no such node")
        return {"node": node_id, "paused": True}

    @app.post(f"{base}/nodes/{{node_id}}/resume", dependencies=auth)
    def resume_node(node_id: str) -> dict:
        if not coord.set_paused(node_id, False):
            raise HTTPException(404, "no such node")
        return {"node": node_id, "paused": False}

    @app.delete(f"{base}/nodes/{{node_id}}", dependencies=auth)
    def unpair_node(node_id: str, request: Request) -> dict:
        if node_id == _token_sha(request)[:12]:
            raise HTTPException(409, "a client cannot unpair itself")
        if not coord.unpair(node_id):
            raise HTTPException(404, "no such node")
        return {"node": node_id, "unpaired": True}

    @app.post(f"{base}/tasks/lease", dependencies=auth, response_model=None)
    def lease(body: LeaseBody) -> Response | dict:
        try:
            task = coord.lease(body.agent_id)
        except KeyError:
            raise HTTPException(404, "unknown agent") from None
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

    @app.post(f"{base}/tasks/{{task_id}}/heartbeat", dependencies=auth)
    def heartbeat(task_id: str, body: HolderBody | None = None) -> dict:
        agent_id = body.agent_id if body else None
        return {"lease_s": _lease_op(lambda: coord.heartbeat(task_id, agent_id))}

    @app.post(f"{base}/tasks/{{task_id}}/complete", dependencies=auth)
    def complete(task_id: str, body: CompleteBody) -> dict:
        absent = sorted(h for h in body.outputs.values() if not store.has(h))
        if absent:
            raise HTTPException(400, f"output blobs not uploaded: {absent}")
        _lease_op(lambda: coord.complete(task_id, body.outputs, body.agent_id))
        return {"ok": True}

    @app.post(f"{base}/tasks/{{task_id}}/fail", dependencies=auth)
    def fail(task_id: str, body: FailBody) -> dict:
        _lease_op(lambda: coord.fail(task_id, body.error, body.agent_id))
        return {"ok": True}

    # Shares

    @app.post(f"{base}/shares", dependencies=auth)
    def create_share(body: ShareBody) -> dict:
        if body.kind not in ("anonymous", "protected"):
            raise HTTPException(400, "a share is anonymous or protected")
        settings: dict[str, Any] = {"kind": body.kind, "created_at": clock()}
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
            settings["expires_at"] = clock() + body.expires_in_s
        if not store.has(body.bundle):
            raise HTTPException(400, "bundle blob not uploaded")
        try:
            share_id = unpack_bundle(
                store.get(body.bundle), bundles_dir, cfg.max_bundle_bytes, settings
            )
        except BundleError as exc:
            raise HTTPException(400, str(exc)) from exc
        return {
            "share_id": share_id,
            "url": f"{cfg.share_base_url.rstrip('/')}/s/{share_id}/",
            "kind": body.kind,
            "expires_at": _iso(settings.get("expires_at")),
        }

    @app.get(f"{base}/shares", dependencies=auth)
    def list_shares() -> list[dict]:
        out = []
        for child in bundles_dir.iterdir() if bundles_dir.is_dir() else []:
            if not _SHARE_ID.fullmatch(child.name) or not child.is_dir():
                continue
            try:
                meta = read_meta(bundles_dir, child.name)
            except MetaMissingError:
                meta = {"kind": "anonymous"}  # made before settings; the gateway adopts it
            except ValueError:
                continue  # a damaged file hides one share, it does not fail the listing
            expires = meta.get("expires_at")
            out.append(
                {
                    "share_id": child.name,
                    "kind": meta.get("kind", "anonymous"),
                    "created_at": _iso(meta.get("created_at")),
                    "expires_at": _iso(expires),
                    "expired": expires is not None and clock() >= expires,
                    "views": read_views(bundles_dir, child.name),
                }
            )
        return sorted(out, key=lambda x: x["created_at"] or "", reverse=True)

    @app.delete(f"{base}/shares/{{share_id}}", dependencies=auth)
    def delete_share(share_id: str) -> dict:
        # Only the shape unpack_bundle makes: nothing else ever names a directory here.
        if not _SHARE_ID.fullmatch(share_id):
            raise HTTPException(404, "no such share")
        target = bundles_dir / share_id
        if not target.is_dir():
            raise HTTPException(404, "no such share")
        shutil.rmtree(target)
        remove_share_files(bundles_dir, share_id)
        return {"ok": True}

    # The agent build, for a node that reaches this server but not the Studio (RFC-0020, step 6).
    # No pin here: the server speaks plain HTTP, so this is for a private network (a tailnet).
    from ..service import install

    install.add_routes(app, cfg.agent_dist or install.default_dist(), None)
    return app
