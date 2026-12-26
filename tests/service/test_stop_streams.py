"""A stop with a page open is a clean one: its event stream ends, nothing is cancelled."""

import os
import signal
import socket
import subprocess
import sys
import time

import httpx

API = "/api/v1"
TOKEN = "launch-token-for-tests"  # noqa: S105


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_a_stop_ends_the_open_event_stream_and_cancels_nothing(tmp_path):
    port = free_port()
    (tmp_path / "user").mkdir()
    said = tmp_path / "studio.log"
    with said.open("wb") as log:
        service = subprocess.Popen(  # noqa: S603
            [sys.executable, "-m", "recon.service", "--port", str(port), "--no-open",
             "--home", str(tmp_path / "home"), "--projects-dir", str(tmp_path / "projects"),
             "--token", TOKEN],
            stdout=log, stderr=log, env=os.environ | {"HOME": str(tmp_path / "user")},
        )  # fmt: skip
        try:
            url = f"http://127.0.0.1:{port}{API}"
            deadline = time.monotonic() + 30
            while True:
                try:
                    httpx.get(f"{url}/health", timeout=1).raise_for_status()
                    break
                except httpx.HTTPError:
                    assert time.monotonic() < deadline, said.read_text()
                    time.sleep(0.05)
            headers = {"Authorization": f"Bearer {TOKEN}"}
            with httpx.stream("GET", f"{url}/events", headers=headers, timeout=20) as stream:
                lines = stream.iter_lines()
                assert next(lines) == ": connected"
                started = time.monotonic()
                service.send_signal(signal.SIGTERM)
                list(lines)  # the service ends the stream
                assert time.monotonic() - started < 2.5
            service.wait(15)
        finally:
            if service.poll() is None:
                service.kill()
                service.wait(5)
    log_text = said.read_text()
    assert "CancelledError" not in log_text and "graceful shutdown exceeded" not in log_text
