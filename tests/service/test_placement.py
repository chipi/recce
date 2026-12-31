"""What a full pass left out is said: its warnings on the job, and the photographs not placed."""

import json
import time

import httpx
import pytest
from fastapi.testclient import TestClient
from svc_helpers import AUTH, HEADER, make_app, upload
from test_fullpass import DATASHEET, FakeServer, start, wait_for

from recon import pass_outcome
from recon.project import Project

API = "/api/v1"
SAID = "2 of 3 photographs were not placed"


def cameras_of(placed: int):
    """`sfm_cameras` naming the first `placed` of the job's working copies."""

    def make(body: dict) -> bytes:
        sent = body["inputs"]["working_images"][:placed]
        one = {
            "position": [0.0, 0.0, 0.0],
            "rotation": [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
            "width": 64,
            "height": 48,
            "fx": 50.0,
            "fy": 50.0,
            "cx": 32.0,
            "cy": 24.0,
            "model": "PINHOLE",
        }
        named = [{**one, "run_id": s["run_id"], "photo_id": s["photo_id"]} for s in sent]
        return json.dumps({"cameras": named, "points": []}).encode()

    return make


class Warned(FakeServer):
    """A server whose finished job says what is short of its purpose, and names what it was sent."""

    def told(self, listed: list[dict]) -> dict:
        return {}

    def handle(self, request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("jobs/sj-1") and self.jobs:
            sent = self.jobs[0]["inputs"]["working_images"]
            listed = [{"run_id": s["run_id"], "photo_id": s["photo_id"]} for s in sent]
            share = 1 / len(sent)
            self.sheet = (
                DATASHEET
                | {
                    "inputs": {"photos": listed, "omitted": []},
                    "registration": {
                        "photos": len(sent),
                        "registered": 1,
                        "share": share,
                        "pieces": 2,
                    },
                }
                | self.told(listed)
            )
        answer = super().handle(request)
        if not request.url.path.endswith("jobs/sj-1") or answer.json().get("state") != "done":
            return answer
        stage = {"stage": "sfm/colmap", "state": "done", "attempts": 1, "warning": SAID}
        return httpx.Response(
            200, json=answer.json() | {"warnings": [SAID, 7, "a\x1bb" * 400], "stages": [stage]}
        )


@pytest.fixture
def fake():
    server = Warned()
    server.cameras = cameras_of(1)
    return server


@pytest.fixture
def client(tmp_path, fake):
    app = make_app(tmp_path, server_client_factory=fake.client, poll_interval_s=0.01)
    with TestClient(app, headers=AUTH) as c:
        yield c


@pytest.fixture
def pid(client):
    pid = client.post(f"{API}/projects", json={"name": "Room"}).json()["id"]
    run = client.post(f"{API}/projects/{pid}/runs", json={"manifest": HEADER}).json()["run_id"]
    for i in (1, 2, 3):
        assert upload(client, pid, run, i).status_code == 202
    return pid


def photos(client, pid, **query):
    return client.get(f"{API}/projects/{pid}/photos", params=query).json()


def test_a_jobs_warnings_are_kept_logged_and_told(client, pid):
    wait_for(client, pid, start(client, pid))
    (job,) = client.get(f"{API}/projects/{pid}/jobs").json()
    assert job["warnings"][0] == SAID
    # From another machine: only text, printable and bounded.
    assert len(job["warnings"]) == 2
    assert job["warnings"][1].isprintable() and len(job["warnings"][1]) == 500
    assert job["stages"][0]["warning"] == SAID
    history = client.get(f"{API}/projects/{pid}").json()["history"]
    assert any(SAID in h["what"] for h in history)
    notices = client.get(f"{API}/notifications").json()["notices"]
    (told,) = [n for n in notices if n["kind"] == "job_warning"]
    assert told["level"] == "warning" and SAID in told["title"]
    assert told["link"] == f"/projects/{pid}/jobs"


def test_the_library_says_which_photographs_the_pass_did_not_place(client, pid):
    before = photos(client, pid)
    assert before["unplaced"] is None
    assert [p["placed"] for p in before["photos"]] == [None, None, None]
    assert photos(client, pid, status="unplaced")["total"] == 0
    wait_for(client, pid, start(client, pid))
    after = photos(client, pid)
    assert [p["placed"] for p in after["photos"]] == [True, False, False]
    assert after["unplaced"] == 2
    left = photos(client, pid, status="unplaced")
    assert left["total"] == 2 and [p["placed"] for p in left["photos"]] == [False, False]
    one = after["photos"][1]
    detail = client.get(f"{API}/projects/{pid}/photos/{one['run_id']}/{one['photo_id']}")
    assert detail.json()["placed"] is False


def test_a_photograph_added_after_the_pass_is_neither(client, pid):
    wait_for(client, pid, start(client, pid))
    run = photos(client, pid)["photos"][0]["run_id"]
    client.post(f"{API}/projects/{pid}/runs/{run}/end", json={})
    later = client.post(f"{API}/projects/{pid}/runs", json={"manifest": HEADER}).json()["run_id"]
    assert upload(client, pid, later, 9).status_code == 202
    assert photos(client, pid, run=later)["photos"][0]["placed"] is None


def test_the_unplaced_can_be_rejected_as_a_selection(client, pid):
    wait_for(client, pid, start(client, pid))
    resp = client.patch(
        f"{API}/projects/{pid}/photos",
        json={"select": {"status": "unplaced"}, "flag": "rejected"},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["changed"] == 2


def test_a_project_says_what_share_its_latest_pass_placed(client, pid):
    assert client.get(f"{API}/projects").json()[0]["placed_share"] is None
    wait_for(client, pid, start(client, pid))
    assert client.get(f"{API}/projects").json()[0]["placed_share"] == pytest.approx(1 / 3)


def test_a_catalog_made_before_keeps_its_jobs(tmp_path, client, pid):
    """The column of a job's warnings is added to an older catalog."""
    project = client.app.state.store.get(pid)
    job = project.create_job("full_pass", "http://recce.test:9000")
    assert project.job(job)["warnings"] == []
    assert project.jobs()[0]["warnings"] == []


class Explained(Warned):
    """A pass whose datasheet measures its photographs, says why two were left out and names one
    placed with relaxed thresholds."""

    def told(self, listed: list[dict]) -> dict:
        keys = [f"{s['run_id']}/{s['photo_id']}" for s in listed]
        sharp = {"sharpness": 200.0, "textured_share": 0.2}
        return {
            "sfm": {
                "measures": {
                    keys[0]: sharp,
                    keys[1]: sharp,
                    keys[2]: sharp | {"textured_share": 0.01},
                },
                "unplaced": [
                    {"photo": keys[1], "why": "too few matches", "best_inliers": 4},
                    {"photo": keys[2], "why": "too few matches", "best_inliers": 2},
                ],
                "relaxed": [keys[0]],
            }
        }


@pytest.mark.parametrize("fake", [Explained()], ids=["explained"])
def test_the_unplaced_say_why_and_sort_by_it(client, pid, fake):
    fake.cameras = cameras_of(1)
    wait_for(client, pid, start(client, pid))
    left = photos(client, pid, status="unplaced", sort="why")["photos"]
    assert [(p["said"], p["why"], p["best_inliers"]) for p in left] == [
        ("Looks plain: little texture to match on", "too few matches", 2),
        ("Too few matches with the others (best: 4)", "too few matches", 4),
    ]
    first = photos(client, pid)["photos"][0]
    assert first["relaxed"] is True and "said" not in first
    detail = client.get(f"{API}/projects/{pid}/photos/{first['run_id']}/{first['photo_id']}")
    assert detail.json()["relaxed"] is True
    got = client.get(f"{API}/projects/{pid}/full-pass/cameras").json()["photographs"]
    assert [u["said"] for u in got["unplaced"]] == [
        "Too few matches with the others (best: 4)",
        "Looks plain: little texture to match on",
    ]
    assert got["relaxed"] == [{"run_id": first["run_id"], "photo_id": first["photo_id"]}]


def test_a_datasheet_from_before_names_the_unplaced_without_a_reason(client, pid):
    wait_for(client, pid, start(client, pid))
    left = photos(client, pid, status="unplaced", sort="why")["photos"]
    assert len(left) == 2 and not any("said" in p or "why" in p for p in left)
    got = client.get(f"{API}/projects/{pid}/full-pass/cameras").json()["photographs"]
    assert (
        got["relaxed"] == []
        and [set(u) for u in got["unplaced"]] == [{"run_id", "photo_id", "name"}] * 2
    )


def test_the_outcome_is_shown_wherever_a_finished_pass_is(client, pid):
    """A pass stored without one is judged from its registration, as the datasheet judges."""
    (row,) = client.get(f"{API}/projects").json()
    assert row["outcome"] is None
    wait_for(client, pid, start(client, pid))
    judged = pass_outcome.judge(1, 3)
    (row,) = client.get(f"{API}/projects").json()
    assert row["outcome"] == judged and judged["poor"] is True
    (job,) = client.get(f"{API}/projects/{pid}/jobs").json()
    assert job["outcome"] == judged
    assert client.get(f"{API}/projects/{pid}/datasheet").json()["outcome"] == judged
    assert client.get(f"{API}/projects/{pid}/phone").json()["outcome"] == judged


@pytest.mark.parametrize("where", ["datasheet", "solve"])
def test_a_stored_outcome_is_shown_as_it_is(client, pid, fake, where):
    stored = {"state": "partial", "poor": False, "reasons": ["a\x1b split model", 7]}
    fake.told = lambda listed: (
        {"outcome": stored} if where == "datasheet" else {"sfm": {"outcome": stored}}
    )
    wait_for(client, pid, start(client, pid))
    (job,) = client.get(f"{API}/projects/{pid}/jobs").json()
    assert job["outcome"] == {"state": "partial", "poor": False, "reasons": ["a split model"]}


def test_a_job_that_cannot_be_stored_as_done_rings_no_done_bell(client, pid, monkeypatch):
    real = Project.update_job

    def full_disk(self, job_id, state, *args, **kwargs):
        if state == "done":
            raise OSError("no space left on device")
        return real(self, job_id, state, *args, **kwargs)

    monkeypatch.setattr(Project, "update_job", full_disk)
    job_id = start(client, pid)
    wait_for(client, pid, job_id)

    def kinds() -> set[str]:
        return {n["kind"] for n in client.get(f"{API}/notifications").json()["notices"]}

    deadline = time.monotonic() + 20
    while "job_failed" not in kinds() and time.monotonic() < deadline:
        time.sleep(0.02)
    assert kinds() & {"job_done", "job_warning", "job_failed"} == {"job_failed"}
