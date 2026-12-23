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
