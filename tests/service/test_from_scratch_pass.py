"""The Studio's side of a full pass computed from scratch: asked of a server that can, refused
against one that would silently reuse, and written on the Studio's record of the job."""

import json

import httpx
import pytest
from fastapi.testclient import TestClient
from svc_helpers import AUTH, HEADER, make_app, upload
from test_fullpass import API, FakeServer, link, wait_for

from recon.project import Project


class NewServer(FakeServer):
    def handle(self, request: httpx.Request) -> httpx.Response:
        response = super().handle(request)
        if not request.url.path.endswith("/health"):
            return response
        return httpx.Response(200, json=response.json() | {"features": ["from_scratch"]})


@pytest.fixture
def studio(tmp_path):
    def build(fake: FakeServer):
        app = make_app(tmp_path, server_client_factory=fake.client, poll_interval_s=0.01)
        client = TestClient(app, headers=AUTH).__enter__()
        opened.append(client)
        pid = client.post(f"{API}/projects", json={"name": "Room"}).json()["id"]
        run = client.post(f"{API}/projects/{pid}/runs", json={"manifest": HEADER}).json()["run_id"]
        for i in (1, 2, 3):
            assert upload(client, pid, run, i).status_code == 202
        link(client)
        return client, pid

    opened: list[TestClient] = []
    yield build
    for client in opened:
        client.__exit__(None, None, None)


def _recorded(tmp_path, job_id) -> tuple[dict, list[str]]:
    """What the job was started with, and the project's log."""
    (path,) = (tmp_path / "projects").glob(f"*/recce/jobs/{job_id}.json")
    with Project(path.parents[2]).db() as conn:
        said = [row["what"] for row in conn.execute("select what from history")]
    return json.loads(path.read_text()), said


@pytest.mark.parametrize("asked", [True, False])
def test_from_scratch_reaches_the_servers_job_and_is_recorded(studio, tmp_path, asked):
    fake = NewServer()
    client, pid = studio(fake)

    r = client.post(f"{API}/projects/{pid}/full-pass", json={"from_scratch": asked})

    assert r.status_code == 200, r.text
    job_id = r.json()["job_id"]
    assert wait_for(client, pid, job_id)["state"] == "done"
    assert fake.jobs[0]["params"].get("from_scratch") is (True if asked else None)
    started_with, log = _recorded(tmp_path, job_id)
    assert started_with.get("from_scratch") is (True if asked else None)
    assert (f"full pass {job_id}: computed from scratch" in log) is asked


def test_a_server_that_would_reuse_is_refused_with_a_sentence(studio):
    fake = FakeServer()
    client, pid = studio(fake)

    r = client.post(f"{API}/projects/{pid}/full-pass", json={"from_scratch": True})

    assert r.status_code == 409
    assert "is older than this option" in r.json()["detail"]
    assert client.get(f"{API}/projects/{pid}/jobs").json() == []
    assert fake.jobs == []


def test_from_scratch_is_not_combined_with_add(studio):
    fake = NewServer()
    client, pid = studio(fake)

    r = client.post(
        f"{API}/projects/{pid}/full-pass", json={"from_scratch": True, "add": ["splat"]}
    )

    assert r.status_code == 422
    assert "keeps that pass's cameras" in r.json()["detail"]
    assert fake.jobs == []
