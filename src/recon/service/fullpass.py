"""The full pass: send a project's depth and poses to a Recce server and bring the mesh home.

Contract 3 as amended: originals never travel. The job's inputs are hashes of what the server
needs to fuse a mesh: a JSON of intrinsics, a JSON of poses (already in the engine's convention),
the depth and confidence PNGs, working copies of the photographs (reduced to the pass's working
size and re-encoded; a second set from the look recipe where a group has one, for texture and
splat) and the preview snapshot, which also says under `working` what the copies are. The Studio
uploads only blobs the server lacks (HEAD, then PUT), posts one job, polls it, and stores the
outputs under a new reconstruction folder.

An extra product no render node can make now is left out of the job, not waited for
(recon.service.products). The dense point cloud is described in the datasheet here, as the Studio
stores it: the server hands the datasheet stage no cloud.

A pass delivers what succeeded (ADR-0022): a product that fails on a node comes home named, with
its error, and the datasheet says of each product what became of it. A server that says it takes
`extras` is told which stages no pass waits for; an older one fails a job by any other stage. A
product added to a pass that fails leaves that pass as it is.

A job is followed while the server says it is queued or running, however long that takes. A server
that does not answer is asked again; after `SILENT_S` the job says it is not followed, and it is
followed again when the server answers.

Several photographs are prepared and uploaded at once (recon.side_by_side); what the job is told of
them is in the order of the photographs, which the server's cache keys depend on.

Nothing is sent until every stored file has been checked against its hash (RFC-0022 section 3).
The job declares its inputs item by item and the photographs it had to leave out, and the
project keeps the job's inventory. Upload takes the first fifth of the progress bar; the
server's own progress takes the rest.
"""

import contextlib
import filecmp
import hashlib
import io
import json
import logging
import re
import sqlite3
import threading
import time
from collections import Counter
from collections.abc import Callable
from pathlib import Path

import httpx
import pi_heif
from PIL import Image, ImageOps

from recon import decode, develop, gps, limits, pass_outcome, pointcloud, side_by_side
from recon.project import Project, inventory, library
from recon.project.layout import LocationError
from recon.server.late import LAPSE_ERROR
from recon.service import (
    bar_sizes,
    check_points,
    importing,
    pass_cameras,
    pass_record,
    phone_copies,
    renditions,
    view_copies,
)
from recon.service import products as extras_mod
from recon.service.preview_api import wire_pose
from recon.service.servers_api import SHORT
from recon.service.share import mesh_extension
from recon.stages import camera_meta
from recon.tlspin import server_client

log = logging.getLogger("recon.service")

# Developing goes through the decode pool; one of its workers stays for what a person looks at.
_developing = threading.BoundedSemaphore(decode.WORKERS - 1)

# The phone's photographs are HEIC; without the opener every working copy fails quietly and the
# full pass has nothing to texture with.
pi_heif.register_heif_opener()

UPLOAD_SHARE = 0.2
WORKING_LONG_SIDE = 1600  # the preview's working size (recon.preview.session)
# Without depth the photographs are the only measure of the shape.
PHOTO_LONG_SIDE = 3200
LONG_SIDE_RANGE = (640, 8192)
JPEG_QUALITY = 90
RECIPE = "e2e-1"
# Medium-confidence depth too: on the owner's desk it filled the holes high confidence leaves
# (231,877 against 174,486 triangles within 2.2 m), with flying pixels and depth beyond 3 m dropped
# (overnight plan, phase 1).
FUSION_PARAMS = {"min_confidence": 1}
NO_POSITIONS = (
    "The photographs' files hold GPS positions, and this server cannot use them, so they gave no"
    " size: update the server and its render nodes."
)
NO_PRECISE = (
    "The photographs carry a drone's precise GPS, and this server cannot use it in the camera"
    " solve: update the server and its render nodes."
)
# The largest share of a project's photographs a pass leaves out and still runs; one photograph
# is always allowed, or a single bad file would stop every small set.
OMITTED_SHARE = 0.02
# The most files named for a GPS position that was left out.
_NAMED_FILES = 5
# The most files a failure's message names.
_NAMED = 10
_MOST_SAID = 500
_MOST_WARNINGS = 20
# How long a server may give no answer before the job says it is not followed, and how often it is
# asked from then on.
SILENT_S = 10 * 60
SILENT_POLL_S = 30
NOT_FOLLOWED = "not followed: the server does not answer"
# What is said of each product a pass goes without.
_WITHOUT = {
    "fused": "No fused mesh",
    "textured": "No textured mesh",
    "dense": "No dense mesh or point cloud",
    "splat": "No splat",
}
# An output's name and the datasheet's kinds of product it may be.
# The result's keys of what can be opened.
_SHOWN = ("mesh", "mesh_textured", "mesh_dense", "splat")
_PRODUCT_KINDS = {
    "mesh": ("mesh", "mesh_ply"),
    "mesh_dense_glb": ("mesh_dense",),
    "mesh_textured": ("mesh_textured",),
    "splat_ply": ("splat",),
    "points_ply": (),
    "sfm_cameras": (),  # no product of the datasheet's: its hash is what it is checked against
}

ClientFactory = Callable[[str, str], httpx.Client]


class ServerError(Exception):
    """The Recce server refused a request or reported a failed job."""


class LapsedError(ServerError):
    """The job failed only because a node stopped answering: the server takes its result late."""

    hours: object = None  # for how long, as the server says


class SilentError(ServerError):
    """The server did not answer: nothing is known of what it did."""


class JobCancelledError(Exception):
    """The job was cancelled: here the thread stops, and nothing has failed."""


def default_client_factory(server: str, token: str, pin: str = "") -> httpx.Client:
    return server_client(
        server,
        pin,
        base_url=server.rstrip("/") + "/server/v1/",
        headers={"Authorization": f"Bearer {token}"},
        timeout=httpx.Timeout(60.0, connect=10.0),
    )


def fetch_blob(client: httpx.Client, sha: str, path: Path) -> None:
    """A blob written to `path` as it arrives: a point cloud is larger than memory should hold."""
    for delay in (*RETRY_DELAYS, None):
        try:
            digest = hashlib.sha256()
            with client.stream("GET", f"blobs/{sha}") as resp:
                if resp.status_code != 200:
                    raise ServerError(f"GET blob {sha[:12]}: HTTP {resp.status_code}")
                with path.open("wb") as out:
                    for piece in resp.iter_bytes(1 << 20):
                        digest.update(piece)
                        out.write(piece)
        except httpx.TransportError as exc:
            if delay is None:
                raise SilentError(f"GET blob {sha[:12]}: {exc}") from exc
            log.warning("GET blob %s: %s; again in %s s", sha[:12], exc, delay)
            time.sleep(delay)
            continue
        if digest.hexdigest() != sha:
            raise ServerError(f"blob {sha[:12]} arrived with a different hash")
        return


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _json_bytes(obj: object) -> bytes:
    return json.dumps(obj, separators=(",", ":"), sort_keys=True).encode()


# A dropped connection is retried, not fatal: one reset failed a Studio job while its server job
# ran on (2026-12-24). About two minutes in all before the call gives up.
RETRY_DELAYS = (1, 2, 4, 8, 15, 30, 30, 30)


