import json
import stat

import pytest
from fastapi.testclient import TestClient
from svc_helpers import AUTH, TOKEN, make_app
from test_tls_pairing import HOSTS, _fake_tailscale, _pinned_get

from recon.service import tls
from recon.service.network import Interface, phone_hosts, plan_addresses
from recon.service.serving import HttpsListener

API = "/api/v1"
ANY = "0.0.0.0"  # noqa: S104


def _app(tmp_path):
    ident = tls.load_or_create(tmp_path / "tls", HOSTS)
    return make_app(tmp_path, tls=ident, hosts=lambda: ["10.0.0.5"]), ident


def test_https_serves_a_protected_route_only_with_the_token(tmp_path):
    app, ident = _app(tmp_path)
    listener = HttpsListener(app, ["127.0.0.1"], 0, ident)
    listener.start()
    try:
        bare = _pinned_get(listener.port, ident.pin, "/api/v1/projects")
        assert bare.startswith(b"HTTP/1.1 401")
        headers = f"Authorization: Bearer {TOKEN}\r\n"
        authed = _pinned_get(listener.port, ident.pin, "/api/v1/projects", headers)
        assert authed.startswith(b"HTTP/1.1 200")
    finally:
        listener.stop()


def test_a_failed_bind_closes_the_sockets_already_open(tmp_path):
    app, ident = _app(tmp_path)
    first = HttpsListener(app, ["127.0.0.1"], 0, ident)
    try:
        with pytest.raises(OSError):
            HttpsListener(app, ["127.0.0.2", "127.0.0.1"], first.port, ident)
    finally:
        first.stop()


def test_a_named_host_binds_and_advertises_only_itself(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))
    ifaces = [Interface("wlan0", "192.168.1.20"), Interface("eth0", "10.0.0.5")]
    assert phone_hosts("10.0.0.5", ifaces, "m.ts.net", ts_ips=["100.64.0.5"]) == ["10.0.0.5"]
    assert plan_addresses("10.0.0.5", ifaces) == (["10.0.0.5"], ["10.0.0.5"])


def test_a_named_tailnet_host_keeps_the_magicdns_name():
    ifaces = [Interface("wlan0", "192.168.1.20")]
    assert phone_hosts("100.64.0.5", ifaces, "m.ts.net", ts_ips=["100.64.0.5"]) == [
        "m.ts.net",
        "100.64.0.5",
    ]


def test_macos_path_binds_the_tailnet_address_the_name_points_at(tmp_path, monkeypatch):
    doc = json.dumps({"Self": {"DNSName": "mac.tail1.ts.net."}})
    script = f"case \"$1\" in status) echo '{doc}';; ip) echo 100.64.0.9;; esac"
    _fake_tailscale(tmp_path, monkeypatch, script)
    hosts, bind = plan_addresses(ANY, [], guessed_ips=["192.168.1.20", "172.17.0.1"])
    assert hosts == ["mac.tail1.ts.net", "192.168.1.20", "100.64.0.9"]
    assert bind == ["192.168.1.20", "100.64.0.9"]


def test_loopback_host_plans_no_https():
    assert plan_addresses("127.0.0.1") == (["127.0.0.1"], [])


def test_advertised_hosts_are_looked_up_once_per_window():
    from recon.service.app import cached

    calls = []
    get = cached(lambda: calls.append(1) or ["h"], ttl_s=60)
    assert get() == get() == ["h"]
    assert len(calls) == 1


def test_an_empty_key_file_is_replaced_with_a_warning(tmp_path, caplog):
    (tmp_path / "key.pem").write_bytes(b"")
    with caplog.at_level("WARNING", logger="recon.service"):
        ident = tls.load_or_create(tmp_path, HOSTS)
    assert "replacing" in caplog.text
    assert stat.S_IMODE(ident.key_path.stat().st_mode) == 0o600
    assert not (tmp_path / "key.tmp").exists()
    assert tls.load_or_create(tmp_path, HOSTS).pin == ident.pin


def _run_cli(monkeypatch, tmp_path, argv):
    from recon.service import __main__ as cli

    seen = {"run": None, "https": None}

    class FakeListener:
        def __init__(self, app, ips, port, identity):
            seen["https"] = (ips, port)

        def start(self):
            pass

        def stop(self):
            pass

    def fake_run(app, host, port, **kw):
        seen["run"] = (host, port)

    monkeypatch.setattr(cli.uvicorn, "run", fake_run)
    monkeypatch.setattr(cli, "HttpsListener", FakeListener)
    monkeypatch.setattr(
        cli, "plan_addresses", lambda host: (["m.ts.net", "192.168.1.20"], ["192.168.1.20"])
    )
    cli.main(["--projects-dir", str(tmp_path / "p"), "--port", "18999", "--token", "t", *argv])
    return seen


def test_with_tls_http_is_loopback_only_and_https_gets_the_planned_ips(monkeypatch, tmp_path):
    seen = _run_cli(monkeypatch, tmp_path, ["--host", ANY])
    assert seen["run"] == ("127.0.0.1", 18999)
    assert seen["https"] == (["192.168.1.20"], 18999)


def test_no_tls_keeps_the_old_binding(monkeypatch, tmp_path):
    seen = _run_cli(monkeypatch, tmp_path, ["--host", ANY, "--no-tls"])
    assert seen["run"] == (ANY, 18999)
    assert seen["https"] is None


def test_a_loopback_host_has_no_https_listener(monkeypatch, tmp_path):
    seen = _run_cli(monkeypatch, tmp_path, [])
    assert seen["run"] == ("127.0.0.1", 18999)
    assert seen["https"] is None


def test_the_qr_route_does_not_extend_the_code(tmp_path):
    now = [1000.0]
    app = make_app(tmp_path, clock=lambda: now[0], hosts=lambda: ["10.0.0.5"])
    with TestClient(app, headers=AUTH) as c:
        code = c.post(f"{API}/pairing/start").json()["code"]
        now[0] += 250
        assert c.get(f"{API}/pairing/qr").status_code == 200
        now[0] += 51
        assert c.post(f"{API}/pair", json={"code": code}).status_code == 403


def test_the_certificate_and_the_catalog_list_live_in_the_home(monkeypatch, tmp_path):
    _run_cli(monkeypatch, tmp_path, ["--host", ANY, "--home", str(tmp_path / "elsewhere")])
    assert (tmp_path / "elsewhere" / "tls" / "key.pem").is_file()
    listed = json.loads((tmp_path / "elsewhere" / "catalogs.json").read_text())
    assert [c["path"] for c in listed["catalogs"]] == [str(tmp_path / "p")]
    assert not (tmp_path / "p" / ".studio").exists()


def test_a_studio_from_before_the_home_keeps_its_certificate(monkeypatch, tmp_path):
    pin = tls.load_or_create(tmp_path / "p" / ".studio" / "tls", HOSTS).pin
    _run_cli(monkeypatch, tmp_path, ["--host", ANY, "--home", str(tmp_path / "moved")])
    assert tls.load_or_create(tmp_path / "moved" / "tls", HOSTS).pin == pin
