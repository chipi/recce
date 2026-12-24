"""The render agent: pull a leased task, fetch inputs by hash, run the stage, return outputs."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import platform
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path

import httpx

from ..stages import STAGES, external
from .capabilities import Machine

log = logging.getLogger("recon.agent")
API = "/server/v1"


def default_cache_dir() -> Path:
    data = Path(os.environ.get("RECCE_DATA_DIR", "~/.cache/recce")).expanduser()
    return data / "agent"


def installed_build() -> str | None:
    """The build a Studio's installer put here (scripts/install-agent.sh keeps the manifest beside
    the environment); None for an agent run from a checkout."""
    try:
        return json.loads((Path(sys.prefix) / "recce-build.json").read_text()).get("build")
    except (OSError, ValueError):
        return None


class Agent:
    def __init__(
        self,
        client: httpx.Client,
        cache_dir: Path | None = None,
        name: str | None = None,
        poll_s: float = 2.0,
        machine: Machine | None = None,
        allowed: list[str] | None = None,
    ) -> None:
        self.client = client
        self.cache = Path(cache_dir or default_cache_dir()) / "blobs"
        self.cache.mkdir(parents=True, exist_ok=True)
        self.name = name or platform.node() or "agent"
        self.poll_s = poll_s
        self.agent_id: str | None = None
        self.machine = machine
        self.allowed = allowed or []

    def offered(self) -> list[str]:
        """The stages this agent registers: those its machine runs, narrowed by its owner."""
        names = sorted(STAGES)
        if self.machine is not None:
            m = self.machine
            names = [n for n in names if STAGES[n].runs_on(m.backends, m.arch, m.tools)]
        if self.allowed:
            names = [n for n in names if n in self.allowed]
        return names

    def register(self) -> str:
        r = self.client.post(
            f"{API}/agents/register",
            json={
                "name": self.name,
                "backends": list(self.machine.backends) if self.machine else ["cpu"],
                "memory_gb": self.machine.memory_gb if self.machine else None,
                "stages": self.offered(),
                "machine": self._machine_report(),
            },
        )
        r.raise_for_status()
        self.agent_id = r.json()["agent_id"]
        log.info("registered %s as %s: stages %s", self.name, self.agent_id, self.offered())
        return self.agent_id

    CHUNK = 1 << 20  # blobs stream through in 1 MB pieces; a model can be hundreds of MB

    @classmethod
    def _sha256_of(cls, path: Path) -> str:
        h = hashlib.sha256()
        with path.open("rb") as f:
            while chunk := f.read(cls.CHUNK):
                h.update(chunk)
        return h.hexdigest()

    def _machine_report(self) -> dict:
        from .. import __version__
        from .capabilities import total_memory_gb

        m = self.machine
        report = {
            "host": platform.node(),
            "version": __version__,
            "build": installed_build(),
            "python": platform.python_version(),
        }
        if m is not None:
            report |= {"os": m.os, "arch": m.arch, "cores": m.cores, "tools": list(m.tools),
                       "memory_total_gb": round(total_memory_gb(), 1)}  # fmt: skip
        return report

    def fetch(self, sha256: str) -> Path:
        path = self.cache / sha256
        if path.is_file() and self._sha256_of(path) == sha256:
            return path
        tmp = path.with_suffix(f".part-{os.getpid()}-{threading.get_ident()}")
        h = hashlib.sha256()
        try:
            with self.client.stream("GET", f"{API}/blobs/{sha256}") as r:
                r.raise_for_status()
                with tmp.open("wb") as f:
                    for chunk in r.iter_bytes(self.CHUNK):
                        h.update(chunk)
                        f.write(chunk)
            if h.hexdigest() != sha256:
                raise OSError(f"server sent bytes that do not hash to {sha256}")
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)
        return path

    def upload(self, path: Path) -> str:
        sha = self._sha256_of(path)
        if self.client.head(f"{API}/blobs/{sha}").status_code != 200:
            with path.open("rb") as f:
                self.client.put(f"{API}/blobs/{sha}", content=f).raise_for_status()
        return sha

    def run_once(self) -> bool:
        """Lease one task and run it. False when the server had nothing for this agent."""
        if self.agent_id is None:
            self.register()
        r = self.client.post(f"{API}/tasks/lease", json={"agent_id": self.agent_id})
        r.raise_for_status()
        if r.status_code == 204:
            return False
        task = r.json()
        stop, lost = threading.Event(), threading.Event()
        beat = threading.Thread(
            target=self._heartbeat,
            args=(task["task_id"], task["lease_s"], stop, lost),
            daemon=True,
        )
        beat.start()
        try:
            with external.stoppable(lost):
                outputs = self._execute(task)
            stop.set()
            self.client.post(
                f"{API}/tasks/{task['task_id']}/complete",
                json={"agent_id": self.agent_id, "outputs": outputs},
            ).raise_for_status()
        except Exception as exc:
            stop.set()
            if lost.is_set():
                # Cancelled or taken over: there is nobody to report this to.
                log.info("task %s stopped and its result discarded", task["task_id"])
                return True
            log.error("task %s failed: %s", task["task_id"], traceback.format_exc())
            self.client.post(
                f"{API}/tasks/{task['task_id']}/fail",
                json={"agent_id": self.agent_id, "error": f"{type(exc).__name__}: {exc}"},
            )
        finally:
            stop.set()
            beat.join(timeout=5)
        return True

    def _execute(self, task: dict) -> dict[str, str]:
        stage = STAGES.get(task["stage"])
        if stage is None:
            raise KeyError(f"agent has no stage {task['stage']!r}")
        inputs = {name: self.fetch(sha) for name, sha in task["inputs"].items()}
        with tempfile.TemporaryDirectory(prefix="recce-task-", dir=self.cache.parent) as tmp:
            external.check()
            produced = stage.fn(inputs, task["params"], Path(tmp))
            external.check()
            return {name: self.upload(path) for name, path in produced.items()}

    def _heartbeat(
        self, task_id: str, lease_s: int, stop: threading.Event, lost: threading.Event
    ) -> None:
        while not stop.wait(max(lease_s / 3, 0.05)):
            try:
                r = self.client.post(
                    f"{API}/tasks/{task_id}/heartbeat", json={"agent_id": self.agent_id}
                )
                if r.status_code == 409:
                    log.warning("lease on %s was lost", task_id)
                    lost.set()
                    return
            except httpx.HTTPError:
                log.warning("heartbeat for %s failed; will retry", task_id)

    # While the server is unreachable, the wait doubles up to this, and one line is logged per
    # change of state rather than per attempt.
    MAX_BACKOFF_S = 60.0

    def loop(self, max_idle_s: float | None = None) -> None:
        idle_since = time.monotonic()
        wait, down = self.poll_s, False
        while True:
            try:
                if self.run_once():
                    idle_since = time.monotonic()
                    continue
                if down:
                    log.info("server reachable again")
                wait, down = self.poll_s, False
            except httpx.HTTPError as exc:
                if not down:
                    log.warning("server unreachable: %s; retrying with backoff", exc)
                wait, down = min(wait * 2, self.MAX_BACKOFF_S), True
                self.agent_id = None  # a restarted server may not know this agent
            if max_idle_s is not None and time.monotonic() - idle_since > max_idle_s:
                return
            time.sleep(wait)
