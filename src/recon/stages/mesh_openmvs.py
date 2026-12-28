"""mesh/openmvs: a dense, textured mesh from the photographs by OpenMVS (AGPL, external process).

Inputs: `sfm_tar`; the geometry is made from its matching photographs, the texture from its look
photographs when it has them. Params: `resolution_level` (1: densify at half size) and
`max_resolution` (else the model's). Output `mesh_dense_glb` (the texture embedded) and, where
OpenMVS left one, `points_ply`: the dense point cloud the mesh was built from, z up in the model's
frame (the GLB is that frame turned y up, as glTF asks). Each OpenMVS step has its own need in
memory (recon.stages.memory), and where one has a lever the stage gives up detail to fit the node:
smaller depth maps for DensifyPointCloud, points further apart for ReconstructMesh, fewer triangles
for TextureMesh. `mesh_dense_stats` says what was given up and what each step needed. A failure
names the OpenMVS step, and every step's drivers, limit, peak and time are recorded. After a kill
for memory the server may ask for a tighter plan (`tighter_plan`, ADR-0020). OpenMVS runs as
programs on PATH or from the node's container image (`recce/openmvs:develop`), never imported
(docs/LICENSING.md). The desk took about 5 minutes on the X3 (overnight plan, phase 4): sharp where
photographs agree, holes on blank surfaces.
"""

from __future__ import annotations

import json
import logging
import math
import os
import re
import shutil
import sys
import time
import uuid
from collections.abc import Callable
from pathlib import Path

import trimesh
from PIL import Image

from recon import pointcloud
from recon.agent.capabilities import OPENMVS_IMAGE, tool_path, total_memory_gb

from . import external, memory
from .sfm_colmap import sizes, unpack, use_look

log = logging.getLogger("recon.stages")

# In the image, the programs and the libraries they load (OpenMVS's and vcpkg's).
_IMAGE_BIN = "/usr/local/openmvs/bin/OpenMVS"
_IMAGE_LIBS = "/usr/local/openmvs/lib/OpenMVS:/build/vcpkg_installed/x64-linux/lib"
# What a container leaves the rest of the machine: this much, or this share if it is more.
_SPARE_GB, _SPARE_SHARE = 2.0, 0.1


def _own_peak_bytes() -> float:
    """This process's peak resident memory (bytes on macOS, KiB on Linux from getrusage)."""
    try:
        import resource
    except ImportError:  # Windows
        return 0.0
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return float(peak if sys.platform == "darwin" else peak * 1024)


def _container_gb() -> float:
    """What the container may use: what the agent allows the stage (the owner's cap), and never
    the whole machine; 0 when neither can be told."""
    said = os.environ.get("RECCE_STAGE_ALLOWED_GB") or os.environ.get("RECCE_MAX_MEMORY_GB")
    allowed = float(said or 0)
    if total := total_memory_gb():
        most = total - max(_SPARE_GB, total * _SPARE_SHARE)
        allowed = min(allowed, most) if allowed else most
    return allowed


def _limit_bytes() -> float:
    """What OpenMVS may use here; 0 when that cannot be told."""
    if not (allowed := _container_gb()):
        return 0.0
    # This process's peak memory counts against the same cap; the programs get the rest.
    return max(1e9, allowed * 1e9 - _own_peak_bytes())


def _sizes(model: Path) -> list[tuple[int, int]]:
    sizes = []
    for path in sorted((model / "images").glob("*")):
        with Image.open(path) as im:
            sizes.append(im.size)
    return sizes


def _too_big(sizes: list[tuple[int, int]], floor: int, limit: float) -> Exception:
    """`limit`: what the plan may fill, GB."""
    pixels = sum(floor * floor * min(w, h) / max(w, h) for w, h in sizes)
    need = memory.openmvs_gb(pixels, distance=memory.RECONSTRUCT_AT_DISTANCE[-1][0])
    return memory.StageMemoryError(
        f"OpenMVS DensifyPointCloud: mesh/openmvs needs {need:.1f} GB for {len(sizes)} photographs"
        f" at the smallest depth size it makes ({floor} px) and may use {limit:.1f} GB here",
        step="DensifyPointCloud",
        limit_bytes=limit * 1e9,
        refused_before_start=True,
        need_gb=need,
    )


