"""A stage in its own short-lived process, under a time and a memory limit (RFC-0022 §8), so that
an input that is hostile or too large ends the stage and not the agent.

`run` is the agent's side; `python -m recon.stages.child <spec.json>` is the stage's. The child is
told to stop, and learns that its parent is gone, over its stdin.
"""

from __future__ import annotations

import contextlib
import ctypes
import importlib
import json
import logging
import os
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path

from . import STAGES, external
from .memory import StageMemoryError

log = logging.getLogger("recon.stages.child")

_POLL_S = 0.5
# For the stage to remove what a kill of its processes would leave running: its containers.
_GRACE_S = 20.0
_SPEC = "recce-child-spec.json"
_RESULT = "recce-child-result.json"
CONTAINERS = "recce-child-containers"
CONTAINER_PEAK = "recce-child-container-peak"
_MAX_RESULT_BYTES = 1 << 20
_MAX_ERROR_CHARS = 4000


class StageError(Exception):
    """The stage failed; the text is "<Type>: <message>" of what it raised."""


class StageTimeoutError(Exception):
    """The stage ran past its time limit."""


# processes


def _processes() -> dict[int, tuple[int, int, int]]:
    """Every process as pid -> (parent, group, resident bytes); empty where it cannot be read."""
    found: dict[int, tuple[int, int, int]] = {}
    if sys.platform == "linux":
        page = os.sysconf("SC_PAGE_SIZE")
        for entry in os.scandir("/proc"):
            if not entry.name.isdigit():
                continue
            try:
                stat = Path(entry.path, "stat").read_bytes()
            except OSError:  # gone since it was listed
                continue
            # The name is in parentheses and may hold spaces: the fields follow the last one.
            fields = stat.rpartition(b")")[2].split()
            found[int(entry.name)] = (int(fields[1]), int(fields[2]), int(fields[21]) * page)
    elif sys.platform != "win32":
        try:
            out = subprocess.run(
                ["/bin/ps", "-o", "pid=,ppid=,pgid=,rss=", "-A"],
                capture_output=True,
                text=True,
                timeout=30,
            ).stdout
        except (OSError, subprocess.TimeoutExpired):
            return found
        for line in out.splitlines():
            pid, ppid, pgid, kib = (int(x) for x in line.split())
            found[pid] = (ppid, pgid, kib * 1024)
    return found


def _tree(root: int, processes: dict[int, tuple[int, int, int]]) -> set[int]:
    """`root`, its group and its descendants."""
    children: dict[int, list[int]] = {}
    for pid, (ppid, _, _) in processes.items():
        children.setdefault(ppid, []).append(pid)
    found = {pid for pid, (_, group, _) in processes.items() if group == root or pid == root}
    todo = list(found)
    while todo:
        for pid in children.get(todo.pop(), ()):
            if pid not in found:
                found.add(pid)
                todo.append(pid)
    return found


# proc_pid_rusage's second layout: a 16-byte uuid, then 64-bit counters, of which the eighth is
# the physical footprint: what the process costs the machine, its compressed and swapped pages
# included, which the resident size leaves out (M8 of the first closing review).
_RUSAGE_INFO_V2 = 2
_FOOTPRINT_AT = 16 + 7 * 8
_RUSAGE_BYTES = 16 + 18 * 8
# kern.memorystatus_vm_pressure_level: 1 normal, 2 warning, 4 critical.
_CRITICAL = 4
# Under that pressure, a stage holding more than this is stopped.
_PRESSED_STOPS_BYTES = 300_000_000


def footprint(pid: int) -> int:
    """macOS: the process's physical footprint; 0 where it cannot be read."""
    buffer = ctypes.create_string_buffer(_RUSAGE_BYTES)
    try:
        failed = ctypes.CDLL(None).proc_pid_rusage(int(pid), _RUSAGE_INFO_V2, buffer)
    except (OSError, AttributeError):
        return 0
    if failed:
        return 0
    return int.from_bytes(buffer.raw[_FOOTPRINT_AT : _FOOTPRINT_AT + 8], sys.byteorder)


def pressure_level() -> int:
    """macOS: how short of memory the whole machine is; 0 where it cannot be read."""
    value, size = ctypes.c_int(0), ctypes.c_size_t(4)
    try:
        failed = ctypes.CDLL(None).sysctlbyname(
            b"kern.memorystatus_vm_pressure_level",
            ctypes.byref(value),
            ctypes.byref(size),
            None,
            ctypes.c_size_t(0),
        )
    except (OSError, AttributeError):
        return 0
    return 0 if failed else value.value


