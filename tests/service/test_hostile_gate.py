"""The layer in front of the routes: the token and the body's size before anything is parsed, and
every route's declared caller (RFC-0022 sections 7 and 9)."""

import asyncio
import json
import re

import starlette.formparsers
from fastapi.routing import iter_route_contexts
from fastapi.testclient import TestClient
from svc_helpers import AUTH, TOKEN, make_app

from recon import limits
from recon.service import auth

API = "/api/v1"
CHUNK = 64 * 1024


def drive(app, method, path, chunks=0, token=None, content_type=None, length=None):
    """One request given to the app chunk by chunk: (status, chunks the app took)."""
    headers = [(b"host", b"testserver")]
    if token:
        headers.append((b"authorization", f"Bearer {token}".encode()))
    if content_type:
        headers.append((b"content-type", content_type.encode()))
    if length is not None:
        headers.append((b"content-length", str(length).encode()))
    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method,
        "scheme": "http", "path": path, "raw_path": path.encode(), "query_string": b"",
        "root_path": "", "headers": headers, "client": ("127.0.0.1", 1),
        "server": ("testserver", 80),
    }  # fmt: skip
    taken, sent = [0], []
    head = b'--b\r\nContent-Disposition: form-data; name="file"; filename="a.jpg"\r\n\r\n'

    async def receive():
        if taken[0] >= chunks:
            return {"type": "http.request", "body": b"", "more_body": False}
        taken[0] += 1
        first = taken[0] == 1 and content_type and content_type.startswith("multipart")
        body = (head if first else b"") + b"0" * CHUNK
        return {"type": "http.request", "body": body, "more_body": taken[0] < chunks}

    async def send(message):
        sent.append(message)

    async def run():
        await app(scope, receive, send)

    asyncio.run(run())
    return next(m["status"] for m in sent if m["type"] == "http.response.start"), taken[0]


MULTIPART = "multipart/form-data; boundary=b"


def phone_token(app) -> str:
    return app.state.auth.pair(app.state.auth.start_pairing(), "phone")


def test_a_request_with_no_token_is_refused_before_its_body_is_read(tmp_path, monkeypatch):
    parsed = []
    original = starlette.formparsers.MultiPartParser.parse

    async def spy(self):
        parsed.append(True)
        return await original(self)

    monkeypatch.setattr(starlette.formparsers.MultiPartParser, "parse", spy)
    app = make_app(tmp_path)
    for path in ("/projects/x/runs/y/photos", "/projects/x/uploads/u/files",
                 "/projects/import-archive", "/develop/presets/import", "/nothing"):  # fmt: skip
        for token in (None, "wrong"):
            status, taken = drive(app, "POST", API + path, 64, token, MULTIPART)
            assert (status, taken) == (401, 0), path
    assert not parsed


def test_a_phone_is_refused_an_owners_route_before_its_body_is_read(tmp_path):
    app = make_app(tmp_path)
    status, taken = drive(
        app, "POST", f"{API}/projects/import-archive", 64, phone_token(app), MULTIPART
    )
    assert (status, taken) == (403, 0)


def test_a_body_over_the_cap_is_cut_off(tmp_path, monkeypatch):
    monkeypatch.setattr(limits, "PHOTOGRAPH_BYTES", 2 * CHUNK)
    monkeypatch.setattr(limits, "MULTIPART_MARGIN_BYTES", 2 * CHUNK)
    monkeypatch.setattr(limits, "JSON_BODY_BYTES", 2 * CHUNK)
    app = make_app(tmp_path)
    for method, path, kind, cap_chunks in (
        ("POST", "/projects/x/runs/y/photos", MULTIPART, 4),
        ("POST", "/projects/x/uploads/u/files", MULTIPART, 4),
        ("POST", "/projects", "application/json", 2),
    ):
        # Declared too large: not one byte is read.
        status, taken = drive(app, method, API + path, 64, TOKEN, kind, length=64 * CHUNK)
        assert (status, taken) == (413, 0), path
        # Not declared: counted as it streams.
        status, taken = drive(app, method, API + path, 64, TOKEN, kind)
        assert status == 413, path
        assert taken <= cap_chunks + 2, path


def test_an_archive_may_be_as_large_as_the_disk_has_room_for(tmp_path, monkeypatch):
    app = make_app(tmp_path)
    monkeypatch.setattr(limits, "JSON_BODY_BYTES", 10)
    status, taken = drive(app, "POST", f"{API}/projects/import-archive", 4, TOKEN, MULTIPART)
    assert taken == 4 and status != 413
    monkeypatch.setattr(limits, "FREE_RESERVE_BYTES", 1 << 62)
    status, taken = drive(
        app, "POST", f"{API}/projects/import-archive", 4, TOKEN, MULTIPART, length=4 * CHUNK
    )
    assert (status, taken) == (413, 0)


