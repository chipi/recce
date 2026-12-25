"""What a paired phone may do, what only the Studio may, and removing a phone."""

import json

import httpx
import pytest
from fastapi.testclient import TestClient
from svc_helpers import AUTH, HEADER, LiveServer, collect_events, make_app

API = "/api/v1"

OWNER_ONLY = [
    ("PATCH", "projects/{project}", {"name": "Renamed"}),
    ("PUT", "projects/{project}/thumbnail", None),
    ("POST", "projects/{project}/full-pass", {}),
    ("POST", "projects/{project}/jobs/job-x/cancel", None),
    ("POST", "projects/{project}/shares", {}),
    ("DELETE", "projects/{project}/shares/share-x", None),
    ("POST", "notifications/read", {}),
    ("POST", "develop/presets", {"name": "Mine", "recipe": {}}),
    ("DELETE", "develop/presets/none", None),
    ("PUT", "projects/{project}/develop/none", {}),
    ("POST", "projects/{project}/develop/none/reset", None),
    ("POST", "server", {"server": "http://elsewhere.test", "token": "t"}),
    ("DELETE", "server", None),
    ("POST", "nodes/pair-code", None),
    ("POST", "nodes/n1/pause", None),
    ("DELETE", "nodes/n1", None),
    ("POST", "pairing/start", None),
    ("GET", "pairing/qr", None),
    ("GET", "pairings", None),
    ("DELETE", "pairings/nope", None),
    ("POST", "workflows", {"name": "Mine"}),
    ("PUT", "workflows/{workflow}", {"steps": {}}),
    ("DELETE", "workflows/{workflow}", None),
    ("POST", "workflows/import", None),
    ("DELETE", "projects/{project}?confirm=Test%20place", None),
    ("GET", "projects/{project}/export", None),
    ("POST", "projects/import-archive", None),
    ("POST", "projects/{project}/import", {"folder": "/no/such/folder"}),
    ("GET", "import/places", None),
    ("GET", "import/browse?root=nowhere", None),
    ("GET", "import/thumbnail?root=nowhere&rel=a.jpg", None),
    ("GET", "import/permissions", None),
    ("POST", "import/permissions", {"skip": True}),
    ("GET", "servers", None),
    ("POST", "servers", {"server": "http://elsewhere.test", "token": "t"}),
    ("POST", "servers/pair", {"server": "http://elsewhere.test", "code": "1"}),
    ("POST", "servers/join", {"line": "x"}),
    ("PUT", "servers/default", {"id": "x"}),
    ("PATCH", "servers/x", {"label": "y"}),
    ("DELETE", "servers/x", None),
    ("GET", "servers/x/addresses", None),
    ("GET", "servers/x/invitations", None),
    ("POST", "servers/x/invitations", {"name": "n", "address": "a"}),
    ("DELETE", "servers/x/invitations/y", None),
    ("GET", "servers/x/members", None),
    ("DELETE", "servers/x/members/y", None),
    ("GET", "servers/x/me", None),
    ("PATCH", "servers/x/me", {"allows_owner_access": True}),
]
PHONE_KEEPS = [
    ("GET", "projects", None),
    ("POST", "projects", {"name": "From the phone"}),
    ("GET", "projects/{project}", None),
    ("POST", "projects/{project}/runs", {"manifest": HEADER}),
    ("POST", "projects/{project}/uploads", {}),
    ("GET", "workflows", None),
    ("GET", "projects/{project}/advice", None),
    ("GET", "projects/{project}/gaps", None),
    ("GET", "projects/{project}/preview", None),
    ("GET", "catalogs", None),
]


def phone(client, name="iPhone"):
    code = client.post(f"{API}/pairing/start").json()["code"]
    token = (
        TestClient(client.app)
        .post(f"{API}/pair", json={"code": code, "client_name": name})
        .json()["token"]
    )
    return TestClient(client.app, headers={"Authorization": f"Bearer {token}"})


def mine(client):
    """A workflow of the person's own: a system one refuses everybody."""
    made = client.post(f"{API}/workflows", json={"name": "Mine", "from": {"id": "iphone"}})
    return made.json()["id"]


