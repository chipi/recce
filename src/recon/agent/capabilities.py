"""What this machine can run, probed when the agent starts (RFC-0020, step 1).

The agent registers only the stages whose needs (`recon.stages.Needs`) the machine meets, and its
memory as the owner's cap when one is set, else what the machine has. Probing is cheap and has no
side effects: it reads the platform, counts memory, asks for a CUDA device and looks for external
tools in the folder RECCE_TOOLS_DIR names, on PATH or in the data cache's tools folder. What a
laptop is doing just now (its power source, its free memory) is read here too, and what it may give
by default (ADR-0039).
"""

from __future__ import annotations

import json
import logging
import os
import platform
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import NamedTuple

log = logging.getLogger("recon.agent")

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


# Where downloaded programs are installed, as <folder>/<program>/<version>/.
TOOLS_DIR_VARIABLE = "RECCE_TOOLS_DIR"
INSTALLED_FILE = "installed.json"


class Installed(NamedTuple):
    folder: Path  # of the programs
    version: str
    archive: str  # the sha256 of what was unpacked; "" where it is not said


def _install_in(folder: Path, name: str) -> Installed | None:
    """The install in `folder`, from the record the installer writes last: its files, by path
    inside the folder. The programs' folder is where the one looked for is among them."""
    try:
        said = json.loads((folder / INSTALLED_FILE).read_bytes())
        version = said["version"]
        listed = [Path(p) for p in said["files"]]
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return None
    if not isinstance(version, str) or not version:
        return None
    for path in listed:
        if path.name != TOOLS[name][0] or path.is_absolute() or ".." in path.parts:
            continue
        if (folder / path).is_file():
            return Installed((folder / path).parent, version, str(said.get("sha256") or ""))
    return None


def _listed_version(name: str) -> str | None:
    """The version of a program this build was tested with and may fetch (ADR-0044)."""
    from recon.tools import catalog

    try:
        program = catalog.load().get(name)
    except catalog.DamagedListError:
        return None
    return program.version if program else None


def installed(name: str) -> Installed | None:
    """The finished install of `name` in the tools folder, of the version this build lists and no
    other; None where the variable is not set or there is none."""
    if not (root := os.environ.get(TOOLS_DIR_VARIABLE)) or not (version := _listed_version(name)):
        return None
    found = _install_in(Path(root).expanduser() / name / version, name)
    return found if found and found.version == version else None


def tool_path(name: str, tools_dir: Path | None = None) -> Path | None:
    """Where a tool's program is: the folder RECCE_TOOLS_DIR names, then PATH; for OpenMVS then
    its image, which is given by name; then the data cache's tools folder. A file is run as it
    is, natively."""
    exe, cached = TOOLS[name]
    if found := installed(name):
        return found.folder / exe
    if on_path := shutil.which(exe):
        return Path(on_path).absolute()
    if name == "openmvs" and _has_image(OPENMVS_IMAGE):
        return Path(OPENMVS_IMAGE)
    candidate = (tools_dir or _tools_dir()) / cached
    return candidate if candidate.is_file() else None


def _image_said(image: str) -> str:
    """`<id>|<commit label>` of an image; "" where Docker does not say."""
    exe = shutil.which("docker")
    if exe is None:
        return ""
    form = '{{.Id}}|{{index .Config.Labels "org.recce.openmvs.commit"}}'
    try:
        out = subprocess.run(  # noqa: S603 - a fixed argument list, no shell
            [exe, "image", "inspect", "--format", form, image],
            capture_output=True,
            text=True,
            timeout=20,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return out.stdout.strip() if out.returncode == 0 else ""


def made_by(name: str, found: Path) -> tuple[dict, str | None]:
    """For the program at `found`: what a result says made it, {name, version, source}, and what
    tells this build of it from another, None where nothing does."""
    if str(found) == OPENMVS_IMAGE:
        ident, _, commit = _image_said(OPENMVS_IMAGE).partition("|")
        version = commit if re.fullmatch(r"[0-9a-f]{7,40}", commit) else None
        record = {"name": name, "version": version, "source": "image"}
        return record, f"image {ident}" if ident else None
    here = installed(name)
    if here is not None and found.parent == here.folder:
        record = {"name": name, "version": here.version, "source": "tools"}
        return record, f"tools {here.version} {here.archive}"
    cached = found == (_tools_dir() / TOOLS[name][1])
    record = {"name": name, "version": None, "source": "tools" if cached else "path"}
    try:
        stat = found.stat()
    except OSError:
        return record, None
    return record, f"file {stat.st_size} {stat.st_mtime_ns}"


@dataclass(frozen=True)
class Machine:
    os: str  # linux, darwin, windows
    arch: str  # x86_64, arm64
    cores: int
    memory_gb: float  # what this agent may use: the owner's cap, else the machine's total
    backends: tuple[str, ...]  # cpu, and cuda or mps where present
    tools: tuple[str, ...] = field(default=())


def _windows_memory():
    """GlobalMemoryStatusEx; None when it does not answer."""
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
    ok = ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))  # type: ignore[attr-defined]
    return status if ok else None


