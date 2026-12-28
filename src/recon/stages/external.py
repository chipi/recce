"""The external programs a stage runs, which stop when the task is no longer this agent's."""

from __future__ import annotations

import contextlib
import contextvars
import json
import logging
import os
import re
import subprocess
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from .memory import StageMemoryError

log = logging.getLogger("recon.stages")

_POLL_S = 0.5
_GRACE_S = 5

# Where a stage's child process notes the containers it starts, for the agent to remove should the
# child be killed before it can (recon.stages.child).
NOTED_IN = "RECCE_STAGE_CONTAINERS"

# Where a stage's child process notes its containers' peak memory, in bytes, for the agent to count.
NOTED_PEAK = "RECCE_STAGE_CONTAINER_PEAK"
# A container has a cgroup of Docker's own, outside the agent's process tree, so it is looked at
# while it runs. Under systemd's cgroup driver and under Docker's own.
_CGROUPS = Path("/sys/fs/cgroup")
_CGROUP_PEAKS = ("system.slice/docker-{}.scope/memory.peak", "docker/{}/memory.peak")
# Which cgroup this process is in (version 2: one line, "0::<path>").
_CGROUP_OF_SELF = Path("/proc/self/cgroup")
# What a stage notes of each step it runs, in its working folder (ADR-0020).
STEPS_FILE = "recce-steps.json"
_MAX_STEPS_BYTES = 64 * 1024
_MAX_STEPS = 32
# In a task's folder, the step folder an earlier attempt left, for the stage to take up (ADR-0023).
RESUME_DIR = "recce-resume"
# A step's mark of completion, beside its output: the start of its name.
DONE_PREFIX = "recce-done-"
_FIRST_SAMPLE_S, _SAMPLE_S = 1.0, 5.0
_UNITS = {"B": 1, "KB": 1000, "MB": 1000**2, "GB": 1000**3, "TB": 1000**4,
          "KIB": 1024, "MIB": 1024**2, "GIB": 1024**3, "TIB": 1024**4}  # fmt: skip

# The kernel's kill as a return code, and as Docker and a shell report it.
_KILLED = (-9, 137)

_stop: contextvars.ContextVar[threading.Event | None] = contextvars.ContextVar("stop", default=None)


class StoppedError(Exception):
    """The task was taken away: cancelled, or its lease lost."""


class ToolMissingError(RuntimeError):
    """A program or image the node registered with is not there: the node's doing, not the
    task's. It looks at its tools again (ADR-0023)."""


class StageKilledError(Exception):
    """Something was killed and nothing says it was for memory: the node's doing, to be tried
    again there (ADR-0020)."""

    peak_bytes = 0


def oom_kills() -> int | None:
    """How many processes of this process's cgroup the kernel has killed for memory
    (`memory.events`); None where that cannot be read (not Linux with cgroup version 2)."""
    with contextlib.suppress(OSError, ValueError):
        for line in _CGROUP_OF_SELF.read_text().splitlines():
            if line.startswith("0::"):
                events = _CGROUPS / line[3:].lstrip("/") / "memory.events"
                for entry in events.read_text().splitlines():
                    name, _, value = entry.partition(" ")
                    if name == "oom_kill":
                        return int(value)
    return None


def counted_a_kill(before: int | None) -> bool:
    """Whether the kernel has killed for memory in this cgroup since `before` was read."""
    after = oom_kills()
    return before is not None and after is not None and after > before


def write_steps(folder: Path, steps: list[dict]) -> None:
    with contextlib.suppress(OSError):
        (folder / STEPS_FILE).write_text(json.dumps(steps))


def read_steps(folder: Path) -> list[dict]:
    """The steps a stage noted, read as something from outside; empty where there are none."""
    path = folder / STEPS_FILE
    with contextlib.suppress(OSError, ValueError, RecursionError):
        if not path.is_symlink() and path.is_file() and path.stat().st_size <= _MAX_STEPS_BYTES:
            said = json.loads(path.read_bytes())
            if isinstance(said, list):
                return [s for s in said[:_MAX_STEPS] if isinstance(s, dict)]
    return []


@contextmanager
def stoppable(stop: threading.Event) -> Iterator[None]:
    """Programs run inside this block are stopped once `stop` is set."""
    token = _stop.set(stop)
    try:
        yield
    finally:
        _stop.reset(token)


def check() -> None:
    stop = _stop.get()
    if stop is not None and stop.is_set():
        raise StoppedError


def held_said(peak_bytes: int) -> str:
    """For a failure's message: what the container was seen to hold."""
    return f"; its container was seen holding {peak_bytes / 1e9:.1f} GB" if peak_bytes else ""


def _docker(args: list[str]) -> str:
    cmd = ["docker", *args]
    wait = 60 if args[0] == "rm" else 30
    return subprocess.run(cmd, capture_output=True, text=True, timeout=wait).stdout  # noqa: S603


