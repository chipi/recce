"""The share gateway: read-only serving of published bundles.

`/s/{share_id}/` is one fixed viewer page, shipped with the gateway; every other path under a
share is a data file read from that share's directory. There is no listing, and no knowledge of
the store or the coordinator. The page's script, style and three.js are served from the gateway's
own files under `/s/_viewer/`, so the page needs no other origin.

The gateway enforces each share's settings itself (RC-04 section 3.2): an expired share answers
410; a protected share answers a password form until the right password is posted, then a
short-lived signed cookie scoped to that share's path. It counts the opens of each share's index
page in a file beside the bundles, up to a limit per client address. The one route that takes
anything from a client is the password form's POST.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import html
import ipaddress
import mimetypes
import re
import threading
import time
from collections.abc import Callable
from pathlib import Path
from urllib.parse import parse_qs

from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import FileResponse, HTMLResponse, Response

from .access import (
    MAX_PASSWORD_CHARS,
    adopt_legacy_bundles,
    check_password,
    count_view,
    load_gateway_key,
    read_meta,
)

_SHARE_ID = re.compile(r"[0-9a-f]{32}")  # 128 bits
_VIEWER = Path(__file__).parent / "viewer"
# By suffix, not from the machine's registry: a module served as text/plain does not run.
_ASSET_TYPES = {".js": "text/javascript", ".css": "text/css", "": "text/plain"}
_TYPES = {".glb": "model/gltf-binary", ".json": "application/json"}
_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "private, max-age=60",
}
# The viewer page may run the gateway's own files and its one inline import map, named by hash.
# `blob:` in connect-src: three.js fetches a texture held inside a GLB as a blob: URL of the page.
_VIEWER_CSP = (
    "default-src 'none'; script-src 'self' '{importmap}'; style-src 'self'; "
    "connect-src 'self' blob:; img-src 'self' data: blob:; frame-ancestors 'none'"
)
_IMPORT_MAP = re.compile(r'<script type="importmap">(.*?)</script>', re.S)

# At most 5 wrong passwords per share in any 5 minutes, whoever sends them: the limit is per link,
# as RC-04 says, so a guesser cannot spread attempts across addresses. The cost is that a guesser
# can lock the real viewers out for the window. The counts live in this process's memory for now:
# a restart clears them (the scrypt cost per guess still applies).
MAX_FAILURES = 5
FAILURE_WINDOW_S = 300
# A password check takes 32 MiB and a tenth of a second of CPU: no more than this many at once.
MAX_PARALLEL_CHECKS = 2
# An address's opens of one share count this many times in the window: each count is a write. The
# table of who has opened what holds no more than MAX_VIEWERS; while it is full, newcomers are
# served and not counted. In memory, like the failures.
MAX_COUNTED_VIEWS = 10
VIEW_WINDOW_S = 3600
MAX_VIEWERS = 10_000
# The cookie says "this browser knew the password" for one hour, then the form returns.
COOKIE_LIFETIME_S = 3600
_COOKIE = "recce_share"
_PAGE_CSP = (
    "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'"
)
# The password form's whole body, from anyone: read no further than this.
_MAX_FORM_BYTES = 4096
_PAGE = (
    "<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width'>"
    "<title>{title}</title><style>body{{font:16px system-ui;max-width:26rem;margin:4rem auto;"
    "padding:0 1rem}}input,button{{font:inherit;padding:.4rem .6rem}}</style><h1>{title}</h1>{body}"
)


def _page(status: int, title: str, body: str = "") -> HTMLResponse:
    return HTMLResponse(
        _PAGE.format(title=html.escape(title), body=body),
        status_code=status,
        headers={
            **_HEADERS,
            "Cache-Control": "no-store",
            "Content-Security-Policy": _PAGE_CSP,
        },
    )


def _form(message: str = "", status: int = 401) -> HTMLResponse:
    note = f"<p>{html.escape(message)}</p>" if message else ""
    body = (
        f"{note}<form method=post><p><label>Password<br>"
        "<input type=password name=password autofocus required></label></p>"
        "<button>Open</button></form>"
    )
    return _page(status, "This model needs a password", body)


def _viewer_files() -> tuple[str, str, dict[str, bytes]]:
    """The viewer page, its content policy and the files it loads, by their path under
    `_viewer/<digest>/`. Read once: what a digest names never changes while it is served."""
    files = [_VIEWER / "viewer.js", _VIEWER / "viewer.css", *(_VIEWER / "vendor").rglob("*")]
    assets = {f.relative_to(_VIEWER).as_posix(): f.read_bytes() for f in files if f.is_file()}
    hashed = hashlib.sha256()
    for name in sorted(assets):
        hashed.update(f"{name}\0{len(assets[name])}\0".encode() + assets[name])
    digest = hashed.hexdigest()[:16]
    page = (_VIEWER / "index.html").read_text(encoding="utf-8")
    page = page.replace("../_viewer/", f"../_viewer/{digest}/")
    (importmap,) = _IMPORT_MAP.findall(page)
    hash_ = base64.b64encode(hashlib.sha256(importmap.encode()).digest()).decode()
    policy = _VIEWER_CSP.format(importmap=f"sha256-{hash_}")
    return page, policy, {f"{digest}/{name}": body for name, body in assets.items()}


def _client_address(request: Request) -> str:
    """The client, an IPv6 one by its /64: one machine has a whole such network to speak from."""
    host = request.client.host if request.client else ""
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return host
    if address.version == 4:
        return host
    if address.ipv4_mapped:  # an IPv4 client of a dual-stack bind: itself, not all of ::/64
        return str(address.ipv4_mapped)
    return str(ipaddress.ip_network((address, 64), strict=False))


class _Viewers:
    """Which opens are counted."""

    def __init__(self, clock: Callable[[], float]) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        # (share, address) -> when its window began and the opens counted in it; oldest first.
        self._seen: dict[tuple[str, str], tuple[float, int]] = {}

    def counts(self, share_id: str, address: str) -> bool:
        key, now = (share_id, address), self._clock()
        with self._lock:
            since, count = self._seen.get(key, (now, 0))
            if now - since >= VIEW_WINDOW_S:
                del self._seen[key]  # it goes to the end again, as the newest
                since, count = now, 0
            if key not in self._seen and len(self._seen) >= MAX_VIEWERS:
                oldest = next(iter(self._seen))
                if now - self._seen[oldest][0] < VIEW_WINDOW_S:
                    return False
                del self._seen[oldest]
            if count >= MAX_COUNTED_VIEWS:
                return False
            self._seen[key] = (since, count + 1)
            return True


def create_gateway(  # noqa: C901 -- one closure holds the route table
    bundles_dir: Path,
    clock: Callable[[], float] = time.time,
    secure_cookie: bool | None = None,
    prefix: str = "/s",
) -> FastAPI:
    """`prefix` "": the app is mounted at `/s` of a server."""
    # `secure_cookie` None means Secure when the request came over TLS (directly or as the
    # proxy's X-Forwarded-Proto).
    root = Path(bundles_dir).resolve()
    key = load_gateway_key(root)
    adopt_legacy_bundles(root)
    failures: dict[str, list[float]] = {}
    # One lock per share around check-and-record, so parallel wrong guesses cannot all slip
    # under the limit. This is per process: the gateway runs as one process (see access.py).
    locks: dict[str, threading.Lock] = {}
    checks = threading.BoundedSemaphore(MAX_PARALLEL_CHECKS)
    viewers = _Viewers(clock)
    page, page_policy, assets = _viewer_files()
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.exception_handler(HTTPException)
    async def refusal(request: Request, exc: HTTPException) -> Response:
        if exc.status_code == 410:
            return _page(410, "This link has expired", "<p>Ask whoever sent it for a new one.</p>")
        return await http_exception_handler(request, exc)

    def sign(share_id: str, expires: int) -> str:
        mac = hmac.new(key, f"{share_id}.{expires}".encode(), hashlib.sha256).hexdigest()
        return f"{expires}.{mac}"

    def has_cookie(request: Request, share_id: str) -> bool:
        value = request.cookies.get(_COOKIE, "")
        expires, _, _ = value.partition(".")
        # Bounded before int(): a cookie of thousands of digits must not cost a conversion.
        if not expires.isdigit() or len(expires) > 12 or int(expires) <= clock():
            return False
        return hmac.compare_digest(value.encode(), sign(share_id, int(expires)).encode())

    def settings(share_id: str) -> tuple[Path, dict]:
        """The bundle and its settings, or the refusal: no such share, or one that has expired."""
        if not _SHARE_ID.fullmatch(share_id):
            raise HTTPException(404)
        bundle = root / share_id
        if not bundle.is_dir():
            raise HTTPException(404)
        try:
            meta = read_meta(root, share_id)
        except ValueError:
            # Missing, unreadable or mistyped settings: closed, not open. Bundles from before
            # settings existed were given anonymous ones when the gateway started.
            raise HTTPException(404) from None
        expires = meta.get("expires_at")
        if expires is not None and clock() >= expires:
            raise HTTPException(410)
        return bundle, meta

    def attempt(share_id: str, meta: dict, password: str, secure: bool) -> Response:
        with locks.setdefault(share_id, threading.Lock()):
            now = clock()
            recent = [t for t in failures.get(share_id, []) if now - t < FAILURE_WINDOW_S]
            failures[share_id] = recent
            if len(recent) >= MAX_FAILURES:
                resp = _form("Too many wrong passwords. Try again later.", 429)
                resp.headers["Retry-After"] = str(int(FAILURE_WINDOW_S - (now - recent[0])) + 1)
                return resp
            right = False
            if len(password) <= MAX_PASSWORD_CHARS:
                if not checks.acquire(blocking=False):  # not a guess: nothing is recorded
                    resp = _form("The server is busy. Try again in a moment.", 429)
                    resp.headers["Retry-After"] = "1"
                    return resp
                try:
                    right = check_password(password, meta["password"])
                finally:
                    checks.release()
            if not right:
                recent.append(now)
                return _form("That password is not right.")
            failures.pop(share_id, None)
        resp = Response(status_code=303, headers={"Location": f"/s/{share_id}/"})
        resp.set_cookie(
            _COOKIE,
            sign(share_id, int(now) + COOKIE_LIFETIME_S),
            max_age=COOKIE_LIFETIME_S,
            path=f"/s/{share_id}/",
            httponly=True,
            samesite="strict",
            secure=secure,
        )
        return resp

    @app.post(prefix + "/{share_id}")
    @app.post(prefix + "/{share_id}/")
    async def unlock(share_id: str, request: Request):
        _bundle, meta = settings(share_id)
        if meta.get("kind") != "protected":
            raise HTTPException(405)
        body = bytearray()
        async for chunk in request.stream():
            body += chunk
            if len(body) > _MAX_FORM_BYTES:
                raise HTTPException(413, "the form is too large")
        form = parse_qs(body.decode("utf-8", "replace"))
        password = (form.get("password") or [""])[0]
        secure = (
            secure_cookie
            if secure_cookie is not None
            else request.url.scheme == "https"
            or request.headers.get("x-forwarded-proto") == "https"
        )
        # scrypt takes ~0.1 s of CPU: off the event loop, so other viewers are not stalled.
        return await run_in_threadpool(attempt, share_id, meta, password, secure)

    # Before the share routes, whose paths it would otherwise match; no share id is `_viewer`.
    # Only the names read at the start are served: nothing in the request reaches the disk.
    @app.get(prefix + "/_viewer/{name:path}")
    def viewer_file(name: str) -> Response:
        if name not in assets:
            raise HTTPException(404)
        return Response(
            assets[name],
            media_type=_ASSET_TYPES[Path(name).suffix],
            headers={**_HEADERS, "Cache-Control": "public, max-age=31536000, immutable"},
        )

    @app.get(prefix + "/{share_id}")
    @app.get(prefix + "/{share_id}/")
    @app.get(prefix + "/{share_id}/{path:path}")
    def serve(share_id: str, request: Request, path: str = ""):
        bundle, meta = settings(share_id)
        # Pages and files of a share that can be revoked by time or password are not kept by
        # shared caches or the browser after the link stops working.
        guarded = meta.get("kind") == "protected" or meta.get("expires_at") is not None
        headers = {**_HEADERS, "Cache-Control": "no-store"} if guarded else _HEADERS
        if not path and not request.url.path.endswith("/"):
            # The page's paths are relative to the address with the slash. After `settings`, so
            # that a share that is unknown or has expired answers as it would with it.
            query = f"?{request.url.query}" if request.url.query else ""
            return Response(status_code=308, headers={**headers, "Location": f"{share_id}/{query}"})
        if meta.get("kind") == "protected" and not has_cookie(request, share_id):
            if path:
                raise HTTPException(401)
            return _form()
        if not path:
            if viewers.counts(share_id, _client_address(request)):
                count_view(root, share_id)
            return HTMLResponse(page, headers={**headers, "Content-Security-Policy": page_policy})
        parts = path.split("/")
        if any(p in ("", ".", "..") or "\\" in p or "\x00" in p for p in parts):
            raise HTTPException(404)
        # resolve() follows symlinks, so a link planted in a bundle cannot point outside it.
        try:
            resolved = bundle.joinpath(*parts).resolve(strict=True)
            resolved.relative_to(bundle.resolve(strict=True))
        except (OSError, ValueError):
            raise HTTPException(404) from None
        if not resolved.is_file():
            raise HTTPException(404)
        media = _TYPES.get(resolved.suffix) or mimetypes.guess_type(resolved.name)[0]
        return FileResponse(
            resolved, media_type=media or "application/octet-stream", headers=headers
        )

    return app
