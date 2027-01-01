"""sfm/colmap: the COLMAP model the dense products start from (recon.sfm).

Inputs by name: `poses`, `intrinsics`, `preview` and `image/<id>` (the working copies), as
mesh/tsdf takes them, and `look/<id>` where a photograph has a look copy for texture and splat.
Feature extraction and guided matching run on as many threads as the node's memory holds, every
other step on the node's (recon.stages.memory); it fails before it starts when the need does not
fit.
The intrinsics are for the photograph as taken; the working copy is smaller, so they are scaled by
the ratio of widths. Params: `features` (8,000), `camera_model` (else chosen per camera),
`sift` (`standard`; `thorough` pools descriptors over sizes, on the processor). Output
`match_minutes` (30) is the time exhaustive matching may take before the set is matched by order
and retrieval instead. `sfm_stats` says which photographs are not in the model and, below
`pass_outcome.COMPLETE_FROM` of them placed, carries a `warning`; `outcome` says `partial` or
`complete`, and `poor` (a solve that places a handful fails instead); `relaxed` names those placed
with relaxed thresholds, and `measures` holds what each photograph given shows
(recon.photo_reason). Output `sfm_tar`: the undistorted images and the model (`images/`,
`images_look/`, `sparse/`, `sparse_txt/`, `working.json` with the dense stages' sizes) as one
uncompressed tar,
`sfm_stats` (JSON; given the input `positions`, its `gps` says what they did; `weak` says what
the rule for photographs on few points did; `placing` how often the cameras were placed and how
far apart, ADR-0060; `positions` what precise GPS did to the solve, and `bend_risk` that a flight
straight down had none, ADR-0061), and
`sfm_cameras` (JSON): the model's cameras by run and photograph and at most 20,000 of its
points, in the frame the dense products are made in (recon.sfm.model_cameras states the axes).
Output `rough_ply`, where the points are enough for one: the rough surface in that frame with its
evidence (recon.rough); the solve never fails for want of it.

From photographs alone, the node may keep the matching database and a later solve start from it
(recon.sfm_matching); `matching.database` in the stats says `reused` or `made`.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import tarfile
from pathlib import Path, PurePosixPath

from PIL import Image

from recon import (
    gps,
    limits,
    pass_outcome,
    photo_reason,
    rough,
    sfm,
    sfm_diagnosis,
    sfm_matching,
    sfm_pairs,
)
from recon.agent import housekeeping
from recon.agent.capabilities import total_memory_gb
from recon.preview import compute

from . import CAMERA_MODELS, camera_meta, memory
from .mesh_tsdf import _by_photo, _load, _pose_and_intrinsics, world_to_cam

log = logging.getLogger("recon.stages")

# What an `sfm_tar` may unpack to: it comes from another node. Two copies of each photograph
# (matching and look) and the model.
MAX_TAR_BYTES = 32 * 1024**3
MAX_TAR_MEMBERS = 4 * limits.PHOTOGRAPHS

# The most sparse points the Studio is sent to draw.
MAX_CAMERA_POINTS = 20_000

# Over the long side; no lens of a photograph is longer (a 600 mm equivalent is about 17).
MAX_FOCAL_SHARE = 100.0

# A capture is not wider than this; a number past it is no position.
MAX_OFFSET_M = 1e6

# A pass that places under this share of what the live preview placed is warned of.
FAR_FEWER = 0.5


def shots(inputs: dict[str, Path], mode: str) -> list[sfm.Shot]:
    snapshot = _load(inputs, "preview")
    poses, intrinsics = (_by_photo(_load(inputs, n)) for n in ("poses", "intrinsics"))
    found = []
    for i, name in enumerate(sorted(n for n in inputs if n.startswith("image/"))):
        pid = name.removeprefix("image/")
        pi = _pose_and_intrinsics(pid, mode, snapshot, poses, intrinsics)
        if pi is None:
            continue
        pose, intr = pi
        with Image.open(inputs[name]) as im:
            s = im.width / intr["width"]
        w2c = world_to_cam(pose)
        k = (intr["fx"] * s, intr["fy"] * s, intr["cx"] * s, intr["cy"] * s)
        found.append(
            sfm.Shot(
                f"{i:06d}.jpg", inputs[name], k, w2c[:3, :3], w2c[:3, 3], inputs.get(f"look/{pid}")
            )
        )
    return found


def _cameras_document(model: Path, names: list[str]) -> dict:
    """The model's cameras and points for the Studio: a photograph is named by its input,
    `image/<run>/<id>`, and in the model by its place among `names`."""
    cameras, points = sfm.model_cameras(model, MAX_CAMERA_POINTS)
    for camera in cameras:
        uid = names[int(Path(camera.pop("name")).stem)].removeprefix("image/")
        run, _, photo = uid.rpartition("/")
        camera["run_id"], camera["photo_id"] = run, photo
    return {"cameras": cameras, "points": points}


def _in_capture_order(inputs: dict[str, Path], names: list[str]) -> list[str]:
    """The photographs as they were taken: sequential matching pairs by this order."""
    times = [camera_meta.read(inputs[n]).get("taken") for n in names]
    return [names[i] for i in sfm_pairs.capture_order(times)]


def _positions(inputs: dict[str, Path], names: list[str]) -> dict[str, dict]:
    """The job's `positions` document by the model's file names: each photograph's east, north and
    up metres from the capture's mean. It comes from outside, so what is no number is passed
    over. With each, where the photograph says when it was taken, that and the camera, by which
    recon.gps tells one flight from another."""
    said = _load(inputs, "positions")
    listed = said.get("photos") if isinstance(said, dict) else None
    found = {}
    for entry in listed if isinstance(listed, list) else []:
        if not isinstance(entry, dict):
            continue
        xyz = [entry.get(k) for k in ("east", "north", "up")]
        if all(type(v) in (int, float) and abs(v) <= MAX_OFFSET_M for v in xyz):
            at = dict(zip(("east", "north", "up"), xyz, strict=True))
            # Only as the rule for a precise position gives it (recon.gps.precise_std).
            if std := gps.precise_std({"std_m": entry.get("std_m")}):
                at["std_m"] = std
            found[f"{entry.get('run_id')}/{entry.get('photo_id')}"] = at
    by_name = {}
    for i, name in enumerate(names):
        if (uid := name.removeprefix("image/")) not in found:
            continue
        meta = camera_meta.read(inputs[name])
        when = {}
        if meta.get("taken"):
            camera = "|".join(str(meta.get(k) or "") for k in ("make", "model", "body"))
            when = {"taken": meta["taken"], "camera": camera}
        by_name[f"{i:06d}.jpg"] = found[uid] | when
    return by_name


def _by_photo_id(result: dict, names: list[str]) -> None:
    """The model's file names in `result` as the photographs' `<run>/<id>`, and the plain
    sentence about those that are not in the model."""

    def photo(name: str) -> str:
        return names[int(Path(name).stem)].removeprefix("image/")

    for piece in result.get("models", []):
        piece["registered"] = [photo(n) for n in piece["registered"]]
    for entry in result.get("unplaced", []):
        entry["photo"] = photo(entry.pop("name"))
    for entry in (result.get("weak") or {}).get("refused", []):
        entry["photo"] = photo(entry.pop("name"))
    placing = result.get("placing") or {}
    for holder, key in ((result, "relaxed"), (result, "one_spot"), (placing, "moved")):
        if key in holder:
            holder[key] = [photo(n) for n in holder[key]]
    for key in ("gps", "positions"):
        if (said := result.get(key)) and "left_out" in said:
            said["left_out"] = [photo(n) for n in said["left_out"]]
    share = pass_outcome.COMPLETE_FROM
    if (left := result.get("unregistered")) and result["registered"] < share * result["photos"]:
        result["warning"] = f"{left} of {result['photos']} photographs were not placed"


def _measures(images: list[Path], names: list[str], database: Path) -> dict:
    """What each photograph given shows (recon.photo_reason), placed or not, by `<run>/<id>`."""
    keypoints = sfm.keypoint_counts(database)
    found = {}
    for i, (name, path) in enumerate(zip(names, images, strict=True)):
        measured = photo_reason.measure(path)
        if (count := keypoints.get(f"{i:06d}.jpg")) is not None:
            measured["keypoints"] = count
        found[name.removeprefix("image/")] = measured
    return found


def _allowed_gb() -> float:
    """What this node may use: the owner's cap, never more than the machine has; 0: unknown."""
    cap = float(os.environ.get("RECCE_MAX_MEMORY_GB") or 0)
    return min((gb for gb in (cap, total_memory_gb()) if gb > 0), default=0)