def _container_bytes(name: str) -> int:
    """The container's memory: its cgroup's peak where that can be read, else what `docker stats`
    says it holds now. 0: not measured."""
    with contextlib.suppress(OSError, ValueError, subprocess.SubprocessError):
        ident = _docker(["inspect", "--format", "{{.Id}}", name]).strip()
        if re.fullmatch(r"[0-9a-f]{64}", ident):
            for path in _CGROUP_PEAKS:
                with contextlib.suppress(OSError, ValueError):
                    return int((_CGROUPS / path.format(ident)).read_text())
        said = _docker(["stats", "--no-stream", "--format", "{{.MemUsage}}", name])
        if found := re.match(r"\s*([0-9.]+)\s*([A-Za-z]+)", said):
            return int(float(found[1]) * _UNITS.get(found[2].upper(), 0))
    return 0


def _note_peak(held: int) -> None:
    if noted := os.environ.get(NOTED_PEAK):
        with contextlib.suppress(OSError, ValueError):
            path = Path(noted)
            before = int(path.read_text()) if path.is_file() else 0
            path.write_text(str(max(before, held)))


@contextmanager
def _watched(container: str | None) -> Iterator[list[int]]:
    """Looks at the container while the block runs; the one item is its peak in bytes, 0 when not
    measured."""
    peak = [0]
    if not container:
        yield peak
        return
    ended = threading.Event()

    def watch() -> None:
        wait = _FIRST_SAMPLE_S
        while not ended.wait(wait):
            wait = _SAMPLE_S
            if held := _container_bytes(container):
                peak[0] = max(peak[0], held)
                _note_peak(peak[0])

    thread = threading.Thread(target=watch, daemon=True)
    thread.start()
    try:
        yield peak
    finally:
        ended.set()
        thread.join(timeout=5)  # a hung daemon must not hold up a stop


def _verdict(container: str) -> tuple[bool, int | None]:
    """Docker's own word on a container that ended: whether it was killed for memory, and its
    exit code. (False, None) where Docker cannot say."""
    with contextlib.suppress(OSError, ValueError, subprocess.SubprocessError):
        form = "{{.State.OOMKilled}} {{.State.ExitCode}}"
        killed, code = _docker(["inspect", "--format", form, container]).split()
        return killed == "true", int(code)
    return False, None


def _killed(
    program: str, code: int, container: str | None, before: int | None, peak: int
) -> Exception | None:
    """The error for a program that ended badly by a kill; None when it failed by itself."""
    if code == 0:
        return None
    exit_code = None
    if container:
        out_of_memory, exit_code = _verdict(container)
    else:
        out_of_memory = code in _KILLED and counted_a_kill(before)
    if out_of_memory:
        return StageMemoryError(
            f"the system killed {program} (exit {code}): it ran out of memory{held_said(peak)}",
            oom_confirmed=True,
            peak_bytes=peak,
        )
    if code not in _KILLED and exit_code != 137:
        return None
    if container:
        why = (
            "Docker does not say it ran out of memory"
            if exit_code is not None
            else "Docker could not say why"
        )
        said = f"the container of {program} was killed from outside (exit {code}): {why}"
    else:
        said = f"{program} was killed (exit {code}); the cause is not known"
    error = StageKilledError(said + held_said(peak))
    error.peak_bytes = peak
    return error


def run(cmd: list[str], cwd: Path, container: str | None = None) -> subprocess.CompletedProcess:
    """`subprocess.run` with captured text. `container` names the Docker container `cmd` starts
    (without `--rm`: it is asked why it ended, then removed here): stopping only the client would
    leave it running. The result's `peak_bytes` is that container's peak memory, 0 when not
    measured."""
    check()
    if container and (noted := os.environ.get(NOTED_IN)):
        with open(noted, "a") as f:
            f.write(container + "\n")
    before = None if container else oom_kills()
    proc = subprocess.Popen(  # noqa: S603
        cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=cwd
    )
    try:
        with _watched(container) as peak:
            try:
                while True:
                    try:
                        out, err = proc.communicate(timeout=_POLL_S)
                        break
                    except subprocess.TimeoutExpired:
                        check()
            except BaseException:
                _end(proc, container)
                raise
        name, code = Path(cmd[0]).name, proc.returncode
        if error := _killed(name, code, container, before, peak[0]):
            raise error
        done = subprocess.CompletedProcess(cmd, code, out, err)
        done.peak_bytes = peak[0]
        return done
    finally:
        if container:
            with contextlib.suppress(OSError, subprocess.SubprocessError):
                _remove_container(container)


def _remove_container(name: str) -> None:
    _docker(["rm", "-f", name])


def remove_noted(noted: Path) -> None:
    """Remove the containers a killed child had started. The file is the child's: only names of
    the form a stage gives are acted on."""
    with contextlib.suppress(OSError):
        names = noted.read_text(errors="replace").splitlines()[:64]
        for name in names:
            if name.startswith("recce-") and name.replace("-", "").isalnum() and len(name) <= 64:
                with contextlib.suppress(OSError, subprocess.SubprocessError):
                    _remove_container(name)


def _end(proc: subprocess.Popen, container: str | None) -> None:
    for _ in range(3):
        if container:
            _remove_container(container)
        else:
            proc.terminate()
        try:
            proc.communicate(timeout=_GRACE_S)
            break
        except subprocess.TimeoutExpired:
            continue
    else:
        proc.kill()
        proc.communicate()
    # Again: the client may have created the container after the first removal.
    if container:
        _remove_container(container)