def _count(ply: Path, element: str) -> int:
    """How many of `element` the PLY's header states; 0 where there is none to read."""
    if not ply.is_file():
        return 0
    with ply.open("rb") as f:
        found = re.search(rb"element %s (\d{1,12})\s" % element.encode(), f.read(4096))
    return int(found[1]) if found else 0


def _depth_pixels(sizes: list, settings: dict, cap: int | None) -> int:
    """The pixels of all the depth maps, their long sides held to `cap`."""
    found = 0.0
    for w, h in sizes:
        side = memory.dense_side(max(w, h), settings)
        found += min(side, cap or side) ** 2 * min(w, h) / max(w, h)
    return int(found)


def _densify(
    step: Callable[..., None], mvs: str, sizes: list, settings: dict, limit: float
) -> dict:
    """DensifyPointCloud at the largest depth size, at most the asked one, that the steps known
    beforehand fit at. Returns what was given up."""
    level = str(int(settings.get("resolution_level", 1)))
    # OpenMVS has a cap of its own (2,560 px), which would apply at level 0.
    cap, asked, side = settings.get("max_resolution"), 0, 0
    if limit and sizes:
        asked, side = memory.dense_side_that_fits(limit, sizes, settings)
        if not side:
            raise _too_big(sizes, min(asked, memory.DENSE_MIN_DEPTH_SIDE), limit)
    reduced = side < asked
    # A depth map's long side is the photograph's halved `level` times, then held to the cap, so
    # the cap alone makes it smaller.
    held = side if reduced else cap
    capped = [] if held is None else ["--max-resolution", str(int(held))]
    drivers = {
        "photos": len(sizes),
        "depth_pixels": _depth_pixels(sizes, settings, side if reduced else None),
    }
    step(
        "DensifyPointCloud", f"{mvs}/scene.mvs", "--resolution-level", level, *capped, "-w", mvs,
        drivers=drivers,
    )  # fmt: skip
    return {"depth_side": side, "asked_depth_side": asked} if reduced else {}


def _reconstruct(step: Callable[..., None], folder: Path, mvs: str, limit: float) -> dict:
    """ReconstructMesh, its points further apart where the dense cloud is too large for OpenMVS's
    own distance. Returns what was given up."""
    points = _count(folder / "scene_dense.ply", "vertex")
    default = memory.RECONSTRUCT_AT_DISTANCE[0][0]
    distance = memory.point_distance(limit, points) if limit else default
    if distance is None:
        widest = memory.RECONSTRUCT_AT_DISTANCE[-1][0]
        need = memory.reconstruct_gb(points, widest) / memory.USABLE
        raise memory.StageMemoryError(
            f"OpenMVS ReconstructMesh: {points:,} dense points need about {need:.1f} GB even"
            f" {widest:g} px apart, and it may use {limit:.1f} GB here",
            step="ReconstructMesh",
            limit_bytes=limit * 1e9,
            need_gb=need,
        )
    apart = [] if distance == default else ["--min-point-distance", f"{distance:g}"]
    step(
        "ReconstructMesh", f"{mvs}/scene_dense.mvs", *apart, "-w", mvs,
        drivers={"dense_points": points, "min_point_distance": distance},
    )  # fmt: skip
    return {"min_point_distance": distance} if apart else {}


def _decimate_when_texturing(
    step: Callable[..., None], mvs: str, faces: int, most: int
) -> tuple[list[str], int]:
    """TextureMesh's own `--decimate`, a factor on the mesh it is given: no second run of
    ReconstructMesh. A PLACEHOLDER: what it needs itself is not measured."""
    factor = math.floor(most / faces * 1000) / 1000
    return ["--decimate", f"{factor:g}"], int(faces * factor)


# How a mesh of `faces` is brought to at most `most`: given the step runner and the folder, it may
# run steps of its own, and returns TextureMesh's added arguments and the faces it will then have.
_FACE_LEVER = _decimate_when_texturing


def _check_pictures(sizes: list[tuple[int, int]], limit: float) -> None:
    """Before anything runs: TextureMesh's need for the pictures has no lever."""
    pixels = sum(w * h for w, h in sizes)
    if limit and sizes and memory.faces_that_fit(limit, pixels) < memory.TEXTURE_MIN_FACES:
        need = memory.texture_gb(pixels, memory.TEXTURE_MIN_FACES) / memory.USABLE
        raise memory.StageMemoryError(
            f"OpenMVS TextureMesh: mesh/openmvs needs {need:.1f} GB to texture {len(sizes)}"
            f" photographs even at {memory.TEXTURE_MIN_FACES:,} triangles, and may use"
            f" {limit:.1f} GB here",
            step="TextureMesh",
            limit_bytes=limit * 1e9,
            refused_before_start=True,
            need_gb=need,
        )


