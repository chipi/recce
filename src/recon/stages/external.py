"""The external programs a stage runs, which stop when the task is no longer this agent's."""

from __future__ import annotations

import contextlib
import contextvars
import os
import subprocess
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from .memory import StageMemoryError

_POLL_S = 0.5
_GRACE_S = 5

# Where a stage's child process notes the containers it starts, for the agent to remove should the
# child be killed before it can (recon.stages.child).
NOTED_IN = "RECCE_STAGE_CONTAINERS"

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


def run(cmd: list[str], cwd: Path, container: str | None = None) -> subprocess.CompletedProcess:
    """`subprocess.run` with captured text. `container` names the Docker container `cmd` starts:
    stopping only the client would leave it running."""
    check()
    if container and (noted := os.environ.get(NOTED_IN)):
        with open(noted, "a") as f:
            f.write(container + "\n")
    proc = subprocess.Popen(  # noqa: S603
        cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=cwd
    )
    try:
        while True:
            try:
                out, err = proc.communicate(timeout=_POLL_S)
                if proc.returncode in _KILLED:
                    raise StageMemoryError(
                        f"the system killed {Path(cmd[0]).name} (exit {proc.returncode}), most"
                        " likely because the node ran out of memory"
                    )
                return subprocess.CompletedProcess(cmd, proc.returncode, out, err)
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