def _held(pid: int, processes: dict[int, tuple[int, int, int]]) -> int:
    """What a process holds: on a Mac its footprint, elsewhere its resident size (/proc's rss;
    a Linux node's service also has a cgroup limit)."""
    resident = processes.get(pid, (0, 0, 0))[2]
    if sys.platform != "darwin":
        return resident
    return footprint(pid) or resident


def own_resident_bytes() -> int:
    """This process's memory now, by the same measure as a stage's; 0 where it cannot be read."""
    return _held(os.getpid(), _processes())


def _kill_tree(proc: subprocess.Popen) -> None:
    if sys.platform == "win32":  # no process groups to signal: the child alone
        proc.kill()
    else:
        # Listed before the kill: a descendant in a session of its own is found by its parent.
        pids = _tree(proc.pid, _processes()) if proc.poll() is None else set()
        with contextlib.suppress(OSError):
            os.killpg(proc.pid, signal.SIGKILL)
        for pid in pids:
            with contextlib.suppress(OSError):
                os.kill(pid, signal.SIGKILL)
    proc.wait()


def _stop_child(proc: subprocess.Popen) -> None:
    """Ask first when the stage has programs running, then kill whatever is left."""
    if len(_tree(proc.pid, _processes())) > 1:
        with contextlib.suppress(OSError):
            proc.stdin.write(b"stop\n")
            proc.stdin.flush()
        with contextlib.suppress(subprocess.TimeoutExpired):
            proc.wait(timeout=_GRACE_S)
    _kill_tree(proc)


# the agent's side


def _environment(allowed_gb: float | None, noted: Path, peak: Path | None = None) -> dict[str, str]:
    """The agent's, without what names or holds its token."""
    env = {
        k: v
        for k, v in os.environ.items()
        if not (k.startswith("RECCE_") and ("TOKEN" in k or k == "RECCE_AGENT_CONFIG"))
    }
    env[external.NOTED_IN] = str(noted)
    if peak is not None:
        env[external.NOTED_PEAK] = str(peak)
    if allowed_gb is not None:
        env["RECCE_STAGE_ALLOWED_GB"] = f"{allowed_gb:.3f}"
    if allowed_gb is not None and "RECCE_MAX_MEMORY_GB" in env:
        env["RECCE_MAX_MEMORY_GB"] = f"{allowed_gb:.3f}"
    if sys.platform == "darwin":
        # macOS keeps large freed blocks for the process and counts them as held. Guided matching of
        # 40 photographs on 5 threads, 2026-12-29: 24.3 GB (stopped), without the cache 14.4 GB.
        env["MallocLargeCache"] = "0"
    return env


def run(
    stage_name: str,
    inputs: dict[str, Path],
    params: dict,
    workdir: Path,
    *,
    memory_gb: float | None,
    time_s: float,
    stop: threading.Event | None = None,
    allowed_gb: float | None = None,
    entry: str | None = None,
    measured: Callable[[int], None] | None = None,
) -> dict[str, Path]:
    """The stage's outputs, by name. `memory_gb` bounds the memory (`_held`) of the child and all
    it starts; `allowed_gb` is what the stage is told it may size itself to. `entry`
    (`module:function`, instead of the registered one) is for tests and the Studio's own fixed
    callers: never from a task. `measured` is given the those bytes at each look, its containers'
    peak added (recon.stages.external); the limit does not count the containers."""
    spec = workdir / _SPEC
    before = external.oom_kills()
    result = workdir / _RESULT
    result.unlink(missing_ok=True)
    noted = workdir / CONTAINERS
    noted.unlink(missing_ok=True)
    peak = workdir / CONTAINER_PEAK
    peak.unlink(missing_ok=True)
    spec.write_text(
        json.dumps(
            {
                "stage": stage_name,
                "inputs": {name: str(path) for name, path in inputs.items()},
                "params": params,
                "workdir": str(workdir),
                "entry": entry,
            }
        )
    )
    proc = subprocess.Popen(  # noqa: S603 - this interpreter, a fixed module, no shell
        # -P: nothing is imported from the directory the agent happens to be in.
        [sys.executable, "-P", "-m", "recon.stages.child", str(spec)],
        stdin=subprocess.PIPE,
        env=_environment(allowed_gb, noted, peak),
        start_new_session=True,
        # Windows: behind the person's programs, as the service file has it elsewhere. 0 there.
        creationflags=getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0),
    )
    try:
        _watch(proc, memory_gb, time_s, stop, measured, peak)
    finally:
        _kill_tree(proc)  # also what the stage left running
        if proc.returncode != 0:  # it may not have removed its containers itself
            external.remove_noted(noted)
        with contextlib.suppress(OSError):
            proc.stdin.close()
    killed_for_memory = proc.returncode == -9 and external.counted_a_kill(before)
    return _outcome(proc.returncode, result, killed_for_memory, _bytes(memory_gb))


