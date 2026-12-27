"""A full pass of photographs with GPS: what the Studio sends, what it writes, and who sees it."""

import io
import json
import zipfile
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient
from svc_helpers import AUTH, make_app
from test_agent_view import agent_of
from test_fullpass import DATASHEET, FakeServer, link, wait_for
from test_gps_intake import gps_jpeg
from test_import import API, folder_of, settle

from recon.service import fullpass

SECONDS = (7.5, 8.5, 9.5)
OFFSET = [1.0, 2.0, -70.0]
USABLE = {"usable": True, "offset_m": OFFSET, "statement": "Metres from GPS.", "up_applied": True}


class Server(FakeServer):
    def __init__(self, features: list[str]) -> None:
        super().__init__()
        self.features = features
        self.sheet = DATASHEET | {
            "products": [],
            "frame": {"name": "model", "up": "+z"},
            "sfm": {"gps": USABLE},
        }
        del self.sheet["georeference"]

    def handle(self, request: httpx.Request) -> httpx.Response:
        answer = super().handle(request)
        if request.url.path.endswith("/health"):
            return httpx.Response(200, json=answer.json() | {"features": self.features})
        return answer


def passed(tmp_path, features: list[str]):
    """An app, its client, a project of three flown photographs and a finished pass."""
    server = Server(features)
    app = make_app(tmp_path, server_client_factory=server.client, poll_interval_s=0.01)
    client = TestClient(app, headers=AUTH)
    client.__enter__()
    pid = client.post(f"{API}/projects", json={"name": "Park"}).json()["id"]
    files = {
        f"{i}.jpg": gps_jpeg((90, 40, 20 + i), GPSLatitude=(33.0, 52.0, s), GPSAltitude=80.0 + i)
        for i, s in enumerate(SECONDS)
    }
    folder = folder_of(tmp_path, files)
    run = client.post(f"{API}/projects/{pid}/import", json={"folder": str(folder)}).json()
    settle(client, pid, run["run_id"])
    link(client)
    job = client.post(f"{API}/projects/{pid}/full-pass", json={})
    assert job.status_code == 200, job.text
    done = wait_for(client, pid, job.json()["job_id"])
    assert done["state"] == "done", done
    return server, app, client, pid


def test_metres_go_out_and_the_place_is_written_at_home(tmp_path):
    server, app, client, pid = passed(tmp_path, ["positions"])

    named = server.jobs[0]["inputs"]["positions"]
    document = json.loads(server.blobs[named])
    assert len(document["photos"]) == 3
    assert set(document["photos"][0]) == {"run_id", "photo_id", "east", "north", "up"}
    assert all(abs(p[k]) < 100 for p in document["photos"] for k in ("east", "north", "up"))
    for blob in [*server.blobs.values(), json.dumps(server.jobs).encode()]:
        assert b"latitude" not in blob and b"33.86" not in blob

    sheet = client.get(f"{API}/projects/{pid}/datasheet").json()
    place = sheet["frame"]["georeference"]
    assert (place["datum"], place["axes"]) == ("WGS84", "east-north-up")
    assert place["origin"]["latitude"] == pytest.approx(-33.8690, abs=1e-3)
    assert place["origin"]["altitude_m"] == pytest.approx(81.0 - 70.0, abs=0.01)

    code = client.post(f"{API}/pairing/start").json()["code"]
    phone = TestClient(app)
    token = phone.post(f"{API}/pair", json={"code": code, "client_name": "iPhone"}).json()["token"]
    headers = {"Authorization": f"Bearer {token}"}
    paired = phone.get(f"{API}/projects/{pid}/datasheet", headers=headers)
    assert paired.status_code == 200 and paired.json()["frame"] == {"name": "model", "up": "+z"}
    on_the_phone = paired.text + phone.get(f"{API}/projects/{pid}/phone", headers=headers).text
    agent = agent_of(app, client)
    seen = agent.get(f"/api/v1/agent-view/projects/{pid}/quality")
    assert seen.status_code == 200
    for text in (on_the_phone, seen.text):
        assert "latitude" not in text and "georeference" not in text

    before = set(server.blobs)
    assert client.post(f"{API}/projects/{pid}/shares", json={}).status_code == 200
    (bundle,) = set(server.blobs) - before
    with zipfile.ZipFile(io.BytesIO(server.blobs[bundle])) as z:
        card = z.read("about.json").decode()
    assert "latitude" not in card and "georeference" not in card


def test_an_older_server_is_sent_nothing_new_and_the_datasheet_says_why(tmp_path):
    server, _, client, pid = passed(tmp_path, ["from_scratch"])

    assert "positions" not in server.jobs[0]["inputs"]
    sheet = client.get(f"{API}/projects/{pid}/datasheet").json()
    assert fullpass.NO_POSITIONS in sheet["limits"]
    assert "georeference" not in sheet["frame"]


def held(records: list[dict], folder, depth: str | None = None):
    photos = [
        {"run": "r", "id": f"{i}.jpg", "flag": None, "depth_file": depth, "record": record}
        for i, record in enumerate(records)
    ]
    return SimpleNamespace(photos=lambda: photos, stored=lambda run, name: folder / name)


def test_a_photograph_imported_before_positions_were_kept_is_read_from_its_file(tmp_path):
    (tmp_path / "0.jpg").write_bytes(gps_jpeg(GPSAltitude=80.0))
    document, origin = fullpass.gps_positions(held([{"file": "0.jpg"}], tmp_path))
    assert len(document["photos"]) == 1 and origin["latitude"] < 0


@pytest.mark.parametrize(
    "record,depth", [({"pose": {}}, None), ({"pose": {"p": 1}}, None), ({}, "d")]
)
def test_a_capture_the_phone_tracked_sends_no_positions(tmp_path, record, depth):
    (tmp_path / "0.jpg").write_bytes(gps_jpeg(GPSAltitude=80.0))
    found = fullpass.gps_positions(held([{"file": "0.jpg", **record}], tmp_path, depth))
    # An empty pose is no pose.
    assert (found is None) == bool(record.get("pose") or depth)
