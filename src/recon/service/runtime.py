"""Per-project runtime: one preview session, fed one photograph at a time.

A session that splits `place` from `match` (ADR-0001) gets three workers: one places photographs
in upload order the moment they arrive, one matches them in the same order and may lag, and one
re-extracts the surface, at most one extraction waiting. Such a session locks itself, so reads go
straight to it (and wait for the match in flight). A session with only `add_photo` runs whole on
the placing worker under this runtime's lock, and reads wait for the photograph in flight.
"""

import json
import logging
import sqlite3
import threading
import time
from collections.abc import Callable
from concurrent.futures import CancelledError, ThreadPoolExecutor
from pathlib import Path

from recon.advice import advise
from recon.gaps.mode import capture_mode
from recon.gaps.reword import reworded
from recon.project import Project, ProjectError, library
from recon.project.layout import LocationError
from recon.project.store import atomic_write
from recon.safe import UnsafeNameError, resolve_within
from recon.service import renditions
from recon.service.events import EventBus
from recon.service.preview_api import PreviewFactory, PreviewLike, empty_snapshot, make_meta

log = logging.getLogger("recon.service")


def split_event(event: dict) -> tuple[str, dict]:
    """A session's Event: `type` plus either a `payload` dict or the payload keys beside it."""
    payload = event.get("payload")
    if isinstance(payload, dict):
        return event["type"], payload
    return event["type"], {k: v for k, v in event.items() if k != "type"}


# The reason a photograph the preview refused is held under; the event's `detail` says why.
PREVIEW_ERROR = "preview_error"


def _say_full_size(rec: Path, product: dict) -> None:
    """What the full detail of a mesh costs to load, said beside its viewing copy."""
    mesh = str(product.get("kind", "")).startswith("mesh")
    if mesh and product.get("view_path") and product.get("path"):
        product["bytes"] = (rec / str(product["file"])).stat().st_size


def _stands_in(mesh: Path, products: list[dict]) -> dict:
    """`same_as` for the mesh of a pass without depth: the datasheet lists no fused mesh, and the
    file is the dense one's (recon.service.fullpass), so a viewer loads the two once. The dense
    mesh's viewing copy is then this one's too."""
    dense = mesh.with_name("mesh_dense.glb")
    listed = next(
        (p for p in products if p.get("kind") == "mesh_dense" and p.get("path")), None
    )  # fmt: skip
    if not listed or mesh.suffix != dense.suffix or mesh.stat().st_size != dense.stat().st_size:
        return {}
    view = {k: listed[k] for k in ("view_file", "view_path", "bytes") if k in listed}
    return {"same_as": "mesh_dense"} | view


