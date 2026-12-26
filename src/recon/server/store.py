"""Content-addressed blob store on disk."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import logging
import os
import shutil
import tempfile
from collections.abc import Iterator
from pathlib import Path

from .. import limits
from ..limits import LimitError
from ..safe import is_sha256

log = logging.getLogger("recon.server")
_CHUNK = 1 << 20
# How a photograph, a depth or confidence map begins: they have a smaller cap than what a stage
# makes (a splat, a dense mesh, the model's tar), none of which begins like this.
_IMAGE_STARTS = (b"\xff\xd8\xff", b"\x89PNG", b"II*\x00", b"MM\x00*")
_SNIFF = 12


class HashMismatchError(ValueError):
    """The bytes offered under a hash do not hash to it."""


class StorageFullError(Exception):
    """Taking the bytes would fill the disk, or a member's share of it (507)."""


def check_disk(folder: Path, incoming: int = 0) -> None:
    """A full disk stops the database for everyone: nothing that arrives goes into the reserve."""
    if shutil.disk_usage(folder).free - incoming < limits.FREE_RESERVE_BYTES:
        raise StorageFullError(
            "the server's disk is too full to take this: its owner has to make room"
        )


def _is_image(head: bytes) -> bool:
    return head.startswith(_IMAGE_STARTS) or head[4:8] == b"ftyp"  # HEIC


def _hash_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(_CHUNK):
            h.update(chunk)
    return h.hexdigest()


class BlobStore:
    def __init__(self, root: Path) -> None:
        self.root = root
        root.mkdir(parents=True, exist_ok=True)

    def path(self, sha256: str) -> Path:
        # The shape check is what keeps a hostile name from leaving the root.
        if not is_sha256(sha256):
            raise ValueError("not a lower-case hex sha256")
        return self.root / sha256[:2] / sha256

    def has(self, sha256: str) -> bool:
        return is_sha256(sha256) and self.path(sha256).is_file()

    def size(self, sha256: str) -> int | None:
        return self.path(sha256).stat().st_size if self.has(sha256) else None

    def mtime(self, sha256: str) -> float | None:
        try:
            return self.path(sha256).stat().st_mtime
        except OSError:
            return None

    def touch(self, sha256: str) -> None:
        if self.has(sha256):
            with contextlib.suppress(FileNotFoundError):
                os.utime(self.path(sha256))

    def sweep_parts(self) -> None:
        """What a killed server left half written. Only for the server as it starts: it is the
        one writer."""
        for path in self.root.glob("??/.part-*"):
            path.unlink(missing_ok=True)

    def remove(self, sha256: str) -> None:
        self.path(sha256).unlink(missing_ok=True)

    def hashes(self) -> Iterator[str]:
        """The names of the blobs held."""
        for path in self.root.glob("??/*"):
            if is_sha256(path.name) and path.is_file():
                yield path.name

    def _keep(self, sha256: str, tmp: str, target: Path, compare: bool) -> None:
        """Put the verified upload in place, unless the stored copy still hashes to its name.

        `compare` is false for an uploader with no grant on the blob: the time it takes to hash a
        stored copy would say that somebody holds these bytes."""
        if compare and target.is_file():
            if _hash_file(target) == sha256:
                Path(tmp).unlink()
                os.utime(target)  # wanted now: not to be collected before its job names it
                return
            log.warning("blob %s was damaged on disk: replaced by the uploaded bytes", sha256)
        os.replace(tmp, target)

    def put(self, sha256: str, data: bytes, compare: bool = True) -> None:
        if hashlib.sha256(data).hexdigest() != sha256:
            raise HashMismatchError(f"bytes do not hash to {sha256}")
        target = self.path(sha256)
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=".part-")
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
            self._keep(sha256, tmp, target, compare)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise

    async def put_stream(
        self,
        sha256: str,
        chunks,
        max_bytes: int | None = None,
        max_image_bytes: int | None = None,
        compare: bool = True,
    ) -> None:
        """Like `put`, from an async iterator of byte chunks, never holding the whole blob.
        LimitError as soon as more than the cap has arrived."""
        target = self.path(sha256)
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=".part-")
        h = hashlib.sha256()
        total, head, cap = 0, b"", max_bytes
        try:
            with os.fdopen(fd, "wb") as fh:
                async for chunk in chunks:
                    total += len(chunk)
                    if len(head) < _SNIFF:
                        head += chunk[: _SNIFF - len(head)]
                        if max_image_bytes is not None and _is_image(head):
                            cap = min(cap or max_image_bytes, max_image_bytes)
                    if cap is not None and total > cap:
                        raise LimitError(f"the upload is over the limit of {cap} bytes")
                    check_disk(target.parent, len(chunk))
                    h.update(chunk)
                    fh.write(chunk)
            if h.hexdigest() != sha256:
                raise HashMismatchError(f"bytes do not hash to {sha256}")
            # Hashing a stored copy of hundreds of megabytes must not stall every other request.
            await asyncio.to_thread(self._keep, sha256, tmp, target, compare)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise

    def get(self, sha256: str) -> bytes:
        return self.path(sha256).read_bytes()

    def scrub(self, delete: bool = False) -> Iterator[str]:
        """The blobs whose bytes do not hash to their name (or cannot be read); with `delete`
        they are removed, so that the next job uploads them again."""
        for path in sorted(self.root.glob("??/*")):
            if not is_sha256(path.name) or not path.is_file():
                continue
            try:
                whole = _hash_file(path) == path.name
            except OSError:
                whole = False
            if not whole:
                if delete:
                    path.unlink(missing_ok=True)
                yield path.name