def _fitting(images: list[Path]) -> dict:
    """`threads`, `extract_threads` and `max_image_size` for these photographs on this node."""
    pixels, long_side = 0.0, 0
    for path in images:
        with Image.open(path) as im:
            side = min(max(im.size), memory.SIFT_MAX_SIDE)
            long_side = max(long_side, side)
            pixels = max(pixels, im.width * im.height * (side / max(im.size)) ** 2)
    threads = extract = compute.current().threads
    allowed = _allowed_gb()
    if allowed and images:
        extract = memory.sfm_threads(allowed, len(images), pixels, threads)
        if not extract:
            aspect = pixels / long_side**2
            side = memory.sfm_side_that_fits(allowed, len(images), aspect)
            advice = (
                f"run the pass at a working size of {side} px or less, or on a node with more"
                if side >= 640
                else "it takes a node with more"
            )
            need = memory.sfm_gb(len(images), pixels, 1)
            raise memory.StageMemoryError(
                f"sfm/colmap needs {need:.1f} GB at {long_side} px and this node may use"
                f" {allowed:.1f} GB: {advice} memory",
                step="sfm/colmap",
                limit_bytes=allowed * 1e9,
                refused_before_start=True,
                need_gb=need,
            )
        if extract < threads:
            log.info(
                "feature extraction on %d of %d threads: the most %.1f GB holds",
                extract, threads, allowed,
            )  # fmt: skip
    return {
        "threads": threads,
        "extract_threads": extract,
        "max_image_size": long_side or memory.SIFT_MAX_SIDE,
    }


