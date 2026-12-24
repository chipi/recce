"""Per-project runtime: one preview session, fed one photograph at a time.

A session that splits `place` from `match` (ADR-0001) gets three workers: one places photographs
in upload order the moment they arrive, one matches them in the same order and may lag, and one
re-extracts the surface, at most one extraction waiting. Such a session locks itself, so reads go
straight to it (and wait for the match in flight). A session with only `add_photo` runs whole on
the placing worker under this runtime's lock, and reads wait for the photograph in flight.
"""

import json
import logging
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from recon.project import Project
from recon.project.store import atomic_write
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


class ProjectRuntime:
    def __init__(self, project: Project, factory: PreviewFactory, bus: EventBus) -> None:
        self.project = project
        self._factory = factory
        self._bus = bus
        self.lock = threading.Lock()
        self.upload_lock = threading.Lock()
        self.import_lock = threading.Lock()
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
        # Kept in memory only: a bearer token for a Recce server is not written to the project.
        self.server: tuple[str, str] | None = None

    def publish(self, event_type: str, data: dict) -> None:
        self._bus.publish(self.project.id, event_type, data)

    def _ensure_session(self) -> PreviewLike:
        with self._session_lock:
            if self._session is None:
                _, self._rec_dir = self.project.new_reconstruction("preview")
                self._session = self._factory(self._rec_dir)
            return self._session

    @property
    def _split(self) -> bool:
        return hasattr(self._ensure_session(), "place")

    def _emit(self, events: list[dict] | None) -> None:
        # start_run returns nothing: declaring a run changes no model.
        for event in events or []:
            event_type, data = split_event(event)
            if "latency_s" in data and "latency_ms" not in data:
                # The preview measures seconds; the UI and the build plan speak milliseconds.
                data["latency_ms"] = round(data["latency_s"] * 1000, 1)
            if event_type == "surface_updated":
                data["file"] = self._product_path(data["file"])
            if event_type == "gaps_updated" and self._rec_dir is not None:
                body = {"gaps": data.get("gaps", []), "left_out": data.get("left_out", {})}
                atomic_write(self._rec_dir / "gaps.json", json.dumps(body).encode())
            self.publish(event_type, data)

    def submit_start(self, run_id: str, header: dict):
        def work() -> None:
            try:
                session = self._ensure_session()
                if self._split:
                    events = session.start_run(run_id, header)
                else:
                    with self.lock:
                        events = session.start_run(run_id, header)
                self._emit(events)
            except Exception:
                log.exception("start_run failed for %s", run_id)

        return self.placer.submit(work)

    def submit_photo(self, image_path: Path, record: dict, run_id: str, convention: dict | None):
        received = time.monotonic()
        photo_id = image_path.name
        run_dir = image_path.parent.parent

        def held(exc: Exception) -> None:
            log.exception("preview failed for %s", photo_id)
            try:
                self.project.hold_photo(run_id, photo_id, PREVIEW_ERROR)
            except Exception:  # the catalog failing too must not hide the event
                log.exception("could not record %s as held", photo_id)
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

    def submit_end(self, run_id: str):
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
        return (Path(rec) / rel).relative_to(self.project.path).as_posix()

    def snapshot(self) -> dict:
        snap = self._read(lambda s: s.snapshot(), "preview.json") or empty_snapshot()
        # The catalog's (held before or outside the preview: no calibration, a preview error;
        # what a restarted engine still has) and the session's (photographs it flagged).
        held = {(h["run_id"], h["photo_id"]): h for h in self.project.held_photos()}
        for h in snap.get("held") or []:
            held.setdefault((h.get("run_id"), h["photo_id"]), h)
        snap["held"] = list(held.values())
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
        return got if isinstance(got, dict) else {"gaps": got}

    def preview_datasheet(self) -> dict | None:
        return self._read(lambda s: s.datasheet(), "datasheet.json") or None

    def full_datasheet(self) -> dict | None:
        rec = self.project.latest_reconstruction("full", status="done")
        if rec is not None and (rec / "datasheet.json").is_file():
            sheet = json.loads((rec / "datasheet.json").read_text())
            products = [p for p in sheet.get("products") or [] if isinstance(p, dict)]
            # Products name files inside their reconstruction; `path` is what the files route
            # takes, given only for a file the Studio holds.
            for product in products:
                target = rec / str(product.get("file", ""))
                if product.get("file") and target.is_file():
                    product["path"] = target.relative_to(self.project.path).as_posix()
            if not any(p.get("kind") == "mesh" and p.get("path") for p in products):
                for mesh in sorted((rec / "products").glob("mesh.*")):
                    rel = mesh.relative_to(self.project.path).as_posix()
                    products.append({"kind": "mesh", "file": f"products/{mesh.name}", "path": rel})
                    break
            textured = rec / "products" / "mesh_textured.glb"
            if textured.is_file() and not any(p.get("kind") == "mesh_textured" for p in products):
                products.append(
                    {
                        "kind": "mesh_textured",
                        "file": "products/mesh_textured.glb",
                        "path": textured.relative_to(self.project.path).as_posix(),
                    }
                )
            sheet["products"] = products
            return sheet
        return None

    def shutdown(self) -> None:
        with self._count_lock:
            self._closed = True
            if self._surface_timer is not None:
                self._surface_timer.cancel()
        for pool in (self.placer, self.executor, self.surfacer):
            pool.shutdown(wait=False, cancel_futures=True)
