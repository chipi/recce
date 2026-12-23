"""The runtime places a photograph on arrival, however far matching lags (ADR-0001)."""

import threading
import time
from pathlib import Path

from svc_helpers import png_bytes, record

from recon.project import ProjectStore
from recon.service.runtime import ProjectRuntime

MATCH_S = 0.3


class Bus:
    def __init__(self) -> None:
        self.events: list[tuple[float, str, dict]] = []
        self.lock = threading.Lock()

    def publish(self, project_id: str, event_type: str, data: dict) -> None:
        with self.lock:
            self.events.append((time.monotonic(), event_type, data))


class SlowMatch:
    """Places at once, matches slowly, one at a time; counts overlapping matches."""

    def __init__(self, workdir: Path) -> None:
        self.workdir = workdir
        self.matching = 0
        self.most_at_once = 0
        self.matched: list[str] = []
        self.fused = 0

    def start_run(self, run_id: str, header: dict) -> list[dict]:
        return []

    def place(self, image_path: Path, meta, received: float | None = None) -> list[dict]:
        self.fused += 1
        return [{"type": "photo_placed", "camera": {"photo_id": meta.photo_id}}]

    def surface_due(self) -> bool:
        return False

    def match(self, uid: str, behind: int = 0) -> list[dict]:
        self.matching += 1
        self.most_at_once = max(self.most_at_once, self.matching)
        time.sleep(MATCH_S)
        self.matched.append(uid)
        self.matching -= 1
        return [{"type": "gaps_updated", "gaps": []}]

    def add_photo(self, image_path, meta, on_event=None):
        raise AssertionError("a split session is never fed whole")

    def end_run(self, run_id: str) -> list[dict]:
        return [{"type": "run_ended", "run_id": run_id}]

    def snapshot(self) -> dict:
        return {"cameras": [], "matched": len(self.matched)}

    def gaps(self) -> dict:
        return {"gaps": []}

    def quality(self) -> dict:
        return {}

    def datasheet(self) -> dict:
        return {}


def test_photos_are_placed_while_matching_lags(tmp_path):
    project = ProjectStore(tmp_path / "projects").create("Lag")
    bus = Bus()
    rt = ProjectRuntime(project, SlowMatch, bus)
    run_id = project.create_run("capture_set", None, {})
    # As the run route does before any photograph: the session and its catalog row are made
    # here, so the first photograph's wait measures placing, not setting up (owner, 2026-12-23).
    rt.submit_start(run_id, {})
    rt.drain()
    sent: dict[str, float] = {}
    for i in range(1, 7):
        stored = project.store_photo(
            run_id,
            i,
            "png",
            png_bytes((i, 2, 3)),
            f"sha{i}",
            {**record(i), "width": 64, "height": 48},
            64,
            48,
            None,
            None,
        )
        sent[stored["photo_id"]] = time.monotonic()
        rt.submit_photo(stored["path"], stored["record"], run_id, {"direction": "camera_to_world"})
        time.sleep(0.05)
    # Matching is 6 x 0.3 s behind; every photograph is placed long before its match.
    deadline = time.monotonic() + 1.0
    while time.monotonic() < deadline:
        with bus.lock:
            placed = {
                e[2]["camera"]["photo_id"]: e[0] for e in bus.events if e[1] == "photo_placed"
            }
        if len(placed) == 6:
            break
        time.sleep(0.01)
    assert len(placed) == 6
    waits = [placed[pid] - sent[pid] for pid in sent]
    assert max(waits) < 0.2, waits
    # A read does not wait for the match in flight.
    t0 = time.monotonic()
    assert rt.snapshot()["matched"] < 6
    assert time.monotonic() - t0 < 0.1
    rt.submit_end(run_id)
    rt.drain()
    session = rt._session
    assert len(session.matched) == 6 and session.most_at_once == 1
    assert [e[1] for e in bus.events].count("run_ended") == 1
    assert bus.events[-1][1] == "run_ended"
    rt.shutdown()


class ClockSurface(SlowMatch):
    """Fuses on placement; the clock alone makes a refresh due, DUE_S after the photograph."""

    DUE_S = 0.3

    def __init__(self, workdir: Path) -> None:
        super().__init__(workdir)
        self.fused_at: float | None = None
        self.refreshed = 0

    def place(self, image_path: Path, meta, received: float | None = None) -> list[dict]:
        self.fused_at = time.monotonic()
        return super().place(image_path, meta, received)

    def match(self, uid: str, behind: int = 0) -> list[dict]:
        return []

    def surface_due_in(self) -> float | None:
        if self.fused_at is None:
            return None
        return max(0.0, self.DUE_S - (time.monotonic() - self.fused_at))

    def surface_due(self) -> bool:
        return self.surface_due_in() == 0.0

    def refresh_surface(self) -> list[dict]:
        self.fused_at = None
        self.refreshed += 1
        return [{"type": "surface_updated", "file": "products/surface.glb", "version": 1}]

    def gaps_event(self) -> dict:
        return {"type": "gaps_updated", "gaps": []}


