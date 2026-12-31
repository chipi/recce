"""What the tests of the local server and node share: an isolated environment, the processes of a
Studio, and a pass sent to the local server."""

from __future__ import annotations

import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx

from recon.local import link
from recon.service import servers
from recon.tlspin import server_client

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "fixtures" / "server"))

import scene

STANDIN = Path(__file__).parent / "standin"
SRC = Path(__file__).resolve().parents[2] / "src"
TOKEN = "studio-token-of-this-test"  # noqa: S105


def isolate(monkeypatch, tmp_path: Path) -> None:
    """Every process the test starts has its own user folders and reaches no Docker."""
    monkeypatch.setenv("HOME", str(tmp_path / "user"))
    for name in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME", "XDG_STATE_HOME"):
        monkeypatch.setenv(name, str(tmp_path / "xdg" / name))
    monkeypatch.delenv("RECCE_AGENT_CONFIG", raising=False)
    monkeypatch.delenv("RECCE_SERVER_DIR", raising=False)
    monkeypatch.setenv("DOCKER_HOST", f"unix://{tmp_path}/no-docker")
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join([str(STANDIN), str(SRC)]))
    monkeypatch.setenv("RECCE_TEST_STANDIN", str(tmp_path))


def until(what, seconds: float = 90, message: str = "it did not happen"):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if found := what():
            return found
        time.sleep(0.1)
    raise AssertionError(f"{message} within {seconds:g} s")


def processes() -> dict[int, tuple[int, str]]:
    """pid -> (parent, command line); a zombie is not a process that is left."""
    columns = "pid=,ppid=,stat=,command="
    out = subprocess.run(  # noqa: S603
        ["ps", "-ww", "-o", columns, "-A"],  # noqa: S607
        capture_output=True,
        text=True,
    ).stdout
    found = {}
    for line in out.splitlines():
        pid, ppid, stat, *command = line.split(None, 3)
        if not stat.startswith("Z"):
            found[int(pid)] = (int(ppid), " ".join(command))
    return found


def descendants(root: int) -> dict[int, str]:
    running = processes()
    found, todo = {}, [root]
    while todo:
        parent = todo.pop()
        for pid, (ppid, command) in running.items():
            if ppid == parent and pid not in found:
                found[pid] = command
                todo.append(pid)
    return found


def alive(pids) -> list[int]:
    running = processes()
    return [p for p in pids if p in running]


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Studio:
    """`recon studio --local-compute` as its own process, as the desktop app starts it."""

    def __init__(self, tmp_path: Path, home: Path) -> None:
        self.tmp, self.home, self.port = tmp_path, home, free_port()
        self.proc: subprocess.Popen | None = None

    def start(self) -> None:
        with (self.tmp / "studio.log").open("ab") as out:
            self.proc = subprocess.Popen(  # noqa: S603
                self.arguments(), stdout=out, stderr=subprocess.STDOUT
            )

    def arguments(self) -> list[str]:
        return [
            sys.executable, "-m", "recon.service", "--home", str(self.home), "--port",
            str(self.port), "--token", TOKEN, "--no-open", "--local-compute",
        ]  # fmt: skip

    def get(self, path: str) -> dict:
        r = httpx.get(
            f"http://127.0.0.1:{self.port}/api/v1{path}",
            headers={"Authorization": f"Bearer {TOKEN}"},
            timeout=10,
        )
        r.raise_for_status()
        return r.json()

    def state(self) -> dict | None:
        try:
            return self.get("/nodes")["this_computer"]
        except httpx.HTTPError:
            return None

    def ready(self) -> None:
        until(lambda: (self.state() or {}).get("state") == "ready", message="not ready")

    def end(self, how: int) -> float:
        """Signal the Studio; the seconds until it and all it started were gone."""
        pids = [self.proc.pid, *descendants(self.proc.pid)]
        began = time.monotonic()
        self.proc.send_signal(how)
        self.proc.wait(60)
        until(lambda: not alive(pids), 60, f"processes left: {alive(pids)}")
        return time.monotonic() - began

    def close(self) -> None:
        if self.proc and self.proc.poll() is None:
            self.end(signal.SIGTERM)


def client(home: Path) -> httpx.Client:
    """The local server, asked with the Studio's own link."""
    entry = servers.get(home, link.read(home)["server_id"])
    return server_client(
        entry["server"],
        entry["pin"],
        base_url=entry["server"],
        headers={"Authorization": f"Bearer {entry['token']}"},
        timeout=10,
    )


def send_pass(home: Path) -> str:
    with client(home) as http:
        r = http.post("/server/v1/jobs", json=scene.upload_scene(http))
        r.raise_for_status()
        return r.json()["job_id"]


def job(home: Path, job_id: str) -> dict:
    with client(home) as http:
        return http.get(f"/server/v1/jobs/{job_id}").raise_for_status().json()


def runs(tmp_path: Path) -> list[str]:
    log = tmp_path / "runs.log"
    return log.read_text().splitlines() if log.is_file() else []
