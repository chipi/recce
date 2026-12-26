"""A Studio linked to several Recce servers: the list, how one is joined, and which of them each
pass, share and action goes to (RFC-0021)."""

import hashlib
import json
import os
import sys
import time
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from svc_helpers import AUTH, HEADER, TOKEN, make_app, upload
from test_fullpass import SERVER_TOKEN, FakeServer, wait_for

from recon import tlspin
from recon.project import Project
from recon.server import ServerConfig, create_app
from recon.service import servers
from recon.service.servers_api import replaced_by

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "fixtures" / "server"))
from tls_server import serve

API = "/api/v1"
B = "/server/v1"
OWNERS = "the-owners-token"
A_URL, B_URL = "http://a.test:9000", "http://b.test:9000"


class Studio(TestClient):
    """A Studio's page: every answer it was given is kept."""

    def __init__(self, tmp_path: Path, name: str = "studio", **kw) -> None:
        self.home = tmp_path / name / "home"
        app = make_app(tmp_path / name, studio_name=name, **kw)
        super().__init__(app, headers=AUTH)
        self.answers: list[str] = []

    def request(self, *args, **kw):
        response = super().request(*args, **kw)
        self.answers.append(response.text)
        return response

    def tokens(self) -> list[str]:
        return [s["token"] for s in servers.entries(self.home)]


# Each test server's secret by its pin: what `recon server pair-code` reads in its data folder.
_OWNER_KEYS: dict[str, Path] = {}


def recce_server(tmp_path: Path, name: str):
    ident = tlspin.load_or_create(tmp_path / f"{name}-tls", ["render.example.net"])
    config = ServerConfig(
        root=tmp_path / name, server_name=name, tls_cert=ident.cert_path, tls_key=ident.key_path
    )
    app = create_app(config)
    _OWNER_KEYS[ident.pin] = config.root / "owner.key"
    app.state.coordinator.add_token(hashlib.sha256(OWNERS.encode()).hexdigest(), "studio", "studio")
    return ident, app


def pairing_code(url: str, pin: str, role: str = "studio") -> str:
    with tlspin.server_client(url, pin) as client:
        ours = {"X-Recce-Owner": _OWNER_KEYS[pin].read_text()}
        started = client.post(f"{url}{B}/pairing/start", json={"role": role}, headers=ours)
        return started.json()["code"]


def node(url: str, pin: str, name: str) -> None:
    with tlspin.server_client(url, pin) as client:
        code = pairing_code(url, pin, "node")
        token = client.post(f"{url}{B}/pair", json={"code": code, "client_name": name})
        client.post(
            f"{url}{B}/agents/register",
            json={"name": name, "stages": ["mesh/tsdf"], "versions": {}},
            headers={"Authorization": f"Bearer {token.json()['token']}"},
        ).raise_for_status()


def link(studio: Studio, url: str, pin: str = "", token: str = OWNERS) -> dict:
    got = studio.post(f"{API}/servers", json={"server": url, "token": token, "pin": pin})
    assert got.status_code == 200, got.text
    return got.json()


def invitation(owner: Studio, server_id: str, url: str, name: str) -> str:
    """An invitation as the owner makes it, turned to the test server's loopback address: the
    server invites to no such address itself."""
    port = url.rsplit(":", 1)[1]
    body = {"name": name, "address": f"https://render.example.net:{port}"}
    made = owner.post(f"{API}/servers/{server_id}/invitations", json=body)
    assert made.status_code == 200, made.text
    return made.json()["line"].replace("render.example.net", "127.0.0.1")


# The list


