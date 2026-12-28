"""The external programs a stage runs, which stop when the task is no longer this agent's."""

from __future__ import annotations

import contextlib
import contextvars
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
_FIRST_SAMPLE_S, _SAMPLE_S = 1.0, 5.0
_UNITS = {"B": 1, "KB": 1000, "MB": 1000**2, "GB": 1000**3, "TB": 1000**4,
          "KIB": 1024, "MIB": 1024**2, "GIB": 1024**3, "TIB": 1024**4}  # fmt: skip

# The kernel's kill as a return code, and as Docker and a shell report it.
_KILLED = (-9, 137)

_stop: contextvars.ContextVar[threading.Event | None] = contextvars.ContextVar("stop", default=None)


class StoppedError(Exception):
    """The task was taken away: cancelled, or its lease lost."""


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
    return subprocess.run(cmd, capture_output=True, text=True, timeout=30).stdout  # noqa: S603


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


def run(cmd: list[str], cwd: Path, container: str | None = None) -> subprocess.CompletedProcess:
    """`subprocess.run` with captured text. `container` names the Docker container `cmd` starts:
    stopping only the client would leave it running. The result's `peak_bytes` is that
    container's peak memory, 0 when not measured."""
    check()
    if container and (noted := os.environ.get(NOTED_IN)):
        with open(noted, "a") as f:
            f.write(container + "\n")
    proc = subprocess.Popen(  # noqa: S603
        cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=cwd
    )
    with _watched(container) as peak:
        try:
            while True:
                try:
                    out, err = proc.communicate(timeout=_POLL_S)
                    if proc.returncode in _KILLED:
                        raise StageMemoryError(
                            f"the system killed {Path(cmd[0]).name} (exit {proc.returncode}), most"
                            f" likely because the node ran out of memory{held_said(peak[0])}"
                        )
                    done = subprocess.CompletedProcess(cmd, proc.returncode, out, err)
                    done.peak_bytes = peak[0]
                    return done
                except subprocess.TimeoutExpired:
                    check()
        except BaseException:
            _end(proc, container)
            raise


def _remove_container(name: str) -> None:
    subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=60)  # noqa: S603, S607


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
