"""Where a share link points, and who can open it (B1 of the first closing review)."""

from __future__ import annotations

import ipaddress
from urllib.parse import urlsplit

NO_ADDRESS = (
    "This server has no public address for share links yet: set one in the server's settings,"
    " or start it with --public-url"
)
WORDS = {
    "computer": "Only this computer can open this link.",
    "network": "Only people on your network or tailnet can open this link.",
    "public": "Anyone who has this link and can reach the server can open it.",
}
# A tailnet's addresses (RFC 6598), which `is_private` does not count.
_SHARED = ipaddress.ip_network("100.64.0.0/10")
_LOCAL_SUFFIXES = (".local", ".lan", ".internal", ".home.arpa", ".ts.net")


def normal(url: str) -> str | None:
    """`url` as a base for links; None for one that is not an http(s) address of a host."""
    try:
        parts = urlsplit(url.strip())
        host, _ = parts.hostname, parts.port  # a port that is no number raises here
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or not host or parts.username is not None:
        return None
    if parts.query or parts.fragment or any(c.isspace() or c in "\"'<>\\" for c in url.strip()):
        return None
    try:
        if ipaddress.ip_address(host).is_unspecified:
            return None
    except ValueError:
        pass
    return f"{parts.scheme}://{parts.netloc}{parts.path}".rstrip("/")


def reach(base: str) -> str:
    """ "computer", "network" or "public": who can follow a link with this base."""
    host = (urlsplit(base).hostname or "").lower()
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        if host == "localhost":
            return "computer"
        local = "." not in host or host.endswith(_LOCAL_SUFFIXES)
        return "network" if local else "public"
    if address.is_loopback:
        return "computer"
    return "network" if address.is_private or address in _SHARED else "public"