def _bytes(gb: float | None) -> int | None:
    return None if gb is None else int(gb * 1e9)


class _Gauge:
    """One stage's memory, looked at while it runs."""

    def __init__(self) -> None:
        self.unmeasured = False
        self.pressed = 0  # looks in a row at which the machine was critically short of memory
        self.used = 0  # bytes at the last look

    def look(
        self,
        proc: subprocess.Popen,
        memory_gb: float | None,
        measured: Callable[[int], None] | None,
        peak: Path | None = None,
    ) -> None:
        """Raises after ending a stage that holds more than it may."""
        processes = _processes()
        used = sum(_held(p, processes) for p in _tree(proc.pid, processes) if p in processes)
        self.used = used
        if measured is not None:
            measured(used + _noted_bytes(peak))
        if memory_gb is not None and (why := self._over(used, memory_gb)):
            _kill_tree(proc)
            raise StageMemoryError(why, limit_bytes=_bytes(memory_gb), oom_confirmed=True)
        if not processes and not self.unmeasured:
            self.unmeasured = True
            log.warning("process memory cannot be read here: the stage has no memory limit")

    def _over(self, used: int, memory_gb: float) -> str | None:
        if used > memory_gb * 1e9:
            return (
                f"the stage used {used / 1e9:.2f} GB and may use {memory_gb:.2f} GB here:"
                " it was stopped"
            )
        if sys.platform == "darwin":
            self.pressed = self.pressed + 1 if pressure_level() >= _CRITICAL else 0
            # Two looks, and only a stage that holds much: it is not every process's fault.
            if self.pressed >= 2 and used > _PRESSED_STOPS_BYTES:
                return (
                    "the Mac was critically short of memory while the stage held"
                    f" {used / 1e9:.2f} GB: it was stopped"
                )
        return None


def _noted_bytes(noted: Path | None) -> int:
    """What the child noted of its containers' memory, read as something from outside; 0: none."""
    if noted is None or noted.is_symlink() or not noted.is_file():
        return 0
    with contextlib.suppress(OSError, ValueError):
        said = noted.read_text()[:20].strip()
        return int(said) if said.isdigit() else 0
    return 0


def _watch(
    proc: subprocess.Popen,
    memory_gb: float | None,
    time_s: float,
    stop: threading.Event | None,
    measured: Callable[[int], None] | None = None,
    peak: Path | None = None,
) -> None:
    """Until the child ends by itself; raises after ending one that may not go on."""
    deadline = time.monotonic() + time_s
    gauge = _Gauge()
    try:
        while proc.poll() is None:
            if stop is not None and stop.is_set():
                _stop_child(proc)
                break
            if time.monotonic() >= deadline:
                _stop_child(proc)
                raise StageTimeoutError(
                    f"the stage ran past its limit of {time_s:g} s and was stopped"
                )
            if memory_gb is not None or measured is not None:
                gauge.look(proc, memory_gb, measured, peak)
            with contextlib.suppress(subprocess.TimeoutExpired):
                proc.wait(timeout=_POLL_S)
        if stop is not None and stop.is_set():
            raise external.StoppedError
    finally:  # a container's last look may come after the child's
        if measured is not None and (held := _noted_bytes(peak)):
            measured(gauge.used + held)


def _said(result: Path) -> dict:
    """The child's result file, read as something from outside."""
    # Not a link or a pipe: reading a pipe would hold the agent for ever.
    if result.is_symlink() or not result.is_file():
        raise ValueError("there is none")
    if result.stat().st_size > _MAX_RESULT_BYTES:
        raise ValueError("it is too large")
    said = json.loads(result.read_bytes())
    if not isinstance(said, dict):
        raise ValueError("it is not an object")
    return said


