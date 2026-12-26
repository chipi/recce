"""The Studio's link to a Recce server over TLS, held by the server's pin."""

import hashlib
import json
import sys
from pathlib import Path

from fastapi.testclient import TestClient
from svc_helpers import AUTH, make_app

from recon import tlspin
from recon.server import ServerConfig, create_app
from recon.service import install, nodes

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "fixtures" / "server"))
from tls_server import serve

TOKEN = "the-studios-token"  # noqa: S105


def tls_server(tmp_path, dist=None):
    ident = tlspin.load_or_create(tmp_path / "server-tls", ["render.example.net"])
    app = create_app(
        ServerConfig(
            root=tmp_path / "server",
            tls_cert=ident.cert_path,
            tls_key=ident.key_path,
            agent_dist=dist,
        )
    )
    digest = hashlib.sha256(TOKEN.encode()).hexdigest()
    app.state.coordinator.add_token(digest, "studio", "studio")
    return ident, app


def build(tmp_path):
    d = tmp_path / "dist"
    d.mkdir()
    (d / "agent.sh").write_text('STUDIO="__STUDIO__"\nPIN="__PIN__"\n')
    (d / "manifest.json").write_text(json.dumps({"build": "abc123", "files": {}}))
    return d


def test_a_studio_links_by_the_pin_and_hands_it_to_new_nodes(tmp_path, monkeypatch):
    # The Studio reads the secret of the server on this machine from its data folder.
    monkeypatch.setenv("RECCE_SERVER_DIR", str(tmp_path / "server"))
    dist = build(tmp_path)
    ident, server_app = tls_server(tmp_path, dist)
    app = make_app(tmp_path, agent_dist=dist, hosts=lambda: ["10.0.0.2"], port=8710)
    with serve(server_app, ident) as server, TestClient(app, headers=AUTH) as c:
        link = {"server": server.url, "token": TOKEN, "pin": ident.pin}
        saved = c.post("/api/v1/server", json=link).json()
        assert saved["reachable"] is True and "warning" not in saved
        assert nodes.load(tmp_path / "home")["pin"] == ident.pin
        assert c.get("/api/v1/nodes").json()["servers"][0]["nodes"] == []
        got = c.post("/api/v1/nodes/pair-code").json()
    studio_line, server_line = (x["line"] for x in got["install"])
    assert studio_line.endswith(f" {server.url} {got['code']} --pin {ident.pin}")
    assert server_line.startswith(
        f"curl -fsSL --insecure --pinnedpubkey {install.curl_pin(ident)} {server.url}/install/"
    )
    assert server_line.endswith(f"--pin {ident.pin}")


def test_a_studio_with_the_wrong_pin_sends_the_server_nothing(tmp_path):
    ident, server_app = tls_server(tmp_path)
    wrong = tlspin.load_or_create(tmp_path / "wrong", ["render.example.net"]).pin
    with serve(server_app, ident) as server, TestClient(make_app(tmp_path), headers=AUTH) as c:
        link = {"server": server.url, "token": TOKEN, "pin": wrong}
        saved = c.post("/api/v1/server", json=link).json()
        assert saved["reachable"] is False and "not the pinned one" in saved["error"]
        (row,) = c.get("/api/v1/nodes").json()["servers"]
        assert row["reachable"] is False and "not the pinned one" in row["error"]
        assert server.requests == []


def test_an_https_link_without_a_pin_is_not_trusted(tmp_path):
    ident, server_app = tls_server(tmp_path)
    with serve(server_app, ident) as server, TestClient(make_app(tmp_path), headers=AUTH) as c:
        saved = c.post("/api/v1/server", json={"server": server.url, "token": TOKEN}).json()
        assert saved["reachable"] is False and server.requests == []


def test_an_old_plain_link_to_a_tls_server_says_to_link_again(tmp_path):
    ident, server_app = tls_server(tmp_path)
    with serve(server_app, ident) as server, TestClient(make_app(tmp_path), headers=AUTH) as c:
        url = server.url.replace("https:", "http:")
        saved = c.post("/api/v1/server", json={"server": url, "token": TOKEN}).json()
        assert saved["reachable"] is False and "link again" in saved["error"]


def test_a_pin_is_refused_without_https_or_when_malformed(tmp_path):
    with TestClient(make_app(tmp_path), headers=AUTH) as c:
        pin = "sha256/" + "A" * 43 + "="
        for body in (
            {"server": "http://h:1", "token": "t", "pin": pin},
            {"server": "https://h:1", "token": "t", "pin": "sha256/nope"},
        ):
            assert c.post("/api/v1/server", json=body).status_code == 422
    assert nodes.load(tmp_path / "home") is None


def test_the_saved_pin_holds_for_the_server_however_a_job_recorded_it(tmp_path):
    pin = "sha256/" + "A" * 43 + "="
    nodes.save(tmp_path, "https://h:8711", "t", pin)
    assert nodes.linked(tmp_path, "http://h:8711") == ("https://h:8711", pin)
    assert nodes.linked(tmp_path, "https://h:8711/") == ("https://h:8711", pin)
    assert nodes.linked(tmp_path, "https://other:8711") == ("https://other:8711", "")
