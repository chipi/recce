"""What an agent login may call: nothing, unless the agent table lists the route."""

import re

import pytest
from fastapi.routing import iter_route_contexts
from fastapi.testclient import TestClient
from svc_helpers import AUTH, HEADER, make_app, upload

from recon.service import auth

API = "/api/v1"
VIEW = f"{API}/agent-view"
READS = {
    ("GET", f"{VIEW}/projects"),
    ("GET", f"{VIEW}/projects/{{project_id}}"),
    ("GET", f"{VIEW}/projects/{{project_id}}/quality"),
    ("GET", f"{VIEW}/projects/{{project_id}}/gaps"),
    ("GET", f"{VIEW}/projects/{{project_id}}/advice"),
    ("GET", f"{VIEW}/projects/{{project_id}}/coach"),
    ("GET", f"{VIEW}/projects/{{project_id}}/photos"),
    ("GET", f"{VIEW}/projects/{{project_id}}/photos/{{run_id}}/{{photo_id}}"),
    ("GET", f"{VIEW}/projects/{{project_id}}/jobs/{{job_id}}"),
    ("GET", f"{VIEW}/nodes"),
}
ACTS: set[tuple[str, str]] = set()


def app_of(tmp_path, **kw):
    ui = tmp_path / "ui"
    ui.mkdir(exist_ok=True)
    (ui / "index.html").write_text("")
    return make_app(tmp_path, ui_dir=ui, login_links=True, **kw)


def routes_of(app) -> set[tuple[str, str]]:
    return {
        (method, route.path)
        for route in iter_route_contexts(app.routes)
        for method in route.methods - {"HEAD"}
    }


def bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def login(client, scope="read", name="planner") -> tuple[str, str]:
    got = client.post(f"{API}/agent-logins", json={"name": name, "scope": scope}, headers=AUTH)
    assert got.status_code == 200, got.text
    return got.json()["token"], got.json()["login"]["id"]


def concrete(template: str) -> str:
    return re.sub(r"\{[^}]+\}", "x", template)


def test_the_allow_lists_are_these_and_only_read(tmp_path):
    assert {r for r, needs in auth.AGENT_ROUTES.items() if needs == "read"} == READS
    assert {r for r, needs in auth.AGENT_ROUTES.items() if needs == "act"} == ACTS
    assert set(auth.AGENT_ROUTES.values()) <= {"read", "act"}
    assert set(auth.AGENT_ROUTES) <= routes_of(app_of(tmp_path))
    for method, path in auth.AGENT_ROUTES:
        assert method == "GET" and path.startswith(f"{VIEW}/"), (method, path)


@pytest.mark.parametrize("scope", ["read", "act"])
def test_every_route_refuses_an_agent_unless_the_table_lists_it(tmp_path, scope):
    app = app_of(tmp_path)
    allowed = READS | (ACTS if scope == "act" else set())
    with TestClient(app) as c:
        token, _ = login(c, scope)
        found = routes_of(app)
        assert len(found) > 80
        for method, template in sorted(found):
            if auth.ROUTES.get((method, template)) == "public":
                continue
            if (method, template) == auth.LOGIN_ROUTE:
                continue
            got = c.request(method, concrete(template), json={}, headers=bearer(token))
            if (method, template) in allowed:
                assert got.status_code not in (401, 403), f"{method} {template}: {got.text}"
            else:
                assert got.status_code == 403, f"{method} {template}: {got.status_code}"


def test_a_route_added_later_is_closed_to_agents(tmp_path):
    app = app_of(tmp_path)

    @app.get("/api/v1/added-later")
    def added_later() -> dict:
        return {}

    with TestClient(app) as c:
        token, _ = login(c, "act")
        for method, path in (
            ("GET", f"{API}/added-later"),
            ("GET", f"{API}/no-such-route"),
            ("OPTIONS", f"{VIEW}/projects"),
            ("GET", f"{VIEW}/projects/"),
        ):
            got = c.request(method, path, headers=bearer(token), follow_redirects=False)
            assert got.status_code == 403, (method, path, got.status_code)


def test_a_listed_route_that_is_not_the_views_still_needs_the_handlers_consent(
    tmp_path, monkeypatch
):
    """The table alone opens no handler made for the Studio or a phone."""
    monkeypatch.setitem(auth.AGENT_ROUTES, ("GET", f"{API}/projects"), "read")
    app = app_of(tmp_path)
    with TestClient(app) as c:
        token, _ = login(c)
        assert c.get(f"{API}/projects", headers=bearer(token)).status_code == 401


def test_a_read_login_is_refused_an_acting_route(tmp_path, monkeypatch):
    monkeypatch.setitem(auth.AGENT_ROUTES, ("GET", f"{VIEW}/projects"), "act")
    app = app_of(tmp_path)
    with TestClient(app) as c:
        reader, _ = login(c, "read", "reader")
        actor, _ = login(c, "act", "actor")
        got = c.get(f"{VIEW}/projects", headers=bearer(reader))
        assert got.status_code == 403 and "only read" in got.json()["detail"]
        assert c.get(f"{VIEW}/projects", headers=bearer(actor)).status_code == 200


