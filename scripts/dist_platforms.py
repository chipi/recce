"""Everything a render node needs, per platform, so a node downloads nothing from outside its
Studio (owner, 2026-12-24): a standalone Python (python-build-standalone, checked against its
release's SHA256SUMS) and the wheels of every package Recce imports, checked against uv.lock's
hashes where the lock has them.

    uv run python scripts/dist_platforms.py dist/agent [--platform linux-x86_64 ...]
    uv run python scripts/dist_platforms.py dist/server --package server

`--package server` takes only what a Recce server imports (SERVER_ROOTS and what they need):
nothing that renders.

Writes, per platform: `python-<p>.tar.gz`, `wheels-<p>.tar` and `platform-<p>.env` (KEY=VALUE lines
the installer reads: file names, sha256s, what was skipped). On x86-64 Linux Open3D's CPU build
replaces the CUDA one
(401 MB against 105 MB; Recce's Open3D use is on the CPU). A package with no wheel for a platform
(pycolmap on ARM Linux) is skipped and named; the agent offers only the stages it can run. Needs pip
once, as a tool: `uv run --no-project --with pip`.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import tarfile
import tomllib
from pathlib import Path

import httpx
from packaging.markers import Marker
from packaging.utils import canonicalize_name

PYTHON = "3.12.16"
PBS_RELEASE = "20261211"
PBS = "https://github.com/astral-sh/python-build-standalone/releases/download/" + PBS_RELEASE


def _manylinux(arch: str) -> list[str]:
    # pip takes each compatible tag literally: every glibc from 2.17 to 2.35, and the old aliases.
    old = {"x86_64": ["manylinux2014_x86_64", "manylinux2010_x86_64", "manylinux1_x86_64"],
           "aarch64": ["manylinux2014_aarch64"]}[arch]  # fmt: skip
    return [f"manylinux_2_{v}_{arch}" for v in range(35, 16, -1)] + old


_MACOS = [f"macosx_{v}_0_{a}" for v in range(27, 10, -1) for a in ("arm64", "universal2")] + [
    f"macosx_10_{v}_universal2" for v in range(15, 8, -1)
]

PLATFORMS = {
    # name: (python-build-standalone triple, pip --platform tags, marker environment)
    "linux-x86_64": ("x86_64-unknown-linux-gnu", _manylinux("x86_64"),
                     {"sys_platform": "linux", "platform_system": "Linux",
                      "platform_machine": "x86_64", "os_name": "posix"}),
    "linux-aarch64": ("aarch64-unknown-linux-gnu", _manylinux("aarch64"),
                      {"sys_platform": "linux", "platform_system": "Linux",
                       "platform_machine": "aarch64", "os_name": "posix"}),
    "macos-arm64": ("aarch64-apple-darwin", _MACOS,
                    {"sys_platform": "darwin", "platform_system": "Darwin",
                     "platform_machine": "arm64", "os_name": "posix"}),
}  # fmt: skip
# Open3D's requirements serve its notebook and web viewers, which Recce never uses, but
# `import open3d` imports those viewers (plotly at least), so nothing is left out below it.
LEAVE_OUT_BELOW: dict[str, set[str]] = {}
REPLACE = {("linux-x86_64", "open3d"): "open3d-cpu"}
# What a Recce server imports of Recce's dependencies; tests/server/test_server_package.py holds
# this list to what it does import.
SERVER_ROOTS = frozenset(
    {"cryptography", "fastapi", "httpx", "numpy", "pi-heif", "pillow", "pydantic", "uvicorn"}
)


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def closure(lock: dict, env: dict[str, str], roots: frozenset[str] | None = None) -> dict[str, str]:
    """Every package Recce needs on a platform, from uv.lock: name to locked version. With
    `roots`, those of Recce's own dependencies and what they need."""
    base = {"python_version": "3.12", "python_full_version": PYTHON,
            "implementation_name": "cpython", "platform_python_implementation": "CPython",
            "extra": ""} | env  # fmt: skip
    packages = {canonicalize_name(p["name"]): p for p in lock["package"]}
    need: dict[str, str] = {}
    todo = ["recon"]
    while todo:
        name = todo.pop()
        keep = roots if name == "recon" and roots else LEAVE_OUT_BELOW.get(name)
        for dep in packages[name].get("dependencies", []):
            if dep.get("marker") and not Marker(dep["marker"]).evaluate(base):
                continue
            dep_name = canonicalize_name(dep["name"])
            if (keep is not None and dep_name not in keep) or dep_name in need:
                continue
            need[dep_name] = packages[dep_name]["version"]
            todo.append(dep_name)
    return need


