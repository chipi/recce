"""mesh/openmvs: a dense, textured mesh from the photographs by OpenMVS (AGPL, external process).

Inputs: `sfm_tar`; the geometry is made from its matching photographs, the texture from its look
photographs when it has them. Params: `resolution_level` (1: densify at half size) and
`max_resolution` (else the model's). Output `mesh_dense_glb` (the texture embedded) and, where
OpenMVS left one, `points_ply`: the dense point cloud the mesh was built from, z up in the model's
frame (the GLB is that frame turned y up, as glTF asks). With `crop_to_subject` "on" the stage's
own step, CutMesh, runs between ReconstructMesh and TextureMesh and takes out what lies outside the
volume the cameras look at (recon.stages.mesh_cut, ADR-0028); `mesh_dense_stats` says what left
under `cut`. The point cloud is not cut.
Each OpenMVS step has its own need in memory (recon.stages.memory), and where one has a lever the
stage gives up detail to fit the node:
smaller depth maps for DensifyPointCloud, points further apart for ReconstructMesh, fewer triangles
for TextureMesh. `mesh_dense_stats` says what was given up and what each step needed. A failure
names the OpenMVS step, and every step's drivers, limit, peak and time are recorded. Each finished
step leaves a mark of its arguments and outputs in the step folder, which the node keeps after a
failure: a retry skips the steps whose arguments and outputs are the same (ADR-0023). After a kill
for memory the server may ask for a tighter plan (`tighter_plan`, ADR-0020). OpenMVS runs as
programs of the node's tools folder or PATH, or from its container image (`recce/openmvs:develop`),
never imported (docs/LICENSING.md); `mesh_dense_stats` names it under `tool`, and a step is reused
only for the same one (ADR-0046). The desk took about 5 minutes on the test machine (overnight
plan, phase 4):
sharp where photographs agree, holes on blank surfaces.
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

import numpy as np
import trimesh
from PIL import Image
from scipy.spatial import cKDTree

from recon import pointcloud, sfm
from recon.agent.capabilities import OPENMVS_IMAGE, made_by, tool_path, total_memory_gb

from . import external, memory, mesh_cut
from .sfm_colmap import sizes, unpack, use_look

log = logging.getLogger("recon.stages")

# In the image, the programs and the libraries they load (OpenMVS's and vcpkg's).
_IMAGE_BIN = "/usr/local/openmvs/bin/OpenMVS"
_IMAGE_LIBS = "/usr/local/openmvs/lib/OpenMVS:/build/vcpkg_installed/x64-linux/lib"
# What a container leaves the rest of the machine: this much, or this share if it is more.
_SPARE_GB, _SPARE_SHARE = 2.0, 0.1
# The model's z up turned to glTF's y up (recon.surface has the same, and imports Open3D).
_Y_UP = np.array([[1, 0, 0, 0], [0, 0, 1, 0], [0, -1, 0, 0], [0, 0, 0, 1]], dtype=float)
# What OpenMVS says of itself as each of its programs starts.
_BANNER = re.compile(r"OpenMVS \S+ v(\d{1,4}\.\d{1,4}(?:\.\d{1,4})?)")
# What ReconstructMesh leaves, what CutMesh makes of it, and what it says it left out.
_MESH, _CUT_MESH, _CUT_SAID = "scene_dense_mesh.ply", "scene_dense_mesh_cut.ply", "mesh_cut.json"
# What TextureMesh is told to leave off in a release, by version; other builds keep their defaults.
# 2.4.0's seam levelling paints black patches, on macOS and Linux. Its TextureMesh alone on one mesh
# of 30 photographs, the share of the used texture that is pure black (measured 2026-12-31):
# defaults 0.47, local off 0.47, global off 0.26, both off 0.002. Recce's image, built from newer
# source, gives 0.001 with its defaults.
_TEXTURE_OFF = {"2.4.0": ("--global-seam-leveling", "--local-seam-leveling")}
_SEAMS_WHY = (
    "This release paints black patches with seam levelling. Without it, patches of the texture may"
    " differ a little in brightness at their borders."
)
# OpenMVS fills what it does not use of a texture with this colour (--empty-color 16744231).
_EMPTY_COLOUR = (255, 127, 39)
_MOST_BLACK = 0.1
_SAMPLE_SIDE = 1024
_BLACK_PATCHES = "the texture has black patches"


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


def _reconstruct(
    step: Callable[..., None], folder: Path, mvs: str, depth_pixels: int, limit: float
) -> dict:
    """ReconstructMesh, its points further apart where the dense cloud is too large for the finest
    distance. Returns what was given up. The distance is always passed: the builds' own default is
    not for this file to assume."""
    points = _count(folder / "scene_dense.ply", "vertex")
    default = memory.RECONSTRUCT_AT_DISTANCE[0][0]
    distance = memory.point_distance(limit, points, depth_pixels) if limit else default
    if distance is None:
        widest = memory.RECONSTRUCT_AT_DISTANCE[-1][0]
        need = memory.reconstruct_gb(points, widest, depth_pixels) / memory.USABLE
        raise memory.StageMemoryError(
            f"OpenMVS ReconstructMesh: {points:,} dense points need about {need:.1f} GB even"
            f" {widest:g} px apart, and it may use {limit:.1f} GB here",
            step="ReconstructMesh",
            limit_bytes=limit * 1e9,
            need_gb=need,
        )
    step(
        "ReconstructMesh", f"{mvs}/scene_dense.mvs", "--min-point-distance", f"{distance:g}",
        "-w", mvs,
        drivers={"dense_points": points, "min_point_distance": distance},
    )  # fmt: skip
    return {} if distance == default else {"min_point_distance": distance}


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


def _cut(step: Callable[..., None], model: Path, mvs: str, limit: float) -> tuple[str, dict]:
    """CutMesh, a step of the stage's own. Returns the mesh to texture and what was left out."""
    # A solved model always lists its photographs; without them there is nothing to judge by.
    if not (model / "sparse_txt" / "images.txt").is_file():
        log.warning("the model lists no cameras: the mesh is not cut")
        return _MESH, {}
    folder = model / "mvs"
    faces = _count(folder / _MESH, "face")
    need = memory.cut_gb(faces)
    if limit and need > memory.USABLE * limit:
        raise memory.StageMemoryError(
            f"mesh/openmvs CutMesh: {faces:,} triangles need about"
            f" {need / memory.USABLE:.1f} GB, and it may use {limit:.1f} GB here",
            step="CutMesh",
            limit_bytes=limit * 1e9,
            need_gb=need / memory.USABLE,
        )
    # The rule's numbers are part of the command: a step kept under another rule runs again.
    rule = ["--subject-radius", mesh_cut.SUBJECT_RADIUS]
    rule += ["--looking-angle", mesh_cut.LOOKING_ANGLE_DEG]
    rule += ["--looking-share", mesh_cut.LOOKING_SHARE, "--axes-spread", mesh_cut.AXES_SPREAD]

    def own() -> None:
        cameras, _ = sfm.model_cameras(model / "sparse_txt", 1)
        said = mesh_cut.cut(folder / _MESH, folder / _CUT_MESH, cameras)
        (folder / _CUT_SAID).write_text(json.dumps(said))

    step(
        "CutMesh", f"{mvs}/{_MESH}", "-o", f"{mvs}/{_CUT_MESH}", *map(str, rule),
        drivers={"faces": faces}, own=own,
    )  # fmt: skip
    return _CUT_MESH, json.loads((folder / _CUT_SAID).read_bytes())


