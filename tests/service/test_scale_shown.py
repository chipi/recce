"""The size a person gave is what the served datasheet and a new share say."""

import io
import json
import zipfile

import httpx
import pytest
from fastapi.testclient import TestClient
from svc_helpers import AUTH, HEADER, make_app, upload
from test_fullpass import DATASHEET, SERVER, SERVER_TOKEN, FakeServer, start, wait_for
from test_measure import fake_full, refer

API = "/api/v1"
ALONE = (
    "Built from the photographs alone: the size is unknown until a known distance or a marker"
    " sets it, and surfaces without texture are missing."
)
UNSIZED = DATASHEET | {
    "scale": {"state": "arbitrary", "statement": "Size unknown."},
    "limits": [ALONE],
}


class Sharing(FakeServer):
    """A server that gives every share its own id, as a real one does."""

    def handle(self, request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/shares"):
            self.shares.append(json.loads(request.content))
            share = f"{len(self.shares):022d}"
            return httpx.Response(200, json={"share_id": share, "url": f"/s/{share}/"})
        return super().handle(request)


@pytest.fixture
def fake():
    server = Sharing()
    server.sheet = UNSIZED
    return server


@pytest.fixture
def client(tmp_path, fake):
    app = make_app(tmp_path, server_client_factory=fake.client, poll_interval_s=0.01)
    with TestClient(app, headers=AUTH) as c:
        yield c


@pytest.fixture
def passed(client):
    pid = client.post(f"{API}/projects", json={"name": "Room"}).json()["id"]
    run = client.post(f"{API}/projects/{pid}/runs", json={"manifest": HEADER}).json()["run_id"]
    assert upload(client, pid, run, 1).status_code == 202
    job = wait_for(client, pid, start(client, pid))
    assert job["state"] == "done", job
    return pid, job["result"]["reconstruction"]


def sheet_of(client, pid) -> dict:
    return client.get(f"{API}/projects/{pid}/datasheet").json()


def publish(client, fake, pid) -> dict:
    body = {"kind": "anonymous", "server": SERVER, "server_token": SERVER_TOKEN}
    resp = client.post(f"{API}/projects/{pid}/shares", json=body)
    assert resp.status_code == 200, resp.text
    bundle = fake.blobs[fake.shares[-1]["bundle"]]
    return json.loads(zipfile.ZipFile(io.BytesIO(bundle)).read("about.json"))


def test_a_datasheet_without_a_distance_says_what_the_file_says(client, passed):
    sheet = sheet_of(client, passed[0])
    scale = sheet["scale"]
    assert (scale["state"], scale["statement"]) == ("arbitrary", "Size unknown.")
    assert (scale["source"], scale["factor"]) == ("model", None)
    assert scale["model"] == UNSIZED["scale"] and sheet["limits"] == [ALONE]


def test_a_distance_the_person_gave_is_the_served_datasheets_scale(client, passed):
    pid, rec = passed
    refer(client, pid, rec, [0, 0, 0], [2, 0, 0], distance="4", unit="m")
    sheet = sheet_of(client, pid)
    scale = sheet["scale"]
    assert (scale["state"], scale["source"]) == ("from-reference", "reference")
    assert scale["factor"] == pytest.approx(2.0) and 0 < scale["uncertainty"] < 0.2
    assert "distance you gave" in scale["statement"]
    assert scale["model"] == UNSIZED["scale"]
    assert "size is unknown" not in " ".join(sheet["limits"])
    # The file itself is the engine's and stays as it was.
    folder = client.app.state.store.get(pid).recce_dir / "reconstructions" / rec
    assert json.loads((folder / "datasheet.json").read_text()) == UNSIZED


def test_a_metric_model_keeps_its_scale_and_says_it_was_checked(client, app_metric):
    pid, rec = app_metric
    refer(client, pid, rec, [0, 0, 0], [2, 0, 0], distance="2", unit="m")
    scale = sheet_of(client, pid)["scale"]
    assert (scale["state"], scale["source"], scale["factor"]) == ("metric-from-priors", "model", 1)
    assert "Checked" in scale["statement"]


@pytest.fixture
def app_metric(client):
    pid = client.post(f"{API}/projects", json={"name": "Phone"}).json()["id"]
    return pid, fake_full(client.app, pid, "metric-from-priors")


def test_a_share_says_the_size_came_from_a_distance_its_author_gave(client, fake, passed):
    pid, rec = passed
    before = publish(client, fake, pid)
    assert before["scale"] == {"statement": "Size unknown."}
    first = fake.shares[0]["bundle"]
    kept = fake.blobs[first]
    refer(client, pid, rec, [0, 0, 0], [2, 0, 0], distance="4", unit="m")
    card = publish(client, fake, pid)
    said = card["scale"]["statement"]
    assert "from a distance its author gave" in said and "±" in said
    assert "measured" not in said.lower() and "you" not in said.split()
    assert "size is unknown" not in " ".join(card["limits"])
    # What was published before is not touched.
    assert fake.shares[-1]["bundle"] != first and fake.blobs[first] == kept
