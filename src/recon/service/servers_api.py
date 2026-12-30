"""The Studio's routes over the servers it is linked to: linking and leaving, each server's render
nodes, and what only a server's owner or one of its members may do there (RFC-0021).

No answer of these routes holds a token. What is asked of a server is asked with the link's own
token, and a server's refusal is passed on in its own words.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field, StrictBool, StrictInt

from recon import SERVER_PROTOCOL, limits, local
from recon.server.members import address_problem
from recon.service import install, servers
from recon.service import nodes as nodes_mod
from recon.service.network import is_loopback_host
from recon.service.tls import TlsIdentity
from recon.tlspin import forget_turned, server_client

log = logging.getLogger("recon.service")

INVITATION_PREFIX = "recce-invite:v1:"
# A dead server must not hold a page that lists several: (connect, read, write, pool) seconds.
SHORT = (3.0, 5.0, 5.0, 5.0)
# Ids go into a server's path: nothing that could name another route.
_SEGMENT = re.compile(r"[A-Za-z0-9_-]{1,64}")
_MOST_SAID = 300
_PARALLEL = 8

Factory = Callable[[str, str], httpx.Client]


class LinkBody(BaseModel):
    server: str
    token: str
    pin: str = ""
    label: str = ""


class PairCodeBody(BaseModel):
    server: str
    code: str
    pin: str = ""
    label: str = ""


class JoinBody(BaseModel):
    line: str


class DefaultBody(BaseModel):
    id: str


class LabelBody(BaseModel):
    label: str


class InviteBody(BaseModel):
    name: str = ""
    address: str
    # A member to give a new login to (a lost machine): the name is then the server's.
    member_id: str | None = None


class MeBody(BaseModel):
    allows_owner_access: StrictBool


class PublicUrlBody(BaseModel):
    url: str | None = None  # None: the server goes by the address it is asked at


class LimitsBody(BaseModel):
    weight: float | None = None
    max_running_jobs: int | None = None
    max_stored_gb: float | None = None
    max_open_jobs: int | None = None


class QueueBody(BaseModel):
    window_hours: float
    owner_hours: dict[str, str] | None


class ScoresBody(BaseModel):
    on: StrictBool


class CommandBody(BaseModel):
    kind: Literal["clear_cache", "reset", "set_limits"]
    params: dict[str, int | float] = Field(default_factory=dict, max_length=8)
    stop_task: StrictBool = False


class LateResultsBody(BaseModel):
    hours: StrictInt


def _text(value: object) -> str:
    """Words from another machine: printable, and no longer than a person reads."""
    return "".join(c for c in str(value) if c.isprintable())[:_MOST_SAID]


def _sentence(r: httpx.Response) -> str:
    try:
        said = r.json().get("detail")
    except (ValueError, AttributeError):
        said = None
    return _text(said or r.text or f"HTTP {r.status_code}")


def parse_invitation(line: str) -> tuple[str, str, str]:
    """(address, code, pin) of `recce-invite:v1:<address>:<code>:<pin>`. The address holds colons
    and the others none, so the line is read from its end."""
    line = "".join(line.split())  # a mail may have wrapped it
    if not line.startswith(INVITATION_PREFIX):
        raise servers.LinkError(f"not a Recce invitation: it starts {INVITATION_PREFIX}")
    parts = line.removeprefix(INVITATION_PREFIX).rsplit(":", 2)
    if len(parts) != 3 or not parts[0] or not parts[1]:
        raise servers.LinkError("the invitation is not whole: paste the line as it was given")
    at, code, pin = parts
    if pin in ("", "none"):
        raise servers.LinkError(
            "the invitation carries no certificate pin: ask for one from a server with TLS"
        )
    at, pin = servers.address(at, pin)
    return at, code, pin


def replaced_by(old: dict | None, server: str, pin: str) -> str | None:
    """The token a new link at the same place retires, when it may be sent there: never in the
    clear where it went encrypted, never to another key than the one it is pinned to."""
    if old is None:
        return None
    if old["server"].startswith("https://") and not server.startswith("https://"):
        return None
    if old["pin"] and old["pin"] != pin:
        return None
    return old["token"]


def view(home: Path, entry: dict) -> dict:
    """A link as it is shown: everything but the token."""
    chosen = servers.default(home)
    return {
        "id": entry["id"],
        "label": local.AWAY_LABEL if local.away(home, entry) else entry["label"],
        "server": entry["server"],
        "role": entry["role"],
        "default": bool(chosen) and chosen["id"] == entry["id"],
        "encrypted": entry["server"].startswith("https://"),
        "pin": entry["pin"],
        "member_id": entry.get("member_id"),
        "joined_at": entry["joined_at"],
    }


class Links:
    """What is asked of the linked servers."""

    def __init__(self, home: Path, factory: Factory) -> None:
        self.home, self.factory = home, factory

    def client(self, entry: dict) -> httpx.Client:
        return self.factory(entry["server"], entry["token"])

    def entry(self, server_id: str | None) -> dict:
        """The link asked for, or the default."""
        found = servers.get(self.home, server_id) if server_id else servers.default(self.home)
        if found is None:
            if server_id:
                raise HTTPException(404, "no such server")
            raise HTTPException(409, "no Recce server linked: add one in Settings")
        return found

    def relay(self, entry: dict, method: str, path: str, **kwargs) -> object:
        try:
            with self.client(entry) as client:
                r = client.request(method, path, timeout=SHORT, **kwargs)
            if r.status_code == 401:  # never passed on: the page would ask for the Studio's token
                raise HTTPException(502, f"the server {entry['label']} refuses this Studio's token")
            if r.status_code >= 400:
                raise HTTPException(r.status_code, _sentence(r))
            return r.json()
        except (httpx.HTTPError, ValueError, OSError) as exc:
            raise HTTPException(502, f"the Recce server did not answer: {_text(exc)}") from exc

    def probe(self, entry: dict) -> dict:
        """Whether the server answers, what it is, and what stands in the way of using it."""
        said: dict = {"reachable": False, "error": None, "name": None, "version": None,
                      "features": [], "warning": None}  # fmt: skip
        if local.away(self.home, entry):
            return said | {"error": local.AWAY}
        try:
            with self.client(entry) as client:
                r = client.get("health", timeout=SHORT)
                if r.status_code != 200:
                    return said | {"error": f"the server answered HTTP {r.status_code}"}
                health = r.json()
                said |= {
                    "reachable": True,
                    "name": _text(health.get("name") or "") or None,
                    "version": _text(health.get("version") or "") or None,
                    "features": [_text(f) for f in health.get("features") or []],
                }
                said["warning"] = self._warning(client, health.get("protocol"))
                said |= self._me(client, entry)
        except (httpx.HTTPError, ValueError, OSError, AttributeError, TypeError) as exc:
            said["error"] = _text(exc) or exc.__class__.__name__
        return said

    @staticmethod
    def _warning(client: httpx.Client, protocol: object) -> str | None:
        """Another protocol, or a token that is not a Studio's."""
        if protocol != SERVER_PROTOCOL:
            if isinstance(protocol, int) and protocol > SERVER_PROTOCOL:
                return "the Recce server is newer than this Studio: update the Studio"
            return "the Recce server is older than this Studio: update the server, then its nodes"
        status = client.get("nodes", timeout=SHORT).status_code
        if status == 403:
            return (
                "this token is a render node's, not a Studio's: make one with "
                "`recon server pair-code --studio`"
            )
        return "the Recce server refuses this token" if status == 401 else None

    def _me(self, client: httpx.Client, entry: dict) -> dict:
        """Who the server says this link is; its word on the role is kept."""
        r = client.get("members/me", timeout=SHORT)
        if r.status_code != 200:  # a server from before members
            return {}
        me = r.json()
        role = me.get("role")
        if role in ("owner", "member") and role != entry["role"]:
            entry["role"] = role
            servers.update(self.home, entry["id"], role=role)
        return {
            "member_name": _text(me.get("name") or "") or None,
            "allows_owner_access": bool(me.get("allows_owner_access")),
        }

    def shown(self, entry: dict) -> dict:
        said = self.probe(entry)
        return view(self.home, entry) | said

    def nodes_of(self, entry: dict) -> dict:
        out = view(self.home, entry)
        row = {k: out[k] for k in ("id", "label", "role", "default")}
        row |= {"reachable": False, "error": None, "nodes": [], "queue": [], "offered_stages": []}
        if local.away(self.home, entry):
            return row | {"error": local.AWAY}
        try:
            with self.client(entry) as client:
                r = client.get("nodes", timeout=SHORT)
            if r.status_code != 200:
                return row | {"error": _sentence(r)}
            found = r.json()
            return row | {
                "reachable": True,
                "nodes": list(found["nodes"]),
                "queue": list(found.get("queue") or []),
                "offered_stages": list(found.get("offered_stages") or []),
            }
        except (httpx.HTTPError, ValueError, OSError, KeyError, TypeError) as exc:
            return row | {"error": _text(exc) or exc.__class__.__name__}

    def all_nodes(self) -> list[dict]:
        found = servers.entries(self.home)
        if not found:
            return []
        with ThreadPoolExecutor(min(len(found), _PARALLEL)) as pool:
            return list(pool.map(self.nodes_of, found))

    def watched_nodes(self) -> list[dict]:
        """Every server's nodes for the node watcher: ids unique across servers."""
        rows = self.all_nodes()
        return [
            n
            | {"id": f"{row['id']}:{n['id']}"}
            | ({"name": f"{n['name']} ({row['label']})"} if len(rows) > 1 else {})
            for row in rows
            for n in row["nodes"]
        ]


