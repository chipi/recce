"""What is installed under `<home>/tools/`, and putting it there.

`<home>/tools/<program>/<version>/` is one installed version. Its `installed.json` is written
last, and is how Recce knows what it has: a folder without a matching one is not installed. A
program is never asked for its version.
"""

from __future__ import annotations

import errno
import json
import logging
import os
import shutil
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import httpx

from recon.tools import quarantine
from recon.tools.catalog import (
    Download,
    Program,
    current_platform,
    entry,
    is_name,
    is_version,
    load,
)
from recon.tools.errors import (
    AlreadyInstallingError,
    BadArchiveError,
    CannotWriteError,
    InstallCancelledError,
    NotEnoughSpaceError,
    NotOfferedError,
)
from recon.tools.fetch import fetch
from recon.tools.unpack import unpack_into

log = logging.getLogger("recon.tools")

Progress = Callable[[str, int, int], None]  # "downloading", "checking" or "installing", done, total

_RECORD = "installed.json"
_UNFINISHED = ".tmp"
_SPARE = 100_000_000  # left free beside the archive and what it unpacks to


@dataclass(frozen=True)
class ProgramState:
    name: str
    title: str
    version: str  # the one this build knows
    licence: str
    page: str
    offered: bool  # there is a download for this computer
    note: str  # why not, else ""
    size: int  # of the download, 0 where not offered
    unpacked_size: int
    installed: bool  # this build's version, checked against its record
    partial: int  # bytes of an unfinished download
    others: tuple[str, ...]  # other versions on the disk, never used by this build


def _folder(name: str, home: Path) -> Path:
    if not is_name(name):
        raise NotOfferedError(f"not a program name: {name!r}")
    return Path(home) / "tools" / name


def _order(version: str) -> tuple[int, ...]:
    return tuple(int(n) for n in version.split("."))


def _part(folder: Path, program: Program, download: Download) -> Path:
    return folder / f"{program.version}-{download.sha256[:12]}.part"


def _recorded(folder: Path) -> dict | None:
    try:
        record = json.loads((folder / _RECORD).read_text("utf-8"))
    except (OSError, ValueError):
        return None
    return record if isinstance(record, dict) else None


def _is_installed(folder: Path, program: Program, download: Download, platform: str) -> bool:
    record = _recorded(folder)
    if record is None:
        return False
    expected = {
        "schema": 1,
        "program": program.name,
        "version": program.version,
        "platform": platform,
        "sha256": download.sha256,
    }
    files = record.get("files")
    if any(record.get(k) != v for k, v in expected.items()) or not isinstance(files, dict):
        return False
    if not set(download.executables) <= set(files):
        return False
    try:
        for name, size in files.items():
            path = folder / name
            if not path.is_file() or path.stat().st_size != size:
                return False
    except OSError:
        return False
    return all(os.access(folder / p, os.X_OK) for p in download.executables)


def _versions(folder: Path) -> list[str]:
    try:
        return sorted(
            (p.name for p in folder.iterdir() if is_version(p.name) and p.is_dir()), key=_order
        )
    except OSError:
        return []


def state(
    home: Path, *, programs: dict[str, Program] | None = None, platform: str | None = None
) -> dict[str, ProgramState]:
    """Every listed program as it stands in `home`. Reads only; never raises for a platform."""
    programs = load() if programs is None else programs
    platform = platform or current_platform()
    states = {}
    for name, program in programs.items():
        folder = _folder(name, home)
        try:
            download, note = entry(name, platform, programs)[1], ""
        except NotOfferedError as exc:
            download, note = None, str(exc)
        installed, partial = False, 0
        if download is not None:
            installed = _is_installed(folder / program.version, program, download, platform)
            try:
                partial = _part(folder, program, download).stat().st_size
            except OSError:
                partial = 0
        states[name] = ProgramState(
            name=name,
            title=program.title,
            version=program.version,
            licence=program.licence,
            page=program.page,
            offered=download is not None,
            note=note,
            size=download.size if download else 0,
            unpacked_size=download.unpacked_size if download else 0,
            installed=installed,
            partial=partial,
            others=tuple(
                v
                for v in _versions(folder)
                if v != program.version and (folder / v / _RECORD).is_file()
            ),
        )
    return states


def bin_dir(
    name: str,
    home: Path,
    *,
    programs: dict[str, Program] | None = None,
    platform: str | None = None,
) -> Path | None:
    """The folder of this build's version of a program, None where it is not installed."""
    return bin_dir_in(name, Path(home) / "tools", programs=programs, platform=platform)


def bin_dir_in(
    name: str,
    tools_dir: Path,
    *,
    programs: dict[str, Program] | None = None,
    platform: str | None = None,
) -> Path | None:
    """`bin_dir` for who is given the tools folder itself, as a node is."""
    platform = platform or current_platform()
    try:
        program, download = entry(name, platform, programs)
    except NotOfferedError:
        return None
    folder = Path(tools_dir) / name / program.version
    if not _is_installed(folder, program, download, platform):
        return None
    return folder / download.bin if download.bin else folder


