"""The viewing copy of a splat, and of a dense mesh whose pass was stored without one, made when
the Studio is asked for the pass. It is made outside the catalog and only a request puts it in. The
stored datasheet is a record and stays as it was: the served one names the copy."""

from __future__ import annotations

import contextlib
import logging
import os
import shutil
import tempfile
import threading
import time
from collections import Counter
from collections.abc import Iterator
from pathlib import Path

from recon.project import Project
from recon.service import phone_copies
from recon.service.products import MESH_VIEW_FILE, SPLAT_VIEW_FILE

log = logging.getLogger("recon.service")

# A copy takes gigabytes: one at a time in the Studio, a pass being stored included.
ONE = threading.Lock()
_guard = threading.Lock()
_install_lock = threading.Lock()
_storing: Counter[str] = Counter()
# By the full file, its size and time. A failed one stays, so that it is not tried at every opening.
_making: dict[tuple[str, int, int], _Making] = {}


@contextlib.contextmanager
def storing(project: Project) -> Iterator[None]:
    """While a pass of `project` is stored no copy runs, of its meshes or another project's:
    the pass needs `ONE`. A copy under way is stopped and made again when next asked for."""
    key = str(project.path)
    with _guard:
        _storing[key] += 1
        for job in _making.values():
            if not job.done.is_set():
                job.stop.set()
    try:
        yield
    finally:
        with _guard:
            _storing[key] -= 1


class _Making:
    def __init__(self, full: Path) -> None:
        self.full = full
        self.stop = threading.Event()
        self.work = Path(
            tempfile.mkdtemp(
                prefix=f"{phone_copies._STAGING}{os.getpid()}-", dir=phone_copies._staging_base()
            )
        )
        self.made = self.work / f"view{full.suffix}"
        self.failed = False
        self.done = threading.Event()
        threading.Thread(target=self._run, name="view-copy", daemon=True).start()

    def _run(self) -> None:
        try:
            while not self.stop.is_set():
                with ONE:
                    with _guard:
                        free = not any(_storing.values())
                    if free and not self.stop.is_set():
                        splat = self.full.suffix == ".ply"
                        make = phone_copies.view_splat if splat else phone_copies.view_mesh
                        made = make(self.full, self.made, self.stop)
                        self.failed = not made and not self.stop.is_set()
                        return
                time.sleep(0.2)
        except Exception:  # the makers raise nothing; a waiter is not left waiting all the same
            log.warning("no viewing copy of %s", self.full.name, exc_info=True)
            self.failed = True
        finally:
            # A stopped job may have been replaced already: nothing would take its copy away.
            if self.stop.is_set() or not self.made.is_file():
                shutil.rmtree(self.work, ignore_errors=True)
            self.done.set()


def _light(full: Path, size: int) -> bool:
    """Whether the maker would leave the file as it is."""
    if full.suffix == ".ply":
        return size <= phone_copies.splat_bytes()
    try:
        return size <= phone_copies.VIEW_BYTES and (
            phone_copies._glb_faces(full) <= phone_copies.VIEW_FACES
        )
    except Exception:  # not readable: `view_mesh` says so
        return False


def _install(project: Project, job: _Making, view: Path) -> bool:
    with _install_lock:
        if view.is_file():
            return True
        if not job.made.is_file() or not project.layout.available("results", write=True):
            return False
        part = view.with_name(view.name + ".part")
        try:
            with job.made.open("rb") as src, part.open("wb") as dst:
                shutil.copyfileobj(src, dst)
                dst.flush()
                os.fsync(dst.fileno())
            os.replace(part, view)
        except OSError:  # the disk, not the copy: it is kept and put in at a later opening
            log.warning("%s: a viewing copy was not put in", project.id, exc_info=True)
            with contextlib.suppress(OSError):
                part.unlink(missing_ok=True)
            return False
        finally:
            if view.is_file():
                shutil.rmtree(job.work, ignore_errors=True)
        return True


def _copy(project: Project, full: Path, view: Path) -> tuple[bool, _Making | None]:
    """Whether `view` is there to be named, and the job still making it."""
    if view.is_file():
        return True, None
    was = full.stat()
    key = (str(full), was.st_size, was.st_mtime_ns)
    with _guard:
        job = _making.get(key)
        if job is None or (job.stop.is_set() and not job.failed and not job.made.is_file()):
            if not project.layout.available("results", write=True) or _light(full, was.st_size):
                return False, None
            job = _making[key] = _Making(full)
    if not job.done.is_set():
        return False, job
    if job.failed or _install(project, job, view):
        return not job.failed, None
    if not job.failed and not job.made.is_file():
        with _guard:  # the copy that was made and put in is gone since: made again
            _making.pop(key, None)
    return False, None


def offer(project: Project, rec: Path, sheet: dict) -> None:
    """Name the viewing copies of `rec`'s dense mesh and splat in the datasheet about to be served,
    or start making them and say so (`view_making`). Never raises."""
    products = [p for p in sheet.get("products") or [] if isinstance(p, dict)]
    for kind, name, view_name in (
        ("mesh_dense", "mesh_dense.glb", MESH_VIEW_FILE),
        ("splat", "splat.ply", SPLAT_VIEW_FILE),
    ):
        found = next((p for p in products if p.get("kind") == kind and p.get("path")), None)
        if found is None or found.get("view_path"):
            continue
        # A pass without depth lists its dense mesh as its mesh too.
        shown = [found] + [p for p in products if p.get("same_as") == kind]
        try:
            full = rec / "products" / name
            view = rec / "products" / view_name
            if not full.is_file():
                continue
            there, making = _copy(project, full, view)
            if making is not None:
                said = {"view_making": True}
            elif there:
                said = {
                    "view_file": f"products/{view_name}",
                    "view_path": project.layout.logical(view),
                }
            else:
                continue
            for product in shown:
                product.update(said, bytes=full.stat().st_size)
        except Exception:  # the datasheet is served without the copy
            log.warning("%s: no viewing copy was offered", project.id, exc_info=True)
