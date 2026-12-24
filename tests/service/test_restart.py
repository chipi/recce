"""What a restarted Studio still knows: its shares' server and the photographs of its preview."""

import httpx
from fastapi.testclient import TestClient
from svc_helpers import AUTH, HEADER, make_app, upload
from test_fullpass import API, SERVER, SERVER_TOKEN, FakeServer, start, wait_for


class Removing(FakeServer):
    def __init__(self) -> None:
        super().__init__()
        self.removed: list[str] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/server/v1/")
        if path == "health":
            return httpx.Response(200, json={"name": "fake"})
        if request.method == "DELETE" and path.startswith("shares/"):
            self.removed.append(path)
            return httpx.Response(204)
        if path == "shares" and request.method == "GET":
            return httpx.Response(200, json=[{"share_id": "s" * 22, "views": 4}])
        return super().handle(request)


def test_a_share_is_taken_down_after_a_restart(tmp_path):
    fake = Removing()
    app = make_app(tmp_path, server_client_factory=fake.client, poll_interval_s=0.01)
    with TestClient(app, headers=AUTH) as c:
        c.post(f"{API}/server", json={"server": SERVER, "token": SERVER_TOKEN})
        pid = c.post(f"{API}/projects", json={"name": "Room"}).json()["id"]
        run = c.post(f"{API}/projects/{pid}/runs", json={"manifest": HEADER}).json()["run_id"]
        for i in (1, 2, 3):
            upload(c, pid, run, i)
        assert wait_for(c, pid, start(c, pid))["state"] == "done"
        share = c.post(f"{API}/projects/{pid}/shares", json={}).json()["share_id"]
    again = make_app(tmp_path, server_client_factory=fake.client)
    with TestClient(again, headers=AUTH) as c:
        assert c.get(f"{API}/projects/{pid}/shares").json()[0]["views"] == 4
        gone = c.delete(f"{API}/projects/{pid}/shares/{share}")
        assert gone.status_code == 200, gone.text
    assert fake.removed == [f"shares/{share}"]


def test_the_preview_covers_photographs_from_before_a_restart(tmp_path):
    app = make_app(tmp_path)
    with TestClient(app, headers=AUTH) as c:
        pid = c.post(f"{API}/projects", json={"name": "Room"}).json()["id"]
        run = c.post(f"{API}/projects/{pid}/runs", json={"manifest": HEADER}).json()["run_id"]
        for i in (1, 2, 3):
            upload(c, pid, run, i)
        app.state.drain(pid)
    again = make_app(tmp_path)
    with TestClient(again, headers=AUTH) as c:
        assert upload(c, pid, run, 4).status_code == 202
        again.state.drain(pid)
        snap = c.get(f"{API}/projects/{pid}/preview").json()
    assert sorted(cam["photo_id"] for cam in snap["cameras"]) == [
        f"{i:06d}.png" for i in (1, 2, 3, 4)
    ]
    session = again.state.sessions[-1]
    assert [r for r, _ in session.started] == [run]
    assert session.started[0][1]["pose_convention"]["camera_axes"] == "opencv"
    assert "rebuilding" not in snap


def test_an_ended_run_is_replayed_under_a_new_run(tmp_path):
    app = make_app(tmp_path)
    with TestClient(app, headers=AUTH) as c:
        pid = c.post(f"{API}/projects", json={"name": "Room"}).json()["id"]
        old = c.post(f"{API}/projects/{pid}/runs", json={"manifest": HEADER}).json()["run_id"]
        upload(c, pid, old, 1)
        c.post(f"{API}/projects/{pid}/runs/{old}/end")
        app.state.drain(pid)
    again = make_app(tmp_path)
    with TestClient(again, headers=AUTH) as c:
        new = c.post(f"{API}/projects/{pid}/runs", json={"manifest": HEADER}).json()["run_id"]
        upload(c, pid, new, 2)
        c.post(f"{API}/projects/{pid}/runs/{new}/end")
        again.state.drain(pid)
        assert len(c.get(f"{API}/projects/{pid}/preview").json()["cameras"]) == 2
    assert again.state.sessions[-1].ended == [new]
