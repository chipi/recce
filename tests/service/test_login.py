"""Signing a browser in (recon.service.login): a token that survives a restart, a one-time code
in a link, and download tickets that stand for the token once."""

import io
import os
import stat
import time
import zipfile
from types import SimpleNamespace

import pytest
from fastapi.routing import iter_route_contexts
from fastapi.testclient import TestClient
from svc_helpers import AUTH, TOKEN, make_app
from test_phone_copies import finished_pass, new_project

from recon.service import __main__ as studio_main
from recon.service import downloads, login
from recon.service.__main__ import main
from recon.service.auth import LOGIN_ROUTE, ROUTES
from recon.service.home import lock_home

API = "/api/v1"
HERE, THERE = ("127.0.0.1", 50000), ("192.168.1.20", 50000)


def mode(path) -> int:
    return stat.S_IMODE(os.stat(path).st_mode)


def test_the_token_is_kept_across_starts_and_rotated_on_request(tmp_path):
    first = login.launch_token(tmp_path)
    assert len(first) >= 32 and login.launch_token(tmp_path) == first
    assert mode(tmp_path / "token") == 0o600
    second = login.launch_token(tmp_path, rotate=True)
    assert second != first and login.launch_token(tmp_path) == second


def test_a_login_code_works_once_and_not_for_long(tmp_path):
    code = login.new_code(tmp_path, now=1000.0)
    assert code not in str(list(tmp_path.rglob("*")))  # only its hash is kept
    assert all(mode(p) == 0o600 for p in (tmp_path / "login-codes").iterdir())
    assert not login.redeem(tmp_path, "another", now=1001.0)
    assert login.redeem(tmp_path, code, now=1001.0)
    assert not login.redeem(tmp_path, code, now=1001.0)
    late = login.new_code(tmp_path, now=1000.0)
    assert not login.redeem(tmp_path, late, now=1000.0 + login.CODE_TTL_S + 1)


def exchange(app, code, client=HERE):
    with TestClient(app, client=client) as browser:
        return browser.post(f"{API}/login", json={"code": code})


def public_routes(app) -> set:
    found = {
        (method, route.path)
        for route in iter_route_contexts(app.routes)
        for method in route.methods - {"HEAD"}
    }
    return found - set(ROUTES)


def test_without_login_links_there_is_no_route_and_nothing_public_is_added(tmp_path):
    app = make_app(tmp_path)
    assert LOGIN_ROUTE not in ROUTES
    assert LOGIN_ROUTE not in public_routes(app)
    code = login.new_code(tmp_path / "home")
    assert exchange(app, code).status_code == 401  # as any address nobody declared
    with TestClient(app, client=HERE) as owner:
        assert owner.post(f"{API}/login", json={"code": code}, headers=AUTH).status_code == 404


def test_with_login_links_the_code_is_exchanged_once_for_the_token(tmp_path):
    app = make_app(tmp_path, login_links=True)
    assert public_routes(app) == {LOGIN_ROUTE}
    code = login.new_code(tmp_path / "home")
    assert exchange(app, code, THERE).status_code == 403  # this Studio is not on the network
    assert exchange(app, "another").status_code == 403
    answer = exchange(app, code)
    assert answer.status_code == 200 and answer.json() == {"token": TOKEN}
    assert exchange(app, code).status_code == 403  # used up
    assert not list((tmp_path / "home" / "login-codes").iterdir())
    late = login.new_code(tmp_path / "home", now=time.time() - login.CODE_TTL_S - 1)
    assert exchange(app, late).status_code == 403
    # Nothing else became public with it.
    with TestClient(app) as nobody:
        assert nobody.get(f"{API}/projects").status_code == 401


def test_a_studio_started_for_the_network_takes_the_code_from_it(tmp_path):
    app = make_app(tmp_path, bind_host="0.0.0.0", login_links=True)  # noqa: S104
    assert exchange(app, login.new_code(tmp_path / "home"), THERE).status_code == 200