def _retried(call: Callable[[], httpx.Response], what: str, safe: bool = True) -> httpx.Response:
    """`call` again after a network error; an unsafe call (a POST) only when it never connected."""
    for delay in (*RETRY_DELAYS, None):
        try:
            return call()
        except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
            error: Exception = exc
        except httpx.TransportError as exc:
            if not safe:
                raise SilentError(f"{what}: {exc}") from exc
            error = exc
        if delay is None:
            raise SilentError(f"{what}: {error}") from error
        log.warning("%s: %s; again in %s s", what, error, delay)
        time.sleep(delay)
    raise AssertionError("unreachable")


def put_blob(client: httpx.Client, data: bytes) -> str:
    """Upload bytes unless the server already has them; returns the hash."""
    sha = sha256_bytes(data)
    head = _retried(lambda: client.head(f"blobs/{sha}"), f"HEAD blob {sha[:12]}")
    if head.status_code == 200:
        held = head.headers.get("content-length")
        if held is None or held == str(len(data)):
            return sha
        log.warning("blob %s is %s bytes on the server, not %d", sha[:12], held, len(data))
    elif head.status_code != 404:
        raise ServerError(f"HEAD blob {sha[:12]}: HTTP {head.status_code}")
    put = _retried(lambda: client.put(f"blobs/{sha}", content=data), f"PUT blob {sha[:12]}")
    if put.status_code not in (200, 201):
        # A limit of the server (a member's storage, a full disk) is said in its own words.
        try:
            why = _said(put.json().get("detail"))
        except (ValueError, AttributeError):
            why = ""
        said = f": {why}" if why else ""
        raise ServerError(f"PUT blob {sha[:12]}: HTTP {put.status_code}{said}")
    return sha


def get_blob(client: httpx.Client, sha: str) -> bytes:
    resp = _retried(lambda: client.get(f"blobs/{sha}"), f"GET blob {sha[:12]}")
    if resp.status_code != 200:
        raise ServerError(f"GET blob {sha[:12]}: HTTP {resp.status_code}")
    if sha256_bytes(resp.content) != sha:
        raise ServerError(f"blob {sha[:12]} arrived with a different hash")
    return resp.content


def cancel_server_job(client: httpx.Client, server_job: str, retry: bool = False) -> str:
    """Ask the server to cancel; returns the state the server's job is in afterwards."""

    def call() -> httpx.Response:
        return client.post(f"jobs/{server_job}/cancel")

    try:
        resp = _retried(call, f"cancel job {server_job}") if retry else call()
    except httpx.HTTPError as exc:
        raise ServerError(f"the Recce server did not answer: {exc}") from exc
    try:
        answer = resp.json()
    except ValueError:
        answer = {}
    # The server's own "no such job" means nothing is left to stop. Any other 404 is a server
    # without the route, and the job still runs.
    if resp.status_code == 404 and answer.get("detail") == "no such job":
        return "cancelled"
    if resp.status_code != 200:
        raise ServerError(f"the Recce server did not cancel the job: HTTP {resp.status_code}")
    return answer.get("state", "cancelled")


class UnpreparableError(Exception):
    """No working copy of a photograph can be made; the message says why."""


def _copy(path: Path, long_side: int, camera: dict | None) -> bytes:
    try:
        limits.check_pixels(path, what="the photograph")
        with Image.open(path) as im:
            if camera is not None:
                im = ImageOps.exif_transpose(im)
            im = im.convert("RGB")
            scale = min(1.0, long_side / max(im.size))
            if scale < 1.0:
                im = im.resize((round(im.width * scale), round(im.height * scale)), Image.LANCZOS)
            buf = io.BytesIO()
            said = {} if camera is None else {"exif": camera_meta.to_exif(camera)}
            im.save(buf, "JPEG", quality=JPEG_QUALITY, **said)
            return buf.getvalue()
    except (OSError, limits.LimitError, Image.DecompressionBombError) as exc:
        log.warning("no working copy of %s: %s", path, exc)
        why = str(exc).replace(str(path), path.name)
        raise UnpreparableError(f"it cannot be read: {why}"[:300]) from exc


def working_copy(
    path: Path, long_side: int = WORKING_LONG_SIDE, camera: dict | None = None
) -> bytes | None:
    """The photograph reduced to the working size and re-encoded as JPEG; None if unreadable.

    With `camera` (a photograph without pose or intrinsics of its own) the pixels are turned as
    the camera was held and the copy says which camera it was. Without it they stay as stored:
    a phone's intrinsics and depth are in those pixels."""
    try:
        return _copy(path, long_side, camera)
    except UnpreparableError:
        return None


def _camera_of(original: Path) -> dict | None:
    """What a photograph's own file says of its camera; None for a phone's (see working_copy)."""
    try:
        size = renditions.upright_size(original) if develop.is_raw(original) else None
    except Exception:  # LibRaw's errors have no common base with OSError
        size = None
    return camera_meta.read(original, size)


def _working_image(
    project: Project,
    photo: dict,
    long_side: int,
    look: bool = False,
    stop: threading.Event | None = None,
) -> bytes:
    """The working copy of a photograph: of its matching rendition when it has one, or of its
    group's look. UnpreparableError when there can be none."""
    run, pid, record = photo["run"], photo["id"], photo["record"]
    original = project.stored(run, record["file"])
    if original is None:
        raise UnpreparableError("the original file is missing")
    try:
        develops = look or renditions.recipe_key(project, run, pid) is not None
        with _developing if develops else contextlib.nullcontext():
            if stop is not None and stop.is_set():  # the pass ended while this waited its turn
                raise JobCancelledError("the pass no longer waits for this photograph")
            if look:
                developed = renditions.rendition_path(project, run, pid, "look", long_side)
            else:
                developed = renditions.developed_path(project, run, pid, long_side=long_side)
    except (LocationError, JobCancelledError):  # they end the pass; no photograph is left out
        raise
    except Exception as exc:  # LibRaw's errors have no common base with OSError
        log.exception("no rendition of %s/%s", run, pid)
        why = f"no rendition of it could be made: {exc.__class__.__name__}"
        raise UnpreparableError(why) from exc
    camera = None if renditions.from_phone(photo) else _camera_of(original)
    return _copy(developed or original, long_side, camera)


def _working_size(asked: object, has_depth: bool) -> int:
    if asked is None:
        return WORKING_LONG_SIDE if has_depth else PHOTO_LONG_SIDE
    low, high = LONG_SIDE_RANGE
    if type(asked) is not int or not low <= asked <= high:
        raise ServerError(f"the working size is a long side from {low} to {high} px, not {asked!r}")
    return asked


def full_side(photos: list[dict]) -> int:
    """The long side "Full size" stands for: the largest of the photographs that go in, within
    LONG_SIDE_RANGE. Copies are never upscaled, so the top of the range where no size is known."""
    low, high = LONG_SIDE_RANGE
    sides = [max(p["width"] or 0, p["height"] or 0) for p in photos if library.goes_in(p)]
    return min(max(max(sides, default=0) or high, low), high)