def add_routes(  # noqa: C901 -- one closure holds the route table
    api: APIRouter,
    links: Links,
    owner: list,
    *,
    studio_name: str,
    phone_hosts: Callable[[], list[str]],
    machine_hosts: Callable[[], list[str]],
    scheme: str,
    port: int | None,
    tls: TlsIdentity | None,
    agent_dist: Path | None,
    more_of_nodes: Callable[[Path, list[dict]], dict] = lambda home, rows: {},
) -> None:
    home = links.home

    def linkable(server: str) -> None:
        """A member's token is its only way back to its data: it is not written over."""
        there = servers.at_place(home, server)
        if there and there["role"] == "member":
            raise HTTPException(
                409,
                f"this Studio is a member of that server already ({there['label']}): leave or"
                " forget it first",
            )

    def address_of(server: str, pin: str) -> tuple[str, str]:
        try:
            return servers.address(server, pin)
        except servers.LinkError as exc:
            raise HTTPException(422, str(exc)) from exc

    def retire(entry: dict, token: str) -> None:
        """The link stands whatever the answer: a login left behind is in the server's list."""
        try:
            links.relay(entry, "POST", "logins/replace", json={"replaces": token})
        except HTTPException as exc:
            log.warning("%s keeps the login this link replaced: %s", entry["label"], exc.detail)

    def link_by_token(body: LinkBody, make_default: bool) -> dict:
        server, pin = address_of(body.server, body.pin)
        linkable(server)
        old = servers.at_place(home, server)
        entry = servers.add(home, server, body.token.strip(), pin, label=body.label.strip(),
                            make_default=make_default)  # fmt: skip
        said = links.probe(entry)
        was = replaced_by(old, server, pin)
        if was and was != entry["token"] and said["reachable"] and not said["warning"]:
            retire(entry, was)
        if old is None and not body.label.strip() and said["name"]:
            entry = servers.name(home, entry["id"], said["name"]) or entry
        return view(home, entry) | said

    def redeem(server: str, pin: str, path: str, body: dict) -> dict:
        """A code exchanged for a token over the pinned connection."""
        forget_turned(server)
        try:
            with server_client(server, pin, timeout=10) as client:
                r = client.post(f"{server}/server/v1/{path}", json=body)
                # The old login is not one this code replaces (removed already, most often): the
                # code is unspent.
                if r.status_code == 409 and "replaces" in body:
                    body = {k: v for k, v in body.items() if k != "replaces"}
                    r = client.post(f"{server}/server/v1/{path}", json=body)
            if r.status_code != 200:
                raise HTTPException(422, f"the server refused the code: {_sentence(r)}")
            answer = r.json()
            if not isinstance(answer.get("token"), str):
                raise ValueError("the answer holds no token")
        except (httpx.HTTPError, ValueError, OSError, AttributeError) as exc:
            raise HTTPException(502, f"the server did not answer: {_text(exc)}") from exc
        return answer

    @api.get("/servers", dependencies=owner)
    def server_list() -> dict:
        found = servers.entries(home)
        if not found:
            return {"servers": []}
        with ThreadPoolExecutor(min(len(found), _PARALLEL)) as pool:
            return {"servers": list(pool.map(links.shown, found))}

    @api.post("/servers", dependencies=owner)
    def server_link(body: LinkBody) -> dict:
        return link_by_token(body, make_default=False)

    @api.post("/servers/pair", dependencies=owner)
    def server_pair(body: PairCodeBody) -> dict:
        server, pin = address_of(body.server, body.pin)
        if server.startswith("https://") and not pin:
            raise HTTPException(
                422,
                "an https server needs its certificate pin: `recon server pair-code --studio`"
                " prints it beside the code",
            )
        linkable(server)
        known = servers.at_place(home, server)
        sent = {"code": body.code.strip(), "client_name": studio_name[:128]}
        if was := replaced_by(known, server, pin):
            sent["replaces"] = was
        answer = redeem(server, pin, "pair", sent)
        if answer.get("role") != "studio":
            raise HTTPException(
                422,
                "this code pairs a render node, not a Studio: make one with "
                "`recon server pair-code --studio`",
            )
        entry = servers.add(home, server, answer["token"], pin, label=body.label.strip())
        if not known and not body.label.strip() and answer.get("server_name"):
            entry = servers.name(home, entry["id"], _text(answer["server_name"])) or entry
        return links.shown(entry)

    @api.post("/servers/join", dependencies=owner)
    def server_join(body: JoinBody) -> dict:
        try:
            server, code, pin = parse_invitation(body.line)
        except servers.LinkError as exc:
            raise HTTPException(422, str(exc)) from exc
        # Asked before the code is spent: it works once.
        if there := servers.at_place(home, server):
            raise HTTPException(
                409,
                f"this Studio is linked to that server already ({there['label']}): leave or forget"
                " it first",
            )
        answer = redeem(server, pin, "invitations/redeem", {"code": code})
        entry = servers.add(
            home,
            server,
            answer["token"],
            pin,
            role="member",
            member_id=_text(answer.get("member_id") or "") or None,
        )
        if answer.get("server_name"):
            entry = servers.name(home, entry["id"], _text(answer["server_name"])) or entry
        return links.shown(entry)

    @api.put("/servers/default", dependencies=owner)
    def server_default(body: DefaultBody) -> dict:
        if not servers.set_default(home, body.id):
            raise HTTPException(404, "no such server")
        return {"default": body.id}

    @api.patch("/servers/{server_id}", dependencies=owner)
    def server_rename(server_id: str, body: LabelBody) -> dict:
        label = body.label.strip()
        if not 0 < len(label) <= servers.MAX_LABEL_CHARS or not label.isprintable():
            raise HTTPException(422, f"a label is 1 to {servers.MAX_LABEL_CHARS} characters")
        entry = servers.update(home, server_id, label=label)
        if entry is None:
            raise HTTPException(404, "no such server")
        return view(home, entry)

    @api.delete("/servers/{server_id}", dependencies=owner)
    def server_remove(server_id: str, leave: bool = False, confirm: str = "") -> dict:
        entry = links.entry(server_id)
        deleted = None
        if leave:
            if entry["role"] != "member":
                raise HTTPException(409, "the server's owner cannot leave it: forget the link")
            if confirm != entry["label"]:
                raise HTTPException(
                    409,
                    "leaving deletes your jobs, shares and files on this server for good: confirm"
                    " with its label",
                )
            me = links.relay(entry, "GET", "members/me")
            deleted = links.relay(entry, "POST", "members/me/leave",
                                  params={"confirm": me["name"]})  # fmt: skip
        servers.remove(home, server_id)
        return {"removed": server_id, "deleted": deleted}

    def as_owner(server_id: str) -> dict:
        entry = links.entry(server_id)
        if entry["role"] != "owner":
            raise HTTPException(409, "only the server's owner may do this")
        return entry

    def as_member(server_id: str) -> dict:
        entry = links.entry(server_id)
        if entry["role"] != "member":
            raise HTTPException(409, "this Studio is not a member there: it owns the server")
        return entry

    def segment(value: str) -> str:
        if not _SEGMENT.fullmatch(value):
            raise HTTPException(404, "no such thing on that server")
        return value

    @api.get("/servers/{server_id}/addresses", dependencies=owner)
    def server_addresses(server_id: str) -> dict:
        """Where a friend's Studio could reach the server, to put in an invitation."""
        entry = as_owner(server_id)
        parts = urlsplit(entry["server"])
        found = [entry["server"]]
        own = machine_hosts()
        # This machine's other addresses reach the server only when it runs on this machine.
        if is_loopback_host(parts.hostname or "") or parts.hostname in own:
            at = f":{parts.port}" if parts.port else ""
            found += [f"{parts.scheme}://{f'[{h}]' if ':' in h else h}{at}" for h in own]
        return {"addresses": [a for a in dict.fromkeys(found) if address_problem(a) is None]}

    @api.get("/servers/{server_id}/invitations", dependencies=owner)
    def invitations(server_id: str) -> list:
        return links.relay(as_owner(server_id), "GET", "invitations")

    @api.post("/servers/{server_id}/invitations", dependencies=owner)
    def invite(server_id: str, body: InviteBody) -> dict:
        # No name beside a member id: a server from before this then refuses, instead of
        # inviting a stranger.
        who = {"member_id": body.member_id} if body.member_id else {"name": body.name.strip()}
        sent = who | {"address": body.address.strip()}
        return links.relay(as_owner(server_id), "POST", "invitations", json=sent)

    @api.delete("/servers/{server_id}/invitations/{invitation_id}", dependencies=owner)
    def withdraw(server_id: str, invitation_id: str) -> dict:
        path = f"invitations/{segment(invitation_id)}"
        return links.relay(as_owner(server_id), "DELETE", path)

    @api.get("/servers/{server_id}/members", dependencies=owner)
    def members(server_id: str) -> list:
        return links.relay(as_owner(server_id), "GET", "members")

    @api.delete("/servers/{server_id}/members/{member_id}", dependencies=owner)
    def member_remove(server_id: str, member_id: str, confirm: str = "") -> dict:
        path = f"members/{segment(member_id)}"
        return links.relay(as_owner(server_id), "DELETE", path, params={"confirm": confirm})

    @api.patch("/servers/{server_id}/members/{member_id}", dependencies=owner)
    def member_limits(server_id: str, member_id: str, body: LimitsBody) -> dict:
        sent = body.model_dump(exclude_unset=True)
        path = f"members/{segment(member_id)}"
        return links.relay(as_owner(server_id), "PATCH", path, json=sent)

    # A member is answered with its own records, the owner with everyone's: the server's rule.
    @api.get("/servers/{server_id}/usage", dependencies=owner)
    def usage(
        server_id: str,
        since: str | None = Query(None, alias="from", max_length=40),
        to: str | None = Query(None, max_length=40),
        by: str = Query("member", max_length=40),
    ) -> dict:
        asked = {"from": since, "to": to, "by": by}
        params = {k: v for k, v in asked.items() if v}
        return links.relay(links.entry(server_id), "GET", "usage", params=params)

    @api.get("/servers/{server_id}/queue", dependencies=owner)
    def queue_settings(server_id: str) -> dict:
        return links.relay(as_owner(server_id), "GET", "settings/queue")

    @api.put("/servers/{server_id}/queue", dependencies=owner)
    def set_queue_settings(server_id: str, body: QueueBody) -> dict:
        sent = body.model_dump()
        return links.relay(as_owner(server_id), "PUT", "settings/queue", json=sent)

    @api.get("/servers/{server_id}/scores", dependencies=owner)
    def score_settings(server_id: str) -> dict:
        return links.relay(as_owner(server_id), "GET", "settings/scores")

    @api.put("/servers/{server_id}/scores", dependencies=owner)
    def set_score_settings(server_id: str, body: ScoresBody) -> dict:
        sent = body.model_dump()
        return links.relay(as_owner(server_id), "PUT", "settings/scores", json=sent)

    @api.get("/servers/{server_id}/late-results", dependencies=owner)
    def late_results(server_id: str) -> dict:
        return links.relay(as_owner(server_id), "GET", "settings/late-results")

    @api.put("/servers/{server_id}/late-results", dependencies=owner)
    def set_late_results(server_id: str, body: LateResultsBody) -> dict:
        sent = body.model_dump()
        return links.relay(as_owner(server_id), "PUT", "settings/late-results", json=sent)

    @api.get("/servers/{server_id}/public-url", dependencies=owner)
    def public_url(server_id: str) -> dict:
        return links.relay(as_owner(server_id), "GET", "settings/public-url")

    @api.put("/servers/{server_id}/public-url", dependencies=owner)
    def set_public_url(server_id: str, body: PublicUrlBody) -> dict:
        sent = body.model_dump()
        return links.relay(as_owner(server_id), "PUT", "settings/public-url", json=sent)

    @api.get("/servers/{server_id}/logins", dependencies=owner)
    def logins(server_id: str) -> list:
        return links.relay(as_owner(server_id), "GET", "logins")

    @api.delete("/servers/{server_id}/logins/{login_id}", dependencies=owner)
    def login_remove(server_id: str, login_id: str) -> dict:
        return links.relay(as_owner(server_id), "DELETE", f"logins/{segment(login_id)}")

    @api.get("/servers/{server_id}/me", dependencies=owner)
    def me(server_id: str) -> dict:
        return links.relay(as_member(server_id), "GET", "members/me")

    @api.patch("/servers/{server_id}/me", dependencies=owner)
    def set_me(server_id: str, body: MeBody) -> dict:
        return links.relay(as_member(server_id), "PATCH", "members/me", json=body.model_dump())

    # /server: the default link alone, as before the list.

    def default_view() -> dict:
        entry = servers.default(home)
        if entry is None:
            return {"server": None}
        said = links.probe(entry)
        kept = ("name", "version", "warning", "error")
        return {"server": entry["server"], "reachable": said["reachable"]} | {
            k: said[k] for k in kept if said[k]
        }

    @api.get("/server")
    def server_saved() -> dict:
        return default_view()

    @api.post("/server", dependencies=owner)
    def server_save(body: LinkBody) -> dict:
        link_by_token(body, make_default=True)
        return default_view()

    @api.delete("/server", dependencies=owner)
    def server_forget() -> dict:
        nodes_mod.forget(home)
        return {"server": None}

    # Render nodes. A node is never reached: what is asked here goes to its server.

    def steered(server: str | None) -> dict:
        entry = links.entry(server)
        if entry["role"] != "owner":
            raise HTTPException(409, "only the server's owner steers its nodes")
        return entry

    @api.get("/nodes")
    def nodes_list() -> dict:
        built = install.manifest(agent_dist or install.default_dist())
        rows = links.all_nodes()
        return {
            "servers": rows,
            "studio_build": built and built.get("build"),
            "this_computer": local.status(home),
        } | more_of_nodes(home, rows)

    @api.post("/nodes/{node_id}/commands", dependencies=owner)
    def node_command(node_id: str, body: CommandBody, server: str | None = None) -> dict:
        # The same bounds as the server and the node hold; only the node knows its disk's room.
        if body.kind == "set_limits" and (problem := limits.node_limits_problem(body.params)):
            raise HTTPException(422, problem)
        path = f"nodes/{segment(node_id)}/commands"
        return links.relay(steered(server), "POST", path, json=body.model_dump())

    @api.post("/nodes/{node_id}/{action}", dependencies=owner)
    def node_action(node_id: str, action: str, server: str | None = None) -> dict:
        if action not in ("pause", "resume"):
            raise HTTPException(404, "action must be pause or resume")
        return links.relay(steered(server), "POST", f"nodes/{segment(node_id)}/{action}")

    @api.delete("/nodes/{node_id}", dependencies=owner)
    def node_unpair(node_id: str, server: str | None = None) -> dict:
        return links.relay(steered(server), "DELETE", f"nodes/{segment(node_id)}")

    @api.post("/nodes/pair-code", dependencies=owner)
    def node_pair_code(request: Request, server: str | None = None) -> dict:
        saved = steered(server)
        if local.link.is_local(home, saved):
            raise HTTPException(409, "the server of this computer takes no other computers")
        at, server_pin = saved["server"], saved["pin"]
        try:
            code = nodes_mod.pair_code(at, server_pin)
        except nodes_mod.NoServerError as exc:
            raise HTTPException(409, str(exc)) from exc
        # The one line to run on the new node, per address this Studio answers on there.
        used_port = port or request.url.port or 80
        pin = install.curl_pin(tls)
        studios = [f"{scheme}://{h}:{used_port}" for h in phone_hosts()]
        built = install.manifest(agent_dist or install.default_dist())
        lines = [
            {
                "studio": s,
                "line": install.install_line(s, pin, at, code["code"], server_pin=server_pin),
            }
            for s in studios
        ]
        # The server hands out the same build to a node that reaches only its port.
        if built and install.server_build(at, server_pin) == built.get("build"):
            via = install.install_line(
                at, install.curl_form(server_pin), at, code["code"], server_pin=server_pin
            )
            lines.append({"studio": at, "line": via, "via": "server"})
        return {
            **code,
            "server": at,
            "build": built and built.get("build"),
            "install": lines if built else [],
        }
