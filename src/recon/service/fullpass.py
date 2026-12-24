"""The full pass: send a project's depth and poses to a Recce server and bring the mesh home.

Contract 3 as amended: originals never travel. The job's inputs are hashes of what the server
needs to fuse a mesh: a JSON of intrinsics, a JSON of poses (already in the engine's convention),
the depth and confidence PNGs, working copies of the photographs (reduced to the pass's working
size and re-encoded; a second set from the look recipe where a group has one, for texture and
splat) and the preview snapshot, which also says under `working` what the copies are. The Studio
uploads only blobs the server lacks (HEAD, then PUT), posts one job, polls it, and stores the
outputs under a new reconstruction folder. Upload takes the first fifth of the progress bar; the
server's own progress takes the rest.
"""

import hashlib
import io
import json
import logging
import time
from collections.abc import Callable
from pathlib import Path

import httpx
import pi_heif
from PIL import Image, ImageOps

from recon import develop, limits
from recon.project import Project
from recon.service import renditions
from recon.service.preview_api import wire_pose
from recon.service.share import mesh_extension
from recon.stages import camera_meta

log = logging.getLogger("recon.service")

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

ClientFactory = Callable[[str, str], httpx.Client]


class ServerError(Exception):
    """The Recce server refused a request or reported a failed job."""


class JobCancelledError(Exception):
    """The job was cancelled: here the thread stops, and nothing has failed."""


def default_client_factory(server: str, token: str) -> httpx.Client:
    return httpx.Client(
        base_url=server.rstrip("/") + "/server/v1/",
        headers={"Authorization": f"Bearer {token}"},
        timeout=httpx.Timeout(60.0, connect=10.0),
    )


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
                raise ServerError(f"{what}: {exc}") from exc
            error = exc
        if delay is None:
            raise ServerError(f"{what}: {error}") from error
        log.warning("%s: %s; again in %s s", what, error, delay)
        time.sleep(delay)
    raise AssertionError("unreachable")


def put_blob(client: httpx.Client, data: bytes) -> str:
    """Upload bytes unless the server already has them; returns the hash."""
    sha = sha256_bytes(data)
    head = _retried(lambda: client.head(f"blobs/{sha}"), f"HEAD blob {sha[:12]}")
    if head.status_code == 200:
        return sha
    if head.status_code != 404:
        raise ServerError(f"HEAD blob {sha[:12]}: HTTP {head.status_code}")
    put = _retried(lambda: client.put(f"blobs/{sha}", content=data), f"PUT blob {sha[:12]}")
    if put.status_code not in (200, 201):
        raise ServerError(f"PUT blob {sha[:12]}: HTTP {put.status_code}")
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


def working_copy(
    path: Path, long_side: int = WORKING_LONG_SIDE, camera: dict | None = None
) -> bytes | None:
    """The photograph reduced to the working size and re-encoded as JPEG; None if unreadable.

    With `camera` (a photograph without pose or intrinsics of its own) the pixels are turned as
    the camera was held and the copy says which camera it was. Without it they stay as stored:
    a phone's intrinsics and depth are in those pixels."""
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
        return None


def _camera_of(original: Path) -> dict | None:
    """What a photograph's own file says of its camera; None for a phone's (see working_copy)."""
    try:
        size = renditions.upright_size(original) if develop.is_raw(original) else None
    except Exception:  # LibRaw's errors have no common base with OSError
        size = None
    return camera_meta.read(original, size)


def _working_image(
    project: Project, photo: dict, long_side: int, look: bool = False
) -> bytes | None:
    """The working copy of a photograph: of its matching rendition when it has one, or of its
    group's look."""
    run, pid, record = photo["run"], photo["id"], photo["record"]
    original = project.stored(run, record["file"])
    if original is None:
        return None
    try:
        if look:
            developed = renditions.rendition_path(project, run, pid, "look", long_side)
        else:
            developed = renditions.developed_path(project, run, pid, long_side=long_side)
    except Exception:  # LibRaw's errors have no common base with OSError
        log.exception("no rendition of %s/%s", run, pid)
        return None
    phone = "intrinsics" in record or record.get("pose")
    camera = None if phone else _camera_of(original)
    return working_copy(developed or original, long_side, camera)