def test_the_thumbnail_is_checked_while_it_is_read(tmp_path):
    app = make_app(tmp_path)
    with TestClient(app, headers=AUTH) as c:
        pid = c.post(f"{API}/projects", json={"name": "p"}).json()["id"]
        status, taken = drive(app, "PUT", f"{API}/projects/{pid}/thumbnail", 100, TOKEN)
    assert status == 422
    assert taken <= (2 << 20) // CHUNK + 2


def test_the_public_routes_need_no_token(tmp_path):
    ui = tmp_path / "ui"
    ui.mkdir()
    (ui / "index.html").write_text("<html></html>")
    app = make_app(tmp_path, ui_dir=ui, agent_dist=tmp_path / "no-build")
    code = app.state.auth.start_pairing()
    with TestClient(app) as c:
        assert c.get(f"{API}/health").status_code == 200
        assert c.post(f"{API}/pair", json={"code": code}).status_code == 200
        for path in ("/", "/projects/abc", "/openapi.json", "/docs", "/redoc"):
            assert c.get(path).status_code == 200, path
        # The install files answer for themselves: none built here.
        assert c.get("/install/agent.sh").status_code == 404
        assert c.get("/install/agent/manifest.json").status_code == 404
        assert c.get(f"{API}/projects").status_code == 401
        assert c.get(f"{API}/no-such-route").status_code == 401


def _app_routes(tmp_path):
    ui = tmp_path / "ui"
    ui.mkdir(exist_ok=True)
    (ui / "index.html").write_text("")
    app = make_app(tmp_path, ui_dir=ui)
    found = {
        (method, route.path)
        for route in iter_route_contexts(app.routes)
        for method in route.methods - {"HEAD"}
    }
    return app, found


def test_every_route_declares_its_caller(tmp_path):
    _, found = _app_routes(tmp_path)
    assert len(found) > 70
    assert sorted(found - set(auth.ROUTES)) == []
    assert sorted(set(auth.ROUTES) - found) == []
    assert set(auth.ROUTES.values()) == {"public", "phone", "owner"}
    assert {r for r, who in auth.ROUTES.items() if who == "public"} == {
        ("GET", "/api/v1/health"),
        ("POST", "/api/v1/pair"),
        ("GET", "/install/agent.sh"),
        ("GET", "/install/agent/{name}"),
        ("GET", "/install/server.sh"),
        ("GET", "/install/server/{name}"),
        ("GET", "/{path:path}"),
        ("GET", "/openapi.json"),
        ("GET", "/docs"),
        ("GET", "/docs/oauth2-redirect"),
        ("GET", "/redoc"),
    }


def test_the_declarations_are_what_a_phone_meets(tmp_path):
    app, _ = _app_routes(tmp_path)
    with TestClient(app) as c:
        c.headers["Authorization"] = f"Bearer {phone_token(app)}"
        for (method, template), who in auth.ROUTES.items():
            if who == "owner":
                path = re.sub(r"\{[^}]+\}", "x", template)
                got = c.request(method, path, json={})
                assert got.status_code == 403, f"{method} {template}: {got.status_code}"


def test_a_route_nobody_declared_refuses_a_phone(tmp_path):
    app = make_app(tmp_path)

    @app.get("/api/v1/forgotten/{name}")
    def forgotten(name: str) -> dict:
        return {"name": name}

    @app.post("/elsewhere")
    def elsewhere(body: dict) -> dict:
        return body

    with TestClient(app) as c:
        phone = {"Authorization": f"Bearer {phone_token(app)}"}
        assert c.get(f"{API}/forgotten/a", headers=phone).status_code == 403
        assert c.post("/elsewhere", content=json.dumps({}), headers=phone).status_code == 403
        assert c.post("/elsewhere", json={}).status_code == 401
        assert c.get(f"{API}/forgotten/a", headers=AUTH).status_code == 200
        assert c.get(f"{API}/nothing", headers=phone).status_code == 404


def test_a_prefix_in_front_does_not_hide_a_route_from_its_declaration(tmp_path):
    app = make_app(tmp_path)
    with TestClient(app, root_path="/recce") as c:
        phone = {"Authorization": f"Bearer {phone_token(app)}"}
        got = c.post(f"/recce{API}/pairing/start", headers=phone)
        assert got.status_code == 403, got.text
        assert c.get(f"/recce{API}/projects").status_code == 401
