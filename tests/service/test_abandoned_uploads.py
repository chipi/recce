"""An upload that is never finished: said to be old, never removed by itself."""

import os
import shutil
import time
from collections import namedtuple

import pytest
from fastapi.testclient import TestClient
from svc_helpers import AUTH, make_app
from test_intake import API, begin, left_over, phone, send, shot, staged

from recon import limits

DAY = 24 * 3600


@pytest.fixture
def studio(tmp_path):
    clients = []

    def start(**kw):
        app = make_app(tmp_path, **kw)
        client = TestClient(app, headers=AUTH)
        client.__enter__()
        clients.append(client)
        return app, client

    yield start
    for client in reversed(clients):
        client.__exit__(None, None, None)


def project_of(client) -> str:
    return client.post(f"{API}/projects", json={"name": "P"}).json()["id"]


def aged(folder, days: float) -> None:
    at = time.time() - days * DAY
    for path in [*folder.rglob("*"), folder]:
        os.utime(path, (at, at))


def sent(client, project, data: bytes, headers: dict) -> str:
    base = f"{API}/projects/{project}/uploads"
    url = f"{base}/{client.post(base, json={}, headers=headers).json()['run_id']}"
    got = client.post(f"{url}/files", files={"file": ("a.jpg", data)}, headers=headers)
    assert got.status_code == 200, got.text
    return url


def test_an_upload_idle_for_a_week_is_marked_expired_offered_first_and_kept(studio):
    app, client = studio()
    project = project_of(client)
    for n in (1, 2):
        send(client, begin(client, project), "a.jpg", shot(n))
    old, young = staged(app)[::-1]
    app.state.die()
    aged(old, 8)
    aged(young, 2)
    app, client = studio()
    first, second = left_over(client)
    assert first["name"] == old.name and first["expired"] and first["idle_days"] == 8
    assert "expired" not in second
    assert old.is_dir() and young.is_dir(), "nothing is removed by itself"
    got = client.post(f"{API}/storage/staging/clear", json={"ids": [first["id"]]}).json()
    assert got["removed"] == 1 and not old.exists() and young.is_dir()


def test_a_refusal_says_which_of_the_senders_uploads_hold_the_room(studio, monkeypatch):
    app, client = studio()
    project = project_of(client)
    mine, other = phone(client), phone(client)
    usage = namedtuple("Usage", "total used free")
    free = limits.FREE_RESERVE_BYTES + 5000
    monkeypatch.setattr(shutil, "disk_usage", lambda path: usage(free * 2, free, free))
    data = b"\xff\xd8\xff" + b"0" * 1500
    first = sent(client, project, data, mine)
    sent(client, project, data, mine)
    sent(client, project, data, mine)
    sent(client, project, b"\xff\xd8\xff" + b"0" * 100, other)

    def refused(client) -> dict:
        base = f"{API}/projects/{project}/uploads"
        url = f"{base}/{client.post(base, json={}, headers=mine).json()['run_id']}"
        big = b"\xff\xd8\xff" + b"0" * 6000
        got = client.post(f"{url}/files", files={"file": ("b.jpg", big)}, headers=mine)
        assert got.status_code == 507, got.text
        return got.json()

    said = refused(client)
    assert "3 unfinished uploads from this phone hold" in said["detail"]
    assert said["unfinished_bytes"] == 3 * len(data)
    assert len(said["unfinished_uploads"]) == 3
    held = {u["upload_id"] for u in said["unfinished_uploads"]}
    assert first.rsplit("/", 1)[1] in held
    assert {u["project_id"] for u in said["unfinished_uploads"]} == {project}

    # After a restart they can no longer be finished, and still hold the room.
    app.state.die()
    app, client = studio()
    assert {u["upload_id"] for u in refused(client)["unfinished_uploads"]} >= held


def test_a_sender_deletes_its_own_unfinished_upload_and_no_other(studio):
    app, client = studio()
    project = project_of(client)
    mine, other = phone(client), phone(client)
    url = sent(client, project, shot(1), mine)
    assert client.delete(url, headers=other).status_code == 404
    assert staged(app)
    assert client.delete(url, headers=mine).status_code == 200
    assert not staged(app)

    url = sent(client, project, shot(2), mine)
    app.state.die()
    app, client = studio()
    assert client.delete(url, headers=other).status_code == 404 and staged(app)
    assert client.delete(url, headers=mine).status_code == 200
    assert not staged(app)


def test_an_unfinished_import_is_not_deleted_by_its_sender(studio, monkeypatch):
    from recon.service import app as app_mod

    def full(*args, **kw):
        raise OSError(28, "No space left on device")

    app, client = studio()
    project = project_of(client)
    mine = phone(client)
    monkeypatch.setattr(app_mod, "store_upload", full)
    url = sent(client, project, shot(1), mine)
    assert client.post(f"{url}/finish", headers=mine).status_code == 200
    app.state.die()
    app, client = studio()
    assert client.delete(url, headers=mine).status_code == 404
    assert staged(app)


def test_the_owner_is_told_once_a_week_when_expired_uploads_pile_up(studio, monkeypatch):
    now = [time.time()]
    app, client = studio(clock=lambda: now[0])
    project = project_of(client)
    send(client, begin(client, project), "a.jpg", shot(1))
    [folder] = staged(app)
    app.state.die()
    aged(folder, 8)
    app, client = studio(clock=lambda: now[0])

    def said() -> list[dict]:
        found = client.get(f"{API}/notifications").json()["notices"]
        return [n for n in found if n["kind"] == "uploads_expired"]

    app.state.count_expired()
    assert said() == [], "under the size"
    monkeypatch.setattr(limits, "EXPIRED_NOTICE_BYTES", 10)
    app.state.count_expired()
    app.state.count_expired()
    [notice] = said()
    assert notice["level"] == "warning" and "1 upload" in notice["detail"]
    now[0] += 6 * DAY
    app.state.count_expired()
    assert len(said()) == 1
    now[0] += 2 * DAY
    app.state.count_expired()
    assert len(said()) == 2
    assert staged(app) == [folder]
