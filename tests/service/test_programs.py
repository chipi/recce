"""The programs a person downloads in the app: the routes, and a pass that needs one (ADR-0044).

The makers are a stand-in with small generated archives, the server of this computer a fake."""

from __future__ import annotations

import hashlib
import io
import json
import sys
import threading
import time
import zipfile

import httpx
import pytest
from fastapi.testclient import TestClient
from svc_helpers import AUTH, HEADER, make_app, upload
from test_fullpass import SERVER_TOKEN, FakeServer

from recon import local, tools
from recon.local import link
from recon.service import programs_api, servers
from recon.tools import catalog

API = "/api/v1"
LOCAL = "https://127.0.0.1:20001"
HERE = ("127.0.0.1", 50000)
AWAY = ("10.0.0.7", 50000)
BASE_STAGES = ["mesh/tsdf", "mesh/textured", "sfm/colmap", "datasheet/full"]

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="not on Windows yet")


def _archive(name: str) -> bytes:
    held = io.BytesIO()
    with zipfile.ZipFile(held, "w") as z:
        z.writestr(f"{name}_run", f"#!/bin/sh\n# {name}\n")
    return held.getvalue()


ARCHIVES = {name: _archive(name) for name in ("openmvs", "brush")}


def _list(version: str = "2.0.0") -> dict:
    programs = {
        name: {
            "title": title,
            "version": version,
            "licence": licence,
            "page": f"https://github.com/example/{name}/releases/tag/v{version}",
            "platforms": {
                "linux-x86_64": {
                    "url": f"https://github.com/example/{name}/{name}.zip",
                    "size": len(ARCHIVES[name]),
                    "sha256": hashlib.sha256(ARCHIVES[name]).hexdigest(),
                    "format": "zip",
                    "executables": [f"{name}_run"],
                    "bin": "",
                    "unpacked_size": 1000,
                }
            },
        }
        for name, title, licence in (
            ("openmvs", "OpenMVS", "AGPL-3.0"),
            ("brush", "Brush", "Apache-2.0"),
        )
    }
    return catalog.parse(json.dumps({"schema": 1, "programs": programs}))


class Makers:
    """What the download asks: `fail` says how it goes wrong, `hold` stops it half-way."""

    def __init__(self) -> None:
        self.fail: str | None = None
        self.hold: threading.Event | None = None
        self.asked: list[str] = []
        self.transport = httpx.MockTransport(self.answer)

    def answer(self, request: httpx.Request) -> httpx.Response:
        self.asked.append(request.url.path)
        name = request.url.path.split("/")[-1].removesuffix(".zip")
        data = ARCHIVES[name]
        if self.fail == "network":
            raise httpx.ConnectError("no route", request=request)
        if self.fail == "gone":
            return httpx.Response(404)
        if self.fail == "wrong":
            data = bytes(len(data))
        hold = self.hold

        def body():
            yield data[:10]
            if hold is not None:
                hold.wait(10)
            yield data[10:]

        return httpx.Response(200, content=body())


class Node(FakeServer):
    """The server of this computer with its one node, as `GET nodes` answers."""

    def __init__(self) -> None:
        super().__init__()
        self.stages, self.backends = list(BASE_STAGES), ["cpu", "mps"]
        self.memory_gb, self.state = 16.0, "idle"
        self.passes_running: list = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/server/v1/nodes":
            node = {
                "id": "n1",
                "name": "This computer",
                "state": self.state,
                "stages": self.stages,
                "backends": self.backends,
                "memory_gb": self.memory_gb,
                "behind": [],
            }
            return httpx.Response(
                200, json={"nodes": [node], "queue": [], "offered_stages": self.stages}
            )
        return super().handle(request)


class Compute:
    """A supervisor whose node finds a program as soon as it is told to look."""

    def __init__(self, home, node: Node) -> None:
        self.home, self.node = home, node
        self.looks = True

    def status(self) -> dict:
        server_id = link.read(self.home).get("server_id")
        return {"state": "ready", "reason": None, "detail": None, "server_id": server_id}

    def programs_changed(self) -> None:
        if not self.looks:
            return
        installed = tools.state(self.home, **programs_api._listed())
        found = [programs_api.STAGE[n] for n, s in installed.items() if s.installed]
        self.node.stages = [*BASE_STAGES, *found]

    def passes(self) -> list:
        return self.node.passes_running

    def stop(self) -> None:
        pass


@pytest.fixture
def makers(monkeypatch):
    made = Makers()
    for key, value in (
        ("programs", _list()),
        ("platform", "linux-x86_64"),
        ("transport", made.transport),
    ):
        monkeypatch.setitem(programs_api.SOURCE, key, value)
    monkeypatch.setattr(programs_api, "READY_S", 2.0)
    return made


