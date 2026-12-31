"""The render agent: pull a leased task, fetch inputs by hash, run the stage, return outputs."""

from __future__ import annotations

import contextlib
import dataclasses
import hashlib
import json
import logging
import os
import platform
import queue
import shutil
import sys
import tempfile
import threading
import time
import traceback
from collections.abc import Callable, Iterable
from pathlib import Path

import httpx

from .. import SERVER_PROTOCOL, __version__, limits, sfm_matching
from ..safe import UnsafeNameError, is_sha256, resolve_within, safe_name
from ..stages import RESTARTED, STAGES, Stage, external, memory
from ..stages import child as stage_child
from ..tlspin import ServerIsTlsError
from . import housekeeping
from .capabilities import Machine
from .conditions import ON_BATTERY, Conditions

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
# `recce-leasing-<pid>` is there from before an agent asks for work until the answer is handled.
LEASING_PREFIX = "recce-leasing-"
# A finished task's results stay here until the server has taken them (M3).
RESULTS_DIR = "results"
# As the server reads it (recon.server.coordinator).
HANDED_BACK = "handed back: the node is being stopped"
_RESULT_FILE = "result.json"
# How often a result the server will not take yet is offered again: often enough that a claimed
# lease (60 s) does not lapse. How long it is kept is the node's setting (`keep_results_h`).
DELIVER_EVERY_S = 20.0
# A heartbeat's request gives up after this share of the lease (10 s of 60), and a failed one is
# tried again after the second share while the lease has time (ADR-0029).
BEAT_TIMEOUT_SHARE = 1 / 6
BEAT_RETRY_SHARE = 1 / 60
# A heartbeat that took longer than this, or started this much later than due, is logged.
SLOW_BEAT_S = 5.0
# The server no longer knows the task or the node when it answers so to every heartbeat, this many
# in a row and for this many leases: the task ends here. Both, so that a server that starts again,
# or something in between that answers for it, does not cost hours of work.
REFUSED = (401, 403, 404)
BEATS_REFUSED_END_TASK = 10
REFUSED_FOR_LEASES = 2
# How often what the node holds is looked at and told to the server.
MEASURE_EVERY_S = 300.0
# How often an idle node looks at its tools again. A tool that vanishes is also found by the first
# stage that needs it; one that appears waits for this. Looking costs a few commands.
PROBE_EVERY_S = 600.0
# How often a running task looks at the power source.
CONDITIONS_EVERY_S = 15.0
# How often a resting node asks an older server again whether it knows of resting.
FEATURES_EVERY_S = 60.0
# A drain marker older than the installer waits was left by one that was killed.
DRAIN_STALE_S = 6 * 3600
# Answers that say "not now" rather than "never".
_LATER = (401, 408, 425, 429)


# Left free on the node's disk beyond what a task's inputs and results are taken to need.
ROOM_MARGIN = 10**9


def free_bytes(path: Path) -> int:
    return shutil.disk_usage(path).free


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


# Outputs an older server refuses, with the whole result: each is sent only to a server whose
# health lists the feature.
_NEEDS_FEATURE = {"rough_ply": "rough_surface", "splat_stats": "splat_stats"}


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


def _unpaired(exc: Exception) -> bool:
    return isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code == 401


def _say_outage(exc: Exception) -> None:
    """One line for the change to "cannot work with the server", saying what would mend it."""
    if _unpaired(exc):
        log.error(
            "this node was unpaired from the server: pair it again with the install line from the"
            " Studio's Render nodes page"
        )
    elif isinstance(exc, ServerMismatchError | ServerIsTlsError):
        log.error("%s", exc)
    else:
        log.warning("server unreachable: %s; retrying with backoff", exc)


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


def busy_with(cache_dir: Path, keep_s: float = limits.RESULT_KEPT_H * 3600) -> str | None:
    """What a restart of the agent with this cache would cut off or leave behind: a task, a lease
    request whose answer is not handled yet, or a result the server has not taken."""
    if task := running_task(cache_dir):
        return f"running task {task}"
    for flag in cache_dir.glob(f"{LEASING_PREFIX}*"):
        owner = flag.name.removeprefix(LEASING_PREFIX)
        if owner.isdigit() and _alive(int(owner)):
            return "asking for work"
    for record in sorted(cache_dir.glob(f"{RESULTS_DIR}/*/{_RESULT_FILE}")):
        try:
            made = float(json.loads(record.read_text())["made_at"])
        except (OSError, ValueError, KeyError, TypeError):
            continue  # the agent removes what it cannot read
        if time.time() - made <= keep_s:
            return f"sending the result of task {record.parent.name}"
    return None