def _fewer_faces(
    step: Callable[..., None], mesh: Path, mvs: str, sizes: list, limit: float
) -> tuple[list[str], dict]:
    """TextureMesh's arguments for a mesh that fits, and what was given up."""
    faces = _count(mesh, "face")
    most = memory.faces_that_fit(limit, sum(w * h for w, h in sizes))
    if not limit or faces <= most:
        return [], {}
    args, after = _FACE_LEVER(step, mvs, faces, most)
    return args, {"asked_faces": faces, "faces": after}


def _black_share(scene: trimesh.Scene) -> float:
    """The share of the textures' used pixels that are pure black, from a sample of each."""
    black = used = 0
    for geometry in scene.geometry.values():
        material = getattr(geometry.visual, "material", None)
        image = getattr(material, "baseColorTexture", None) or getattr(material, "image", None)
        if image is None:
            continue
        # Nearest, so that no colour is mixed from two: a tenth of the pixels tells a tenth.
        size = (min(image.width, _SAMPLE_SIDE), min(image.height, _SAMPLE_SIDE))
        sample = np.asarray(image.resize(size, Image.Resampling.NEAREST).convert("RGB"))
        filled = (sample != _EMPTY_COLOUR).any(axis=2)
        used += int(filled.sum())
        black += int((filled & (sample == 0).all(axis=2)).sum())
    return black / used if used else 0.0


