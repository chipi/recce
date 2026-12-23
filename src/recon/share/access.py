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
import secrets
import threading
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

_views_lock = threading.Lock()


def write_json_atomic(path: Path, data: Any) -> None:
    """Write beside the target and rename over it, so a reader sees the old or the new file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
    try:
        with open(tmp, "w") as f:
            f.write(json.dumps(data))
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(
        password.encode(), salt=salt, n=n, r=r, p=p, maxmem=_MAXMEM, dklen=_HASH_BYTES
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
    """A share's settings; `{}` for one made before settings existed (anonymous, no expiry).

    Raises ValueError for a file that is there but unreadable, so the caller can fail closed.
    """
    try:
        raw = meta_path(bundles_dir, share_id).read_text()
    except FileNotFoundError:
        return {}
    except OSError as exc:
        raise ValueError(str(exc)) from exc
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError("settings are not JSON") from exc
    if not isinstance(data, dict):
        raise ValueError("settings are not an object")
    return data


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

    Written to a temporary name and linked into place, so a second process never reads half a key.
    """
    path = bundles_dir / KEY_FILE
    bundles_dir.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        tmp = bundles_dir / f".key.{secrets.token_hex(4)}.tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(secrets.token_bytes(32).hex())
        try:
            os.link(tmp, path)
        except FileExistsError:
            pass
        finally:
            tmp.unlink(missing_ok=True)
    return bytes.fromhex(path.read_text().strip())