def _fewer_faces(
    step: Callable[..., None], folder: Path, mvs: str, sizes: list, limit: float
) -> tuple[list[str], dict]:
    """TextureMesh's arguments for a mesh that fits, and what was given up."""
    faces = _count(folder / "scene_dense_mesh.ply", "face")
    most = memory.faces_that_fit(limit, sum(w * h for w, h in sizes))
    if not limit or faces <= most:
        return [], {}
    args, after = _FACE_LEVER(step, mvs, faces, most)
    return args, {"asked_faces": faces, "faces": after}


def _stats(given_up: dict, steps: list[dict], again: bool) -> dict:
    """`mesh_dense_stats`: the plan, what was given up, in words too, and what every step needed.
    `again`: the tighter plan after a kill, which is said even where nothing was given up."""
    said = dict(given_up)
    if said or again:
        fewer = "min_point_distance" in said
        side, asked = said.get("depth_side"), said.get("asked_depth_side")
        faces = (said["asked_faces"], said["faces"]) if "faces" in said else None
        said["warning"] = memory.dense_reduced(side, asked, fewer, faces, again)
        log.warning("%s", said["warning"])
    peaks = {s["step"]: s["peak_bytes"] for s in steps if s["peak_bytes"]}
    share = memory.USABLE_TIGHT if again else memory.USABLE
    said["plan"] = {"usable_share": share, "after_out_of_memory": again}
    return said | {"steps": steps} | ({"step_peak_bytes": peaks} if peaks else {})


def _stepper(
    prefix: list[str], folder: Path, noted: Path, steps: list[dict], limit: float
) -> Callable[..., None]:
    """Runs one OpenMVS program in `folder` under `limit` bytes. Each run is recorded in `steps`,
    and in `noted` as it goes, so that a step that is killed leaves what was known of it. A
    failure names the program."""
    bin_ = f"{_IMAGE_BIN}/" if prefix else ""

    def step(program: str, *args: str, drivers: dict | None = None) -> None:
        cmd, container = [*prefix, bin_ + program, *args], None
        if prefix:  # named, so that a cancelled task can remove it
            container = f"recce-openmvs-{uuid.uuid4().hex[:12]}"
            cmd[2:2] = ["--name", container]
        record = {
            "step": program,
            "drivers": drivers or {},
            "limit_bytes": int(limit) or None,
            "peak_bytes": None,
            "seconds": None,
            "ended": "running",
        }
        steps.append(record)
        external.write_steps(noted, steps)
        began = time.monotonic()

        def ended(how: str, peak: int) -> None:
            seconds = round(time.monotonic() - began, 1)
            record.update(ended=how, peak_bytes=peak or None, seconds=seconds)
            external.write_steps(noted, steps)

        try:
            done = external.run(cmd, folder, container)
        except memory.StageMemoryError as exc:
            ended("oom", exc.peak_bytes)
            raise memory.StageMemoryError(
                f"OpenMVS {program}: {exc}",
                step=program,
                limit_bytes=limit,
                oom_confirmed=exc.oom_confirmed,
                peak_bytes=exc.peak_bytes,
            ) from exc
        except external.StageKilledError as exc:
            ended("killed", exc.peak_bytes)
            raise external.StageKilledError(f"OpenMVS {program}: {exc}") from exc
        peak = getattr(done, "peak_bytes", 0)
        ended("ok" if done.returncode == 0 else "failed", peak)
        if done.returncode != 0:
            tail = (done.stderr or done.stdout or "")[-1500:]
            raise RuntimeError(
                f"OpenMVS {program} failed ({done.returncode}){external.held_said(peak)}: {tail}"
            )
        if peak:
            log.info("OpenMVS %s: its container held %.1f GB at its peak", program, peak / 1e9)

    return step