@pytest.mark.parametrize("method, path, body", OWNER_ONLY)
def test_a_paired_phone_is_refused(client, project, method, path, body):
    url = f"{API}/{path.format(project=project, workflow=mine(client))}"
    got = phone(client).request(method, url, json=body)
    assert got.status_code == 403, got.text
    assert client.get(f"{API}/projects/{project}").status_code == 200


@pytest.mark.parametrize("method, path, body", OWNER_ONLY)
def test_the_studios_token_is_not_refused(client, project, method, path, body):
    url = f"{API}/{path.format(project=project, workflow=mine(client))}"
    got = client.request(method, url, json=body)
    assert got.status_code not in (401, 403, 405), got.text


@pytest.mark.parametrize("method, path, body", PHONE_KEEPS)
def test_a_paired_phone_keeps(client, project, method, path, body):
    got = phone(client).request(method, f"{API}/{path.format(project=project)}", json=body)
    assert got.status_code == 200, got.text


def test_a_phone_is_listed_without_its_token_and_removed(tmp_path):
    now = [1000.0]
    app = make_app(tmp_path, clock=lambda: now[0])
    with TestClient(app, headers=AUTH) as client:
        first, second = phone(client, "Ana's iPhone"), phone(client, "iPad")
        now[0] += 500
        assert first.get(f"{API}/projects").status_code == 200
        rows = client.get(f"{API}/pairings").json()["pairings"]
        assert [r["client_name"] for r in rows] == ["Ana's iPhone", "iPad"]
        assert set(rows[0]) == {"id", "client_name", "paired_at", "last_used_at"}
        assert (rows[0]["paired_at"], rows[0]["last_used_at"]) == (1000.0, 1500.0)
        assert rows[1]["last_used_at"] is None
        assert client.delete(f"{API}/pairings/{rows[0]['id']}").status_code == 200
        assert first.get(f"{API}/projects").status_code == 401
        assert second.get(f"{API}/projects").status_code == 200
        assert client.delete(f"{API}/pairings/{rows[0]['id']}").status_code == 404
    # Removed for good: a restart reads it so.
    again = TestClient(make_app(tmp_path))
    assert again.get(f"{API}/projects", headers=first.headers).status_code == 401
    assert again.get(f"{API}/projects", headers=second.headers).status_code == 200


def test_an_older_tokens_file_loads(tmp_path):
    from recon.service.auth import _digest

    home = tmp_path / "home"
    home.mkdir()
    (home / "tokens.json").write_text(json.dumps({_digest("old"): {"client_name": "iPhone"}}))
    app = make_app(tmp_path)
    with TestClient(app, headers=AUTH) as client:
        row = client.get(f"{API}/pairings").json()["pairings"][0]
        assert row["client_name"] == "iPhone" and row["paired_at"] is None
        old = {"Authorization": "Bearer old"}
        assert client.get(f"{API}/projects", headers=old).status_code == 200
        assert client.delete(f"{API}/pairings/{row['id']}").status_code == 200
        assert client.get(f"{API}/projects", headers=old).status_code == 401


def test_a_removed_phones_open_stream_ends(app, tmp_path):
    with LiveServer(app) as live:
        owner = httpx.Client(base_url=f"{live.url}{API}", headers=AUTH, timeout=30)
        pid = owner.post("/projects", json={"name": "P"}).json()["id"]
        code = owner.post("/pairing/start").json()["code"]
        token = owner.post("/pair", json={"code": code}).json()["token"]
        headers = {"Authorization": f"Bearer {token}"}
        seen, ready, done = collect_events(f"{live.url}{API}/projects/{pid}/events", 1, 20, headers)
        assert ready.wait(10)
        row = owner.get("/pairings").json()["pairings"][0]
        assert owner.delete(f"/pairings/{row['id']}").status_code == 200
        app.state.bus.publish(pid, "photo_received", {"photo_id": "secret.png"})
        assert done.wait(10)
        assert seen == []