def test_the_one_link_from_before_becomes_the_first_entry_and_stays_mirrored(tmp_path):
    home = tmp_path / "studio" / "home"
    home.mkdir(parents=True)
    (home / "server.json").write_text(json.dumps({"server": "http://old:8711", "token": "t"}))
    with Studio(tmp_path) as c:
        (first,) = c.get(f"{API}/servers").json()["servers"]
        assert (first["server"], first["role"], first["default"]) == (
            "http://old:8711",
            "owner",
            True,
        )
        assert first["encrypted"] is False and first["reachable"] is False and first["error"]
        for name in ("servers.json", "server.json"):
            assert oct(os.stat(home / name).st_mode & 0o777) == "0o600"

        second = link(c, "http://127.0.0.1:1")
        assert second["default"] is False
        assert json.loads((home / "server.json").read_text())["server"] == "http://old:8711"
        assert c.put(f"{API}/servers/default", json={"id": second["id"]}).status_code == 200
        assert json.loads((home / "server.json").read_text())["server"] == "http://127.0.0.1:1"

        assert c.delete(f"{API}/servers/{second['id']}").status_code == 200
        assert json.loads((home / "server.json").read_text())["server"] == "http://old:8711"
        c.delete(f"{API}/servers/{first['id']}")
        assert not (home / "server.json").exists()
        assert c.get(f"{API}/servers").json() == {"servers": []}
        assert "t" not in [s.get("token") for s in servers.entries(home)]


def test_one_link_for_one_host_and_port_and_labels(tmp_path):
    with Studio(tmp_path) as c:
        first = link(c, "HTTP://Box.Test:80/")
        assert first["server"] == "http://box.test" and first["label"] == "box.test"
        again = link(c, "http://box.test")
        assert again["id"] == first["id"] and len(servers.entries(c.home)) == 1
        renamed = c.patch(f"{API}/servers/{first['id']}", json={"label": " The box "}).json()
        assert renamed["label"] == "The box" and "token" not in renamed
        assert c.patch(f"{API}/servers/{first['id']}", json={"label": ""}).status_code == 422
        assert c.patch(f"{API}/servers/nope", json={"label": "x"}).status_code == 404
        # Every server calls itself "recce-server" unless told otherwise.
        twin = c.post(
            f"{API}/servers", json={"server": "http://b:1", "token": "t", "label": "The box"}
        )
        assert twin.json()["label"] == "The box (b:1)"
        c.delete(f"{API}/servers/{twin.json()['id']}")
        for bad in ("ftp://x", "http://u:p@box.test", "http://box.test?q=1", "box.test"):
            got = c.post(f"{API}/servers", json={"server": bad, "token": "t"})
            assert got.status_code == 422, bad


@pytest.mark.parametrize(
    "recorded, linked, same",
    [
        ("http://h:8711", "https://h:8711", True),
        ("https://H:443/", "https://h", True),
        ("https://h:8711", "http://h:8711", False),
        ("http://h:8711", "https://h:8712", False),
        ("http://h:8711", "https://other:8711", False),
    ],
)
def test_the_address_a_job_recorded_finds_its_link(tmp_path, recorded, linked, same):
    servers.add(tmp_path, linked, "t")
    assert bool(servers.find(tmp_path, recorded)) is same


@pytest.mark.parametrize(
    "default, ran, goes",
    [
        ("owner", None, "usual"),
        ("owner", "owner", "ran"),
        ("member", "owner", "ran"),
        ("member", "member", "ran"),
        ("owner", "member", "usual"),
    ],
)
def test_where_a_new_share_goes(tmp_path, default, ran, goes):
    usual = servers.add(tmp_path, "http://usual:1", "t", role=default)
    other = servers.add(tmp_path, "http://ran:1", "t", role=ran or "owner")
    found = servers.for_share(tmp_path, other["server"] if ran else None)
    assert found["id"] == (usual if goes == "usual" else other)["id"]


# Joining