class _Sent:
    """What a job is given, item by item, and what was left out of it."""

    def __init__(self, client: httpx.Client, stop: threading.Event | None = None) -> None:
        self.client = client
        self.stop = stop or threading.Event()
        self.inputs: dict = {"depth": [], "confidence": [], "working_images": []}
        self.items: list[dict] = []
        self.omitted: list[dict] = []
        self.photos: list[dict] = []  # what each photograph was made into, for the datasheet
        self.rows: list[dict] = []  # the job's inventory

    def put(self, photo: dict, listing: str, prefix: str, role: str, data: bytes) -> str:
        if self.stop.is_set():
            raise JobCancelledError("the pass no longer waits for this upload")
        sha = put_blob(self.client, data)
        run, pid = photo["run"], photo["id"]
        key = f"{prefix}/{run}/{pid}"
        self.inputs.setdefault(listing, []).append({"photo_id": pid, "run_id": run, "sha256": sha})
        item = {"key": key, "role": role, "bytes": len(data), "sha256": sha}
        source = photo["sha256"] if role in ("working", "look") else None
        self.items.append(item | ({"source_sha256": source} if source else {}))
        # Sent, and not yet confirmed by the server's own count.
        row = inventory.row(key, role, "unverified", sha, bytes=len(data))
        self.rows.append(row | {"source_sha256": source})
        return sha

    def add(self, other: "_Sent") -> None:
        """What was sent for one photograph, after what is here already."""
        for listing, entries in other.inputs.items():
            self.inputs.setdefault(listing, []).extend(entries)
        self.items += other.items
        self.omitted += other.omitted
        self.photos += other.photos
        self.rows += other.rows

    def leave_out(self, photo: dict, reason: str) -> None:
        name = f"{photo['run']}/{photo['id']}"
        self.omitted.append({"id": name, "reason": reason})
        self.rows.append(inventory.row(name, "image", "omitted", photo["sha256"], reason=reason))


def _upload_photo(
    project: Project, sent: _Sent, photo: dict, long_side: int, look: bool, gone: set
) -> bool:
    """Send one photograph's working copies and maps; False when it is left out whole."""
    run, pid = photo["run"], photo["id"]
    try:
        if (run, pid, "image") in gone:
            raise UnpreparableError("the original file is missing")
        working = _working_image(project, photo, long_side, stop=sent.stop)
    except UnpreparableError as exc:
        sent.leave_out(photo, str(exc))
        return False
    has_depth = False
    for role in ("depth", "confidence"):
        if not (named := photo[f"{role}_file"]):
            continue
        path = None if (run, pid, role) in gone else project.stored(run, named)
        if path is None:
            row = inventory.row(f"{role}/{run}/{pid}", role, "missing")
            sent.rows.append(row | {"reason": f"the {role} map is missing"})
        elif role == "depth" or has_depth:
            sent.put(photo, role, role, role, path.read_bytes())
            has_depth = True
    said = {"run_id": run, "photo_id": pid, "sha256": photo["sha256"]}
    said["working_sha256"] = sent.put(photo, "working_images", "image", "working", working)
    said["recipe"] = renditions.recipe_key(project, run, pid)
    if look:
        try:
            copy = _working_image(project, photo, long_side, look=True, stop=sent.stop)
        except UnpreparableError as exc:  # texture and splat read the working copy instead
            log.warning("no look copy of %s/%s: %s", run, pid, exc)
        else:
            said["look_sha256"] = sent.put(photo, "look_images", "look", "look", copy)
    sent.photos.append(said)
    return True


def _prepare(
    project: Project,
    client: httpx.Client,
    photo: dict,
    long_side: int,
    look: bool,
    gone: set,
    stop: threading.Event,
) -> tuple[bool, _Sent]:
    """`_upload_photo` on a thread of its own, into a `_Sent` of its own."""
    own = _Sent(client, stop)
    with decode.for_import():  # or a pass would hold every worker a person's requests may use
        return _upload_photo(project, own, photo, long_side, look, gone), own


def _remember(project: Project, job_id: str | None, **said: object) -> None:
    """Kept with the job's own record; a call without a job has none."""
    if job_id is not None:
        extras_mod.remember(project, job_id, **said)


def _record_job(project: Project, job_id: str | None, rows: list[dict]) -> None:
    if job_id is None:
        return
    with project.db() as conn:
        inventory.put(conn, "job", job_id, rows)


def _check_originals(project: Project, photos: list[dict], publish, job_id: str | None) -> set:
    """Every stored file against its hash, before anything is sent. A changed one stops the
    pass; returns the (run, photograph, role) of those that are gone."""

    def progress(done: int, total: int) -> None:
        if done % 25 == 0:  # lets a cancel in
            publish("running", 0.0)

    found = inventory.verify_files(project, progress, photos)
    if wrong := found["mismatch"]:
        inventory.record_verification(project, found)
        rows = [
            inventory.row(
                f"{e['role']}/{e['run']}/{e['id']}",
                e["role"],
                "mismatch",
                e["expected"],
                reason=f"the file on disk hashes to {e['got']}",
            )
            for e in wrong
        ]
        _record_job(project, job_id, rows)
        named = ", ".join(f"{e['run']}/{e['id']} ({e['role']})" for e in wrong[:_NAMED])
        more = f" and {len(wrong) - _NAMED} more" if len(wrong) > _NAMED else ""
        raise ServerError(
            f"{len(wrong)} stored files no longer match their hashes, so nothing was sent:"
            f" {named}{more}. Take them from the phone or the card again (recon verify lists all)."
        )
    return {(e["run"], e["id"], e["role"]) for e in found["missing"]}


# What the camera solve reads of a camera of the preview, where it takes the preview's poses.
_POSE_FIELDS = (
    "photo_id", "run_id", "registered", "position", "orientation", "direction", "intrinsics",
)  # fmt: skip


def _no_folder() -> Path | None:
    return None


def _stored_model(folder: Callable[[], Path | None]) -> tuple[str | None, str]:
    """The lens model of the photographs in the preview's database; else None, and why."""
    import pycolmap

    absent = "no model in the stored preview"
    try:
        if (found := folder()) is None or not (database := found / "database.db").is_file():
            return None, absent
        uri = f"{database.resolve().as_uri()}?mode=ro"
        # A short wait: the job that asks is held up by it.
        with contextlib.closing(sqlite3.connect(uri, uri=True, timeout=1.0)) as db:
            models = db.execute(
                "select distinct cameras.model from cameras"
                " join images on images.camera_id = cameras.camera_id"
            ).fetchall()
        if len(models) != 1:
            return None, absent
        return pycolmap.CameraModelId(models[0][0]).name, ""
    except (LocationError, OSError, sqlite3.Error, ValueError, TypeError) as exc:
        log.warning("the stored preview's database could not be read: %s", exc)
        if getattr(exc, "sqlite_errorname", "").startswith(("SQLITE_BUSY", "SQLITE_LOCKED")):
            return None, "the stored preview's database was locked"
        return None, absent


def _preview_evidence(
    snapshot: dict, folder: Callable[[], Path | None] = _no_folder
) -> tuple[dict | None, str]:
    """What the preview found: how many photographs its largest model holds of how many it was
    given, which it placed in any model of more than a handful (`placed_photos`, ADR-0056), the
    lens model and the solved focal length. Else None, and why.

    A `preview.json` stored before it said its lens has the model read from the database in the
    preview's `folder`, and no focal length: only the starting one is stored."""
    cameras = snapshot.get("cameras") or []
    if snapshot.get("rebuilding"):
        return None, "preview rebuilding"
    if not cameras:
        return None, "no preview"
    placed = Counter(c.get("component") for c in cameras if c.get("registered"))
    if not placed:
        return None, "nothing placed in the preview"
    lens = snapshot.get("lens")
    if not lens:
        model, why = _stored_model(folder)
        if not model:
            return None, why
        lens = {"model": model}
    found = {"placed": max(placed.values()), "photos": len(cameras)}
    every = sorted(
        f"{c['run_id']}/{c['photo_id']}"
        for c in cameras
        if c.get("registered") and placed[c.get("component")] > pass_outcome.HANDFUL
    )
    if every:
        found["placed_photos"] = every
    return found | lens, ""


