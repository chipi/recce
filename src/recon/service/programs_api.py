"""The programs a person may download in the app, and what this computer can then make (ADR-0044).

Only a Studio that runs its own server and node downloads anything (ADR-0043), and only when its
own window asks: the routes are the owner's, from this computer.
"""

from __future__ import annotations

import logging
import math
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from fastapi import APIRouter, Depends, HTTPException, Request

from recon import local, tools
from recon.service import products, servers
from recon.service.fullpass import ServerError, job_products, pass_size
from recon.service.import_api import is_local
from recon.service.stopping import PROGRAMS_S as CLOSE_S
from recon.stages import STAGES

if TYPE_CHECKING:
    from recon.service.servers_api import Links

log = logging.getLogger("recon.service")

# What the list and the installer are given; a stand-in for the makers replaces it.
SOURCE: dict = {"programs": None, "platform": None, "transport": None}

STAGE = {"openmvs": "mesh/openmvs", "brush": "splat/brush"}
_PRODUCT = {"mesh_dense": "openmvs", "splat": "brush"}
_PURPOSE = {
    "openmvs": "It builds the surface of a model from photographs.",
    "brush": "It makes a splat, a model that looks like the photographs.",
}
# A node is restarted to find a new program, and registers within seconds.
READY_S = 60.0
_SAY_EVERY_S = 0.25
_LIVE = ("idle", "busy")
_WHAT = {
    "sfm/colmap": "the camera solve",
    "mesh/openmvs": "the dense mesh",
    "splat/brush": "the splat",
}

NO_SPLATS = (
    "This computer cannot make splats: that takes an Apple silicon Mac or an NVIDIA graphics card."
)
NOT_LOOKED_AT = "Recce does not know yet whether this computer can make splats."
NOT_IN_APP = "Recce downloads programs only in the Recce app: this Studio was started without it."
NOT_HERE = "Programs are downloaded only from the computer Recce runs on: open Recce there."
GETTING_READY = "This computer is still getting ready to make models. Try again in a moment."
STILL_WORKING = (
    "{title} is installed. Recce uses it once the model it is working on is done: start this one"
    " then."
)
OPEN_ON_COMPUTER = (
    "This model needs {titles} first. Open Recce on the computer and start it there: it asks"
    " before it downloads anything."
)
IN_USE = "A model is being made on this computer: remove the program when that is done."
PASSES_UNKNOWN = (
    "Recce cannot tell just now whether a model is being made on this computer: try again in a"
    " moment."
)
STILL_DOWNLOADING = "It is being downloaded: cancel that first."
_FINAL = (
    tools.NotOfferedError,
    tools.DamagedListError,
    tools.FileGoneError,
    tools.BadArchiveError,
    tools.UntrustedAddressError,
)


def _listed() -> dict:
    return {k: v for k, v in SOURCE.items() if k != "transport"}


def _nodes(view: dict | None) -> list[dict]:
    return [n for n in (view or {}).get("nodes", ()) if n.get("state") in _LIVE]


def _memory(nodes: list[dict]) -> float | None:
    found = [n["memory_gb"] for n in nodes if n.get("memory_gb") is not None]
    return max(found) if found else None


def _unsuitable(name: str, nodes: list[dict]) -> str | None:
    """Why the node here could not run the program; None where it could or nothing is known."""
    wanted = set(STAGES[STAGE[name]].backends)
    if "cpu" in wanted or any(wanted & set(n.get("backends") or ()) for n in nodes):
        return None
    return NO_SPLATS if nodes else NOT_LOOKED_AT


def _too_little(nodes: list[dict]) -> str:
    """Before the download: the smallest dense mesh there is does not fit (ADR-0039)."""
    have = _memory(nodes)
    need = STAGES[STAGE["openmvs"]].least_gb(1)
    if have is None or need <= have:
        return ""
    return (
        f"This computer gives a model {have:g} GB of memory and a dense mesh needs at least"
        f" {math.ceil(need)} GB, so photographs alone do not make a surface here. The cameras, the"
        " preview, export and models from a phone's depth still work."
    )


