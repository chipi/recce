"""What this machine can run, probed when the agent starts (RFC-0020, step 1).

The agent registers only the stages whose needs (`recon.stages.Needs`) the machine meets, and its
memory as the owner's cap when one is set, else what the machine has. Probing is cheap and has no
side effects: it reads the platform, counts memory, asks for a CUDA device and looks for external
tools on PATH or in the data cache's tools folder.
"""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

# Architecture names as Python reports them on each platform, folded to two.
_ARCH = {"x86_64": "x86_64", "amd64": "x86_64", "arm64": "arm64", "aarch64": "arm64"}

# External tools a stage may need, and where they are looked for besides PATH.
TOOLS = {
    "brush": ("brush_app", "brush/brush-app-aarch64-apple-darwin/brush_app"),
    "openmvs": ("DensifyPointCloud", "openmvs/bin/DensifyPointCloud"),
    "colmap": ("colmap", "colmap/bin/colmap"),
}
# OpenMVS may instead come as a container image on the node's own Docker engine.
OPENMVS_IMAGE = "recce/openmvs:develop"


def _tools_dir() -> Path:
    return Path(os.environ.get("RECCE_DATA_DIR", "~/.cache/recce")).expanduser() / "tools"


def _has_image(image: str) -> bool:
    exe = shutil.which("docker")
    if exe is None:
        return False
    try:
        out = subprocess.run(  # noqa: S603 - a fixed argument list, no shell
            [exe, "image", "inspect", image], capture_output=True, timeout=20
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return out.returncode == 0


def tool_path(name: str, tools_dir: Path | None = None) -> Path | None:
    """Where a tool's program is: PATH, then the tools folder; for OpenMVS also its image."""
    exe, cached = TOOLS[name]
    found = shutil.which(exe)
    if found:
        return Path(found)
    candidate = (tools_dir or _tools_dir()) / cached
    if candidate.is_file():
        return candidate
    if name == "openmvs" and _has_image(OPENMVS_IMAGE):
        return Path(OPENMVS_IMAGE)
    return None


@dataclass(frozen=True)
class Machine:
    os: str  # linux, darwin, windows
    arch: str  # x86_64, arm64
    cores: int
    memory_gb: float  # what this agent may use: the owner's cap, else the machine's total
    backends: tuple[str, ...]  # cpu, and cuda or mps where present
    tools: tuple[str, ...] = field(default=())


def total_memory_gb() -> float:
    """The machine's physical memory, in GB (10^9 bytes); 0 when it cannot be read."""
    try:
        if hasattr(os, "sysconf") and "SC_PHYS_PAGES" in os.sysconf_names:
            return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 1e9
    except (OSError, ValueError):
        pass
    if platform.system() == "Windows":
        import ctypes

        class _Status(ctypes.Structure):
            _fields_ = [
                ("length", ctypes.c_ulong),
                ("load", ctypes.c_ulong),
                ("total", ctypes.c_ulonglong),
                ("avail", ctypes.c_ulonglong),
                ("total_page", ctypes.c_ulonglong),
                ("avail_page", ctypes.c_ulonglong),
                ("total_virtual", ctypes.c_ulonglong),
                ("avail_virtual", ctypes.c_ulonglong),
                ("extended", ctypes.c_ulonglong),
            ]

        status = _Status()
        status.length = ctypes.sizeof(_Status)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):  # type: ignore[attr-defined]
            return status.total / 1e9
    return 0.0


def _has_cuda() -> bool:
    """A CUDA device answers `nvidia-smi -L`; the libraries a stage needs are its own concern."""
    exe = shutil.which("nvidia-smi")
    if exe is None:
        return False
    try:
        out = subprocess.run(  # noqa: S603 - a fixed argument list, no shell
            [exe, "-L"], capture_output=True, text=True, timeout=10
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return out.returncode == 0 and "GPU" in out.stdout


def backends(system: str, arch: str) -> tuple[str, ...]:
    found = ["cpu"]
    if _has_cuda():
        found.append("cuda")
    if system == "darwin" and arch == "arm64":
        found.append("mps")
    return tuple(found)


def _has_pycolmap() -> bool:
    """pycolmap has no wheel for every platform (none for ARM Linux)."""
    try:
        import pycolmap  # noqa: F401
    except ImportError:
        return False
    return True


def _has_open3d() -> bool:
    """Open3D imports its viewers on import, so a missing dependency of theirs breaks it all."""
    try:
        import open3d  # noqa: F401
    except ImportError:
        return False
    return True


def find_tools(tools_dir: Path) -> tuple[str, ...]:
    found = [n for n in TOOLS if tool_path(n, tools_dir) is not None]
    if _has_pycolmap():
        found.append("pycolmap")
    if _has_open3d():
        found.append("open3d")
    return tuple(sorted(found))


def probe(memory_cap_gb: float | None = None, tools_dir: Path | None = None) -> Machine:
    system = platform.system().lower()
    arch = _ARCH.get(platform.machine().lower(), platform.machine().lower())
    total = total_memory_gb()
    memory = min(total, memory_cap_gb) if memory_cap_gb and total else (memory_cap_gb or total)
    return Machine(
        os=system,
        arch=arch,
        cores=os.cpu_count() or 1,
        memory_gb=round(memory, 1),
        backends=backends(system, arch),
        tools=find_tools(tools_dir or _tools_dir()),
    )