def lock_hashes(lock: dict) -> dict[tuple[str, str], set[str]]:
    """uv.lock's sha256s per (name, version): every wheel and sdist it knows."""
    out: dict[tuple[str, str], set[str]] = {}
    for p in lock["package"]:
        files = [*p.get("wheels", []), *([p["sdist"]] if "sdist" in p else [])]
        out[(canonicalize_name(p["name"]), p["version"])] = {
            f["hash"].removeprefix("sha256:") for f in files if "hash" in f
        }
    return out


def fetch(url: str, target: Path) -> None:
    if target.exists():
        return
    part = target.with_suffix(target.suffix + ".part")
    with httpx.stream("GET", url, follow_redirects=True, timeout=120) as r:
        r.raise_for_status()
        with part.open("wb") as f:
            for chunk in r.iter_bytes(1 << 20):
                f.write(chunk)
    part.replace(target)


def python_for(triple: str, out: Path, sums: dict[str, str]) -> Path:
    name = f"cpython-{PYTHON}+{PBS_RELEASE}-{triple}-install_only_stripped.tar.gz"
    target = out / f"python-{triple}.tar.gz"
    fetch(f"{PBS}/{name.replace('+', '%2B')}", target)
    if sums.get(name) != sha256(target):
        target.unlink()
        raise SystemExit(f"{name}: sha256 differs from the release's SHA256SUMS")
    return target


def wheels_for(platform: str, tags: list[str], need: dict[str, str], hashes, work: Path):
    house = work / f"wheels-{platform}"
    house.mkdir(parents=True, exist_ok=True)
    got, skipped = {}, []
    for name, version in sorted(need.items()):
        dist = REPLACE.get((platform, name), name)
        cmd = [sys.executable, "-m", "pip", "download", "--quiet", "--no-deps",
               "--only-binary=:all:", "--python-version", "3.12", "--implementation", "cp",
               "--dest", str(house), f"{dist}=={version}"]  # fmt: skip
        for tag in tags:
            cmd += ["--platform", tag]
        before = set(house.iterdir())
        if subprocess.run(cmd, capture_output=True, text=True).returncode != 0:  # noqa: S603
            skipped.append(name)
            continue
        new = (set(house.iterdir()) - before) or {
            p for p in house.iterdir() if canonicalize_name(p.name.split("-")[0]) == dist
        }
        (wheel,) = new
        digest = sha256(wheel)
        known = hashes.get((dist, version))
        if known is not None and digest not in known:
            raise SystemExit(f"{wheel.name}: sha256 not in uv.lock")
        got[wheel.name] = digest
    return house, got, skipped


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("out", type=Path)
    ap.add_argument("--platform", action="append", choices=sorted(PLATFORMS))
    ap.add_argument("--lock", type=Path, default=Path(__file__).parents[1] / "uv.lock")
    ap.add_argument(
        "--cache", type=Path, help="downloads kept between builds (default: <out>/../.cache)"
    )
    ap.add_argument("--package", choices=("agent", "server"), default="agent")
    args = ap.parse_args(argv)
    roots = SERVER_ROOTS if args.package == "server" else None
    out = args.out
    work = args.cache or out.parent / ".cache"
    work.mkdir(parents=True, exist_ok=True)
    lock = tomllib.loads(args.lock.read_text())
    hashes = lock_hashes(lock)
    sums_path = work / "SHA256SUMS"
    fetch(f"{PBS}/SHA256SUMS", sums_path)
    sums = {line.split()[1]: line.split()[0] for line in sums_path.read_text().splitlines() if line}
    report = {}
    for platform in args.platform or sorted(PLATFORMS):
        triple, tags, env = PLATFORMS[platform]
        need = closure(lock, env, roots)
        py = python_for(triple, work, sums)
        house, wheels, skipped = wheels_for(platform, tags, need, hashes, work)
        if skipped and roots:
            raise SystemExit(f"a server cannot do without {', '.join(skipped)} on {platform}")
        req = out / f"requirements-{platform}.txt"
        req.write_text("".join(f"{w} --hash=sha256:{h}\n" for w, h in sorted(wheels.items())))
        tar_path = out / f"wheels-{platform}.tar"
        with tarfile.open(tar_path, "w") as tar:
            for w in sorted(wheels):
                tar.add(house / w, arcname=w)
        py_out = out / f"python-{platform}.tar.gz"
        py_out.write_bytes(py.read_bytes())
        lines = {
            "PYTHON": py_out.name, "PYTHON_SHA256": sha256(py_out),
            "WHEELS": tar_path.name, "WHEELS_SHA256": sha256(tar_path),
            "REQUIREMENTS": req.name, "REQUIREMENTS_SHA256": sha256(req),
            "SKIPPED": ",".join(skipped),
        }  # fmt: skip
        (out / f"platform-{platform}.env").write_text(
            "".join(f"{k}={v}\n" for k, v in lines.items())
        )
        size = (py_out.stat().st_size + tar_path.stat().st_size) / 1e6
        report[platform] = {"packages": len(wheels), "skipped": skipped, "mb": round(size)}
    print(json.dumps(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
