import pytest
from fastapi.testclient import TestClient
from svc_helpers import AUTH, HEADER, LiveServer, make_app


@pytest.fixture
def app(tmp_path):
    return make_app(tmp_path)


@pytest.fixture
def client(app):
    with TestClient(app, headers=AUTH) as c:
        yield c


@pytest.fixture
def project(client):
    return client.post("/api/v1/projects", json={"name": "Test place"}).json()["id"]


@pytest.fixture
def run(client, project):
    resp = client.post(
        f"/api/v1/projects/{project}/runs",
        json={"kind": "capture_set", "device": "test", "manifest": HEADER},
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["run_id"]


@pytest.fixture
def live(app):
    with LiveServer(app) as srv:
        yield srv
