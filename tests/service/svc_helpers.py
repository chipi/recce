"""Shared fixtures: a fake preview, a client, a live server and a synthetic ARKitScenes scan."""

import io
import json
import threading
import time
from pathlib import Path

import httpx
import numpy as np
import uvicorn
from PIL import Image

from recon.project import store
from recon.service import create_app

HEADER = {
    "pose_convention": {"direction": "camera_to_world", "axes": "opencv", "up": "+z"},
    "frame": {"name": "test"},
    "clock": {"epoch": "test"},
    "depth": {"registration": "aligned"},
}
TOKEN = "launch-token-for-tests"  # noqa: S105
AUTH = {"Authorization": f"Bearer {TOKEN}"}


class FakePreview:
    """A PreviewSession stand-in: registers every photograph, raises a gap on the third."""

    def __init__(self, workdir: Path) -> None:
        self.workdir = workdir
        self.metas: list = []
        self.started: list[tuple[str, dict]] = []
        self.ended: list[str] = []

    def start_run(self, run_id: str, header: dict) -> list[dict]:
        self.started.append((run_id, header))
        return []

    def add_photo(self, image_path: Path, meta, on_event=None) -> list[dict]:
        assert image_path.is_file()
        self.metas.append(meta)
        n = len(self.metas)
        wire = meta.pose.to_wire() if meta.pose else None
        events = [
            {
                "type": "photo_registered",
                "camera": {
                    "photo_id": meta.photo_id,
                    "run_id": meta.run_id,
                    "registered": True,
                    "position": wire["position"] if wire else {"x": 0.0, "y": 0.0, "z": 0.0},
                    "orientation": wire["orientation"] if wire else None,
                    "direction": "camera_to_world",
                },
                "new_points": {"xyz": [0.0, 0.0, float(n)], "rgb": [1, 2, 3]},
            }
        ]
        if n == 3:
            events.append(
                {
                    "type": "gaps_updated",
                    "payload": {"count": 1, "gaps": [{"kind": "few_photos"}]},
                }
            )
        return events

    def end_run(self, run_id: str) -> list[dict]:
        self.ended.append(run_id)
        return []

    def snapshot(self) -> dict:
        return {
            "scale_state": "metric-from-priors",
            "frame": {"name": "arkit", "up": "+z"},
            "cameras": [{"photo_id": m.photo_id} for m in self.metas],
            "points": {"count": len(self.metas), "xyz": [], "rgb": []},
        }

    def gaps(self) -> dict:
        return {"gaps": [{"kind": "few_photos"}] if len(self.metas) >= 3 else []}

    def quality(self) -> dict:
        return {"quality": 1}

    def datasheet(self) -> dict:
        return {"datasheet": 1, "kind": "preview"}


def make_app(tmp_path: Path, **kw):
    # What a process remembers of a catalog it migrated: a "restart" here is a fresh process.
    store._migrated.clear()
    sessions: list[FakePreview] = []

    def factory(workdir: Path) -> FakePreview:
        sessions.append(FakePreview(workdir))
        return sessions[-1]

    kw.setdefault("preview_factory", factory)
    kw.setdefault("home", tmp_path / "home")
    assert kw["home"].is_relative_to(tmp_path), "a test's Studio home stays in its tmp folder"
    # Never this machine's own cards and disks; a test's folders are named ones.
    kw.setdefault("source_roots", [])
    kw.setdefault("import_from", [tmp_path])
    app = create_app(projects_dir=tmp_path / "projects", launch_token=TOKEN, **kw)
    app.state.sessions = sessions
    return app


def png_bytes(color=(10, 20, 30), size=(64, 48)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="PNG")
    return buf.getvalue()


def depth_png(mm: int = 1500, size=(16, 12)) -> bytes:
    buf = io.BytesIO()
    Image.fromarray(np.full((size[1], size[0]), mm, dtype=np.uint16)).save(buf, format="PNG")
    return buf.getvalue()


def record(i: int, image: bytes | None = None) -> dict:
    return {
        "index": i,
        "sensor": "cam0",
        "pose": {
            "position": {"x": float(i), "y": 0.0, "z": 0.0},
            "orientation": {"x": 0.0, "y": 0.0, "z": 0.0, "w": 1.0},
            "frame": "arkit",
            "source": "belief",
        },
        "intrinsics": {"fx": 50.0, "fy": 50.0, "cx": 32.0, "cy": 24.0, "width": 64, "height": 48},
        "tracking_state": "normal",
    }


def upload(client, project_id, run_id, i, color=None, depth=True, meta=None):
    img = png_bytes(color or (i * 7 % 255, 20, 30))
    files = {"image": (f"{i}.png", img, "image/png")}
    if depth:
        files["depth"] = ("d.png", depth_png(), "image/png")
        files["confidence"] = ("c.png", depth_png(2), "image/png")
    return client.post(
        f"/api/v1/projects/{project_id}/runs/{run_id}/photos",
        files=files,
        data={"meta": json.dumps(meta or record(i))},
    )


class LiveServer:
    """The app on a real socket, for server-sent events and the simulator."""

    def __init__(self, app) -> None:
        config = uvicorn.Config(
            app, host="127.0.0.1", port=0, log_level="warning", timeout_graceful_shutdown=1
        )
        self.server = uvicorn.Server(config)
        self.thread = threading.Thread(target=self.server.run, daemon=True)

    def __enter__(self):
        self.thread.start()
        deadline = time.monotonic() + 10
        while not self.server.started:
            assert time.monotonic() < deadline, "server did not start"
            time.sleep(0.02)
        port = self.server.servers[0].sockets[0].getsockname()[1]
        self.url = f"http://127.0.0.1:{port}"
        return self

    def __exit__(self, *exc) -> None:
        self.server.should_exit = True
        self.thread.join(10)


def collect_events(url: str, want: int, timeout: float = 10.0, headers: dict | None = None):
    """Start reading an event stream; returns (list, ready, done) filled by a thread."""
    events: list[tuple[str, dict]] = []
    ready, done = threading.Event(), threading.Event()

    def read() -> None:
        etype = None
        with httpx.stream("GET", url, headers=headers or AUTH, timeout=timeout) as resp:
            for line in resp.iter_lines():
                if line.startswith(": connected"):
                    ready.set()
                elif line.startswith("event: "):
                    etype = line[7:]
                elif line.startswith("data: ") and etype:
                    events.append((etype, json.loads(line[6:])))
                    if len(events) >= want:
                        break
        done.set()

    threading.Thread(target=read, daemon=True).start()
    return events, ready, done
