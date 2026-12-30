"""What each release leaves on a person's machines is opened by the code of today: a project with
a preview, a finished pass and its record, the server's database and a node's settings file.

A change of a file format that fails here would fail on a person's machine. The fixtures are made
once, by scripts/make_release_fixture.py on the release's own code, and are never made again."""

import hashlib
import json
import tarfile
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from recon.agent import settings
from recon.agent.runner import Agent
from recon.project import ProjectStore
from recon.server import ServerConfig
from recon.server import create_app as create_server
from recon.service import create_app as create_studio
from recon.service import pass_record
from recon.stages import STAGES

RELEASES = sorted((Path(__file__).parent / "fixtures" / "releases").glob("*/fixture.tar.xz"))
API = "/api/v1"
TOKEN = "launch-token-for-tests"  # noqa: S105
SERVER = "http://recce.test:9000"
# As scripts/make_release_fixture.py gave them to the fixture's server, which holds their hashes.
STUDIO_TOKEN = "release-fixture-studio"  # noqa: S105


def test_there_is_a_fixture_of_every_release_since_the_first_one():
    assert [p.parent.name for p in RELEASES][:1] == ["0.2"]


@pytest.fixture(params=RELEASES, ids=lambda p: p.parent.name)
def release(request, tmp_path):
    with tarfile.open(request.param) as tar:
        tar.extractall(tmp_path / "release", filter="data")
    folder = tmp_path / "release"
    return folder, json.loads((folder / "release.json").read_text())


@pytest.fixture
def server(release):
    folder, _ = release
    return create_server(ServerConfig(root=folder / "server"))


def client(app, token, base=f"{SERVER}/server/v1/"):
    return TestClient(app, base_url=base, headers={"Authorization": f"Bearer {token}"})


@pytest.fixture
def studio(release, server, tmp_path):
    folder, _ = release
    app = create_studio(
        projects_dir=folder / "projects",
        home=tmp_path / "studio-home",
        launch_token=TOKEN,
        server_client_factory=lambda _server, _token: client(server, STUDIO_TOKEN),
        poll_interval_s=0.01,
        source_roots=[],
        import_from=[],
    )
    with TestClient(app, headers={"Authorization": f"Bearer {TOKEN}"}) as c:
        yield c


def ok(response):
    assert response.status_code == 200, response.text
    return response.json()


def test_the_project_opens_and_its_preview_and_pass_show(release, studio):
    _, about = release
    project = f"{API}/projects/{about['project']}"
    assert [p["id"] for p in ok(studio.get(f"{API}/projects"))] == [about["project"]]
    assert ok(studio.get(project))["workflow"]["id"] == "iphone"
    assert len(ok(studio.get(f"{project}/preview"))["cameras"]) == about["photographs"]
    sheet = ok(studio.get(f"{project}/datasheet"))
    assert sheet["kind"] == "full"
    shown = [p for p in sheet["products"] if p.get("path")]
    assert {"mesh", "mesh_textured"} <= {p["kind"] for p in shown}
    for product in shown:
        assert studio.get(f"{project}/files/{product['path']}").content
    (job,) = ok(studio.get(f"{project}/jobs"))
    assert job["state"] == "done"
    assert ok(studio.get(f"{project}/scale"))["references"]
    assert ok(studio.get(f"{project}/measurements"))["measurements"]


def test_the_record_reads(release, studio):
    folder, about = release
    (held,) = ProjectStore(folder / "projects", create=False).list()
    record = pass_record.read(held.reconstruction(about["pass"]))
    assert record["recce"]["version"] == about["recce"]
    assert record["workflow"]["id"] == "iphone"
    assert record["steps"]["fused"]["settings"]["min_confidence"] == {
        "value": 1,
        "default": True,
    }
    assert len(record["photos"]["sent"]) == about["photographs"]
    hashes = {p["sha256"] for p in held.photos()}
    assert {p["sha256"] for p in record["photos"]["sent"]} == hashes
    assert record["stages"]["mesh/tsdf"]["version"]
    assert record["stages"]["mesh/tsdf"]["params"]["voxel_length"]["value"] == 0.02
    assert record["scale"]["references"][0]["distance_m"] == 0.4


def test_an_addition_to_the_pass_can_be_planned(release, server, studio):
    _, about = release
    project = f"{API}/projects/{about['project']}"
    coordinator = server.state.coordinator
    node = client(server, "a-dense-node")
    coordinator.add_token(_hash("a-dense-node"), "dense")
    stages = ["sfm/colmap", "mesh/openmvs", "datasheet/full", "mesh/tsdf", "mesh/textured"]
    body = {"name": "dense", "stages": stages, "backends": ["cpu"], "memory_gb": 64}
    body["versions"] = {s: _version(s) for s in stages}
    assert node.post("agents/register", json=body).status_code == 200
    ok(studio.post(f"{API}/server", json={"server": SERVER, "token": STUDIO_TOKEN}))
    answer = ok(studio.post(f"{project}/full-pass", json={"add": ["dense"]}))
    assert isinstance(answer["redo"], bool)
    url = f"{project}/jobs/{answer['job_id']}"
    deadline = time.monotonic() + 30
    while (
        not ProjectStore(release[0] / "projects").get(about["project"]).server_job(answer["job_id"])
    ):
        assert time.monotonic() < deadline, ok(studio.get(url))
        time.sleep(0.02)
    assert ok(studio.post(f"{url}/cancel"))["state"] == "cancelled"


def test_the_server_starts_with_its_database_and_knows_its_job(release, server):
    folder, about = release
    (held,) = ProjectStore(folder / "projects", create=False).list()
    studio_of = client(server, STUDIO_TOKEN)
    assert studio_of.get("health").status_code == 200
    assert studio_of.get(f"jobs/{held.server_job(about['job'])}").json()["state"] == "done"


def test_the_node_starts_with_its_settings_file(release, server, tmp_path):
    folder, _ = release
    node = settings.load(folder / "node" / "agent.toml")
    assert node.server == SERVER and node.stages
    agent = Agent(
        client(server, node.token, SERVER),
        cache_dir=tmp_path / "cache",
        name=node.name,
        allowed=node.stages,
        node_id=node.node_id,
    )
    assert agent.register()
    assert [n["name"] for n in server.state.coordinator.nodes()].count(node.name) == 1


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _version(stage: str) -> str:
    return STAGES[stage].version