def test_a_link_is_made_for_the_address_the_studio_shows_its_pages_at(tmp_path):
    link = login.link(tmp_path, "127.0.0.1", 8710)
    assert link.startswith("http://127.0.0.1:8710/#code=") and "?" not in link
    assert login.redeem(tmp_path, link.split("#code=")[1])


@pytest.fixture
def studio(tmp_path):
    app = make_app(tmp_path)
    with TestClient(app, headers=AUTH) as client:
        yield client, app


def ticketed(client, path: str, headers=None) -> str:
    answer = client.post(f"{API}/downloads", json={"path": path}, headers=headers)
    assert answer.status_code == 200, answer.text
    url = answer.json()["url"]
    assert TOKEN not in url
    return url


def test_a_ticket_downloads_once_and_only_what_it_was_made_for(studio):
    client, app = studio
    pid, other = new_project(client, app), new_project(client, app)
    bare = TestClient(app)
    url = ticketed(client, f"/projects/{pid}/export?results=false")
    moved = url.replace(pid, other)
    got = bare.get(url)
    assert got.status_code == 200 and zipfile.ZipFile(io.BytesIO(got.content)).namelist()
    assert int(got.headers["content-length"]) == len(got.content)
    assert got.headers["content-disposition"].endswith('.recce.zip"')
    assert bare.get(url).status_code == 401  # once
    assert bare.get(moved).status_code == 401
    another = ticketed(client, f"/projects/{pid}/export?results=false")
    assert bare.get(another.replace(pid, other)).status_code == 401  # another project
    changed = ticketed(client, f"/projects/{pid}/export?results=false")
    assert bare.get(changed.replace("results=false", "results=true")).status_code == 401
    routed = ticketed(client, f"/projects/{pid}/export")
    assert bare.get(routed.replace("/export", "")).status_code == 401  # another route
    assert client.post(f"{API}/downloads", json={"path": f"/projects/{pid}"}).status_code == 422
    elsewhere = {"path": "http://elsewhere.example/api/v1/markers/sheet.pdf"}
    assert client.post(f"{API}/downloads", json=elsewhere).status_code == 422
    assert bare.post(f"{API}/downloads?ticket=x", json={"path": "x"}).status_code == 401


def test_a_ticket_expires_and_carries_no_more_than_who_asked(studio):
    now = [0.0]
    tickets = downloads.Tickets(clock=lambda: now[0])
    url = tickets.issue("/markers/sheet.pdf", "Bearer t")
    ticket = url.split("ticket=")[1]
    now[0] = downloads.TICKET_TTL_S + 1
    assert tickets.redeem(ticket, "/api/v1/markers/sheet.pdf", "") is None

    client, app = studio
    pid = new_project(client, app)
    code = client.post(f"{API}/pairing/start").json()["code"]
    paired = client.post(f"{API}/pair", json={"code": code, "client_name": "p"}).json()["token"]
    url = ticketed(client, f"/projects/{pid}/export", {"Authorization": f"Bearer {paired}"})
    assert TestClient(app).get(url).status_code == 403  # the export is the Studio's own


def test_a_model_is_prepared_with_its_report_and_fetched_once(studio):
    client, app = studio
    pid = new_project(client, app)
    finished_pass(app, pid, kinds=("mesh",))
    obj = client.get(f"{API}/projects/{pid}/model-export?formats=obj&prepare=true").json()
    ply = client.get(f"{API}/projects/{pid}/model-export?formats=ply&prepare=true").json()
    bare = TestClient(app)
    for made, suffix in ((obj, ".obj"), (ply, ".ply")):
        got = bare.get(ticketed(client, made["download"]))
        assert got.status_code == 200, got.text
        listed = zipfile.ZipFile(io.BytesIO(got.content)).namelist()
        assert any(n.endswith(suffix) for n in listed), listed
        assert made["report"]["formats"] == [suffix[1:]]
    assert client.get(f"{API}{obj['download']}").status_code == 404