def test_linking_by_a_pairing_code(tmp_path):
    ident, app = recce_server(tmp_path, "farm")
    with serve(app, ident) as server, Studio(tmp_path) as c:

        def pair(code, pin=ident.pin):
            body = {"server": server.url, "code": code, "pin": pin}
            return c.post(f"{API}/servers/pair", json=body)

        no_pin = pair("000000", pin="")
        assert no_pin.status_code == 422 and "pin" in no_pin.json()["detail"]
        assert server.requests == []
        wrong = pair("000000")
        assert wrong.status_code == 422 and "refused" in wrong.json()["detail"]
        a_nodes = pair(pairing_code(server.url, ident.pin, "node"))
        assert a_nodes.status_code == 422 and "--studio" in a_nodes.json()["detail"]
        assert servers.entries(c.home) == []

        got = pair(pairing_code(server.url, ident.pin)).json()
        assert (got["role"], got["label"], got["encrypted"]) == ("owner", "farm", True)
        assert got["reachable"] is True and got["pin"] == ident.pin and got["warning"] is None
        assert not any(t in a for t in c.tokens() for a in c.answers)


def test_joining_by_an_invitation_and_what_each_side_may_do(tmp_path):
    ident, app = recce_server(tmp_path, "farm")
    wrong_pin = tlspin.load_or_create(tmp_path / "other-tls", ["x"]).pin
    hosts = lambda: ["10.0.0.2", "127.0.0.1"]  # noqa: E731
    with (
        serve(app, ident) as server,
        Studio(tmp_path, "owner", hosts=hosts) as owner,
        Studio(tmp_path, "friend") as friend,
    ):
        port = server.url.rsplit(":", 1)[1]
        mine = link(owner, server.url, ident.pin)
        assert mine["role"] == "owner"
        offered = owner.get(f"{API}/servers/{mine['id']}/addresses").json()
        assert offered == {"addresses": [f"https://10.0.0.2:{port}"]}
        loop = {"name": "Ana", "address": server.url}
        refused = owner.post(f"{API}/servers/{mine['id']}/invitations", json=loop)
        assert refused.status_code == 422 and "loopback" in refused.json()["detail"]

        line = invitation(owner, mine["id"], server.url, "Ana")

        def join(text):
            return friend.post(f"{API}/servers/join", json={"line": text})

        before = list(server.requests)
        assert join(line.rsplit(":", 1)[0] + ":none").status_code == 422
        assert join("recce-invite:v1:nonsense").status_code == 422
        assert join(line.replace("v1", "v2")).status_code == 422
        bad = join(line.replace(ident.pin, wrong_pin))
        assert bad.status_code == 502 and "not the pinned one" in bad.json()["detail"]
        assert server.requests == before and servers.entries(friend.home) == []

        joined = join(f" {line}\n").json()
        assert (joined["role"], joined["label"], joined["pin"]) == ("member", "farm", ident.pin)
        assert joined["member_name"] == "Ana" and joined["allows_owner_access"] is False
        assert join(line).status_code == 409  # already linked: the code is not spent again
        mid = joined["id"]
        assert (
            friend.post(
                f"{API}/servers/pair", json={"server": server.url, "code": "1", "pin": ident.pin}
            ).status_code
            == 409
        )
        assert (
            friend.post(f"{API}/servers", json={"server": server.url, "token": "t"}).status_code
            == 409
        )

        # A member steers nothing and invites no one.
        node(server.url, ident.pin, "x3")
        (row,) = friend.get(f"{API}/nodes").json()["servers"]
        assert row["role"] == "member" and "done" not in row["nodes"][0]
        nid = row["nodes"][0]["id"]
        for method, path in (
            ("POST", f"nodes/{nid}/pause?server={mid}"),
            ("DELETE", f"nodes/{nid}"),
            ("POST", "nodes/pair-code"),
            ("GET", f"servers/{mid}/members"),
            ("GET", f"servers/{mid}/invitations"),
            ("GET", f"servers/{mid}/addresses"),
        ):
            assert friend.request(method, f"{API}/{path}").status_code == 409, path
        sent = {"name": "n", "address": "https://render.example.net:1"}
        assert friend.post(f"{API}/servers/{mid}/invitations", json=sent).status_code == 409
        assert owner.post(f"{API}/nodes/{nid}/pause?server={mine['id']}").status_code == 200
        assert owner.get(f"{API}/servers/{mine['id']}/me").status_code == 409

        changed = friend.patch(f"{API}/servers/{mid}/me", json={"allows_owner_access": True})
        assert changed.json()["allows_owner_access"] is True
        assert friend.get(f"{API}/servers/{mid}/me").json()["allows_owner_access"] is True

        # The owner's lists.
        waiting = invitation(owner, mine["id"], server.url, "Bo")
        listed = owner.get(f"{API}/servers/{mine['id']}/invitations").json()
        (bo,) = [i for i in listed if i["name"] == "Bo"]
        gone = owner.delete(f"{API}/servers/{mine['id']}/invitations/{bo['id']}")
        assert gone.status_code == 200
        assert join_as(tmp_path, "bo", waiting) == 422
        members = owner.get(f"{API}/servers/{mine['id']}/members").json()
        (ana,) = [m for m in members if m["name"] == "Ana"]
        url = f"{API}/servers/{mine['id']}/members/{ana['member_id']}"
        assert owner.delete(f"{url}?confirm=Anna").status_code == 409
        removed = owner.delete(f"{url}?confirm=Ana").json()
        assert removed == {"removed": True, "shares": 0, "jobs": 0, "blobs": 0, "bytes": 0}
        (row,) = friend.get(f"{API}/nodes").json()["servers"]
        assert row["reachable"] is False
        refused = friend.get(f"{API}/servers/{mid}/me")
        assert refused.status_code == 502  # never 401: the page would ask for the Studio's token
        assert friend.delete(f"{API}/servers/{mid}").json()["deleted"] is None

        for studio in (owner, friend):
            for token in [*studio.tokens(), OWNERS]:
                assert not any(token in a for a in studio.answers)


