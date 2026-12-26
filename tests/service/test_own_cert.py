"""A certificate of the person's own, and a port of its own for phones."""

import base64
import contextlib
import hashlib
import json
import socket
import ssl
import threading
import time
from datetime import UTC, datetime, timedelta

import httpx
import pytest
import uvicorn
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.x509.oid import NameOID
from fastapi.testclient import TestClient
from svc_helpers import AUTH, TOKEN, make_app

from recon.service import __main__ as cli
from recon.service import own_cert
from recon.service.own_cert import OwnCertificate, OwnCertificateError, covers, parse_public_name
from recon.service.pairing import parse_pair_url
from recon.service.serving import HttpsListener
from recon.service.tls import spki_pin

API = "/api/v1"
ANY = "0.0.0.0"  # noqa: S104
NAME = "studio.example.org"


def _name(common: str) -> x509.Name:
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, common)])


class Authority:
    """A test authority that writes certificates and keys under a folder."""

    def __init__(self, folder) -> None:
        self.folder = folder
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.cert = self._sign(_name("Test Authority"), self.key.public_key(), ca=True)
        self.ca_path = folder / "ca.pem"
        self.ca_path.write_bytes(self.cert.public_bytes(serialization.Encoding.PEM))

    def _sign(self, subject, public, *, ca=False, names=(), days=90, issuer_key=None, issuer=None):
        now = datetime.now(UTC)
        builder = (
            x509.CertificateBuilder()
            .subject_name(subject)
            .issuer_name(issuer or _name("Test Authority"))
            .public_key(public)
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(days=100))
            .not_valid_after(now + timedelta(days=days))
            .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True)
        )
        if names:
            alt = x509.SubjectAlternativeName([x509.DNSName(n) for n in names])
            builder = builder.add_extension(alt, critical=False)
        if not ca:
            usage = x509.ExtendedKeyUsage([x509.oid.ExtendedKeyUsageOID.SERVER_AUTH])
            builder = builder.add_extension(usage, critical=False)
        key_id = x509.AuthorityKeyIdentifier.from_issuer_public_key(self.key.public_key())
        if not ca:
            builder = builder.add_extension(key_id, critical=False)
        else:
            usage = x509.KeyUsage(False, False, False, False, False, True, True, False, False)
            builder = builder.add_extension(usage, critical=True).add_extension(
                x509.SubjectKeyIdentifier.from_public_key(public), critical=False
            )
        return builder.sign(issuer_key or self.key, hashes.SHA256())

    def issue(self, key=None, names=(NAME,), days=90, self_signed=False):
        key = key or ec.generate_private_key(ec.SECP256R1())
        leaf = self._sign(
            _name(names[0]),
            key.public_key(),
            names=names,
            days=days,
            issuer_key=key if self_signed else None,
            issuer=_name(names[0]) if self_signed else None,
        )
        cert_path, key_path = self.folder / "fullchain.pem", self.folder / "privkey.pem"
        chain = leaf.public_bytes(serialization.Encoding.PEM)
        if not self_signed:
            chain += self.cert.public_bytes(serialization.Encoding.PEM)
        _replace(cert_path, chain)
        _replace(key_path, _pem(key))
        return cert_path, key_path, key


def _pem(key) -> bytes:
    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )


def _replace(path, data: bytes) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(data)
    tmp.chmod(0o600)
    tmp.replace(path)


def phone_pin(key) -> str:
    """`Pin.of(p256Point:)` in apps/ios/Sources/Pinning.swift."""
    header = bytes.fromhex("3059301306072a8648ce3d020106082a8648ce3d030107034200")
    point = key.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    return "sha256/" + base64.b64encode(hashlib.sha256(header + point).digest()).decode()


@pytest.fixture
def authority(tmp_path):
    folder = tmp_path / "certs"
    folder.mkdir()
    return Authority(folder)


def _own(authority, **kw) -> OwnCertificate:
    cert_path, key_path, _ = authority.issue(**kw)
    return OwnCertificate(cert_path, key_path, NAME, 443)


def test_the_pin_is_the_phones_for_that_key(authority):
    cert_path, key_path, key = authority.issue()
    assert OwnCertificate(cert_path, key_path, NAME, 443).pin == phone_pin(key)


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("studio.example.org", ("studio.example.org", None)),
        ("Studio.Example.Org.:443", ("studio.example.org", 443)),
        ("[2001:db8::1]:8443", ("2001:db8::1", 8443)),
    ],
)
def test_a_public_name_with_or_without_a_port(text, found):
    assert parse_public_name(text) == found