def solve_document(
    snapshot: dict,
    working: dict,
    poses: bool = False,
    folder: Callable[[], Path | None] = _no_folder,
) -> dict:
    """What sfm/colmap reads of the preview, in place of the snapshot: nothing else of it may
    change the solve's cache key (ADR-0021). `poses`: the solve takes the preview's poses.
    Without evidence, `preview` says why (ADR-0026)."""
    said: dict = {"working": working}
    if poses:
        said["cameras"] = [
            {k: c[k] for k in _POSE_FIELDS if k in c}
            for c in snapshot.get("cameras") or []
            if c.get("registered")
        ]
    found, why = _preview_evidence(snapshot, folder)
    if found:
        said["evidence"] = found
    else:
        said["preview"] = {"sent": False, "why": why}
    return said


def _solve_poses(params: dict) -> dict:
    """`job_inputs`' `preview_poses`, where the job takes the preview's poses."""
    return {"preview_poses": True} if params.get("poses") == "preview" else {}


def job_inputs(
    project: Project,
    client: httpx.Client,
    snapshot: dict,
    publish,
    job_id: str | None = None,
    preview_poses: bool = False,
) -> dict:
    """Upload what the job needs; returns the `inputs` of the job."""
    stored = project.photos()
    if not stored:
        raise ServerError("the project has no photographs")
    photos = [p for p in stored if library.goes_in(p)]
    if not photos:
        raise ServerError("every photograph of the project is rejected")
    gone = _check_originals(project, photos, publish, job_id)
    asked = snapshot.get("working") or {}
    has_depth = any(p["depth_file"] for p in photos)
    long_side = _working_size(asked.get("long_side"), has_depth)
    looks = {run for run in {p["run"] for p in photos} if renditions.group(project, run)[2]}
    runs: dict[str, dict] = {}
    intrinsics, poses = [], []
    sent = _Sent(client)
    stop = threading.Event()

    def prepare(p: dict) -> tuple[bool, _Sent]:
        return _prepare(project, client, p, long_side, p["run"] in looks, gone, stop)

    def take(p: dict, made: tuple[bool, _Sent]) -> None:
        kept, own = made
        sent.add(own)
        publish("running", UPLOAD_SHARE * len(sent.photos + sent.omitted) / len(photos))
        run = runs.setdefault(p["run"], project.run(p["run"]))
        rec = p["record"]
        # An imported photograph has no intrinsics or pose of its own.
        if not kept or "intrinsics" not in rec:
            return
        key = {"photo_id": p["id"], "run_id": p["run"]}
        # The photograph's hash is an identity here; the photograph itself never leaves.
        intrinsics.append(
            {
                **key,
                "sha256": p["sha256"],
                "width": p["width"],
                "height": p["height"],
                **{k: rec["intrinsics"][k] for k in ("fx", "fy", "cx", "cy")},
            }
        )
        if rec.get("pose"):
            poses.append(
                {
                    **key,
                    **wire_pose(rec["pose"], run["pose_convention"]),
                    "source": rec["pose"].get("source"),
                    "tracking_state": rec.get("tracking_state"),
                }
            )

    # Every photograph travels as a working copy; depth only where the camera had it. A capture
    # without depth (an action camera, a DSLR) is built from the photographs alone.
    side_by_side.in_order(photos, prepare, take, side_by_side.how_many(), stop)
    for p in stored:
        if not library.goes_in(p):
            rejected = p["flag"] == library.REJECTED
            sent.leave_out(p, library.REJECTED_REASON if rejected else library.STRAY_REASON)
    _record_job(project, job_id, sent.rows)
    inputs: dict = {
        "intrinsics": put_blob(client, _json_bytes(intrinsics)),
        "poses": put_blob(client, _json_bytes(poses)),
        **sent.inputs,
    }
    working = {
        **asked,
        "long_side": long_side,
        "jpeg_quality": JPEG_QUALITY,
        "depth": has_depth,
        "look_images": len(inputs.get("look_images", [])),
    }
    went = pass_record.photos(sent.photos, sent.omitted, stored)
    _remember(project, job_id, photos=went, working=working)
    # The datasheet stage reads the snapshot: what the model is made from travels in it.
    made_from = {"photos": sent.photos, "omitted": sent.omitted, "posed": len(poses)}
    said = {**snapshot, "working": working, "inputs": made_from}
    inputs["preview"] = put_blob(client, _json_bytes(said))
    solve = solve_document(
        snapshot,
        working,
        poses=preview_poses and has_depth,
        folder=lambda: project.latest_reconstruction("preview"),
    )
    if held := solve.get("preview"):
        log.info("the camera solve is given no evidence of the preview: %s", held["why"])
    inputs["solve"] = put_blob(client, _json_bytes(solve))
    return inputs | {"items": sent.items, "omitted": sent.omitted}


def gps_positions(project: Project) -> tuple[dict, dict] | None:
    """The `positions` document of a capture of photographs alone, and the origin its metres are
    from, which stays here. None where the photographs have depth or poses (the phone's tracking
    places those) or no position with an altitude. A photograph imported before positions were
    kept is read from its own file."""
    photos = [p for p in project.photos() if library.goes_in(p)]
    if any(p["depth_file"] or p["record"].get("pose") for p in photos):
        return None
    fixes = {}
    for p in photos:
        fix = p["record"].get("gps")
        # A record from before positions were kept, or before their stated accuracy was.
        if fix is None or "accuracy" not in fix:
            if original := project.stored(p["run"], p["record"]["file"]):
                if fix is None:
                    fix = importing.gps_entry(original).get("gps")
                else:
                    fix = fix | {"accuracy": importing.stated_accuracy(original)}
        if fix:
            fixes[p["run"], p["id"]] = fix
    if not (found := gps.offsets(fixes)):
        return None
    said, origin = found
    listed = [{"run_id": run, "photo_id": pid, **at} for (run, pid), at in said.items()]
    return {"photos": listed}, origin


def _send_positions(
    project: Project | None, client: httpx.Client, inputs: dict, job_id: str | None
) -> None:
    if project is None or inputs["depth"] or not (found := gps_positions(project)):
        return
    document, origin = found
    if takes(client, "positions"):
        inputs["positions"] = put_blob(client, _json_bytes(document))
        said = {"origin": origin}
        precise = any("std_m" in p for p in document["photos"])
        if precise and not takes(client, "precise_positions"):
            said["precise_unsupported"] = True
    else:
        said = {"unsupported": True}
    if job_id is not None:
        extras_mod.remember(project, job_id, gps=said)


def _check_omitted(inputs: dict, told: Callable[[str], None] | None) -> None:
    # What was rejected or marked a stray was not meant to go in: no failure of the pass.
    listed = inputs.get("omitted") or []
    if not (omitted := [o for o in listed if o["reason"] not in library.CHOSEN_REASONS]):
        return
    total = len(inputs["working_images"]) + len(omitted)
    said = f"{len(omitted)} of {total} photographs could not be prepared and are left out"
    if len(omitted) > max(1, OMITTED_SHARE * total):
        first = "; ".join(f"{o['id']}: {o['reason']}" for o in omitted[:_NAMED])
        raise ServerError(f"{said}: more than {OMITTED_SHARE:.0%}, so the pass stops. {first}")
    log.warning("%s", said)
    if told is not None:
        told(said)


