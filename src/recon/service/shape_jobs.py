"""Area, volume and section, worked out in a child with a memory limit, one at a time a project.

A job leaves the row saying `working` with this Studio's own mark, and ends it with the figures or
the reason. A row that says `working` and that no job of this Studio stands behind was
interrupted.
"""

from __future__ import annotations

import json
import logging
import secrets
import shutil
import threading
from collections import deque
from pathlib import Path

from recon.project import Project, shapes
from recon.service import phone_copies
from recon.stages import child, external
from recon.stages.memory import StageMemoryError

log = logging.getLogger("recon.service")

# Measured on a mesh of 8.7 million triangles: 1.5 GB and 4 to 11 s.
MEMORY_GB = 6.0
TIME_S = 600.0
ENTRY = "recon.shapes.runner:make"
MOST_POINTS = 12_000  # of a section's outline, kept for drawing
MOST_LINES = 500
_MOST_OUTPUT = 256 << 20
_STOP_WAIT_S = 30.0


class _Job:
    def __init__(self, project: Project, sid: str, key: dict, src: Path, shape: dict) -> None:
        self.project, self.sid, self.key, self.src, self.shape = project, sid, key, src, shape
        self.stop = threading.Event()
        self.code = "interrupted"  # why it was stopped, if it is


class Work:
    def __init__(self) -> None:
        self.owner = secrets.token_hex(8)
        self._lock = threading.Lock()
        self._jobs: dict[tuple[str, str], _Job] = {}
        self._queues: dict[str, deque[_Job]] = {}
        self._threads: list[threading.Thread] = []
        self._closed = False

    def open(self) -> None:
        with self._lock:
            self._closed = False

    def working(self, project: Project, sid: str) -> bool:
        with self._lock:
            return (str(project.path), sid) in self._jobs

    def start(self, project: Project, sid: str, key: dict, src: Path, shape: dict) -> None:
        job = _Job(project, sid, key, src, shape)
        at = (str(project.path), sid)
        with self._lock:
            if self._closed:
                return
            if (held := self._jobs.get(at)) is not None:
                if held.key == key and not held.stop.is_set():
                    return
                held.code = "cancelled"
                held.stop.set()
            self._jobs[at] = job
            shapes.set_result(project, sid, {"state": "working", "key": key, "owner": self.owner})
            queue = self._queues.get(at[0])
            if queue is None:
                queue = self._queues[at[0]] = deque()
                thread = threading.Thread(target=self._run, args=(at[0],), name="shapes")
                thread.daemon = True
                self._threads = [t for t in self._threads if t.is_alive()] + [thread]
                queue.append(job)
                thread.start()
            else:
                queue.append(job)

    def cancel(self, project: Project, sid: str) -> None:
        """Stops the shape's job and says so in its row."""
        with self._lock:
            job = self._jobs.pop((str(project.path), sid), None)
            if job is None:
                return
            job.code = "cancelled"
            job.stop.set()
            _keep(job, {"state": "failed", "key": job.key, "code": "cancelled"})

    def close(self) -> None:
        """The Studio stops: every child is ended and its row says it was interrupted."""
        with self._lock:
            self._closed = True
            for job in self._jobs.values():
                job.stop.set()
            threads = list(self._threads)
        for thread in threads:
            thread.join(_STOP_WAIT_S)

    def _run(self, path: str) -> None:
        while True:
            with self._lock:
                queue = self._queues[path]
                if not queue:
                    del self._queues[path]
                    return
                job = queue.popleft()
            result = _made(job)
            with self._lock:
                at = (path, job.sid)
                if self._jobs.get(at) is job:
                    # Kept before the job is let go of, so no reader finds neither.
                    _keep(job, result)
                    del self._jobs[at]


def _keep(job: _Job, result: dict) -> None:
    try:
        if not job.project.catalog_path.is_file():  # deleted or moved meanwhile
            return
        try:
            shapes.set_result(job.project, job.sid, result)
        except ValueError:
            failed = {"state": "failed", "key": job.key, "code": "failed"}
            shapes.set_result(job.project, job.sid, failed)
    except Exception:  # the row stays `working` with no job: read as interrupted
        log.warning("the result of shape %s was not kept", job.sid, exc_info=True)


def _failed(job: _Job, code: str) -> dict:
    return {"state": "failed", "key": job.key, "code": code}


_WHY = (
    (StageMemoryError, "out_of_memory"),
    (MemoryError, "out_of_memory"),
    (child.StageTimeoutError, "timed_out"),
    (external.StageKilledError, "stopped"),
)


def _why(exc: Exception, job: _Job) -> str:
    if isinstance(exc, external.StoppedError):
        return job.code
    if found := next((code for kind, code in _WHY if isinstance(exc, kind)), None):
        return found
    said = str(exc)
    if "MemoryError" in said:  # numpy's own name for it
        return "out_of_memory"
    return next((c for c in ("bad_mesh", "empty_mesh") if c in said), "failed")


def _made(job: _Job) -> dict:
    if job.stop.is_set():
        return _failed(job, job.code)
    work = None
    try:
        work = phone_copies.work_folder()
        made = child.run(
            "shapes",
            {"src": job.src},
            {"shapes": [job.shape], "size": {}},
            work,
            memory_gb=MEMORY_GB,
            time_s=TIME_S,
            stop=job.stop,
            entry=ENTRY,
        )
        out = made["out"]
        if out.stat().st_size > _MOST_OUTPUT:
            raise ValueError("the answer is too large")
        (found,) = json.loads(out.read_text())
        if "refused" in found:
            return _failed(job, str(found["refused"]))
        return {"state": "done", "key": job.key, "found": _bounded(found)}
    except Exception as exc:
        code = _why(exc, job)
        if code in ("failed", "bad_mesh", "empty_mesh"):
            log.warning("shape %s could not be worked out", job.sid, exc_info=True)
        return _failed(job, code)
    finally:
        if work is not None:
            shutil.rmtree(work, ignore_errors=True)


def _bounded(found: dict) -> dict:
    """A section's outline thinned to what is drawn; the figures were made from the whole."""
    lines = found.get("polylines")
    if lines is None:
        return found
    kept = lines[:MOST_LINES]
    total = sum(len(line) for line in kept)
    step = max(1, -(-total // MOST_POINTS))
    thin = [line[::step] + ([] if (len(line) - 1) % step == 0 else [line[-1]]) for line in kept]
    return found | {
        "polylines": [[[round(c, 6) for c in p] for p in line] for line in thin],
        "closed": found["closed"][:MOST_LINES],
        "capped": step > 1 or len(lines) > MOST_LINES,
    }
