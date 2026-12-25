"""The render agent: pull a leased task, fetch inputs by hash, run the stage, return outputs."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import platform
import shutil
import sys
import tempfile
import threading
import time
import traceback
from collections.abc import Callable
from pathlib import Path

import httpx

from .. import SERVER_PROTOCOL, __version__
from ..safe import UnsafeNameError, is_sha256, resolve_within, safe_name
from ..stages import RESTARTED, STAGES, Stage, external
from ..stages import child as stage_child
from ..tlspin import ServerIsTlsError
from .capabilities import Machine

log = logging.getLogger("recon.agent")
API = "/server/v1"
# A dropped connection is retried, not fatal (the delays of the Studio's client,
# recon.service.fullpass): about two minutes in all.
RETRY_DELAYS = (1, 2, 4, 8, 15, 30, 30, 30)
TASK_PREFIX = "recce-task-"
# A task folder of a build that did not put its process id in the name may belong to an agent
# that is running now: a task's folder was removed under a running splat this way (2026-12-24).
UNOWNED_KEPT_S = 7 * 86400
# Of the node's memory, what agent and stage may hold together on Linux: under the service's
# MemoryHigh (0.9), where the kernel starts to throttle and the stage would stall, not end.
LINUX_MEMORY_SHARE = 0.85
# In a task's folder, the task it is for: still there at the next start, the agent died in it.
TASK_ID_FILE = "recce-task-id"
# Beside the blob cache: `kept/<sha>` marks a blob a task of the node's own owner used, which
# stays; `drop/<pid>-<task>` lists what another member's task fetched, to delete when it ends.
KEPT_DIR = "kept"
DROP_DIR = "drop"


class ServerMismatchError(Exception):
    """The server speaks another protocol than this agent."""


class TransferError(Exception):
    """A blob did not get here or back: the network or this node, not the stage."""


class TaskRefusedError(ValueError):
    """The task, or what its stage reports, is not something this node acts on."""


class NotThisNodeError(Exception):
    """The task needs more than this node is allowed: another node's, not a failure of the task."""


def _checked_inputs(inputs: dict, folder: Path) -> dict[str, str]:
    """The task's inputs, each name a path that stays in `folder` and each value a hash."""
    for name, sha in inputs.items():
        try:
            for part in name.split("/"):
                safe_name(part, what="a part of an input name")
            resolve_within(folder, name)
        except UnsafeNameError as exc:
            raise TaskRefusedError(f"the input name {name[:200]!r} is refused: {exc}") from exc
        if not is_sha256(sha):
            raise TaskRefusedError(f"the input {name!r} is not a sha256: {str(sha)[:80]!r}")
    return inputs


def _within(folder: Path, name: str, path: Path) -> Path:
    try:
        found = resolve_within(folder, Path(path).relative_to(folder))
    except ValueError as exc:
        raise TaskRefusedError(f"the output {name} is outside the task folder") from exc
    if not found.is_file():
        raise TaskRefusedError(f"the output {name} is not a file")
    return found


def _alive(pid: int) -> bool:
    if sys.platform == "win32":  # signal 0 there is not a question; open files protect themselves
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    return True


def mismatch(protocol: object) -> str | None:
    """Why a server of this protocol cannot be worked with; None when it can."""
    if protocol == SERVER_PROTOCOL:
        return None
    if isinstance(protocol, int) and protocol > SERVER_PROTOCOL:
        return (
            f"the server is newer than this agent (protocol {protocol}, this agent speaks"
            f" {SERVER_PROTOCOL}): update the agent with the install line from the Studio"
        )
    return (
        f"the server is older than this agent (it does not speak protocol {SERVER_PROTOCOL}):"
        " update the server first"
    )