def total_memory_gb() -> float:
    """The machine's physical memory, in GB (10^9 bytes); 0 when it cannot be read."""
    try:
        if hasattr(os, "sysconf") and "SC_PHYS_PAGES" in os.sysconf_names:
            return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 1e9
    except (OSError, ValueError):
        pass
    if platform.system() == "Windows" and (status := _windows_memory()) is not None:
        return status.total / 1e9
    return 0.0


class Power(NamedTuple):
    """What the machine runs on; each None where it cannot be told."""

    battery: bool | None  # it has a battery of its own
    on_battery: bool | None
    percent: int | None  # of the battery's charge


_UNKNOWN_POWER = Power(None, None, None)
_POWER_SUPPLIES = Path("/sys/class/power_supply")


def _read(path: Path) -> str:
    try:
        return path.read_text().strip()
    except (OSError, UnicodeDecodeError):
        return ""


def _linux_power(supplies: Path = _POWER_SUPPLIES) -> Power:
    if not supplies.is_dir():
        return _UNKNOWN_POWER
    charges, states, online = [], [], []
    for supply in supplies.iterdir():
        # A mouse or a keyboard has a battery too, of scope "Device".
        if _read(supply / "scope") == "Device":
            continue
        kind = _read(supply / "type")
        if kind == "Battery":
            states.append(_read(supply / "status"))
            if (charge := _read(supply / "capacity")).isdigit():
                charges.append(min(int(charge), 100))
        elif kind == "Mains" or kind.startswith("USB"):
            if said := _read(supply / "online"):
                online.append(said != "0")
    if not states:
        return Power(False, False, None)
    # A dock's supply may say it is offline while it charges the battery.
    charging = any(s in ("Charging", "Full") for s in states)
    on_battery = not charging and (not any(online) if online else "Discharging" in states)
    percent = round(sum(charges) / len(charges)) if charges else None
    return Power(True, on_battery, percent)


def _mac_libraries():
    """CoreFoundation and IOKit, with the types of the calls made of them."""
    import ctypes

    cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
    iokit = ctypes.CDLL("/System/Library/Frameworks/IOKit.framework/IOKit")
    ref, index = ctypes.c_void_p, ctypes.c_long
    for function, result, arguments in (
        (cf.CFStringCreateWithCString, ref, (ref, ctypes.c_char_p, ctypes.c_uint32)),
        (cf.CFStringGetCString, ctypes.c_bool, (ref, ctypes.c_char_p, index, ctypes.c_uint32)),
        (cf.CFNumberGetValue, ctypes.c_bool, (ref, index, ref)),
        (cf.CFDictionaryGetValue, ref, (ref, ref)),
        (cf.CFArrayGetCount, index, (ref,)),
        (cf.CFArrayGetValueAtIndex, ref, (ref, index)),
        (cf.CFRelease, None, (ref,)),
        (iokit.IOPSCopyPowerSourcesInfo, ref, ()),
        (iokit.IOPSCopyPowerSourcesList, ref, (ref,)),
        (iokit.IOPSGetPowerSourceDescription, ref, (ref, ref)),
    ):
        function.restype, function.argtypes = result, arguments
    return cf, iokit


def _mac_sources() -> list[dict[str, str | int]]:
    """IOKit's list of power sources, which is what `pmset` prints, with the fields read here."""
    import ctypes

    cf, iokit = _mac_libraries()
    utf8, signed_int = 0x08000100, 9  # kCFStringEncodingUTF8, kCFNumberIntType

    def value(entry: int, name: str) -> int | None:
        key = cf.CFStringCreateWithCString(None, name.encode(), utf8)
        try:
            return cf.CFDictionaryGetValue(entry, key)
        finally:
            cf.CFRelease(key)

    def fields(entry: int) -> dict[str, str | int]:
        found: dict[str, str | int] = {}
        for name in ("Type", "Power Source State"):
            buffer = ctypes.create_string_buffer(64)
            if (v := value(entry, name)) and cf.CFStringGetCString(v, buffer, 64, utf8):
                found[name] = buffer.value.decode()
        for name in ("Current Capacity", "Max Capacity"):
            out = ctypes.c_int()
            if (v := value(entry, name)) and cf.CFNumberGetValue(v, signed_int, ctypes.byref(out)):
                found[name] = out.value
        return found

    info = iokit.IOPSCopyPowerSourcesInfo()
    if not info:
        raise OSError("IOKit gives no power sources")
    sources = iokit.IOPSCopyPowerSourcesList(info)
    try:
        if not sources:
            raise OSError("IOKit gives no list of power sources")
        entries = (
            iokit.IOPSGetPowerSourceDescription(info, cf.CFArrayGetValueAtIndex(sources, i))
            for i in range(cf.CFArrayGetCount(sources))
        )
        return [fields(entry) for entry in entries if entry]
    finally:
        if sources:
            cf.CFRelease(sources)
        cf.CFRelease(info)