def join_as(tmp_path: Path, name: str, line: str) -> int:
    with Studio(tmp_path, name) as c:
        return c.post(f"{API}/servers/join", json={"line": line}).status_code


def test_leaving_deletes_the_members_data_on_the_server(tmp_path):
    ident, app = recce_server(tmp_path, "farm")
    with (
        serve(app, ident) as server,
        Studio(tmp_path, "owner") as owner,
        Studio(tmp_path, "friend") as friend,
    ):
        mine = link(owner, server.url, ident.pin)
        owned = owner.delete(f"{API}/servers/{mine['id']}?leave=true&confirm={mine['label']}")
        assert owned.status_code == 409
        line = invitation(owner, mine["id"], server.url, "Ana")
        joined = friend.post(f"{API}/servers/join", json={"line": line}).json()
        url = f"{API}/servers/{joined['id']}?leave=true"
        assert friend.delete(f"{url}&confirm=Ana").status_code == 409  # the label is typed
        assert servers.entries(friend.home)
        left = friend.delete(f"{url}&confirm={joined['label']}")
        assert left.status_code == 200 and left.json()["deleted"]["removed"] is True
        assert servers.entries(friend.home) == []
        members = owner.get(f"{API}/servers/{mine['id']}/members").json()
        assert [m["removed_at"] is not None for m in members if m["role"] == "member"] == [True]


def test_an_unreachable_server_does_not_hide_the_others(tmp_path):
    ident, app = recce_server(tmp_path, "farm")
    with serve(app, ident) as server, Studio(tmp_path) as c:
        link(c, "http://127.0.0.1:1")
        link(c, server.url, ident.pin)
        node(server.url, ident.pin, "x3")
        dead, live = c.get(f"{API}/nodes").json()["servers"]
        assert dead["reachable"] is False and dead["error"] and dead["nodes"] == []
        assert live["reachable"] is True and [n["name"] for n in live["nodes"]] == ["x3"]
        assert [s["reachable"] for s in c.get(f"{API}/servers").json()["servers"]] == [False, True]
        watched = c.app.state.watched_nodes()
        assert [n["name"] for n in watched] == ["x3 (farm)"]


