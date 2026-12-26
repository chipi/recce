"""Who may call each route, and how much they may send (RFC-0022 sections 7 and 9).

Every endpoint declares its caller with `caller(...)`; `Guard` checks it, and the body's size,
before anything is read or parsed. A route that declares nothing is refused.
"""

from __future__ import annotations

import asyncio
import re
from collections import Counter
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
# What the server's own machine calls itself. A page rebound to 127.0.0.1 names its own host.
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "[::1]"}
_HOST = re.compile(rb"(\[[^\]]*\]|[^:\[\]]+)(?::[0-9]{1,5})?")
UNAUTHENTICATED_BODY_S = 30.0  # for the whole body of a caller without a token
BODY_IDLE_S = 60.0  # between two pieces of anyone else's
UNAUTHENTICATED_BODIES = 16  # read at once, each up to the JSON cap
PER_SOURCE_BODIES = 4  # of them from one address, so that one cannot hold them all
# The server's own secret, in its data folder, which only its user reads: what makes a caller on
# this machine the owner's and not merely another of its users (m4).
OWNER_KEY = "owner.key"
OWNER_HEADER = "x-recce-owner"


class Bodies:
    """The slots for bodies read from callers without a token."""

    def __init__(self) -> None:
        self.by_source: Counter = Counter()

    def take(self, source: str) -> bool:
        full = self.by_source.total() >= UNAUTHENTICATED_BODIES
        if full or self.by_source[source] >= PER_SOURCE_BODIES:
            return False
        self.by_source[source] += 1
        return True

    def give(self, source: str) -> None:
        self.by_source[source] -= 1
        if not self.by_source[source]:
            del self.by_source[source]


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


async def _read(scope, receive, cap: int, idle_s: float | None = None) -> bytes | None:
    """The whole body, never holding more than the cap and one piece."""
    said = dict(scope["headers"]).get(b"content-length", b"")
    if said.isdigit() and int(said) > cap:
        raise _TooBigError
    body, more = bytearray(), True
    while more:
        message = await asyncio.wait_for(receive(), idle_s)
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
        self._bodies = Bodies()

    @staticmethod
    def _not_the_owner(scope) -> str | None:
        client, headers = scope.get("client"), scope["headers"]
        names = [name for name, _ in headers]
        if not client or client[0] not in LOOPBACK or any(n in FORWARDED for n in names):
            return "pairing can only be started from the server's own machine"
        if b"origin" in names:  # a browser says where its page is from; the command line does not
            return "a web page may not do this: use `recon server` on the server's machine"
        found = _HOST.fullmatch(dict(headers).get(b"host", b""))
        host = found[1].decode("latin-1").lower() if found else ""
        if host in LOOPBACK_HOSTS or (client[0] == "testclient" and host == "testserver"):
            return None
        return "ask the server as 127.0.0.1 or localhost"

    def _refusal(self, rule: Rule | None, scope) -> tuple[int, str] | None:
        if rule is None:
            return 403, "this route declares no caller"
        if rule.caller == "public":
            return None
        if rule.caller == "owner":
            why = self._not_the_owner(scope)
            return (403, why) if why else None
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
        body = await self._body(rule, scope, receive, refuse)
        if body is not None:  # else refused, or the client went away
            await self.app(scope, _replay(body, receive), send)

    async def _body(self, rule: Rule, scope, receive, refuse) -> bytes | None:
        """The request's body within its cap and its time; None when it is not to go on."""
        cap = self.caps[rule.body]
        headers = dict(scope["headers"])
        bodiless = (
            scope["method"] in ("GET", "HEAD")
            and b"content-length" not in headers
            and b"transfer-encoding" not in headers
        )
        anyone = rule.caller in ("public", "owner") and not bodiless
        source = (scope.get("client") or ("",))[0]
        if anyone and not self._bodies.take(source):
            await refuse(503, "too many requests at once: try again")
            return None
        try:
            if anyone:
                return await asyncio.wait_for(_read(scope, receive, cap), UNAUTHENTICATED_BODY_S)
            return await _read(scope, receive, cap, BODY_IDLE_S)
        except _TooBigError:
            await refuse(413, f"the request body is over the limit of {cap} bytes")
        except TimeoutError:
            await refuse(408, "the request body did not arrive in time")
        finally:
            if anyone:
                self._bodies.give(source)
        return None