@pytest.fixture
def node():
    return Node()


@pytest.fixture
def home(tmp_path):
    (tmp_path / "home").mkdir()
    return tmp_path / "home"


@pytest.fixture
def app(tmp_path, home, node, makers):
    return make_app(tmp_path, server_client_factory=node.client, poll_interval_s=0.01)


@pytest.fixture
def linked(home):
    entry = servers.add(home, LOCAL, SERVER_TOKEN, label="This computer", make_default=True)
    link.write(home, {"port": 20001, "server_id": entry["id"]})
    return entry


@pytest.fixture
def compute(home, node, monkeypatch, linked):
    made = Compute(home, node)
    monkeypatch.setitem(local._ACTIVE, home, made)
    return made


@pytest.fixture
def client(app):
    with TestClient(app, headers=AUTH, client=HERE) as c:
        yield c


def photographs(client, depth: bool = False, count: int = 3) -> str:
    pid = client.post(f"{API}/projects", json={"name": "Wall"}).json()["id"]
    run = client.post(f"{API}/projects/{pid}/runs", json={"manifest": HEADER}).json()["run_id"]
    for i in range(1, count + 1):
        assert upload(client, pid, run, i, depth=depth).status_code == 202
    client.app.state.drain(pid)
    return pid


def one(client, name: str) -> dict:
    listed = client.get(f"{API}/programs")
    assert listed.status_code == 200, listed.text
    return next(p for p in listed.json()["programs"] if p["name"] == name)


def until(what, seconds: float = 20):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if found := what():
            return found
        time.sleep(0.02)
    raise AssertionError("it did not happen")


def settled(client, name: str) -> dict:
    return until(lambda: (p := one(client, name))["download"] is None and p)


def get(client, name: str) -> dict:
    assert client.post(f"{API}/programs/{name}/download").status_code == 200
    return settled(client, name)


def full_pass(client, pid: str, **body) -> httpx.Response:
    return client.post(f"{API}/projects/{pid}/full-pass", json=body)


ROUTES = [
    ("GET", "/programs"),
    ("POST", "/programs/openmvs/download"),
    ("DELETE", "/programs/openmvs/download"),
    ("DELETE", "/programs/openmvs"),
]


@pytest.mark.parametrize(("method", "path"), ROUTES)
def test_a_studio_without_local_compute_refuses_in_words(client, method, path):
    r = client.request(method, API + path)
    assert (r.status_code, r.json()["detail"]) == (409, programs_api.NOT_IN_APP)


@pytest.mark.parametrize(("method", "path"), ROUTES)
def test_only_this_computer_and_only_the_studios_own_token(app, compute, method, path):
    with TestClient(app, headers=AUTH, client=AWAY) as away:
        r = away.request(method, API + path)
        assert (r.status_code, r.json()["detail"]) == (403, programs_api.NOT_HERE)
    with TestClient(app, client=HERE) as c:
        assert c.request(method, API + path).status_code == 401
        code = c.post(f"{API}/pairing/start", headers=AUTH).json()["code"]
        token = c.post(f"{API}/pair", json={"code": code, "client_name": "Phone"}).json()["token"]
        r = c.request(method, API + path, headers={"Authorization": f"Bearer {token}"})
        assert r.status_code == 403


def test_a_download_is_listed_fetched_and_removed(client, compute, makers, home):
    before = one(client, "openmvs")
    assert before == before | {
        "title": "OpenMVS",
        "version": "2.0.0",
        "licence": "AGPL-3.0",
        "page": "https://github.com/example/openmvs/releases/tag/v2.0.0",
        "size": len(ARCHIVES["openmvs"]),
        "state": "download",
        "installed": False,
        "older": [],
        "download": None,
        "error": None,
    }
    done = get(client, "openmvs")
    assert (done["installed"], done["state"], done["error"]) == (True, "installed", None)
    assert "mesh/openmvs" in compute.node.stages
    assert client.delete(f"{API}/programs/openmvs").status_code == 200
    assert one(client, "openmvs")["installed"] is False
    assert "mesh/openmvs" not in compute.node.stages


def test_an_older_version_is_named_and_removed_with_the_rest(client, compute, home, monkeypatch):
    get(client, "openmvs")
    monkeypatch.setitem(programs_api.SOURCE, "programs", _list("2.1.0"))
    shown = one(client, "openmvs")
    assert shown["installed"] is False
    assert [o["version"] for o in shown["older"]] == ["2.0.0"]
    assert shown["older"][0]["size"] > 0
    assert client.delete(f"{API}/programs/openmvs").status_code == 200
    assert not (home / "tools" / "openmvs").exists()


