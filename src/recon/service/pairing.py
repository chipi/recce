"""The pair URL a phone scans, and its QR code."""

import io
from urllib.parse import parse_qs, quote, urlencode, urlsplit

import segno

PAIR_VERSION = "1"


def build_pair_url(code: str, name: str, fingerprint: str | None, hosts_ports: list[str]) -> str:
    """`recce://pair?v=1&code=..&name=..&fp=..&addr=host:port&addr=..`, addresses in order.

    `fp` is left out when the Studio serves plain HTTP.
    """
    query = [("v", PAIR_VERSION), ("code", code), ("name", name)]
    if fingerprint:
        query.append(("fp", fingerprint))
    query += [("addr", a) for a in hosts_ports]
    return "recce://pair?" + urlencode(query, quote_via=quote)


def parse_pair_url(url: str) -> dict:
    """The inverse of `build_pair_url`; the app side does the same."""
    parts = urlsplit(url)
    if parts.scheme != "recce" or parts.netloc != "pair":
        raise ValueError("not a Recce pair URL")
    q = parse_qs(parts.query, keep_blank_values=True)
    return {
        "v": q["v"][0],
        "code": q["code"][0],
        "name": q["name"][0],
        "fp": q.get("fp", [None])[0],
        "addr": q.get("addr", []),
    }


def qr_svg(url: str) -> bytes:
    buf = io.BytesIO()
    segno.make(url, error="m").save(buf, kind="svg", scale=8, border=2, xmldecl=False)
    return buf.getvalue()