def test_a_running_studio_gives_another_link_through_its_home(tmp_path, capsys):
    assert main(["--login-link", "--home", str(tmp_path)]) == 2
    assert "no Studio is running" in capsys.readouterr().err
    with lock_home(tmp_path, 8710) as lock:
        assert main(["--login-link", "--home", str(tmp_path)]) == 2  # it serves no pages
        lock.seek(0)
        lock.truncate()
        lock.write('{"pid": 1, "port": 8710, "ui": ["127.0.0.1", 8710]}')
        lock.flush()
        capsys.readouterr()
        assert main(["--login-link", "--home", str(tmp_path)]) == 0
    link = capsys.readouterr().out.strip()
    assert link.startswith("http://127.0.0.1:8710/#code=")
    assert login.redeem(tmp_path, link.split("#code=")[1])


def test_the_switch_for_login_links_is_open_until_the_start(tmp_path, capsys):
    assert studio_main._parser().parse_args([]).login_links is None
    assert studio_main._parser().parse_args(["--login-links"]).login_links is True
    assert studio_main._parser().parse_args(["--no-login-links"]).login_links is False
    with lock_home(tmp_path, 8710):
        assert main(["--login-link", "--home", str(tmp_path)]) == 2
    assert "--login-links" in capsys.readouterr().err


def test_a_link_goes_to_a_terminal_and_not_into_a_services_log(tmp_path, capsys, monkeypatch):
    opened = []
    monkeypatch.setattr(studio_main, "_open_when_up", lambda *a: opened.append(a))
    args = studio_main.argparse.Namespace(port=8710, open=None)
    monkeypatch.setattr(studio_main.sys.stderr, "isatty", lambda: False)
    studio_main._show_pages(args, tmp_path, "127.0.0.1")
    said = capsys.readouterr().err
    assert "--login-link" in said and "#code=" not in said and not opened
    monkeypatch.setattr(studio_main.sys.stderr, "isatty", lambda: True)
    monkeypatch.setattr(studio_main, "_on_a_desktop", lambda: False)
    studio_main._show_pages(args, tmp_path, "0.0.0.0")  # noqa: S104
    said = capsys.readouterr().err
    assert "http://127.0.0.1:8710/#code=" in said and not opened


@pytest.mark.parametrize(
    ("flags", "desktop", "links"),
    [
        (["--ui", "UI"], True, True),  # started in a terminal on a desktop
        (["--ui", "UI"], False, False),  # a service
        (["--ui", "UI", "--open"], False, True),
        (["--ui", "UI", "--no-open"], True, False),
        (["--ui", "UI", "--no-open", "--login-links"], False, True),  # the desktop app
        (["--ui", "UI", "--no-login-links"], True, False),
        ([], True, False),  # no pages to sign in to
    ],
)
def test_login_links_are_on_where_the_studio_opens_its_pages(
    tmp_path, capsys, monkeypatch, flags, desktop, links
):
    made = {}
    monkeypatch.setattr(studio_main, "_on_a_desktop", lambda: desktop)
    monkeypatch.setattr(studio_main, "_open_when_up", lambda *a: None)
    monkeypatch.setattr(studio_main, "import_roots", lambda extra: [])
    monkeypatch.setattr(
        studio_main, "create_app", lambda **kw: made.update(kw) or SimpleNamespace()
    )
    monkeypatch.setattr(studio_main.uvicorn, "run", lambda *a, **kw: None)
    flags = [str(tmp_path) if f == "UI" else f for f in flags]
    flags += ["--home", str(tmp_path / "home"), "--projects-dir", str(tmp_path / "projects")]
    assert main(flags) == 0
    assert made["login_links"] is links
    token = (tmp_path / "home" / "token").read_text()
    assert (token in capsys.readouterr().err) is not links
