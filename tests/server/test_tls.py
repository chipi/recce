"""The Recce server over TLS, and every client's pin of its key (RFC-0021, order of work 1a)."""

import hashlib
import ipaddress
import logging
import os
import shutil
import socket
import ssl
import subprocess
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from fastapi.testclient import TestClient
from tls_server import serve

from recon import tlspin
from recon.agent import Agent, settings
from recon.agent import __main__ as agent_cli
from recon.server import ServerConfig, create_app
from recon.server import __main__ as server_cli
from recon.service import install
from recon.service import tls as studio_tls

B = "/server/v1"


def identity_in(folder, hosts=("render.example.net",)):
    return tlspin.load_or_create(folder, list(hosts), "Recce server")


# Each test server's secret by its pin: what `recon server pair-code` reads in its data folder.
_OWNER_KEYS = {}


def app_for(tmp_path, identity=None, name="s", **kw):
    if identity:
        kw |= {"tls_cert": identity.cert_path, "tls_key": identity.key_path}
        _OWNER_KEYS[identity.pin] = tmp_path / name / "owner.key"
    return create_app(ServerConfig(root=tmp_path / name, bundles_dir=tmp_path / "b", **kw))


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def pinned(url, pin, token=""):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    return tlspin.server_client(url, pin, base_url=url + B, headers=headers, timeout=10)


def pair_over(url, pin, role):
    with pinned(url, pin) as c:
        ours = {"X-Recce-Owner": _OWNER_KEYS[pin].read_text()} if pin in _OWNER_KEYS else {}
        code = c.post("/pairing/start", json={"role": role}, headers=ours).json()["code"]
        return c.post("/pair", json={"code": code, "client_name": role}).json()


# The shared identity -------------------------------------------------------------------------


