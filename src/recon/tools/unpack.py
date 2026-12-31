"""A verified zip or tar.xz into an empty folder: plain files and folders only, no more bytes
than the list says, and the execute bit on the listed programs alone."""

from __future__ import annotations

import lzma
import os
import stat
import tarfile
import zipfile
import zlib
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import IO

from recon.tools.catalog import Download, is_inside
from recon.tools.errors import BadArchiveError

MAX_ENTRIES = 2000
_CHUNK = 1 << 20
_BROKEN = (
    zipfile.BadZipFile,
    tarfile.TarError,
    lzma.LZMAError,
    zlib.error,
    EOFError,
    NotImplementedError,  # a compression zipfile does not know
    RuntimeError,  # an encrypted entry
    FileExistsError,  # a name twice, or two that differ only in case
    NotADirectoryError,
    IsADirectoryError,
)


def _zip_entries(archive: Path) -> Iterator[tuple[str, bool, IO[bytes] | None]]:
    with zipfile.ZipFile(archive) as held:
        for info in held.infolist():
            kind = stat.S_IFMT(info.external_attr >> 16)
            if kind not in (0, stat.S_IFREG, stat.S_IFDIR):
                raise BadArchiveError(f"a link or a device: {info.filename!r}")
            if info.is_dir():
                yield info.filename.rstrip("/"), True, None
            else:
                with held.open(info) as source:
                    yield info.filename, False, source


def _tar_entries(archive: Path) -> Iterator[tuple[str, bool, IO[bytes] | None]]:
    with tarfile.open(archive, "r:xz") as held:
        for info in held:
            if info.isdir():
                yield info.name.rstrip("/"), True, None
            elif info.isreg():
                with held.extractfile(info) as source:
                    yield info.name, False, source
            else:
                raise BadArchiveError(f"a link or a device: {info.name!r}")


def _write(source: IO[bytes], target: Path, room: int, check: Callable[[], None]) -> int:
    written = 0
    with target.open("xb") as held:
        while chunk := source.read(_CHUNK):
            check()
            written += len(chunk)
            if written > room:
                raise BadArchiveError("more bytes than the list says")
            held.write(chunk)
        held.flush()
        # A power cut must not leave empty programs beside a record that says they are there.
        os.fsync(held.fileno())
    return written


def unpack_into(
    archive: Path,
    folder: Path,
    download: Download,
    check: Callable[[], None],
    report: Callable[[str, int, int], None],
) -> dict[str, int]:
    """The files written, by path inside `folder`, with their sizes."""
    entries = _zip_entries if download.format == "zip" else _tar_entries
    files: dict[str, int] = {}
    total = 0
    report("installing", 0, download.unpacked_size)
    try:
        for count, (name, is_folder, source) in enumerate(entries(archive), 1):
            check()
            if count > MAX_ENTRIES:
                raise BadArchiveError(f"more than {MAX_ENTRIES} entries")
            if not is_inside(name):
                raise BadArchiveError(f"a path that leaves the folder: {name!r}")
            target = folder.joinpath(*name.split("/"))
            if is_folder:
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            size = _write(source, target, download.unpacked_size - total, check)
            total += size
            files[name] = size
            target.chmod(0o755 if name in download.executables else 0o644)
            report("installing", total, download.unpacked_size)
    except _BROKEN as exc:
        raise BadArchiveError(f"{type(exc).__name__}: {exc}") from exc
    missing = [p for p in download.executables if p not in files]
    if missing:
        raise BadArchiveError(f"the archive has no {', '.join(missing)}")
    return files
