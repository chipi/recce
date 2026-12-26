"""`GET /activity`: what the Studio is working at, which the desktop app asks before it quits."""

import threading
import time
from contextlib import contextmanager

import httpx
import pytest
from fastapi.testclient import TestClient
from svc_helpers import AUTH, HEADER, LiveServer, make_app, upload
from test_fullpass import FakeServer, start
from test_import import folder_of
from test_intake import begin, send, shot
from test_storage import Stops, captured, place, put

from recon.project import ProjectStore
from recon.service import activity
from recon.service import app as app_mod

API = "/api/v1"


@pytest.fixture
def live(app):
    with LiveServer(app) as srv, httpx.Client(base_url=srv.url, headers=AUTH, timeout=30) as c:
        yield c


def items(client) -> list[dict]:
    got = client.get(f"{API}/activity")
    assert got.status_code == 200, got.text
    return got.json()["items"]


def made(client, name="Kitchen") -> str:
    return client.post(f"{API}/projects", json={"name": name}).json()["id"]


def until(predicate, timeout=20):
    deadline = time.monotonic() + timeout
    while not (got := predicate()):
        assert time.monotonic() < deadline, "it did not happen"
        time.sleep(0.02)
    return got


class Hold:
    """Stops the work at a call until the test has looked."""

    def __init__(self) -> None:
        self.entered, self.go = threading.Event(), threading.Event()

    def before(self, real):
        def held(*args, **kwargs):
            self.entered.set()
            assert self.go.wait(20)
            return real(*args, **kwargs)

        return held


@pytest.fixture
def hold():
    held = Hold()
    yield held
    held.go.set()


@contextmanager
def aside(work):
    """A request made while the test looks at what runs."""
    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    yield
    thread.join(30)


def said(client, kind: str) -> dict:
    [item] = [i for i in items(client) if i["kind"] == kind]
    return item


def test_an_idle_studio_has_no_work(client, project):
    assert items(client) == []


def test_only_the_studio_is_told(client):
    code = client.post(f"{API}/pairing/start").json()["code"]
    token = client.post(f"{API}/pair", json={"code": code, "client_name": "p"}).json()["token"]
    got = client.get(f"{API}/activity", headers={"Authorization": f"Bearer {token}"})
    assert got.status_code == 403
    assert client.get(f"{API}/activity", headers={"Authorization": ""}).status_code == 401


def test_a_folders_import(client, tmp_path, monkeypatch, hold):
    pid = made(client)
    folder = folder_of(tmp_path, {f"{n}.jpg": shot(n) for n in range(1, 4)})
    monkeypatch.setattr(app_mod, "store_upload", hold.before(app_mod.store_upload))
    assert client.post(f"{API}/projects/{pid}/import", json={"folder": str(folder)}).is_success
    assert hold.entered.wait(20)
    item = said(client, "import")
    assert item["label"] == "An import into Kitchen"
    assert item["project"] == {"id": pid, "name": "Kitchen"}
    assert item["catalog"]["name"]
    hold.go.set()
    until(lambda: not items(client))


def test_an_upload_arriving_then_being_taken_in(app, live, monkeypatch, hold):
    pid = made(live)
    url = begin(live, pid)
    assert send(live, url, "a.jpg", shot(1), index=1).status_code == 200
    assert said(live, "upload_arriving")["label"] == "Files are arriving for Kitchen"
    monkeypatch.setattr(app_mod, "store_upload", hold.before(app_mod.store_upload))
    assert live.post(f"{url}/finish").status_code == 200
    assert hold.entered.wait(20)
    assert [i["kind"] for i in items(live)] == ["upload_intake"]
    assert said(live, "upload_intake")["label"] == "Taking in an upload into Kitchen"
    hold.go.set()
    until(lambda: not items(live))


def test_an_upload_gone_quiet_is_not_arriving(client, monkeypatch):
    pid = made(client)
    send(client, begin(client, pid), "a.jpg", shot(1), index=1)
    monkeypatch.setattr(activity, "ARRIVING_S", 0.0)
    assert items(client) == []


def test_an_upload_being_checked_before_it_is_imported(live, monkeypatch, hold):
    pid = made(live)
    url = begin(live, pid)
    send(live, url, "a.jpg", shot(1), index=1)
    monkeypatch.setattr(app_mod, "why_unreadable", hold.before(app_mod.why_unreadable))
    with aside(lambda: live.post(f"{url}/finish")):
        assert hold.entered.wait(20)
        assert [i["kind"] for i in items(live)] == ["upload_intake"]
        hold.go.set()


def test_an_upload_into_a_catalog_that_is_not_open(client):
    pid = made(client)
    first = client.get(f"{API}/catalogs").json()["catalogs"][0]["name"]
    send(client, begin(client, pid), "a.jpg", shot(1), index=1)
    other = client.post(f"{API}/catalogs", json={"name": "Other"}).json()["catalogs"][-1]
    assert client.post(f"{API}/catalogs/{other['id']}/open").is_success
    item = said(client, "upload_arriving")
    assert (item["project"]["id"], item["catalog"]["name"]) == (pid, first)


def test_a_phones_photograph_while_it_is_stored(live, monkeypatch, hold):
    pid = made(live)
    run = live.post(f"{API}/projects/{pid}/runs", json={"manifest": HEADER}).json()["run_id"]
    assert items(live) == [], "an open capture run alone is not work"
    monkeypatch.setattr(app_mod, "store_upload", hold.before(app_mod.store_upload))
    with aside(lambda: upload(live, pid, run, 1)):
        assert hold.entered.wait(20)
        assert said(live, "upload_arriving")["project"]["id"] == pid
        hold.go.set()
    until(lambda: [i["kind"] for i in items(live)] == ["capture_open"])
    assert live.post(f"{API}/projects/{pid}/runs/{run}/end").is_success
    until(lambda: not items(live))