def _mac_reading(sources: list[dict[str, str | int]]) -> Power:
    for source in sources:
        # A UPS is listed too, and is not the machine's own battery.
        if source.get("Type") != "InternalBattery":
            continue
        now, full = source.get("Current Capacity"), source.get("Max Capacity")
        percent = min(round(100 * now / full), 100) if now is not None and full else None
        return Power(True, source.get("Power Source State") == "Battery Power", percent)
    return Power(False, False, None)


def _mac_power() -> Power:
    return _mac_reading(_mac_sources())


def _windows_reading(line: int, flag: int, percent: int) -> Power:
    """SYSTEM_POWER_STATUS: ACLineStatus, BatteryFlag and BatteryLifePercent; 255 is unknown,
    flag 128 no system battery."""
    battery = None if flag == 255 else not flag & 128
    on_battery = None if line == 255 else line == 0 and battery is not False
    return Power(battery, on_battery, percent if battery and percent <= 100 else None)


def _windows_power() -> Power:
    import ctypes

    status = (ctypes.c_ubyte * 12)()  # SYSTEM_POWER_STATUS: four bytes, then two 32-bit counts
    if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(status)):  # type: ignore[attr-defined]
        return _UNKNOWN_POWER
    return _windows_reading(status[0], status[1], status[2])


def power() -> Power:
    """Never raises: what cannot be read is not known."""
    try:
        if sys.platform == "linux":
            return _linux_power()
        if sys.platform == "darwin":
            return _mac_power()
        if sys.platform == "win32":
            return _windows_power()
    except Exception:  # an agent must run on a machine that answers oddly
        log.debug("the power source cannot be read", exc_info=True)
    return _UNKNOWN_POWER


def has_battery() -> bool | None:
    return power().battery


def _linux_available(meminfo: Path = Path("/proc/meminfo")) -> float | None:
    for line in meminfo.read_text().splitlines():
        if line.startswith("MemAvailable:"):
            return int(line.split()[1]) * 1024 / 1e9
    return None


def _mac_available() -> float | None:
    """The share of memory macOS counts as free, the figure `memory_pressure` prints."""
    import ctypes

    value, size = ctypes.c_int(0), ctypes.c_size_t(4)
    if ctypes.CDLL(None).sysctlbyname(
        b"kern.memorystatus_level",
        ctypes.byref(value),
        ctypes.byref(size),
        None,
        ctypes.c_size_t(0),
    ):
        return None
    return total_memory_gb() * value.value / 100 or None


def _windows_available() -> float | None:
    status = _windows_memory()
    return None if status is None else status.avail / 1e9


def available_memory_gb() -> float | None:
    """What a new program could have just now; None where it cannot be read. Never raises."""
    try:
        if sys.platform == "linux":
            return _linux_available()
        if sys.platform == "darwin":
            return _mac_available()
        if sys.platform == "win32":
            return _windows_available()
    except Exception:
        log.debug("the free memory cannot be read", exc_info=True)
    return None


# What a machine without a battery leaves to its system: the larger of these.
_RESERVE_GB, _RESERVE_SHARE = 2.0, 0.10


def default_limits(
    total_gb: float, cores: int, battery: bool | None
) -> tuple[float | None, int | None]:
    """What a node gives when its owner set nothing: memory in GB and threads, None for no limit.
    A machine with a battery is somebody's own computer: half of each. Another keeps a reserve."""
    if battery:
        return (round(total_gb / 2, 1) or None), max(cores // 2, 1)
    if not total_gb:
        return None, None
    reserve = max(_RESERVE_GB, total_gb * _RESERVE_SHARE)
    return round(max(total_gb - reserve, total_gb / 2), 1), None


def fitted(
    memory_gb: float | None, threads: int | None
) -> tuple[float | None, int | None, list[str]]:
    """The owner's limits with the machine's defaults where there are none, and which of
    "memory" and "threads" are defaults."""
    set_by_environment = os.environ.get("RECCE_THREADS", "").isdigit()
    memory, cores = default_limits(total_memory_gb(), os.cpu_count() or 1, has_battery())
    defaults = []
    if memory_gb is None and memory:
        memory_gb = memory
        defaults.append("memory")
    if threads is None and cores and not set_by_environment:
        threads = cores
        defaults.append("threads")
    return memory_gb, threads, defaults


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
