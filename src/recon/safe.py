"""The two ways a name from outside becomes a path, and the shape of a hash (RFC-0022 section 6).

A plain name holds letters and digits of any script (with their combining marks, which macOS hands
out separately), dot, dash, underscore, space and parentheses: what phones and cameras name their
files (`IMG_0001.JPG`, `DSC_0001 (1).NEF`). Anything else is refused, not rewritten.
"""

import re
import unicodedata
from pathlib import Path

__all__ = ["UnsafeNameError", "is_sha256", "resolve_within", "safe_name"]

_PUNCTUATION = frozenset("._- ()")
# The file system's own limit, which a name of few characters and many bytes passes first.
_MAX_BYTES = 255
_RESERVED = frozenset(
    ["con", "prn", "aux", "nul"] + [f"{d}{n}" for d in ("com", "lpt") for n in range(1, 10)]
)
_SHA256 = re.compile(r"[0-9a-f]{64}")


class UnsafeNameError(ValueError):
    """A name or a stored path that must not reach the file system."""


def safe_name(text: str, *, what: str = "name", max_len: int = 128) -> str:
    """`text` when it is a plain id or file name; UnsafeNameError naming `what` otherwise."""

    def refuse(why: str) -> UnsafeNameError:
        return UnsafeNameError(f"{what} {why}: {str(text)[:80]!r}")

    if not isinstance(text, str) or not text:
        raise refuse("is not a name")
    if len(text) > max_len or len(text.encode("utf-8", "surrogatepass")) > _MAX_BYTES:
        raise refuse("is too long")
    if text[0] in ".-":
        raise refuse("starts with a dot or a dash")
    if not all(c in _PUNCTUATION or unicodedata.category(c)[0] in "LNM" for c in text):
        raise refuse("holds a character a file name may not")
    if text.split(".")[0].strip().lower() in _RESERVED:
        raise refuse("is a reserved name")
    return text


def resolve_within(root: Path, relative: str | Path) -> Path:
    """`root / relative` with every link resolved; UnsafeNameError unless that lies inside
    `root`. An absolute `relative` is refused even when it points inside."""
    text = str(relative)
    if "\x00" in text or Path(text).is_absolute():
        raise UnsafeNameError(f"not a path inside {Path(root).name}: {text[:200]!r}")
    try:
        base = Path(root).resolve()
        found = (base / text).resolve()
    except (OSError, RuntimeError, ValueError) as exc:  # a loop of links, a name too long
        raise UnsafeNameError(f"not a path that can be followed: {text[:200]!r}") from exc
    if base not in found.parents:
        raise UnsafeNameError(f"leaves {base.name}: {text[:200]!r}")
    return found


def is_sha256(text: object) -> bool:
    """A SHA-256 as `hashlib` writes it: 64 lower-case hexadecimal digits."""
    return isinstance(text, str) and _SHA256.fullmatch(text) is not None


def errors_without_input(errors: list[dict]) -> list[dict]:
    """Validation errors as they may be answered: where and what, never the value sent, which may
    be a token or a password."""
    return [{k: e[k] for k in ("type", "loc", "msg") if k in e} for e in errors]
