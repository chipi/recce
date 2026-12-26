"""A project's name goes only to a server this Studio owns (ADR-0012)."""

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient
from svc_helpers import AUTH, make_app, upload
from test_fullpass import HEADER, FakeServer, start, wait_for
from test_servers import OWNERS, Studio, invitation, link, recce_server

from recon import tlspin
from recon.service import fullpass

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "fixtures" / "server"))
from tls_server import serve

API = "/api/v1"
PROJECT = SimpleNamespace(id="prj-abc123", name="Loft")


class Answers(FakeServer):
    """A server that answers `members/me` as told."""

    def __init__(self, me: httpx.Response | Exception) -> None:
        super().__init__()
        self.me = me

    def handle(self, request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/members/me"):
            if isinstance(self.me, Exception):
                raise self.me
            return self.me
        return super().handle(request)


@pytest.mark.parametrize(
    ("me", "name"),
    [
        (httpx.Response(200, json={"role": "owner"}), "Room"),
        (httpx.Response(200, json={"role": "member"}), ""),
        (httpx.Response(404), ""),  # a server from before members
        (httpx.Response(500), ""),
        (httpx.Response(200, content=b"<html>"), ""),
        (httpx.Response(200, json=["owner"]), ""),
        (httpx.ConnectError("gone for a moment"), ""),
    ],
    ids=["owner", "member", "older", "failing", "not-json", "not-a-record", "unreachable"],
)
def test_a_full_pass_sends_the_name_only_where_the_server_says_owner(tmp_path, me, name):
    fake = Answers(me)
    app = make_app(tmp_path, server_client_factory=fake.client, poll_interval_s=0.01)
    with TestClient(app, headers=AUTH) as c:
        pid = c.post(f"{API}/projects", json={"name": "Room"}).json()["id"]
        run = c.post(f"{API}/projects/{pid}/runs", json={"manifest": HEADER}).json()["run_id"]
        upload(c, pid, run, 1)
        wait_for(c, pid, start(c, pid))

    (sent,) = fake.jobs
    assert sent["project"] == {"id": pid, "name": name}
    assert "Room" in json.dumps(sent) if name else "Room" not in json.dumps(sent)


def test_a_real_server_tells_its_owner_from_one_it_invited(tmp_path):
    ident, app = recce_server(tmp_path, "farm")
    with (
        serve(app, ident) as server,
        Studio(tmp_path, "owner") as owner,
        Studio(tmp_path, "friend") as friend,
    ):
        mine = link(owner, server.url, ident.pin)["id"]
        line = invitation(owner, mine, server.url, "Ana")
        assert friend.post(f"{API}/servers/join", json={"line": line}).status_code == 200
        (joined,) = [t for t in friend.tokens() if t != OWNERS]

        def label(token):
            with tlspin.server_client(server.url, ident.pin) as client:
                client.base_url = f"{server.url}/server/v1/"
                client.headers["Authorization"] = f"Bearer {token}"
                return fullpass._label(PROJECT, client)["project"]["name"]

        assert (label(OWNERS), label(joined)) == ("Loft", "")