def job_products(wanted: list[str] | None, has_depth: bool) -> list[str]:
    """The products a job is posted with. None at all is the cameras alone, which a capture with
    depth cannot ask for."""
    if has_depth:
        return list(wanted or ["mesh_textured"])
    if wanted is not None and not wanted:
        return []
    wanted = list(wanted or ["mesh_textured"])
    # No depth, no fused surface: the dense mesh stands in for the textured one.
    return [p for p in wanted if p not in ("mesh_textured", "mesh")] or ["mesh_dense"]


def pass_size(project: Project, long_side: object = None) -> tuple[int, int, int]:
    """What the memory estimates take of a pass over this project (recon.service.products)."""
    photos = [p for p in project.photos() if library.goes_in(p)]
    side = _working_size(long_side, any(p["depth_file"] for p in photos))
    return extras_mod.set_size(photos, side)


def takes(client: httpx.Client, feature: str) -> bool:
    """Whether the server's health lists `feature`; no when it does not answer."""
    try:
        resp = client.get("health")
        said = resp.json() if resp.status_code == 200 else {}
    except (httpx.HTTPError, ValueError):
        return False
    return feature in (said.get("features") or [])


def _owns(client: httpx.Client) -> bool:
    """Whether the server says this Studio's token is its owner's; no when it does not say."""
    try:
        said = client.get("members/me", timeout=SHORT)
        return said.status_code == 200 and said.json().get("role") == "owner"
    except (httpx.HTTPError, ValueError, AttributeError):
        return False


def _label(project: Project | None, client: httpx.Client) -> dict:
    """So that the server can say to this member which project a job was for. The name goes only
    to a server this Studio owns (ADR-0012); to any other it is empty, which every server that
    takes a label accepts."""
    if project is None:
        return {}
    return {"project": {"id": project.id, "name": project.name if _owns(client) else ""}}


def _reuse(client: httpx.Client, from_scratch: bool, keep_cameras: bool) -> dict:
    """What the job says of earlier results."""
    said = {"from_scratch": True} if from_scratch else {}
    keeps = keep_cameras and takes(client, "cameras_only")
    return said | ({"keep_cameras": True} if keeps else {})


def run_full_pass(
    project: Project,
    client: httpx.Client,
    snapshot: dict,
    publish: Callable[..., None],
    poll_interval_s: float = 1.0,
    products: list[str] | None = None,
    on_started: Callable[[str], None] | None = None,
    check: Callable[[], None] | None = None,
    params: dict | None = None,
    job_id: str | None = None,
    on_omitted: Callable[[str], None] | None = None,
    leave_out: bool = False,
    on_silent: Callable[[str | None], None] | None = None,
    from_scratch: bool = False,
    keep_cameras: bool = False,
) -> dict:
    """Run the pass to the end; returns the job's result. Raises ServerError on failure.

    `on_started` gets the server's job id once the job exists, to be recorded: a Studio that
    restarts follows it again with `follow_job` instead of losing it. `check` raises to stop the
    following.

    `job_id` is the Studio's, whose inventory is kept; `on_omitted` is told before the job is
    posted that photographs are left out.

    `params` may name a `working_size` (long side in px) and a `camera_model` for COLMAP.

    With `from_scratch` the server takes no result of an earlier job; the caller has seen that it
    can (`takes`).

    With `keep_cameras`, a product added to a pass stands on its stored camera solve, however that
    was matched; a server from before cameras alone is not told.

    With `leave_out`, an extra product no render node offers now is not asked for, and the job
    says so."""
    params = dict(params or {})
    if job_id is not None:
        extras_mod.remember(
            project, job_id, snapshot=snapshot, made_with=extras_mod.made_with(project, params)
        )
    chosen = {
        key: params.pop(name)
        for name, key in (("working_size", "long_side"), ("camera_model", "camera_model"))
        if name in params
    }
    if chosen:
        snapshot = {**snapshot, "working": chosen}
    kept = {} if job_id is None else {"job_id": job_id}
    kept |= _solve_poses(params)
    inputs = job_inputs(project, client, snapshot, publish, **kept)
    _check_omitted(inputs, on_omitted)
    _send_positions(project, client, inputs, job_id)
    wanted = job_products(products, bool(inputs["depth"]))
    if leave_out and (view := nodes_view(client)) is not None:
        size = pass_size(project, chosen.get("long_side"))
        wanted, params, said = extras_mod.leave_out(wanted, params, view, size)
        if said and job_id is not None:
            extras_mod.remember(project, job_id, skipped=said)
            _record_warnings(project, job_id, said)
    if (extra := extras_mod.extras(wanted)) and takes(client, "extras"):
        params = {**params, "extras": extra}
    params |= _reuse(client, from_scratch, keep_cameras)
    body = {
        "kind": "full_pass",
        "inputs": inputs,
        "recipe": RECIPE,
        "params": {**FUSION_PARAMS, **params, "products": wanted},
    } | _label(project, client)
    _remember(project, job_id, job_params=body["params"])
    resp = _retried(lambda: client.post("jobs", json=body), "POST job", safe=False)
    if resp.status_code not in (200, 201, 202):
        try:
            reason = resp.json().get("detail") or resp.text
        except ValueError:
            reason = resp.text
        raise ServerError(f"the server refused the job (HTTP {resp.status_code}): {reason}"[:500])
    answer = resp.json()
    server_job = answer["job_id"]
    for warning in answer.get("warnings") or []:
        log.warning("job %s: %s", server_job, warning)
        project.log(f"the server on the job: {str(warning)[:300]}")
    if on_started is not None:
        on_started(server_job)
    return follow_job(
        project,
        client,
        server_job,
        publish,
        poll_interval_s,
        check,
        job_id,
        on_silent=on_silent,
    )


def nodes_view(client: httpx.Client, timeout: tuple | None = None) -> dict | None:
    """The server's render nodes; None when it cannot say."""
    try:
        resp = client.get("nodes", **({"timeout": timeout} if timeout else {}))
        view = resp.json() if resp.status_code == 200 else None
    except (httpx.HTTPError, ValueError):
        return None
    return view if isinstance(view, dict) and isinstance(view.get("nodes"), list) else None


def _asked(client: httpx.Client, server_job: str) -> dict:
    """The server's job; SilentError when it, or what stands before it, gives no answer."""
    try:
        resp = client.get(f"jobs/{server_job}")
    except httpx.TransportError as exc:
        raise SilentError(f"GET job {server_job}: {exc}") from exc
    if resp.status_code >= 500:
        raise SilentError(f"GET job: HTTP {resp.status_code}")
    if resp.status_code != 200:
        raise ServerError(f"GET job: HTTP {resp.status_code}")
    return resp.json()