# One process installs or removes a program at a time; the system lets go of the lock with it.
@contextmanager
def _locked(name: str, home: Path) -> Iterator[None]:
    path = _folder(name, home).with_name(f"{name}.lock")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as held:
        try:
            if os.name == "nt":
                import msvcrt

                held.seek(0)
                msvcrt.locking(held.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise AlreadyInstallingError(str(exc)) from exc
        try:
            yield
        finally:
            # A program being started has a copy of this file for a moment: closing alone would
            # leave the lock with it.
            if os.name == "nt":
                held.seek(0)
                msvcrt.locking(held.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(held, fcntl.LOCK_UN)


def _discard(version: Path) -> None:
    """Remove a version so that a crash half-way leaves nothing that counts as installed."""
    if version.is_symlink():
        version.unlink()
        return
    (version / _RECORD).unlink(missing_ok=True)
    if version.exists():
        shutil.rmtree(version)


def _sync(folder: Path) -> None:
    if os.name == "nt":  # a folder cannot be opened there
        return
    handle = os.open(folder, os.O_RDONLY)
    try:
        os.fsync(handle)
    finally:
        os.close(handle)


def _record(version: Path, record: dict) -> None:
    pending = version / f"{_RECORD}{_UNFINISHED}"
    with pending.open("w", encoding="utf-8") as held:
        json.dump(record, held, indent=2)
        held.flush()
        os.fsync(held.fileno())
    os.replace(pending, version / _RECORD)
    _sync(version)


def _prune(folder: Path, current: str) -> None:
    """Keep the newest complete version before this one. A later one is a newer build's and
    stays. A failure here leaves only disk used, so it does not fail the install."""
    try:
        earlier = [v for v in _versions(folder) if _order(v) < _order(current)]
        complete = [v for v in earlier if (folder / v / _RECORD).is_file()]
        for version in earlier:
            if version not in complete[-1:]:
                _discard(folder / version)
        for part in folder.glob("*.part"):
            part.unlink()
    except OSError as exc:
        log.warning("an older version of a program stays on the disk: %s", exc)


def _room_for(folder: Path, download: Download, have: int) -> None:
    needed = download.size - min(have, download.size) + download.unpacked_size + _SPARE
    if shutil.disk_usage(folder).free < needed:
        raise NotEnoughSpaceError(
            f"{needed} bytes needed in {folder}",
            f"There is not enough free space: about {needed // 1_000_000 + 1} MB is needed.",
        )


def install(
    name: str,
    home: Path,
    progress: Progress | None = None,
    cancel: threading.Event | None = None,
    *,
    programs: dict[str, Program] | None = None,
    platform: str | None = None,
    transport: httpx.BaseTransport | None = None,
) -> Path:
    """Fetch this build's version of a program, check it and unpack it; the folder of its programs.

    Raises a ProgramError. An unfinished download stays for the next try; nothing else of a
    failed one does."""
    platform = platform or current_platform()
    program, download = entry(name, platform, programs)
    folder = _folder(name, home)

    def check() -> None:
        if cancel is not None and cancel.is_set():
            raise InstallCancelledError

    def report(phase: str, done: int, total: int) -> None:
        if progress is not None:
            progress(phase, done, total)
        check()

    target = folder / program.version
    found = target / download.bin if download.bin else target
    try:
        check()
        with _locked(name, home):
            folder.mkdir(parents=True, exist_ok=True)
            if _is_installed(target, program, download, platform):
                _prune(folder, program.version)
                return found
            unfinished = folder / f"{program.version}{_UNFINISHED}"
            _discard(unfinished)
            part = _part(folder, program, download)
            _room_for(folder, download, part.stat().st_size if part.exists() else 0)
            fetch(download, part, check, report, transport)
            try:
                unfinished.mkdir()
                files = unpack_into(part, unfinished, download, check, report)
                quarantine.clear(unfinished / p for p in files)
                check()
                _discard(target)
                os.rename(unfinished, target)
            except BadArchiveError:
                part.unlink(missing_ok=True)
                raise
            finally:
                if unfinished.exists():
                    shutil.rmtree(unfinished, ignore_errors=True)
            _record(
                target,
                {
                    "schema": 1,
                    "program": program.name,
                    "version": program.version,
                    "platform": platform,
                    "sha256": download.sha256,
                    "files": files,
                },
            )
            _sync(folder)
            _prune(folder, program.version)
    except OSError as exc:
        if exc.errno in (errno.ENOSPC, errno.EDQUOT):
            raise NotEnoughSpaceError(str(exc)) from exc
        raise CannotWriteError(str(exc)) from exc
    return found


def remove(name: str, home: Path) -> None:
    """Every version Recce put there and any unfinished download. A folder a person made beside
    them stays."""
    folder = _folder(name, home)
    if not folder.exists():
        return
    try:
        with _locked(name, home):
            for version in _versions(folder):
                _discard(folder / version)
            for left in folder.glob(f"*{_UNFINISHED}"):
                _discard(left)
            for part in folder.glob("*.part"):
                part.unlink()
            if not any(folder.iterdir()):
                folder.rmdir()
    except OSError as exc:
        raise CannotWriteError(str(exc)) from exc
