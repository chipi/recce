"""Makes a first shape of a solved set by each method and measures what each costs.

A: recon.rough (today's rough surface). B: COLMAP's Poisson meshing on the same points.
C: OpenMVS densify at a coarse level and reconstruct with points far apart.
E: OpenMVS ReconstructMesh on the sparse points, no densify.
Each method runs as a process or container of its own: wall time, CPU and peak memory are its.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tarfile
import threading
import time
import uuid
from pathlib import Path

import numpy as np

IMAGE = "recce/openmvs:develop"
BIN = "/usr/local/openmvs/bin/OpenMVS/"
LIBS = "/usr/local/openmvs/lib/OpenMVS:/build/vcpkg_installed/x64-linux/lib"
CGROUP = "/sys/fs/cgroup/system.slice/docker-{}.scope/"

# name -> (DensifyPointCloud arguments, ReconstructMesh --min-point-distance)
DENSE = {
    "C-level4": (["--resolution-level", "4", "--min-resolution", "320"], "6"),
    "C-level3-nogeo": (["--resolution-level", "3", "--geometric-iters", "0"], "6"),
    "C-level3": (["--resolution-level", "3"], "6"),
    "C-level2": (["--resolution-level", "2"], "4"),
}


def measured(command: list[str], log: Path) -> dict:
    """Runs a program and says its wall time, CPU use and peak memory (Linux and macOS)."""
    began = time.monotonic()
    with log.open("ab") as out:
        child = subprocess.Popen(command, stdout=out, stderr=out)  # noqa: S603
        _, status, used = os.wait4(child.pid, 0)
    child.returncode = os.waitstatus_to_exitcode(status)
    seconds = time.monotonic() - began
    if child.returncode:
        raise RuntimeError(f"exit {child.returncode}, see {log}")
    unit = 1 if sys.platform == "darwin" else 1024
    return {
        "seconds": round(seconds, 2),
        "cores": round((used.ru_utime + used.ru_stime) / seconds, 1),
        "peak_gb": round(used.ru_maxrss * unit / 1e9, 2),
    }


class Docker:
    """OpenMVS in its image, held as the dense stage holds it, on one Docker context."""

    def __init__(self, context: str, model: Path, threads: int, memory_gb: int) -> None:
        self.docker = ["docker", "--context", context]
        self.model, self.threads, self.memory_gb = model, threads, memory_gb

    def run(self, folder: Path, program: str, args: list[str], log: Path) -> dict:
        name = f"recce-quickshape-{uuid.uuid4().hex[:12]}"
        command = [
            *self.docker, "run", "--name", name,
            "--user", f"{os.getuid()}:{os.getgid()}",
            "--cpus", str(self.threads),
            "--memory", f"{self.memory_gb}g", "--memory-swap", f"{self.memory_gb}g",
            "--network", "none", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
            "-e", f"LD_LIBRARY_PATH={LIBS}",
            "-v", f"{self.model}:/w:ro", "-v", f"{self.model / 'sparse_txt'}:/w/sparse:ro",
            "-v", f"{folder}:/w/mvs", "-w", "/w/mvs", IMAGE,
            BIN + program, *args,
        ]  # fmt: skip
        seen = {"peak": 0, "cpu_us": 0}
        stop = threading.Event()

        def watch() -> None:
            ident = ""
            while not stop.wait(0.2):
                if not ident:
                    said = subprocess.run(  # noqa: S603
                        [*self.docker, "inspect", "--format", "{{.Id}}", name],
                        capture_output=True, text=True,
                    )  # fmt: skip
                    ident = said.stdout.strip()
                    continue
                cgroup = Path(CGROUP.format(ident))
                try:
                    seen["peak"] = max(seen["peak"], int((cgroup / "memory.peak").read_text()))
                    stat = (cgroup / "cpu.stat").read_text().split()
                    seen["cpu_us"] = int(stat[stat.index("usage_usec") + 1])
                except (OSError, ValueError):
                    pass

        watcher = threading.Thread(target=watch)
        watcher.start()
        began = time.monotonic()
        try:
            with log.open("ab") as out:
                subprocess.run(command, stdout=out, stderr=out, check=True)  # noqa: S603
            seconds = time.monotonic() - began
        finally:
            stop.set()
            watcher.join()
            subprocess.run([*self.docker, "rm", "-f", name], capture_output=True)  # noqa: S603
        return {
            "seconds": round(seconds, 2),
            "cores": round(seen["cpu_us"] / 1e6 / seconds, 1) if seen["cpu_us"] else None,
            "peak_gb": round(seen["peak"] / 1e9, 2) if seen["peak"] else None,
        }


def cloud_with_normals(model: Path, out: Path) -> None:
    """The points rough.py keeps, with its normals (turned towards the cameras), as a PLY."""
    import open3d as o3d

    from recon import rough

    tracks = rough.tracks_of(model)
    kept = rough._kept(tracks)
    points = tracks.points[kept]
    counts = tracks.start[kept + 1] - tracks.start[kept]
    ray = tracks.centres[rough._taken(tracks, kept)] - np.repeat(points, counts, axis=0)
    ray /= np.maximum(np.linalg.norm(ray, axis=1, keepdims=True), 1e-12)
    toward = np.add.reduceat(ray, np.concatenate([[0], np.cumsum(counts)[:-1]]), axis=0)
    cloud = o3d.geometry.PointCloud(o3d.utility.Vector3dVector(points))
    cloud.estimate_normals(o3d.geometry.KDTreeSearchParamKNN(24))
    normals = np.asarray(cloud.normals).copy()
    normals[(normals * toward).sum(axis=1) < 0] *= -1
    cloud.normals = o3d.utility.Vector3dVector(normals)
    cloud.colors = o3d.utility.Vector3dVector(tracks.colours[kept] / 255)
    o3d.io.write_point_cloud(str(out), cloud)


def poisson(cloud: Path, out: Path, depth: int, trim: float, threads: int) -> None:
    import pycolmap

    options = pycolmap.PoissonMeshingOptions()
    options.depth, options.trim, options.num_threads = depth, trim, threads
    pycolmap.poisson_meshing(cloud, out, options)
    if not out.is_file():
        raise SystemExit("no mesh")


def openmvs(docker: Docker, out: Path, names: list[str], log: Path, done) -> None:
    base = out / "mvs-interface"
    base.mkdir(exist_ok=True)
    threads = ["--max-threads", str(docker.threads)]
    interface = docker.run(
        base, "InterfaceCOLMAP",
        ["-i", "/w", "-o", "/w/mvs/scene.mvs", "--image-folder", "/w/images"], log,
    )  # fmt: skip
    for name in names:
        folder = out / f"mvs-{name}"
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir()
        shutil.copy(base / "scene.mvs", folder)
        steps, apart, scene = {}, [], "scene"
        if name in DENSE:
            densify, distance = DENSE[name]
            steps["DensifyPointCloud"] = docker.run(
                folder, "DensifyPointCloud",
                ["/w/mvs/scene.mvs", *densify, "--max-resolution", "3200", *threads,
                 "-w", "/w/mvs"], log,
            )  # fmt: skip
            apart, scene = ["--min-point-distance", distance], "scene_dense"
        steps["ReconstructMesh"] = docker.run(
            folder, "ReconstructMesh",
            [f"/w/mvs/{scene}.mvs", *apart, *threads, "-w", "/w/mvs"], log,
        )  # fmt: skip
        parts = [interface, *steps.values()]
        cost = {
            "seconds": round(sum(p["seconds"] for p in parts), 2),
            "cores": next(iter(steps.values()))["cores"],
            "peak_gb": max((p["peak_gb"] or 0) for p in parts),
            "steps": {"InterfaceCOLMAP": interface, **steps},
        }
        done(name, cost, folder / f"{scene}_mesh.ply")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("tar", type=Path, help="the sfm stage's sfm.tar")
    ap.add_argument("out", type=Path)
    ap.add_argument("--threads", type=int, default=12)
    ap.add_argument("--memory-gb", type=int, default=32)
    ap.add_argument("--docker-context", help="without it, C and E are not run")
    ap.add_argument("--only", help="comma-separated method names")
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    if not (args.out / "undistorted").is_dir():
        with tarfile.open(args.tar) as tar:
            tar.extractall(args.out, filter="data")
    model = (args.out / "undistorted").resolve()
    record = args.out / "methods.json"
    found = json.loads(record.read_text()) if record.is_file() else {}
    only = set(args.only.split(",")) if args.only else None
    log = args.out / "methods.log"

    def done(name: str, cost: dict, mesh: Path) -> None:
        found[name] = cost | {"mesh": str(mesh)}
        record.write_text(json.dumps(found, indent=1))
        print(name, cost, flush=True)

    def wanted(name: str) -> bool:
        return only is None or name in only

    me = [sys.executable, __file__]
    if wanted("A-rough"):
        mesh = args.out / "A-rough.ply"
        command = [sys.executable, "-m", "recon.rough", str(model / "sparse"), str(mesh)]
        done("A-rough", measured(command, log), mesh)
    cloud = args.out / "cloud.ply"
    for name, depth, trim in (("B-poisson-d9", 9, 7.0), ("B-poisson-default", 13, 10.0)):
        if not wanted(name):
            continue
        prepare = measured([*me, "--cloud", str(model / "sparse"), str(cloud)], log)
        mesh = args.out / f"{name}.ply"
        command = [*me, "--poisson", str(cloud), str(mesh), str(depth), str(trim)]
        cost = measured([*command, str(args.threads)], log)
        cost["seconds"] = round(cost["seconds"] + prepare["seconds"], 2)
        cost["peak_gb"] = max(cost["peak_gb"], prepare["peak_gb"])
        done(name, cost, mesh)

    names = [n for n in ("E-sparse-delaunay", *DENSE) if wanted(n)]
    if args.docker_context and names:
        (model / "mvs").mkdir(exist_ok=True)  # the mount point, as the dense stage makes it
        docker = Docker(args.docker_context, model, args.threads, args.memory_gb)
        openmvs(docker, args.out.resolve(), names, log, done)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--cloud"]:
        cloud_with_normals(Path(sys.argv[2]), Path(sys.argv[3]))
    elif sys.argv[1:2] == ["--poisson"]:
        cloud, out, depth, trim, threads = sys.argv[2:7]
        poisson(Path(cloud), Path(out), int(depth), float(trim), int(threads))
    else:
        main()
