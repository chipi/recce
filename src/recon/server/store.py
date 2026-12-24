"""Content-addressed blob store on disk."""

from __future__ import annotations

import hashlib
import os
import re
import tempfile
from pathlib import Path

_HASH = re.compile(r"[0-9a-f]{64}")


class HashMismatchError(ValueError):
    """The bytes offered under a hash do not hash to it."""


def is_sha256(value: str) -> bool:
    return bool(_HASH.fullmatch(value))


class BlobStore:
    def __init__(self, root: Path) -> None:
        self.root = root
        root.mkdir(parents=True, exist_ok=True)

    def path(self, sha256: str) -> Path:
        # The regex check is what keeps a hostile name from leaving the root.
        if not is_sha256(sha256):
            raise ValueError("not a lower-case hex sha256")
        return self.root / sha256[:2] / sha256

    def has(self, sha256: str) -> bool:
        return is_sha256(sha256) and self.path(sha256).is_file()

    def put(self, sha256: str, data: bytes) -> None:
        if hashlib.sha256(data).hexdigest() != sha256:
            raise HashMismatchError(f"bytes do not hash to {sha256}")
        target = self.path(sha256)
        if target.is_file():
            return
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=".part-")
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
            os.replace(tmp, target)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise

    async def put_stream(self, sha256: str, chunks) -> None:
        """Like `put`, from an async iterator of byte chunks, never holding the whole blob."""
        target = self.path(sha256)
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=".part-")
        h = hashlib.sha256()
        try:
            with os.fdopen(fd, "wb") as fh:
                async for chunk in chunks:
                    h.update(chunk)
                    fh.write(chunk)
            if h.hexdigest() != sha256:
                raise HashMismatchError(f"bytes do not hash to {sha256}")
            if target.is_file():
                Path(tmp).unlink()
            else:
                os.replace(tmp, target)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise

    def get(self, sha256: str) -> bytes:
        return self.path(sha256).read_bytes()
