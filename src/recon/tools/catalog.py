"""The list of downloads and its check, and the name of the platform it is read for."""

from __future__ import annotations

import json
import os
import platform as platform_module
import re
import sys
from dataclasses import dataclass
from functools import cache
from importlib import resources
from urllib.parse import urlsplit

from recon.safe import is_sha256
from recon.tools.errors import DamagedListError, NotOfferedError

# The names of scripts/dist_platforms.py, and Windows, which has no bundle yet.
KNOWN_PLATFORMS = ("linux-x86_64", "linux-aarch64", "macos-arm64", "windows-x86_64")
FORMATS = ("zip", "tar.xz")

_SYSTEMS = {"darwin": "macos", "linux": "linux", "win32": "windows"}
_ARCH = {"x86_64": "x86_64", "amd64": "x86_64", "arm64": "arm64", "aarch64": "arm64"}
_SPOKEN = {
    "linux-x86_64": "Linux",
    "linux-aarch64": "Linux on ARM",
    "macos-arm64": "a Mac with Apple silicon",
    "macos-x86_64": "an Intel Mac",
    "windows-x86_64": "Windows",
}
_NAME = re.compile(r"[a-z][a-z0-9-]{0,31}")
_VERSION = re.compile(r"[0-9]{1,6}(\.[0-9]{1,6}){0,3}")


@dataclass(frozen=True)
class Download:
    url: str
    size: int
    sha256: str
    format: str
    executables: tuple[str, ...]  # paths inside the archive
    bin: str  # their folder inside the archive, "" for its root
    unpacked_size: int
    glibc: str = ""  # the oldest C library its programs start with, on Linux


@dataclass(frozen=True)
class Program:
    name: str
    title: str
    version: str
    licence: str
    page: str
    platforms: dict[str, Download]


def current_platform() -> str:
    system = _SYSTEMS.get(sys.platform, sys.platform)
    machine = platform_module.machine().lower()
    arch = _ARCH.get(machine, machine)
    if system == "linux" and arch == "arm64":
        arch = "aarch64"
    return f"{system}-{arch}"


def is_name(text: object) -> bool:
    return isinstance(text, str) and _NAME.fullmatch(text) is not None


def is_version(text: object) -> bool:
    return isinstance(text, str) and _VERSION.fullmatch(text) is not None


def is_inside(path: object) -> bool:
    """A relative path, written with `/`, that stays in the folder it starts in, on every system."""
    return (
        isinstance(path, str)
        and bool(path)
        and not any(c in path for c in "\\:")
        and path.isprintable()
        and all(part not in ("", ".", "..") for part in path.split("/"))
    )


def _need(ok: bool, what: str) -> None:
    if not ok:
        raise DamagedListError(what)


def _keys(value: object, keys: set[str], what: str) -> dict:
    _need(isinstance(value, dict) and set(value) == keys, f"{what}: not the keys {sorted(keys)}")
    return value


def _count(value: object, what: str) -> int:
    _need(type(value) is int and value > 0, f"{what}: not a size")
    return value


def _https(value: object, what: str) -> str:
    _need(isinstance(value, str), f"{what}: not an address")
    parts = urlsplit(value)
    _need(
        parts.scheme == "https"
        and bool(parts.hostname)
        and parts.netloc == parts.hostname
        and not parts.fragment,
        f"{what}: not a plain https address",
    )
    return value


def _download(raw: object, what: str) -> Download:
    keys = {"url", "size", "sha256", "format", "executables", "bin", "unpacked_size"}
    glibc = raw.get("glibc") if isinstance(raw, dict) else None
    raw = _keys(raw, keys | ({"glibc"} if glibc is not None else set()), what)
    _need(glibc is None or is_version(glibc), f"{what}: not a version of glibc")
    _need(is_sha256(raw["sha256"]), f"{what}: not a sha256")
    _need(raw["format"] in FORMATS, f"{what}: unknown format")
    folder, programs = raw["bin"], raw["executables"]
    _need(folder == "" or is_inside(folder), f"{what}: bin leaves the folder")
    _need(isinstance(programs, list) and bool(programs), f"{what}: no executables")
    for program in programs:
        _need(
            is_inside(program) and program.rpartition("/")[0] == folder,
            f"{what}: an executable that is not in bin",
        )
    return Download(
        url=_https(raw["url"], what),
        size=_count(raw["size"], what),
        sha256=raw["sha256"],
        format=raw["format"],
        executables=tuple(programs),
        bin=folder,
        unpacked_size=_count(raw["unpacked_size"], what),
        glibc=glibc or "",
    )