def test_an_agent_can_neither_upload_nor_end_a_run_nor_do_the_studios_work(tmp_path):
    app = app_of(tmp_path)
    with TestClient(app) as c:
        c.headers.update(AUTH)
        pid = c.post(f"{API}/projects", json={"name": "P"}).json()["id"]
        run = c.post(f"{API}/projects/{pid}/runs", json={"manifest": HEADER}).json()["run_id"]
        token, _ = login(c, "act")
        c.headers.update(bearer(token))
        assert upload(c, pid, run, 1).status_code == 403
        assert c.post(f"{API}/projects/{pid}/runs/{run}/end").status_code == 403
        assert c.delete(f"{API}/projects/{pid}/runs/{run}").status_code == 403
        assert c.post(f"{API}/projects", json={"name": "Q"}).status_code == 403
        assert c.post(f"{API}/projects/{pid}/full-pass", json={}).status_code == 403
        assert c.delete(f"{API}/projects/{pid}?confirm=P").status_code == 403
        assert c.get(f"{API}/agent-logins").status_code == 403
        assert c.post(f"{API}/agent-logins", json={"name": "n", "scope": "act"}).status_code == 403
        assert c.get(f"{API}/projects/{pid}", headers=AUTH).json()["runs"][0]["photos"] == 0
    assert not app.state.auth.known(token) and not app.state.auth.valid(token)


def test_a_phone_cannot_use_the_agents_routes(tmp_path):
    app = app_of(tmp_path)
    phone = app.state.auth.pair(app.state.auth.start_pairing(), "iPhone")
    with TestClient(app, headers=bearer(phone)) as c:
        assert c.get(f"{VIEW}/projects").status_code == 403
        assert c.get(f"{API}/agent-logins").status_code == 403


def test_a_revoked_login_is_refused_at_its_next_call(tmp_path):
    now = [1000.0]
    app = app_of(tmp_path, clock=lambda: now[0])
    with TestClient(app) as c:
        token, login_id = login(c)
        rows = c.get(f"{API}/agent-logins", headers=AUTH).json()["logins"]
        assert rows == [
            {
                "id": login_id,
                "name": "planner",
                "scope": "read",
                "made_at": 1000.0,
                "last_used_at": None,
            }
        ]
        now[0] = 2000.0
        assert c.get(f"{VIEW}/projects", headers=bearer(token)).status_code == 200
        rows = c.get(f"{API}/agent-logins", headers=AUTH).json()["logins"]
        assert rows[0]["last_used_at"] == 2000.0
        assert c.delete(f"{API}/agent-logins/{login_id}", headers=AUTH).status_code == 200
        assert c.get(f"{VIEW}/projects", headers=bearer(token)).status_code == 401
        assert c.delete(f"{API}/agent-logins/{login_id}", headers=AUTH).status_code == 404
    again = TestClient(app_of(tmp_path))
    assert again.get(f"{VIEW}/projects", headers=bearer(token)).status_code == 401


def test_only_the_tokens_hash_is_kept_in_files_of_the_owner(tmp_path):
    app = app_of(tmp_path)
    with TestClient(app) as c:
        token, _ = login(c)
        assert c.get(f"{VIEW}/projects", headers=bearer(token)).status_code == 200
    home = tmp_path / "home"
    kept = list((home / "agent-logins").iterdir())
    assert len(kept) == 2
    for path in kept:
        assert path.stat().st_mode & 0o777 == 0o600
        assert token not in path.read_text() and token not in path.name
    assert not (home / "tokens.json").exists()


@pytest.mark.parametrize(
    "body",
    [
        {"name": "", "scope": "read"},
        {"name": "x" * 61, "scope": "read"},
        {"name": "\n\t", "scope": "read"},
        {"name": "n", "scope": "owner"},
        {"name": "n"},
    ],
)
def test_a_login_needs_a_name_and_a_scope(tmp_path, body):
    with TestClient(app_of(tmp_path), headers=AUTH) as c:
        assert c.post(f"{API}/agent-logins", json=body).status_code == 422


def test_the_command_makes_a_login_a_running_studio_takes(tmp_path, capsys):
    from recon.service.__main__ import main

    app = app_of(tmp_path)
    with TestClient(app) as c:
        home = str(tmp_path / "home")
        assert main(["--home", home, "--agent-login", "cli", "--scope", "read"]) == 0
        token = capsys.readouterr().out.strip()
        assert c.get(f"{VIEW}/projects", headers=bearer(token)).status_code == 200
    assert main(["--home", str(tmp_path / "nowhere"), "--agent-login", "cli"]) == 2
    assert not (tmp_path / "nowhere").exists()
