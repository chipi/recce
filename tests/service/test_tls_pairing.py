import hashlib
import json
import socket
import ssl
import stat
import urllib.parse

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from fastapi.testclient import TestClient
from svc_helpers import AUTH, make_app

from recon.service import network, tls
from recon.service.network import Interface, phone_hosts, tailscale_name
from recon.service.pairing import build_pair_url, parse_pair_url, qr_svg
from recon.service.serving import HttpsListener

API = "/api/v1"
ANY = "0.0.0.0"  # noqa: S104
HOSTS = ["192.168.1.20", "100.64.0.5", "studio.tail1234.ts.net"]


# certificate


def test_certificate_is_made_once_and_reused(tmp_path):
    first = tls.load_or_create(tmp_path, HOSTS)
    stamp = first.cert_path.stat().st_mtime_ns
    cert_bytes = first.cert_path.read_bytes()
    again = tls.load_or_create(tmp_path, list(reversed(HOSTS)))
    assert again == first
    assert again.cert_path.read_bytes() == cert_bytes
    assert again.cert_path.stat().st_mtime_ns == stamp


def test_key_is_private_and_a_p256_key(tmp_path):
    ident = tls.load_or_create(tmp_path, HOSTS)
    assert stat.S_IMODE(ident.key_path.stat().st_mode) == 0o600
    key = serialization.load_pem_private_key(ident.key_path.read_bytes(), password=None)
    assert key.curve.name == "secp256r1"
    ident.key_path.chmod(0o644)  # a loosened key is tightened on the next start
    tls.load_or_create(tmp_path, HOSTS)
    assert stat.S_IMODE(ident.key_path.stat().st_mode) == 0o600


def test_certificate_lives_within_apples_limit(tmp_path):
    # iOS refuses a TLS server certificate valid for more than 825 days ("ATS failed system
    # trust", OtherTrustValidityPeriod), pinned or not (the capture app, 2026-12-23).
    cert = x509.load_pem_x509_certificate(
        tls.load_or_create(tmp_path, HOSTS).cert_path.read_bytes()
    )
    days = (cert.not_valid_after_utc - cert.not_valid_before_utc).days
    assert days <= 398


def test_a_certificate_that_lives_too_long_is_reissued_with_the_same_key(tmp_path, monkeypatch):
    monkeypatch.setattr(tls, "VALID_DAYS", 3650)
    old = tls.load_or_create(tmp_path, HOSTS)
    monkeypatch.undo()
    new = tls.load_or_create(tmp_path, HOSTS)
    cert = x509.load_pem_x509_certificate(new.cert_path.read_bytes())
    assert (cert.not_valid_after_utc - cert.not_valid_before_utc).days <= 398
    assert new.pin == old.pin


def test_sans_cover_the_addresses_and_localhost(tmp_path):
    ident = tls.load_or_create(tmp_path, HOSTS)
    cert = x509.load_pem_x509_certificate(ident.cert_path.read_bytes())
    sans = tls.cert_sans(cert)
    assert {"ip:192.168.1.20", "ip:100.64.0.5", "dns:studio.tail1234.ts.net"} <= sans
    assert {"dns:localhost", "ip:127.0.0.1"} <= sans


def test_pin_survives_a_reissue_for_a_new_address_set(tmp_path):
    first = tls.load_or_create(tmp_path, HOSTS)
    old_cert = first.cert_path.read_bytes()
    second = tls.load_or_create(tmp_path, [*HOSTS, "10.9.8.7"])
    assert second.cert_path.read_bytes() != old_cert
    assert "ip:10.9.8.7" in tls.cert_sans(
        x509.load_pem_x509_certificate(second.cert_path.read_bytes())
    )
    assert second.pin == first.pin
    assert second.pin.startswith("sha256/")


def test_pin_is_the_sha256_of_the_spki(tmp_path):
    ident = tls.load_or_create(tmp_path, HOSTS)
    cert = x509.load_pem_x509_certificate(ident.cert_path.read_bytes())
    der = cert.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    import base64

    assert ident.pin == "sha256/" + base64.b64encode(hashlib.sha256(der).digest()).decode()


