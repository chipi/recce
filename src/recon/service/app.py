"""The Studio engine's HTTP API (build plan, contract 2)."""

import asyncio
import hashlib
import io
import json
import logging
import socket
import threading
import time
from collections.abc import Callable
from pathlib import Path
from urllib.parse import urljoin

import httpx
from fastapi import (
    APIRouter,
    Depends,
    FastAPI,
    File,
    Form,
    HTTPException,
    Request,
    UploadFile,
)
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from PIL import Image
from pydantic import BaseModel

from recon import __version__
from recon import capture_set as cs
from recon.project import Project, ProjectError, ProjectStore, new_id
from recon.project.store import atomic_write
from recon.service import share as share_mod
from recon.service.auth import CODE_TTL_S, Auth, PairingLockedError
from recon.service.events import EventBus
from recon.service.fullpass import (
    ClientFactory,
    ServerError,
    default_client_factory,
    put_blob,
    run_full_pass,
)
from recon.service.preview_api import (
    PreviewFactory,
    default_preview_factory,
    engine_pose,
    normalize_convention,
)
from recon.service.runtime import ProjectRuntime

try:  # HEIC needs the opener; PNG and JPEG do not
    import pi_heif

    pi_heif.register_heif_opener()
except ImportError:  # pragma: no cover
    pass

log = logging.getLogger("recon.service")
# Long side of a scene thumbnail: enough to recognise a photograph in a camera frustum.
THUMB_PX = 192

MAX_UPLOAD_BYTES = 200 * 1024 * 1024
_HEIC_BRANDS = {b"heic", b"heix", b"hevc", b"hevx", b"heim", b"heis", b"mif1", b"msf1"}


def sniff_format(data: bytes) -> str | None:
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:3] == b"\xff\xd8\xff":
        return "jpeg"
    if data[4:8] == b"ftyp" and data[8:12] in _HEIC_BRANDS:
        return "heic"
    return None


def local_addresses(host: str, port: int) -> list[str]:
    """Every address the phone could try; a loopback-only Studio offers just loopback."""
    if host in ("127.0.0.1", "localhost", "::1"):
        return [f"http://127.0.0.1:{port}"]
    found: list[str] = []
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))  # no packet is sent; this picks the outbound interface
            found.append(s.getsockname()[0])
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            found.append(info[4][0])
    except OSError:
        pass
    if host not in ("0.0.0.0", "::"):  # noqa: S104
        found.insert(0, host)
    seen = []
    for ip in found:
        if ip not in seen and not ip.startswith("127."):
            seen.append(ip)
    return [f"http://{ip}:{port}" for ip in seen] or [f"http://127.0.0.1:{port}"]


class PairBody(BaseModel):
    code: str
    client_name: str = "client"


class ProjectBody(BaseModel):
    name: str


class RunBody(BaseModel):
    kind: str = "capture_set"
    device: str | None = None
    manifest: dict = {}


class EndBody(BaseModel):
    manifest: dict = {}
    cameras: dict = {}


class FullPassBody(BaseModel):
    server: str
    server_token: str


class ShareBody(BaseModel):
    kind: str = "anonymous"
    server: str | None = None
    server_token: str | None = None


def _num(d: dict, key: str) -> float:
    v = d.get(key)
    if isinstance(v, bool) or not isinstance(v, int | float):
        raise HTTPException(422, f"intrinsics.{key} must be a number")
    return float(v)


def _image_size(data: bytes) -> tuple[int, int] | None:
    try:
        with Image.open(io.BytesIO(data)) as im:
            return im.size
    except Exception:  # an unreadable image is reported by the caller
        return None


def _read_pngs(**uploads: UploadFile | None) -> dict[str, bytes]:
    out: dict[str, bytes] = {}
    for label, up in uploads.items():
        if up is not None:
            blob = up.file.read(MAX_UPLOAD_BYTES + 1)
            if sniff_format(blob) != "png":
                raise HTTPException(422, f"{label} must be a PNG")
            out[label] = blob
    return out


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


