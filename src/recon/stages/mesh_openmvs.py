"""mesh/openmvs: a dense, textured mesh from the photographs by OpenMVS (AGPL, external process).

Inputs: `sfm_tar`; the geometry is made from its matching photographs, the texture from its look
photographs when it has them. Params: `resolution_level` (1: densify at half size) and
`max_resolution` (else the model's). Output `mesh_dense_glb` (the texture embedded) and, where
OpenMVS left one, `points_ply`: the dense point cloud the mesh was built from, z up in the model's
frame (the GLB is that frame turned y up, as glTF asks). OpenMVS runs as
programs on PATH or from the node's container image (`recce/openmvs:develop`), never imported
(docs/LICENSING.md). The desk took about 5 minutes on the X3 (overnight plan, phase 4): sharp where
photographs agree, holes on blank surfaces.
"""

from __future__ import annotations

import logging
import os
import shutil
import sys
import uuid
from pathlib import Path

import trimesh

from recon import pointcloud
from recon.agent.capabilities import OPENMVS_IMAGE, tool_path, total_memory_gb

from . import external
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
    if allowed := _container_gb():
        # This process's peak memory counts against the same cap; the container gets the rest.
        rest = max(1e9, allowed * 1e9 - _own_peak_bytes())
        cap = f"{int(rest)}b"
        limits += ["--memory", cap, "--memory-swap", cap]
    if os.environ.get("RECCE_THREADS"):
        limits += ["--cpus", os.environ["RECCE_THREADS"]]
    prefix = [
        "docker", "run", "--rm", "--user", uid, *limits,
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
    bin_ = f"{_IMAGE_BIN}/" if prefix else ""
    mvs = f"{w}/mvs"
    settings = sizes(model, "mesh_dense") | params
    level = str(int(settings.get("resolution_level", 1)))
    # OpenMVS has a cap of its own (2,560 px), which would apply at level 0.
    cap = settings.get("max_resolution")
    capped = [] if cap is None else ["--max-resolution", str(int(cap))]
    steps = [
        ["InterfaceCOLMAP", "-i", w, "-o", f"{mvs}/scene.mvs", "--image-folder", f"{w}/images"],
        ["DensifyPointCloud", f"{mvs}/scene.mvs", "--resolution-level", level, *capped, "-w", mvs],
        ["ReconstructMesh", f"{mvs}/scene_dense.mvs", "-w", mvs],
        ["TextureMesh", f"{mvs}/scene_dense.mvs", "-m", f"{mvs}/scene_dense_mesh.ply",
         "-o", f"{mvs}/scene_textured.mvs", "--export-type", "glb", "-w", mvs],
    ]  # fmt: skip
    if not prefix:  # native programs read sparse/ as text from sparse_txt
        shutil.rmtree(model / "sparse")
        shutil.copytree(model / "sparse_txt", model / "sparse")
    for argv in steps:
        if argv[0] == "TextureMesh":
            use_look(model)
        cmd, container = [*prefix, bin_ + argv[0], *argv[1:]], None
        if prefix:  # named, so that a cancelled task can remove it
            container = f"recce-openmvs-{uuid.uuid4().hex[:12]}"
            cmd[2:2] = ["--name", container]
        done = external.run(cmd, model / "mvs", container)
        if done.returncode != 0:
            tail = (done.stderr or done.stdout or "")[-1500:]
            raise RuntimeError(f"OpenMVS {argv[0]} failed ({done.returncode}): {tail}")
    # OpenMVS writes the GLB y-up like the Studio's, with its texture beside it: embedded here.
    scene = trimesh.load(model / "mvs" / "scene_textured.glb")
    out = workdir / "mesh_dense.glb"
    scene.export(out)
    made = {"mesh_dense_glb": out}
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