@pytest.mark.parametrize(
    ("fail", "error", "retry"),
    [
        ("network", tools.NoNetworkError, True),
        ("wrong", tools.WrongFileError, True),
        ("gone", tools.FileGoneError, False),
    ],
)
def test_each_failure_is_its_sentence(client, compute, makers, fail, error, retry):
    makers.fail = fail
    done = get(client, "openmvs")
    assert done["error"] == {"sentence": error.sentence, "retry": retry}
    assert done["installed"] is False
    makers.fail = None
    assert get(client, "openmvs")["installed"] is True


def test_one_download_at_a_time_it_is_activity_and_can_be_cancelled(client, compute, makers):
    makers.hold = threading.Event()
    assert client.post(f"{API}/programs/openmvs/download").status_code == 200
    assert client.post(f"{API}/programs/openmvs/download").status_code == 200
    until(lambda: makers.asked)
    shown = one(client, "openmvs")["download"]
    assert shown["phase"] == "downloading"
    assert shown["total"] == len(ARCHIVES["openmvs"])
    items = client.get(f"{API}/activity").json()["items"]
    assert [(i["kind"], i["label"]) for i in items] == [
        ("program_download", "Recce is downloading OpenMVS")
    ]
    r = client.delete(f"{API}/programs/openmvs")
    assert (r.status_code, r.json()["detail"]) == (409, programs_api.STILL_DOWNLOADING)
    assert client.delete(f"{API}/programs/openmvs/download").status_code == 200
    makers.hold.set()
    done = settled(client, "openmvs")
    assert (done["installed"], done["error"]) == (False, None)
    assert len(makers.asked) == 1
    assert client.get(f"{API}/activity").json()["items"] == []


def test_a_closing_studio_stops_its_download(app, compute, makers, home):
    makers.hold = threading.Event()
    with TestClient(app, headers=AUTH, client=HERE) as c:
        c.post(f"{API}/programs/openmvs/download")
        until(lambda: makers.asked)
        threading.Timer(0.2, makers.hold.set).start()
    assert not [t for t in threading.enumerate() if t.name == "download-openmvs"]
    assert not tools.state(home, **programs_api._listed())["openmvs"].installed


def test_a_program_is_not_removed_under_a_running_pass(client, compute):
    get(client, "openmvs")
    compute.node.passes_running = [("sj-1", 0.5)]
    r = client.delete(f"{API}/programs/openmvs")
    assert (r.status_code, r.json()["detail"]) == (409, programs_api.IN_USE)


def test_a_pass_without_a_program_asks_before_anything_is_sent(client, compute, node):
    pid = photographs(client)
    r = full_pass(client, pid)
    assert r.status_code == 409, r.text
    said = r.json()["detail"]
    assert said["code"] == "programs_needed"
    assert said["message"] == "This model needs OpenMVS, which this computer does not have yet."
    (needed,) = said["programs"]
    assert needed == needed | {
        "name": "openmvs",
        "licence": "AGPL-3.0",
        "version": "2.0.0",
        "size": len(ARCHIVES["openmvs"]),
        "purpose": "It builds the surface of a model from photographs.",
    }
    assert (node.jobs, node.puts) == ([], [])
    assert client.get(f"{API}/projects/{pid}/jobs").json() == []
    get(client, "openmvs")
    assert full_pass(client, pid).status_code == 200
    until(lambda: node.jobs)


def test_two_programs_are_asked_for_at_once(client, compute):
    pid = photographs(client)
    said = full_pass(client, pid, products=["mesh_dense", "splat"]).json()["detail"]
    assert [p["name"] for p in said["programs"]] == ["openmvs", "brush"]
    assert said["message"].startswith("This model needs OpenMVS and Brush,")


def test_a_computer_that_cannot_make_splats_is_offered_no_brush(client, compute, node):
    node.backends = ["cpu"]
    pid = photographs(client)
    shown = one(client, "brush")
    assert (shown["state"], shown["note"]) == ("unsuitable", programs_api.NO_SPLATS)
    r = client.post(f"{API}/programs/brush/download")
    assert (r.status_code, r.json()["detail"]) == (409, programs_api.NO_SPLATS)
    r = full_pass(client, pid, products=["mesh_dense", "splat"])
    assert (r.status_code, r.json()["detail"]) == (409, programs_api.NO_SPLATS)
    nodes = client.get(f"{API}/nodes").json()
    assert nodes["programs"]["splat/brush"] == {
        "program": "brush",
        "state": "unsuitable",
        "why": programs_api.NO_SPLATS,
    }
    assert nodes["programs"]["mesh/openmvs"]["state"] == "download"


