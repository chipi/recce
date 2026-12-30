"""In front of every route, before a body is read: who is asking, and how much they may send
(RFC-0022 sections 7 and 9). A plain ASGI layer: nothing is buffered.

Who may call what is `recon.service.auth.ROUTES`; a route not listed there is the owner's. An
agent login is judged by `AGENT_ROUTES` alone, and a route not listed there refuses it.
"""

import shutil
import sys
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
from fastapi.routing import iter_route_contexts
from starlette.routing import compile_path

from recon import limits
from recon.project import layout
from recon.service import redact
from recon.service.auth import AGENT_ROUTES, ROUTES, Auth
from recon.service.moving import Quiet

# What the phone and the Studio agree on. PHONE_API goes up when an answer a phone reads changes
# shape; an app that names one below MIN_APP_API is told to update.
PHONE_API = 1
MIN_APP_API = 1
_APP_API = b"x-recce-app-api"
_API = "/api/"
_PROJECTS = "/api/v1/projects"
_PROJECT = _PROJECTS + "/{project_id}"
# Where an agent reads a project: a move waits for these as for the other routes of a project.
_AGENT_PROJECT = "/api/v1/agent-view/projects/{project_id}"
# Set on a request the gate admits as an agent's: what a handler that serves agents looks for. No
# client can set it.
AGENT = "recce.agent"
# What would take files from under a move that is not over, or add to what it takes. A phone's
# routes answer 503, which it tries again; it drops what a 4xx refuses.
_HELD: dict[tuple[str, str], int] = {
    ("DELETE", _PROJECT): 409,
    ("DELETE", _PROJECT + "/runs/{run_id}"): 409,
    ("POST", _PROJECT + "/photos/delete-rejected"): 409,
    ("POST", _PROJECT + "/trash/{batch}/restore"): 409,
    ("DELETE", _PROJECT + "/trash/{batch}"): 409,
    ("POST", _PROJECT + "/import"): 409,
    ("POST", _PROJECTS + "/import-archive"): 409,
    ("POST", _PROJECT + "/runs"): 503,
    ("POST", _PROJECT + "/uploads"): 503,
}
_CATCH_ALL = "/{path:path}"
_PHOTOGRAPHS = {
    "/api/v1/projects/{project_id}/runs/{run_id}/photos",
    "/api/v1/projects/{project_id}/uploads/{upload_id}/files",
    "/api/v1/develop/presets/import",
}
_ARCHIVE = "/api/v1/projects/import-archive"
# A catalog's backup may be of any size; the route stops it at the room on its catalog's disk.
_BACKUP = "/api/v1/catalogs/{catalog_id}/backup/import"
_VIDEO = "/api/v1/projects/{project_id}/uploads/{upload_id}/videos"
# A run's ledger: three items a photograph, each an id, a hash and a size.
_END = "/api/v1/projects/{project_id}/runs/{run_id}/end"
LEDGER_BODY_BYTES = limits.PHOTOGRAPHS * 3 * 220
_compiled = lru_cache(maxsize=None)(lambda template: compile_path(template)[0])


class _TooLarge(HTTPException):
    def __init__(self) -> None:
        super().__init__(413, "the request body is too large", headers={"Connection": "close"})


def _without_paths(send):
    """What a phone is answered, this machine's paths left out (`recon.service.redact`)."""
    held: dict = {}

    async def sent(message):
        if message["type"] == "http.response.start":
            headers = dict(message["headers"])
            kind = headers.get(b"content-type", b"").split(b";")[0]
            if kind == b"application/json":
                held.update(start=message, body=bytearray())
                return
            held["events"] = kind == b"text/event-stream"
        elif message["type"] == "http.response.body":
            if "start" in held:
                held["body"] += message.get("body", b"")
                if message.get("more_body"):
                    return
                body = redact.body(bytes(held["body"]))
                start = held.pop("start")
                headers = [(k, v) for k, v in start["headers"] if k.lower() != b"content-length"]
                headers.append((b"content-length", str(len(body)).encode()))
                await send({**start, "headers": headers})
                await send({"type": "http.response.body", "body": body})
                return
            if held.get("events") and message.get("body"):
                message = {**message, "body": redact.event(message["body"])}
        await send(message)

    return sent


def _too_old(route: tuple, app_api: bytes) -> tuple | None:
    """A phone's route, asked by an app older than this Studio serves."""
    if ROUTES.get(route) == "phone" and app_api.isdigit() and int(app_api) < MIN_APP_API:
        return 426, "this app is too old for this Studio: update the app", {}
    return None