class _Silence:
    """How long the server has given no answer, and whether that has been said."""

    def __init__(
        self, after_s: float, clock: Callable[[], float], tell: Callable | None, job: str
    ) -> None:
        self.after_s, self.clock, self.tell, self.job = after_s, clock, tell, job
        self.since: float | None = None
        self.told = False

    def missed(self, why: Exception) -> None:
        if self.since is None:
            self.since = self.clock()
            log.warning("job %s: %s", self.job, why)
        if not self.told and self.clock() - self.since >= self.after_s:
            self.told = True
            log.warning("job %s: %s", self.job, NOT_FOLLOWED)
            if self.tell is not None:
                self.tell(NOT_FOLLOWED)

    def answered(self) -> bool:
        """True when the job had been said not to be followed."""
        told, self.since, self.told = self.told, None, False
        if told and self.tell is not None:
            self.tell(None)
        return told


def _verdict(
    project: Project, client: httpx.Client, server_job: str, job: dict, job_id: str | None
) -> None:
    """What a finished job, done or failed, leaves on the Studio's record of it."""
    _confirm_inputs(project, client, server_job, job_id)
    warnings = job.get("warnings")
    if failed := _failed_products(job):
        stages = {extras_mod.PRODUCT_STEPS[f["step"]][1] for f in failed}
        # The server's own line for the same stage would say it twice.
        warnings = [
            w
            for w in (warnings if isinstance(warnings, list) else [])
            if not str(w).startswith(tuple(f"{s} did not run" for s in stages))
        ]
        warnings += [f"{f['said']}: it failed: {f['error']}" for f in failed]
    _record_warnings(project, job_id, warnings)


# A job's error when lapsed leases alone failed it (recon.server.late): the stage, then the words.
# A stage's own failure has its exception between the two.
_LAPSES = re.compile(rf"[\w-]+/[\w-]+: {LAPSE_ERROR} \d+ times")


def _failure(job: dict) -> ServerError:
    """A failed job's error; one that lapses alone failed says how long it takes a late result."""
    why = job.get("error") or "no reason given"
    kind = LapsedError if _LAPSES.fullmatch(str(why)) else ServerError
    error = kind(said_for_a_person(why) or f"the server's job failed: {why}")
    if isinstance(error, LapsedError):
        error.hours = job.get("late_result_h")
    return error


def follow_job(
    project: Project,
    client: httpx.Client,
    server_job: str,
    publish: Callable[..., None],
    poll_interval_s: float = 1.0,
    check: Callable[[], None] | None = None,
    job_id: str | None = None,
    silent_s: float = SILENT_S,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
    on_silent: Callable[[str | None], None] | None = None,
) -> dict:
    """Poll the server's job to the end and store its outputs; returns the job's result. No time
    limit: the server has its own for every stage. `on_silent` is told `NOT_FOLLOWED` when the
    server has given no answer for `silent_s`, and None when it answers again."""
    last: tuple[str | None, float, list | None] = (None, -1.0, None)
    silence = _Silence(silent_s, clock, on_silent, server_job)
    recorded = False
    while True:
        if check is not None:
            check()
        try:
            job = _asked(client, server_job)
            if silence.answered():
                last = (None, -1.0, None)
            state = job.get("state", "running")
            progress = UPLOAD_SHARE + (1 - UPLOAD_SHARE) * float(job.get("progress") or 0.0)
            stages = _clean_stages(job.get("stages"))
            # Told before the verdict, so the last stage states reach the Studio on done and failed.
            if (state, progress, stages) != last:
                publish("running", progress, stages)
                last = (state, progress, stages)
            if state in ("done", "failed") and not recorded:
                recorded = True
                _verdict(project, client, server_job, job, job_id)
            if state == "failed":
                raise _failure(job)
            if state == "cancelled":
                raise JobCancelledError("Cancelled on the Recce server")
            if state == "done":
                with view_copies.storing(project):
                    return _store_outputs(project, client, job, job_id)
        except SilentError as exc:
            silence.missed(exc)
        sleep(SILENT_POLL_S if silence.told else poll_interval_s)


def _failed_products(job: dict) -> list[dict]:
    """The products of a job that is done all the same: `{step, said, error}`."""
    if job.get("state") != "done":
        return []
    stages = _clean_stages(job.get("stages")) or []
    errors = {
        s.get("stage"): _said(s.get("error")) or "no reason given"
        for s in stages
        if s.get("state") == "failed"
    }
    return [
        {
            "step": step,
            "said": _WITHOUT[step],
            "error": extras_mod.not_run_why(errors[stage], errors.get("sfm/colmap")),
        }
        for step, (_, stage, _, _) in extras_mod.PRODUCT_STEPS.items()
        if stage in errors
    ]


def _said(text: object) -> str:
    """A sentence from another machine: printable, and no longer than a person reads."""
    if not isinstance(text, str):
        return ""
    return "".join(c for c in text if c.isprintable())[:_MOST_SAID]


def _clean_stages(stages: object) -> list[dict] | None:
    if not isinstance(stages, list):
        return None
    out = []
    for stage in (s for s in stages if isinstance(s, dict)):
        rest = {k: v for k, v in stage.items() if k != "warning"}
        said = _said(stage.get("warning"))
        out.append(rest | ({"warning": said} if said else {}))
    return out


def _record_warnings(project: Project, job_id: str | None, warnings: object) -> None:
    """What the finished job says is short of its purpose, in the log and on the job's record."""
    said = [t for t in map(_said, warnings if isinstance(warnings, list) else []) if t]
    if not said:
        return
    said = said[:_MOST_WARNINGS]
    for text in said:
        project.log(f"full pass {job_id}: {text}")
    if job_id is not None:
        # What this Studio left out of the job stays beside what the server says.
        kept = extras_mod.recall(project, job_id)
        mine = [*(kept.get("notes") or []), *(kept.get("skipped") or [])]
        project.set_job_warnings(job_id, list(dict.fromkeys([*mine, *said])))


def _confirm_inputs(
    project: Project, client: httpx.Client, server_job: str, job_id: str | None
) -> None:
    """The server's own inventory of the job into ours; an older server has none, and the items
    stay unverified."""
    if job_id is None:
        return
    try:
        resp = client.get(f"jobs/{server_job}", params={"items": "true"})
        listed = resp.json()["inventory"]["inputs"]["items"]
        held = [(str(i["sha256"]), job_id, str(i["key"])) for i in listed]
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        log.info("job %s: the server gave no inventory", server_job)
        return
    with project.db() as conn:
        conn.executemany(
            "update inventory set status = case when sha256 = ? then 'verified'"
            " else 'mismatch' end where scope = 'job' and scope_id = ? and item_id = ?",
            held,
        )


def _checked_product(
    project: Project,
    client: httpx.Client,
    outputs: dict,
    name: str,
    datasheet: dict,
    job_id: str | None,
) -> bytes:
    """A product as downloaded, which is the one the datasheet names."""
    data = get_blob(client, outputs[name])
    sha = sha256_bytes(data)
    listed = [
        p["sha256"]
        for p in datasheet.get("products") or []
        if isinstance(p, dict) and p.get("kind") in _PRODUCT_KINDS[name] and p.get("sha256")
    ]
    wrong = bool(listed) and sha not in listed
    status = "mismatch" if wrong else "verified"
    _record_job(project, job_id, [inventory.row(name, "product", status, sha, bytes=len(data))])
    if wrong:
        raise ServerError(f"the product {name} is not the one the datasheet lists")
    return data