class ProjectRuntime:
    def __init__(
        self,
        project: Project,
        factory: PreviewFactory,
        bus: EventBus,
        workflow_record: Callable[[str], dict | None] = lambda _: None,
    ) -> None:
        self.project = project
        self._workflow_record = workflow_record
        self._factory = factory
        self._bus = bus
        self.lock = threading.Lock()
        self.upload_lock = threading.Lock()
        self.import_lock = threading.Lock()
        self.import_stop = threading.Event()  # set: the running import reads no more video
        self._session_lock = threading.Lock()
        self.executor = ThreadPoolExecutor(
            max_workers=1, thread_name_prefix=f"preview-{project.id}"
        )
        self.placer = ThreadPoolExecutor(max_workers=1, thread_name_prefix=f"place-{project.id}")
        self.surfacer = ThreadPoolExecutor(
            max_workers=1, thread_name_prefix=f"surface-{project.id}"
        )
        self._surface_waiting = threading.Event()
        self._surface_timer: threading.Timer | None = None
        self._closed = False
        self._matches_waiting = 0
        self._count_lock = threading.Lock()
        self._session: PreviewLike | None = None
        self._rec_dir: Path | None = None
        self._declared: set[str] = set()
        # (run, photograph) already on its way into the session: replayed or live, never both.
        self._fed: set[tuple[str, str]] = set()
        self._replay: threading.Thread | None = None
        self._replay_checked = False
        self._replay_progress: tuple[int, int] | None = None
        # What the session has said of each photograph: ("placed"|"confirmed"|"held", reason).
        self.states: dict[tuple[str, str], tuple[str, str | None]] = {}
        # Rejected photographs left out when the session was rebuilt, and whether one in it
        # has since been deleted.
        self._excluded: set[tuple[str, str]] = set()
        self.removed = False
        # Runs that ended while older photographs were still being replayed.
        self._ends_waiting: list[str] = []
        # Kept in memory only: a bearer token for a Recce server is not written to the project.
        # (run, photograph) -> what _mark adds to its camera; neither changes once stored.
        self._marks: dict[tuple[str, str], dict] = {}

    def _mark(self, cam: dict) -> None:
        """Say of a camera how its photograph stands: `upright` (not a phone's: its thumbnail
        is already the right way up, whatever the frame) and `turn`, how far that thumbnail is
        turned clockwise from the pixels this camera's intrinsics are in."""
        key = (cam.get("run_id"), cam.get("photo_id"))
        if key not in self._marks:
            photo = self.project.photo(*key) if all(key) else None
            if photo is None:
                return
            mark: dict = {}
            if not renditions.from_phone(photo):
                mark["upright"] = True
                try:
                    path = self.project.stored(key[0], photo["record"].get("file") or "")
                except LocationError:  # asked again when the disk is back
                    cam.update(mark)
                    return
                if path is not None and (turn := renditions.exif_turn(path)):
                    mark["turn"] = turn
            self._marks[key] = mark
        cam.update(self._marks[key])

    def _workflow_mode(self) -> str | None:
        try:
            return capture_mode(self.project, self._workflow_record)
        except (ProjectError, sqlite3.Error, OSError):
            return None

    def _mode(self) -> str:
        return self._workflow_mode() or "phone"

    def advice(self, kind: str | None) -> dict:
        """What to change in the next capture (recon.advice)."""
        try:
            sheet = self.full_datasheet()
        except (LocationError, OSError, ValueError):
            sheet = None
        mode = self._workflow_mode()
        return advise(self.snapshot(), self.gaps(), kind, mode=mode, datasheet=sheet)

    def follow_workflow(self) -> None:
        """The words of the gaps of a run under way, once its first photograph chose the
        workflow."""

        def work() -> None:
            if self._session is not None:
                self._session.capture_mode = self._mode()

        self.placer.submit(work)

    def publish(self, event_type: str, data: dict) -> None:
        self._bus.publish(self.project.id, event_type, data)

    def _ensure_session(self) -> PreviewLike:
        with self._session_lock:
            if self._session is None:
                _, self._rec_dir = self.project.new_reconstruction("preview")
                session = self._factory(self._rec_dir)
                # Every run the project has, so a run open across a restart keeps its convention.
                for run_id in self.project.run_ids():
                    self._declare(session, run_id, self.project.run(run_id)["header"])
                self._session = session
            return self._session

    def _declare(self, session: PreviewLike, run_id: str, header: dict) -> list[dict] | None:
        with self._count_lock:
            if run_id in self._declared:
                return None
            self._declared.add(run_id)
        # The words of its gaps follow the workflow this run is captured under.
        session.capture_mode = self._mode()
        try:
            return session.start_run(run_id, header)
        except Exception:
            log.exception("start_run failed for %s", run_id)
            return None

    def _claim(self, run_id: str, photo_id: str) -> bool:
        with self._count_lock:
            if (run_id, photo_id) in self._fed:
                return False
            self._fed.add((run_id, photo_id))
            return True

    def _rebuild(self) -> None:
        """At the first use of a new session, put the photographs the project already holds back
        into it (a restarted Studio), one at a time, so a capture going on is not made to wait."""
        with self._count_lock:
            if self._replay_checked or self._session is not None:
                return
            try:
                runs = {r: self.project.run(r) for r in self.project.run_ids()}
                photos = self.project.photos()
            except (sqlite3.Error, ProjectError, OSError):
                # The photograph in hand must still go in; the next one tries again.
                log.warning("cannot rebuild the preview of %s", self.project.id, exc_info=True)
                return
            self._excluded = {(p["run"], p["id"]) for p in photos if p["flag"] == library.REJECTED}
            stored = [
                p
                for p in photos
                # Held ones were never in the preview, or failed there.
                if "held" not in p["record"]
                and p["flag"] != library.REJECTED
                and p["record"].get("intrinsics")
                and (p["run"], p["id"]) not in self._fed
            ]
            self._replay_checked = True
            if not stored:
                return
            self._replay_progress = (0, len(stored))
            self._replay = threading.Thread(
                target=self._replay_stored,
                args=(stored, runs),
                name=f"rebuild-{self.project.id}",
                daemon=True,
            )
            self._replay.start()

    def _replay_stored(self, stored: list[dict], runs: dict[str, dict]) -> None:
        total = len(stored)
        try:
            for done, photo in enumerate(stored, 1):
                if self._closed:
                    return
                run_id, photo_id = photo["run"], photo["id"]
                if self._claim(run_id, photo_id):
                    # Checked, then given as the Studio names it: the folder is read off it.
                    if self.project.stored(run_id, f"images/{photo_id}") is not None:
                        path = self.project.originals_dir(run_id) / "images" / photo_id
                        convention = runs[run_id]["pose_convention"]
                        self._feed(path, photo["record"], run_id, convention).result()
                self._replay_progress = (done, total)
                self.publish("preview_rebuild", {"done": done, "total": total})
        except (Exception, CancelledError):  # shutting down, or a catalog that went away
            log.warning("rebuilding the preview of %s stopped", self.project.id, exc_info=True)
        finally:
            with self._count_lock:
                self._replay_progress = None
                waiting, self._ends_waiting = self._ends_waiting, []
            try:
                for run_id in waiting:
                    self._end(run_id)
            except RuntimeError:  # shut down meanwhile
                pass

    @property
    def _split(self) -> bool:
        return hasattr(self._ensure_session(), "place")

    def stale(self, rejected: set[tuple[str, str]]) -> bool:
        """Whether the live preview was built from another choice of photographs."""
        with self._count_lock:
            if self._session is None:
                return False
            return self.removed or bool(rejected & self._fed) or bool(self._excluded - rejected)

    def forget(self, deleted: set[tuple[str, str]]) -> None:
        """Photographs deleted from the project: a session they are in is out of date."""
        with self._count_lock:
            self.removed = self.removed or bool(deleted & self._fed)
            for key in deleted:
                self.states.pop(key, None)

    def held(self) -> dict[tuple[str, str], str]:
        """The photographs the session holds, with why."""
        return {
            k: reason or "held"
            for k, (state, reason) in list(self.states.items())
            if state == "held"
        }

    def _note(self, event_type: str, data: dict) -> None:
        if event_type == "photo_held":
            if run := data.get("run_id"):
                self.states[run, data["photo_id"]] = ("held", data.get("reason"))
            return
        if event_type not in ("photo_placed", "photo_registered", "photo_confirmed"):
            return
        cam = data.get("camera") or {}
        key = (cam.get("run_id"), cam.get("photo_id"))
        if event_type == "photo_confirmed":
            self.states[key] = ("confirmed", None)
        elif event_type == "photo_registered" or key not in self.states:
            self.states[key] = ("placed", None)

    def _emit(self, events: list[dict] | None) -> None:
        # start_run returns nothing: declaring a run changes no model.
        for event in events or []:
            event_type, data = split_event(event)
            self._note(event_type, data)
            if "latency_s" in data and "latency_ms" not in data:
                # The preview measures seconds; the UI and the build plan speak milliseconds.
                data["latency_ms"] = round(data["latency_s"] * 1000, 1)
            if cam := data.get("camera"):
                self._mark(cam)
            if event_type == "surface_updated":
                data["file"] = self._product_path(data["file"])
            if event_type == "gaps_updated" and self._rec_dir is not None:
                body = {"gaps": data.get("gaps", []), "left_out": data.get("left_out", {})}
                atomic_write(self._rec_dir / "gaps.json", json.dumps(body).encode())
            self.publish(event_type, data)

    def submit_start(self, run_id: str, header: dict):
        self._rebuild()

        def work() -> None:
            try:
                session = self._ensure_session()
                if self._split:
                    events = self._declare(session, run_id, header)
                else:
                    with self.lock:
                        events = self._declare(session, run_id, header)
                self._emit(events)
            except Exception:
                log.exception("start_run failed for %s", run_id)

        return self.placer.submit(work)

    def submit_photo(self, image_path: Path, record: dict, run_id: str, convention: dict | None):
        # Claimed first: the replay must not list this one as an old photograph and send it too.
        mine = self._claim(run_id, image_path.name)
        self._rebuild()
        if mine:
            self._feed(image_path, record, run_id, convention)

    def _hold(self, run_id: str, photo_id: str, exc: Exception) -> None:
        # A disk that is away says nothing about the photograph: nothing is recorded.
        if isinstance(exc, LocationError):
            return
        try:
            self.project.hold_photo(run_id, photo_id, PREVIEW_ERROR)
        except Exception:  # the catalog failing too must not hide the event
            log.exception("could not record %s as held", photo_id)

    def _feed(self, image_path: Path, record: dict, run_id: str, convention: dict | None):
        received = time.monotonic()
        photo_id = image_path.name
        run_dir = image_path.parent.parent

        def held(exc: Exception) -> None:
            log.exception("preview failed for %s", photo_id)
            self.states[run_id, photo_id] = ("held", PREVIEW_ERROR)
            self._hold(run_id, photo_id, exc)
            self.publish(
                "photo_held",
                {
                    "photo_id": photo_id,
                    "run_id": run_id,
                    "reason": PREVIEW_ERROR,
                    "detail": str(exc),
                },
            )

        def place() -> None:
            try:
                self.project.layout.require("results", write=True)
                meta = make_meta(record, photo_id, run_id, run_dir, convention)
                session = self._ensure_session()
                # RAW, or a group with a recipe: the preview reads the rendition at its own size.
                side = getattr(session, "working_long_side", 1600)
                source = (
                    renditions.developed_path(self.project, run_id, photo_id, long_side=side)
                    or image_path
                )
                if not self._split:
                    whole(session, meta, source)
                    return
                self._emit(session.place(source, meta, received))
            except Exception as exc:  # the preview must not kill the worker thread
                held(exc)
                return
            self._schedule_surface(session)
            with self._count_lock:
                self._matches_waiting += 1
            self.executor.submit(match, session, meta.uid)

        def match(session, uid: str) -> None:
            with self._count_lock:
                self._matches_waiting -= 1
                behind = self._matches_waiting
            try:
                self._emit(session.match(uid, behind))
            except Exception as exc:
                held(exc)
            # Idle now: match one photograph skipped while the matcher was behind, then look again.
            self._catch_up(session)

        def whole(session, meta, source: Path) -> None:
            try:
                with self.lock:
                    events = session.add_photo(source, meta, self._emit)
                self._emit(events)
            except Exception as exc:
                held(exc)

        return self.placer.submit(place)

    def _catch_up(self, session) -> None:
        """While nothing new waits, match skipped photographs one at a time on the matcher."""
        if not hasattr(session, "catch_up"):
            return
        with self._count_lock:
            if self._matches_waiting > 0 or self._closed:
                return
        if not session.skipped_count():
            return

        def work() -> None:
            try:
                self._emit(session.catch_up(limit=1))
            except Exception:
                log.exception("catch-up match failed")
            self._catch_up(session)

        self.executor.submit(work)

    def _schedule_surface(self, session) -> None:
        """Refresh now if due, else when the clock makes it due: a pause in the capture must not
        hold the last photographs out of the surface until the next one arrives."""
        if session.surface_due():
            self._queue_surface(session)
            return
        due_in = session.surface_due_in() if hasattr(session, "surface_due_in") else None
        if due_in is None:
            return
        with self._count_lock:
            if self._closed or (self._surface_timer is not None and self._surface_timer.is_alive()):
                return
            timer = threading.Timer(due_in + 0.05, self._on_surface_timer, args=(session,))
            timer.daemon = True
            self._surface_timer = timer
        timer.start()

    def _on_surface_timer(self, session) -> None:
        # The timer still counts as alive while it runs: let go of it first, or a photograph fused
        # meanwhile and not yet due would find it armed and never get a timer of its own.
        with self._count_lock:
            self._surface_timer = None
            if self._closed:
                return
        self._schedule_surface(session)

    def _queue_surface(self, session) -> None:
        """One extraction runs and at most one waits; the waiting one takes everything fused."""
        if self._surface_waiting.is_set():
            return
        self._surface_waiting.set()

        def work() -> None:
            self._surface_waiting.clear()
            try:
                events = session.refresh_surface()
                if events:
                    self._emit(events)
                    self._emit([session.gaps_event()])
            except Exception:
                log.exception("surface refresh failed")

        self.surfacer.submit(work)

    def drop_run(self, run_id: str) -> None:
        """A run removed for being empty leaves the session too, behind what was queued for it."""

        def work() -> None:
            with self._count_lock:
                self._declared.discard(run_id)
            with self.lock:
                if drop := getattr(self._session, "drop_run", None):
                    drop(run_id)
            self.publish("run_ended", {"run_id": run_id})

        self.placer.submit(lambda: self.executor.submit(work))

    def submit_end(self, run_id: str) -> None:
        self._rebuild()
        with self._count_lock:
            if self._replay_progress is not None:
                # Its verdicts must see the older photographs: the replay ends it.
                self._ends_waiting.append(run_id)
                return
        self._end(run_id)

    def _end(self, run_id: str):
        def work() -> None:
            events: list[dict] = []
            # A refresh queued by the last photographs lands before the run's verdict, not after.
            self.surfacer.submit(lambda: None).result()
            try:
                session = self._ensure_session()
                # Persisted after the events: a gaps event writes only its list, and the full
                # document is the session's.
                if self._split:
                    events = session.end_run(run_id) or []
                    self._emit(events)
                    self._persist(session)
                else:
                    with self.lock:
                        events = session.end_run(run_id) or []
                    self._emit(events)
                    with self.lock:
                        self._persist(session)
            except Exception:
                log.exception("end_run failed for %s", run_id)
            # One run_ended per run: the session's own, or this one when it sent none or failed.
            if not any(e.get("type") == "run_ended" for e in events):
                self.publish("run_ended", {"run_id": run_id})

        # Behind every placement queued before it, then behind their matches.
        return self.placer.submit(lambda: self.executor.submit(work))

    def _persist(self, session: PreviewLike) -> None:
        if self._rec_dir is None:
            return
        self.project.layout.require("results", write=True)
        files = {
            "preview.json": session.snapshot,
            "gaps.json": session.gaps,
            "quality.json": session.quality,
            "datasheet.json": session.datasheet,
        }
        for name, getter in files.items():
            data = getter()
            if data:
                atomic_write(self._rec_dir / name, json.dumps(data).encode())
        self.project.set_reconstruction_status(self._rec_dir.name, "done")

    def drain(self) -> None:
        if self._replay is not None:
            self._replay.join()
        self.placer.submit(lambda: None).result()
        self.executor.submit(lambda: None).result()
        self.surfacer.submit(lambda: None).result()

    def _read(self, live: Callable[[PreviewLike], dict], name: str) -> dict | None:
        if self._session is not None and self._split:
            return live(self._session)
        with self.lock:
            if self._session is not None:
                return live(self._session)
        rec = self.project.latest_reconstruction("preview")
        if rec is not None and (rec / name).is_file():
            return json.loads((rec / name).read_text())
        return None

    def _product_path(self, rel: str) -> str:
        """A product the session names relative to its folder, as the files route takes it."""
        rec = self._rec_dir or self.project.latest_reconstruction("preview")
        if rec is None:
            return rel
        return self.project.layout.logical(Path(rec) / rel)

    def snapshot(self) -> dict:
        snap = self._read(lambda s: s.snapshot(), "preview.json") or empty_snapshot()
        # The catalog's (held before or outside the preview: no calibration, a preview error;
        # what a restarted engine still has) and the session's (photographs it flagged).
        held = {(h["run_id"], h["photo_id"]): h for h in self.project.held_photos()}
        for h in snap.get("held") or []:
            held.setdefault((h.get("run_id"), h["photo_id"]), h)
        snap["held"] = list(held.values())
        for cam in snap.get("cameras") or []:
            self._mark(cam)
        progress = self._replay_progress
        if progress is not None:
            snap["rebuilding"] = {"done": progress[0], "total": progress[1]}
        if snap.get("surface"):
            snap["surface"] = {
                **snap["surface"],
                "file": self._product_path(snap["surface"]["file"]),
            }
        return snap

    def gaps(self) -> dict:
        got = self._read(lambda s: s.gaps(), "gaps.json")
        if got is None:
            return {"gaps": []}
        return reworded(got if isinstance(got, dict) else {"gaps": got}, self._mode())

    def preview_datasheet(self) -> dict | None:
        return self._read(lambda s: s.datasheet(), "datasheet.json") or None

    def full_datasheet(self, folder: Path | None = None) -> dict | None:
        """The newest full pass's, or that of the pass in `folder`."""
        rec = folder or self.project.latest_reconstruction("full", status="done")
        if rec is not None:
            self.project.layout.require("results")
        if rec is not None and (rec / "datasheet.json").is_file():
            sheet = json.loads((rec / "datasheet.json").read_text())
            products = [p for p in sheet.get("products") or [] if isinstance(p, dict)]
            # Products name files inside their reconstruction; `path` is what the files route
            # takes, given only for a file the Studio holds.
            for product in products:
                for key, path in (("file", "path"), ("view_file", "view_path")):
                    try:
                        resolve_within(rec, str(product.get(key, "")))
                    except UnsafeNameError:
                        continue
                    target = rec / str(product[key])
                    if target.is_file():
                        product[path] = self.project.layout.logical(target)
                _say_full_size(rec, product)
            if not any(p.get("kind") == "mesh" and p.get("path") for p in products):
                for mesh in sorted((rec / "products").glob("mesh.*")):
                    rel = self.project.layout.logical(mesh)
                    product = {"kind": "mesh", "file": f"products/{mesh.name}", "path": rel}
                    products.append(product | _stands_in(mesh, products))
                    break
            textured = rec / "products" / "mesh_textured.glb"
            if textured.is_file() and not any(p.get("kind") == "mesh_textured" for p in products):
                products.append(
                    {
                        "kind": "mesh_textured",
                        "file": "products/mesh_textured.glb",
                        "path": self.project.layout.logical(textured),
                    }
                )
            sheet["products"] = products
            return sheet
        return None

    def shutdown(self) -> None:
        with self._count_lock:
            self._closed = True
            self.import_stop.set()
            if self._surface_timer is not None:
                self._surface_timer.cancel()
        for pool in (self.placer, self.executor, self.surfacer):
            pool.shutdown(wait=False, cancel_futures=True)
        if release := getattr(self._session, "release", None):
            release()