def parse_upload(
    meta: str,
    image: UploadFile,
    depth: UploadFile | None,
    confidence: UploadFile | None,
    convention: dict | None,
) -> Upload:
    """Check one photo upload; returns (record, bytes, format, sha256, size, depth/confidence)."""
    try:
        record = json.loads(meta)
    except json.JSONDecodeError as exc:
        raise HTTPException(422, f"meta is not JSON: {exc}") from exc
    if not isinstance(record, dict):
        raise HTTPException(422, "meta must be one images.json record")
    data = image.file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "image too large")
    fmt = sniff_format(data)
    if fmt is None:
        raise HTTPException(422, "image must be HEIC, JPEG or PNG")
    sha = hashlib.sha256(data).hexdigest()
    if record.get("sha256") not in (None, sha):
        raise HTTPException(422, "meta.sha256 does not match the uploaded bytes")
    extras = _read_pngs(depth=depth, confidence=confidence)
    size = _check_record(record, data, convention)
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
    """The sha256s a manifest lists, from a list of strings or records, or a mapping."""
    items = list(listing.values()) if isinstance(listing, dict) else listing
    if not isinstance(items, list):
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
        k = p["record"]["intrinsics"]
        cameras[sensor] = {
            "model": "pinhole",
            "width": p["width"],
            "height": p["height"],
            **{key: k[key] for key in ("fx", "fy", "cx", "cy")},
        }
    return cameras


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
) -> FastAPI:
    store = ProjectStore(projects_dir)
    auth = Auth(store.root / ".studio" / "tokens.json", launch_token, clock)
    bus = EventBus()
    factory = preview_factory or default_preview_factory
    client_factory = server_client_factory or default_client_factory
    name = studio_name or socket.gethostname()
    runtimes: dict[str, ProjectRuntime] = {}
    runtimes_lock = threading.Lock()

    app = FastAPI(title="Recce Studio engine", version=__version__)
    app.state.auth = auth
    app.state.store = store

    def runtime(project: Project) -> ProjectRuntime:
        with runtimes_lock:
            if project.id not in runtimes:
                runtimes[project.id] = ProjectRuntime(project, factory, bus)
            return runtimes[project.id]

    def drain(project_id: str) -> None:
        """Wait until every queued photograph has been through the preview (tests, full pass)."""
        runtime(project_of(project_id)).drain()

    app.state.drain = drain

    def bearer(request: Request) -> str | None:
        # Never from the query string: a token in a URL ends up in logs and browser history.
        header = request.headers.get("authorization", "")
        if header.lower().startswith("bearer "):
            return header[7:].strip()
        return None

    def require_auth(request: Request) -> None:
        if not auth.valid(bearer(request)):
            raise HTTPException(
                401, "bearer token required", headers={"WWW-Authenticate": "Bearer"}
            )

    def project_of(project_id: str) -> Project:
        try:
            return store.get(project_id)
        except ProjectError as exc:
            raise HTTPException(404, str(exc)) from exc

    def run_of(project: Project, run_id: str) -> dict:
        try:
            return project.run(run_id)
        except ProjectError as exc:
            raise HTTPException(404, str(exc)) from exc

    api = APIRouter(prefix="/api/v1")
    protected = APIRouter(dependencies=[Depends(require_auth)])

    @api.get("/health")
    def health() -> dict:
        return {"ok": True, "version": __version__}

    @protected.post("/pairing/start")
    def pairing_start(request: Request) -> dict:
        used_port = port or request.url.port or 80
        return {
            "code": auth.start_pairing(),
            "expires_in_s": CODE_TTL_S,
            "addresses": local_addresses(bind_host, used_port),
            "fingerprint": None,
            "scheme": "http",
        }

    @api.post("/pair")
    def pair(body: PairBody):
        try:
            token = auth.pair(body.code, body.client_name)
        except PairingLockedError:
            return JSONResponse({"detail": "too many wrong codes; wait a minute"}, 429)
        if token is None:
            raise HTTPException(403, "the code is wrong, expired or already used")
        # fingerprint and scheme are reserved so TLS is additive (amendment 9).
        return {"token": token, "studio_name": name, "fingerprint": None, "scheme": "http"}

    @protected.get("/projects")
    def list_projects() -> list[dict]:
        return [p.summary() for p in store.list()]

    @protected.post("/projects")
    def create_project(body: ProjectBody) -> dict:
        try:
            return {"id": store.create(body.name).id}
        except ProjectError as exc:
            raise HTTPException(422, str(exc)) from exc

    @protected.post("/projects/{project_id}/runs")
    def create_run(project_id: str, body: RunBody) -> dict:
        project = project_of(project_id)
        if body.kind != "capture_set":
            raise HTTPException(422, "only kind 'capture_set' is supported")
        header = dict(body.manifest)
        header.pop("manifest", None)
        if "pose_convention" in header:
            try:
                header["pose_convention"] = normalize_convention(header["pose_convention"])
            except (TypeError, AttributeError, cs.CaptureSetError) as exc:
                raise HTTPException(422, f"pose_convention: {exc}") from exc
        run_id = project.create_run(body.kind, body.device, header)
        conv = header.get("pose_convention")
        project.log(
            f"started run {run_id}; poses are converted on arrival from {conv} to"
            " camera_to_world, OpenCV axes, z up"
            if conv
            else f"started run {run_id}; no pose convention declared, poses are refused",
            client=body.device,
        )
        runtime(project).submit_start(run_id, header)
        return {"run_id": run_id}

    @protected.post("/projects/{project_id}/runs/{run_id}/photos", status_code=202)
    def upload_photo(
        project_id: str,
        run_id: str,
        image: UploadFile = File(...),  # noqa: B008
        meta: str = Form(...),
        depth: UploadFile | None = File(None),  # noqa: B008
        confidence: UploadFile | None = File(None),  # noqa: B008
    ) -> dict:
        project = project_of(project_id)
        run = run_of(project, run_id)
        if run["ended_at"]:
            raise HTTPException(409, "the run has ended")
        up = parse_upload(meta, image, depth, confidence, run["pose_convention"])
        record, data, fmt, sha, size, extras = up
        rt = runtime(project)
        with rt.upload_lock:
            existing = project.photos(run_id)
            for p in existing:
                if p["sha256"] == sha:  # a phone's retry after a lost answer
                    return {"photo_id": p["id"], "sha256": sha}
            idx = record.get("index")
            if not isinstance(idx, int) or isinstance(idx, bool) or idx < 0:
                idx = max((p["idx"] for p in existing), default=0) + 1
            if any(p["idx"] == idx for p in existing):
                raise HTTPException(409, f"index {idx} is taken by another photograph")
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
            )
        photo_id = stored["photo_id"]
        rt.publish("photo_received", {"photo_id": photo_id})
        rt.submit_photo(stored["path"], stored["record"], run_id, run["pose_convention"])
        return {"photo_id": photo_id, "sha256": sha}

    @protected.post("/projects/{project_id}/runs/{run_id}/end")
    def end_run(project_id: str, run_id: str, body: EndBody | None = None) -> dict:
        project = project_of(project_id)
        run = run_of(project, run_id)
        if run["ended_at"]:
            return {"ok": True}
        body = body or EndBody()
        listed = listed_hashes(body.manifest.get("sha256")) if "sha256" in body.manifest else None
        if listed is not None:
            stored = {p["sha256"] for p in project.photos(run_id)}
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
        manifest = build_manifest(project, run, body.manifest)
        cameras = build_cameras(project, run_id, body.cameras)
        project.end_run(run_id, manifest, cameras)
        project.write_images_json(run_id)
        project.log(f"ended run {run_id}")
        runtime(project).submit_end(run_id)
        return {"ok": True}

    @protected.get("/projects/{project_id}/preview")
    def preview(project_id: str) -> dict:
        return runtime(project_of(project_id)).snapshot()

    @protected.get("/projects/{project_id}/gaps")
    def gaps(project_id: str) -> dict:
        return runtime(project_of(project_id)).gaps()

    @protected.get("/projects/{project_id}/datasheet")
    def datasheet(project_id: str) -> dict:
        rt = runtime(project_of(project_id))
        sheet = rt.full_datasheet() or rt.preview_datasheet()
        if not sheet:
            raise HTTPException(404, "no datasheet yet")
        return sheet

    @api.get("/projects/{project_id}/events", dependencies=[Depends(require_auth)])
    async def events(project_id: str) -> StreamingResponse:
        project_of(project_id)
        queue = bus.subscribe(project_id)

        async def stream():
            try:
                yield ": connected\n\n"
                while True:
                    try:
                        yield await asyncio.wait_for(queue.get(), 15)
                    except TimeoutError:
                        yield ": keepalive\n\n"
            finally:
                bus.unsubscribe(project_id, queue)

        return StreamingResponse(
            stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    def _job_thread(project: Project, rt: ProjectRuntime, job_id: str, server: str, token: str):
        def publish(
            state: str, progress: float, result: dict | None = None, error: str | None = None
        ):
            project.update_job(job_id, state, progress, result, error)
            rt.publish("job_status", {"job_id": job_id, "state": state, "progress": progress})

        client = None
        try:
            publish("running", 0.0)
            rt.drain()
            client = client_factory(server, token)
            result = run_full_pass(
                project,
                client,
                rt.snapshot(),
                lambda state, progress: publish(state, progress),
                poll_interval_s,
            )
            publish("done", 1.0, result)
            project.log(f"full pass {job_id} done: {result['reconstruction']}")
        except (ServerError, httpx.HTTPError, OSError, KeyError, ValueError) as exc:
            log.warning("full pass %s failed: %r", job_id, exc)
            publish("failed", 0.0, error=str(exc) or exc.__class__.__name__)
        finally:
            if client is not None:
                client.close()

    @protected.post("/projects/{project_id}/full-pass")
    def full_pass(project_id: str, body: FullPassBody) -> dict:
        project = project_of(project_id)
        if not body.server.startswith(("http://", "https://")):
            raise HTTPException(422, "server must be an http(s) URL")
        if project.photo_count() == 0:
            raise HTTPException(409, "the project has no photographs")
        if project.running_job():
            raise HTTPException(409, "a job is already running for this project")
        rt = runtime(project)
        rt.server = (body.server, body.server_token)
        job_id = project.create_job("full_pass", body.server)
        threading.Thread(
            target=_job_thread,
            args=(project, rt, job_id, body.server, body.server_token),
            name=f"fullpass-{job_id}",
            daemon=True,
        ).start()
        return {"job_id": job_id}

    @protected.get("/projects/{project_id}/jobs/{job_id}")
    def job(project_id: str, job_id: str) -> dict:
        project = project_of(project_id)
        try:
            return project.job(job_id)
        except ProjectError as exc:
            raise HTTPException(404, str(exc)) from exc

    @protected.post("/projects/{project_id}/shares")
    def create_share(project_id: str, body: ShareBody) -> dict:
        project = project_of(project_id)
        rt = runtime(project)
        if body.kind != "anonymous":
            raise HTTPException(422, "only anonymous shares are in this slice")
        server = (
            (body.server, body.server_token) if body.server and body.server_token else rt.server
        )
        if server is None:
            raise HTTPException(409, "no Recce server known: run a full pass or send server")
        rec = project.latest_reconstruction("full", status="done")
        mesh = share_mod.mesh_path(rec / "products") if rec else None
        sheet = rt.full_datasheet()
        if rec is None or mesh is None or sheet is None:
            raise HTTPException(409, "no finished full reconstruction to share")
        numbers = {p["id"]: p["idx"] for p in project.photos()}
        try:
            glb = share_mod.to_glb(mesh.read_bytes(), mesh.suffix)
        except share_mod.MeshError as exc:
            raise HTTPException(422, str(exc)) from exc
        bundle = share_mod.build_bundle(glb, sheet, numbers)
        client = client_factory(*server)
        try:
            sha = put_blob(client, bundle)
            resp = client.post("shares", json={"bundle": sha, "kind": body.kind})
            if resp.status_code not in (200, 201):
                raise HTTPException(502, f"the server refused the share: HTTP {resp.status_code}")
            answer = resp.json()
        except (ServerError, httpx.HTTPError, KeyError, ValueError) as exc:
            raise HTTPException(502, f"the server failed the share: {exc}") from exc
        finally:
            client.close()
        url = urljoin(server[0].rstrip("/") + "/", answer["url"])
        project.add_share(answer.get("share_id") or new_id("shr"), url, body.kind, rec.name)
        project.log(f"published a share of {rec.name}")
        return {"url": url, "share_id": answer.get("share_id")}

    @api.get(
        "/projects/{project_id}/thumbs/{run_id}/{photo_id}", dependencies=[Depends(require_auth)]
    )
    def thumb(project_id: str, run_id: str, photo_id: str) -> FileResponse:
        """A small JPEG of one photograph for the scene; made on this machine, cached."""
        project = project_of(project_id)
        # Only names the catalog holds: never a path built from the request.
        run_of(project, run_id)
        known = {p["id"] for p in project.photos(run_id)}
        if photo_id not in known:
            raise HTTPException(404, "no such photograph")
        out = project.path / "recce" / "thumbs" / run_id / f"{Path(photo_id).stem}.jpg"
        if not out.is_file():
            with Image.open(project.run_dir(run_id) / "images" / photo_id) as im:
                im = im.convert("RGB")
                im.thumbnail((THUMB_PX, THUMB_PX))
                buf = io.BytesIO()
                im.save(buf, "JPEG", quality=80)
            out.parent.mkdir(parents=True, exist_ok=True)
            atomic_write(out, buf.getvalue())
        return FileResponse(out, media_type="image/jpeg")

    @api.get("/projects/{project_id}/files/{path:path}", dependencies=[Depends(require_auth)])
    def files(project_id: str, path: str):
        project = project_of(project_id)
        target = (project.path / path).resolve()
        allowed = (project.recce_dir / "reconstructions").resolve()
        # Only products leave this route: never originals, catalogs or notes.
        try:
            rel = target.relative_to(allowed)
        except ValueError:
            raise HTTPException(404, "no such file") from None
        if len(rel.parts) < 3 or rel.parts[1] != "products" or not target.is_file():
            raise HTTPException(404, "no such file")
        return FileResponse(target)

    api.include_router(protected)
    app.include_router(api)
    if ui_dir is not None:
        mount_ui(app, ui_dir)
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