def test_a_new_key_means_a_new_pin(tmp_path):
    a = tls.load_or_create(tmp_path / "a", HOSTS)
    b = tls.load_or_create(tmp_path / "b", HOSTS)
    assert a.pin != b.pin


# addresses


def test_bridges_are_left_out_by_interface_name():
    ifaces = [
        Interface("lo", "127.0.0.1"),
        Interface("docker0", "172.17.0.1"),
        Interface("br-1a2b3c", "172.18.0.1"),
        Interface("veth9f", "172.19.0.2"),
        Interface("virbr0", "192.168.122.1"),
        Interface("wlan0", "192.168.1.20"),
        Interface("tailscale0", "100.64.0.5"),
        Interface("eth0", "10.0.0.5"),
    ]
    assert phone_hosts(ANY, ifaces) == ["192.168.1.20", "10.0.0.5", "100.64.0.5"]


def test_bridges_are_left_out_without_interface_names():
    guessed = ["172.17.0.1", "172.20.0.1", "192.168.1.20", "172.16.5.9", "192.168.50.1"]
    assert phone_hosts(ANY, [], guessed_ips=guessed) == ["192.168.1.20", "172.16.5.9"]


def test_a_bridge_is_found_by_the_kernel_marker(tmp_path):
    from recon.service.network import is_bridge_name

    (tmp_path / "mybr0" / "bridge").mkdir(parents=True)
    (tmp_path / "eth0").mkdir()
    assert is_bridge_name("mybr0", tmp_path)
    assert not is_bridge_name("eth0", tmp_path)


def test_a_loopback_studio_offers_only_loopback():
    assert phone_hosts("127.0.0.1", [Interface("wlan0", "192.168.1.20")]) == ["127.0.0.1"]


def _fake_tailscale(tmp_path, monkeypatch, body: str) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    script = bin_dir / "tailscale"
    script.write_text(f"#!/bin/sh\n{body}\n")
    script.chmod(0o755)
    monkeypatch.setenv("PATH", str(bin_dir))


def test_magicdns_name_comes_first(tmp_path, monkeypatch):
    doc = json.dumps({"Self": {"DNSName": "studio.tail0000.ts.net."}})
    _fake_tailscale(tmp_path, monkeypatch, f"echo '{doc}'")
    name = tailscale_name()
    assert name == "studio.tail0000.ts.net"
    ifaces = [Interface("wlan0", "192.168.1.20"), Interface("tailscale0", "100.64.0.5")]
    assert phone_hosts(ANY, ifaces, name) == [
        "studio.tail0000.ts.net",
        "192.168.1.20",
        "100.64.0.5",
    ]


@pytest.mark.parametrize("body", ["exit 1", "echo not json", "echo '{}'", "sleep 5"])
def test_a_broken_or_slow_tailscale_gives_no_name(tmp_path, monkeypatch, body):
    _fake_tailscale(tmp_path, monkeypatch, body)
    assert tailscale_name(timeout_s=0.3) is None


def test_no_tailscale_binary_gives_no_name(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))
    # On a Mac with Tailscale.app the app's own binary is the fallback: hide it too.
    monkeypatch.setattr(network, "TAILSCALE_APP", str(tmp_path / "Tailscale.app" / "tailscale"))
    assert tailscale_name() is None


# pair URL and QR


def test_pair_url_decodes_back_to_its_fields():
    fp = "sha256/ab+cd/ef0123456789ABCDEFghij=="
    name = "Marko's Studio & Co"
    addrs = ["studio.tail0000.ts.net:8710", "192.168.1.20:8710", "100.64.0.5:8710"]
    url = build_pair_url("123456", name, fp, addrs)
    assert url.startswith("recce://pair?v=1&code=123456&name=")
    assert " " not in url and "&Co" not in url
    assert parse_pair_url(url) == {
        "v": "1",
        "code": "123456",
        "name": name,
        "fp": fp,
        "addr": addrs,
    }
    assert [v for k, v in urllib.parse.parse_qsl(url.split("?", 1)[1]) if k == "addr"] == addrs


def test_pair_url_without_tls_has_no_fingerprint():
    url = build_pair_url("123456", "s", None, ["h:1"])
    assert "fp=" not in url
    assert parse_pair_url(url)["fp"] is None