@pytest.mark.parametrize(
    "text",
    ["", "https://studio.example.org", "a.example.org/x", "a b", "a:0", "a:99999", "u@a", "a?x"],
)
def test_what_is_not_a_public_name(text):
    with pytest.raises(OwnCertificateError):
        parse_public_name(text)


@pytest.mark.parametrize(
    ("san", "host", "covered"),
    [
        ("studio.example.org", "STUDIO.example.org.", True),
        ("*.example.org", "studio.example.org", True),
        ("*.example.org", "example.org", False),
        ("*.example.org", "a.studio.example.org", False),
        ("*.org", "example.org", False),
        ("studio.example.org", "other.example.org", False),
    ],
)
def test_the_names_a_certificate_covers(authority, san, host, covered):
    cert_path, _, _ = authority.issue(names=(san,))
    cert = x509.load_pem_x509_certificates(cert_path.read_bytes())[0]
    assert covers(cert, host) is covered


def _refused(cert_path, key_path, *words):
    with pytest.raises(OwnCertificateError) as said:
        OwnCertificate(cert_path, key_path, NAME, 443)
    for word in words:
        assert word in str(said.value)


@pytest.mark.parametrize(
    "key",
    [
        rsa.generate_private_key(public_exponent=65537, key_size=2048),
        ec.generate_private_key(ec.SECP384R1()),
    ],
    ids=["rsa", "p384"],
)
def test_only_a_p256_key_is_taken(authority, key):
    cert_path, key_path, _ = authority.issue(key=key)
    _refused(cert_path, key_path, "P-256", "--key-type ecdsa --elliptic-curve secp256r1")


def test_each_file_that_cannot_be_used_is_said(authority, tmp_path):
    cert_path, key_path, key = authority.issue()
    _refused(tmp_path / "no.pem", key_path, "cannot be read")
    _refused(cert_path, tmp_path / "no.pem", "cannot be read")
    _refused(key_path, key_path, "not a PEM certificate")
    _refused(cert_path, cert_path, "not a PEM private key")
    locked = tmp_path / "locked.pem"
    locked.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.BestAvailableEncryption(b"x"),
        )
    )
    _refused(cert_path, locked, "password")
    other = tmp_path / "other.pem"
    other.write_bytes(_pem(ec.generate_private_key(ec.SECP256R1())))
    _refused(cert_path, other, "does not belong")


def test_a_certificate_for_another_name_is_refused(authority):
    cert_path, key_path, _ = authority.issue(names=("other.example.org",))
    _refused(cert_path, key_path, "does not cover")


def test_an_expired_certificate_is_refused(authority):
    cert_path, key_path, _ = authority.issue(days=-1)
    _refused(cert_path, key_path, "expired")


def test_an_end_within_three_weeks_is_warned_of(authority):
    assert _own(authority, days=30).warnings() == []
    [said] = _own(authority, days=20).warnings()
    assert "expires on" in said and NAME in said


def test_a_key_others_can_read_is_warned_of(authority):
    own = _own(authority)
    assert own.key_warning() is None
    own.key_path.chmod(0o640)
    assert "chmod 600" in own.key_warning()


def test_the_public_name_claims_no_trust(authority):
    issued = _own(authority).public()
    assert issued.works and "must trust" in issued.reason and "Test Authority" in issued.reason
    alone = _own(authority, self_signed=True).public()
    assert not alone.works and "signed by itself" in alone.reason


def test_a_renewal_keeps_the_pin_and_a_new_key_is_another(authority):
    cert_path, key_path, key = authority.issue()
    first = OwnCertificate(cert_path, key_path, NAME, 443).pin
    authority.issue(key=key)
    assert OwnCertificate(cert_path, key_path, NAME, 443).pin == first
    authority.issue()
    assert OwnCertificate(cert_path, key_path, NAME, 443).pin != first


def _serial(port: int, authority, server_hostname: str | None) -> int:
    """A verifying handshake: the chain to the test authority, and the name when one is sent."""
    context = ssl.create_default_context(cafile=str(authority.ca_path))
    context.check_hostname = server_hostname is not None
    with (
        socket.create_connection(("127.0.0.1", port), timeout=5) as raw,
        context.wrap_socket(raw, server_hostname=server_hostname) as conn,
    ):
        return x509.load_der_x509_certificate(conn.getpeercert(binary_form=True)).serial_number


def _on_disk(path) -> int:
    return x509.load_pem_x509_certificates(path.read_bytes())[0].serial_number


