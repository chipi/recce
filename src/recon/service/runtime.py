"""Per-project runtime: one preview session, fed one photograph at a time.

The session is not thread-safe and each `add_photo` is slow, so a single worker thread feeds it in
upload order; reads take the same lock and so wait for the photograph in flight, not for the queue.
"""

import json
import logging
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from recon.project import Project
from recon.project.store import atomic_write
from recon.service.events import EventBus
from recon.service.preview_api import PreviewFactory, PreviewLike, empty_snapshot, make_meta

log = logging.getLogger("recon.service")


def split_event(event: dict) -> tuple[str, dict]:
    """A session's Event: `type` plus either a `payload` dict or the payload keys beside it."""
    payload = event.get("payload")
    if isinstance(payload, dict):
        return event["type"], payload
    return event["type"], {k: v for k, v in event.items() if k != "type"}


class ProjectRuntime:
    def __init__(self, project: Project, factory: PreviewFactory, bus: EventBus) -> None:
        self.project = project
        self._factory = factory
        self._bus = bus
        self.lock = threading.Lock()
        self.upload_lock = threading.Lock()
        self.executor = ThreadPoolExecutor(
            max_workers=1, thread_name_prefix=f"preview-{project.id}"
        )
        self._session: PreviewLike | None = None
        self._rec_dir: Path | None = None
        # Kept in memory only: a bearer token for a Recce server is not written to the project.
        self.server: tuple[str, str] | None = None

    def publish(self, event_type: str, data: dict) -> None:
        self._bus.publish(self.project.id, event_type, data)

    def _ensure_session(self) -> PreviewLike:
        if self._session is None:
            _, self._rec_dir = self.project.new_reconstruction("preview")
            self._session = self._factory(self._rec_dir)
        return self._session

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
                body = {"gaps": data.get("gaps", [])}
                atomic_write(self._rec_dir / "gaps.json", json.dumps(body).encode())
            self.publish(event_type, data)

    def submit_start(self, run_id: str, header: dict):
        def work() -> None:
            try:
                with self.lock:
                    events = self._ensure_session().start_run(run_id, header)
                self._emit(events)
            except Exception:
                log.exception("start_run failed for %s", run_id)

        return self.executor.submit(work)

    def submit_photo(self, image_path: Path, record: dict, run_id: str, convention: dict | None):
        photo_id = image_path.name
        run_dir = image_path.parent.parent

        def work() -> None:
            try:
                meta = make_meta(record, photo_id, run_id, run_dir, convention)
                with self.lock:
                    events = self._ensure_session().add_photo(image_path, meta, self._emit)
                self._emit(events)
            except Exception as exc:  # the preview must not kill the worker thread
                log.exception("preview failed for %s", photo_id)
                self.publish(
                    "photo_held", {"photo_id": photo_id, "reason": f"preview error: {exc!r}"}
                )

        return self.executor.submit(work)

    def submit_end(self, run_id: str):
        def work() -> None:
            events: list[dict] = []
            try:
                with self.lock:
                    session = self._ensure_session()
                    events = session.end_run(run_id) or []
                    self._persist(session)
                self._emit(events)
            except Exception:
                log.exception("end_run failed for %s", run_id)
            # One run_ended per run: the session's own, or this one when it sent none or failed.
            if not any(e.get("type") == "run_ended" for e in events):
                self.publish("run_ended", {"run_id": run_id})

        return self.executor.submit(work)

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
        self.executor.submit(lambda: None).result()

    def _read(self, live: Callable[[PreviewLike], dict], name: str) -> dict | None:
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
            sheet["products"] = products
            return sheet
        return None

    def shutdown(self) -> None:
        self.executor.shutdown(wait=False, cancel_futures=True)