# Which server each thing goes to


class Named(FakeServer):
    """A fake server with its own share ids, that can be down and can call this Studio a
    member."""

    def __init__(self, share: str, role: str = "owner", **kw) -> None:
        super().__init__(**kw)
        self.share, self.role, self.down = share * 22, role, False
        self.deleted: list[str] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix(f"{B}/")
        if self.down:
            raise httpx.ConnectError("nobody there", request=request)
        if path == "members/me":
            return httpx.Response(200, json={"role": self.role, "name": "me"})
        if path == "shares" and request.method == "POST":
            self.shares.append(json.loads(request.content))
            return httpx.Response(200, json={"share_id": self.share, "url": f"/s/{self.share}/"})
        if path.startswith("shares/"):
            self.deleted.append(path)
            return httpx.Response(200, json={"ok": True})
        return super().handle(request)


@pytest.fixture
def farms():
    return {A_URL: Named("a"), B_URL: Named("b")}


def two_studio(tmp_path: Path, farms: dict) -> Studio:
    def factory(server: str, token: str) -> httpx.Client:
        return farms[server].client(server, token)

    return Studio(tmp_path, server_client_factory=factory, poll_interval_s=0.01)


def both(c: Studio) -> tuple[dict, dict]:
    return (
        link(c, A_URL, token=SERVER_TOKEN),
        link(c, B_URL, token=SERVER_TOKEN),
    )


def on_server(c: Studio, server_id: str | None, name: str = "Mine") -> dict:
    made = c.post(f"{API}/workflows", json={"name": name, "from": {"id": "iphone"}}).json()
    body = {"steps": made["steps"], "server": server_id}
    saved = c.put(f"{API}/workflows/{made['id']}", json=body)
    assert saved.status_code == 200, saved.text
    return saved.json()


def project(c: Studio, workflow: dict) -> str:
    body = {"name": workflow["name"], "workflow": {"id": workflow["id"]}}
    pid = c.post(f"{API}/projects", json=body).json()["id"]
    run = c.post(f"{API}/projects/{pid}/runs", json={"manifest": HEADER}).json()["run_id"]
    upload(c, pid, run, 1)
    return pid


def followed(farm: Named) -> None:
    """Until the Studio asks after its job: the server has it from then on."""
    seen, deadline = farm.polls, time.monotonic() + 30
    while farm.polls == seen:
        assert time.monotonic() < deadline, "the job was not followed"
        time.sleep(0.01)


def full_pass(c: Studio, pid: str) -> str:
    got = c.post(f"{API}/projects/{pid}/full-pass", json={})
    assert got.status_code == 200, got.text
    return got.json()["job_id"]


def test_a_pass_and_its_share_go_to_the_workflows_server(tmp_path, farms):
    with two_studio(tmp_path, farms) as c:
        _, b = both(c)
        workflow = on_server(c, b["id"])
        assert workflow["server"] == b["id"] and workflow["version"] == 2
        pid = project(c, workflow)
        job = wait_for(c, pid, full_pass(c, pid))
        assert (job["state"], job["server"], job["server_label"]) == ("done", B_URL, b["label"])
        assert farms[B_URL].jobs and not farms[A_URL].jobs

        # The pass ran on the Studio's own other server: the share goes there too.
        shared = c.post(f"{API}/projects/{pid}/shares", json={})
        assert shared.status_code == 200 and shared.json()["url"].startswith(B_URL)
        assert not farms[A_URL].shares
        gone = c.delete(f"{API}/projects/{pid}/shares/{shared.json()['share_id']}")
        assert gone.status_code == 200 and farms[B_URL].deleted and not farms[A_URL].deleted

        unchanged = c.put(f"{API}/workflows/{workflow['id']}", json={"steps": workflow["steps"]})
        assert unchanged.json()["server"] == b["id"] and unchanged.json()["version"] == 2