def _say_black_patches(stats: dict, scene: trimesh.Scene) -> None:
    """Adds to the stage's warning where the texture it made is largely black."""
    if _black_share(scene) > _MOST_BLACK:
        before = [stats["warning"].rstrip(".")] if "warning" in stats else []
        stats["warning"] = "; ".join([*before, _BLACK_PATCHES]) + ("." if before else "")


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
    for one in steps:
        # Said on every pass, default or not, under a name that does not mean "reduced".
        if one["step"] == "ReconstructMesh" and "min_point_distance" in one["drivers"]:
            said["point_distance"] = one["drivers"]["min_point_distance"]
    peaks = {s["step"]: s["peak_bytes"] for s in steps if s["peak_bytes"]}
    share = memory.USABLE_TIGHT if again else memory.USABLE
    said["plan"] = {"usable_share": share, "after_out_of_memory": again}
    return said | {"steps": steps} | ({"step_peak_bytes": peaks} if peaks else {})


# Not part of what a step is reused for: depth maps are read by DensifyPointCloud alone, and each
# run names its log anew.
_SCRATCH = (".dmap", ".log")


def _files(folder: Path) -> dict[str, tuple[int, int]]:
    """The step folder's files as name -> (size, time written)."""
    found = {}
    for path in folder.iterdir():
        if path.is_file() and not path.is_symlink() and path.suffix not in _SCRATCH:
            stat = path.stat()
            found[path.name] = (stat.st_size, stat.st_mtime_ns)
    return found


def _done(mark: Path, command: list[str], tool: str | None) -> set[str] | None:
    """The files of a finished step, when the same build of OpenMVS ran this command and they are
    all as it left them."""
    try:
        said = json.loads(mark.read_bytes())
        files = said["files"]
        if said["args"] != command or said.get("tool") != tool or not files:
            return None
        for name, size in files.items():
            path = mark.parent / name
            if Path(name).name != name or path.is_symlink() or path.stat().st_size != size:
                return None
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return None
    return {mark.name, *files}


def _clear(folder: Path, but: set[str]) -> None:
    """What a killed step, or one that is to run again, left: OpenMVS would take it up."""
    for path in folder.iterdir():
        if path.name in but:
            continue
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
        else:
            path.unlink()


class _Marks:
    """The marks of the steps done in `folder`. A step is skipped where its mark was made by the
    same arguments (`w`, the model's path, is left out of them: a native node's differs by task)
    and the same build of OpenMVS (`tool`), and its files are as they were. From the first step
    that runs, all later ones run."""

    def __init__(self, folder: Path, w: str, tool: str | None) -> None:
        self.folder, self.w, self.tool = folder, w, tool
        self.number, self.kept, self.running = 0, set(), False
        self.mark, self.command, self.before = folder, [], {}

    def reuses(self, program: str, args: tuple[str, ...]) -> bool:
        """Whether the next step is done already; if not, the folder is made ready for it."""
        self.number += 1
        self.mark = self.folder / f"{external.DONE_PREFIX}{self.number}-{program}.json"
        w = self.w
        self.command = [
            f"{{w}}{a[len(w) :]}" if a == w or a.startswith(f"{w}/") else a for a in args
        ]  # fmt: skip
        if not self.running:
            if files := _done(self.mark, self.command, self.tool):
                self.kept.update(files)
                return True
            self.running = True
            _clear(self.folder, self.kept)
        self.mark.unlink(missing_ok=True)
        self.before = _files(self.folder)
        return False

    def finished(self) -> None:
        made = {n: s[0] for n, s in _files(self.folder).items() if self.before.get(n) != s}
        if made:
            said = {"args": self.command, "files": made, "tool": self.tool}
            self.mark.write_text(json.dumps(said))