def _retried(call: Callable[[], httpx.Response], what: str) -> httpx.Response:
    """`call` again after a network error: only for calls that may safely reach the server
    twice."""
    for delay in RETRY_DELAYS:
        try:
            return call()
        except httpx.TransportError as exc:
            log.warning("%s: %s; again in %s s", what, exc, delay)
            time.sleep(delay)
    return call()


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
        cache_max_gb: float = 20,
        in_process: bool = False,
    ) -> None:
        """`in_process` runs stages without their child process and its limits: for tests and
        debugging."""
        self.in_process = in_process
        self.client = client
        self.cache = Path(cache_dir or default_cache_dir()) / "blobs"
        self.cache.mkdir(parents=True, exist_ok=True)
        self.cache_max_bytes = int(cache_max_gb * 1e9)
        self.name = name or platform.node() or "agent"
        self.poll_s = poll_s
        self.agent_id: str | None = None
        self.machine = machine
        self.allowed = allowed or []
        self._abandoned: dict[Path, str] = {}
        self.kept = self.cache.parent / KEPT_DIR
        self.drops = self.cache.parent / DROP_DIR
        self._dropping: Path | None = None
        self._peak = 0

    def _keep_for_report(self, folder: Path) -> bool:
        """Whether the folder says which task it was for; only that much of it is then kept,
        until the server has been told."""
        # A container outlives the agent that was killed with it; its name is in the folder.
        external.remove_noted(folder / stage_child.CONTAINERS)
        marker = folder / TASK_ID_FILE
        try:
            task_id = safe_name(marker.read_text(), what="a task id")
        except (OSError, ValueError):
            return False
        for child in folder.iterdir():
            if child.is_dir() and not child.is_symlink():
                shutil.rmtree(child, ignore_errors=True)
            elif child != marker:
                child.unlink(missing_ok=True)
        self._abandoned[folder] = task_id
        return True

    def _report_abandoned(self) -> None:
        """Give back the tasks an earlier run of this node died in."""
        if self.agent_id is None:
            self.register()
        for folder, task_id in list(self._abandoned.items()):
            body = {"agent_id": self.agent_id, "error": RESTARTED, "retryable": True}
            r = self.client.post(f"{API}/tasks/{task_id}/fail", json=body)
            if r.status_code >= 500:
                r.raise_for_status()
            # Refused: the task is no longer this node's to give back.
            log.warning("task %s was running when this node stopped: %s", task_id, r.status_code)
            shutil.rmtree(folder, ignore_errors=True)
            del self._abandoned[folder]

    def _listed(self, drop: Path) -> set[str]:
        try:
            return {line for line in drop.read_text().split() if is_sha256(line)}
        except OSError:
            return set()

    def _wanted_elsewhere(self, but: Path | None) -> set[str]:
        """What the running tasks of agents sharing this cache listed."""
        found: set[str] = set()
        for drop in self.drops.glob("*"):
            owner = drop.name.partition("-")[0]
            if drop != but and owner.isdigit() and _alive(int(owner)):
                found |= self._listed(drop)
        return found

    def _note_inputs(self, task_id: str, shas: set[str], keep: bool) -> None:
        """Written before anything is fetched, so that a crash leaves no file unaccounted for."""
        self.kept.mkdir(exist_ok=True)
        if keep:
            for sha in shas:
                (self.kept / sha).touch()
            return
        self.drops.mkdir(exist_ok=True)
        self._dropping = self.drops / f"{os.getpid()}-{safe_name(task_id, what='a task id')}"
        self._dropping.write_text("\n".join(sorted(shas)))

    def _drop(self, drop: Path) -> None:
        """Delete what a member's task fetched, but for what the owner's tasks share with it."""
        for sha in self._listed(drop) - self._wanted_elsewhere(drop):
            if not (self.kept / sha).exists():
                (self.cache / sha).unlink(missing_ok=True)
        drop.unlink(missing_ok=True)

    def _remove_members_files(self) -> None:
        """At start: what a member's task left when the agent died in it, and, once, everything a
        build from before this one downloaded, which may be a member's."""
        if not self.kept.is_dir():
            live = self._wanted_elsewhere(None)
            for path in self.cache.iterdir():
                if is_sha256(path.name) and path.is_file() and path.name not in live:
                    path.unlink(missing_ok=True)
            self.kept.mkdir()
        for drop in list(self.drops.glob("*")):
            owner = drop.name.partition("-")[0]
            # This process has no task yet: a file under its id is an earlier run's.
            if not (owner.isdigit() and int(owner) != os.getpid() and _alive(int(owner))):
                self._drop(drop)

    def _remove_leftovers(self) -> None:
        """What an agent killed in a task left behind: its task folder, half downloads and the
        inputs of a member's task."""
        self._remove_members_files()
        for folder in self.cache.parent.glob(f"{TASK_PREFIX}*"):
            if folder.is_symlink() or not folder.is_dir():
                continue
            owner, named, _ = folder.name.removeprefix(TASK_PREFIX).partition("-")
            if named and owner.isdigit():
                # Another agent sharing the folder may be in this one.
                if _alive(int(owner)):
                    continue
            elif time.time() - folder.stat().st_mtime < UNOWNED_KEPT_S:
                continue
            if not self._keep_for_report(folder):
                shutil.rmtree(folder, ignore_errors=True)
        for part in self.cache.glob("*.part-*"):
            owner = part.suffix.removeprefix(".part-").split("-")[0]
            if not (owner.isdigit() and int(owner) != os.getpid() and _alive(int(owner))):
                part.unlink(missing_ok=True)

    def _evict(self, held: set[str]) -> None:
        """Drop the least recently used blobs until the cache is within its cap; never `held`."""
        found = []
        for path in self.cache.iterdir():
            if is_sha256(path.name) and path.is_file():
                stat = path.stat()
                found.append((stat.st_mtime, stat.st_size, path))
        total = sum(size for _, size, _ in found)
        for _, size, path in sorted(found):
            if total <= self.cache_max_bytes:
                return
            if path.name not in held:
                path.unlink(missing_ok=True)
                (self.kept / path.name).unlink(missing_ok=True)
                total -= size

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
        health = self.client.get(f"{API}/health")
        health.raise_for_status()
        if why := mismatch(health.json().get("protocol")):
            raise ServerMismatchError(why)
        offered = self.offered()
        r = self.client.post(
            f"{API}/agents/register",
            json={
                "name": self.name,
                "backends": list(self.machine.backends) if self.machine else ["cpu"],
                "memory_gb": self.machine.memory_gb if self.machine else None,
                "stages": offered,
                "versions": {name: STAGES[name].version for name in offered},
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
        from .capabilities import total_memory_gb

        m = self.machine
        report = {
            "host": platform.node(),
            "version": __version__,
            "build": installed_build(),
            "python": platform.python_version(),
            # This build deletes what a member's task brought here (`keep` in the lease).
            "drops_members_files": True,
        }
        if m is not None:
            report |= {"os": m.os, "arch": m.arch, "cores": m.cores, "tools": list(m.tools),
                       "memory_total_gb": round(total_memory_gb(), 1)}  # fmt: skip
        return report

    def fetch(self, sha256: str) -> Path:
        # The hash is the file's name here, and it came from the server.
        if not is_sha256(sha256):
            raise TaskRefusedError(f"not a sha256: {str(sha256)[:80]!r}")
        path = self.cache / sha256
        if path.is_file() and self._sha256_of(path) == sha256:
            os.utime(path)  # used now: the last to be dropped
            return path
        _retried(lambda: self._download(sha256, path), f"GET blob {sha256[:12]}")
        return path

    def _download(self, sha256: str, path: Path) -> httpx.Response:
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
        return r

    def upload(self, path: Path) -> str:
        sha = self._sha256_of(path)
        url = f"{API}/blobs/{sha}"

        def put() -> httpx.Response:
            with path.open("rb") as f:  # from the start, on every try
                return self.client.put(url, content=f)

        if _retried(lambda: self.client.head(url), f"HEAD blob {sha[:12]}").status_code != 200:
            _retried(put, f"PUT blob {sha[:12]}").raise_for_status()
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
        done = f"{API}/tasks/{task['task_id']}/complete"
        self._peak = 0
        try:
            self._check_version(task)
            self._check_memory(task)
            with external.stoppable(lost):
                outputs = self._execute(task, lost)
            # The heartbeat goes on until the result is in, however long that takes.
            body = {"agent_id": self.agent_id, "outputs": outputs} | self._measured()
            _retried(lambda: self.client.post(done, json=body), "complete").raise_for_status()
        except Exception as exc:
            stop.set()
            if lost.is_set():
                # Cancelled or taken over: there is nobody to report this to.
                log.info("task %s stopped and its result discarded", task["task_id"])
                return True
            log.error("task %s failed: %s", task["task_id"], traceback.format_exc())
            self._report_failure(task["task_id"], exc)
        finally:
            stop.set()
            beat.join(timeout=5)
            # After the result is in, or given up on.
            if self._dropping is not None:
                self._drop(self._dropping)
                self._dropping = None
        return True

    def _measured(self) -> dict[str, int]:
        return {"peak_rss_bytes": self._peak} if self._peak else {}

    def _note_memory(self, used: int) -> None:
        self._peak = max(self._peak, used)

    def _check_version(self, task: dict) -> None:
        stage = STAGES.get(task["stage"])
        if stage is not None and task.get("version") != stage.version:
            raise TransferError(
                f"this agent has {task['stage']} at version {stage.version}, the server asks for"
                f" {task.get('version')}"
            )

    def _check_memory(self, task: dict) -> None:
        """Started anyway, it would be killed by the service's limit and take the agent with it."""
        have = self.machine.memory_gb if self.machine else 0  # 0: not known
        need = task.get("need_gb", 0)  # an older server sends none
        if have and need > have:
            raise NotThisNodeError(f"it needs {need:g} GB and the node has {have:g}")

    def _report_failure(self, task_id: str, exc: Exception) -> None:
        refused = isinstance(exc, NotThisNodeError)
        elsewhere = refused or isinstance(exc, stage_child.StageMemoryError)
        # A StageError already reads "<Type>: <message>" of what the stage raised.
        as_said = refused or isinstance(exc, stage_child.StageError)
        body = {
            "agent_id": self.agent_id,
            "error": str(exc) if as_said else f"{type(exc).__name__}: {exc}",
            # The stage's own exception is a real failure; the network and the node are not.
            "retryable": elsewhere or isinstance(exc, TransferError | httpx.HTTPError),
            "not_this_node": elsewhere,
        } | self._measured()
        for delay in (*RETRY_DELAYS, None):
            try:
                self.client.post(f"{API}/tasks/{task_id}/fail", json=body)
                return
            except (httpx.ConnectError, httpx.ConnectTimeout):  # it never arrived
                if delay is None:
                    break
                time.sleep(delay)
            except httpx.HTTPError:
                break
        log.warning("could not report %s; its lease will lapse and it is offered again", task_id)

    def _run_stage(
        self,
        stage: Stage,
        inputs: dict[str, Path],
        params: dict,
        folder: Path,
        stop: threading.Event,
    ) -> dict[str, Path]:
        if self.in_process:
            return stage.fn(inputs, params, folder)
        limit = allowed = None
        if self.machine and (have := self.machine.memory_gb):  # 0: not known
            own = stage_child.own_resident_bytes() / 1e9
            share = LINUX_MEMORY_SHARE if sys.platform == "linux" else 1.0
            limit, allowed = max(have * share - own, 0.0), max(have - own, 0.0)
        return stage_child.run(
            stage.name,
            inputs,
            params,
            folder,
            memory_gb=limit,
            time_s=stage.time_limit_s,
            stop=stop,
            allowed_gb=allowed,
            measured=self._note_memory,
        )

    def _execute(self, task: dict, stop: threading.Event) -> dict:
        stage = STAGES.get(task["stage"])
        if stage is None:
            raise KeyError(f"agent has no stage {task['stage']!r}")
        stage.check_params(task["params"])
        prefix = f"{TASK_PREFIX}{os.getpid()}-"
        with tempfile.TemporaryDirectory(prefix=prefix, dir=self.cache.parent) as tmp:
            folder = Path(tmp)
            (folder / TASK_ID_FILE).write_text(task["task_id"])
            wanted = _checked_inputs(task["inputs"], folder)
            # A server from before members' tasks were told apart sends no `keep`.
            self._note_inputs(task["task_id"], set(wanted.values()), task.get("keep", True))
            try:
                inputs = {name: self.fetch(sha) for name, sha in wanted.items()}
            except (httpx.HTTPError, OSError) as exc:
                raise TransferError(f"fetching inputs: {type(exc).__name__}: {exc}") from exc
            try:
                self._evict(set(wanted.values()))
                external.check()
                produced = self._run_stage(stage, inputs, task["params"], folder, stop)
                external.check()
                found = {name: _within(folder, name, path) for name, path in produced.items()}
                return self._send(found, sized=bool(task.get("sized_outputs")))
            finally:
                self._evict(set())

    def _send(self, produced: dict[str, Path], sized: bool) -> dict:
        """Upload the outputs; the answer's form is the one the server said it reads."""
        try:
            hashes = {name: self.upload(path) for name, path in produced.items()}
        except (httpx.HTTPError, OSError) as exc:
            raise TransferError(f"uploading outputs: {type(exc).__name__}: {exc}") from exc
        if not sized:
            return hashes
        return {
            name: {"sha256": sha, "bytes": produced[name].stat().st_size}
            for name, sha in hashes.items()
        }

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
        # Only the long-running agent cleans up: building an `Agent` must touch nothing.
        self._remove_leftovers()
        idle_since = time.monotonic()
        wait, down = self.poll_s, False
        while True:
            try:
                if self._abandoned:  # before any lease: it may be given the same task again
                    self._report_abandoned()
                if self.run_once():
                    idle_since = time.monotonic()
                    continue
                if down:
                    log.info("server reachable again")
                wait, down = self.poll_s, False
            except (httpx.HTTPError, ServerMismatchError) as exc:
                if not down:
                    if isinstance(exc, ServerMismatchError | ServerIsTlsError):
                        log.error("%s", exc)
                    else:
                        log.warning("server unreachable: %s; retrying with backoff", exc)
                wait, down = min(wait * 2, self.MAX_BACKOFF_S), True
                self.agent_id = None  # a restarted server may not know this agent
            if max_idle_s is not None and time.monotonic() - idle_since > max_idle_s:
                return
            time.sleep(wait)
