"""Who may open a share, and how often it was opened.

The server writes a share's settings (kind, expiry, password hash) to `<bundles>/.meta/<id>.json`
before the bundle appears; the gateway reads them and writes the view count to
`<bundles>/.views/<id>.json`. Both sit beside the bundles, outside every bundle directory, so no
path the gateway serves can reach them, and neither name is a valid share id.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import unicodedata
from pathlib import Path
from typing import Any

META_DIR = ".meta"
VIEWS_DIR = ".views"
KEY_FILE = ".gateway-key"

# scrypt: N=2**15, r=8, p=1 needs 128*r*N = 32 MiB and takes about 0.1 s. That is the cost an
# attacker pays per guess; it stays affordable for the gateway because failures are rate-limited
# per share (gateway.py). The parameters are stored with each hash, so raising them later leaves
# old shares verifiable. maxmem of 64 MiB leaves room above the 32 MiB the parameters need.
SCRYPT_N, SCRYPT_R, SCRYPT_P = 2**15, 8, 1
_MAXMEM = 2**26
_SALT_BYTES = 16
_HASH_BYTES = 32
MAX_PASSWORD_CHARS = 256

KEY_BYTES = 32
KINDS = ("anonymous", "protected")

# The view counter's lock is per process, so one gateway process owns a bundles directory. Two
# processes on one directory could lose counts (never corrupt a file: every write is a rename).
_views_lock = threading.Lock()


class MetaMissingError(ValueError):
    """A bundle with no settings file: made before settings existed, or settings deleted."""


def _fsync_dir(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def write_json_atomic(path: Path, data: Any) -> None:
    """Write beside the target and rename over it, so a reader sees the old or the new file.

    The directory is 0700 and the file 0600 (the settings hold a password hash), and the
    directory is synced after the rename so the new name survives a crash.
    """
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    path.parent.chmod(0o700)
    tmp = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(json.dumps(data))
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
        _fsync_dir(path.parent)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    # NFC, so the same typed password hashes the same on a keyboard that composes accents
    # differently from the one that made the share.
    return hashlib.scrypt(
        unicodedata.normalize("NFC", password).encode(),
        salt=salt,
        n=n,
        r=r,
        p=p,
        maxmem=_MAXMEM,
        dklen=_HASH_BYTES,
    )


def hash_password(password: str) -> dict[str, Any]:
    """The record the server stores: salt, parameters and hash. The password itself is not kept."""
    salt = secrets.token_bytes(_SALT_BYTES)
    digest = _scrypt(password, salt, SCRYPT_N, SCRYPT_R, SCRYPT_P)
    return {
        "scheme": "scrypt",
        "n": SCRYPT_N,
        "r": SCRYPT_R,
        "p": SCRYPT_P,
        "salt": salt.hex(),
        "hash": digest.hex(),
    }


def check_password(password: str, record: dict[str, Any]) -> bool:
    try:
        if record["scheme"] != "scrypt":
            return False
        want = bytes.fromhex(record["hash"])
        got = _scrypt(
            password, bytes.fromhex(record["salt"]), record["n"], record["r"], record["p"]
        )
    except (KeyError, ValueError, TypeError):
        return False
    return hmac.compare_digest(got, want)


def meta_path(bundles_dir: Path, share_id: str) -> Path:
    return bundles_dir / META_DIR / f"{share_id}.json"


def views_path(bundles_dir: Path, share_id: str) -> Path:
    return bundles_dir / VIEWS_DIR / f"{share_id}.json"


def read_meta(bundles_dir: Path, share_id: str) -> dict[str, Any]:
    """A share's validated settings.

    Raises MetaMissingError when there is no file and ValueError when the file is unreadable or
    its values are of the wrong type, so a caller can refuse or skip.
    """
    try:
        raw = meta_path(bundles_dir, share_id).read_text()
    except FileNotFoundError:
        raise MetaMissingError(share_id) from None
    except OSError as exc:
        raise ValueError(str(exc)) from exc
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError("settings are not JSON") from exc
    if not isinstance(data, dict):
        raise ValueError("settings are not an object")
    if data.get("kind") not in KINDS:
        raise ValueError("unknown kind")
    for field in ("expires_at", "created_at"):
        v = data.get(field)
        if v is not None and (isinstance(v, bool) or not isinstance(v, int | float)):
            raise ValueError(f"{field} is not a number")
    if data["kind"] == "protected":
        pw = data.get("password")
        if not isinstance(pw, dict) or not all(
            isinstance(pw.get(k), str) for k in ("scheme", "salt", "hash")
        ):
            raise ValueError("a protected share has no password hash")
    return data


def adopt_legacy_bundles(bundles_dir: Path) -> None:
    """Give every bundle that has no settings file anonymous settings.

    Run once when the gateway starts. A bundle made before settings existed was public by design;
    after this a missing file means damage, and the gateway refuses the share. The server writes
    settings before a bundle appears, so a bundle without them at start is a legacy one.
    """
    if not bundles_dir.is_dir():
        return
    for child in bundles_dir.iterdir():
        if re.fullmatch(r"[0-9a-f]{32}", child.name) and child.is_dir():
            if not meta_path(bundles_dir, child.name).exists():
                write_json_atomic(meta_path(bundles_dir, child.name), {"kind": "anonymous"})


def remove_share_files(bundles_dir: Path, share_id: str) -> None:
    meta_path(bundles_dir, share_id).unlink(missing_ok=True)
    views_path(bundles_dir, share_id).unlink(missing_ok=True)


def read_views(bundles_dir: Path, share_id: str) -> int:
    try:
        return int(json.loads(views_path(bundles_dir, share_id).read_text())["views"])
    except (OSError, ValueError, KeyError, TypeError):
        return 0


def count_view(bundles_dir: Path, share_id: str) -> int:
    """Add one view and persist it. One gateway process owns the directory; the lock serialises
    its request threads, so two views at once are both counted."""
    with _views_lock:
        n = read_views(bundles_dir, share_id) + 1
        write_json_atomic(views_path(bundles_dir, share_id), {"views": n})
        return n


def load_gateway_key(bundles_dir: Path) -> bytes:
    """The cookie-signing key, kept in the gateway's directory so cookies outlive a restart.

    Written to a synced temporary file and linked into place, so a second process never reads
    half a key. A key file that is not 32 bytes of hex is refused rather than replaced: replacing
    it would sign out every viewer without anyone saying so; delete the file to make a new one.
    """
    path = bundles_dir / KEY_FILE
    bundles_dir.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        tmp = bundles_dir / f".key.{secrets.token_hex(4)}.tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(secrets.token_bytes(KEY_BYTES).hex())
            f.flush()
            os.fsync(f.fileno())
        try:
            os.link(tmp, path)
        except FileExistsError:
            pass
        finally:
            tmp.unlink(missing_ok=True)
        _fsync_dir(bundles_dir)
    path.chmod(0o600)
    try:
        key = bytes.fromhex(path.read_text().strip())
    except ValueError:
        key = b""
    if len(key) < KEY_BYTES:
        raise RuntimeError(f"{path} is not a {KEY_BYTES}-byte key; delete it to make a new one")
    return key