def test_the_workflows_server_is_checked_kept_and_not_exported(tmp_path, farms):
    with two_studio(tmp_path, farms) as c:
        _, b = both(c)
        workflow = on_server(c, b["id"])
        url = f"{API}/workflows/{workflow['id']}"
        bad = c.put(url, json={"steps": workflow["steps"], "server": "srv-nope"})
        assert bad.status_code == 422
        exported = c.get(f"{url}/export").json()
        assert "server" not in exported
        files = {"file": ("w.json", json.dumps({**exported, "server": b["id"]}))}
        assert c.post(f"{API}/workflows/import", files=files).json()["server"] is None
        copy = c.post(f"{API}/workflows", json={"name": "C", "from": {"id": workflow["id"]}})
        assert copy.json()["server"] == b["id"]
        # An id that went away is no bar to saving the rest.
        c.delete(f"{API}/servers/{b['id']}")
        kept = c.put(url, json={"steps": {}, "server": b["id"]})
        assert kept.status_code == 200


def test_a_server_that_is_gone_falls_back_to_the_default_with_a_warning(tmp_path, farms):
    with two_studio(tmp_path, farms) as c:
        a, b = both(c)
        pid = project(c, on_server(c, b["id"]))
        c.delete(f"{API}/servers/{b['id']}")
        job = wait_for(c, pid, full_pass(c, pid))
        assert job["state"] == "done" and job["server"] == A_URL
        assert job["warnings"] == [
            f"the server this workflow names is no longer linked: it runs on {a['label']}"
        ]


def test_a_pass_is_not_started_on_a_server_that_does_not_answer(tmp_path, farms):
    with two_studio(tmp_path, farms) as c:
        _, b = both(c)
        pid = project(c, on_server(c, b["id"]))
        farms[B_URL].down = True
        got = c.post(f"{API}/projects/{pid}/full-pass", json={})
        assert got.status_code == 502 and b["label"] in got.json()["detail"]
        assert c.get(f"{API}/projects/{pid}/jobs").json() == []


def test_no_request_may_name_a_server(tmp_path, farms):
    with two_studio(tmp_path, farms) as c:
        both(c)
        pid = project(c, on_server(c, None))
        for path in ("full-pass", "shares"):
            for extra in ({"server": "http://elsewhere:1"}, {"server_token": "t"}):
                got = c.post(f"{API}/projects/{pid}/{path}", json=extra)
                assert got.status_code == 422, (path, extra)
        assert not farms[A_URL].jobs


def test_cancel_and_resume_go_to_the_jobs_server(tmp_path):
    farms = {A_URL: Named("a"), B_URL: Named("b", job_state="running")}
    with two_studio(tmp_path, farms) as c:
        _, b = both(c)
        pid = project(c, on_server(c, b["id"]))
        job_id = full_pass(c, pid)
        followed(farms[B_URL])
        got = c.post(f"{API}/projects/{pid}/jobs/{job_id}/cancel")
        assert got.status_code == 200
        wait_for(c, pid, job_id, want=("cancelled",))
        assert farms[B_URL].cancels == 1 and farms[A_URL].cancels == 0

        farms[B_URL].job_state = "running"
        again = full_pass(c, pid)
        followed(farms[B_URL])
        farms[B_URL].job_state = "done"

    with two_studio(tmp_path, farms) as c:
        found = wait_for(c, pid, again)
        assert found["state"] == "done" and found["server"] == B_URL


