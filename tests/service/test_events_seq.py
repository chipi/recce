import asyncio

from svc_helpers import FakePreview, make_app

from recon.service.events import EventBus

API = "/api/v1"


def drain_frames(bus: EventBus, project: str, publish) -> list[str]:
    async def go() -> list[str]:
        queue = bus.subscribe(project)
        publish()
        await asyncio.sleep(0.05)
        out = []
        while not queue.empty():
            out.append(queue.get_nowait())
        return out

    return asyncio.run(go())


def test_sequence_numbers_count_per_project():
    bus = EventBus()
    assert bus.last_seq("a") == 0
    bus.publish("a", "x", {})
    bus.publish("a", "x", {})
    bus.publish("b", "x", {})
    assert (bus.last_seq("a"), bus.last_seq("b")) == (2, 1)


def test_the_frame_carries_its_id_before_the_event_line():
    bus = EventBus()

    def publish() -> None:
        bus.publish("a", "first", {"n": 1})
        bus.publish("a", "second", {"n": 2})

    frames = drain_frames(bus, "a", publish)
    assert frames[0].startswith("id: 1\nevent: first\n")
    assert frames[1].startswith("id: 2\nevent: second\n")


def test_preview_and_gaps_carry_the_seq_read_before_the_snapshot(tmp_path):
    from fastapi.testclient import TestClient
    from svc_helpers import AUTH

    app = make_app(tmp_path)
    with TestClient(app, headers=AUTH) as c:
        pid = c.post(f"{API}/projects", json={"name": "Seq"}).json()["id"]
        rt = app.state.runtime(app.state.store.get(pid))
        assert c.get(f"{API}/projects/{pid}/preview").json()["seq"] == 0
        rt.publish("photo_received", {"photo_id": "x"})
        before = c.get(f"{API}/projects/{pid}/preview").json()["seq"]
        assert before == 1
        assert c.get(f"{API}/projects/{pid}/gaps").json()["seq"] == 1
        rt.publish("photo_received", {"photo_id": "y"})
        assert before < app.state.bus.last_seq(pid)


def test_the_seq_is_read_before_the_snapshot_is_taken(tmp_path):
    from fastapi.testclient import TestClient
    from svc_helpers import AUTH

    seen: list[int] = []

    class Racing(FakePreview):
        def snapshot(self) -> dict:
            # An event lands while the snapshot is being taken.
            app.state.bus.publish(pid_box[0], "late", {})
            seen.append(app.state.bus.last_seq(pid_box[0]))
            return super().snapshot()

    pid_box: list[str] = []
    app = make_app(tmp_path, preview_factory=lambda d: Racing(d))
    with TestClient(app, headers=AUTH) as c:
        pid = c.post(f"{API}/projects", json={"name": "Race"}).json()["id"]
        pid_box.append(pid)
        run = c.post(f"{API}/projects/{pid}/runs", json={"manifest": {}}).json()["run_id"]
        app.state.drain(pid)
        got = c.get(f"{API}/projects/{pid}/preview").json()
        assert got["seq"] < seen[-1]
        assert run