def _working_size(asked: object, has_depth: bool) -> int:
    if asked is None:
        return WORKING_LONG_SIDE if has_depth else PHOTO_LONG_SIDE
    low, high = LONG_SIDE_RANGE
    if type(asked) is not int or not low <= asked <= high:
        raise ServerError(f"the working size is a long side from {low} to {high} px, not {asked!r}")
    return asked


def _upload_photo(
    project: Project, client: httpx.Client, photo: dict, long_side: int, look: bool, inputs: dict
) -> None:
    run = photo["run"]
    key = {"photo_id": photo["id"], "run_id": run}
    if photo["depth_file"] and (depth := project.stored(run, photo["depth_file"])):
        sha = put_blob(client, depth.read_bytes())
        inputs["depth"].append({**key, "sha256": sha})
        named = photo["confidence_file"]
        if named and (confidence := project.stored(run, named)):
            sha = put_blob(client, confidence.read_bytes())
            inputs["confidence"].append({**key, "sha256": sha})
    working = _working_image(project, photo, long_side)
    if working is None:
        return
    inputs["working_images"].append({**key, "sha256": put_blob(client, working)})
    if look and (copy := _working_image(project, photo, long_side, look=True)) is not None:
        inputs.setdefault("look_images", []).append({**key, "sha256": put_blob(client, copy)})


def job_inputs(project: Project, client: httpx.Client, snapshot: dict, publish) -> dict:
    """Upload what the job needs; returns the `inputs` of the job."""
    photos = project.photos()
    if not photos:
        raise ServerError("the project has no photographs")
    asked = snapshot.get("working") or {}
    has_depth = any(p["depth_file"] for p in photos)
    long_side = _working_size(asked.get("long_side"), has_depth)
    looks = {run for run in {p["run"] for p in photos} if renditions.group(project, run)[2]}
    runs: dict[str, dict] = {}
    intrinsics, poses = [], []
    for p in photos:
        run = runs.setdefault(p["run"], project.run(p["run"]))
        rec = p["record"]
        if "intrinsics" not in rec:  # an imported photograph: no intrinsics or pose of its own
            continue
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
    inputs: dict = {
        "intrinsics": put_blob(client, _json_bytes(intrinsics)),
        "poses": put_blob(client, _json_bytes(poses)),
        "depth": [],
        "confidence": [],
        "working_images": [],
    }
    # Every photograph travels as a working copy; depth only where the camera had it. A capture
    # without depth (an action camera, a DSLR) is built from the photographs alone.
    for i, p in enumerate(photos):
        _upload_photo(project, client, p, long_side, p["run"] in looks, inputs)
        publish("running", UPLOAD_SHARE * (i + 1) / len(photos))
    working = {
        **asked,
        "long_side": long_side,
        "jpeg_quality": JPEG_QUALITY,
        "depth": has_depth,
        "look_images": len(inputs.get("look_images", [])),
    }
    inputs["preview"] = put_blob(client, _json_bytes({**snapshot, "working": working}))
    return inputs


def run_full_pass(
    project: Project,
    client: httpx.Client,
    snapshot: dict,
    publish: Callable[..., None],
    poll_interval_s: float = 1.0,
    timeout_s: float = 6 * 3600,
    products: list[str] | None = None,
    on_started: Callable[[str], None] | None = None,
    check: Callable[[], None] | None = None,
    params: dict | None = None,
) -> dict:
    """Run the pass to the end; returns the job's result. Raises ServerError on failure.

    `on_started` gets the server's job id once the job exists, to be recorded: a Studio that
    restarts follows it again with `follow_job` instead of losing it. `check` raises to stop the
    following.

    `params` may name a `working_size` (long side in px) and a `camera_model` for COLMAP."""
    params = dict(params or {})
    chosen = {
        key: params.pop(name)
        for name, key in (("working_size", "long_side"), ("camera_model", "camera_model"))
        if name in params
    }
    if chosen:
        snapshot = {**snapshot, "working": chosen}
    inputs = job_inputs(project, client, snapshot, publish)
    wanted = list(products or ["mesh_textured"])
    if not inputs["depth"]:
        # No depth, no fused surface: the dense mesh stands in for the textured one.
        wanted = [p for p in wanted if p not in ("mesh_textured", "mesh")] or ["mesh_dense"]
    body = {
        "kind": "full_pass",
        "inputs": inputs,
        "recipe": RECIPE,
        "params": {**FUSION_PARAMS, **params, "products": wanted},
    }
    resp = _retried(lambda: client.post("jobs", json=body), "POST job", safe=False)
    if resp.status_code not in (200, 201, 202):
        try:
            reason = resp.json().get("detail") or resp.text
        except ValueError:
            reason = resp.text
        raise ServerError(f"the server refused the job (HTTP {resp.status_code}): {reason}"[:500])
    server_job = resp.json()["job_id"]
    if on_started is not None:
        on_started(server_job)
    return follow_job(project, client, server_job, publish, poll_interval_s, timeout_s, check)