def _from_images(images: list[Path], names: list[str], workdir: Path, **kw) -> dict:
    """`sfm.build_from_images` into `workdir/model`; what a failed solve leaves to keep is moved
    to where the agent looks for it, the placed cameras and points as `cameras.json`."""
    try:
        return sfm.build_from_images(images, workdir / "model", **kw)
    except ValueError:
        if (kept := workdir / "model" / sfm_diagnosis.FOLDER).is_dir():
            if (sparse := kept / "sparse").is_dir():
                document = _cameras_document(sparse, names)
                (kept / "cameras.json").write_text(json.dumps(document))
                shutil.rmtree(sparse)
            kept.replace(workdir / housekeeping.DIAGNOSIS_DIR)
        raise


def _judge(result: dict, given: int) -> None:
    """The pass's `outcome`, and a `warning` for a partial one that has none."""
    registered = result.get("registered", result.get("images"))
    photos = result.get("photos", given)
    focal = (result.get("focal") or {}).get("state")
    found = pass_outcome.judge(registered, photos, len(result.get("models", [])), focal)
    result["outcome"] = found
    if found["poor"]:
        result["warning"] = pass_outcome.said(found)
    elif found["reasons"]:
        result.setdefault("warning", pass_outcome.said(found))


def _evidence(document: dict) -> dict | None:
    """What the live preview found, as the document says it (ADR-0021): it comes from outside, so
    one that is not whole is none, and nothing but what is read here passes."""
    said = document.get("evidence")
    if not isinstance(said, dict):
        return None
    counts = all(type(said.get(k)) is int and said[k] >= 0 for k in ("placed", "photos"))
    if not counts or not isinstance(said.get("model"), str):
        return None
    found = {k: said[k] for k in ("placed", "photos", "model")}
    share = said.get("focal_share")
    if type(share) in (int, float) and 0 < share <= MAX_FOCAL_SHARE:
        found["focal_share"] = share
    listed = said.get("placed_photos")
    if isinstance(listed, list) and len(listed) <= limits.PHOTOGRAPHS:
        if all(isinstance(uid, str) for uid in listed):
            found["placed_photos"] = listed
    return found