def running_task(cache_dir: Path) -> str | None:
    """The task an agent with this cache is running: its folder carries that agent's process id.
    A result still being sent has none, and outlives a restart."""
    for folder in cache_dir.glob(f"{TASK_PREFIX}*"):
        owner, named, _ = folder.name.removeprefix(TASK_PREFIX).partition("-")
        if named and owner.isdigit() and _alive(int(owner)) and folder.is_dir():
            try:
                return safe_name((folder / TASK_ID_FILE).read_text(), what="a task id")
            except (OSError, ValueError):
                return folder.name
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
        node_id: str = "",
        drain: Path | None = None,
        keep_results_h: int = limits.RESULT_KEPT_H,
        cache_max_days: int = 0,
        on_limits: Callable[[dict], None] | None = None,
        probe: Callable[[], Machine] | None = None,
        beat_client: Callable[[], httpx.Client] | None = None,
        conditions: Conditions | None = None,
        defaults: list[str] | None = None,
        resume_max_gb: float | None = None,
        matching_max_gb: float | None = None,
        keep_free_gb: float | None = None,
    ) -> None:
        """`in_process` runs stages without their child process and its limits: for tests and
        debugging."""
        self.in_process = in_process
        self.node_id = node_id
        self.drain = drain
        self._drained = False
        self.client = client
        # Makes the heartbeat's own client, so that no poll or upload can hold its connection;
        # None: it shares `client` (tests).
        self.beat_client = beat_client
        self.cache = Path(cache_dir or default_cache_dir()) / "blobs"
        self.cache.mkdir(parents=True, exist_ok=True)
        self.cache_max_bytes = int(cache_max_gb * 1e9)
        # None: housekeeping's own figure, and ROOM_MARGIN.
        self.resume_max = None if resume_max_gb is None else int(resume_max_gb * 1e9)
        self.matching_max = None if matching_max_gb is None else int(matching_max_gb * 1e9)
        self.keep_free = None if keep_free_gb is None else int(keep_free_gb * 1e9)
        self.name = name or platform.node() or "agent"
        self.poll_s = poll_s
        self.agent_id: str | None = None
        self.features: frozenset[str] = frozenset()  # what the server's health lists
        self.machine = machine
        # Looks at the machine's tools again (ADR-0023); None: what `machine` said stays.
        self.probe = probe
        self._probed_at = time.monotonic()
        self.allowed = allowed or []
        self._abandoned: dict[Path, str] = {}
        self.kept = self.cache.parent / KEPT_DIR
        self.drops = self.cache.parent / DROP_DIR
        self._dropping: Path | None = None
        self._peak = 0
        self.results = self.cache.parent / RESULTS_DIR
        self._offered: dict[Path, float] = {}
        self.keep_results_h = keep_results_h
        self.cache_max_days = cache_max_days
        # Writes a changed limit to the node's settings file, which is the truth about them.
        self.on_limits = on_limits
        self._held: set[str] = set()  # the running task's inputs
        self._running = False
        self._outcomes: list[dict] = []
        self._steps: list[dict] = []  # what its stage recorded of its steps
        self._stage = ""
        self._kept_note = ""  # what the running task's failure says is kept of it
        self._saying = threading.Lock()
        self._measured_at = float("-inf")
        self._found: dict | None = None  # the last finished measurement, until it is told
        # None: the machine is not asked, and the node always works.
        self.conditions = conditions
        self.condition_s = CONDITIONS_EVERY_S
        self.defaults = defaults or []  # the limits that are the machine's, not the owner's
        self._resting: str | None = None
        self._features_at = float("-inf")
        self._executing = False
        self._handing_back = threading.Event()
        # Of the running task: the power source as last looked at, and whether the server has said
        # that no other node can do it on anything but this battery (ADR-0045).
        self._on_battery: bool | None = None
        self._only_here = False

    def _keep_for_report(self, folder: Path) -> bool:
        """Whether the folder says which task it was for; only that much of it is then kept,
        until the server has been told."""
        # A container outlives the agent that was killed with it; its name is in the folder.
        external.remove_noted(folder / stage_child.CONTAINERS)
        self._keep_work(folder)
        self._keep_matching(folder)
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

    def _remove_lease_flags(self) -> None:
        for flag in self.cache.parent.glob(f"{LEASING_PREFIX}*"):
            owner = flag.name.removeprefix(LEASING_PREFIX)
            # This process has asked for nothing yet: a flag under its id is an earlier run's.
            if not (owner.isdigit() and int(owner) != os.getpid() and _alive(int(owner))):
                flag.unlink(missing_ok=True)

    def _remove_leftovers(self) -> None:
        """What an agent killed in a task left behind: its task folder, half downloads and the
        inputs of a member's task."""
        self._remove_members_files()
        self._remove_lease_flags()
        self._prune_diagnosis()
        self._prune_work()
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

    def _evict(self, held: set[str], keep_bytes: int | None = None) -> None:
        """Drop the least recently used blobs until the cache is within its cap (or
        `keep_bytes`); never `held`."""
        cap = self.cache_max_bytes if keep_bytes is None else keep_bytes
        found = []
        for path in self.cache.iterdir():
            if is_sha256(path.name) and path.is_file():
                stat = path.stat()
                found.append((stat.st_mtime, stat.st_size, path))
        total = sum(size for _, size, _ in found)
        for _, size, path in sorted(found):
            if total <= cap:
                return
            if path.name not in held:
                path.unlink(missing_ok=True)
                (self.kept / path.name).unlink(missing_ok=True)
                total -= size

    def _prune_diagnosis(self, room: int | None = None) -> None:
        """`room` 0 removes all of it: the disk is wanted for a task."""
        try:
            housekeeping.prune_diagnosis(self.cache.parent, room, newest=room)
        except (OSError, housekeeping.OutsideError) as exc:
            log.warning("what failed tasks left could not be cleaned: %s", exc)

    def _prune_work(self, room: int | None = None, but: Iterable[str] = ()) -> None:
        try:
            steps = self.resume_max if room is None else room
            housekeeping.prune_work(self.cache.parent, steps, but, self.matching_max)
        except (OSError, housekeeping.OutsideError) as exc:
            log.warning("the steps kept for a retry could not be cleaned: %s", exc)

    def _resume(self, task: dict, stage: Stage, folder: Path) -> str:
        """Where the stage keeps steps: note what they are made from, and give it those an earlier
        attempt left. The key, "" where nothing is kept: never for a member's task."""
        # `resume_key` is the key without what the server added for this attempt.
        key = task.get("resume_key") or task.get("cache_key")
        if not (stage.keeps and task.get("keep", True) and is_sha256(key)):
            return ""
        note = {
            "key": key,
            "inputs": task["inputs"],
            "keeps": stage.keeps,
            "stage": stage.name,
            "version": stage.version,
            "task": task["task_id"],
        }
        try:
            (folder / housekeeping.WORK_NOTE).write_text(json.dumps(note))
            into = folder / external.RESUME_DIR
            own_only = bool(task.get("from_scratch"))
            if housekeeping.take_work(self.cache.parent, note, into, own_only):
                log.info("task %s: an earlier attempt's steps are here", task["task_id"])
        except (OSError, housekeeping.OutsideError) as exc:
            log.warning("the steps kept for a retry could not be used: %s", exc)
        return key

    def _note_matching(self, task: dict, stage: Stage, folder: Path) -> None:
        """Tell a camera solve where the node keeps matching databases: never for a member's
        task."""
        if not (stage.keeps_matching and task.get("keep", True)):
            return
        note = sfm_matching.note(
            self.cache.parent / housekeeping.RESUME_DIR,
            task["task_id"],
            bool(task.get("from_scratch")),
            sfm_matching.pictures_hash(task["inputs"]),
            max_bytes=housekeeping.MATCHING_MAX_BYTES
            if self.matching_max is None
            else self.matching_max,
        )
        try:
            housekeeping.owned(self.cache.parent, self.cache.parent / housekeeping.RESUME_DIR)
            (folder / sfm_matching.NOTE).write_text(note)
        except (OSError, housekeeping.OutsideError) as exc:
            log.warning("no matching is kept or used again: %s", exc)

    def _keep_matching(self, folder: Path) -> None:
        try:
            size = housekeeping.keep_matching(
                self.cache.parent, folder, self.matching_max, self.resume_max
            )
        except (OSError, housekeeping.OutsideError) as exc:
            log.warning("the matching could not be kept: %s", exc)
            return
        if size is not None:
            log.info("kept for a later camera solve: the matching (%d bytes)", size)

    def _keep_work(self, folder: Path) -> None:
        try:
            size = housekeeping.keep_work(
                self.cache.parent, folder, self.resume_max, self.matching_max
            )
        except (OSError, ValueError, KeyError, TypeError, housekeeping.OutsideError) as exc:
            log.warning("the finished steps could not be kept: %s", exc)
            return
        if size is not None:
            log.info("kept for a retry: the finished steps (%d bytes)", size)

    def _keep_diagnosis(self, task: dict, folder: Path) -> None:
        """Keep what a failed task left to find out why. Never a member's: what their task
        brought here is deleted with it."""
        if not task.get("keep", True):
            return
        data = self.cache.parent
        try:
            task_id = safe_name(task["task_id"], what="a task id")
            size = housekeeping.keep_diagnosis(data, folder / housekeeping.DIAGNOSIS_DIR, task_id)
        except (OSError, ValueError, housekeeping.OutsideError) as exc:
            log.warning("what the failed task left could not be kept: %s", exc)
            return
        if size is None:
            return
        self._kept_note = housekeeping.kept_note(task_id)
        where = data / housekeeping.DIAGNOSIS_DIR / task_id
        log.info("kept for diagnosis: %s (%d bytes)", where, size)
        if size > housekeeping.DIAGNOSIS_MAX_BYTES:
            log.warning(
                "%s is over the %d bytes kept in all: it is kept alone (up to %d)",
                where, housekeeping.DIAGNOSIS_MAX_BYTES, housekeeping.DIAGNOSIS_ONE_MAX_BYTES,
            )  # fmt: skip

    def _spared(self, wanted: dict[str, str], resumes: str) -> set[str]:
        """What is kept in `resume/` that this task may yet use."""
        try:
            pictures = sfm_matching.pictures_hash(wanted)
            return {resumes} | housekeeping.matching_of(self.cache.parent, pictures)
        except (OSError, housekeeping.OutsideError):
            return {resumes}

    def _make_room(
        self, wanted: dict[str, str], sizes: dict[str, int | None], resumes: str = ""
    ) -> None:
        """Before anything is fetched: the cache gives way first, and a disk still too full
        refuses the task, which is then another node's (M2)."""
        if not sizes:  # an older server sends none
            return
        self._evict(set(wanted.values()))
        fetch = sum(
            sizes.get(name) or 0 for name, sha in wanted.items() if not (self.cache / sha).is_file()
        )
        # The results are taken to be about as large as the inputs.
        margin = ROOM_MARGIN if self.keep_free is None else self.keep_free
        need = fetch + sum(n or 0 for n in sizes.values()) + margin
        if free_bytes(self.cache) < need:
            self._prune_diagnosis(room=0)
            self._prune_work(room=0, but=self._spared(wanted, resumes))
            self._evict(set(wanted.values()), keep_bytes=0)
        if (free := free_bytes(self.cache)) < need:
            raise NotThisNodeError(
                f"no room on its disk: {free / 1e9:.1f} GB free, the task needs"
                f" {(need - margin) / 1e9:.1f} GB and {margin / 1e9:g} GB stay free"
            )

    def offered(self) -> list[str]:
        """The stages this agent registers: those its machine runs, narrowed by its owner."""
        names = sorted(STAGES)
        if self.machine is not None:
            m = self.machine
            names = [n for n in names if STAGES[n].runs_on(m.backends, m.arch, m.tools)]
        if self.allowed:
            names = [n for n in names if n in self.allowed]
        return names

    def probe_again(self) -> bool:
        """Look at the tools again and, where what the node can run has changed, register that.
        Its memory allowance is left as it was."""
        self._probed_at = time.monotonic()
        if self.probe is None or self.machine is None:
            return False
        found, before = self.probe(), self.machine
        if (found.tools, found.backends) == (before.tools, before.backends):
            return False
        log.info("tools are now %s", ", ".join(found.tools) or "none")
        self.machine = dataclasses.replace(before, tools=found.tools, backends=found.backends)
        self.agent_id = None  # said again at the next look, should the server not answer now
        self.register()
        return True

    def _probe_if_due(self) -> None:
        if self.probe is not None and time.monotonic() - self._probed_at >= PROBE_EVERY_S:
            self.probe_again()

    def register(self) -> str:
        health = self.client.get(f"{API}/health")
        health.raise_for_status()
        if why := mismatch(health.json().get("protocol")):
            raise ServerMismatchError(why)
        self.features = frozenset(health.json().get("features") or ())
        self._features_at = time.monotonic()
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
            "housekeeping": True,  # it takes the owner's commands
        }
        if self.node_id:
            report["node_id"] = self.node_id
        if self.defaults:
            report["defaults"] = self.defaults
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

    def _draining(self) -> bool:
        """Whether an installer asks that no more work be taken."""
        if self.drain is None:
            return False
        try:
            age = time.time() - self.drain.stat().st_mtime
        except OSError:
            age = None
        if age is not None and age > DRAIN_STALE_S:
            with contextlib.suppress(OSError):
                self.drain.unlink(missing_ok=True)
            age = None
        if (age is not None) != self._drained:
            self._drained = age is not None
            log.info("taking no more work: an update waits" if self._drained else "taking work")
        return self._drained

    def run_once(self) -> bool:
        """Lease one task and run it. False when the server had nothing for this agent, or an
        update waits for the node to be idle."""
        if self.agent_id is None:
            self.register()
        self.deliver(due_only=True)
        if self._draining():
            return False
        # Said before the drain marker is read again: an installer writes the marker and then
        # looks for this, so either it sees the flag or no lease is asked for.
        flag = self.cache.parent / f"{LEASING_PREFIX}{os.getpid()}"
        flag.touch()
        try:
            return not self._draining() and self._lease_and_run()
        finally:
            flag.unlink(missing_ok=True)

    def _server_features(self) -> frozenset[str]:
        health = self.client.get(f"{API}/health")
        health.raise_for_status()
        return frozenset(health.json().get("features") or ())

    def _why_resting(self) -> str | None:
        if self.conditions is None:
            return None
        resting = self.conditions.resting()
        if resting != self._resting:
            self._resting = resting
            if resting and self.conditions.if_alone:
                log.info("on battery: taking only work no other node can do")
            elif resting:
                log.info("resting, taking no new work: %s", resting)
            else:
                log.info("taking work")
        return resting

    def _can_say_resting(self) -> bool:
        """An older server would give a task to a node that only says it rests."""
        if "resting" not in self.features:
            if time.monotonic() - self._features_at < FEATURES_EVERY_S:
                return False
            self.features, self._features_at = self._server_features(), time.monotonic()
        return "resting" in self.features

    def _ask(self) -> dict | None:
        """Ask for work, saying why none is wanted when the node rests; the task, if one came."""
        resting = self._why_resting()
        if resting and not self._can_say_resting():
            return None
        alone = resting == ON_BATTERY and self.conditions.if_alone
        said = self._to_say()
        body = {"agent_id": self.agent_id} | said | ({"resting": resting} if resting else {})
        if alone:
            body["battery_if_alone"] = True
        r = self.client.post(f"{API}/tasks/lease", json=body)
        r.raise_for_status()
        self._was_said(said)
        if r.status_code == 204:
            return None
        task = r.json()
        if "commands" in task:  # no task with them: the outcome goes with the next ask
            self._obey(task["commands"], idle=True)
            return None
        # Else a server replaced by an older one since it said it knows resting.
        if resting and not (alone and task.get("on_battery")):
            self._hand_back(task["task_id"])
            return None
        return task

    def _lease_and_run(self) -> bool:
        task = self._ask()
        if task is None:
            return False
        self._handing_back.clear()
        stop, lost = threading.Event(), threading.Event()
        self._peak = 0
        self._steps, self._stage = [], task["stage"]
        self._kept_note = ""
        self._on_battery, self._only_here = None, bool(task.get("on_battery"))
        self._running = True
        beating = self._start_beating(task["task_id"], task["lease_s"], stop, lost)
        try:
            self._check_version(task)
            self._check_memory(task)
            with external.stoppable(lost):
                self._executing = True
                try:
                    result = self._execute(task, lost)
                finally:
                    self._executing = False
            # The heartbeat goes on until the result is in, however long that takes.
            self._offer(result, claim=False)
        except SystemExit:
            # Stopped for an update or a shutdown: said, so that it is no death (m6).
            stop.set()
            self._hand_back(task["task_id"])
            raise
        except Exception as exc:
            stop.set()
            if self._handing_back.is_set():
                log.warning("task %s handed back: the battery is low", task["task_id"])
                self._hand_back(task["task_id"])
                return True
            if lost.is_set():
                # Cancelled or taken over: there is nobody to report this to.
                log.info("task %s stopped and its result discarded", task["task_id"])
                return True
            log.error("task %s failed: %s", task["task_id"], traceback.format_exc())
            self._report_failure(task["task_id"], exc)
        finally:
            self._steps = []  # this task's alone: not for a later report
            stop.set()
            for thread in beating:
                thread.join(timeout=5)
            self._running, self._measured_at, self._found = False, float("-inf"), None
            # After the result is in, or given up on.
            if self._dropping is not None:
                self._drop(self._dropping)
                self._dropping = None
        return True

    def _hand_back(self, task_id: str) -> None:
        body = {"agent_id": self.agent_id, "error": HANDED_BACK, "retryable": True}
        try:
            self.client.post(f"{API}/tasks/{task_id}/fail", json=body, timeout=10)
        except httpx.HTTPError as exc:
            log.warning("could not hand task %s back: %s", task_id, exc)

    def _measured(self) -> dict[str, int]:
        return {"peak_rss_bytes": self._peak} if self._peak else {}

    def _note_memory(self, used: int) -> None:
        self._peak = max(self._peak, used)

    def _note_failed_step(self, exc: Exception, steps: list[dict]) -> None:
        """What the stage recorded of its steps. A kill of the whole stage leaves the one it was
        in "running": that is the step, and its limit."""
        self._steps = steps
        last = steps[-1] if steps else {}
        if last.get("ended") != "running":
            return
        short = isinstance(exc, stage_child.StageMemoryError)
        last["ended"] = "oom" if short else "killed"
        if short and exc.step is None and isinstance(last.get("step"), str):
            exc.step = last["step"]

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
        missing = isinstance(exc, external.ToolMissingError)
        # A node whose tool is gone hands the task back as one it would not start.
        refused = missing or isinstance(exc, NotThisNodeError)
        short = isinstance(exc, stage_child.StageMemoryError)
        elsewhere = refused or short
        # A StageError already reads "<Type>: <message>" of what the stage raised.
        as_said = isinstance(exc, NotThisNodeError | stage_child.StageError)
        error = str(exc) if as_said else f"{type(exc).__name__}: {exc}"
        body = {
            "agent_id": self.agent_id,
            "error": error + self._kept_note,
            # The stage's own exception is a real failure; the network and the node are not.
            "retryable": elsewhere
            or isinstance(exc, external.StageKilledError | TransferError | httpx.HTTPError),
            "not_this_node": elsewhere,
        } | self._measured()
        # A server from before ADR-0020 ignores these.
        if short:
            body["memory"] = exc.facts() | {"step": exc.step or self._stage}
        if self._steps:
            body["steps"] = self._steps
        for delay in (*RETRY_DELAYS, None):
            try:
                self.client.post(f"{API}/tasks/{task_id}/fail", json=body)
                # After the report: registering first would leave the task with another agent id.
                if missing:
                    try:
                        self.probe_again()
                    except (httpx.HTTPError, ServerMismatchError) as exc:
                        log.warning("could not register what is left: %s", exc)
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
            limit = max(have * share - own, 0.0)
            # A stage fills USABLE of what it is allowed: on Linux that must end below the limit.
            allowed = min(max(have - own, 0.0), limit / memory.USABLE)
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

    def _execute(self, task: dict, stop: threading.Event) -> Path:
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
            self._held = set(wanted.values())  # not for a clearing of the cache to take
            resumes = str(task.get("resume_key") or task.get("cache_key") or "")
            self._make_room(wanted, task.get("input_sizes") or {}, resumes)
            try:
                inputs = {name: self.fetch(sha) for name, sha in wanted.items()}
            except (httpx.HTTPError, OSError) as exc:
                raise TransferError(f"fetching inputs: {type(exc).__name__}: {exc}") from exc
            try:
                self._evict(set(wanted.values()))
                external.check()
                key = self._resume(task, stage, folder)
                self._note_matching(task, stage, folder)
                try:
                    try:
                        produced = self._run_stage(stage, inputs, task["params"], folder, stop)
                    except Exception as exc:
                        self._note_failed_step(exc, external.read_steps(folder))
                        self._keep_diagnosis(task, folder)
                        raise
                    external.check()
                    found = {name: _within(folder, name, path) for name, path in produced.items()}
                    kept = self._keep_result(task, found)
                except BaseException:  # also a stop: the folder goes with this block
                    self._keep_work(folder)
                    raise
                finally:
                    self._keep_matching(folder)
                if key:
                    with contextlib.suppress(OSError, housekeeping.OutsideError):
                        housekeeping.drop_work(self.cache.parent, key)
                return kept
            finally:
                self._held = set()
                self._evict(set())

    # results: kept until the server has them, over a full server disk, an outage or a restart

    def _keep_result(self, task: dict, produced: dict[str, Path]) -> Path:
        """Move the outputs out of the task's folder, which is deleted when the task ends. The
        record is written last: a folder without one is not a result."""
        folder = self.results / safe_name(task["task_id"], what="a task id")
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir(parents=True)
        files = {}
        for number, (name, path) in enumerate(produced.items()):
            files[name] = f"{number}-{path.name}"
            os.replace(path, folder / files[name])
        record = {
            "task_id": task["task_id"],
            "sized": bool(task.get("sized_outputs")),
            "files": files,
            "measured": self._measured(),
            "made_at": time.time(),
        }
        part = folder / f"{_RESULT_FILE}.part"
        part.write_text(json.dumps(record))
        os.replace(part, folder / _RESULT_FILE)
        return folder

    def deliver(self, due_only: bool = False) -> None:
        """Offer the server the results it has not taken yet."""
        for record in sorted(self.results.glob(f"*/{_RESULT_FILE}")):
            folder = record.parent
            if due_only and time.monotonic() - self._offered.get(folder, -1e9) < DELIVER_EVERY_S:
                continue
            if self.agent_id is None:
                self.register()
            self._offer(folder, claim=True)

    def _offer(self, folder: Path, claim: bool) -> None:
        """Send one kept result. It is removed once the server has it, or has said it never
        will; anything else leaves it for the next offer and reports no failure."""
        self._offered[folder] = time.monotonic()
        try:
            record = json.loads((folder / _RESULT_FILE).read_text())
            task_id = safe_name(record["task_id"], what="a task id")
            files = {name: _within(folder, name, folder / f) for name, f in record["files"].items()}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            log.warning("the kept result in %s cannot be read: removed", folder.name)
            shutil.rmtree(folder, ignore_errors=True)
            return
        if time.time() - record["made_at"] > self.keep_results_h * 3600:
            log.warning("the result of task %s was not taken in time: removed", task_id)
            shutil.rmtree(folder, ignore_errors=True)
            return
        task = f"{API}/tasks/{task_id}"
        try:
            if claim and (answer := self._claim(task_id)) != "ours":
                if answer == "unwanted":
                    shutil.rmtree(folder, ignore_errors=True)
                return
            files = {n: f for n, f in files.items() if self._server_takes(n)}
            outputs = self._send(files, sized=record["sized"])
            body = {"agent_id": self.agent_id, "outputs": outputs} | record["measured"]
            _retried(lambda: self.client.post(f"{task}/complete", json=body), "complete")\
                .raise_for_status()  # fmt: skip
        except httpx.TransportError as exc:
            log.warning("the result of task %s is kept: %s", task_id, exc)
            return
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            if status >= 500 or status in _LATER:
                log.warning("the result of task %s is kept: HTTP %s", task_id, status)
                return
            if status != 409:  # 409: cancelled, or another node's by now
                log.error("the server will not take the result of task %s: %s", task_id, exc)
                self._report_failure(task_id, TransferError(f"uploading outputs: {exc}"))
        shutil.rmtree(folder, ignore_errors=True)

    def _server_takes(self, output: str) -> bool:
        needs = _NEEDS_FEATURE.get(output)
        return needs is None or needs in self.features

    def _claim(self, task_id: str) -> str:
        """Ask for the task back: "ours", "busy" (another node is at it, and may yet fail
        there) or "unwanted"."""
        r = self.client.post(f"{API}/tasks/{task_id}/claim", json={"agent_id": self.agent_id})
        if r.status_code == 409:
            return "busy"
        if r.status_code == 410:
            log.info("task %s no longer wants a result: removed", task_id)
            return "unwanted"
        if r.status_code != 404:  # 404: a server from before claims
            r.raise_for_status()
        return "ours"

    def _send(self, produced: dict[str, Path], sized: bool) -> dict:
        """Upload the outputs; the answer's form is the one the server said it reads."""
        hashes = {name: self.upload(path) for name, path in produced.items()}
        if not sized:
            return hashes
        return {
            name: {"sha256": sha, "bytes": produced[name].stat().st_size}
            for name, sha in hashes.items()
        }

    def _start_beating(
        self, task_id: str, lease_s: float, stop: threading.Event, lost: threading.Event
    ) -> list[threading.Thread]:
        """The heartbeat of a task and, apart from it, the thread that does what may be slow: a
        look at the disk and the owner's commands."""
        commands: queue.SimpleQueue = queue.SimpleQueue()
        threads = [
            threading.Thread(
                target=self._heartbeat,
                args=(task_id, lease_s, stop, lost, commands),
                daemon=True,
            ),
            threading.Thread(target=self._attend, args=(stop, lease_s, commands), daemon=True),
        ]
        if self.conditions:
            threads.append(threading.Thread(target=self._mind, args=(stop, lost), daemon=True))
        for thread in threads:
            thread.start()
        return threads

    def _mind(self, stop: threading.Event, lost: threading.Event) -> None:
        """While a task runs: hold the machine awake on mains power, or for a task this computer
        alone can do, and give the task back when the battery runs low."""
        release = None
        held = False
        try:
            while True:
                try:
                    on_mains = self.conditions.on_mains()
                    self._on_battery = not on_mains
                    if on_mains or self._only_here:
                        if not held:
                            release, held = self.conditions.keep_awake(), True
                    else:
                        if release:
                            release()
                        release, held = None, False
                    if self._executing and self.conditions.must_hand_back():
                        self._handing_back.set()
                        lost.set()  # stops the stage
                except Exception:
                    log.exception("the machine's power could not be attended to")
                if stop.wait(self.condition_s):
                    return
        finally:
            if release:
                release()

    def _heartbeat(
        self,
        task_id: str,
        lease_s: float,
        stop: threading.Event,
        lost: threading.Event,
        commands: queue.SimpleQueue,
    ) -> None:
        """Say "alive" until the task ends. Nothing here may wait for the disk, a command or
        another request."""
        client = self.beat_client() if self.beat_client else self.client
        period = max(lease_s / 3, 0.05)
        acknowledged = time.monotonic()
        wait = period
        refused = 0
        try:
            while True:
                due = time.monotonic() + wait
                if stop.wait(wait):
                    return
                began = time.monotonic()
                if began - due > SLOW_BEAT_S:
                    log.warning("heartbeat for %s started %.1f s late", task_id, began - due)
                try:
                    status = self._beat(client, task_id, lease_s, commands)
                    problem = None if status in (200, 409) else f"HTTP {status}"
                except Exception as exc:  # this thread must outlive any fault
                    status, problem = None, f"{type(exc).__name__}: {exc}"
                refused = refused + 1 if status in REFUSED else 0
                forgotten = refused >= BEATS_REFUSED_END_TASK and (
                    time.monotonic() - acknowledged >= REFUSED_FOR_LEASES * lease_s
                )
                if status == 409 or forgotten:
                    log.warning("lease on %s was lost: HTTP %s", task_id, status)
                    lost.set()
                    return
                took = time.monotonic() - began
                if problem is None:
                    acknowledged, wait = began, period
                    if took > SLOW_BEAT_S:
                        log.warning("heartbeat for %s took %.1f s", task_id, took)
                    continue
                log.warning(
                    "heartbeat for %s failed after %.1f s; will retry: %s", task_id, took, problem
                )
                in_time = time.monotonic() - acknowledged < lease_s
                wait = lease_s * BEAT_RETRY_SHARE if in_time else period
        finally:
            if client is not self.client:
                client.close()

    def _beat(
        self, client: httpx.Client, task_id: str, lease_s: float, commands: queue.SimpleQueue
    ) -> int:
        """One heartbeat; the status it was answered with."""
        said = self._to_say(look=False)
        power = {} if self._on_battery is None else {"on_battery": self._on_battery}
        r = client.post(
            f"{API}/tasks/{task_id}/heartbeat",
            json={"agent_id": self.agent_id} | said | power,
            timeout=lease_s * BEAT_TIMEOUT_SHARE,
        )
        if r.status_code == 200:
            self._was_said(said)
            answer = r.json()
            if answer.get("on_battery"):
                self._only_here = True
            if asked := answer.get("commands"):
                commands.put(asked)
        return r.status_code

    def _attend(self, stop: threading.Event, lease_s: float, commands: queue.SimpleQueue) -> None:
        """Beside a task's heartbeat: measure what the node holds when due, and run what a beat
        brought. The next beat carries the outcome."""
        while not stop.is_set():
            try:
                self._look()
                with contextlib.suppress(queue.Empty):
                    self._obey(commands.get(timeout=min(max(lease_s / 3, 0.05), 1.0)), idle=False)
            except Exception:
                log.exception("what the node holds or was told could not be attended to")
                stop.wait(1.0)

    # housekeeping: what this node holds, and the owner's commands (recon.server.housekeeping)

    def _leftovers(self) -> list[Path]:
        """Task folders no living agent is in."""
        found = []
        for folder in self.cache.parent.glob(f"{TASK_PREFIX}*"):
            owner, named, _ = folder.name.removeprefix(TASK_PREFIX).partition("-")
            if not (named and owner.isdigit() and _alive(int(owner))):
                found.append(folder)
        return found

    def _wanted_now(self) -> set[str]:
        return self._held | self._wanted_elsewhere(None)

    def holds(self) -> dict:
        """What this node has on its disk and the limits it works to. Cached inputs older than
        the age limit go at the same look, while no task runs."""
        data = self.cache.parent
        if self.cache_max_days and not self._running:
            wanted = self._wanted_now()
            housekeeping.drop_unused(data, self.cache, wanted.__contains__, self.cache_max_days)
        if not self._running:
            self._prune_diagnosis()
            self._prune_work()
        m = self.machine
        found = housekeeping.measure(
            data, self.cache, self.results, _RESULT_FILE, self._leftovers()
        )
        threads = os.environ.get("RECCE_THREADS", "")
        return found | {
            "cache_cap_bytes": self.cache_max_bytes,
            "running": self._running,
            "limits": {
                "keep_results_h": self.keep_results_h,
                "cache_max_gb": round(self.cache_max_bytes / 1e9, 3),
                "cache_max_days": self.cache_max_days,
                "memory_gb": (m.memory_gb or None) if m else None,
                "threads": int(threads) if threads.isdigit() else None,
            },
        }

    def _look(self) -> None:
        """Measure what the node holds, when it is time to. Never under `_saying`, which the
        heartbeat takes."""
        if time.monotonic() - self._measured_at < MEASURE_EVERY_S:
            return
        try:
            found = self.holds()
        except (OSError, housekeeping.OutsideError) as exc:
            log.warning("what this node holds could not be measured: %s", exc)
            found = None
        with self._saying:
            self._found, self._measured_at = found, time.monotonic()

    def _to_say(self, look: bool = True) -> dict:
        """What this poll carries: outcomes not yet told, and the last measurement of what the
        node holds not yet told. `look` False: the heartbeat, which waits for no measurement."""
        if look:
            self._look()
        with self._saying:
            said: dict = {"outcomes": self._outcomes[:10]} if self._outcomes else {}
            if self._found is not None:
                said["holds"] = self._found
        return said

    def _was_said(self, said: dict) -> None:
        with self._saying:
            for outcome in said.get("outcomes", []):
                if outcome in self._outcomes:
                    self._outcomes.remove(outcome)
            if said.get("holds") is self._found:
                self._found = None

    def _obey(self, commands: object, idle: bool) -> None:
        """Run the owner's commands. Only clearing the cache is safe beside a running task; the
        server sends the others again once the node asks for work."""
        for command in commands[:10] if isinstance(commands, list) else []:
            if not isinstance(command, dict):
                continue
            number, kind = str(command.get("id"))[:64], command.get("kind")
            params = command.get("params") or {}
            if not idle and kind != "clear_cache":
                continue
            with self._saying:
                if any(o["id"] == number for o in self._outcomes):
                    continue  # done already, and not yet told
            ok, freed, reason = True, None, None
            try:
                if kind == "clear_cache" and not params:
                    freed = self._clear_cache()
                elif kind == "reset" and not params:
                    freed, reason = self._reset()
                elif kind == "set_limits" and isinstance(params, dict):
                    freed, reason = self._set_limits(params)
                else:
                    ok, reason = False, "this node does not know that command"
            except (OSError, ValueError, httpx.HTTPError, housekeeping.OutsideError) as exc:
                ok, reason = False, f"{exc}"[:300]
            log.info("command %s: %s", str(kind)[:32], "done" if ok else f"refused: {reason}")
            with self._saying:
                self._outcomes.append(
                    {"id": number, "ok": ok, "freed_bytes": freed, "reason": reason}
                )
                self._measured_at, self._found = float("-inf"), None

    def _clear_cache(self) -> int:
        """Every cached input no running task holds."""
        data = self.cache.parent
        kept = housekeeping.owned(data, self.kept)
        wanted, freed = self._wanted_now(), 0
        for path in housekeeping.entries(housekeeping.owned(data, self.cache)):
            owner = path.name.rpartition(".part-")[2].partition("-")[0]
            half = ".part-" in path.name and owner.isdigit() and _alive(int(owner))
            if path.name in wanted or half:
                continue
            freed += housekeeping.remove(data, path)
            if (kept / path.name).is_file():
                housekeeping.remove(data, kept / path.name)
        return freed

    def _reset(self) -> tuple[int, str | None]:
        """The cache, the task folders nothing runs in, what failed tasks left, and the results
        that can no longer be handed in. A result the server may still take is offered first and,
        if not taken, kept."""
        data = self.cache.parent
        results = housekeeping.owned(data, self.results)
        freed = self._clear_cache()
        for name in (housekeeping.DIAGNOSIS_DIR, housekeeping.RESUME_DIR):
            for path in housekeeping.entries(housekeeping.owned(data, data / name)):
                freed += housekeeping.remove(data, path)
        before = housekeeping.size_of(results)
        for path in housekeeping.entries(results):
            if path.is_symlink():
                housekeeping.remove(data, path)
        with contextlib.suppress(httpx.HTTPError, ServerMismatchError, OSError):
            self.deliver()  # takes what it can; drops what the server will never take
        for path in housekeeping.entries(results):
            if not (path / _RESULT_FILE).is_file():
                housekeeping.remove(data, path)
        freed += max(before - housekeeping.size_of(results), 0)
        for folder in self._leftovers():
            size = housekeeping.size_of(folder)
            if folder.is_symlink() or not folder.is_dir() or not self._keep_for_report(folder):
                housekeeping.remove(data, folder)
            freed += size
        if self._abandoned:
            with contextlib.suppress(httpx.HTTPError):
                self._report_abandoned()
        left = len(list(results.glob(f"*/{_RESULT_FILE}")))
        what = (
            "result could not be handed in yet and is kept"
            if left == 1
            else ("results could not be handed in yet and are kept")
        )
        return freed, f"{left} {what}" if left else None

    def _set_limits(self, changes: dict) -> tuple[int, str | None]:
        data = self.cache.parent
        now = self.holds()
        room = now["disk_free_bytes"] + now["cache_bytes"]
        if problem := limits.node_limits_problem(changes, room):
            raise ValueError(problem)
        if self.on_limits:
            self.on_limits(changes)  # written first: a limit that is not kept is not taken
        self.keep_results_h = changes.get("keep_results_h", self.keep_results_h)
        self.cache_max_days = changes.get("cache_max_days", self.cache_max_days)
        if "cache_max_gb" in changes:
            self.cache_max_bytes = int(changes["cache_max_gb"] * 1e9)
        housekeeping.owned(data, self.cache)
        before = housekeeping.size_of(self.cache)
        wanted = self._wanted_now()
        self._evict(wanted)
        if self.cache_max_days:
            housekeeping.drop_unused(data, self.cache, wanted.__contains__, self.cache_max_days)
        return max(before - housekeeping.size_of(self.cache), 0), None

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
                self._probe_if_due()
                if self.run_once():
                    idle_since = time.monotonic()
                    continue
                if down:
                    log.info("server reachable again")
                wait, down = self.poll_s, False
            except (httpx.HTTPError, ServerMismatchError) as exc:
                if not down:
                    _say_outage(exc)
                wait, down = min(wait * 2, self.MAX_BACKOFF_S), True
                # A restarted server may not know this agent; one that answered with an error
                # does, and registering again would say nothing new.
                gone = isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code in (
                    401,
                    404,
                )
                if gone or not isinstance(exc, httpx.HTTPStatusError):
                    self.agent_id = None
            if max_idle_s is not None and time.monotonic() - idle_since > max_idle_s:
                return
            time.sleep(wait)