def test_a_studios_existing_key_and_certificate_are_loaded_not_replaced(tmp_path):
    """Its phones pair against this key: the files stay byte for byte."""
    key = ec.generate_private_key(ec.SECP256R1())
    now = datetime.now(UTC)
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Recce Studio")])
    sans = [x509.DNSName("localhost"), x509.DNSName("mac.local")]
    sans += [x509.IPAddress(ipaddress.ip_address(a)) for a in ("127.0.0.1", "::1")]
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(7)
        .not_valid_before(now - timedelta(days=100))
        .not_valid_after(now + timedelta(days=200))
        .add_extension(x509.SubjectAlternativeName(sans), critical=False)
        .sign(key, hashes.SHA256())
    )
    folder = tmp_path / "tls"
    folder.mkdir()
    pem = serialization.Encoding.PEM
    (folder / "key.pem").write_bytes(
        key.private_bytes(pem, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    )
    (folder / "cert.pem").write_bytes(cert.public_bytes(pem))
    before = [(folder / n).read_bytes() for n in ("key.pem", "cert.pem")]
    found = studio_tls.load_or_create(folder, ["mac.local"])
    assert found.pin == studio_tls.spki_pin(key.public_key())
    assert [(folder / n).read_bytes() for n in ("key.pem", "cert.pem")] == before


@pytest.mark.parametrize("bad", ["sha256/abc", "md5/AAAA", "sha256/" + "!" * 44, ""])
def test_a_pin_that_is_none_is_refused(bad):
    with pytest.raises(ValueError, match="pin"):
        tlspin.normal_pin(bad)


def test_curls_form_of_a_pin_is_read():
    slash = "sha256/" + "/" + "A" * 42 + "="
    assert tlspin.normal_pin(slash) == slash
    assert tlspin.normal_pin(install.curl_form(slash)) == slash


def test_the_same_server_is_never_downgraded():
    assert tlspin.same_server("http://h:1", "https://h:1")
    assert tlspin.same_server("https://h:1/", "https://h:1")
    assert not tlspin.same_server("https://h:1", "http://h:1")
    assert not tlspin.same_server("http://h:1", "https://h:2")


# The pin -------------------------------------------------------------------------------------


def test_the_pinned_server_answers_and_says_what_it_serves(tmp_path):
    ident = identity_in(tmp_path / "tls")
    with serve(app_for(tmp_path, ident), ident) as server, pinned(server.url, ident.pin) as c:
        health = c.get("/health").json()
        assert (health["scheme"], health["fingerprint"]) == ("https", ident.pin)
        got = pair_over(server.url, ident.pin, "node")
        assert (got["scheme"], got["fingerprint"]) == ("https", ident.pin)


def test_another_certificate_for_the_same_name_is_refused_before_any_request(tmp_path):
    pinned_one = identity_in(tmp_path / "mine")
    other = identity_in(tmp_path / "other")
    with serve(app_for(tmp_path, other), other) as server:
        with pinned(server.url, pinned_one.pin, "secret") as c:
            with pytest.raises(httpx.ConnectError, match="not the pinned one"):
                c.get("/health")
            with pytest.raises(httpx.ConnectError, match="not the pinned one"):
                c.post("/pair", json={"code": "000000", "client_name": "x"})
        assert server.requests == []


def test_a_renewed_certificate_is_accepted_and_a_new_key_refused(tmp_path):
    first = identity_in(tmp_path / "tls")
    old_cert = first.cert_path.read_bytes()
    renewed = identity_in(tmp_path / "tls", ["moved.example.net"])
    assert renewed.pin == first.pin and renewed.cert_path.read_bytes() != old_cert
    with serve(app_for(tmp_path, renewed), renewed) as server:
        with pinned(server.url, first.pin) as c:
            assert c.get("/health").status_code == 200
    renewed.key_path.unlink()
    rekeyed = identity_in(tmp_path / "tls", ["moved.example.net"])
    with serve(app_for(tmp_path, rekeyed), rekeyed) as server:
        with pinned(server.url, first.pin) as c, pytest.raises(httpx.ConnectError):
            c.get("/health")
        assert server.requests == []


def test_https_without_a_pin_refuses_a_self_made_certificate(tmp_path):
    ident = identity_in(tmp_path / "tls", ["127.0.0.1"])
    with serve(app_for(tmp_path, ident), ident) as server:
        with tlspin.server_client(server.url, "", timeout=10) as c:
            with pytest.raises(httpx.ConnectError, match="CERTIFICATE_VERIFY_FAILED"):
                c.get(server.url + B + "/health")
        assert server.requests == []


def test_a_pin_never_goes_over_plain_http():
    pin = "sha256/" + "A" * 43 + "="
    with pytest.raises(ValueError, match="https"):
        tlspin.server_client("http://h:1", pin)
    with tlspin.server_client("https://h:1", pin) as c:
        with pytest.raises(httpx.UnsupportedProtocol):
            c.get("http://127.0.0.1:9/")


def test_a_plain_client_says_the_server_turned_to_tls(tmp_path):
    ident = identity_in(tmp_path / "tls")
    with serve(app_for(tmp_path, ident), ident) as server:
        url = server.url.replace("https:", "http:")
        with tlspin.server_client(url, base_url=url, timeout=10) as c:
            for _ in range(2):
                with pytest.raises(tlspin.ServerIsTlsError, match="serves TLS now"):
                    c.get(B + "/health")
        assert server.requests == []


def test_a_plain_client_still_says_a_dead_server_is_dead():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{s.getsockname()[1]}"
    with tlspin.server_client(url, base_url=url, timeout=5) as c:
        with pytest.raises(httpx.ConnectError) as caught:
            c.get("/")
    assert not isinstance(caught.value, tlspin.ServerIsTlsError)


# Agents --------------------------------------------------------------------------------------


@pytest.fixture
def agent_config(tmp_path, monkeypatch):
    monkeypatch.setenv("RECCE_AGENT_CONFIG", str(tmp_path / "agent.toml"))
    return tmp_path / "agent.toml"


def code_from(url, pin):
    with pinned(url, pin) as c:
        ours = {"X-Recce-Owner": _OWNER_KEYS[pin].read_text()}
        return c.post("/pairing/start", headers=ours).json()["code"]


def test_a_node_pairs_with_the_pin_and_registers(tmp_path, agent_config):
    ident = identity_in(tmp_path / "tls")
    with serve(app_for(tmp_path, ident), ident) as server:
        stored = settings.Settings(pin=ident.pin, name="dgx")
        agent_cli.pair(server.url, code_from(server.url, ident.pin), stored)
        back = settings.load()
        assert (back.server, back.pin) == (server.url, ident.pin)
        client = agent_cli._client(back.server, back.pin, back.token)
        assert Agent(client, tmp_path / "cache", "dgx").register()


def test_a_node_given_the_wrong_pin_or_none_does_not_pair(tmp_path, agent_config):
    ident = identity_in(tmp_path / "tls")
    wrong = identity_in(tmp_path / "wrong").pin
    with serve(app_for(tmp_path, ident), ident) as server:
        code = code_from(server.url, ident.pin)
        server.requests.clear()
        with pytest.raises(SystemExit, match="not the pinned one"):
            agent_cli.pair(server.url, code, settings.Settings(pin=wrong))
        with pytest.raises(SystemExit, match="--pin"):
            agent_cli.pair(server.url, code, settings.Settings())
        assert server.requests == [] and not agent_config.exists()


def test_pairing_again_over_tls_retires_the_plain_pairing(tmp_path, agent_config):
    ident = identity_in(tmp_path / "tls")
    app = app_for(tmp_path, ident)
    app.state.coordinator.add_token(token_hash("sent-in-the-clear"), "old", "node")
    with serve(app, ident) as server:
        stored = settings.Settings(
            server=server.url.replace("https:", "http:"),
            token="sent-in-the-clear",  # noqa: S106
            pin=ident.pin,
        )
        agent_cli.pair(server.url, code_from(server.url, ident.pin), stored)
    assert app.state.coordinator.token(token_hash("sent-in-the-clear")) is None


def test_a_node_paired_before_tls_logs_one_line_and_sends_nothing(tmp_path, caplog):
    ident = identity_in(tmp_path / "tls")
    with serve(app_for(tmp_path, ident), ident) as server:
        url = server.url.replace("https:", "http:")
        agent = Agent(agent_cli._client(url, "", "t"), tmp_path / "cache", "old", poll_s=0.01)
        with caplog.at_level(logging.WARNING, logger="recon.agent"):
            agent.loop(max_idle_s=0.5)
        said = [r.getMessage() for r in caplog.records]
        assert len(said) == 1 and "serves TLS now: pair or link again" in said[0]
        assert server.requests == []


def test_a_node_paired_before_tls_works_on_against_a_plain_server(tmp_path, agent_config):
    with serve(app_for(tmp_path)) as server:
        with tlspin.server_client(server.url, timeout=10) as c:
            ours = {"X-Recce-Owner": (tmp_path / "s" / "owner.key").read_text()}
            code = c.post(server.url + B + "/pairing/start", headers=ours).json()["code"]
        agent_cli.pair(server.url, code, settings.Settings())
        back = settings.load()
        assert back.pin == "" and "pin" not in agent_config.read_text()
        client = agent_cli._client(back.server, back.pin, back.token)
        assert Agent(client, tmp_path / "cache", "old").register()


def test_the_pin_given_at_pairing_replaces_the_stored_one(agent_config, monkeypatch):
    settings.save(settings.Settings(server="https://h:1", token="t", pin="sha256/old"))  # noqa: S106
    seen = []
    monkeypatch.setattr(agent_cli, "pair", lambda server, code, s: seen.append(s.pin))
    agent_cli.main(["pair", "http://h:1", "123456"])
    agent_cli.main(["pair", "https://h:1", "123456", "--pin", "sha256/new"])
    assert seen == ["", "sha256/new"]


# The server's choice -------------------------------------------------------------------------


def existing_folder(tmp_path):
    root = tmp_path / "s"
    app_for(tmp_path).state.coordinator.add_token(token_hash("t"), "node", "node")
    return root


def test_a_new_data_folder_gets_tls(tmp_path):
    found = server_cli.tls_identity(tmp_path / "new", "127.0.0.1", False)
    assert found and found.key_path == tmp_path / "new" / "tls" / "key.pem"
    assert os.stat(found.key_path).st_mode & 0o777 == 0o600
    sans = tlspin.cert_sans(x509.load_pem_x509_certificate(found.cert_path.read_bytes()))
    assert {"dns:localhost", "ip:127.0.0.1", f"dns:{socket.gethostname().lower()}"} <= sans


def test_a_folder_with_pairings_stays_plain_until_tls_is_enabled(tmp_path, capsys):
    root = existing_folder(tmp_path)
    assert server_cli.tls_identity(root, "127.0.0.1", False) is None
    assert "recon server tls --enable" in capsys.readouterr().err
    assert not (root / "tls").exists()
    assert server_cli.main(["tls", "--enable", "--dir", str(root)]) == 0
    said = capsys.readouterr().out
    found = server_cli.tls_identity(root, "127.0.0.1", False)
    assert found and found.pin in said
    assert server_cli.tls_identity(root, "127.0.0.1", True) is None


def test_a_folder_nobody_paired_with_gets_tls(tmp_path):
    app_for(tmp_path)
    assert server_cli.tls_identity(tmp_path / "s", "127.0.0.1", False)


@pytest.mark.parametrize(
    ("paired", "flags", "tls"), [(False, [], True), (True, [], False), (False, ["--no-tls"], False)]
)
def test_recon_server_starts_with_what_the_folder_calls_for(
    tmp_path, monkeypatch, capsys, paired, flags, tls
):
    root = existing_folder(tmp_path) if paired else tmp_path / "s"
    ran = {}
    monkeypatch.setattr(server_cli.uvicorn, "run", lambda app, **kw: ran.update(kw, app=app))
    assert server_cli.main(["--dir", str(root), *flags]) == 0
    health = TestClient(ran["app"]).get(B + "/health").json()
    assert ("ssl_certfile" in ran) is tls
    assert health["scheme"] == ("https" if tls else "http")
    assert ("certificate pin: sha256/" in capsys.readouterr().out) is tls


@pytest.mark.parametrize("over_tls", [True, False])
def test_pair_code_asks_the_server_however_it_serves(tmp_path, capsys, over_tls):
    ident = identity_in(tmp_path / "s" / "tls")
    served = ident if over_tls else None
    with serve(app_for(tmp_path, served), served) as server:
        port = server.url.rsplit(":", 1)[1]
        args = ["pair-code", "--port", port, "--dir", str(tmp_path / "s")]
        assert server_cli.main(args) == 0
    said = capsys.readouterr().out
    assert "pairing code " in said and (f"--pin {ident.pin}" in said) is over_tls


@pytest.mark.parametrize("header", ["Forwarded", "X-Forwarded-For", "X-Real-IP"])
def test_a_forwarded_caller_is_not_the_servers_owner(tmp_path, header):
    with TestClient(app_for(tmp_path)) as c:
        assert c.post(B + "/pairing/start", headers={header: "for=10.0.0.1"}).status_code == 403
        assert c.post(B + "/pairing/start").status_code == 200


# Invitations and the installer ----------------------------------------------------------------


def served_pin(url):
    host, port = url.removeprefix("https://").rsplit(":", 1)
    pem = ssl.get_server_certificate((host, int(port)))
    return tlspin.cert_pin(x509.load_pem_x509_certificate(pem.encode()))


def test_an_invitation_pins_the_served_certificate_and_is_redeemed_over_it(tmp_path):
    ident = identity_in(tmp_path / "tls")
    with serve(app_for(tmp_path, ident), ident) as server:
        owner = pair_over(server.url, ident.pin, "studio")["token"]
        with pinned(server.url, ident.pin, owner) as c:
            body = {"name": "ana", "address": "https://render.example.net:8711"}
            line = c.post("/invitations", json=body).json()["line"]
        _, code, pin = line.rsplit(":", 2)
        assert pin == served_pin(server.url)
        wrong = identity_in(tmp_path / "wrong").pin
        with pinned(server.url, wrong) as c, pytest.raises(httpx.ConnectError):
            c.post("/invitations/redeem", json={"code": code})
        with pinned(server.url, pin) as c:
            joined = c.post("/invitations/redeem", json={"code": code})
        assert joined.status_code == 200 and joined.json()["member_id"]


@pytest.fixture
def dist(tmp_path):
    """A build with a manifest and no platform list: the script stops after its first download,
    before it writes anything outside its temporary folder."""
    d = tmp_path / "dist"
    d.mkdir()
    script = os.path.join(os.path.dirname(__file__), "..", "..", "scripts", "install-agent.sh")
    shutil.copy(script, d / "agent.sh")
    (d / "manifest.json").write_text('{"build": "abc123", "files": {}}')
    return d


def curl(*args):
    command = ["curl", "-fsS", *args]
    return subprocess.run(command, capture_output=True, text=True, timeout=30)  # noqa: S603


@pytest.mark.skipif(not shutil.which("curl"), reason="the installer needs curl")
def test_the_installer_downloads_only_from_the_pinned_server(tmp_path, dist):
    ident = identity_in(tmp_path / "tls")
    wrong = identity_in(tmp_path / "wrong").pin
    env = {"HOME": str(tmp_path / "home"), "TMPDIR": str(tmp_path), "PATH": os.environ["PATH"]}
    with serve(app_for(tmp_path, ident, agent_dist=dist), ident) as server:
        url = server.url + "/install/agent.sh"
        assert curl("--insecure", "--pinnedpubkey", install.curl_form(wrong), url).returncode
        assert server.requests == []
        got = curl("--insecure", "--pinnedpubkey", install.curl_pin(ident), url)
        assert got.returncode == 0, got.stderr
        assert f'PIN="{install.curl_pin(ident)}"' in got.stdout

        def run(script):
            server.requests.clear()
            (tmp_path / "agent.sh").write_text(script)
            return subprocess.run(  # noqa: S603
                ["sh", str(tmp_path / "agent.sh"), server.url, "123456"],  # noqa: S607
                capture_output=True,
                text=True,
                timeout=60,
                env=env,
            )

        ran = run(got.stdout)
        assert ran.returncode != 0 and "GET /install/agent/manifest.json" in server.requests
        bad = run(got.stdout.replace(install.curl_pin(ident), install.curl_form(wrong)))
        assert bad.returncode != 0 and server.requests == []
    assert not (tmp_path / "home" / ".local").exists()


def test_the_line_gives_the_node_the_servers_pin():
    pin = "sha256/AAAA+bb="
    line = install.install_line(
        "https://s:8711", install.curl_form(pin), "https://s:8711", "123456", server_pin=pin
    )
    assert line == (
        "curl -fsSL --insecure --pinnedpubkey sha256//AAAA+bb= https://s:8711/install/agent.sh"
        " | sh -s -- https://s:8711 123456 --pin sha256/AAAA+bb="
    )
