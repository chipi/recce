"""Who may call each route, and how much they may send (RFC-0022 sections 7 and 9).

Every endpoint declares its caller with `caller(...)`; `Guard` checks it, and the body's size,
before anything is read or parsed. A route that declares nothing is refused.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse
from starlette.routing import Match

# What a proxy adds. A forwarder on this machine makes every caller look local, so a request that
# says it was forwarded is not the owner's.
FORWARDED = (b"forwarded", b"x-forwarded-for", b"x-real-ip")
CALLERS = (
    "public",  # anyone who reaches the server
    "owner",  # loopback only: the server's own machine
    "paired",  # any token
    "studio",  # a Studio's token, or one from before roles
    "admin",  # a Studio token of the server's owner, from any machine
    "node",  # a node's token, or one from before roles
)
LOOPBACK = {"127.0.0.1", "::1", "localhost", "testclient"}


@dataclass(frozen=True)
class Rule:
    caller: str
    # The name of the body's cap; "stream": the endpoint counts what it reads itself.
    body: str = "json"


def declare(endpoint: Callable, who: str, body: str = "json") -> None:
    if who not in CALLERS:
        raise ValueError(f"unknown caller {who!r}")
    endpoint.__caller__ = Rule(who, body)


def caller(who: str, body: str = "json") -> Callable[[Callable], Callable]:
    def mark(endpoint: Callable) -> Callable:
        declare(endpoint, who, body)
        return endpoint

    return mark


def _rule_of(route: object) -> Rule | None:
    return getattr(getattr(route, "endpoint", None), "__caller__", None)


def caller_of(route: object) -> str | None:
    rule = _rule_of(route)
    return rule.caller if rule else None


class _TooBigError(Exception):
    pass


async def _read(scope, receive, cap: int) -> bytes | None:
    """The whole body, never holding more than the cap and one piece."""
    said = dict(scope["headers"]).get(b"content-length", b"")
    if said.isdigit() and int(said) > cap:
        raise _TooBigError
    body, more = bytearray(), True
    while more:
        message = await receive()
        if message["type"] != "http.request":
            return None
        body += message.get("body", b"")
        more = message.get("more_body", False)
        if len(body) > cap:
            raise _TooBigError
    return bytes(body)


def _replay(body: bytes, receive):
    """The body already read, then whatever the connection says next."""
    sent = False

    async def replay():
        nonlocal sent
        if sent:
            return await receive()
        sent = True
        return {"type": "http.request", "body": body, "more_body": False}

    return replay


class Guard:
    """ASGI middleware. `pairing_of(token)` answers
    `(token_sha256, {"role", "member_id", "admin"})` or None."""

    def __init__(self, app, routes: list, pairing_of: Callable, caps: dict[str, int]) -> None:
        self.app, self.routes, self.pairing_of, self.caps = app, routes, pairing_of, caps

    def _refusal(self, rule: Rule | None, scope) -> tuple[int, str] | None:
        if rule is None:
            return 403, "this route declares no caller"
        if rule.caller == "public":
            return None
        if rule.caller == "owner":
            client = scope.get("client")
            forwarded = any(name in FORWARDED for name, _ in scope["headers"])
            if client and client[0] in LOOPBACK and not forwarded:
                return None
            return 403, "pairing can only be started from the server's own machine"
        header = dict(scope["headers"]).get(b"authorization", b"").decode("latin-1")
        scheme, _, token = header.partition(" ")
        found = self.pairing_of(token) if scheme.lower() == "bearer" else None
        if found is None:
            return 401, "missing or unknown bearer token"
        sha, pairing = found
        role = pairing["role"]
        # No role: a pairing from before roles, which keeps what it could do.
        if rule.caller == "admin":
            if not pairing["admin"]:
                return 403, "this needs the Studio token of the server's owner"
        elif rule.caller != "paired" and role not in (None, rule.caller):
            return 403, f"this needs a {rule.caller} token"
        state = scope.setdefault("state", {})
        state["token_sha"], state["role"] = sha, role
        state["member_id"], state["admin"] = pairing["member_id"], pairing["admin"]
        return None

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            if scope["type"] == "lifespan":
                await self.app(scope, receive, send)
            return
        route = next((r for r in self.routes if r.matches(scope)[0] == Match.FULL), None)
        if route is None:  # no such path or method: the router says so
            await self.app(scope, receive, send)
            return
        rule = _rule_of(route)

        async def refuse(status: int, detail: str) -> None:
            await JSONResponse({"detail": detail}, status)(scope, receive, send)

        if refusal := await run_in_threadpool(self._refusal, rule, scope):
            await refuse(*refusal)
            return
        if rule.body == "stream":
            await self.app(scope, receive, send)
            return
        cap = self.caps[rule.body]
        try:
            body = await _read(scope, receive, cap)
        except _TooBigError:
            await refuse(413, f"the request body is over the limit of {cap} bytes")
            return
        if body is not None:  # else the client went away
            await self.app(scope, _replay(body, receive), send)