class Gate:
    def __init__(
        self,
        app,
        api: FastAPI,
        auth: Auth,
        catalog_root: Callable[[], Path],
        quiet: Quiet,
        unfinished: Callable[[Path], tuple[str, str] | None],
        answers_for: Callable[[dict[str, str]], Path | None],
        also_public: frozenset[tuple[str, str]] = frozenset(),
    ) -> None:
        self.also_public = also_public
        self.app, self.api, self.auth, self.catalog_root = app, api, auth, catalog_root
        self.quiet, self.unfinished, self.answers_for = quiet, unfinished, answers_for

    def _route(self, method: str, path: str) -> str | None:
        """The template of the route that will answer, as Starlette matches them: in order."""
        for route in iter_route_contexts(self.api.routes):
            # The web UI's catch-all answers no API address.
            if route.path == _CATCH_ALL and path.startswith(_API):
                continue
            if method in (route.methods or ()) and _compiled(route.path).match(path):
                return route.path
        return None

    def _refusal(
        self,
        method: str,
        path: str,
        template: str | None,
        token: str | None,
        agent: dict | None,
    ):
        caller = None if template is None else ROUTES.get((method, template), "owner")
        if (method, template) in self.also_public:
            caller = "public"
        if caller == "public" or (caller is None and not path.startswith(_API)):
            return None
        if agent is not None:
            needs = AGENT_ROUTES.get((method, template))
            if needs is None:
                return 403, "an agent login may not do this", {}
            if needs != "read" and agent["scope"] != "act":
                return 403, "this agent login may only read", {}
            return None
        if not self.auth.known(token):
            return 401, "bearer token required", {"WWW-Authenticate": "Bearer"}
        if caller == "owner" and not self.auth.is_launch(token):
            what = "changes catalogs" if "/catalogs" in template else "may do this"
            return 403, f"only the Studio itself {what}", {}
        return None

    def _agent(self, token: str | None) -> dict | None:
        """The agent login the token is of; the Studio's own and a phone's are of none."""
        if token is None or self.auth.known(token):
            return None
        return self.auth.agents.find(token)

    def _admit(self, scope, agent: dict | None, route: tuple) -> None:
        """Tells the handler of a listed route that an agent asks."""
        if agent is not None and route in AGENT_ROUTES:
            scope[AGENT] = agent
            self.auth.agents.used(agent["id"])

    def _cap(self, template: str | None) -> int:
        if template == _BACKUP:
            return sys.maxsize
        if template in _PHOTOGRAPHS:
            return limits.PHOTOGRAPH_BYTES + limits.MULTIPART_MARGIN_BYTES
        if template in (_ARCHIVE, _VIDEO):
            try:
                free = self._free(template)
            except OSError:  # its disk is out: the route says so, to a small body
                return limits.JSON_BODY_BYTES
            room = max(free - limits.FREE_RESERVE_BYTES, 0)
            if template == _VIDEO:
                return min(room, limits.VIDEO_BYTES + limits.MULTIPART_MARGIN_BYTES)
            return room
        if template == _END:
            return LEDGER_BODY_BYTES
        return limits.JSON_BODY_BYTES

    def _free(self, template: str) -> int:
        """The room for a body that is staged with the caches and kept with the originals:
        the smaller of the two disks. LocationError when one of them cannot be written."""
        root = self.catalog_root()
        found = [shutil.disk_usage(root).free]
        shared = layout.of_catalog(root)
        kinds = ["originals", "caches"] + (["results"] if template == _ARCHIVE else [])
        for kind in kinds:
            if shared.location(kind) is None:
                continue
            shared.require(kind, write=True)
            found.append(shutil.disk_usage(shared.location(kind)).free)
        if len(found) > 1 and all(shared.location(k) is not None for k in ("originals", "caches")):
            found = found[1:]  # nothing of the body lands in the catalog's own folder
        return min(found)

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = dict(scope["headers"])
        authorization = headers.get(b"authorization", b"").decode("latin-1")
        token = authorization[7:].strip() if authorization[:7].lower() == "bearer " else None
        method = scope["method"]
        # As Starlette routes it: without the prefix a proxy is served under.
        path = scope["path"].removeprefix(scope.get("root_path", "")) or "/"
        template = self._route(method, path)
        unavailable = None
        try:
            cap = self._cap(template)
        except layout.LocationError as exc:
            cap, unavailable = limits.JSON_BODY_BYTES, (503, str(exc), {})
        agent = self._agent(token)
        refusal = self._refusal(method, path, template, token, agent) or unavailable
        phone = token is not None and not self.auth.is_launch(token)
        refusal = refusal or _too_old((method, template), headers.get(_APP_API, b"").strip())
        declared = headers.get(b"content-length", b"")
        if refusal is None and declared.isdigit() and int(declared) > cap:
            refusal = 413, "the request body is too large", {}
        if refusal is not None:
            status, detail, extra = refusal
            answer = JSONResponse({"detail": detail}, status, {**extra, "Connection": "close"})
            return await answer(scope, receive, send)
        if phone:
            send = _without_paths(send)
        self._admit(scope, agent, (method, template))
        read = 0

        async def counted():
            nonlocal read
            message = await receive()
            if message["type"] == "http.request":
                read += len(message.get("body", b""))
                if read > cap:
                    raise _TooLarge
            return message

        # A move waits for the requests in its catalog and refuses new ones; an event stream
        # reads no file and never ends, so it is not waited for.
        if template is None or not template.startswith((_PROJECTS, _AGENT_PROJECT)):
            return await self.app(scope, counted, send)
        await self._in_catalog(template, path, scope, counted, send)

    async def _in_catalog(self, template: str, path: str, scope, receive, send) -> None:
        # An upload or an open run left in another catalog is answered there.
        params = _compiled(template).match(path).groupdict()
        root = self.answers_for(params) or self.catalog_root()
        status = _HELD.get((scope["method"], template))
        if status is not None and (open_move := self.unfinished(root)):
            move_id, why = open_move
            answer = JSONResponse({"detail": why, "move": move_id}, status, {"Connection": "close"})
            return await answer(scope, receive, send)
        counts = not template.endswith("/events")
        held = self.quiet.enter(root, template) if counts else self.quiet.blocked(root)
        if held:
            move_id, why = held
            answer = JSONResponse({"detail": why, "move": move_id}, 503, {"Connection": "close"})
            return await answer(scope, receive, send)
        try:
            await self.app(scope, receive, send)
        finally:
            if counts:
                self.quiet.leave(root, template)
