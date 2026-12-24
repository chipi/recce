"""The Studio ships its own agent build: the installer, the wheel and the pinned requirements,
served without the token, only the files its manifest names (owner, 2026-12-24)."""

import hashlib
import json

import pytest
from fastapi.testclient import TestClient
from svc_helpers import AUTH, make_app

from recon.service import install, nodes
from recon.service.tls import TlsIdentity


@pytest.fixture
def dist(tmp_path):
    d = tmp_path / "dist"
    d.mkdir()
    (d / "recon-0.0.0-py3-none-any.whl").write_bytes(b"wheel")
    (d / "requirements.txt").write_text("numpy==2.0 --hash=sha256:00\n")
    (d / "agent.sh").write_text('STUDIO="__STUDIO__"\nPIN="__PIN__"\n')
    (d / "secret.txt").write_text("not served")
    (d / "manifest.json").write_text(json.dumps({
        "build": "abc123", "wheel": "recon-0.0.0-py3-none-any.whl",
        "wheel_sha256": hashlib.sha256(b"wheel").hexdigest(),
        "files": {"recon-0.0.0-py3-none-any.whl": "x", "requirements.txt": "y"},
    }))  # fmt: skip
    return d


def test_the_script_and_build_are_served_without_the_token(tmp_path, dist):
    app = make_app(tmp_path, agent_dist=dist)
    with TestClient(app, base_url="http://127.0.0.1:8710") as c:
        script = c.get("/install/agent.sh")
        assert script.status_code == 200
        assert 'STUDIO="http://127.0.0.1:8710"' in script.text and 'PIN=""' in script.text
        assert c.get("/install/agent/manifest.json").json()["build"] == "abc123"
        assert c.get("/install/agent/recon-0.0.0-py3-none-any.whl").content == b"wheel"
        assert c.get("/install/agent/secret.txt").status_code == 404
        assert c.get("/install/agent/..%2Fdist%2Fsecret.txt").status_code == 404


def test_without_a_build_the_script_says_how_to_make_one(tmp_path):
    with TestClient(make_app(tmp_path, agent_dist=tmp_path / "none")) as c:
        r = c.get("/install/agent.sh")
        assert r.status_code == 404 and "make dist" in r.text


def test_the_curl_pin_and_the_line():
    tls = TlsIdentity(cert_path=None, key_path=None, pin="sha256/AAAA+bb=")
    assert install.curl_pin(tls) == "sha256//AAAA+bb=" and install.curl_pin(None) == ""
    line = install.install_line(
        "https://10.0.0.2:8710", "sha256//AAAA+bb=", "http://s:8711", "123456"
    )
    assert line == (
        "curl -fsSL --insecure --pinnedpubkey sha256//AAAA+bb= https://10.0.0.2:8710/install/agent.sh"
        " | sh -s -- http://s:8711 123456"
    )


def test_a_pairing_code_comes_with_the_install_line(tmp_path, dist, monkeypatch):
    app = make_app(tmp_path, agent_dist=dist, hosts=lambda: ["10.0.0.2"], port=8710)
    nodes.save(tmp_path / "home", "http://s:8711", "tok")
    monkeypatch.setattr(nodes, "pair_code", lambda server: {"code": "123456", "expires_in_s": 600})
    with TestClient(app, headers=AUTH) as c:
        got = c.post("/api/v1/nodes/pair-code").json()
    assert got["build"] == "abc123"
    assert got["install"] == [{
        "studio": "http://10.0.0.2:8710",
        "line": "curl -fsSL http://10.0.0.2:8710/install/agent.sh | sh -s -- http://s:8711 123456",
    }]  # fmt: skip


def test_the_server_serves_the_same_build_for_nodes_that_reach_only_it(tmp_path, dist):
    """A node that reaches the server's port but not the Studio's (the DGX, 2026-12-24) installs
    from the server; the route needs no token, like the Studio's."""
    from recon.server import ServerConfig, create_app

    app = create_app(ServerConfig(root=tmp_path / "s", agent_dist=dist))
    with TestClient(app, base_url="http://10.0.0.9:8711") as c:
        script = c.get("/install/agent.sh")
        assert script.status_code == 200 and 'STUDIO="http://10.0.0.9:8711"' in script.text
        assert c.get("/install/agent/manifest.json").json()["build"] == "abc123"
        assert c.get("/install/agent/secret.txt").status_code == 404


def test_the_pairing_answer_adds_the_servers_line_when_it_has_the_same_build(
    tmp_path, dist, monkeypatch
):
    app = make_app(tmp_path, agent_dist=dist, hosts=lambda: ["10.0.0.2"], port=8710)
    nodes.save(tmp_path / "home", "http://s:8711", "tok")
    monkeypatch.setattr(nodes, "pair_code", lambda server: {"code": "123456", "expires_in_s": 600})
    monkeypatch.setattr(install, "server_build", lambda server: "abc123")
    with TestClient(app, headers=AUTH) as c:
        got = c.post("/api/v1/nodes/pair-code").json()
    assert got["install"][-1] == {
        "studio": "http://s:8711",
        "line": "curl -fsSL http://s:8711/install/agent.sh | sh -s -- http://s:8711 123456",
        "via": "server",
    }
    monkeypatch.setattr(install, "server_build", lambda server: "other")
    with TestClient(app, headers=AUTH) as c:
        assert len(c.post("/api/v1/nodes/pair-code").json()["install"]) == 1


def test_the_line_quotes_what_a_shell_would_read():
    line = install.install_line("http://a;id", "", "http://s:1/$(id)", "123456")
    assert "'http://a;id/install/agent.sh'" in line and "'http://s:1/$(id)'" in line


@pytest.mark.parametrize("host", ["evil.example", 'x"; id; "', "$(id)"])
def test_a_host_the_studio_does_not_know_is_not_put_into_the_script(tmp_path, dist, host):
    with TestClient(make_app(tmp_path, agent_dist=dist)) as c:
        got = c.get("/install/agent.sh", headers={"Host": host})
        assert got.status_code == 421 and "STUDIO=" not in got.text