def _situation(home: Path, nodes: list[dict]) -> dict[str, tuple[str, str]]:
    """Per program: "installed", "download", "unsuitable" or "unavailable", and why."""
    found = {}
    for name, one in tools.state(home, **_listed()).items():
        if name not in STAGE:
            continue
        if why := _unsuitable(name, nodes):
            found[name] = ("unsuitable", why)
        elif one.installed:
            found[name] = ("installed", "")
        elif one.offered:
            found[name] = ("download", "")
        else:
            found[name] = ("unavailable", one.note)
    return found


def for_nodes(home: Path, rows: list[dict]) -> dict:
    """What `GET /nodes` adds where this Studio computes: what a download would let the node of
    this computer run."""
    if local.active(home) is None:
        return {}
    server_id = local.link.read(home).get("server_id")
    nodes = _nodes(next((r for r in rows if r["id"] == server_id), None))
    return {
        "programs": {
            STAGE[name]: {"program": name, "state": state, "why": why}
            for name, (state, why) in _situation(home, nodes).items()
        }
    }


def _size_of(folder: Path) -> int:
    try:
        return sum(f.stat().st_size for f in folder.rglob("*") if f.is_file())
    except OSError:
        return 0


@dataclass
class _Job:
    phase: str = "downloading"  # then checking, installing, starting
    done: int = 0
    total: int = 0
    error: dict | None = None
    running: bool = True
    cancel: threading.Event = field(default_factory=threading.Event)
    thread: threading.Thread | None = None


