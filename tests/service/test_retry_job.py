"""A failed or cancelled full pass tried again: the same request, the same photographs, the same
workflow version; refused in words where that cannot be kept."""

import json

import pytest
from fastapi.testclient import TestClient
from svc_helpers import AUTH, HEADER, make_app, upload
from test_fullpass import API, FakeServer, link, wait_for
from test_workflows_routes import mine, save


@pytest.fixture
def studio(tmp_path):
    fake = FakeServer()
    app = make_app(tmp_path, server_client_factory=fake.client, poll_interval_s=0.01)
    with TestClient(app, headers=AUTH) as client:
        pid = client.post(f"{API}/projects", json={"name": "Room"}).json()["id"]
        run = client.post(f"{API}/projects/{pid}/runs", json={"manifest": HEADER}).json()["run_id"]
        for i in (1, 2, 3):
            assert upload(client, pid, run, i).status_code == 202
        link(client)
        yield client, fake, pid, run


def jobs(client, pid) -> list[dict]:
    return client.get(f"{API}/projects/{pid}/jobs").json()


def failed_pass(client, fake, pid, body=None) -> str:
    fake.job_state = "failed"
    job = client.post(f"{API}/projects/{pid}/full-pass", json=body or {}).json()["job_id"]
    assert wait_for(client, pid, job)["state"] == "failed"
    fake.job_state = "done"
    return job


def retry(client, pid, job):
    return client.post(f"{API}/projects/{pid}/jobs/{job}/retry")


def test_a_failed_job_is_asked_again_as_it_was(studio):
    client, fake, pid, _ = studio
    job = failed_pass(client, fake, pid)
    assert jobs(client, pid)[0]["retry"] == {"from_scratch": False}

    r = retry(client, pid, job)

    assert r.status_code == 200, r.text
    again = r.json()["job_id"]
    assert again != job
    assert wait_for(client, pid, again)["state"] == "done"
    first, second = fake.jobs
    assert second["params"] == first["params"]
    # The same blobs: the server finds the stages it already ran.
    assert second["inputs"] == first["inputs"]
    assert [j["job_id"] for j in jobs(client, pid)] == [again, job]
    assert "retry" not in jobs(client, pid)[0]


def test_the_workflow_version_of_the_job_is_kept(studio):
    client, fake, pid, _ = studio
    wid = mine(client)["id"]
    save(client, wid, {"fused": {"on": True, "settings": {"min_confidence": 2}}})
    r = client.patch(f"{API}/projects/{pid}", json={"workflow": {"id": wid}})
    assert r.status_code == 200, r.text
    job = failed_pass(client, fake, pid)
    save(client, wid, {"fused": {"on": True, "settings": {"min_confidence": 0}}})

    again = retry(client, pid, job).json()["job_id"]

    assert wait_for(client, pid, again)["state"] == "done"
    assert fake.jobs[1]["params"]["min_confidence"] == 2
    assert fake.jobs[1]["params"]["workflow"] == fake.jobs[0]["params"]["workflow"]


def test_other_photographs_are_refused(studio):
    client, fake, pid, run = studio
    job = failed_pass(client, fake, pid)
    assert upload(client, pid, run, 4).status_code == 202

    r = retry(client, pid, job)

    assert r.status_code == 409
    assert "start a full pass" in r.json()["detail"]
    assert len(jobs(client, pid)) == 1


def test_only_a_failed_or_cancelled_job_is_tried_again(studio):
    client, _, pid, _ = studio
    job = client.post(f"{API}/projects/{pid}/full-pass", json={}).json()["job_id"]
    assert wait_for(client, pid, job)["state"] == "done"

    assert "retry" not in jobs(client, pid)[0]
    assert retry(client, pid, job).status_code == 409
    assert retry(client, pid, "job-none").status_code == 404


def test_a_job_from_before_the_request_was_kept_offers_nothing(studio, tmp_path):
    client, fake, pid, _ = studio
    job = failed_pass(client, fake, pid)
    (path,) = (tmp_path / "projects").glob(f"*/recce/jobs/{job}.json")
    record = json.loads(path.read_text())
    del record["asked"]
    path.write_text(json.dumps(record))

    assert "retry" not in jobs(client, pid)[0]
    r = retry(client, pid, job)
    assert r.status_code == 409 and "before Recce kept" in r.json()["detail"]


def test_a_cancelled_job_is_tried_again(studio):
    client, fake, pid, _ = studio
    fake.job_state = "cancelled"
    job = client.post(f"{API}/projects/{pid}/full-pass", json={}).json()["job_id"]
    assert wait_for(client, pid, job)["state"] == "cancelled"
    fake.job_state = "done"

    r = retry(client, pid, job)

    assert r.status_code == 200, r.text
    assert wait_for(client, pid, r.json()["job_id"])["state"] == "done"


def test_a_failed_addition_adds_again(studio):
    client, fake, pid, _ = studio
    first = client.post(f"{API}/projects/{pid}/full-pass", json={}).json()["job_id"]
    assert wait_for(client, pid, first)["state"] == "done"
    job = failed_pass(client, fake, pid, {"add": ["splat"]})

    r = retry(client, pid, job)

    assert r.status_code == 200, r.text
    assert wait_for(client, pid, r.json()["job_id"])["state"] == "done"
    assert fake.jobs[2]["params"] == fake.jobs[1]["params"]
    assert fake.jobs[2]["inputs"] == fake.jobs[1]["inputs"]


def test_a_record_without_a_field_added_later_is_still_tried_again(studio, tmp_path):
    client, fake, pid, _ = studio
    job = failed_pass(client, fake, pid)
    (path,) = (tmp_path / "projects").glob(f"*/recce/jobs/{job}.json")
    record = json.loads(path.read_text())
    for field in ("products", "add", "from_scratch", "off", "recorded"):
        del record["asked"][field]
    path.write_text(json.dumps(record))

    assert jobs(client, pid)[0]["retry"] == {"from_scratch": False}
    r = retry(client, pid, job)
    assert r.status_code == 200, r.text


def test_an_addition_to_a_pass_that_is_no_longer_the_newest_is_refused(studio):
    client, fake, pid, _ = studio
    first = client.post(f"{API}/projects/{pid}/full-pass", json={}).json()["job_id"]
    assert wait_for(client, pid, first)["state"] == "done"
    job = failed_pass(client, fake, pid, {"add": ["splat"]})
    newer = client.post(f"{API}/projects/{pid}/full-pass", json={}).json()["job_id"]
    assert wait_for(client, pid, newer)["state"] == "done"

    r = retry(client, pid, job)

    assert r.status_code == 409
    assert r.json()["detail"] == (
        "there is a newer pass than the one this addition was for: add it to that pass instead"
    )