def test_a_job_whose_server_is_unlinked_is_not_followed(tmp_path):
    farms = {A_URL: Named("a"), B_URL: Named("b", job_state="running")}
    with two_studio(tmp_path, farms) as c:
        _, b = both(c)
        pid = project(c, on_server(c, b["id"]))
        job_id = full_pass(c, pid)
        followed(farms[B_URL])
        c.delete(f"{API}/servers/{b['id']}")
        found = wait_for(c, pid, job_id, want=("failed",))
        assert "no longer linked" in found["error"] and found["server_label"] is None
        polled = farms[B_URL].polls
        time.sleep(0.1)
        assert farms[B_URL].polls == polled

    (folder,) = [p for p in (tmp_path / "studio" / "projects").iterdir() if (p / "recce").is_dir()]
    kept = Project(folder)
    left = kept.create_job("full_pass", B_URL, {"id": "iphone", "version": 1})
    kept.set_server_job(left, "sj-1")
    with two_studio(tmp_path, farms) as c:
        found = c.get(f"{API}/projects/{pid}/jobs/{left}").json()
        assert found["state"] == "failed" and "no longer linked" in found["error"]


def test_the_server_link_file_is_never_served(tmp_path):
    with Studio(tmp_path) as c:
        link(c, "http://127.0.0.1:1")
        other = TestClient(c.app, headers={"Authorization": "Bearer nobody"})
        for path in ("servers", "nodes", "server"):
            assert other.get(f"{API}/{path}").status_code == 401
        assert c.get(f"{API}/servers", headers={"Authorization": f"Bearer {TOKEN}"}).is_success
        assert OWNERS not in c.get(f"{API}/servers").text


# The server's logins


def _logins_on(app) -> list[str]:
    return [x["client_name"] for x in app.state.coordinator.logins() if x["role"] == "studio"]


def test_logins_are_listed_and_removed_through_the_studio(tmp_path):
    ident, app = recce_server(tmp_path, "shed")
    app.state.coordinator.add_token("0" * 64, "old-laptop")
    with serve(app, ident) as server, Studio(tmp_path) as c:
        sid = link(c, server.url, ident.pin)["id"]
        got = c.get(f"{API}/servers/{sid}/logins").json()
        by_name = {x["client_name"]: x for x in got}
        assert by_name["studio"]["current"] and not by_name["old-laptop"]["current"]
        mine = c.delete(f"{API}/servers/{sid}/logins/{by_name['studio']['login_id']}")
        assert mine.status_code == 409 and "you are using" in mine.json()["detail"]
        gone = c.delete(f"{API}/servers/{sid}/logins/{by_name['old-laptop']['login_id']}")
        assert gone.json() == {"removed": True} and _logins_on(app) == ["studio"]


def test_pairing_the_same_address_again_leaves_one_login(tmp_path):
    ident, app = recce_server(tmp_path, "shed")
    with serve(app, ident) as server, Studio(tmp_path) as c:

        def pair():
            body = {"server": server.url, "pin": ident.pin}
            code = pairing_code(server.url, ident.pin)
            got = c.post(f"{API}/servers/pair", json=body | {"code": code})
            assert got.status_code == 200, got.text

        pair()
        pair()
        assert _logins_on(app) == ["studio", "studio"]  # the fixture's and this Studio's
        # The login it holds was ended on the server meanwhile: the code still pairs.
        held = app.state.coordinator.logins()[-1]["login_id"]
        assert app.state.coordinator.remove_login(held)
        pair()
        assert _logins_on(app) == ["studio", "studio"]


def test_linking_the_same_address_by_token_retires_the_old_login(tmp_path):
    ident, app = recce_server(tmp_path, "shed")
    for name in ("first", "second"):
        app.state.coordinator.add_token(hashlib.sha256(name.encode()).hexdigest(), name, "studio")
    with serve(app, ident) as server, Studio(tmp_path) as c:
        link(c, server.url, ident.pin, "first")
        link(c, server.url, ident.pin, "first")
        assert _logins_on(app) == ["studio", "first", "second"]
        link(c, server.url, ident.pin, "second")
        assert _logins_on(app) == ["studio", "second"]