def test_the_surface_refreshes_when_due_with_no_photograph_after(tmp_path):
    # The last photographs of a pause used to wait for the next one before the surface showed
    # them: the refresh was only checked on arrival.
    project = ProjectStore(tmp_path / "projects").create("Pause")
    bus = Bus()
    rt = ProjectRuntime(project, ClockSurface, bus)
    run_id = project.create_run("capture_set", None, {})
    rt.submit_start(run_id, {})
    rt.drain()
    stored = project.store_photo(
        run_id, 1, "png", png_bytes(), "sha1", {**record(1), "width": 64, "height": 48}, 64, 48
    )
    rt.submit_photo(stored["path"], stored["record"], run_id, {"direction": "camera_to_world"})
    kinds = wait_for(bus, "surface_updated", "gaps_updated")
    assert kinds.index("surface_updated") < kinds.index("gaps_updated")
    assert rt._session.refreshed == 1
    rt.shutdown()


def wait_for(bus: Bus, *kinds: str, timeout_s: float = 10.0) -> list[str]:
    """The event kinds so far, once every one asked for has arrived or the time is up.

    The limit is only how long to wait: under a parallel load the catalog's first write
    stalled for seconds on btrfs (2026-12-23), and the test returns the moment it is done."""
    deadline = time.monotonic() + timeout_s
    while True:
        with bus.lock:
            seen = [e[1] for e in bus.events]
        if all(k in seen for k in kinds) or time.monotonic() > deadline:
            return seen
        time.sleep(0.02)


def test_a_photograph_fused_while_the_timer_waits_is_refreshed_too(tmp_path):
    # The timer fired before the later photograph was due, found an armed timer (itself) and
    # set none: the photograph waited for the next arrival.
    project = ProjectStore(tmp_path / "projects").create("Pause twice")
    bus = Bus()
    rt = ProjectRuntime(project, ClockSurface, bus)
    run_id = project.create_run("capture_set", None, {})
    rt.submit_start(run_id, {})
    rt.drain()
    for i in (1, 2):
        stored = project.store_photo(
            run_id,
            i,
            "png",
            png_bytes((i, 2, 3)),
            f"sha{i}",
            {**record(i), "width": 64, "height": 48},
            64,
            48,
        )
        rt.submit_photo(stored["path"], stored["record"], run_id, {"direction": "camera_to_world"})
        if i == 1:
            time.sleep(ClockSurface.DUE_S * 0.6)
    kinds = wait_for(bus, "surface_updated")
    assert "surface_updated" in kinds
    assert rt._session.refreshed == 1
    rt.shutdown()


class RefusesPhotos(SlowMatch):
    """The preview refuses every photograph, as it does one whose size disagrees with its meta."""

    def place(self, image_path: Path, meta, received: float | None = None) -> list[dict]:
        raise ValueError(f"{meta.photo_id}: decoded (192, 144), meta says 640x480")


def test_a_photograph_the_preview_refuses_is_held_with_its_run_and_reason(tmp_path):
    # It was only logged: the event carried no run, so the Studio matched it to no photograph,
    # and the snapshot left it out, so a reload showed nothing (the capture app, 2026-12-23).
    project = ProjectStore(tmp_path / "projects").create("Refused")
    bus = Bus()
    rt = ProjectRuntime(project, RefusesPhotos, bus)
    run_id = project.create_run("capture_set", None, {})
    rt.submit_start(run_id, {})
    rt.drain()
    stored = project.store_photo(
        run_id, 1, "jpeg", png_bytes(), "sha1", {**record(1), "width": 640, "height": 480}, 64, 48
    )
    rt.submit_photo(stored["path"], stored["record"], run_id, {"direction": "camera_to_world"})
    rt.drain()
    (event,) = [e[2] for e in bus.events if e[1] == "photo_held"]
    assert event["run_id"] == run_id and event["photo_id"] == stored["photo_id"]
    assert event["reason"] == "preview_error"
    assert "decoded (192, 144)" in event["detail"]
    rt.shutdown()
    fresh = ProjectRuntime(
        ProjectStore(tmp_path / "projects").get(project.id), RefusesPhotos, Bus()
    )
    held = fresh.snapshot()["held"]
    assert held == [{"photo_id": stored["photo_id"], "run_id": run_id, "reason": "preview_error"}]
    fresh.shutdown()


class HoldsOne(SlowMatch):
    """The session holds a photograph of its own, as the preview does for one it flags."""

    def snapshot(self) -> dict:
        held = [{"photo_id": "000002.jpeg", "run_id": "run-x", "reason": "too_few_tracks"}]
        return {"cameras": [], "points": {"count": 0}, "held": held}


def test_the_snapshot_keeps_the_sessions_held_photographs_beside_the_catalogs(tmp_path):
    # The catalog's list replaced the session's, so photographs the preview flagged vanished
    # from every snapshot while their photo_held events had shown them (2026-12-23).
    project = ProjectStore(tmp_path / "projects").create("Both held")
    run_id = project.create_run("capture_set", None, {})
    stored = project.store_photo(
        run_id, 1, "png", png_bytes(), "sha1", {**record(1), "width": 64, "height": 48}, 64, 48
    )
    project.hold_photo(run_id, stored["photo_id"], "no_camera_calibration")
    rt = ProjectRuntime(project, HoldsOne, Bus())
    rt.submit_start(run_id, {})
    rt.drain()
    held = {(h["run_id"], h["photo_id"]): h["reason"] for h in rt.snapshot()["held"]}
    assert held == {
        (run_id, stored["photo_id"]): "no_camera_calibration",
        ("run-x", "000002.jpeg"): "too_few_tracks",
    }
    rt.shutdown()