class Programs:
    def __init__(self, home: Path, links: Links, publish: Callable[[str, str, dict], None]) -> None:
        self.home, self.links, self._publish = home, links, publish
        self._lock = threading.Lock()
        self._jobs: dict[str, _Job] = {}
        self._closing = False

    # what the node of this computer says

    def _is_here(self, link: dict) -> bool:
        return local.active(self.home) is not None and local.link.is_local(self.home, link)

    def _view(self) -> dict | None:
        server_id = local.link.read(self.home).get("server_id")
        entry = servers.get(self.home, server_id) if server_id else None
        if entry is None:
            return None
        row = self.links.nodes_of(entry)
        return row if row["reachable"] else None

    def as_if_installed(self, link: dict, view: dict | None) -> dict | None:
        """The server's nodes as they would be with every program this computer can have, so
        that what only waits for a download is not refused as impossible."""
        if view is None or not self._is_here(link):
            return view
        extra = [
            STAGE[name]
            for name, (state, _) in _situation(self.home, _nodes(view)).items()
            if state in ("installed", "download")
        ]
        return view | {
            "nodes": [
                n | {"stages": sorted({*n.get("stages", ()), *extra})}
                if n.get("state") in _LIVE
                else n
                for n in view.get("nodes", ())
            ]
        }

    # before a pass is sent

    def require(
        self,
        link: dict,
        project,
        wanted: list[str],
        params: dict,
        *,
        here: bool,
        extras_may_go: bool,
        adding: bool,
    ) -> None:
        """409 when the pass goes to this computer and needs a program that is not there.
        `here`: the person at this computer asked, and can be asked to download it."""
        if not self._is_here(link):
            return
        has_depth = any(p["depth_file"] for p in project.photos())
        try:
            size = pass_size(project, params.get("working_size"))
        except ServerError:
            return  # said by the check of what fits
        view = self._view()
        nodes = _nodes(view)
        wanted = job_products(wanted, has_depth)
        if extras_may_go:
            as_if = self.as_if_installed(link, view) or {"nodes": []}
            wanted = products.leave_out(wanted, params, as_if, size)[0]
        names = [name for product, name in _PRODUCT.items() if product in wanted]
        missing = [n for n in names if not products.offered(view or {}, STAGE[n])]
        if not missing:
            return
        if not nodes:
            raise HTTPException(409, GETTING_READY)
        states = _situation(self.home, nodes)
        listed = tools.state(self.home, **_listed())
        for name in missing:
            state, why = states[name]
            if state in ("unsuitable", "unavailable"):
                raise HTTPException(409, why)
            if state == "installed":
                busy = any(n["state"] == "busy" for n in nodes)
                said = STILL_WORKING.format(title=listed[name].title) if busy else GETTING_READY
                raise HTTPException(409, said)
        self._check_memory(nodes, missing, params, size, has_depth, adding)
        if not here:
            titles = " and ".join(listed[n].title for n in missing)
            raise HTTPException(409, OPEN_ON_COMPUTER.format(titles=titles))
        needed = [self._offer(listed[n]) for n in missing]
        titles = " and ".join(p["title"] for p in needed)
        raise HTTPException(
            409,
            {
                "code": "programs_needed",
                "message": f"This model needs {titles}, which this computer does not have yet.",
                "programs": needed,
            },
        )

    def _check_memory(
        self,
        nodes: list[dict],
        missing: list[str],
        params: dict,
        size: tuple[int, int, int],
        has_depth: bool,
        adding: bool,
    ) -> None:
        """Before a download: no program makes a model this computer has not the memory for."""
        have = _memory(nodes)
        if have is None:
            return
        for stage in ["sfm/colmap", *(STAGE[n] for n in missing)]:
            need = products.need_gb(stage, size, params)
            if need <= have:
                continue
            what = _WHAT[stage]
            said = (
                f"This computer does not have enough memory for this model: {what} needs about"
                f" {math.ceil(need)} GB for {size[0]} photographs, and it has {have:g} GB for a"
                " model."
            )
            cameras = products.need_gb("sfm/colmap", size, params) <= have
            if stage != "sfm/colmap" and cameras and not has_depth and not adding:
                said += " The cameras alone fit: run them with the workflow Cameras only."
            raise HTTPException(409, said + " The photographs, the preview and export still work.")

    # the downloads

    def _offer(self, one: tools.ProgramState) -> dict:
        return {
            "name": one.name,
            "title": one.title,
            "purpose": _PURPOSE[one.name],
            "version": one.version,
            "licence": one.licence,
            "page": one.page,
            "size": one.size,
        }

    def view(self) -> dict:
        nodes = _nodes(self._view())
        states = tools.state(self.home, **_listed())
        situation = _situation(self.home, nodes)
        found = []
        for name, (state, why) in situation.items():
            one = states[name]
            job = self._jobs.get(name)
            found.append(
                self._offer(one)
                | {
                    "state": state,
                    "note": why,
                    "warning": _too_little(nodes) if name == "openmvs" else "",
                    "unpacked_size": one.unpacked_size,
                    "installed": one.installed,
                    "partial": one.partial,
                    "older": [
                        {
                            "version": v,
                            "size": _size_of(self.home / "tools" / name / v),
                        }
                        for v in one.others
                    ],
                    "download": self._progress(job) if job and job.running else None,
                    "error": job.error if job and not job.running else None,
                }
            )
        return {"programs": found}

    @staticmethod
    def _progress(job: _Job) -> dict:
        return {"phase": job.phase, "done": job.done, "total": job.total}

    def downloading(self) -> list[str]:
        """The titles of the programs being fetched now."""
        with self._lock:
            names = [n for n, j in self._jobs.items() if j.running and j.phase != "starting"]
        if not names:
            return []
        listed = tools.state(self.home, **_listed())
        return [listed[n].title for n in names]

    def _known(self, name: str) -> tools.ProgramState:
        found = tools.state(self.home, **_listed()).get(name)
        if found is None or name not in STAGE:
            raise HTTPException(404, "no such program")
        return found

    def start(self, name: str) -> None:
        one = self._known(name)
        state, why = _situation(self.home, _nodes(self._view()))[name]
        if state in ("unsuitable", "unavailable"):
            raise HTTPException(409, why)
        with self._lock:
            if self._closing or ((job := self._jobs.get(name)) and job.running):
                return
            if one.installed:
                self._jobs.pop(name, None)
                return
            job = self._jobs[name] = _Job(total=one.size)
            job.thread = threading.Thread(
                target=self._run, args=(name, job), name=f"download-{name}", daemon=True
            )
            job.thread.start()

    def cancel(self, name: str) -> None:
        self._known(name)
        with self._lock:
            job = self._jobs.get(name)
            if job is None:
                return
            job.cancel.set()
            if not job.running:
                del self._jobs[name]

    def remove(self, name: str) -> None:
        self._known(name)
        with self._lock:
            if (job := self._jobs.get(name)) and job.running and job.phase != "starting":
                raise HTTPException(409, STILL_DOWNLOADING)
        if compute := local.active(self.home):
            running = compute.passes()
            if running is None:
                raise HTTPException(409, PASSES_UNKNOWN)
            if running:
                raise HTTPException(409, IN_USE)
        try:
            tools.remove(name, self.home)
        except tools.ProgramError as exc:
            log.warning("%s was not removed: %s", name, exc.detail)
            raise HTTPException(409, str(exc)) from exc
        with self._lock:
            self._jobs.pop(name, None)
        local.programs_changed()

    def close(self) -> None:
        with self._lock:
            self._closing = True
            jobs = list(self._jobs.values())
        for job in jobs:
            job.cancel.set()
        deadline = time.monotonic() + CLOSE_S
        for job in jobs:
            if job.thread:
                job.thread.join(max(deadline - time.monotonic(), 0))

    def _say(self, name: str, job: _Job, state: str) -> None:
        said = {"name": name, "state": state} | self._progress(job)
        self._publish("studio", "program", said | ({"error": job.error} if job.error else {}))

    def _run(self, name: str, job: _Job) -> None:
        said_at = 0.0

        def progress(phase: str, done: int, total: int) -> None:
            nonlocal said_at
            turned = phase != job.phase
            job.phase, job.done, job.total = phase, done, total
            now = time.monotonic()
            if turned or done >= total or now - said_at >= _SAY_EVERY_S:
                said_at = now
                self._say(name, job, "running")

        try:
            tools.install(name, self.home, progress, job.cancel, **SOURCE)
            local.programs_changed()
            progress("starting", 0, 0)
            self._wait_for_node(name, job)
        except tools.InstallCancelledError:
            job.running = False
            self._say(name, job, "cancelled")
            with self._lock:
                if self._jobs.get(name) is job:
                    del self._jobs[name]
            return
        except tools.ProgramError as exc:
            log.warning("%s was not installed: %s: %s", name, exc, exc.detail)
            job.error = {"sentence": str(exc), "retry": not isinstance(exc, _FINAL)}
        except Exception:
            log.exception("%s was not installed", name)
            job.error = {"sentence": tools.ProgramError.sentence, "retry": True}
        job.running = False
        self._say(name, job, "failed" if job.error else "done")

    def _wait_for_node(self, name: str, job: _Job) -> None:
        """Until the node offers the stage, so that a pass started next is not refused."""
        deadline = time.monotonic() + READY_S
        while time.monotonic() < deadline and not job.cancel.is_set():
            compute = local.active(self.home)
            if compute is None or compute.status()["state"] not in ("starting", "ready"):
                return
            view = self._view()
            if products.offered(view or {}, STAGE[name]):
                return
            if any(n["state"] == "busy" for n in _nodes(view)):
                return  # it looks again when that task is done
            job.cancel.wait(0.3)


def add_routes(api: APIRouter, programs: Programs, owner: list) -> None:
    def in_the_app(request: Request) -> None:
        if local.active(programs.home) is None:
            raise HTTPException(409, NOT_IN_APP)
        if not is_local(request):
            raise HTTPException(403, NOT_HERE)

    gate = [*owner, Depends(in_the_app)]

    @api.get("/programs", dependencies=gate)
    def listed() -> dict:
        return programs.view()

    @api.post("/programs/{name}/download", dependencies=gate)
    def download(name: str) -> dict:
        programs.start(name)
        return programs.view()

    @api.delete("/programs/{name}/download", dependencies=gate)
    def cancel(name: str) -> dict:
        programs.cancel(name)
        return programs.view()

    @api.delete("/programs/{name}", dependencies=gate)
    def remove(name: str) -> dict:
        programs.remove(name)
        return programs.view()