def follow_job(
    project: Project,
    client: httpx.Client,
    server_job: str,
    publish: Callable[..., None],
    poll_interval_s: float = 1.0,
    timeout_s: float = 6 * 3600,
    check: Callable[[], None] | None = None,
) -> dict:
    """Poll the server's job to the end and store its outputs; returns the job's result."""
    deadline = time.monotonic() + timeout_s
    last: tuple[str | None, float, list | None] = (None, -1.0, None)
    while True:
        if check is not None:
            check()
        resp = _retried(lambda: client.get(f"jobs/{server_job}"), f"GET job {server_job}")
        if resp.status_code != 200:
            raise ServerError(f"GET job: HTTP {resp.status_code}")
        job = resp.json()
        state = job.get("state", "running")
        progress = UPLOAD_SHARE + (1 - UPLOAD_SHARE) * float(job.get("progress") or 0.0)
        stages = job.get("stages")
        # Told before the verdict, so the last stage states reach the Studio on done and failed.
        if (state, progress, stages) != last:
            publish("running", progress, stages)
            last = (state, progress, stages)
        if state == "failed":
            raise ServerError(f"the server's job failed: {job.get('error') or 'no reason given'}")
        if state == "cancelled":
            raise JobCancelledError("Cancelled on the Recce server")
        if state == "done":
            return _store_outputs(project, client, job)
        if time.monotonic() > deadline:
            raise ServerError("the server's job did not finish in time")
        time.sleep(poll_interval_s)


def _store_outputs(project: Project, client: httpx.Client, job: dict) -> dict:
    outputs = job.get("outputs") or {}
    # Without depth there is no fused mesh: the dense one is the project's mesh.
    mesh_key = outputs.get("mesh") or outputs.get("mesh_dense_glb")
    if not mesh_key or "datasheet" not in outputs:
        raise ServerError("the job finished without a mesh and a datasheet")
    mesh = get_blob(client, mesh_key)
    datasheet_bytes = get_blob(client, outputs["datasheet"])
    try:
        datasheet = json.loads(datasheet_bytes)
    except json.JSONDecodeError as exc:
        raise ServerError(f"the datasheet is not JSON: {exc}") from exc
    rec_id, folder = project.new_reconstruction("full", RECIPE)
    ext = mesh_extension(mesh)
    products = folder / "products"
    products.mkdir()
    (products / f"mesh.{ext}").write_bytes(mesh)
    (folder / "datasheet.json").write_bytes(datasheet_bytes)
    base = Path("recce") / "reconstructions" / rec_id / "products"
    result = {"reconstruction": rec_id, "mesh": (base / f"mesh.{ext}").as_posix()}
    # The textured mesh, beside the plain one; a share carries it (RC-04 section 3.2).
    for key, name in (
        ("mesh_textured", "mesh_textured.glb"),
        ("mesh_dense_glb", "mesh_dense.glb"),
        ("splat_ply", "splat.ply"),
    ):
        if outputs.get(key):
            (products / name).write_bytes(get_blob(client, outputs[key]))
            result[key.removesuffix("_glb").removesuffix("_ply")] = (base / name).as_posix()
    project.set_reconstruction_status(rec_id, "done")
    if left := (datasheet.get("sfm") or {}).get("without_poses"):
        project.log(f"{left} photographs without phone poses were not used")
    result["scale_state"] = (datasheet.get("scale") or {}).get("state")
    return result
