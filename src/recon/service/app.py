"""The Studio engine's HTTP API (build plan, contract 2)."""

import asyncio
import errno
import hashlib
import io
import itertools
import json
import logging
import shutil
import socket
import sqlite3
import tempfile
import threading
import time
import zipfile
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import asynccontextmanager, contextmanager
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
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from PIL import Image
from pydantic import BaseModel, Field

from recon import SERVER_PROTOCOL, __version__, develop, limits, markers
from recon import advice as advice_mod
from recon import capture_set as cs
from recon import export as model_export_mod
from recon import workflows as wf
from recon.project import Project, ProjectError, ProjectStore, new_id
from recon.project.store import atomic_write
from recon.safe import UnsafeNameError, safe_name
from recon.service import catalogs_api, client_json, develop_api, install, renditions
from recon.service import home as home_mod
from recon.service import jobs as jobs_mod
from recon.service import nodes as nodes_mod
from recon.service import share as share_mod
from recon.service.auth import CODE_TTL_S, Auth, PairingLockedError
from recon.service.calibration import intrinsics_from_exif
from recon.service.events import EventBus
from recon.service.fullpass import (
    WORKING_LONG_SIDE,
    ClientFactory,
    JobCancelledError,
    ServerError,
    default_client_factory,
    follow_job,
    put_blob,
    run_full_pass,
)
from recon.service.gate import Gate
from recon.service.home import CatalogError, Catalogs, is_project, same_folder, studio_home
from recon.service.importing import (
    IMPORT_SUFFIXES,
    NO_CALIBRATION,
    capture_time,
    default_source_roots,
    embedded_preview,
    group_runs,
    iso,
    list_sources,
    too_broad,
    walk_photographs,
)
from recon.service.network import plan_addresses
from recon.service.notices import Notices, watch_nodes
from recon.service.pairing import build_pair_url, qr_svg
from recon.service.preview_api import (
    PreviewFactory,
    default_preview_factory,
    engine_pose,
    normalize_convention,
)
from recon.service.runtime import ProjectRuntime
from recon.service.tls import TlsIdentity

try:  # HEIC needs the opener; PNG and JPEG do not
    import pi_heif

    pi_heif.register_heif_opener()
except ImportError:  # pragma: no cover
    pass

log = logging.getLogger("recon.service")
# Long side of a scene thumbnail: enough to recognise a photograph in a camera frustum.
THUMB_PX = 192

MAX_UPLOAD_BYTES = limits.PHOTOGRAPH_BYTES
MAX_IMPORT_PHOTOS = limits.PHOTOGRAPHS
# The most file names a result lists.
MAX_LISTED = 100
MAX_WORKFLOW_BYTES = 1 << 20
_HEIC_BRANDS = {b"heic", b"heix", b"hevc", b"hevx", b"heim", b"heis", b"mif1", b"msf1"}


def sniff_format(data: bytes) -> str | None:
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:3] == b"\xff\xd8\xff":
        return "jpeg"
    if data[4:8] == b"ftyp" and data[8:12] in _HEIC_BRANDS:
        return "heic"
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


class RunBody(BaseModel):
    kind: str = "capture_set"
    device: str | None = None
    manifest: dict = {}


class EndBody(BaseModel):
    manifest: dict = {}
    cameras: dict = {}


class FullPassBody(BaseModel):
    # Both empty: the server saved on the Nodes page (recon.service.nodes).
    server: str = ""
    server_token: str = ""
    # mesh_textured, mesh_dense (OpenMVS) and splat (Brush); none: the project's workflow says.
    products: list[str] | None = None


class ImportBody(BaseModel):
    folder: str
    workflow: WorkflowRef | None = None  # for this import's photographs; none: the project's


class ShareBody(BaseModel):
    kind: str = "anonymous"
    password: str | None = None
    expires_in_s: int | None = None
    server: str | None = None
    server_token: str | None = None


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
    ref = row["workflow"]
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


def _from_workflow(workflows: wf.WorkflowStore, ref: dict) -> tuple[list[str], dict]:
    """A full pass's products and job params from the project's workflow at its version."""
    try:
        resolved = wf.resolve(workflows.get(ref["id"], ref["version"]))
    except wf.WorkflowError as exc:
        raise HTTPException(
            409, f"the project's workflow cannot be used ({exc}): choose another"
        ) from exc
    products, targets = wf.products_and_targets(resolved)
    params = {**resolved["fused"]["settings"], "workflow": ref}
    return products, params | ({"targets": targets} if targets else {})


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
    try:
        record = client_json.photo_record(record)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    data = image.file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "image too large")
    fmt = sniff_format(data)
    if fmt is None:
        raise HTTPException(422, "image must be HEIC, JPEG or PNG")
    sha = hashlib.sha256(data).hexdigest()
    if record.get("sha256") not in (None, sha):
        raise HTTPException(422, "meta.sha256 does not match the uploaded bytes")
    try:
        limits.check_pixels(data, what="the photograph")
    except limits.LimitError as exc:
        raise HTTPException(422, str(exc)) from exc
    extras = _read_pngs(depth=depth, confidence=confidence)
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


def read_photograph(path: Path) -> tuple[bytes, str, tuple[int, int]] | None:
    """A file's bytes, format and size, or None when it is too large or not a photograph.
    Raises OSError when the file cannot be read and LimitError over the pixel limit."""
    if path.stat().st_size > MAX_UPLOAD_BYTES:
        return None
    limits.check_pixels(path, what="the photograph")
    data = path.read_bytes()
    if develop.is_raw(path):
        try:
            return data, path.suffix.lower()[1:], renditions.upright_size(path)
        except Exception:  # LibRaw's errors have no common base with OSError
            return None
    fmt = sniff_format(data)
    size = _image_size(data) if fmt else None
    return (data, fmt, size) if fmt and size else None


def _intrinsics(path: Path, data: bytes, size: tuple[int, int]) -> dict | None:
    """From the file's EXIF, else from the preview a RAW file carries."""
    k = intrinsics_from_exif(data, size[0], size[1])
    if k is None and develop.is_raw(path) and (preview := embedded_preview(path)):
        k = intrinsics_from_exif(preview, size[0], size[1])
    return k