def _check_ended(program: str, done, contained: bool, peak: int) -> None:
    # 125 is Docker's own: it could not start the container, as when the image is gone.
    if contained and done.returncode == 125 and tool_path("openmvs") is None:
        raise external.ToolMissingError("OpenMVS is not installed on this node")
    if done.returncode != 0:
        tail = (done.stderr or done.stdout or "")[-1500:]
        raise RuntimeError(
            f"OpenMVS {program} failed ({done.returncode}){external.held_said(peak)}: {tail}"
        )


def _note_reused(record: dict, noted: Path, steps: list[dict]) -> None:
    record.update(reused=True, ended="ok", seconds=0.0)
    steps.append(record)
    external.write_steps(noted, steps)
    log.info("mesh/openmvs %s: done by an earlier attempt, not run again", record["step"])


def _own_step(
    own: Callable[[], None], name: str, record: dict, noted: Path, steps: list[dict], limit: float
) -> None:
    """Runs a step of the stage's own, recorded as a program's run is."""
    external.check()
    steps.append(record)
    external.write_steps(noted, steps)
    began = time.monotonic()

    def ended(how: str) -> None:
        seconds = round(time.monotonic() - began, 1)
        record.update(ended=how, peak_bytes=int(_own_peak_bytes()) or None, seconds=seconds)
        external.write_steps(noted, steps)

    try:
        own()
    except MemoryError as exc:
        ended("oom")
        raise memory.StageMemoryError(
            f"mesh/openmvs {name}: out of memory", step=name, limit_bytes=limit
        ) from exc
    except Exception as exc:
        ended("failed")
        raise RuntimeError(f"mesh/openmvs {name} failed: {exc}") from exc
    ended("ok")


def _command(prefix: list[str], found: Path | None) -> tuple[str, list[str]]:
    """What goes before a program's name, and after its arguments. A native program is called by
    its full path and held to the node's threads; a container has `--cpus`."""
    if prefix:
        return f"{_IMAGE_BIN}/", []
    threads = os.environ.get("RECCE_THREADS", "")
    limited = ["--max-threads", threads] if threads.isdigit() else []
    return f"{found.parent}/" if found else "", limited


def _note_version(tool: dict, said: str | None) -> None:
    """A program on PATH says its version only in its own output."""
    if tool.get("version") is None and tool.get("source") == "path":
        if found := _BANNER.search(said or ""):
            tool["version"] = found[1]


def _stepper(
    prefix: list[str], folder: Path, noted: Path, steps: list[dict], limit: float, w: str,
    found: Path | None, tool: dict, build: str | None,
) -> Callable[..., None]:  # fmt: skip
    """Runs one OpenMVS program in `folder` under `limit` bytes. Each run is recorded in `steps`,
    and in `noted` as it goes, so that a step that is killed leaves what was known of it. A
    failure names the program. A step an earlier attempt finished is skipped (`_Marks`)."""
    bin_, limited = _command(prefix, found)
    marks = _Marks(folder, w, build)

    def step(
        program: str, *args: str, drivers: dict | None = None,
        own: Callable[[], None] | None = None,
    ) -> None:  # fmt: skip
        """`own`: the step is this process's work, not a program's."""
        record = {
            "step": program,
            "drivers": drivers or {},
            "limit_bytes": int(limit) or None,
            "peak_bytes": None,
            "seconds": None,
            "ended": "running",
            "reused": False,
        }
        if marks.reuses(program, args):
            _note_reused(record, noted, steps)
            return
        if own:
            _own_step(own, program, record, noted, steps, limit)
            marks.finished()
            return
        cmd, container = [*prefix, bin_ + program, *args, *limited], None
        if prefix:  # named, so that a cancelled task can remove it
            container = f"recce-openmvs-{uuid.uuid4().hex[:12]}"
            cmd[2:2] = ["--name", container]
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
        _note_version(tool, getattr(done, "stdout", ""))
        peak = getattr(done, "peak_bytes", 0)
        ended("ok" if done.returncode == 0 else "failed", peak)
        _check_ended(program, done, bool(prefix), peak)
        if peak:
            log.info("OpenMVS %s: its container held %.1f GB at its peak", program, peak / 1e9)
        marks.finished()

    return step


def _runner(model: Path) -> tuple[list[str], str]:
    """The command prefix that runs an OpenMVS program, empty for a native one, and the model's
    path as it sees it."""
    if (found := tool_path("openmvs")) is None:
        raise external.ToolMissingError("OpenMVS is not installed on this node")
    if str(found) != OPENMVS_IMAGE:
        return [], str(model)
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