def test_brush_is_not_offered_before_the_node_has_said_what_it_has(client, compute, node):
    node.state = "offline"
    shown = one(client, "brush")
    assert (shown["state"], shown["note"]) == ("unsuitable", programs_api.NOT_LOOKED_AT)
    assert one(client, "openmvs")["state"] == "download"
    r = full_pass(client, photographs(client))
    assert (r.status_code, r.json()["detail"]) == (409, programs_api.GETTING_READY)


def test_too_little_memory_is_said_before_any_download(client, compute, node):
    node.memory_gb = 4.0
    pid = photographs(client)
    r = full_pass(client, pid)
    assert r.status_code == 409
    assert r.json()["detail"] == (
        "This computer does not have enough memory for this model: the dense mesh needs about 5 GB"
        " for 3 photographs, and it has 4 GB for a model. The cameras alone fit: run them with the"
        " workflow Cameras only. The photographs, the preview and export still work."
    )
    assert node.jobs == []
    assert one(client, "openmvs")["warning"].startswith(
        "This computer gives a model 4 GB of memory and a dense mesh needs at least 5 GB"
    )


def test_a_pass_from_another_machine_gets_words(app, compute):
    with TestClient(app, headers=AUTH, client=AWAY) as away:
        pid = photographs(away)
        r = full_pass(away, pid)
    said = programs_api.OPEN_ON_COMPUTER.format(titles="OpenMVS")
    assert (r.status_code, r.json()["detail"]) == (409, said)


def test_a_phone_gets_words(client, compute, node):
    pid = photographs(client)
    client.put(f"{API}/studio-settings", json={"phones_run_passes": True})
    code = client.post(f"{API}/pairing/start").json()["code"]
    token = client.post(f"{API}/pair", json={"code": code, "client_name": "P"}).json()["token"]
    r = client.post(
        f"{API}/projects/{pid}/phone/start/full-pass",
        json={"seen": None},
        headers={"Authorization": f"Bearer {token}"},
    )
    said = programs_api.OPEN_ON_COMPUTER.format(titles="OpenMVS")
    assert (r.status_code, r.json()["detail"]) == (409, said)
    assert node.jobs == []


def test_a_pass_on_another_server_never_asks(client, compute, home, node):
    other = servers.add(home, "https://elsewhere.test:9000", SERVER_TOKEN)
    servers.set_default(home, other["id"])
    pid = photographs(client)
    assert full_pass(client, pid).status_code == 200


def test_an_installed_program_a_busy_node_has_not_found_yet(client, compute, node):
    compute.looks = False
    node.state = "busy"
    get(client, "openmvs")
    pid = photographs(client)
    r = full_pass(client, pid)
    said = programs_api.STILL_WORKING.format(title="OpenMVS")
    assert (r.status_code, r.json()["detail"]) == (409, said)


def test_adding_a_splat_to_a_pass_asks_for_brush(client, compute, node):
    get(client, "openmvs")
    pid = photographs(client)
    started = full_pass(client, pid, products=["mesh_dense"])
    assert started.status_code == 200, started.text
    until(lambda: client.get(f"{API}/projects/{pid}/jobs").json()[0]["state"] == "done")
    r = full_pass(client, pid, add=["splat"])
    assert r.status_code == 409, r.text
    assert [p["name"] for p in r.json()["detail"]["programs"]] == ["brush"]


def test_photographs_with_depth_need_no_program(client, compute):
    pid = photographs(client, depth=True)
    assert full_pass(client, pid, products=["mesh_textured"]).status_code == 200


def test_a_program_is_not_removed_while_the_passes_cannot_be_asked(client, compute):
    get(client, "openmvs")
    compute.node.passes_running = None
    r = client.delete(f"{API}/programs/openmvs")
    assert (r.status_code, r.json()["detail"]) == (409, programs_api.PASSES_UNKNOWN)
    assert one(client, "openmvs")["installed"]


def test_a_close_waits_for_all_its_downloads_together(tmp_path, monkeypatch):
    monkeypatch.setattr(programs_api, "CLOSE_S", 0.5, raising=False)
    release = threading.Event()
    programs = programs_api.Programs(tmp_path, None, lambda *a: None)
    for name in ("openmvs", "brush"):
        job = programs._jobs[name] = programs_api._Job(total=1)
        job.thread = threading.Thread(target=release.wait, args=(30,), daemon=True)
        job.thread.start()
    began = time.monotonic()
    programs.close()
    took = time.monotonic() - began
    release.set()
    assert took < 1.0