def test_qr_is_an_svg():
    svg = qr_svg(build_pair_url("123456", "s", "sha256/x", ["h:1"]))
    assert svg.startswith(b"<svg") and b"</svg>" in svg


def _app(tmp_path, tls_on: bool):
    ident = tls.load_or_create(tmp_path / "tls", HOSTS) if tls_on else None
    return make_app(
        tmp_path, tls=ident, studio_name="Test Studio", hosts=lambda: ["studio.ts.net", "10.0.0.5"]
    ), ident


def test_pairing_answer_with_tls(tmp_path):
    app, ident = _app(tmp_path, True)
    with TestClient(app, headers=AUTH) as c:
        body = c.post(f"{API}/pairing/start").json()
        assert body["scheme"] == "https" and body["fingerprint"] == ident.pin
        assert body["studio_name"] == "Test Studio"
        port = urllib.parse.urlsplit(body["addresses"][0]).port
        assert body["addresses"] == [f"https://studio.ts.net:{port}", f"https://10.0.0.5:{port}"]
        parsed = parse_pair_url(body["pair_url"])
        assert parsed["code"] == body["code"] and parsed["fp"] == ident.pin
        assert parsed["addr"] == [f"studio.ts.net:{port}", f"10.0.0.5:{port}"]
        paired = TestClient(app).post(f"{API}/pair", json={"code": body["code"]}).json()
        assert paired["scheme"] == "https" and paired["fingerprint"] == ident.pin


def test_pairing_answer_without_tls(tmp_path):
    app, _ = _app(tmp_path, False)
    with TestClient(app, headers=AUTH) as c:
        body = c.post(f"{API}/pairing/start").json()
        assert body["scheme"] == "http" and body["fingerprint"] is None
        assert all(a.startswith("http://") for a in body["addresses"])
        assert "fp=" not in body["pair_url"]


def test_qr_route_needs_auth_and_reuses_the_live_code(tmp_path):
    app, _ = _app(tmp_path, True)
    assert TestClient(app).get(f"{API}/pairing/qr").status_code == 401
    with TestClient(app, headers=AUTH) as c:
        first = c.get(f"{API}/pairing/qr")
        assert first.status_code == 200
        assert first.headers["content-type"].startswith("image/svg+xml")
        assert first.content.startswith(b"<svg")
        assert c.get(f"{API}/pairing/qr").content == first.content
        code = app.state.auth.current_code()
        assert code
        assert c.post(f"{API}/pairing/start").json()["code"] != code  # a fresh start is a new code


# HTTPS round trip


def _pinned_get(port: int, pin: str, path: str = "/api/v1/health", headers: str = "") -> bytes:
    """Connect over TLS, check the SPKI pin before sending anything, then GET."""
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE  # the pin replaces chain and name checks
    with socket.create_connection(("127.0.0.1", port), timeout=5) as raw:
        with ctx.wrap_socket(raw) as conn:
            der = conn.getpeercert(binary_form=True)
            if tls.cert_pin(x509.load_der_x509_certificate(der)) != pin:
                raise ssl.SSLError("certificate pin mismatch")
            conn.sendall(
                f"GET {path} HTTP/1.1\r\nHost: x\r\n{headers}Connection: close\r\n\r\n".encode()
            )
            data = b""
            while chunk := conn.recv(65536):
                data += chunk
            return data


def test_https_round_trip_with_a_pinned_key(tmp_path):
    app, ident = _app(tmp_path, True)
    listener = HttpsListener(app, ["127.0.0.1"], 0, ident)
    listener.start()
    try:
        reply = _pinned_get(listener.port, ident.pin)
        assert reply.startswith(b"HTTP/1.1 200") and b'"ok":true' in reply
        wrong = "sha256/" + "A" * 43 + "="
        with pytest.raises(ssl.SSLError):
            _pinned_get(listener.port, wrong)
        with pytest.raises(ssl.SSLError):  # an ordinary client refuses a self-signed certificate
            with socket.create_connection(("127.0.0.1", listener.port), timeout=5) as raw:
                ssl.create_default_context().wrap_socket(raw, server_hostname="127.0.0.1")
    finally:
        listener.stop()
