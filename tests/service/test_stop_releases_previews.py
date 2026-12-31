"""A Studio that stops lets go of its projects' previews.

A preview's surface is an Open3D tensor grid, and Open3D ends the process with exit code 1 when
one is still alive as the process ends. A thread of the Studio that is frozen at that moment kept
the preview, so a Studio that had fused depth ended as if it had failed."""

import subprocess
import sys
import textwrap
import threading

from fastapi.testclient import TestClient
from svc_helpers import AUTH, HEADER, make_app, upload

from recon.preview import session as session_module
from recon.preview.session import PreviewSession
from recon.surface import Surface

API = "/api/v1"


def test_stopping_shuts_every_preview_and_lets_go_of_its_surface(tmp_path):
    app = make_app(tmp_path)
    released = []
    with TestClient(app, headers=AUTH) as client:
        pid = client.post(f"{API}/projects", json={"name": "Room"}).json()["id"]
        made = client.post(f"{API}/projects/{pid}/runs", json={"manifest": HEADER})
        assert upload(client, pid, made.json()["run_id"], 1).status_code == 202
        app.state.drain(pid)
        (rt,) = app.state.runtimes.values()
        rt._session.release = lambda: released.append(True)
    assert app.state.runtimes == {}
    assert rt._closed and released == [True]


def test_a_studio_started_again_opens_its_projects_anew(tmp_path):
    app = make_app(tmp_path)
    with TestClient(app, headers=AUTH) as client:
        pid = client.post(f"{API}/projects", json={"name": "Room"}).json()["id"]
        run = client.post(f"{API}/projects/{pid}/runs", json={"manifest": HEADER}).json()["run_id"]
        assert upload(client, pid, run, 1).status_code == 202
        app.state.drain(pid)
    with TestClient(app, headers=AUTH) as client:
        assert upload(client, pid, run, 2).status_code == 202
        app.state.drain(pid)
        assert client.get(f"{API}/projects/{pid}").json()["photo_count"] == 2


def test_a_preview_lets_go_of_its_surface(tmp_path):
    session = PreviewSession(tmp_path / "work")
    session._surface = Surface()
    session.release()
    assert session._surface is None
    session.release()  # twice is once


def test_a_process_ends_cleanly_once_the_surface_is_let_go(tmp_path):
    """The fault itself: a frozen thread holds the preview as the process ends."""
    code = textwrap.dedent(
        """
        import sys, threading, time
        from recon.preview.session import PreviewSession
        from recon.surface import Surface
        session = PreviewSession(sys.argv[1])
        session._surface = Surface()
        threading.Thread(target=lambda s: time.sleep(60), args=(session,), daemon=True).start()
        time.sleep(0.5)
        if sys.argv[2] == "release":
            session.release()
        """
    )
    for how, expected in (("release", 0), ("keep", 1)):
        ran = subprocess.run(  # noqa: S603 - this interpreter, a fixed script
            [sys.executable, "-c", code, str(tmp_path / how), how], capture_output=True
        )
        assert ran.returncode == expected, (how, ran.stderr[-300:])


def test_a_request_after_the_stop_opens_no_preview(tmp_path):
    app = make_app(tmp_path)
    with TestClient(app, headers=AUTH) as client:
        pid = client.post(f"{API}/projects", json={"name": "Room"}).json()["id"]
        run = client.post(f"{API}/projects/{pid}/runs", json={"manifest": HEADER}).json()["run_id"]
        app.state.drain(pid)
    late = TestClient(app, headers=AUTH)
    for r in (
        upload(late, pid, run, 1),
        late.post(f"{API}/projects/{pid}/runs", json={"manifest": HEADER}),
    ):
        assert r.status_code == 503, r.text
        assert r.headers["Retry-After"]
    assert app.state.runtimes == {}
    assert len(app.state.store.get(pid).run_ids()) == 1


def test_a_preview_that_is_busy_is_not_waited_for_without_end(tmp_path, monkeypatch):
    monkeypatch.setattr(session_module, "PREVIEW_S", 0.2, raising=False)
    session = PreviewSession(tmp_path / "work")
    session._surface = Surface()
    with session._surface_lock:
        stopping_thread = threading.Thread(target=session.release, daemon=True)
        stopping_thread.start()
        stopping_thread.join(5)
        assert not stopping_thread.is_alive()
    assert session._surface is None