@pytest.mark.parametrize("sni", [NAME, None], ids=["by name", "by address"])
def test_a_renewed_certificate_is_served_without_a_restart(authority, tmp_path, sni):
    cert_path, key_path, key = authority.issue()
    own = OwnCertificate(cert_path, key_path, NAME, 443)
    app = make_app(tmp_path, tls=own.identity, own_cert=own)
    listener = HttpsListener(app, ["127.0.0.1"], 0, own.identity, context=own.server_context())
    listener.start()
    try:
        first = _on_disk(cert_path)
        assert _serial(listener.port, authority, sni) == first
        authority.issue(key=key)
        renewed = _on_disk(cert_path)
        assert renewed != first
        assert _serial(listener.port, authority, sni) == renewed
        assert own.warnings() == []

        _replace(cert_path, b"half a file")
        assert _serial(listener.port, authority, sni) == renewed
        assert "not used" in own.warnings()[0]

        authority.issue()  # another key: paired phones would refuse it
        assert _serial(listener.port, authority, sni) == renewed
        assert "another key" in own.warnings()[0]

        authority.issue(key=key)
        assert _serial(listener.port, authority, sni) == _on_disk(cert_path)
        assert own.warnings() == []
    finally:
        listener.stop()


HOSTS = ["192.168.1.20", "studio.tail0000.ts.net"]


def _app(tmp_path, own):
    return make_app(
        tmp_path,
        tls=own.identity,
        own_cert=own,
        bind_host=ANY,
        port=8710,
        network_port=8712,
        hosts=lambda: list(HOSTS),
    )


def test_the_public_name_follows_the_home_addresses_and_is_named_for_away(
    authority, tmp_path, monkeypatch
):
    monkeypatch.setattr("socket.gethostname", lambda: "studio")
    own = _own(authority)
    with TestClient(_app(tmp_path, own), headers=AUTH) as c:
        body = c.post(f"{API}/pairing/start").json()
        seen = c.get(f"{API}/pairing/addresses").json()
    tried = ["studio.tail0000.ts.net:8712", "192.168.1.20:8712", f"{NAME}:443"]
    assert parse_pair_url(body["pair_url"])["addr"] == tried
    assert body["fingerprint"] == own.pin
    assert body["usable_addresses"] == [f"https://{a}" for a in tried]
    assert seen["recommended"]["host"] == "studio.tail0000.ts.net"
    assert f"use https://{NAME}:443 away" in seen["recommended"]["why"]
    assert seen["addresses"][-1]["kind"] == "public name"
    assert seen["warnings"] == []


def test_a_self_signed_public_name_comes_last(authority, tmp_path, monkeypatch):
    monkeypatch.setattr("socket.gethostname", lambda: "studio")
    with TestClient(_app(tmp_path, _own(authority, self_signed=True)), headers=AUTH) as c:
        body = c.post(f"{API}/pairing/start").json()
        seen = c.get(f"{API}/pairing/addresses").json()
    assert parse_pair_url(body["pair_url"])["addr"][-1] == f"{NAME}:443"
    assert not any(NAME in a for a in body["usable_addresses"])
    assert seen["addresses"][-1]["works"] is False
    assert seen["recommended"]["host"] == "studio.tail0000.ts.net"


def test_the_addresses_route_carries_the_warning(authority, tmp_path):
    with TestClient(_app(tmp_path, _own(authority, days=5)), headers=AUTH) as c:
        [said] = c.get(f"{API}/pairing/addresses").json()["warnings"]
    assert "expires on" in said


def _given(cert_path, key_path, name=NAME) -> list[str]:
    return ["--tls-cert", str(cert_path), "--tls-key", str(key_path), "--public-name", name]


def _refusal(tmp_path, capsys, argv) -> str:
    assert cli.main(["--home", str(tmp_path / "home"), *argv]) == 2
    said = capsys.readouterr().err.strip()
    assert said.startswith("recon studio: ") and len(said.splitlines()) == 1
    assert not (tmp_path / "home").exists()
    return said


