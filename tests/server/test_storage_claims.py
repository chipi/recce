"""A member's stored limit holds for uploads that arrive side by side."""

import socket
import threading
import time

import httpx
import pytest
import scene
import uvicorn
from test_members import _join, _pair

from recon.server import ServerConfig, create_app
from recon.service.tls import load_or_create

B = "/server/v1"
CAP = 200_000


class Served:
    """The server on a free port, so that two uploads are two connections being read at once."""

    def __init__(self, root) -> None:
        tls = load_or_create(root / "tls", ["render.example.net"])
        cfg = ServerConfig(
            root=root / "s", bundles_dir=root / "b", tls_cert=tls.cert_path, tls_key=tls.key_path
        )
        self.app = create_app(cfg)
        self.coord = self.app.state.coordinator
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        config = uvicorn.Config(self.app, host="127.0.0.1", port=port, log_level="warning")
        self.server = uvicorn.Server(config)
        self.thread = threading.Thread(target=self.server.run, daemon=True)
        self.thread.start()
        deadline = time.monotonic() + 30
        while not self.server.started:
            assert time.monotonic() < deadline
            time.sleep(0.01)
        self.url = f"http://127.0.0.1:{port}"

    def close(self) -> None:
        self.server.should_exit = True
        self.thread.join(timeout=30)


@pytest.fixture
def live(tmp_path):
    server = Served(tmp_path)
    yield server
    server.close()


@pytest.fixture
def member(live):
    owner = _pair(live.app, "studio")
    alice = _join(live.app, owner, "alice")
    r = owner.patch(f"{B}/members/{alice.id}", json={"max_stored_gb": CAP / 1024**3})
    assert r.status_code == 200, r.text
    return alice


def side_by_side(live, member, bodies, announced=True) -> tuple[list[int], int]:
    """Each body uploaded at once: every one is nearly sent before any is finished. The codes,
    and the most the unfinished ones held on the server's disk."""
    started = threading.Semaphore(0)
    release = threading.Event()
    codes: list[int] = [0] * len(bodies)

    def upload(n: int, data: bytes) -> None:
        def pieces():
            yield data[:-10_000]
            started.release()
            release.wait(10)
            yield data[-10_000:]

        headers = {"Authorization": member.headers["Authorization"]}
        if announced:
            headers["Content-Length"] = str(len(data))
        with httpx.Client(base_url=live.url, headers=headers, timeout=30) as client:
            codes[n] = client.put(f"{B}/blobs/{scene.sha(data)}", content=pieces()).status_code

    threads = [threading.Thread(target=upload, args=(n, d)) for n, d in enumerate(bodies)]
    for thread in threads:
        thread.start()
        assert started.acquire(timeout=10)
        time.sleep(0.2)  # the server has what was sent
    root = live.app.state.store.root
    held = sum(part.stat().st_size for part in root.glob("??/.part-*"))
    release.set()
    for thread in threads:
        thread.join(30)
    return codes, held


def stored(live, member) -> int:
    return live.coord.stored_bytes(member.id)


@pytest.mark.parametrize("announced", [True, False])
def test_uploads_side_by_side_do_not_go_past_the_limit_together(live, member, announced):
    codes, held = side_by_side(live, member, [b"a" * 150_000, b"b" * 150_000], announced)
    assert held <= CAP
    assert sorted(codes) == [201, 507]
    assert stored(live, member) == 150_000
    assert not live.app.state.store.has(scene.sha((b"a" if codes[0] == 507 else b"b") * 150_000))


@pytest.mark.parametrize("announced", [True, False])
def test_uploads_side_by_side_that_fit_are_all_taken(live, member, announced):
    assert side_by_side(live, member, [b"a" * 90_000, b"b" * 90_000], announced)[0] == [201, 201]
    assert stored(live, member) == 180_000


def test_the_same_bytes_sent_twice_at_once_are_counted_once(live, member):
    assert side_by_side(live, member, [b"a" * 150_000, b"a" * 150_000])[0] == [201, 201]
    assert stored(live, member) == 150_000


def test_an_upload_that_breaks_frees_what_it_reserved(live, member):
    data = b"a" * 150_000
    host, port = live.url.removeprefix("http://").split(":")
    head = (
        f"PUT {B}/blobs/{scene.sha(data)} HTTP/1.1\r\nHost: {host}\r\n"
        f"Authorization: {member.headers['Authorization']}\r\nContent-Length: 150000\r\n\r\n"
    )
    with socket.create_connection((host, int(port))) as raw:
        raw.sendall(head.encode() + data[:70_000])
        time.sleep(0.5)
        assert side_by_side(live, member, [b"b" * 150_000])[0] == [507]
    deadline = time.monotonic() + 10
    while (got := side_by_side(live, member, [b"b" * 150_000])[0]) != [201]:
        assert time.monotonic() < deadline, got
        time.sleep(0.1)


def test_an_upload_that_does_not_hash_frees_what_it_reserved(live, member):
    headers = {"Authorization": member.headers["Authorization"]}
    with httpx.Client(base_url=live.url, headers=headers, timeout=30) as client:
        r = client.put(f"{B}/blobs/{scene.sha(b'other')}", content=b"a" * 150_000)
        assert r.status_code == 400, r.text
        data = b"b" * 150_000
        assert client.put(f"{B}/blobs/{scene.sha(data)}", content=data).status_code == 201