def _placed_by_name(preview: dict | None, names: list[str]) -> dict | None:
    """The evidence with the photographs the preview placed named as the model names them, by
    their places in `names`."""
    if not preview or "placed_photos" not in preview:
        return preview
    placed = set(preview["placed_photos"])
    found = {k: v for k, v in preview.items() if k != "placed_photos"}
    found["placed_names"] = [
        f"{i:06d}.jpg" for i, name in enumerate(names) if name.removeprefix("image/") in placed
    ]
    return found


def _withheld(document: dict, preview: dict | None) -> dict:
    """The stats' `preview` where the document says that no evidence was sent, and why
    (ADR-0026); nothing where there is evidence."""
    said = document.get("preview")
    if preview or not isinstance(said, dict) or said.get("sent") is not False:
        return {}
    why = said.get("why")
    return {"preview": {"sent": False, "why": why[:100]}} if isinstance(why, str) else {}


def _compare_preview(result: dict, preview: dict | None, registered: int) -> None:
    """A warning when the pass placed far fewer photographs than the preview had."""
    if not preview or preview["placed"] <= pass_outcome.HANDFUL:
        return
    if registered >= FAR_FEWER * preview["placed"]:
        return
    said = (
        f"The live preview placed {preview['placed']} photographs, and this pass only {registered}."
    )
    before = result.get("warning")
    result["warning"] = f"{before.rstrip('.')}. {said}" if before else said


def _rough(model: Path, workdir: Path, result: dict) -> dict[str, Path]:
    """The `rough_ply` output, where one was made, noted in the stats."""
    surface = workdir / "rough.ply"
    if not (said := rough.make(model, surface)):
        return {}
    result["rough"] = said
    return {"rough_ply": surface}


def run(inputs: dict[str, Path], params: dict, workdir: Path) -> dict[str, Path]:
    features = int(params.get("features", 8000))
    document = dict(_load(inputs, "preview"))
    working = document.get("working") or {}
    preview = _evidence(document)
    found = shots(inputs, params.get("poses", "prior"))
    names = [n for n in sorted(inputs) if n.startswith("image/")]
    images = [inputs[n] for n in names]
    for name in sorted(n for n in inputs if n.startswith(("image/", "look/"))):
        limits.check_pixels(inputs[name], what=name)
    sift = params.get("sift", "standard")
    guided = params.get("guided")
    underwater = {"port": params.get("port"), "lens": params.get("lens") or "auto"}
    fitting = _fitting(images) | {"sift": sift}
    # A capture with depth has one frame, the phone's: the mesh is fused in it, so the dense
    # products are solved in it too, however few of the photographs carry a pose.
    has_depth = working.get("depth") is True
    if has_depth and len(found) < 3:
        raise ValueError(
            "the dense products of a capture with depth are built in the phone's frame, which"
            " takes at least 3 photographs with the phone's poses; the photographs sent have"
            f" {len(found)}"
        )
    # The preview document can name one too, and it did not pass the job's parameter check.
    camera_model = params.get("camera_model") or working.get("camera_model")
    if camera_model and camera_model not in CAMERA_MODELS:
        raise ValueError(f"camera_model must be one of {', '.join(CAMERA_MODELS)}")
    match_minutes = params.get("match_minutes", sfm_pairs.MATCH_MINUTES)
    if has_depth or (len(found) >= 3 and len(found) * 2 >= len(images)):
        posed = {shot.image for shot in found}
        loose = [
            (f"{i:06d}.jpg", path, inputs.get("look/" + name.removeprefix("image/")))
            for i, (name, path) in enumerate(zip(names, images, strict=True))
            if path not in posed
        ]
        if has_depth and loose:
            result = sfm.build(
                found,
                workdir / "model",
                features=features,
                loose=loose,
                match_minutes=match_minutes,
                camera_model=camera_model,
                allowed_gb=_allowed_gb() or None,
                guided=guided,
                **fitting,
            )
            _by_photo_id(result, names)
        else:
            result = sfm.build(found, workdir / "model", features=features, **fitting)
            if loose:
                log.warning("%d photographs without phone poses were not used", len(loose))
                result["without_poses"] = len(loose)
    elif len(images) >= 3:
        # Photographs without poses (an action camera, a DSLR): from the images alone.
        names = _in_capture_order(inputs, names)
        images = [inputs[n] for n in names]
        looks = [inputs.get("look/" + n.removeprefix("image/")) for n in names]
        result = _from_images(
            images,
            names,
            workdir,
            features=features,
            camera_model=camera_model,
            looks=looks,
            match_minutes=match_minutes,
            allowed_gb=_allowed_gb() or None,
            guided=guided,
            positions=_positions(inputs, names),
            preview=_placed_by_name(preview, names),
            kept=sfm_matching.Kept.of(workdir),
            **underwater,
            **fitting,
        )
        _by_photo_id(result, names)
    else:
        raise ValueError(f"sfm/colmap needs three photographs, found {len(images)}")
    _judge(result, len(images))
    _compare_preview(result, preview, result.get("registered", result.get("images")))
    result |= _withheld(document, preview)
    result["sift"] = sift
    # What the matching ran on, kept with the result beside `matching`'s mode (ADR-0023).
    result["device"] = "gpu" if compute.current().gpu else "cpu"
    result.setdefault("guarded", 0)
    if sift == "thorough" and compute.current().gpu:
        result["sift_on_cpu"] = True
    result["measures"] = _measures(images, names, workdir / "model" / "database.db")
    undistorted = workdir / "model" / "undistorted"
    long_side = 0
    for path in (undistorted / "images").iterdir():
        with Image.open(path) as im:
            long_side = max(long_side, *im.size)
    result["dense"] = memory.dense_sizes(working.get("depth"), long_side)
    result["features"], result["image_long_side"] = features, long_side
    (undistorted / "working.json").write_text(json.dumps(result["dense"]))
    tar = workdir / "sfm.tar"
    with tarfile.open(tar, "w") as t:
        t.add(undistorted, arcname="undistorted")
    cameras = workdir / "cameras.json"
    cameras.write_text(json.dumps(_cameras_document(undistorted / "sparse", names)))
    made = _rough(undistorted / "sparse", workdir, result)
    out = workdir / "sfm.json"
    out.write_text(json.dumps(result))
    return {"sfm_tar": tar, "sfm_stats": out, "sfm_cameras": cameras} | made


