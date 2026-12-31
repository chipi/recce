"""A phone drops its own empty run; a run ended with nothing in it is removed."""

import pytest
from fastapi.testclient import TestClient
from svc_helpers import AUTH, HEADER, make_app, upload

API = "/api/v1"


@pytest.fixture
def studio(tmp_path):
    app = make_app(tmp_path)
    with TestClient(app, headers=AUTH) as client:
        yield client, app


def _phone(app, name="phone") -> dict:
    token = app.state.auth.pair(app.state.auth.start_pairing(), name)
    return {"Authorization": f"Bearer {token}"}


def _project(client) -> str:
    return client.post(f"{API}/projects", json={"name": "Boat"}).json()["id"]


def _run(client, pid, headers=None) -> str:
    got = client.post(f"{API}/projects/{pid}/runs", json={"manifest": HEADER}, headers=headers)
    return got.json()["run_id"]


def _runs(app, pid) -> list[str]:
    return app.state.store.get(pid).run_ids()


def _gone(app, pid, run) -> bool:
    project = app.state.store.get(pid)
    with project.db() as conn:
        left = [
            conn.execute(f"select count(*) from {t} where {c} = ?", (run,)).fetchone()[0]  # noqa: S608
            for t, c in (("runs", "id"), ("priors", "run"), ("inventory", "scope_id"))
        ]
    return left == [0, 0, 0] and not (project.path / "runs" / run).exists()


def test_a_phone_drops_its_own_empty_run_open_or_not(studio):
    client, app = studio
    pid, phone = _project(client), _phone(app)
    run = _run(client, pid, phone)
    got = client.delete(f"{API}/projects/{pid}/runs/{run}", headers=phone)
    assert got.status_code == 200, got.text
    assert got.json() == {"deleted": 0, "bytes": 0, "trash": None}
    assert run not in _runs(app, pid) and _gone(app, pid, run)
    assert client.get(f"{API}/projects/{pid}/trash").json()["batches"] == []
    app.state.drain(pid)


def test_a_run_with_photographs_stays_the_studios_to_delete(studio):
    client, app = studio
    pid, phone = _project(client), _phone(app)
    run = _run(client, pid, phone)
    assert upload(client, pid, run, 1).status_code == 202
    got = client.delete(f"{API}/projects/{pid}/runs/{run}", headers=phone)
    assert got.status_code == 409 and "photographs" in got.json()["detail"]
    assert run in _runs(app, pid)


def test_another_phones_run_and_the_studios_are_refused(studio):
    client, app = studio
    pid = _project(client)
    mine, other = _phone(app), _phone(app, "other")
    for run in (_run(client, pid, mine), _run(client, pid)):
        got = client.delete(f"{API}/projects/{pid}/runs/{run}", headers=other)
        assert got.status_code == 409 and "this phone did not start" in got.json()["detail"]
        assert run in _runs(app, pid)
        assert client.delete(f"{API}/projects/{pid}/runs/{run}").status_code == 200
        assert run not in _runs(app, pid)


def test_a_run_whose_photograph_is_in_the_trash_is_not_empty(studio):
    client, app = studio
    pid, phone = _project(client), _phone(app)
    run = _run(client, pid, phone)
    assert upload(client, pid, run, 1).status_code == 202
    app.state.drain(pid)
    # The phone ends it: the Studio does not end a phone's run whose photographs just arrived.
    client.post(f"{API}/projects/{pid}/runs/{run}/end", headers=phone).raise_for_status()
    body = {"select": {}, "flag": "rejected"}
    client.patch(f"{API}/projects/{pid}/photos", json=body).raise_for_status()
    client.post(f"{API}/projects/{pid}/photos/delete-rejected").raise_for_status()
    got = client.delete(f"{API}/projects/{pid}/runs/{run}", headers=phone)
    assert got.status_code == 409 and "trash" in got.json()["detail"]


def test_a_run_with_a_record_of_a_lost_file_stays(studio):
    client, app = studio
    pid, phone = _project(client), _phone(app)
    run = _run(client, pid, phone)
    item = {"id": "000001.jpg", "role": "image", "status": "dropped"}
    end = {"manifest": {"manifest": 1, "items": [item]}}
    client.post(f"{API}/projects/{pid}/runs/{run}/end", json=end, headers=phone).raise_for_status()
    assert run in _runs(app, pid)
    got = client.delete(f"{API}/projects/{pid}/runs/{run}", headers=phone)
    assert got.status_code == 409 and "record" in got.json()["detail"]


def test_a_run_ended_with_no_photographs_is_removed_and_the_retry_answers_ok(studio):
    client, app = studio
    pid, phone = _project(client), _phone(app)
    run = _run(client, pid, phone)
    url = f"{API}/projects/{pid}/runs/{run}/end"
    end = {"manifest": {"manifest": 1, "sha256": []}}
    first = client.post(url, json=end, headers=phone)
    assert first.status_code == 200, first.text
    assert first.json()["ok"] and first.json()["removed"]
    assert _gone(app, pid, run)
    again = client.post(url, json=end, headers=phone)
    assert again.status_code == 200 and again.json()["removed"]
    app.state.drain(pid)
    assert run not in app.state.runtime(app.state.store.get(pid))._declared
    assert client.post(f"{API}/projects/{pid}/runs/run-nope/end").status_code == 404


def test_an_end_that_names_photographs_not_received_keeps_the_run(studio):
    client, app = studio
    pid = _project(client)
    run = _run(client, pid)
    end = {"manifest": {"manifest": 1, "sha256": ["a" * 64]}}
    assert client.post(f"{API}/projects/{pid}/runs/{run}/end", json=end).status_code == 409
    assert run in _runs(app, pid)


def test_nothing_is_dropped_while_an_import_runs(studio):
    client, app = studio
    pid, phone = _project(client), _phone(app)
    run = _run(client, pid, phone)
    lock = app.state.runtime(app.state.store.get(pid)).import_lock
    lock.acquire()
    try:
        got = client.delete(f"{API}/projects/{pid}/runs/{run}", headers=phone)
    finally:
        lock.release()
    assert got.status_code == 409 and "import" in got.json()["detail"]


def test_the_gaps_speak_as_the_projects_workflow_does(studio):
    client, app = studio
    pid = _project(client)
    body = {"workflow": {"id": "uw-dslr"}}
    client.patch(f"{API}/projects/{pid}", json=body).raise_for_status()
    _run(client, pid)
    app.state.drain(pid)
    rt = app.state.runtime(app.state.store.get(pid))
    assert rt._session.capture_mode == "diver"


def test_the_advice_takes_its_mode_from_the_workflow(studio):
    client, _ = studio
    pid = _project(client)
    body = {"workflow": {"id": "uw-dslr"}}
    client.patch(f"{API}/projects/{pid}", json=body).raise_for_status()
    got = client.get(f"{API}/projects/{pid}/advice").json()
    assert got["kind"] == "diver" and "covered" not in got["summary"]