def _facts(said: object) -> dict:
    """The fields of the child's StageMemoryError, read as something from outside."""
    said = said if isinstance(said, dict) else {}
    number = {
        name: said.get(name)
        for name in ("limit_bytes", "need_gb")
        if type(said.get(name)) in (int, float) and 0 < said[name] < 2**62
    }
    step = said.get("step")
    return number | {
        "step": step[:64] if isinstance(step, str) else None,
        "oom_confirmed": said.get("oom_confirmed") is True,
        "refused_before_start": said.get("refused_before_start") is True,
    }


def _raised(kind: object, error: str, memory: object, limit_bytes: int | None) -> Exception | None:
    """The stage's own error again, where the agent tells it apart from any other."""
    message = error.removeprefix(f"{kind}: ")[:_MAX_ERROR_CHARS]
    if kind == MemoryError.__name__:  # Python's own: an allocation failed
        return StageMemoryError(message, limit_bytes=limit_bytes, oom_confirmed=True)
    if kind == StageMemoryError.__name__:
        return StageMemoryError(message, **_facts(memory))
    if kind == external.StageKilledError.__name__:
        return external.StageKilledError(message)
    if kind == external.ToolMissingError.__name__:
        return external.ToolMissingError(message)
    return None


def _outcome(
    code: int, result: Path, out_of_memory: bool = False, limit_bytes: int | None = None
) -> dict[str, Path]:
    """`out_of_memory`: the kernel counted a kill while the child ran."""
    if code < 0:
        try:
            name = signal.Signals(-code).name
        except ValueError:
            name = str(-code)
        if name == "SIGKILL" and out_of_memory:
            raise StageMemoryError(
                "the system killed the stage (SIGKILL): it ran out of memory",
                limit_bytes=limit_bytes,
                oom_confirmed=True,
            )
        if name == "SIGKILL":
            raise external.StageKilledError(
                "the stage process was killed (SIGKILL); the cause is not known"
            )
        raise StageError(f"the stage process crashed with {name}")
    try:
        said = _said(result)
        if isinstance(error := said.get("error"), str):
            kind = said.get("kind")
            if raised := _raised(kind, error, said.get("memory"), limit_bytes):
                raise raised
            raise StageError(error[:_MAX_ERROR_CHARS])
        outputs = said.get("outputs")
        if not isinstance(outputs, dict) or not all(isinstance(v, str) for v in outputs.values()):
            raise ValueError("it has no outputs by name")
    except (OSError, ValueError, RecursionError) as exc:
        raise StageError(
            f"the stage process ended with code {code} and no usable result: {exc}"
        ) from exc
    if code != 0:
        raise StageError(f"the stage process ended with code {code}")
    return {name: Path(path) for name, path in outputs.items()}


# the stage's side


def _listen(control: int, stop: threading.Event) -> None:
    while os.read(control, 64):
        stop.set()
    # The pipe closed: the agent is gone, and nobody else will end this process.
    stop.set()
    time.sleep(_GRACE_S)
    if sys.platform != "win32" and os.getpgrp() == os.getpid():
        os.killpg(os.getpid(), signal.SIGKILL)
        # On macOS the signal to oneself may arrive after the next line.
        time.sleep(_GRACE_S)
    os._exit(1)


def main(argv: list[str]) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    spec = json.loads(Path(argv[0]).read_text())
    workdir = Path(spec["workdir"])
    stop = threading.Event()
    # The programs the stage starts must not share the pipe.
    control = os.dup(0)
    null = os.open(os.devnull, os.O_RDONLY)
    os.dup2(null, 0)
    os.close(null)
    threading.Thread(target=_listen, args=(control, stop), daemon=True).start()
    # Out of memory, the kernel takes this process and what it starts before the agent.
    with contextlib.suppress(OSError):
        Path("/proc/self/oom_score_adj").write_text("1000")
    try:
        if entry := spec.get("entry"):
            module, _, name = entry.partition(":")
            fn = getattr(importlib.import_module(module), name)
        else:
            fn = STAGES[spec["stage"]].fn
        inputs = {name: Path(path) for name, path in spec["inputs"].items()}
        with external.stoppable(stop):
            produced = fn(inputs, spec["params"], workdir)
        said, code = {"outputs": {name: str(path) for name, path in produced.items()}}, 0
    except Exception as exc:
        log.exception("stage %s failed", spec.get("stage"))
        kind = type(exc).__name__
        said, code = {"error": f"{kind}: {exc}"[:_MAX_ERROR_CHARS], "kind": kind}, 1
        if isinstance(exc, StageMemoryError):
            said["memory"] = exc.facts()
    part = workdir / f"{_RESULT}.part"
    part.write_text(json.dumps(said))
    os.replace(part, workdir / _RESULT)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