def _runner(model: Path) -> tuple[list[str], str]:
    """The command prefix that runs an OpenMVS program, and the model's path as it sees it."""
    if shutil.which("DensifyPointCloud"):
        return [], str(model)
    if tool_path("openmvs") is None:
        raise RuntimeError("OpenMVS is not installed on this node")
    uid = f"{os.getuid()}:{os.getgid()}" if hasattr(os, "getuid") else "0:0"
    # A container runs in Docker's own cgroup, outside the agent service's systemd caps, so the
    # owner's limits are passed to Docker itself (RFC-0020).
    limits = []
    if rest := _limit_bytes():
        cap = f"{int(rest)}b"
        limits += ["--memory", cap, "--memory-swap", cap]
    if os.environ.get("RECCE_THREADS"):
        limits += ["--cpus", os.environ["RECCE_THREADS"]]
    prefix = [
        "docker", "run", "--user", uid, *limits,
        # The programs decode another machine's photographs: no network, no privileges to gain,
        # and only the working folder writable.
        "--network", "none", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
        "-e", f"LD_LIBRARY_PATH={_IMAGE_LIBS}",
        # The text model mounted over sparse/: InterfaceCOLMAP reads text, COLMAP 4's binary adds
        # files it skips.
        "-v", f"{model}:/w:ro", "-v", f"{model / 'sparse_txt'}:/w/sparse:ro",
        "-v", f"{model / 'mvs'}:/w/mvs",
        "-w", "/w/mvs", OPENMVS_IMAGE,
    ]  # fmt: skip
    return prefix, "/w"


def run(inputs: dict[str, Path], params: dict, workdir: Path) -> dict[str, Path]:
    model = unpack(inputs["sfm_tar"], workdir)
    (model / "mvs").mkdir(exist_ok=True)
    prefix, w = _runner(model)
    mvs = f"{w}/mvs"
    settings = sizes(model, "mesh_dense") | params
    made: dict[str, Path] = {}
    if not prefix:  # native programs read sparse/ as text from sparse_txt
        shutil.rmtree(model / "sparse")
        shutil.copytree(model / "sparse_txt", model / "sparse")

    steps: list[dict] = []
    photo_sizes, most = _sizes(model), _limit_bytes()
    if prefix:  # what the container was in fact given
        most = float(prefix[prefix.index("--memory") + 1][:-1]) if "--memory" in prefix else 0.0
    step = _stepper(prefix, model / "mvs", workdir, steps, most)
    # Every fit is made to USABLE of the limit; the retry after a kill fills less (ADR-0020).
    again = params.get("tighter_plan") is True
    limit = most / 1e9 * (memory.USABLE_TIGHT / memory.USABLE if again else 1.0)
    pictures = sum(w * h for w, h in photo_sizes)
    _check_pictures(photo_sizes, limit)
    step(
        "InterfaceCOLMAP", "-i", w, "-o", f"{mvs}/scene.mvs", "--image-folder", f"{w}/images",
        drivers={"photos": len(photo_sizes), "picture_pixels": pictures},
    )  # fmt: skip
    said = _densify(step, mvs, photo_sizes, settings, limit)
    said |= _reconstruct(step, model / "mvs", mvs, limit)
    faces = _count(model / "mvs" / "scene_dense_mesh.ply", "face")
    smaller, fewer_faces = _fewer_faces(step, model / "mvs", mvs, photo_sizes, limit)
    said |= fewer_faces
    use_look(model)
    textured = {"faces": fewer_faces.get("faces", faces), "picture_pixels": pictures}
    step(
        "TextureMesh", f"{mvs}/scene_dense.mvs", "-m", f"{mvs}/scene_dense_mesh.ply",
        "-o", f"{mvs}/scene_textured.mvs", "--export-type", "glb", *smaller, "-w", mvs,
        drivers=textured,
    )  # fmt: skip
    made["mesh_dense_stats"] = workdir / "mesh_dense.json"
    made["mesh_dense_stats"].write_text(json.dumps(_stats(said, steps, again)))
    # OpenMVS writes the GLB y-up like the Studio's, with its texture beside it: embedded here.
    scene = trimesh.load(model / "mvs" / "scene_textured.glb")
    out = workdir / "mesh_dense.glb"
    scene.export(out)
    made["mesh_dense_glb"] = out
    dense = model / "mvs" / "scene_dense.ply"
    if dense.is_file():
        try:
            pointcloud.canonical(dense, workdir / "points.ply")
        except pointcloud.PointCloudError as exc:  # the mesh stands without it
            log.warning("no point cloud: %s", exc)
        else:
            made["points_ply"] = workdir / "points.ply"
    return made


__all__ = ["run"]
