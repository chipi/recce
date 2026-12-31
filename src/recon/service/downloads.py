"""Files the browser fetches by itself: each export has a file of its own, gone once it is sent,
and a download ticket stands for the token in an address, once, for one address, for a minute.

A browser download cannot send the `Authorization` header, and reading an export of thousands of
RAW files into the page to hand it on runs the tab out of memory."""

from __future__ import annotations

import json
import re
import secrets
import threading
import time
from collections.abc import Callable
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit

from starlette.responses import FileResponse, JSONResponse, Response

from recon.project import layout

TICKET_TTL_S = 60.0
# A model prepared and never fetched is removed after this.
PREPARED_TTL_S = 3600.0
_PREFIX = "exp-"
_API = "/api/v1"
# What may be downloaded this way.
_DOWNLOADS = re.compile(
    r"/api/v1/(projects/[^/]+/(export|export/[A-Za-z0-9_-]+|model-export/[A-Za-z0-9_-]+)|markers/sheet\.pdf"
    r"|catalogs/[^/]+/backup/file"
    r"|workflows/[^/]+/export)"
)


class Tickets:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._held: dict[str, tuple[float, str, str, str]] = {}

    def issue(self, address: str, authorization: str) -> str | None:
        """The address with a ticket in place of the token; None for what is not a download."""
        parts = urlsplit(address)
        path = parts.path if parts.path.startswith(_API) else _API + parts.path
        if parts.netloc or parts.scheme or not _DOWNLOADS.fullmatch(path):
            return None
        query = parse_qsl(parts.query, keep_blank_values=True)
        if any(key == "ticket" for key, _ in query):
            return None
        ticket = secrets.token_urlsafe(24)
        with self._lock:
            now = self._clock()
            self._held = {t: h for t, h in self._held.items() if h[0] > now}
            self._held[ticket] = (now + TICKET_TTL_S, path, urlencode(query), authorization)
        return f"{path}?{urlencode([*query, ('ticket', ticket)])}"

    def redeem(self, ticket: str, path: str, query: str) -> str | None:
        """The `Authorization` the ticket stands for, once; None for another address."""
        with self._lock:
            held = self._held.pop(ticket, None)
        if held is None or held[0] <= self._clock() or held[1:3] != (path, query):
            return None
        return held[3]


class TicketGate:
    """In front of the gate: a good ticket becomes the header of whoever asked for it, so what
    may be fetched, and what a move waits for, are decided as for any request."""

    def __init__(self, app, tickets: Tickets) -> None:
        self.app, self.tickets = app, tickets

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http" or b"ticket=" not in scope.get("query_string", b""):
            return await self.app(scope, receive, send)
        query = parse_qsl(scope["query_string"].decode("latin-1"), keep_blank_values=True)
        ticket = next((value for key, value in query if key == "ticket"), "")
        rest = urlencode([(key, value) for key, value in query if key != "ticket"])
        found = None
        if scope["method"] == "GET":
            found = self.tickets.redeem(ticket, scope["path"], rest)
        if found is None:
            said = "this download link has been used or has expired: start the download again"
            return await JSONResponse({"detail": said}, 401)(scope, receive, send)
        headers = [(k, v) for k, v in scope["headers"] if k != b"authorization"]
        headers.append((b"authorization", found.encode("latin-1")))
        await self.app(
            {**scope, "headers": headers, "query_string": rest.encode("latin-1")}, receive, send
        )


class _OnceFile(FileResponse):
    """A file that is removed when the answer ends, however it ends."""

    def __init__(self, path: Path, done: Callable[[Path], None], **kwargs) -> None:
        super().__init__(path, **kwargs)
        self.done = done

    async def __call__(self, scope, receive, send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            self.done(Path(self.path))


class Exports:
    """The export files of this Studio, in its catalogs' `.exports`."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._live: set[Path] = set()
        self._prepared: dict[str, tuple[float, Path, str, str, dict]] = {}  # last: headers

    def new(self, catalog: Path) -> Path:
        """A file no other request writes. What an earlier Studio left unfinished goes first."""
        shared = layout.of_catalog(catalog)
        shared.require("caches", write=True)
        folder = shared.where(".exports")
        folder.mkdir(parents=True, exist_ok=True)
        with self._lock:
            self._expire()
            self._sweep(folder)
            out = folder / f"{_PREFIX}{secrets.token_hex(12)}.zip"
            self._live.add(out)
        return out

    def _sweep(self, folder: Path) -> None:
        for left in folder.glob(f"{_PREFIX}*"):
            # A live export's own files carry its name: the zip and what is made beside it.
            if not any(left.name.startswith(live.name) for live in self._live):
                left.unlink(missing_ok=True)

    def _expire(self) -> None:
        now = self._clock()
        for key, (ends, path, *_) in list(self._prepared.items()):
            if ends <= now:
                del self._prepared[key]
                self._live.discard(path)
                path.unlink(missing_ok=True)

    def drop(self, path: Path) -> None:
        path.unlink(missing_ok=True)
        with self._lock:
            self._live.discard(path)

    def make(self, catalog: Path, write: Callable[[Path], None]) -> Path:
        """A new file, written by `write`; gone again when that fails."""
        out = self.new(catalog)
        try:
            write(out)
        except BaseException:
            self.drop(out)
            raise
        return out

    def model(self, out: Path, project, report: dict, prepare: bool) -> Response:
        """The model's zip itself, or, for a browser that reads the report first, where to
        fetch it."""
        name = f"{project.path.name}-model.zip"
        headers = {"X-Recce-Export": json.dumps(report)}
        if not prepare:
            return self.send(out, name, headers=headers)
        key = self.prepare(out, name, project.id, headers)
        path = f"/projects/{project.id}/model-export/{key}"
        return JSONResponse({"report": report, "download": path})

    def send(self, path: Path, name: str, **more) -> FileResponse:
        return _OnceFile(path, self.drop, media_type="application/zip", filename=name, **more)

    def prepare(self, path: Path, name: str, project_id: str, headers: dict) -> str:
        """Kept until it is fetched, once, by the project's id and the answer of this."""
        key = secrets.token_urlsafe(18)
        with self._lock:
            self._prepared[key] = (self._clock() + PREPARED_TTL_S, path, name, project_id, headers)
        return key

    def fetch(self, key: str, project_id: str) -> FileResponse | None:
        with self._lock:
            found = self._prepared.get(key)
            if found is None or found[3] != project_id or found[0] <= self._clock():
                return None
            del self._prepared[key]
        _, path, name, _, headers = found
        if not path.is_file():
            return None
        return self.send(path, name, headers=headers)
