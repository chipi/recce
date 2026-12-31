"""Starts, links, watches and stops the local server and node (ADR-0043).

One thread owns both processes; the routes only ask it, through flags."""

from __future__ import annotations

import logging
import os
import platform
import random
import shutil
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import httpx

from ..agent import housekeeping
from ..agent import settings as agent_settings
from ..agent.__main__ import _still_paired
from ..agent.runner import busy_with
from ..server import logs
from ..service import nodes, servers
from ..service.stopping import NODE_STOP_S, SERVER_STOP_S, THREAD_WAIT_S
from ..supervised import interpreter
from ..tlspin import cert_file_pin, server_client
from . import _ACTIVE, link

log = logging.getLogger("recon.local")

LABEL = "This computer"
# A child that ends by itself is started again this many times within the window.
RESTARTS = 3
WINDOW_S = 300.0
# A first start makes a certificate and a database, on a disk that may be busy.
START_S = 90.0
# Longer than a child outlives a Studio that was killed (recon.local.child).
LEFT_S = 45.0
# The node's cache only spares a second download over loopback, on the person's own system disk:
# room for the inputs and results of one set of a few hundred photographs, for a week.
NODE_CACHE_GB = 5
NODE_CACHE_DAYS = 7
# What it keeps of failed tasks and camera solves only saves time, and lies on the same disk: at
# most this share of the free room for the steps and as much for the matching databases, and no
# more than a set of a few hundred photographs is thought to need. A choice, not measured.
NODE_KEPT_SHARE, NODE_KEPT_MAX_GB = 0.1, 5.0
# Left free for the person and for the server's own reserve (limits.FREE_RESERVE_BYTES) beside it.
NODE_KEEP_FREE_GB = 5
_TICK_S = 0.3
_WHO = {"server": "The server of this computer", "node": "The render node of this computer"}


class _FailedError(Exception):
    """This start cannot go on; the message is for a person."""


class _StoppingError(Exception):
    pass


def installed_node(home: Path) -> Path | None:
    """The settings of a node somebody installed on this computer."""
    found = agent_settings.config_path()
    ours = link.agent_config(home)
    return found if found.is_file() and found.resolve() != ours.resolve() else None


def node_kept_gb(free_bytes: int) -> float:
    return round(min(free_bytes * NODE_KEPT_SHARE / 1e9, NODE_KEPT_MAX_GB), 1)


def _free(port: int) -> bool:
    with socket.socket() as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def _free_port() -> int:
    for port in random.sample(link.PORTS, 200):
        if _free(port):
            return port
    raise _FailedError("No free port for the server of this computer.")


def _command(home: Path, role: str, *args: str) -> list[str]:
    """Never a secret among the arguments."""
    return [
        *interpreter(), "-u", "-m", "recon.local.child", str(link.folder(home)), role, *args,
    ]  # fmt: skip


def _environment(extra: dict[str, str]) -> dict[str, str]:
    """The Studio's, without its token and without what names another server or node."""
    env = {
        k: v
        for k, v in os.environ.items()
        if not (k.startswith("RECCE_") and "TOKEN" in k)
        and k not in ("RECCE_AGENT_CONFIG", "RECCE_SERVER_DIR")
    }
    return env | extra


def _stop(proc: subprocess.Popen | None, grace_s: float) -> None:
    if proc is None:
        return
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(grace_s)
        except subprocess.TimeoutExpired:
            log.warning("process %s did not stop in %s s: killed", proc.pid, grace_s)
            proc.kill()
            proc.wait()
    if proc.stdin:
        proc.stdin.close()