def test_a_switch_to_tls_retires_the_plain_links_login(tmp_path):
    ident, app = recce_server(tmp_path, "shed")
    for name in ("first", "second"):
        app.state.coordinator.add_token(hashlib.sha256(name.encode()).hexdigest(), name, "studio")
    with Studio(tmp_path) as c:
        with serve(app) as plain:
            port = int(plain.url.rsplit(":", 1)[1])
            link(c, plain.url, token="first")  # noqa: S106
        with serve(app, ident, port) as server:
            link(c, server.url, ident.pin, "second")
    assert _logins_on(app) == ["studio", "second"]


def test_a_token_is_not_sent_in_the_clear_or_to_another_key():
    old = {"server": "https://a:1", "pin": "sha256/a", "token": "t"}
    assert replaced_by(old, "https://a:1", "sha256/a") == "t"
    assert replaced_by(old, "http://a:1", "") is None
    assert replaced_by(old, "https://a:1", "sha256/b") is None
    assert replaced_by(old | {"server": "http://a:1", "pin": ""}, "https://a:1", "sha256/b") == "t"
    assert replaced_by(None, "https://a:1", "sha256/a") is None


def test_usage_limits_and_the_queue_through_the_studio(tmp_path):
    ident, app = recce_server(tmp_path, "farm")
    with (
        serve(app, ident) as server,
        Studio(tmp_path, "owner") as owner,
        Studio(tmp_path, "friend") as friend,
    ):
        mine = link(owner, server.url, ident.pin)["id"]
        line = invitation(owner, mine, server.url, "Ana")
        theirs = friend.post(f"{API}/servers/join", json={"line": line}).json()["id"]

        members = owner.get(f"{API}/servers/{mine}/members").json()
        (ana,) = [m for m in members if m["name"] == "Ana"]
        assert ana["usage_month"]["wall_s"] == 0 and ana["weight"] == 1
        url = f"{API}/servers/{mine}/members/{ana['member_id']}"
        changed = owner.patch(url, json={"max_running_jobs": 2}).json()
        assert (changed["weight"], changed["max_running_jobs"]) == (1, 2)
        assert owner.patch(url, json={"max_running_jobs": None}).json()["max_running_jobs"] is None
        assert owner.patch(url, json={"weight": 0}).status_code == 422

        queue = f"{API}/servers/{mine}/queue"
        assert owner.get(queue).json() == {"window_hours": 24, "owner_hours": None}
        said = {"window_hours": 12, "owner_hours": {"from": "18:00", "to": "23:00"}}
        assert owner.put(queue, json=said).json() == said

        for c, server_id in ((owner, mine), (friend, theirs)):
            got = c.get(f"{API}/servers/{server_id}/usage", params={"by": "month,stage"})
            assert got.status_code == 200 and got.json()["rows"] == []
        assert friend.get(f"{API}/servers/{theirs}/queue").status_code == 409
        assert friend.patch(f"{API}/servers/{theirs}/members/owner", json={}).status_code == 409


def test_the_node_scoring_switch_through_the_studio(tmp_path):
    ident, app = recce_server(tmp_path, "farm")
    with (
        serve(app, ident) as server,
        Studio(tmp_path, "owner") as owner,
        Studio(tmp_path, "friend") as friend,
    ):
        mine = link(owner, server.url, ident.pin)["id"]
        line = invitation(owner, mine, server.url, "Ana")
        theirs = friend.post(f"{API}/servers/join", json={"line": line}).json()["id"]

        url = f"{API}/servers/{mine}/scores"
        assert owner.get(url).json() == {"on": True}
        assert owner.put(url, json={"on": False}).json() == {"on": False}
        assert app.state.coordinator.scores_on() is False
        assert owner.put(url, json={"on": "yes"}).status_code == 422
        assert friend.get(f"{API}/servers/{theirs}/scores").status_code == 409
        refused = friend.put(f"{API}/servers/{theirs}/scores", json={"on": True})
        assert refused.status_code == 409 and app.state.coordinator.scores_on() is False
