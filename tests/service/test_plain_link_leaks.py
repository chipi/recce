"""What a Studio must not put on the wire: a token in the clear to a server that has turned to
TLS, and what was sent in the answer to a request it could not read."""

import contextlib
import json
import socket
import ssl
import threading

import pytest
from fastapi.testclient import TestClient
from svc_helpers import AUTH, make_app

from recon import tlspin
from recon.server import ServerConfig, create_app
from recon.service import servers

API = "/api/v1"
TOKEN = "not-a-real-token"  # noqa: S105
ANSWERS = {
    "health": {"ok": True, "name": "s", "protocol": 2, "version": "0"},
    "nodes": {"nodes": [], "queue": [], "offered_stages": []},
}


class Turning:
    """One port that speaks plain HTTP until `turned`, then TLS only. Every plain byte that
    reaches it is kept."""

    def __init__(self, identity) -> None:
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.context.load_cert_chain(identity.cert_path, identity.key_path)
        self.turned = False
        self.plain: list[bytes] = []  # received since the turn, outside TLS
        self.connections = 0
        self.sock = socket.create_server(("127.0.0.1", 0))
        self.url = f"http://127.0.0.1:{self.sock.getsockname()[1]}"
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self) -> None:
        with contextlib.suppress(OSError):
            while True:
                conn, _ = self.sock.accept()
                self.connections += 1
                threading.Thread(target=self._serve, args=(conn,), daemon=True).start()

    def _serve(self, conn) -> None:
        with contextlib.suppress(OSError), conn:
            conn.settimeout(5)
            first = conn.recv(1, socket.MSG_PEEK)
            if not first:
                return
            if self.turned and first == b"\x16":
                with self.context.wrap_socket(conn, server_side=True) as tls:
                    tls.recv(65536)
                return
            data = conn.recv(65536)
            while data and b"\r\n\r\n" not in data:
                data += conn.recv(65536)
            if self.turned:
                self.plain.append(data)
                return
            path = data.split(b" ")[1].decode().split("/server/v1/")[-1]
            body = json.dumps(ANSWERS.get(path, {"detail": "no"})).encode()
            status = b"200 OK" if path in ANSWERS else b"404 Not Found"
            conn.sendall(
                b"HTTP/1.1 " + status + b"\r\ncontent-type: application/json\r\nconnection: close"
                b"\r\ncontent-length: " + str(len(body)).encode() + b"\r\n\r\n" + body
            )

    def leaked(self) -> bool:
        said = b"".join(self.plain).lower()
        return b"authorization" in said or TOKEN.encode() in said


@pytest.fixture
def turning(tmp_path):
    server = Turning(tlspin.load_or_create(tmp_path / "tls", ["127.0.0.1"]))
    yield server
    server.sock.close()
    tlspin.forget_turned(server.url)


def ask(url: str) -> int:
    """One call as the Studio makes them: a client of its own."""
    headers = {"Authorization": f"Bearer {TOKEN}"}
    with tlspin.server_client(url, headers=headers, timeout=5) as client:
        return client.get(f"{url}/server/v1/nodes").status_code


def test_a_server_that_turns_to_tls_gets_no_token_in_the_clear(turning):
    assert ask(turning.url) == 200
    turning.turned = True
    with pytest.raises(tlspin.ServerIsTlsError, match="serves TLS now"):
        ask(turning.url)
    seen = turning.connections
    for _ in range(3):
        with pytest.raises(tlspin.ServerIsTlsError):
            ask(turning.url)
    assert turning.connections == seen, "once known, nothing is opened to it"
    assert not turning.leaked()


def test_a_client_kept_open_asks_again_before_each_token(turning):
    headers = {"Authorization": f"Bearer {TOKEN}"}
    with tlspin.server_client(turning.url, headers=headers, timeout=5) as client:
        assert client.get(f"{turning.url}/server/v1/nodes").status_code == 200
        turning.turned = True
        with pytest.raises(tlspin.ServerIsTlsError):
            client.post(f"{turning.url}/server/v1/jobs", json={})
    assert not turning.leaked()


def test_the_first_contact_carries_no_token(turning):
    turning.turned = True
    with pytest.raises(tlspin.ServerIsTlsError):
        ask(turning.url)
    assert turning.plain and not turning.leaked()


def test_the_nodes_pages_polling_stops_until_the_link_is_replaced(tmp_path, turning):
    with TestClient(make_app(tmp_path), headers=AUTH) as c:
        link = {"server": turning.url, "token": TOKEN}
        assert c.post(f"{API}/servers", json=link).json()["reachable"] is True
        assert c.get(f"{API}/nodes").json()["servers"][0]["reachable"] is True
        turning.turned = True
        for path in ("nodes", "nodes", "servers", "server", "nodes"):
            got = c.get(f"{API}/{path}")
            assert got.status_code == 200
            assert "serves TLS now" in got.text, path
        assert not turning.leaked()
        # Linked again, the address is asked afresh.
        turning.turned = False
        assert c.post(f"{API}/servers", json=link).json()["reachable"] is True
    assert servers.entries(tmp_path / "home")[0]["token"] == TOKEN


@pytest.mark.parametrize(
    "body",
    [
        {"server": "http://h:1", "token": [TOKEN]},
        {"token": TOKEN},
        {"server": "http://h:1", "token": {"value": TOKEN}},
    ],
)
def test_the_studio_does_not_echo_a_request_it_cannot_read(client, body):
    got = client.post(f"{API}/servers", json=body)
    assert got.status_code == 422 and TOKEN not in got.text
    assert set(got.json()["detail"][0]) == {"type", "loc", "msg"}


def test_no_studio_route_echoes_a_field_it_refuses(client, project):
    for path, body in (
        ("full-pass", {"server_token": TOKEN}),
        ("shares", {"server_token": TOKEN}),
        ("shares", {"password": [TOKEN]}),
    ):
        got = client.post(f"{API}/projects/{project}/{path}", json=body)
        assert got.status_code == 422 and TOKEN not in got.text, (path, got.text)


def test_the_recce_server_does_not_echo_a_request_it_cannot_read(tmp_path):
    server = TestClient(create_app(ServerConfig(root=tmp_path / "server")))
    for path, body in (
        ("pair", {"code": [TOKEN]}),
        ("pair", {"client_name": TOKEN}),
        ("invitations/redeem", {"code": {"c": TOKEN}}),
    ):
        got = server.post(f"/server/v1/{path}", json=body)
        assert got.status_code == 422 and TOKEN not in got.text, (path, got.text)
    broken = server.post(
        "/server/v1/pair",
        content=f'{{"code": "{TOKEN}"',
        headers={"content-type": "application/json"},
    )
    assert broken.status_code == 422 and TOKEN not in broken.text