class LocalCompute:
    def __init__(
        self, home: Path, client_name: str, clock=time.monotonic, start_s: float = START_S
    ) -> None:
        self.home, self.client_name, self.clock = home, client_name, clock
        self.start_s = start_s
        self._thread: threading.Thread | None = None
        self._stopping, self._wake = threading.Event(), threading.Event()
        self._retry, self._enable, self._reprobe = (
            threading.Event(),
            threading.Event(),
            threading.Event(),
        )
        self._procs: dict[str, subprocess.Popen] = {}
        self._starting = threading.Lock()  # no child is started once a stop has begun
        self._ended: dict[str, list[float]] = {"server": [], "node": []}
        self._gave_up: dict[str, str] = {}
        self._said = ("starting", None, None)

    # what is asked from outside

    def start(self) -> None:
        if self._thread is not None:
            return
        _ACTIVE[self.home] = self
        self._thread = threading.Thread(target=self._run, name="local-compute", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """The node first, so that it hands its task back to a server that still answers."""
        with self._starting:
            self._stopping.set()
        self._wake.set()
        if self._thread is not None:
            self._thread.join(THREAD_WAIT_S)
        _stop(self._procs.pop("node", None), NODE_STOP_S)
        _stop(self._procs.pop("server", None), SERVER_STOP_S)
        if _ACTIVE.get(self.home) is self:
            del _ACTIVE[self.home]

    def status(self) -> dict:
        state, reason, detail = self._said
        server_id = link.read(self.home).get("server_id")
        return {"state": state, "reason": reason, "detail": detail, "server_id": server_id}

    def retry(self) -> None:
        self._said = ("starting", None, None)
        self._retry.set()
        self._wake.set()

    def enable(self) -> None:
        """Asked for by the person, where another server is linked or the link was removed."""
        self._enable.set()
        self.retry()

    def programs_changed(self) -> None:
        self._reprobe.set()
        self._wake.set()

    def pids(self) -> dict[str, int]:
        return {name: p.pid for name, p in list(self._procs.items()) if p.poll() is None}

    def passes(self) -> list[tuple[str, float]] | None:
        """(server job, progress) of the passes this computer is working at; None where the server
        cannot be asked, which is not the same as none."""
        entry = servers.get(self.home, link.read(self.home).get("server_id") or "")
        node = self._procs.get("node")
        if entry is None or node is None or node.poll() is not None:
            return []
        found = []
        try:
            with self._client(entry["server"], entry["pin"], entry["token"]) as client:
                for job in client.get("/server/v1/jobs").raise_for_status().json():
                    if job["state"] in ("done", "failed", "cancelled"):
                        continue
                    one = client.get(f"/server/v1/jobs/{job['job_id']}").raise_for_status()
                    found.append((job["job_id"], float(one.json().get("progress") or 0.0)))
        except (httpx.HTTPError, ValueError, KeyError, TypeError, OSError) as exc:
            log.warning("the passes of this computer cannot be asked: %s", exc)
            return None
        return found

    # the thread

    def _run(self) -> None:
        while not self._stopping.is_set():
            try:
                if self._retry.is_set():
                    self._retry.clear()
                    self._ended = {"server": [], "node": []}
                    self._gave_up.clear()
                    self._said = ("starting", None, None)
                if self._said[0] == "starting":
                    self._bring_up()
                else:
                    self._watch()
            except _StoppingError:
                return
            except _FailedError as exc:
                self._fail(str(exc))
            except Exception as exc:  # the Studio goes on without it
                log.exception("the local server or node could not be started")
                self._fail(f"This computer cannot make models: {logs.said(str(exc))}")
            self._wake.wait(_TICK_S)
            self._wake.clear()

    def _fail(self, sentence: str) -> None:
        log.error("%s", sentence)
        if "server" in self._gave_up:
            self._end("node", NODE_STOP_S)
            self._end("server", SERVER_STOP_S)
        self._said = ("failed", None, sentence)

    def _end(self, role: str, grace_s: float) -> None:
        """Forgotten only once it is gone: a stop of the Studio meanwhile waits for it too."""
        _stop(self._procs.get(role), grace_s)
        self._procs.pop(role, None)

    def _log_path(self, role: str) -> Path:
        folder = link.server_dir(self.home) if role == "server" else link.folder(self.home)
        return folder / ("server.log" if role == "server" else "node.log")

    def _last_line(self, role: str) -> str:
        try:
            tail = self._log_path(role).read_bytes()[-4000:].decode(errors="replace")
        except OSError:
            return ""
        lines = [line for line in tail.splitlines() if line.strip()]
        return logs.said(lines[-1]) if lines else ""

    def _count(self, role: str) -> None:
        """A child ended by itself; _FailedError when it has done so too often."""
        now = self.clock()
        recent = [t for t in self._ended[role] if now - t < WINDOW_S]
        if len(recent) >= RESTARTS:
            said = self._last_line(role)
            sentence = (
                f"{_WHO[role]} stopped {len(recent) + 1} times in {WINDOW_S / 60:g} minutes and"
                " is not started again" + (f": {said}" if said else ".")
            )
            self._gave_up[role] = sentence
            raise _FailedError(sentence)
        self._ended[role] = [*recent, now]
        log.warning("%s stopped by itself: started again", _WHO[role])

    def _spawn(self, role: str, args: list[str], env: dict[str, str]) -> None:
        path = self._log_path(role)
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        logs.rotate(path)
        flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT
        with os.fdopen(os.open(path, flags, 0o600), "ab") as out, self._starting:
            self._check_stopping()
            self._procs[role] = subprocess.Popen(  # noqa: S603 - this interpreter, no shell
                _command(self.home, role, *args),
                stdin=subprocess.PIPE,
                stdout=out,
                stderr=subprocess.STDOUT,
                env=_environment(env),
                # A Ctrl+C in the Studio's terminal must not stop them out of order.
                start_new_session=True,
            )

    def _left_over(self, role: str) -> None:
        """A child of a Studio that was killed may still be on its way out."""
        lock = link.folder(self.home) / f"{role}.lock"
        if not link.wait_free(lock, LEFT_S, self._stopping.is_set):
            self._check_stopping()
            raise _FailedError(f"{_WHO[role]} is still running from an earlier start.")

    def _check_stopping(self) -> None:
        if self._stopping.is_set():
            raise _StoppingError

    def _client(self, server: str, pin: str, token: str = "", timeout: float = 5) -> httpx.Client:
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        return server_client(server, pin, base_url=server, headers=headers, timeout=timeout)

    def _off(self, record: dict) -> str | None:
        """Why nothing is to be added to this Studio by itself; None when it may be."""
        if self._enable.is_set():
            return None
        if server_id := record.get("server_id"):
            return None if servers.get(self.home, server_id) else "removed"
        if record.get("wanted"):  # asked for, and stopped before it was linked
            return None
        others = [e for e in servers.entries(self.home) if not link.is_local(self.home, e)]
        return "other_server" if others else None

    def _bring_up(self) -> None:
        if sys.platform == "win32":
            self._said = ("off", "unsupported", None)
            return
        link.folder(self.home).mkdir(mode=0o700, parents=True, exist_ok=True)
        record = link.read(self.home)
        if reason := self._off(record):
            self._said = ("off", reason, None)
            return
        other = installed_node(self.home)
        if other and not record.get("server_id"):
            self._say_other(other)
            return
        if sentence := self._gave_up.get("server"):
            raise _FailedError(sentence)
        server, pin = self._ensure_server()
        if self._enable.is_set():
            link.write(self.home, link.read(self.home) | {"wanted": True})
        self._link_studio(server, pin)
        self._enable.clear()
        if other:
            self._say_other(other)
            return
        if sentence := self._gave_up.get("node"):
            raise _FailedError(sentence)
        self._ensure_node(server, pin)
        self._said = ("ready", None, None)

    def _say_other(self, config: Path) -> None:
        # A paired phone reads this: no user's name in it.
        where = str(config).replace(str(Path.home()), "~", 1)
        said = (
            "A Recce render node is installed on this computer already, so none was started:"
            f" its settings are in {where}."
        )
        self._said = ("other_node", None, said)

    def _port(self) -> int:
        record = link.read(self.home)
        port = record.get("port")
        if port and _free(port):
            return port
        chosen = _free_port()
        if port:
            record["earlier"] = [*record.get("earlier", []), link.address(port)][-8:]
        link.write(self.home, record | {"port": chosen})
        if port and record.get("server_id"):
            servers.update(self.home, record["server_id"], server=link.address(chosen))
        return chosen

    def _ensure_server(self) -> tuple[str, str]:
        """The running server's address and pin, once it answers over that pin."""
        folder = link.server_dir(self.home)
        deadline = time.monotonic() + self.start_s
        # Starts that ran out of time; counted here, as four of them outlast WINDOW_S.
        silent = 0
        while True:
            self._check_stopping()
            proc = self._procs.get("server")
            if proc is None or proc.poll() is not None:
                if proc is not None:
                    self._end("server", 0)
                    self._count("server")
                self._left_over("server")
                args = ["--dir", str(folder), "--port", str(self._port())]
                self._spawn("server", args, {})
                deadline = time.monotonic() + self.start_s
            server = link.address(link.read(self.home)["port"])
            cert = folder / "tls" / "cert.pem"
            try:
                pin = cert_file_pin(cert)
                with self._client(server, pin, timeout=2) as client:
                    if client.get("/server/v1/health").json().get("ok"):
                        return server, pin
            except (OSError, ValueError, httpx.HTTPError):
                pass  # not up yet
            if time.monotonic() >= deadline:
                self._end("server", 0)
                silent += 1
                if silent > RESTARTS:
                    self._give_up_silent(silent)
                log.warning("%s does not answer: started again", _WHO["server"])
            self._stopping.wait(0.1)

    def _give_up_silent(self, times: int) -> None:
        said = self._last_line("server")
        sentence = (
            f"{_WHO['server']} did not answer within {self.start_s:g} s of starting, {times} times,"
            " and is not started again" + (f": {said}" if said else ".")
        )
        self._gave_up["server"] = sentence
        raise _FailedError(sentence)

    def _pair(self, server: str, pin: str, role: str, name: str, replaces: str) -> str:
        """A token, through the pairing routes every Studio and node uses."""
        code = nodes.pair_code(server, pin, folder=link.server_dir(self.home), role=role)["code"]
        body = {"code": code, "client_name": name[:128]}
        if replaces:
            body["replaces"] = replaces
        with self._client(server, pin) as client:
            r = client.post("/server/v1/pair", json=body)
            if r.status_code == 409 and replaces:  # a login that code cannot replace
                body.pop("replaces")
                r = client.post("/server/v1/pair", json=body)
        if r.status_code != 200:
            raise _FailedError(f"The server of this computer refused to link: HTTP {r.status_code}")
        return r.json()["token"]

    def _link_studio(self, server: str, pin: str) -> None:
        record = link.read(self.home)
        entry = servers.get(self.home, record.get("server_id") or "") or servers.at_place(
            self.home, server
        )
        if entry and entry["server"] == server and entry["pin"] == pin:
            with self._client(server, pin, entry["token"]) as client:
                if client.get("/server/v1/nodes").status_code == 200:
                    link.write(self.home, record | {"server_id": entry["id"]})
                    return
        token = self._pair(server, pin, "studio", self.client_name, entry["token"] if entry else "")
        entry = servers.add(self.home, server, token, pin, label="" if entry else LABEL)
        link.write(self.home, record | {"server_id": entry["id"]})
        log.info("the Studio is linked to the server of this computer")

    def _ensure_node(self, server: str, pin: str) -> None:
        proc = self._procs.get("node")
        if proc is not None and proc.poll() is None:
            return
        if proc is not None:
            self._end("node", 0)
            self._count("node")
        self._left_over("node")
        path = link.agent_config(self.home)
        s = agent_settings.load(path)
        if not path.is_file():
            s.cache_max_gb, s.cache_max_days = NODE_CACHE_GB, NODE_CACHE_DAYS
            held = housekeeping.size_of(link.node_dir(self.home) / housekeeping.RESUME_DIR)
            kept = node_kept_gb(shutil.disk_usage(link.folder(self.home)).free + held)
            s.resume_max_gb = s.matching_max_gb = kept
            s.keep_free_gb = NODE_KEEP_FREE_GB
        paired = s.server == server and s.pin == pin and s.token
        if not (paired and _still_paired(server, pin, s.token)):
            name = f"{LABEL} ({platform.node()})"
            s.token = self._pair(server, pin, "node", name, s.token)
        s.server, s.pin, s.name = server, pin, s.name or LABEL
        s.cache = str(link.node_dir(self.home))
        # Settled here, not by the node as it starts: a node stopped before it wrote its id would
        # take another at its next start, and its settings would change between two starts.
        agent_settings.node_id(s)
        agent_settings.save(s, path)
        self._spawn_node()

    def _spawn_node(self) -> None:
        link.agent_config(self.home).with_name("agent.drain").unlink(missing_ok=True)
        env = {
            "RECCE_AGENT_CONFIG": str(link.agent_config(self.home)),
            "RECCE_TOOLS_DIR": str(self.home / "tools"),
        }
        self._spawn("node", [], env)

    def _watch(self) -> None:
        logs.rotate(self._log_path("node"))
        for role in ("server", "node"):
            proc = self._procs.get(role)
            if proc is None or proc.poll() is None:
                continue
            if role == "server":
                self._said = ("starting", None, None)
                return
            self._end(role, 0)
            try:
                self._count(role)
            except _FailedError as exc:
                self._fail(str(exc))
            else:
                self._said = ("starting", None, None)
            return
        if self._reprobe.is_set():
            self._restart_idle_node()

    def _restart_idle_node(self) -> None:
        """A node looks at its programs when it starts. Drained first, as an update does it, so
        that no task is taken between the look and the stop."""
        node = self._procs.get("node")
        if node is None or node.poll() is not None:
            self._reprobe.clear()  # the next one looks anyway
            return
        link.agent_config(self.home).with_name("agent.drain").touch()
        if busy_with(link.node_dir(self.home), 0):
            return
        self._reprobe.clear()
        self._end("node", NODE_STOP_S)
        self._spawn_node()