def store_upload(
    project: Project, rt: ProjectRuntime, run_id: str, record: dict, up: Upload
) -> tuple[dict, bool]:
    """Store one checked photograph in a run: (photo, new). Bytes the run already holds are
    answered with the held photograph, as a phone's retry after a lost answer needs."""
    _, data, fmt, sha, size, extras = up
    with rt.upload_lock:
        keys = project.photo_keys(run_id)
        for _, held_sha, held_id in keys:
            if held_sha == sha:
                return {"photo_id": held_id, "sha256": sha}, False
        idx = record.get("index")
        if not isinstance(idx, int) or isinstance(idx, bool) or idx < 0:
            idx = max((k[0] for k in keys), default=0) + 1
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


class SpoolOnCatalog:
    """Python's temporary folder for this process, kept on the open catalog's disk: a multipart
    body is spooled there before its handler runs, and the system's may be a RAM disk."""

    def __init__(self, root: Callable[[], Path]) -> None:
        self._root = root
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
            folder = root / ".uploads" / "tmp"
            try:
                if not root.is_dir():  # its disk is out: the routes answer 503
                    raise FileNotFoundError(root)
                if folder not in self._cleaned:
                    shutil.rmtree(folder, ignore_errors=True)  # a killed Studio's leftovers
                    self._cleaned.add(folder)
                folder.mkdir(parents=True, exist_ok=True)
                tempfile.tempdir = str(folder)
            except OSError:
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


