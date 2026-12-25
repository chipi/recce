"""The setup after a Studio's first start: when it is offered, each step's state, and what it
leaves to the routes every page uses."""

import json
import sys

from fastapi.testclient import TestClient
from svc_helpers import AUTH, make_app
from test_servers import Studio, invitation, link, pairing_code, recce_server, serve

from recon.service import servers, setup_api

API = "/api/v1"


def steps(body: dict) -> dict:
    return {s["id"]: s["state"] for s in body["steps"]}


def local(app) -> TestClient:
    return TestClient(app, headers=AUTH, client=("127.0.0.1", 50000))


def test_a_fresh_home_needs_the_setup_until_it_is_closed(tmp_path):
    with local(make_app(tmp_path)) as c:
        got = c.get(f"{API}/setup").json()
        assert got["needed"] is True and got["role"] is None
        assert [s["id"] for s in got["steps"]] == list(setup_api.STEPS)
        assert steps(got)["rendering"] == "todo"
        assert steps(got)["nodes"] == "not_applicable"
        c.post(f"{API}/setup/all", json={"state": "done"})
        assert c.get(f"{API}/setup").json()["needed"] is False


def test_what_is_done_in_the_setup_does_not_end_it(tmp_path):
    with local(make_app(tmp_path)) as c:
        assert c.get(f"{API}/setup").json()["needed"] is True
        c.post(f"{API}/projects", json={"name": "Reef"}).raise_for_status()
        assert c.get(f"{API}/setup").json()["needed"] is True


def test_a_studio_with_projects_is_not_offered_it_after_an_update(tmp_path):
    with local(make_app(tmp_path)) as c:
        c.post(f"{API}/projects", json={"name": "Reef"}).raise_for_status()
        got = c.get(f"{API}/setup").json()
        assert got["needed"] is False
        assert steps(got)["catalog"] == "done"


def test_a_studio_with_a_linked_server_is_not_offered_it(tmp_path):
    with local(make_app(tmp_path)) as c:
        servers.add(tmp_path / "home", "http://127.0.0.1:1", "t", "")
        got = c.get(f"{API}/setup").json()
        assert got["needed"] is False and got["role"] == "owner"
        assert steps(got)["rendering"] == "done"
        assert steps(got)["nodes"] == "todo"
        assert got["steps"][3]["detail"] == "the server is not answering"


def test_a_studio_that_answered_the_permissions_before_is_not_offered_it(tmp_path):
    (tmp_path / "home").mkdir()
    (tmp_path / "home" / "first_run.json").write_text('{"asked_at": "2026-12-01T00:00:00Z"}')
    with local(make_app(tmp_path)) as c:
        assert c.get(f"{API}/setup").json()["needed"] is False


def test_skip_and_reset(tmp_path):
    with local(make_app(tmp_path)) as c:
        c.get(f"{API}/setup")
        got = c.post(f"{API}/setup/rendering", json={"state": "skipped"}).json()
        assert steps(got)["rendering"] == "skipped"
        record = json.loads((tmp_path / "home" / "first_run.json").read_text())
        assert record["setup"]["steps"]["rendering"]["at"]

        got = c.post(f"{API}/setup/all", json={"state": "skipped"}).json()
        assert got["needed"] is False
        assert steps(got)["catalog"] == steps(got)["phone"] == "skipped"
        assert steps(got)["nodes"] == "not_applicable"

        got = c.post(f"{API}/setup/reset").json()
        assert got["needed"] is True and steps(got)["rendering"] == "todo"
        assert c.post(f"{API}/setup/nothing", json={"state": "done"}).status_code == 404
        assert c.post(f"{API}/setup/phone", json={"state": "todo"}).status_code == 422


def test_a_setup_run_again_on_a_used_studio_is_offered_until_closed(tmp_path):
    with local(make_app(tmp_path)) as c:
        c.post(f"{API}/projects", json={"name": "Reef"}).raise_for_status()
        assert c.post(f"{API}/setup/reset").json()["needed"] is True
        assert c.post(f"{API}/setup/all", json={"state": "skipped"}).json()["needed"] is False


def mac(tmp_path):
    """A Studio on a Mac; nothing here asks the system or opens a guarded folder."""
    app = make_app(tmp_path)
    app.state.places.mac = True
    return app


def test_permissions_put_off_in_the_setup_are_not_asked_again(tmp_path):
    with local(mac(tmp_path)) as c:
        assert steps(c.get(f"{API}/setup").json())["permissions"] == "todo"
        got = c.post(f"{API}/setup/permissions", json={"state": "skipped"}).json()
        assert steps(got)["permissions"] == "skipped"
        assert c.get(f"{API}/import/permissions").json() == {"ask": False}
        # A second run of the setup still says that they were put off.
        assert steps(c.post(f"{API}/setup/reset").json())["permissions"] == "skipped"


def test_permissions_put_off_in_the_dialog_show_as_skipped(tmp_path):
    with local(mac(tmp_path)) as c:
        c.post(f"{API}/import/permissions", json={"skip": True}).raise_for_status()
        assert steps(c.get(f"{API}/setup").json())["permissions"] == "skipped"