def _program(name: str, raw: object) -> Program:
    _need(is_name(name), "a program name that is not one")
    raw = _keys(raw, {"title", "version", "licence", "page", "platforms"}, name)
    for key in ("title", "licence"):
        _need(isinstance(raw[key], str) and bool(raw[key]), f"{name}: no {key}")
    _need(is_version(raw["version"]), f"{name}: not a version")
    page = _https(raw["page"], name)
    entries = raw["platforms"]
    _need(isinstance(entries, dict) and bool(entries), f"{name}: no platforms")
    platforms = {}
    for platform, one in entries.items():
        _need(platform in KNOWN_PLATFORMS, f"{name}: unknown platform")
        platforms[platform] = _download(one, f"{name} {platform}")
        _need(
            urlsplit(platforms[platform].url).netloc == urlsplit(page).netloc,
            f"{name} {platform}: not from the host of the release page",
        )
    return Program(name, raw["title"], raw["version"], raw["licence"], page, platforms)


def _once(pairs: list[tuple[str, object]]) -> dict:
    keys = [k for k, _ in pairs]
    _need(len(keys) == len(set(keys)), "a key twice")
    return dict(pairs)


def parse(text: str) -> dict[str, Program]:
    try:
        raw = json.loads(text, object_pairs_hook=_once)
    except ValueError as exc:
        raise DamagedListError(f"not JSON: {exc}") from exc
    raw = _keys(raw, {"schema", "programs"}, "the list")
    _need(raw["schema"] == 1, "another schema")
    _need(isinstance(raw["programs"], dict), "no programs")
    return {name: _program(name, one) for name, one in raw["programs"].items()}


@cache
def load() -> dict[str, Program]:
    """The list this build carries."""
    try:
        text = resources.files("recon.tools").joinpath("downloads.json").read_text("utf-8")
    except OSError as exc:
        raise DamagedListError(str(exc)) from exc
    return parse(text)


def not_offered(title: str, platform: str) -> str:
    return f"Recce has no download of {title} for {_SPOKEN.get(platform, 'this computer')}."


def _glibc() -> str:
    """This Linux's C library as a version, "" where it is another one or does not say."""
    try:
        said = os.confstr("CS_GNU_LIBC_VERSION") or ""
    except (AttributeError, ValueError, OSError):
        return ""
    version = said.rpartition(" ")[2]
    return version if is_version(version) else ""


def too_old(title: str, download: Download, platform: str) -> str:
    """Why this computer cannot start the programs of a download made for its platform, or ""."""
    if not download.glibc or platform != current_platform():
        return ""
    have = _glibc()
    if have and _numbers(have) >= _numbers(download.glibc):
        return ""
    return (
        f"{title} needs a newer Linux: glibc {download.glibc} or later, and this one has"
        f" {have or 'another C library'}."
    )


def _numbers(version: str) -> tuple[int, ...]:
    return tuple(int(n) for n in version.split("."))


def entry(
    name: str, platform: str | None = None, programs: dict[str, Program] | None = None
) -> tuple[Program, Download]:
    """The program and its download for a platform, NotOfferedError where there is none."""
    programs = load() if programs is None else programs
    platform = platform or current_platform()
    program = programs.get(name)
    if program is None:
        raise NotOfferedError(f"no program {name!r}")
    if platform not in program.platforms:
        raise NotOfferedError(platform, not_offered(program.title, platform))
    download = program.platforms[platform]
    if why := too_old(program.title, download, platform):
        raise NotOfferedError(platform, why)
    return program, download