def _cameras(
    project: Project,
    client: httpx.Client,
    outputs: dict,
    datasheet: dict,
    job_id: str | None,
) -> dict | None:
    """The pass's cameras, checked as a product is; None from a server that sends none."""
    if not outputs.get("sfm_cameras"):
        return None
    data = _checked_product(project, client, outputs, "sfm_cameras", datasheet, job_id)
    try:
        return pass_cameras.parse(data)
    except ValueError as exc:
        raise ServerError(f"the pass's cameras cannot be used: {exc}"[:500]) from exc


def _keep_rough(client: httpx.Client, outputs: dict, datasheet: dict, products: Path) -> None:
    """The solve's rough surface (ADR-0037) beside the products, where it is the one the datasheet
    names. A drawing and advice are made of it, so no pass fails for want of it."""
    if not (sha := outputs.get("rough_ply")):
        return
    named = datasheet.get("rough")
    listed = named.get("sha256") if isinstance(named, dict) else None
    if listed not in (None, sha):
        log.warning("the rough surface is not the one the datasheet names; not kept")
        return
    try:
        (products / "rough.ply").write_bytes(get_blob(client, sha))
    except (ServerError, httpx.HTTPError, OSError):
        log.warning("the rough surface was not kept", exc_info=True)


def _say_strays(project: Project, job_id: str | None, datasheet: dict) -> bool:
    """A limit counting the stray pictures the job left out; True when there were any."""
    if job_id is None:
        return False
    with project.db() as conn:
        rows = inventory.items(conn, ("job",), job_id)
    if not (strays := sum(r.get("reason") == library.STRAY_REASON for r in rows)):
        return False
    many = "photograph was" if strays == 1 else "photographs were"
    said = f"{strays} {many} left out: {library.STRAY_REASON}."
    datasheet["limits"] = [*(datasheet.get("limits") or []), said]
    return True


def _say_left_out_positions(project: Project, datasheet: dict) -> None:
    """A limit naming the files whose GPS the correction of the camera solve left out: only the
    Studio knows what they are called."""
    said = (datasheet.get("sfm") or {}).get("positions") or {}
    if not (left := set(said.get("left_out") or [])):
        return
    names = sorted(
        p["record"].get("source_name") or p["record"]["file"]
        for p in project.photos()
        if f"{p['run']}/{p['id']}" in left
    )
    if not names:
        return
    text = ", ".join(names[:_NAMED_FILES])
    if more := len(names) - _NAMED_FILES:
        text += f" and {more} more" if more > 0 else ""
    said = f"Photographs whose GPS was left out of the correction: {text}."
    datasheet["limits"] = [*(datasheet.get("limits") or []), said]


def _describe(
    project: Project,
    client: httpx.Client,
    outputs: dict,
    folder: Path,
    datasheet: dict,
    job_id: str | None,
    asked: dict,
    result: dict,
    job: dict,
    previous_pass: tuple[str, dict] | None,
) -> None:
    """The point cloud, what the last pass already had, the dense mesh's viewing copy and what
    became of each product, into the pass and its datasheet."""
    base = Path("recce") / "reconstructions" / folder.name / "products"
    failed = _failed_products(job)
    carried: dict[str, str] = {}
    if sha := outputs.get("points_ply"):
        path = folder / "products" / "points.ply"
        fetch_blob(client, sha, path)
        try:
            extras_mod.add_points(folder, datasheet)
        except pointcloud.PointCloudError as exc:  # the mesh is not lost for it
            log.warning("job %s: the point cloud cannot be read: %s", job_id, exc)
            path.unlink()
        else:
            row = inventory.row("points_ply", "product", "verified", sha, bytes=path.stat().st_size)
            _record_job(project, job_id, [row])
            result["points"] = (base / "points.ply").as_posix()
    if previous := asked.get("previous"):
        carried = _carry_previous(project, previous, folder, datasheet, job_id, result)
        asked["carried"] = carried
    # After the carry-over: a mesh carried from a pass that had no copy gets one here.
    with view_copies.ONE:
        extras_mod.add_mesh_view(folder, datasheet)
    if failed:
        datasheet["failed"] = [{"step": f["step"], "error": f["error"]} for f in failed]
        said = [f"{f['said']}: it failed: {f['error'].rstrip('.')}." for f in failed]
        datasheet["limits"] = [*(datasheet.get("limits") or []), *said]
    skipped = asked.get("skipped") or []
    _say_products(datasheet, job, outputs, carried, failed, skipped, previous_pass)
    if failed and not any(k in result for k in _SHOWN):
        said = "No surface was made: none of the products this pass was asked for came of it."
        datasheet["limits"] = [*(datasheet.get("limits") or []), said]
    _say_strays(project, job_id, datasheet)
    if skipped:
        datasheet["limits"] = [*(datasheet.get("limits") or []), *(f"{s}." for s in skipped)]
    _place_on_map(datasheet, asked.get("gps") or {})
    _say_left_out_positions(project, datasheet)


def _carry_previous(
    project: Project,
    previous: str,
    folder: Path,
    datasheet: dict,
    job_id: str | None,
    result: dict,
) -> dict[str, str]:
    """What the pass added to already had, linked beside what this job made of it."""
    base = Path("recce") / "reconstructions" / folder.name / "products"
    was = project.layout.where(f"recce/reconstructions/{previous}")
    if extras_mod.moved(was, folder):
        why = "solved again and differ" if (folder / "cameras.json").is_file() else "not solved"
        if extras_mod.held_steps(extras_mod.document(was / "datasheet.json")):
            said = (
                "Products of the last pass that were not made again are not kept: the cameras"
                f" were {why}"
            )
        else:
            said = f"The cameras of the last pass were {why}"
        datasheet["limits"] = [*(datasheet.get("limits") or []), f"{said}."]
        project.log(f"full pass {job_id}: {said}")
    carried = extras_mod.carry_over(was, folder, datasheet)
    for kind, name in carried.items():
        result[kind] = (base / name).as_posix()
    _carry_stand_in(was, folder, carried, result)
    return carried


def _say_products(
    datasheet: dict,
    job: dict,
    outputs: dict,
    carried: dict,
    failed: list[dict],
    skipped: list[str],
    previous_pass: tuple[str, dict] | None,
) -> None:
    """What became of each product, into the datasheet; nothing for a job that names no stages."""
    if not (stages := _clean_stages(job.get("stages"))):
        return
    found = extras_mod.states(
        stages,
        outputs,
        carried,
        failed,
        extras_mod.skipped_steps(skipped),
        datasheet,
        previous_pass,
    )
    datasheet["product_states"] = found
    for entry in found:
        name = extras_mod.PRODUCT_STEPS[entry["step"]][0]
        if entry["state"] == "carried" and "error" in entry:
            said = f"The {name} shown is an earlier pass's: this pass did not make it."
        elif "previous" in entry:
            said = f"The previous pass has a {name}."
        else:
            continue
        datasheet["limits"] = [*(datasheet.get("limits") or []), said]


def _carry_stand_in(was: Path, folder: Path, carried: dict, result: dict) -> None:
    """A pass without depth keeps its dense mesh as its mesh too: so does one that carries it."""
    old, dense = was / "products" / "mesh.glb", was / "products" / "mesh_dense.glb"
    if "mesh" in result or "mesh_dense" not in carried or not old.is_file():
        return
    if filecmp.cmp(old, dense, shallow=False):
        extras_mod.link_or_copy(old, folder / "products" / "mesh.glb")
        result["mesh"] = result["mesh_dense"].replace("mesh_dense.glb", "mesh.glb")