def _turn_up(scene: trimesh.Scene, points: Path) -> None:
    """The GLB is made y up, as glTF asks. Recce's image writes it so and the released 2.4.0 in the
    model's own frame, under one version number, so the mesh is held against its cloud."""
    header = pointcloud.header(points)
    cloud = np.memmap(points, header.dtype, "r", header.offset, (header.count,))
    cloud = cloud[:: max(1, header.count // 200_000)]
    tree = cKDTree(np.column_stack([cloud["x"], cloud["y"], cloud["z"]]))
    # Where the nodes put them: a GLB may be turned by a matrix on its node.
    placed = (scene.graph[node] for node in scene.graph.nodes_geometry)
    corners = np.vstack(
        [trimesh.transform_points(scene.geometry[name].vertices, at) for at, name in placed]
    )
    corners = corners[:: max(1, len(corners) // 2000)]
    turned_back = trimesh.transform_points(corners, np.linalg.inv(_Y_UP))
    if np.median(tree.query(corners)[0]) < np.median(tree.query(turned_back)[0]):
        scene.apply_transform(_Y_UP)


def run(inputs: dict[str, Path], params: dict, workdir: Path) -> dict[str, Path]:
    model = unpack(inputs["sfm_tar"], workdir)
    # Only the agent's own kept steps are believed: never a mark the model's tar brought.
    shutil.rmtree(model / "mvs", ignore_errors=True)
    if (kept := workdir / external.RESUME_DIR).is_dir():
        kept.rename(model / "mvs")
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
    found = Path(OPENMVS_IMAGE) if prefix else tool_path("openmvs")
    tool, build = made_by("openmvs", found) if found else ({}, None)
    program = found if found and str(found) != OPENMVS_IMAGE else None
    step = _stepper(prefix, model / "mvs", workdir, steps, most, w, program, tool, build)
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
    depth_pixels = _depth_pixels(photo_sizes, settings, said.get("depth_side"))
    said |= _reconstruct(step, model / "mvs", mvs, depth_pixels, limit)
    mesh, cut = _MESH, {}
    if params.get("crop_to_subject") == "on":
        mesh, cut = _cut(step, model, mvs, limit)
    faces = _count(model / "mvs" / mesh, "face")
    smaller, fewer_faces = _fewer_faces(step, model / "mvs" / mesh, mvs, photo_sizes, limit)
    said |= fewer_faces
    use_look(model)
    textured = {"faces": fewer_faces.get("faces", faces), "picture_pixels": pictures}
    # Read here: a program on PATH has said its version by now.
    off = _TEXTURE_OFF.get(tool.get("version"), ())
    step(
        "TextureMesh", f"{mvs}/scene_dense.mvs", "-m", f"{mvs}/{mesh}",
        "-o", f"{mvs}/scene_textured.mvs", "--export-type", "glb", *smaller,
        *[arg for option in off for arg in (option, "0")], "-w", mvs,
        drivers=textured,
    )  # fmt: skip
    made["mesh_dense_stats"] = workdir / "mesh_dense.json"
    stats = _stats(said, steps, again) | ({"cut": cut} if cut else {})
    stats |= {"tool": tool} if tool else {}
    if off:
        stats["switched_off"] = {"options": list(off), "why": _SEAMS_WHY}
    dense = model / "mvs" / "scene_dense.ply"
    if dense.is_file():
        try:
            pointcloud.canonical(dense, workdir / "points.ply")
        except pointcloud.PointCloudError as exc:  # the mesh stands without it
            log.warning("no point cloud: %s", exc)
        else:
            made["points_ply"] = workdir / "points.ply"
    # OpenMVS leaves the texture beside the GLB: embedded here.
    scene = trimesh.load(model / "mvs" / "scene_textured.glb")
    if "points_ply" in made:
        _turn_up(scene, made["points_ply"])
    else:
        # Builds of one version differ in which way up they write, so nothing is turned on a
        # guess: the result says that it was not looked at.
        stats["up_checked"] = False
    _say_black_patches(stats, scene)
    made["mesh_dense_stats"].write_text(json.dumps(stats))
    out = workdir / "mesh_dense.glb"
    scene.export(out)
    made["mesh_dense_glb"] = out
    return made


__all__ = ["run"]