def unpack(tar: Path, into: Path) -> Path:
    """The undistorted folder from an `sfm_tar`. Nothing else it may hold is written: `into` is
    the task's folder, where the node keeps its own marks (recce-resume)."""
    with tarfile.open(tar) as t:
        total, own = 0, []
        for count, member in enumerate(t, 1):
            total += member.size
            if count > MAX_TAR_MEMBERS:
                raise limits.LimitError(f"the model holds over {MAX_TAR_MEMBERS} files")
            if total > MAX_TAR_BYTES:
                raise limits.LimitError(f"the model unpacks to over {MAX_TAR_BYTES} bytes")
            parts = PurePosixPath(member.name).parts
            # No link: a later member would be written through it.
            if parts[:1] == ("undistorted",) and ".." not in parts:
                if member.isfile() or member.isdir():
                    own.append(member)
                    continue
            log.warning("left out of the model: %r", member.name[:200])
        t.extractall(into, members=own, filter="data")
    model = into / "undistorted"
    # The dense programs decode these; their sizes are read here first.
    for folder in ("images", "images_look"):
        for path in sorted((model / folder).glob("*")):
            limits.check_pixels(path, what=f"{folder}/{path.name}")
    return model


def sizes(model: Path, product: str) -> dict:
    """A dense stage's settings from the model it was given (see `memory.dense_sizes`)."""
    path = model / "working.json"
    found = json.loads(path.read_text()) if path.is_file() else memory.dense_sizes(None, 0)
    return found[product]


def use_look(model: Path) -> None:
    """The look photographs in place of the matching ones, where the model has them: same names,
    sizes and undistortion, so the cameras apply unchanged."""
    if (model / "images_look").is_dir():
        shutil.rmtree(model / "images")
        (model / "images_look").rename(model / "images")


__all__ = ["run", "shots", "sizes", "unpack", "use_look"]