def _not_added(asked: dict, job: dict) -> str | None:
    """Why the job that was to add to a pass made nothing of what was added; None otherwise."""
    add = asked.get("add") or []
    errors = {f["step"]: f["error"] for f in _failed_products(job)}
    skipped = extras_mod.skipped_steps(asked.get("skipped") or [])
    said = []
    for step in add:
        steps = ("fused", "textured") if step == "fused" else (step,)
        why = next((errors[s] for s in steps if s in errors), None)
        if why is None and step not in skipped:
            return None
        name = extras_mod.PRODUCT_STEPS[step][0]
        said.append(
            f"The {name} was not made: {(why or 'no render node can make it').rstrip('.')}."
        )
    return f"{' '.join(said)} The pass is as it was." if said else None


def _place_on_map(datasheet: dict, said: dict) -> bool:
    """Where the model's zero is, written by the Studio: the node knows only metres."""
    if said.get("unsupported"):
        datasheet["limits"] = [*(datasheet.get("limits") or []), NO_POSITIONS]
        return True
    changed = bool(said.get("precise_unsupported"))
    if changed:
        datasheet["limits"] = [*(datasheet.get("limits") or []), NO_PRECISE]
    sfm = datasheet.get("sfm")
    found = sfm.get("gps") if isinstance(sfm, dict) else None
    offset = found.get("offset_m") if isinstance(found, dict) else None
    if not said.get("origin") or not isinstance(offset, list) or len(offset) != 3:
        return changed
    if not all(type(v) in (int, float) and abs(v) < 1e6 for v in offset):
        return changed
    frame = datasheet.get("frame")
    flights = found.get("flights")
    jump = flights.get("jump_m") if isinstance(flights, dict) else None
    if type(jump) not in (int, float) or not 0 < jump < 1e6:
        jump = None
    datasheet["frame"] = (frame if isinstance(frame, dict) else {}) | {
        "georeference": gps.georeference(said["origin"], offset, jump)
    }
    return True


def said_for_a_person(error: object) -> str | None:
    """A stage's own sentence for the person who took the photographs, without the stage and the
    exception it travels in; None for a failure that is the program's."""
    found = re.fullmatch(r"[\w-]+/[\w-]+: ValueError: (.+)", str(error or ""), re.DOTALL)
    return _said(found[1]) or None if found else None


def _keep(path: Path, data: bytes, mesh: bytes | None, result: dict) -> None:
    """A product under its own name; the dense mesh that stands in for the fused one is one file
    under both names."""
    if data is mesh:
        extras_mod.link_or_copy(path.parent / Path(result["mesh"]).name, path)
    else:
        path.write_bytes(data)


def _shown_pass(project: Project) -> tuple[str, dict] | None:
    """The pass the project shows until another is stored: its name and datasheet."""
    folder, sheet = extras_mod.latest_sheet(project)
    return None if folder is None else (folder.name, sheet)


def _asked_of(project: Project, job_id: str | None, job: dict) -> dict:
    """What the job was started with; ServerError when it was to add to a pass and added
    nothing, so that the pass stays as it is."""
    asked = extras_mod.recall(project, job_id)
    if why := _not_added(asked, job):
        raise ServerError(why[:1000])
    return asked


def _cameras_alone(job: dict) -> bool:
    """Whether the job asked for no product and solved its cameras, which then are what it made."""
    stages = {s.get("stage") for s in _clean_stages(job.get("stages")) or []}
    products = {stage for _, stage, _, _ in extras_mod.PRODUCT_STEPS.values()}
    cameras = (job.get("outputs") or {}).get("sfm_cameras")
    return bool(cameras) and "sfm/colmap" in stages and not stages & products


def _store_outputs(
    project: Project, client: httpx.Client, job: dict, job_id: str | None = None
) -> dict:
    outputs = job.get("outputs") or {}
    asked = _asked_of(project, job_id, job)
    # Without depth there is no fused mesh: the dense one is the project's mesh.
    mesh_name = "mesh" if outputs.get("mesh") else "mesh_dense_glb"
    # A pass asked for a splat alone has no mesh of either kind, and one whose products all failed
    # has its cameras and its datasheet alone.
    made = outputs.get(mesh_name) or outputs.get("splat_ply")
    if "datasheet" not in outputs or not (made or _failed_products(job) or _cameras_alone(job)):
        raise ServerError("the job finished without a model and a datasheet")
    datasheet_bytes = get_blob(client, outputs["datasheet"])
    try:
        datasheet = json.loads(datasheet_bytes)
    except json.JSONDecodeError as exc:
        raise ServerError(f"the datasheet is not JSON: {exc}") from exc
    # Every product is downloaded and checked before a reconstruction is made.
    extras = ("mesh_textured", "mesh_dense_glb", "splat_ply")
    got = {
        name: _checked_product(project, client, outputs, name, datasheet, job_id)
        for name in dict.fromkeys(k for k in (mesh_name, *extras) if outputs.get(k))
    }
    mesh = got.get(mesh_name)
    cameras = _cameras(project, client, outputs, datasheet, job_id)
    previous_pass = _shown_pass(project)
    extras_mod.record_job(project, job_id, asked)
    rec_id, folder = project.new_reconstruction("full", RECIPE)
    products = folder / "products"
    products.mkdir()
    extras_mod.keep_asked(folder, asked)
    if cameras is not None:
        (folder / "cameras.json").write_bytes(_json_bytes(cameras))
    base = Path("recce") / "reconstructions" / rec_id / "products"
    result = {"reconstruction": rec_id}
    if mesh is not None:
        ext = mesh_extension(mesh)
        (products / f"mesh.{ext}").write_bytes(mesh)
        result["mesh"] = (base / f"mesh.{ext}").as_posix()
    # The textured mesh, beside the plain one; a share carries it (RC-04 section 3.2).
    for key, name in (
        ("mesh_textured", "mesh_textured.glb"),
        ("mesh_dense_glb", "mesh_dense.glb"),
        ("splat_ply", "splat.ply"),
    ):
        if outputs.get(key):
            _keep(products / name, got[key], mesh, result)
            result[key.removesuffix("_glb").removesuffix("_ply")] = (base / name).as_posix()
    _keep_rough(client, outputs, datasheet, products)
    _describe(
        project, client, outputs, folder, datasheet, job_id, asked, result, job, previous_pass
    )
    # As it came, where the Studio had nothing to add.
    same = datasheet == json.loads(datasheet_bytes)
    (folder / "datasheet.json").write_bytes(datasheet_bytes if same else _json_bytes(datasheet))
    pass_record.finish(folder, asked, job, datasheet)
    project.set_reconstruction_status(rec_id, "done")
    check_points.record_points(project, rec_id)
    bar_sizes.record(project, rec_id)
    phone_copies.after_pass(project, folder, datasheet)
    if job_id is not None:
        with project.db() as conn:
            omitted = inventory.counts(inventory.items(conn, ("job",), job_id))["omitted"]
        if omitted:
            result["omitted"] = omitted
    sfm = datasheet.get("sfm") or {}
    if left := sfm.get("without_poses"):
        placed = sfm.get("without_poses_placed")
        said = "were not used" if placed is None else f"came in: {placed} were placed"
        project.log(f"{left} photographs without phone poses {said}")
    result["scale_state"] = (datasheet.get("scale") or {}).get("state")
    return result
