"""A file that fails at every "Finish importing" is set aside and holds nothing else up."""

import errno

import pytest
from fastapi.testclient import TestClient
from svc_helpers import AUTH, make_app
from test_intake import (
    API,
    begin,
    left_over,
    one_video,
    send,
    sha,
    shot,
    staged,
    stored,
    waited,
)

from recon.service import app as app_mod
from recon.service import videos


@pytest.fixture
def studio(tmp_path):
    clients = []

    def start():
        app = make_app(tmp_path)
        client = TestClient(app, headers=AUTH)
        client.__enter__()
        clients.append(client)
        return app, client

    yield start
    for client in reversed(clients):
        client.__exit__(None, None, None)


def failing(monkeypatch, bad: bytes, error: Exception) -> None:
    real = app_mod.store_upload

    def store(project, rt, run_id, record, up, *args, **kw):
        if up[3] == sha(bad):
            raise error
        return real(project, rt, run_id, record, up, *args, **kw)

    monkeypatch.setattr(app_mod, "store_upload", store)


def started(client, project, files) -> None:
    url = begin(client, project)
    for index, (name, data) in enumerate(files, 1):
        assert send(client, url, name, data, index=index).status_code == 200
    assert client.post(f"{url}/finish").status_code == 200


def idle(app, project) -> None:
    waited(lambda: not app.state.runtime(app.state.store.get(project)).import_lock.locked())


def aside(client, project) -> list[dict]:
    return client.get(f"{API}/projects/{project}/set-aside").json()["items"]


FILES = [("a.jpg", shot(1)), ("bad.jpg", shot(2)), ("c.jpg", shot(3))]


def press(client) -> int:
    waiting = [i for i in left_over(client) if i["kind"] == "pending"]
    if not waiting:
        return 404
    return client.post(f"{API}/storage/staging/finish", json={"id": waiting[0]["id"]}).status_code


def test_a_file_that_fails_twice_is_set_aside_and_the_import_is_closed(studio, monkeypatch):
    failing(monkeypatch, shot(2), RuntimeError("this file cannot be stored"))
    app, client = studio()
    project = client.post(f"{API}/projects", json={"name": "P"}).json()["id"]
    started(client, project, FILES)
    idle(app, project)
    assert stored(app, project) == {sha(shot(1)), sha(shot(3))}
    assert aside(client, project) == [], "one failure is not enough"

    app.state.die()
    app, client = studio()
    assert press(client) == 200
    idle(app, project)
    waited(lambda: not staged(app))

    app.state.die()
    app, client = studio()
    assert press(client) == 404 and left_over(client) == []
    [item] = aside(client, project)
    assert item["name"] == "bad.jpg" and "this file cannot be stored" in item["reason"]
    assert stored(app, project) == {sha(shot(1)), sha(shot(3))}
    runs = client.get(f"{API}/projects/{project}").json()["runs"]
    assert all(r["ended_at"] for r in runs)


def test_a_staged_copy_that_changed_is_set_aside_as_it_is(studio, monkeypatch, tmp_path):
    failing(monkeypatch, shot(2), RuntimeError("not yet"))
    app, client = studio()
    project = client.post(f"{API}/projects", json={"name": "P"}).json()["id"]
    started(client, project, FILES)
    idle(app, project)
    [copy] = [p for p in staged(app)[0].iterdir() if p.name.endswith("bad.jpg")]
    copy.write_bytes(b"damaged")
    assert press(client) == 200
    idle(app, project)
    waited(lambda: not staged(app))
    assert left_over(client) == []
    [item] = aside(client, project)
    assert item["name"] == "bad.jpg"


@pytest.mark.parametrize("code", [errno.ENOSPC, errno.EROFS])
def test_a_disk_that_is_full_or_read_only_sets_nothing_aside(studio, monkeypatch, code):
    failing(monkeypatch, shot(2), OSError(code, "the disk, not the file"))
    app, client = studio()
    project = client.post(f"{API}/projects", json={"name": "P"}).json()["id"]
    started(client, project, FILES)
    idle(app, project)
    for _ in range(3):
        assert press(client) == 200
        idle(app, project)
    assert aside(client, project) == [] and staged(app)


def test_a_video_that_fails_twice_is_set_aside_too(studio, monkeypatch, tmp_path):
    def extract(*args, **kw):
        raise RuntimeError("the decoder gave up")

    monkeypatch.setattr(videos, "_extract", extract)
    app, client = studio()
    project = client.post(f"{API}/projects", json={"name": "P"}).json()["id"]
    url = begin(client, project)
    assert send(client, url, "a.jpg", shot(1), index=1).status_code == 200
    clip = one_video(tmp_path)
    assert send(client, url, "v.mp4", clip, "videos", index=2).status_code == 200
    assert client.post(f"{url}/finish").status_code == 200
    idle(app, project)
    assert press(client) == 200
    idle(app, project)
    waited(lambda: not staged(app))
    assert left_over(client) == []
    [item] = aside(client, project)
    assert item["name"] == "v.mp4"


def test_a_killed_studio_takes_no_lock_back(tmp_path):
    """A thread of the instance a test killed took the catalog's lock back, and the Studio started
    after it answered 503 to the press of Finish: once in 96 runs on a loaded machine
    (2026-12-28). A killed process holds nothing."""
    from recon.service import pending

    dead, live = pending.Locks(), pending.Locks()
    assert dead.hold(tmp_path)
    dead.end()
    assert not dead.hold(tmp_path)
    assert live.hold(tmp_path)