def test_answering_the_permissions_keeps_the_setup_record(tmp_path):
    with local(mac(tmp_path)) as c:
        c.get(f"{API}/setup")
        c.post(f"{API}/setup/catalog", json={"state": "done"})
        assert c.get(f"{API}/import/permissions").json() == {"ask": True}
        c.app.state.places.mac = False  # answered without the system being asked
        c.post(f"{API}/import/permissions", json={}).raise_for_status()
        c.app.state.places.mac = True
        got = c.get(f"{API}/setup").json()
        assert got["needed"] is True
        assert steps(got)["catalog"] == steps(got)["permissions"] == "done"


def test_permissions_do_not_apply_to_a_browser_elsewhere(tmp_path):
    with TestClient(mac(tmp_path), headers=AUTH, client=("192.0.2.7", 50000)) as c:
        assert steps(c.get(f"{API}/setup").json())["permissions"] == "not_applicable"


def test_a_paired_phone_marks_its_step(tmp_path):
    with local(make_app(tmp_path)) as c:
        c.get(f"{API}/setup")
        code = c.post(f"{API}/pairing/start").json()["code"]
        c.post(f"{API}/pair", json={"code": code, "client_name": "Phone"}).raise_for_status()
        assert steps(c.get(f"{API}/setup").json())["phone"] == "done"


def test_a_phone_never_sees_the_setup(tmp_path):
    with local(make_app(tmp_path)) as c:
        code = c.post(f"{API}/pairing/start").json()["code"]
        token = c.post(f"{API}/pair", json={"code": code, "client_name": "Phone"}).json()["token"]
        phone = {"Authorization": f"Bearer {token}"}
        for method, path in (
            ("GET", "/setup"),
            ("GET", "/setup/server-line"),
            ("POST", "/setup/reset"),
            ("POST", "/setup/all"),
        ):
            got = c.request(method, API + path, headers=phone, json={"state": "done"})
            assert got.status_code == 403, path


def test_the_line_for_another_machine_names_its_address(tmp_path, monkeypatch):
    dist = tmp_path / "server-dist"
    dist.mkdir()
    (dist / "manifest.json").write_text('{"build": "b", "files": {}}')
    (dist / "server.sh").write_text("#!/bin/sh\n")
    monkeypatch.setenv("RECCE_SERVER_DIST", str(dist))
    app = make_app(tmp_path, port=8710, hosts=lambda: ["studio.example.net"])
    with local(app) as c:
        got = c.get(f"{API}/setup/server-line").json()
        assert got["built"] is True and got["lines"] == []
        assert got["local"][0].endswith(" server install --start")
        assert got["local"][1].endswith(" server pair-code --studio")
        (line,) = c.get(f"{API}/setup/server-line?host=box.example.net").json()["lines"]
        assert "http://studio.example.net:8710/install/server.sh" in line
        assert line.endswith("| sh -s -- --host box.example.net")
        assert c.get(f"{API}/setup/server-line?host=a;rm").status_code == 422
        assert c.get(f"{API}/setup/server-line?host=--dir").status_code == 422


def test_a_program_found_only_in_the_studio_s_environment_is_named_by_path(monkeypatch):
    monkeypatch.setattr(setup_api.shutil, "which", lambda _: f"{sys.prefix}/bin/recon")
    assert setup_api.recon_command() == f"{sys.prefix}/bin/recon"
    monkeypatch.setattr(setup_api.shutil, "which", lambda _: "/usr/local/bin/recon")
    assert setup_api.recon_command() == "recon"
    monkeypatch.setattr(setup_api.shutil, "which", lambda _: None)
    assert setup_api.recon_command().endswith(" -m recon.cli")


def test_joining_and_pairing_in_the_setup_are_the_pages_own_routes(tmp_path):
    """Step 3 has no route of its own: what `join` and `pair` do shows in the setup's state."""
    ident, app = recce_server(tmp_path, "friends")
    other, mine = recce_server(tmp_path, "mine")
    with serve(app, ident) as theirs_at, serve(mine, other) as mine_at:
        url, own_url = theirs_at.url, mine_at.url
        with Studio(tmp_path, "owner") as friend:
            theirs = link(friend, url, ident.pin)
            line = invitation(friend, theirs["id"], url, "Me")
        with Studio(tmp_path, "member") as c:
            assert c.post(f"{API}/servers/join", json={"line": line}).status_code == 200
            got = c.get(f"{API}/setup").json()
            assert got["role"] == "member" and steps(got)["rendering"] == "done"
            assert steps(got)["nodes"] == "not_applicable"
            body = {"server": own_url, "code": pairing_code(own_url, other.pin), "pin": other.pin}
            assert c.post(f"{API}/servers/pair", json=body).status_code == 200
            got = c.get(f"{API}/setup").json()
            assert got["role"] == "owner" and steps(got)["nodes"] == "todo"