def _link_warning(protocol: object, relay: Callable) -> str | None:
    """What stands between this Studio and a server that answers: another protocol, or a token
    that is not a Studio's."""
    if protocol != SERVER_PROTOCOL:
        if isinstance(protocol, int) and protocol > SERVER_PROTOCOL:
            return "the Recce server is newer than this Studio: update the Studio"
        return "the Recce server is older than this Studio: update the server, then its nodes"
    try:
        relay(lambda c: c.get("nodes"))
    except HTTPException as exc:
        if exc.status_code == 403:
            return (
                "this token is a render node's, not a Studio's: make one with "
                "`recon server pair-code --studio`"
            )
        if exc.status_code == 401:
            return "the Recce server refuses this token"
    return None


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
    tls: TlsIdentity | None = None,
    hosts: Callable[[], list[str]] | None = None,
    agent_dist: Path | None = None,
    home: Path | None = None,
) -> FastAPI:
    roots = default_source_roots() if source_roots is None else source_roots
    catalogs = Catalogs(home or studio_home())
    store = OpenStore(ProjectStore(catalogs.start(projects_dir).path, create=False))
    presets = develop_api.PresetStore(catalogs.home)
    workflows = wf.WorkflowStore(catalogs.home, presets=presets.own_ids)
    auth = Auth(catalogs.home / "tokens.json", launch_token, clock)
    bus = EventBus()
    factory = preview_factory or default_preview_factory
    client_factory = server_client_factory or default_client_factory
    name = studio_name or socket.gethostname()
    scheme = "https" if tls else "http"
    fingerprint = tls.pin if tls else None
    phone_hosts_now = hosts or cached(lambda: default_hosts(bind_host))
    notices = Notices(catalogs.home, clock)
    # By project folder, not id: two catalogs may hold copies of one project.
    runtimes: dict[str, ProjectRuntime] = {}
    runtimes_lock = threading.Lock()
    # Held while the open catalog changes and while work that pins it starts.
    switch_lock = threading.RLock()
    # (project, run) still open when its catalog was left: a capture finishes where it started.
    carried: dict[tuple[str, str], Path] = {}
    studio_bus = EventBus()
    # The catalog folders an archive is being imported into.
    archiving: list[Path] = []
    spool = SpoolOnCatalog(lambda: store.root)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        spool.start()
        try:
            yield
        finally:
            spool.stop()

    app = FastAPI(title="Recce Studio engine", version=__version__, lifespan=lifespan)
    app.add_middleware(SpoolGuard, spool=spool)
    # Added last, so it is first: nothing is read of a request it refuses.
    app.add_middleware(Gate, api=app, auth=auth, catalog_root=lambda: store.root)

    @app.exception_handler(UnsafeNameError)
    async def unsafe_name(_: Request, exc: UnsafeNameError) -> JSONResponse:
        log.warning("refused a name or a stored path: %s", exc)
        return JSONResponse({"detail": "no such file in the project"}, 404)

    @app.exception_handler(limits.LimitError)
    async def over_limit(_: Request, exc: limits.LimitError) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, 422)

    app.state.auth = auth
    app.state.store = store
    app.state.catalogs = catalogs

    def runtime(project: Project) -> ProjectRuntime:
        key = str(project.path)
        with runtimes_lock:
            if key not in runtimes:
                runtimes[key] = ProjectRuntime(project, factory, bus)
            return runtimes[key]

    def drain(project_id: str) -> None:
        """Wait until every queued photograph has been through the preview (tests, full pass)."""
        runtime(project_of(project_id)).drain()

    app.state.drain = drain
    app.state.runtime = runtime
    app.state.runtimes = runtimes
    app.state.bus = bus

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

    def require_owner(request: Request) -> None:
        if not auth.is_launch(bearer(request)):
            raise HTTPException(403, "only the Studio itself changes catalogs")

    def require_studio(request: Request) -> None:
        """The other routes a paired phone is refused (the table in recon.service.auth)."""
        if not auth.is_launch(bearer(request)):
            raise HTTPException(403, "only the Studio itself may do this")

    owner = [Depends(require_studio)]

    def may_name_a_server(request: Request, server: str | None, token: str | None) -> None:
        # Naming a server sends the photographs or their model there.
        if server or token:
            require_studio(request)

    def require_folder() -> None:
        # 503, not a 4xx: the phone drops what a 4xx refuses, and this ends when the disk is back.
        if not store.root.is_dir():
            raise HTTPException(
                503, f"{catalogs.open.name}: its folder is not there: connect the disk"
            )

    def project_of(project_id: str) -> Project:
        try:
            return store.get(project_id)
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

    @api.get("/health")
    def health() -> dict:
        return {"ok": True, "version": __version__}

    def pairing_answer(request: Request, code: str) -> dict:
        used_port = port or request.url.port or 80
        host_ports = [f"{h}:{used_port}" for h in phone_hosts_now()]
        return {
            "code": code,
            "expires_in_s": CODE_TTL_S,
            "addresses": [f"{scheme}://{a}" for a in host_ports],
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

    @protected.get("/pairings", dependencies=owner)
    def pairing_list() -> dict:
        return {"pairings": auth.pairings()}

    @protected.delete("/pairings/{pairing_id}", dependencies=owner)
    def pairing_remove(pairing_id: str) -> dict:
        if not auth.remove(pairing_id):
            raise HTTPException(404, "no such paired phone")
        return {"removed": pairing_id}

    @api.post("/pair")
    def pair(body: PairBody):
        try:
            token = auth.pair(body.code, body.client_name)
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
        }

    @protected.get("/projects")
    def list_projects() -> list[dict]:
        return [_described(workflows, p.summary()) for p in store.list()]

    @protected.get("/projects/{project_id}")
    def project_detail(project_id: str) -> dict:
        return _described(workflows, project_of(project_id).detail())

    # The catalog (owner, 2026-12-24): rename, tag, archive, delete, export and import.

    class ProjectEdit(BaseModel):
        name: str | None = None
        tags: list[str] | None = None
        archived: bool | None = None
        workflow: WorkflowRef | None = None

    @protected.patch("/projects/{project_id}", dependencies=owner)
    def project_edit(project_id: str, body: ProjectEdit) -> dict:
        project = project_of(project_id)
        chosen = _chosen(workflows, body.workflow)
        try:
            project.update_meta(body.name, body.tags, body.archived, chosen)
        except ProjectError as exc:
            raise HTTPException(422, str(exc)) from exc
        return _described(workflows, project.summary())

    @protected.delete("/projects/{project_id}", dependencies=owner)
    def project_delete(project_id: str, confirm: str = "") -> dict:
        project = project_of(project_id)
        if confirm != project.name:
            raise HTTPException(409, "confirm with the project's exact name")
        if project.running_job():
            raise HTTPException(409, "a full pass is running for this project")
        with runtimes_lock:
            rt = runtimes.pop(str(project.path), None)
        if rt is not None:
            rt.shutdown()
        moved = ProjectStore(project.path.parent).remove(project.id)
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
    async def thumbnail_put(project_id: str, request: Request) -> dict:
        project = project_of(project_id)
        body = bytearray()
        async for chunk in request.stream():
            body += chunk
            if len(body) > thumbnail_max:
                break
        if not body.startswith(b"\xff\xd8") or len(body) > thumbnail_max:
            raise HTTPException(422, "a JPEG of at most 2 MB")
        await run_in_threadpool(project.set_thumbnail, bytes(body))
        return {"thumbnail": project.thumbnail_at()}

    @protected.get("/projects/{project_id}/thumbnail")
    def thumbnail_get(project_id: str) -> FileResponse:
        project = project_of(project_id)
        if not project.thumbnail_path.is_file():
            raise HTTPException(404, "no picture yet")
        return FileResponse(project.thumbnail_path, media_type="image/jpeg")

    # The model for other tools and for a printer (recon.export): a zip of the asked formats.
    model_files = {
        "mesh_textured": "mesh_textured.glb",
        "mesh_dense": "mesh_dense.glb",
        "mesh": "mesh.glb",
    }

    @protected.get("/projects/{project_id}/model-export")
    def model_export(
        project_id: str,
        formats: str = "obj",
        product: str | None = None,
        size_mm: float = 150.0,
        fill: str = "shell",
        wall_mm: float = 2.0,
        base: bool = True,
        bed_mm: str | None = None,
    ) -> FileResponse:
        project = project_of(project_id)
        rec = project.latest_reconstruction("full", status="done")
        if rec is None:
            raise HTTPException(409, "an export needs a finished full pass")
        products = rec / "products"
        names = [product] if product else list(model_files)
        source = next(
            (products / model_files[n] for n in names
             if n in model_files and (products / model_files[n]).is_file()),
            None,
        )  # fmt: skip
        if source is None:
            raise HTTPException(404, "this full pass holds no such model")
        asked = [f for f in formats.split(",") if f]
        if not asked or any(
            f not in (*model_export_mod.PLAIN, *model_export_mod.PRINT) for f in asked
        ):
            raise HTTPException(422, "formats: obj, ply, glb, stl, 3mf")
        if fill not in ("shell", "down", "enclosed") or not 10 <= size_mm <= 2000:
            raise HTTPException(422, "fill: shell, down or enclosed; size_mm from 10 to 2000")
        bed = None
        if bed_mm:
            try:
                x, y, z = (float(v) for v in bed_mm.lower().split("x"))
            except ValueError as exc:
                raise HTTPException(422, "bed_mm as 220x220x250") from exc
            bed = (x, y, z)
        spec = model_export_mod.PrintSpec(
            size_mm=size_mm, base=base, bed_mm=bed, fill=fill, wall_mm=wall_mm
        )
        data, report = model_export_mod.export(source, project.path.name, asked, spec)
        refused = (report.get("print") or {}).get("error")
        if refused and not any(f in model_export_mod.PLAIN for f in asked):
            raise HTTPException(422, f"no print file was made: {refused}")
        out_dir = project.path.parent / ".exports"
        out_dir.mkdir(exist_ok=True)
        out = out_dir / f"{project.path.name}-model.zip"
        atomic_write(out, data)
        project.log(f"exported the model ({', '.join(asked)}): {json.dumps(report.get('print'))}")
        return FileResponse(
            out,
            media_type="application/zip",
            filename=out.name,
            headers={"X-Recce-Export": json.dumps(report)},
        )

    @protected.get("/projects/{project_id}/export", dependencies=owner)
    def project_export(project_id: str, results: bool = True) -> FileResponse:
        project = project_of(project_id)
        out_dir = project.path.parent / ".exports"
        out_dir.mkdir(exist_ok=True)
        out = out_dir / f"{project.path.name}.recce.zip"
        ProjectStore(project.path.parent).export(project.id, out, results=results)
        return FileResponse(out, media_type="application/zip", filename=out.name)

    @protected.post("/projects/import-archive", dependencies=owner)
    def project_import(file: UploadFile = File(...)) -> dict:  # noqa: B008
        into = archive_begins()
        try:
            tmp = into.root / ".exports" / f"upload-{new_id('imp')}.zip"
            tmp.parent.mkdir(exist_ok=True)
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
    def create_run(project_id: str, body: RunBody) -> dict:
        # A run made while the catalog changes would be missed by the switch's list of open runs.
        with switch_lock:
            return start_run(project_id, body)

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
        return {"run_id": run_id, "catalog": open_catalog_id()}

    @protected.post("/projects/{project_id}/runs/{run_id}/photos", status_code=202)
    def upload_photo(
        project_id: str,
        run_id: str,
        image: UploadFile = File(...),  # noqa: B008
        meta: str = Form(...),
        depth: UploadFile | None = File(None),  # noqa: B008
        confidence: UploadFile | None = File(None),  # noqa: B008
    ) -> dict:
        project = capture_project(project_id, run_id)
        run = run_of(project, run_id)
        if run["ended_at"]:
            raise HTTPException(409, "the run has ended")
        up = parse_upload(meta, image, depth, confidence, run["pose_convention"])
        rt = runtime(project)
        photo, new = store_upload(project, rt, run_id, up[0], up)
        if not new:
            return photo
        rt.publish("photo_received", {"photo_id": photo["photo_id"]})
        rt.submit_photo(photo["path"], photo["record"], run_id, run["pose_convention"])
        return {"photo_id": photo["photo_id"], "sha256": photo["sha256"]}

    @protected.post("/projects/{project_id}/runs/{run_id}/end")
    def end_run(project_id: str, run_id: str, body: EndBody | None = None) -> dict:
        project = capture_project(project_id, run_id)
        run = run_of(project, run_id)
        if run["ended_at"]:
            return {"ok": True}
        body = body or EndBody()
        try:
            manifest = client_json.end_manifest(body.manifest)
            cameras = client_json.cameras(body.cameras)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        if "sha256" in manifest:
            listed = listed_hashes(manifest["sha256"])
            if listed is None:
                raise HTTPException(422, "manifest.sha256 is a list of the photographs' hashes")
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
        finish_run(project, runtime(project), run, manifest, cameras)
        return {"ok": True}

    def _import_file(
        project: Project,
        rt: ProjectRuntime,
        run_id: str,
        path: Path,
        source_name: str,
        known: set[str],
        reasons: dict[str, str],
    ) -> tuple[str, dict | None]:
        """Store one file: ("stored" | "duplicates" | "unreadable", its calibration)."""
        try:
            read = read_photograph(path)
        except limits.LimitError as exc:
            log.warning("not importing %s: %s", path, exc)
            reasons[source_name] = str(exc)
            read = None
        if read is None:
            return "unreadable", None
        data, fmt, size = read
        sha = hashlib.sha256(data).hexdigest()
        if sha in known:
            return "duplicates", None
        record: dict = {"source_name": source_name}
        k = _intrinsics(path, data, size)
        if k is not None:
            record["intrinsics"] = k
        else:
            # Kept in the catalog so a reload still lists it as not placed.
            record["held"] = NO_CALIBRATION
        photo, new = store_upload(project, rt, run_id, record, ({}, data, fmt, sha, size, {}))
        known.add(sha)
        if not new:
            return "duplicates", None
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
        return "stored", k

    def _import_run(
        project: Project,
        rt: ProjectRuntime,
        run_id: str,
        files: list[Path],
        known: set[str],
        names: dict[Path, str],
        extra: dict,
        staging: Path | None,
    ) -> int:
        """Store one run's photographs and record what became of each file in its header;
        returns how many could not be stored."""
        counts = {"found": len(files), "stored": 0, "duplicates": 0, "unreadable": 0, "failed": 0}
        listed: dict[str, list[str]] = {"unreadable": [], "failed": []}
        calibrated = done = 0
        reasons: dict[str, str] = {}  # why a file over a limit was not taken

        def lost(outcome: str, path: Path) -> None:
            counts[outcome] += 1
            listed[outcome].append(names.get(path, path.name))

        try:
            develop_api.import_group(project, run_id, files, workflows, presets)
            for path in files:
                try:
                    outcome, k = _import_file(
                        project, rt, run_id, path, names.get(path, path.name), known, reasons
                    )
                except Exception:
                    # One photograph that cannot be stored does not end the import.
                    log.exception("importing %s into %s failed", path, run_id)
                    lost("failed", path)
                else:
                    if outcome == "unreadable":
                        lost(outcome, path)
                    else:
                        counts[outcome] += 1
                        calibrated += k is not None
                done += 1
        finally:
            for path in files[done:]:  # the import broke off: these were never tried
                lost("failed", path)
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
                    + (f"; {counts['unreadable']} unreadable" if counts["unreadable"] else "")
                    + (f"; {counts['failed']} failed to store" if counts["failed"] else "")
                    + (f"; {left} more were not imported" if left else "")
                )
            except Exception:
                log.exception("recording the import into %s failed", run_id)
        return counts["failed"]

    def _import_thread(
        project: Project,
        rt: ProjectRuntime,
        runs: list[tuple[str, list[Path]]],
        names: dict[Path, str],
        extra: dict,
        staging: Path | None,
    ) -> None:
        ended: set[str] = set()
        failed = 0
        complete = False

        def end(run_id: str) -> None:
            ended.add(run_id)
            try:
                finish_run(project, rt, project.run(run_id))
            except Exception:
                log.exception("ending the import run %s failed", run_id)

        try:
            known = project.known_hashes()
            for i, (run_id, files) in enumerate(runs):
                failed += _import_run(
                    project, rt, run_id, files, known, names, extra if i == 0 else {}, staging
                )
                if i < len(runs) - 1:
                    end(run_id)
            complete = True
        finally:
            # Staged copies go only when every one of them is safely stored or will never be.
            if staging is not None and complete and not failed:
                shutil.rmtree(staging, ignore_errors=True)
            # Freed before the last run is marked ended, so a client that sees it end may import
            # again; every run ends whatever happened above, or a client waiting for it waits
            # forever.
            rt.import_lock.release()
            for run_id, _ in runs:
                if run_id not in ended:
                    end(run_id)

    @protected.post("/projects/{project_id}/import", dependencies=owner)
    def import_folder(project_id: str, body: ImportBody) -> dict:
        project = project_of(project_id)
        folder = Path(body.folder).expanduser()
        if not folder.is_dir():
            raise HTTPException(422, f"{body.folder} is not a folder")
        if too_broad(folder):
            raise HTTPException(
                422,
                f"{body.folder} is too much to search: choose the folder the photographs are in",
            )
        try:
            found, refused_folders = walk_photographs(folder)
        except OSError as exc:
            raise HTTPException(422, f"{body.folder} cannot be read: {exc.strerror}") from exc
        files = found[:MAX_IMPORT_PHOTOS]
        if not files:
            raise HTTPException(422, f"{body.folder} holds no photographs (JPEG, PNG, HEIC or RAW)")
        chosen = _chosen(workflows, body.workflow)
        left = len(found) - len(files)
        extra = {"not_imported": left} if left else {}
        if refused_folders:
            extra["unreadable_folders"] = refused_folders
        answer = begin_import(
            project, files, chosen, {"source": "folder", "folder": str(folder)}, extra=extra
        )
        answer = {**answer, "not_imported": left, "unreadable_folders": refused_folders}
        if left:
            answer["message"] = (
                f"{left} more were not imported: one import holds at most {MAX_IMPORT_PHOTOS}."
                " Import their folders one by one."
            )
        return answer

    def begin_import(
        project: Project,
        files: list[Path],
        chosen: dict | None,
        origin: dict,
        device: str = "import",
        staging: Path | None = None,
        names: dict[Path, str] | None = None,
        extra: dict | None = None,
    ) -> dict:
        """Runs for these files, grouped by capture session, imported on a thread. `staging` is a
        folder of uploaded copies, removed when all of them are in; `names` their own names."""
        folder = origin.get("folder") or origin["source"]
        names = names or {}
        groups = group_runs(
            files,
            {p: capture_time(p) for p in files},
            order=lambda p: f"{names[p]}/{p}" if p in names else str(p),
        )
        with switch_lock:
            rt = runtime(project)
            if not rt.import_lock.acquire(blocking=False):
                # 503, not 409: it ends by itself, and the phone tries a 503 again.
                raise HTTPException(
                    503,
                    "an import is already running for this project",
                    headers={"Retry-After": "10"},
                )

        try:
            made: list[tuple[str, list[Path]]] = []
            answer = []
            for group in groups:
                header: dict = {**origin, "import": {"found": len(group["files"])}}
                if group["from"] is None:
                    header["undated"] = True
                else:
                    header["captured"] = {"from": iso(group["from"]), "to": iso(group["to"])}
                if chosen:
                    header["workflow"] = chosen
                run_id = project.create_run("capture_set", device, header)
                project.log(f"started run {run_id}; importing from {folder}, no pose convention")
                rt.submit_start(run_id, header)
                made.append((run_id, group["files"]))
                when = {k: header[k] for k in ("captured", "undated") if k in header}
                answer.append({"run_id": run_id, "found": len(group["files"]), **when})
            threading.Thread(
                target=_import_thread,
                args=(project, rt, made, names, extra or {}, staging),
                name=f"import-{made[0][0]}",
                daemon=True,
            ).start()
        except BaseException:
            rt.import_lock.release()
            raise
        return {"run_id": made[0][0], "found": len(files), "runs": answer}

    # Photographs sent file by file: from the phone's library, a card reader on the phone, or the
    # browser's own computer (owner, 2026-12-24). They are staged, then imported like a folder.
    uploads: dict[str, dict] = {}
    uploads_lock = threading.Lock()

    class UploadStart(BaseModel):
        workflow: WorkflowRef | None = None
        device: str = "upload"
        count: int | None = Field(None, ge=0)

    def upload_of(project_id: str, upload_id: str) -> dict:
        with uploads_lock:
            entry = uploads.get(upload_id)
        if entry is None or entry["project"] != project_id:
            raise HTTPException(404, "no such upload")
        if not entry["folder"].is_dir() and not entry["path"].parent.is_dir():
            raise HTTPException(503, "the catalog's folder is not there: connect the disk")
        return entry

    def in_progress(owner_of: str) -> int:
        """This token's uploads touched lately; an abandoned one stops counting. Called with
        `uploads_lock` held."""
        since = time.monotonic() - limits.UPLOAD_IDLE_S
        return sum(1 for u in uploads.values() if u["owner"] == owner_of and u["touched"] > since)

    @protected.post("/projects/{project_id}/uploads")
    def upload_start(project_id: str, body: UploadStart, request: Request) -> dict:
        project = project_of(project_id)
        chosen = _chosen(workflows, body.workflow)
        if body.count is not None and body.count > limits.PHOTOGRAPHS:
            raise HTTPException(422, f"an upload holds at most {limits.PHOTOGRAPHS} photographs")
        upload_id = new_id("upl")
        folder = project.path.parent / ".uploads" / upload_id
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
            uploads[upload_id] = {
                "owner": owner_of, "touched": time.monotonic(), "bytes": 0,
                "project": project.id, "path": project.path, "folder": folder, "workflow": chosen,
                "device": body.device.strip()[:60] or "upload", "count": body.count,
                # By the phone's index, else by name and content: a retry counts once.
                "files": {}, "refused": {}, "staged": 0,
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
            part.replace(target)
        except OSError as exc:
            part.unlink(missing_ok=True)
            if exc.errno == errno.ENOSPC:
                raise HTTPException(507, "the Studio's disk is full") from exc
            raise
        return digest.hexdigest(), size

    # A plain def: the copy runs on a worker thread, not on the event loop.
    @protected.post("/projects/{project_id}/uploads/{upload_id}/files")
    def upload_file(
        project_id: str,
        upload_id: str,
        file: UploadFile = File(...),  # noqa: B008
        index: int | None = Form(None),
    ) -> dict:
        entry = upload_of(project_id, upload_id)
        name = Path(file.filename or "").name
        refusal_key = ("index", index) if index is not None else ("name", name)

        def refuse(status: int, why: str) -> HTTPException:
            with uploads_lock:
                entry["refused"][refusal_key] = name or "the file"
            return HTTPException(status, why)

        if Path(name).suffix.lower() not in IMPORT_SUFFIXES:
            raise refuse(422, f"{name or 'the file'} is not a photograph (JPEG, PNG, HEIC or RAW)")
        if file.size is not None and file.size > MAX_UPLOAD_BYTES:
            limit = MAX_UPLOAD_BYTES >> 20
            raise refuse(413, f"{name} is larger than {limit} MB, the most for one photograph")
        # The import copies what is staged, so all of it has to fit again.
        room = shutil.disk_usage(entry["folder"]).free - limits.FREE_RESERVE_BYTES
        if entry["bytes"] + (file.size or 0) > room:
            raise HTTPException(507, "the Studio's disk is too full for this upload")
        with uploads_lock:
            entry["touched"] = time.monotonic()
            if len(entry["files"]) >= MAX_IMPORT_PHOTOS:
                raise HTTPException(422, f"an upload holds at most {MAX_IMPORT_PHOTOS} photographs")
            entry["staged"] += 1
            number = entry["staged"]
        # Numbered: two cameras both have a DSC_0001. The end of a long name keeps its suffix.
        target = entry["folder"] / _staged_name(number, name)
        sha, size = stage(file.file, target)
        identity = ("index", index) if index is not None else ("file", name, sha)
        with uploads_lock:
            held = entry["files"].get(identity)
            if held is not None and held[2] == sha:
                target.unlink()
            else:
                if held is not None:
                    held[0].unlink(missing_ok=True)
                entry["files"][identity] = (target, name, sha)
                entry["bytes"] += size
            entry["refused"].pop(refusal_key, None)
        return {"photo_id": name, "sha256": sha, "bytes": size}

    @protected.post("/projects/{project_id}/uploads/{upload_id}/finish")
    def upload_finish(project_id: str, upload_id: str, partial: bool = False) -> dict:
        entry = upload_of(project_id, upload_id)
        if not is_project(entry["path"]):
            raise HTTPException(404, f"no project {project_id}")
        project = Project(entry["path"])
        with uploads_lock:
            held = dict(entry["files"])
            refused = dict(entry["refused"])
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
            if seen and all(k[0] == "index" for k in seen):
                got = {k[1] for k in seen}
                absent = (i for i in range(1, declared + 1) if i not in got)
                detail["missing_indices"] = list(itertools.islice(absent, MAX_LISTED))
            raise HTTPException(409, detail)
        if not held:
            raise HTTPException(422, "the upload holds no photographs")
        names = {path: name for path, name, _ in held.values()}
        started = begin_import(
            project, sorted(names), entry["workflow"], {"source": "upload"},
            device=entry["device"], staging=entry["folder"], names=names,
        )  # fmt: skip
        with uploads_lock:
            uploads.pop(upload_id, None)
        return {
            "run_id": started["run_id"],
            "photos": len(names),
            "runs": started["runs"],
            "missing": missing,
            "refused": sorted(refused.values())[:MAX_LISTED],
        }

    @protected.get("/import/sources", dependencies=owner)
    def import_sources() -> list[dict]:
        return list_sources(roots)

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
        for p in store.list():
            versions = out.setdefault(p.workflow["id"], {})
            versions.setdefault(str(p.workflow["version"]), []).append({"id": p.id, "name": p.name})
        return out

    def one_workflow(wid: str, version: int | None = None) -> dict:
        doc = workflows.get(wid, version)
        keys = ("id", "name", "system", "version", "description", "based_on")
        return {
            **{k: doc[k] for k in keys},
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
            workflows.save(workflow_id, body.steps, body.name, body.description)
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

    # The Recce server and its render nodes (recon.service.nodes)

    class ServerBody(BaseModel):
        server: str
        token: str

    def server_client() -> httpx.Client:
        saved = nodes_mod.load(catalogs.home)
        if saved is None:
            raise HTTPException(409, "no Recce server saved: add one on the Nodes page")
        return client_factory(saved["server"], saved["token"])

    def relay(call: Callable[[httpx.Client], httpx.Response]) -> dict:
        client = server_client()
        try:
            r = call(client)
        except httpx.HTTPError as exc:
            raise HTTPException(502, f"the Recce server did not answer: {exc}") from exc
        finally:
            client.close()
        if r.status_code >= 400:
            raise HTTPException(r.status_code, r.text[:300])
        return r.json()

    @protected.get("/server")
    def server_saved() -> dict:
        saved = nodes_mod.load(catalogs.home)
        if saved is None:
            return {"server": None}
        try:
            health = relay(lambda c: c.get("health"))
        except HTTPException as exc:
            return {"server": saved["server"], "reachable": False, "error": exc.detail}
        link = {
            "server": saved["server"],
            "reachable": True,
            "name": health.get("name"),
            "version": health.get("version"),
        }
        if warning := _link_warning(health.get("protocol"), relay):
            link["warning"] = warning
        return link

    @protected.post("/server", dependencies=owner)
    def server_save(body: ServerBody) -> dict:
        if not body.server.startswith(("http://", "https://")):
            raise HTTPException(422, "server must be an http(s) URL")
        nodes_mod.save(catalogs.home, body.server, body.token)
        return server_saved()

    @protected.delete("/server", dependencies=owner)
    def server_forget() -> dict:
        nodes_mod.forget(catalogs.home)
        return {"server": None}

    @protected.get("/nodes")
    def nodes_list() -> dict:
        built = install.manifest(agent_dist or install.default_dist())
        return {**relay(lambda c: c.get("nodes")), "studio_build": built and built.get("build")}

    @protected.post("/nodes/{node_id}/{action}", dependencies=owner)
    def node_action(node_id: str, action: str) -> dict:
        if action not in ("pause", "resume"):
            raise HTTPException(404, "action must be pause or resume")
        return relay(lambda c: c.post(f"nodes/{node_id}/{action}"))

    @protected.delete("/nodes/{node_id}", dependencies=owner)
    def node_unpair(node_id: str) -> dict:
        return relay(lambda c: c.delete(f"nodes/{node_id}"))

    @protected.post("/nodes/pair-code", dependencies=owner)
    def node_pair_code(request: Request) -> dict:
        saved = nodes_mod.load(catalogs.home)
        if saved is None:
            raise HTTPException(409, "no Recce server saved: add one on the Nodes page")
        try:
            code = nodes_mod.pair_code(saved["server"])
        except nodes_mod.NoServerError as exc:
            raise HTTPException(409, str(exc)) from exc
        # The one line to run on the new node, per address this Studio answers on there.
        used_port = port or request.url.port or 80
        pin = install.curl_pin(tls)
        studios = [f"{scheme}://{h}:{used_port}" for h in phone_hosts_now()]
        built = install.manifest(agent_dist or install.default_dist())
        lines = [
            {"studio": s, "line": install.install_line(s, pin, saved["server"], code["code"])}
            for s in studios
        ]
        # The server hands out the same build to a node that reaches only its port.
        if built and install.server_build(saved["server"]) == built.get("build"):
            via = install.install_line(saved["server"], "", saved["server"], code["code"])
            lines.append({"studio": saved["server"], "line": via, "via": "server"})
        return {
            **code,
            "server": saved["server"],
            "build": built and built.get("build"),
            "install": lines if built else [],
        }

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
        rt = runtime(project_of(project_id))
        return advice_mod.advise(rt.snapshot(), rt.gaps(), kind)

    @protected.get("/projects/{project_id}/datasheet")
    def datasheet(project_id: str) -> dict:
        rt = runtime(project_of(project_id))
        sheet = rt.full_datasheet() or rt.preview_datasheet()
        if not sheet:
            raise HTTPException(404, "no datasheet yet")
        return sheet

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

    def start_job(project: Project, rt: ProjectRuntime, job_id: str, server: str, token: str, **kw):
        control = running[job_id] = jobs_mod.JobControl(project, rt, job_id, server, token)
        threading.Thread(
            target=_job_thread, args=(control,), kwargs=kw, name=f"fullpass-{job_id}", daemon=True
        ).start()

    def _job_thread(
        control: jobs_mod.JobControl,
        products: list[str] | None = None,
        resume: str | None = None,
        params: dict | None = None,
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
                {"job_id": job_id, "state": state, "progress": progress, "stages": stages},
            )

        client = None
        try:
            client = client_factory(control.server, control.token)

            def told(state, progress, new_stages=None):
                control.check()
                publish(state, progress, new_stages=new_stages)

            if resume:
                result = follow_job(
                    project, client, resume, told, poll_interval_s, check=control.check
                )
            else:
                told("running", 0.0)
                rt.drain()
                result = run_full_pass(
                    project,
                    client,
                    rt.snapshot(),
                    told,
                    poll_interval_s,
                    products=products,
                    on_started=lambda sj: control.posted(client, sj, notices),
                    check=control.check,
                    params=params,
                )
            if used := project.job_workflow(job_id).get("develop"):
                renditions.record_provenance(project, result["reconstruction"], used)
            publish("done", 1.0, result)
            project.log(f"full pass {job_id} done: {result['reconstruction']}")
            made = [k for k in ("mesh_textured", "mesh_dense", "splat") if result.get(k)]
            notices.add(
                "job_done",
                "success",
                f"Full pass of {project.name} is done",
                "Products: " + (", ".join(made) or "mesh"),
                f"/projects/{project.id}",
            )
        except (ServerError, JobCancelledError, httpx.HTTPError, OSError, KeyError,
                ValueError) as exc:  # fmt: skip
            if control.swallows(exc):
                return
            log.warning("full pass %s failed: %r", job_id, exc)
            publish("failed", 0.0, error=str(exc) or exc.__class__.__name__)
            notices.add("job_failed", "error", f"Full pass of {project.name} failed",
                        (str(exc) or exc.__class__.__name__)[:300],
                        f"/projects/{project.id}/jobs")  # fmt: skip
        except Exception as exc:
            # Anything else, such as a locked catalog, would end the thread with the job still
            # "running" for ever; the job fails with the reason and the traceback is logged.
            if control.swallows(exc):
                return
            log.exception("full pass %s failed unexpectedly", job_id)
            publish("failed", 0.0, error=f"{exc.__class__.__name__}: {exc}")
        finally:
            running.pop(job_id, None)
            if client is not None:
                client.close()

    @protected.post("/projects/{project_id}/full-pass", dependencies=owner)
    def full_pass(project_id: str, body: FullPassBody, request: Request) -> dict:
        may_name_a_server(request, body.server, body.server_token)
        with switch_lock:
            return start_full_pass(project_id, body)

    def start_full_pass(project_id: str, body: FullPassBody) -> dict:
        project = project_of(project_id)
        if not body.server and not body.server_token:
            saved = nodes_mod.load(catalogs.home)
            if saved is None:
                raise HTTPException(409, "no Recce server saved: add one on the Nodes page")
            link = {"server": saved["server"], "server_token": saved["token"]}
            body = body.model_copy(update=link)
        if not body.server.startswith(("http://", "https://")):
            raise HTTPException(422, "server must be an http(s) URL")
        if project.photo_count() == 0:
            raise HTTPException(409, "the project has no photographs")
        if project.running_job():
            raise HTTPException(409, "a job is already running for this project")
        ref = dict(project.workflow)
        products, params = _from_workflow(workflows, ref)
        rt = runtime(project)
        rt.server = (body.server, body.server_token)
        used = renditions.used_recipes(project)
        job_id = project.create_job(
            "full_pass", body.server, ref | ({"develop": used} if used else {})
        )
        start_job(
            project,
            rt,
            job_id,
            body.server,
            body.server_token,
            products=products if body.products is None else body.products,
            params=params,
        )
        return {"job_id": job_id}

    @protected.get("/projects/{project_id}/jobs")
    def jobs(project_id: str) -> list[dict]:
        return project_of(project_id).jobs()

    @protected.get("/projects/{project_id}/jobs/{job_id}")
    def job(project_id: str, job_id: str) -> dict:
        project = project_of(project_id)
        try:
            return project.job(job_id)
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
        if state in ("queued", "running"):
            try:
                state = jobs_mod.cancel(project, runtime(project), job, running.get(job_id),
                                        nodes_mod.load(catalogs.home), client_factory)  # fmt: skip
            except ServerError as exc:
                raise HTTPException(502, str(exc)) from exc
        return {"job_id": job_id, "state": state}

    def server_links(project: Project) -> list[tuple[str, str]]:
        """The servers there is a token for: the last full pass's, then the saved one, which is
        all a restarted Studio has."""
        saved = nodes_mod.load(catalogs.home)
        links = [runtime(project).server, saved and (saved["server"], saved["token"])]
        return [link for link in links if link]

    def link_for(links: list[tuple[str, str]], server: str | None) -> tuple[str, str] | None:
        """The link to the server a share records; a share from before that goes to the first."""
        wanted = (server or "").rstrip("/")
        return next((x for x in links if not wanted or x[0].rstrip("/") == wanted), None)

    @protected.get("/projects/{project_id}/shares")
    def list_shares(project_id: str) -> list[dict]:
        project = project_of(project_id)
        shares = project.shares()
        # Views are the gateway's, read through the server. Unknown (null) when there is no token
        # for the server a share lives on, or the server is too old to list.
        links = server_links(project)
        used = {x["share_id"]: link_for(links, x["server"]) for x in shares}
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
        return shares

    @protected.delete("/projects/{project_id}/shares/{share_id}", dependencies=owner)
    def revoke_share(project_id: str, share_id: str) -> dict:
        project = project_of(project_id)
        share = next((x for x in project.shares() if x["share_id"] == share_id), None)
        if share is None:
            raise HTTPException(404, f"no share {share_id}")
        if share["revoked_at"]:
            return {"ok": True, "revoked_at": share["revoked_at"]}
        links = server_links(project)
        server = link_for(links, share["server"])
        if server is None and not links:
            raise HTTPException(
                409, "no Recce server known: save it on the Nodes page, or run a full pass first"
            )
        if server is None:
            raise HTTPException(
                409,
                f"the share lives on {share['server']}; save that server on the Nodes page, or"
                " run a full pass there, to remove it",
            )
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
    def create_share(project_id: str, body: ShareBody, request: Request) -> dict:
        may_name_a_server(request, body.server, body.server_token)
        project = project_of(project_id)
        rt = runtime(project)
        _check_share_options(body)
        saved = next(iter(server_links(project)), None)
        server = (body.server, body.server_token) if body.server and body.server_token else saved
        if server is None:
            raise HTTPException(409, "no Recce server known: run a full pass or send server")
        rec = project.latest_reconstruction("full", status="done")
        mesh = share_mod.share_mesh_path(rec / "products") if rec else None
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
        try:
            developed = renditions.developed_path(
                project, run_id, photo_id, long_side=WORKING_LONG_SIDE
            )
        except Exception as exc:  # LibRaw's errors have no common base with OSError
            raise HTTPException(404, "the photograph cannot be read") from exc
        name = Path(photo_id).stem
        if developed is not None:
            name += "-" + developed.parent.parent.name.split("-")[0]
        out = project.path / "recce" / "thumbs" / run_id / f"{name}.jpg"
        if not out.is_file():
            source = developed or renditions.original_path(project, run_id, photo_id)
            limits.check_pixels(source, what="the photograph")
            with Image.open(source) as im:
                im = im.convert("RGB")
                im.thumbnail((THUMB_PX, THUMB_PX))
                buf = io.BytesIO()
                im.save(buf, "JPEG", quality=80)
            out.parent.mkdir(parents=True, exist_ok=True)
            atomic_write(out, buf.getvalue())
        # The address stays when the recipe changes, so a developed one is asked for again.
        headers = {"Cache-Control": "no-cache"} if developed else None
        return FileResponse(out, media_type="image/jpeg", headers=headers)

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

    def close_idle_runtimes() -> None:
        with runtimes_lock:
            idle = [key for key, rt in runtimes.items() if not left_open(rt)]
            closing = [runtimes.pop(key) for key in idle]
        for rt in closing:
            threading.Thread(target=close, args=(rt,), name="close-project", daemon=True).start()

    def open_catalog(catalog_id: str) -> None:
        with switch_lock:
            target = catalogs.get(catalog_id)
            if target.id == catalogs.open_id:
                return
            if not target.path.is_dir():
                raise CatalogError(f"{target.path} is not there: is its disk connected?")
            if store.root in archiving:
                raise CatalogError("an import is running: open another catalog when it ends")
            projects = store.list()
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
            try:
                resume_jobs()
            except Exception:  # a broken project must not undo the switch
                log.exception("resuming unfinished jobs failed")
            studio_bus.publish("studio", "catalog_opened", open_catalog_id())

    def remove_catalog(catalog_id: str, delete_files: bool, confirm: str) -> None:
        with switch_lock:
            folder = catalogs.get(catalog_id).path
            with runtimes_lock:
                inside = {k: rt for k, rt in runtimes.items() if rt.project.path.parent == folder}
            if delete_files and any(rt.import_lock.locked() for rt in inside.values()):
                raise CatalogError("an import is still running in this catalog")
            if catalog_id != catalogs.open_id:  # remove() refuses the open one itself
                check_idle(folder, delete_files)
            catalogs.remove(catalog_id, delete_files, confirm)
            if not delete_files:
                return
            with runtimes_lock:
                for key, rt in inside.items():
                    runtimes.pop(key, None)
                    rt.shutdown()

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
        if any(same_folder(root, folder) for root in archiving):
            raise CatalogError("an import is still running in this catalog")
        with uploads_lock:
            if any(same_folder(u["path"].parent, folder) for u in uploads.values()):
                raise CatalogError("an upload into this catalog is not finished")

    catalogs_api.add_routes(protected, catalogs, open_catalog, remove_catalog, require_owner)
    develop_api.add_routes(protected, project_of, workflows, presets, owner)

    api.include_router(protected)
    app.include_router(api)
    install.add_routes(app, agent_dist or install.default_dist(), tls)
    if ui_dir is not None:
        mount_ui(app, ui_dir)

    # Render nodes going offline or coming back become notices while a server is saved.
    def node_list() -> list[dict]:
        saved = nodes_mod.load(catalogs.home)
        if saved is None:
            raise nodes_mod.NoServerError("no server")
        client = client_factory(saved["server"], saved["token"])
        try:
            return client.get("nodes").json()["nodes"]
        finally:
            client.close()

    app.state.notices = notices
    app.state.node_watch_stop = threading.Event()
    threading.Thread(
        target=watch_nodes, args=(notices, node_list, app.state.node_watch_stop),
        name="node-watch", daemon=True,
    ).start()  # fmt: skip

    # A Studio that restarts mid-pass follows its unfinished jobs again through the saved server;
    # one it cannot follow fails with the reason instead of showing "running" for ever.
    def resume_jobs() -> None:
        saved = nodes_mod.load(catalogs.home)
        for project in store.list():
            for job in project.unfinished_jobs():
                if job["kind"] != "full_pass" or job["job_id"] in running:
                    continue
                if not job.get("server_job") or saved is None or saved["server"] != job["server"]:
                    project.update_job(
                        job["job_id"], "failed", 0.0,
                        error="The Studio restarted and cannot follow this job ("
                        + ("its server job was not recorded" if not job.get("server_job")
                           else "no Recce server is saved" if saved is None
                           else "its server is no longer the saved one")
                        + "); start the full pass again: finished stages are reused.",
                    )  # fmt: skip
                    continue
                start_job(
                    project,
                    runtime(project),
                    job["job_id"],
                    saved["server"],
                    saved["token"],
                    resume=job["server_job"],
                )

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