def test_a_capture_between_two_photographs(live, monkeypatch):
    pid = made(live)
    run = live.post(f"{API}/projects/{pid}/runs", json={"manifest": HEADER}).json()["run_id"]
    assert upload(live, pid, run, 1).status_code == 202
    item = until(lambda: [i for i in items(live) if i["kind"] == "capture_open"])[0]
    assert item["label"] == "A capture into Kitchen is open"
    assert item["project"]["id"] == pid
    monkeypatch.setattr(activity, "CAPTURE_S", 0.0)
    assert items(live) == [], "quiet for longer: the capture may be over"


def test_a_share_being_published(live, monkeypatch, hold):
    pid = made(live)
    monkeypatch.setattr(app_mod, "_check_share_options", hold.before(app_mod._check_share_options))
    with aside(lambda: live.post(f"{API}/projects/{pid}/shares", json={})):
        assert hold.entered.wait(20)
        assert said(live, "share")["label"] == "A share of Kitchen is being published"
        hold.go.set()
    until(lambda: not items(live))


def test_an_export(live, monkeypatch, hold):
    pid = made(live)
    monkeypatch.setattr(ProjectStore, "export", hold.before(ProjectStore.export))
    with aside(lambda: live.get(f"{API}/projects/{pid}/export")):
        assert hold.entered.wait(20)
        assert said(live, "export")["label"] == "An export of Kitchen is being written"
        hold.go.set()
    until(lambda: not items(live))


def test_an_archive_import(live, monkeypatch, hold):
    pid = made(live)
    archive = live.get(f"{API}/projects/{pid}/export").content
    real = ProjectStore.import_archive
    monkeypatch.setattr(ProjectStore, "import_archive", hold.before(real))
    send_it = lambda: live.post(  # noqa: E731
        f"{API}/projects/import-archive", files={"file": ("a.zip", archive)}
    )
    with aside(send_it):
        assert hold.entered.wait(20)
        item = said(live, "archive_import")
        assert item["label"].startswith("An archive is being imported into the catalog ")
        hold.go.set()
    until(lambda: not items(live))


def test_a_check_of_the_stored_files(live, monkeypatch, hold):
    pid = made(live)
    monkeypatch.setattr(
        app_mod.inventory, "verify_files", hold.before(app_mod.inventory.verify_files)
    )
    with aside(lambda: live.post(f"{API}/projects/{pid}/verify")):
        assert hold.entered.wait(20)
        assert said(live, "check")["label"] == "A check of the stored files of Kitchen"
        hold.go.set()
    until(lambda: not items(live))


def test_a_full_pass_until_its_server_has_it(tmp_path, monkeypatch, hold):
    app = make_app(tmp_path, server_client_factory=FakeServer().client, poll_interval_s=0.01)
    monkeypatch.setattr(app_mod, "run_full_pass", hold.before(app_mod.run_full_pass))
    with TestClient(app, headers=AUTH) as c:
        pid = made(c)
        run = c.post(f"{API}/projects/{pid}/runs", json={"manifest": HEADER}).json()["run_id"]
        for i in (1, 2, 3):
            assert upload(c, pid, run, i).status_code == 202
        assert c.post(f"{API}/projects/{pid}/runs/{run}/end").is_success
        start(c, pid)
        assert hold.entered.wait(20)
        assert said(c, "full_pass_send")["label"] == "Sending a full pass of Kitchen to its server"
        hold.go.set()
        until(lambda: not items(c))


def test_a_move_between_disks(tmp_path):
    stops = Stops()
    with TestClient(make_app(tmp_path, move_checkpoint=stops), headers=AUTH) as c:
        captured(c)
        (tmp_path / "disk").mkdir()
        stops.at, stops.crash = ("renaming", ""), False
        got = put(c, "originals", place(c, tmp_path, tmp_path / "disk", "moved"))
        assert got.status_code in (200, 202), got.text
        assert stops.held.wait(20)
        item = said(c, "move")
        assert item["label"].startswith("A move between disks: originals of the catalog ")
        assert item["catalog"]["id"] and item["project"] is None
        stops.go.set()
        until(lambda: not items(c))


def test_files_being_brought_back(app, client):
    catalog = client.get(f"{API}/catalogs").json()["open"]
    with app.state.moves.returning(catalog):
        assert said(client, "move")["label"].startswith("Files are being moved or copied")
    assert items(client) == []


@pytest.mark.parametrize(
    ("method", "path", "kind"),
    [
        ("POST", "/api/v1/projects/p/uploads/u/videos", "upload_arriving"),
        ("GET", "/api/v1/projects/p/model-export", "export"),
        ("GET", "/api/v1/projects/p/model-export/key", "export"),
        ("GET", "/api/v1/projects/p/export/key", "export"),
        ("POST", "/api/v1/projects/p/shares", "share"),
        ("GET", "/api/v1/projects/p/shares", None),
        ("POST", "/api/v1/moves/m/old-copies/take-in", "take_in"),
        ("GET", "/api/v1/projects/p/uploads/u/files", None),
    ],
)
def test_the_requests_that_are_counted(method, path, kind):
    found = activity.Watched._match({"method": method, "path": path})
    assert (found[0] if found else None) == kind