def test_the_options_that_do_not_go_together_exit_2(authority, tmp_path, capsys):
    cert_path, key_path, _ = authority.issue()
    lan = ["--host", ANY]
    for argv, words in [
        ([*lan, "--tls-cert", str(cert_path)], "go together"),
        ([*lan, "--public-name", NAME], "go together"),
        (_given(cert_path, key_path), "need HTTPS"),
        ([*lan, "--no-tls", *_given(cert_path, key_path)], "need HTTPS"),
        (["--network-port", "8712"], "need HTTPS"),
        ([*lan, "--network-port", "70000"], "1 to 65535"),
        ([*lan, *_given(cert_path, key_path, "https://x")], "--public-name is a name"),
        ([*lan, *_given(cert_path, key_path, "other.example.org")], "does not cover"),
    ]:
        assert words in _refusal(tmp_path, capsys, argv)


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_two_ports_loopback_plain_and_the_network_one_tls(authority, tmp_path, monkeypatch, capsys):
    cert_path, key_path, key = authority.issue()
    port, network_port = _free_port(), _free_port()
    # Stands for the network address, so that the test listens on this computer only.
    monkeypatch.setattr(cli, "plan_addresses", lambda host: (["192.168.1.20"], ["127.0.0.1"]))
    seen = {}

    def run(app, host, port, **_):
        server = uvicorn.Server(uvicorn.Config(app, host=host, port=port, log_level="warning"))
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        try:
            deadline = time.monotonic() + 10
            while not server.started:
                assert time.monotonic() < deadline
                time.sleep(0.02)
            auth = {"Authorization": f"Bearer {TOKEN}"}
            here = f"http://127.0.0.1:{port}{API}"
            seen["host"] = host
            seen["answer"] = httpx.post(f"{here}/pairing/start", headers=auth).json()
            context = ssl.create_default_context(cafile=str(authority.ca_path))
            context.check_hostname = False
            there = f"https://127.0.0.1:{network_port}{API}/health"
            seen["health"] = httpx.get(there, verify=context).status_code
            with pytest.raises(httpx.HTTPError):
                httpx.get(f"http://127.0.0.1:{network_port}{API}/health", timeout=5)
        finally:
            server.should_exit = True
            thread.join(10)

    monkeypatch.setattr(cli.uvicorn, "run", run)
    home = tmp_path / "home"
    argv = ["--home", str(home), "--projects-dir", str(tmp_path / "p"), "--token", TOKEN]
    argv += ["--host", ANY, "--port", str(port), "--network-port", str(network_port)]
    assert cli.main([*argv, *_given(cert_path, key_path)]) == 0
    assert seen["host"] == "127.0.0.1" and seen["health"] == 200
    addresses = parse_pair_url(seen["answer"]["pair_url"])["addr"]
    assert addresses.index(f"192.168.1.20:{network_port}") < addresses.index(
        f"{NAME}:{network_port}"
    )
    assert seen["answer"]["fingerprint"] == phone_pin(key)
    assert not (home / "tls").exists()
    assert f"Phones use https://{NAME}:{network_port}" in capsys.readouterr().err
    assert json.loads((home / "lock").read_text())


def _renewed_while_read(authority, monkeypatch, key_path):
    """Another key's pair lands after the files were read and before anything else is done."""
    real = own_cert._read
    done = []

    def read(path, what):
        data = real(path, what)
        if path == key_path and not done:
            done.append(True)
            authority.issue()
        return data

    monkeypatch.setattr(own_cert, "_read", read)


def test_a_renewal_that_lands_while_the_files_are_read_is_never_served(authority, monkeypatch):
    cert_path, key_path, key = authority.issue()
    own = OwnCertificate(cert_path, key_path, NAME, 443)
    authority.issue(key=key)  # the same key: a renewal the Studio takes
    _renewed_while_read(authority, monkeypatch, key_path)
    own.refresh()
    assert phone_pin(key) == own.pin
    assert served_pin(own._context) == own.pin
    [said, *_] = own.warnings()
    assert "another key" in said and served_pin(own._context) == own.pin


def test_a_start_during_such_a_renewal_serves_no_key_it_does_not_name(authority, monkeypatch):
    cert_path, key_path, _ = authority.issue()
    _renewed_while_read(authority, monkeypatch, key_path)
    _refused(cert_path, key_path, "changed while")


def served_pin(context: ssl.SSLContext) -> str:
    client = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    client.check_hostname, client.verify_mode = False, ssl.CERT_NONE
    to_client, to_server = ssl.MemoryBIO(), ssl.MemoryBIO()
    from_client, from_server = ssl.MemoryBIO(), ssl.MemoryBIO()
    server = context.wrap_bio(to_server, from_server, server_side=True)
    peer = client.wrap_bio(to_client, from_client)
    for _ in range(10):
        for side in (peer, server):
            with contextlib.suppress(ssl.SSLWantReadError):
                side.do_handshake()
        to_server.write(from_client.read())
        to_client.write(from_server.read())
    leaf = x509.load_der_x509_certificate(peer.getpeercert(binary_form=True))
    return spki_pin(leaf.public_key())
