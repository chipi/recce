"""A job that lapsed leases failed is followed again once its server takes it up, and no other."""

import json
import threading
import time

import httpx
import pytest
from fastapi.testclient import TestClient
from svc_helpers import AUTH, HEADER, make_app, upload
from test_fullpass import API, SERVER, FakeServer, start, until, wait_for

from recon.project import Project
from recon.service import app as app_mod
from recon.service import jobs as jobs_mod

LAPSED = "mesh/tsdf: lease lapsed 3 times"


class Lapsing(FakeServer):
    """Fails each job with `why`; `job_state` then moves as the server's would. A cancel of a job
    lapses failed makes it cancelled, as the server's contract says."""

    def __init__(self, why: str = LAPSED) -> None:
        super().__init__(job_state="failed")
        self.why = why
        self.cancelled: list[str] = []
        self.deleted: list[str] = []
        self.asked_of: list[str] = []
        # Run while the server's cancel is being answered.
        self.during_cancel = lambda: None

    def _early_answer(self) -> httpx.Response | None:
        if self.job_state == "failed":
            return httpx.Response(200, json={"state": "failed", "error": self.why})
        return super()._early_answer()

    def handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/server/v1/")
        if path == "jobs" and request.method == "POST":
            self.jobs.append(json.loads(request.content))
            return httpx.Response(200, json={"job_id": f"sj-{len(self.jobs)}"})
        if not path.startswith("jobs/"):
            return super().handle(request)
        job = path.split("/")[1]
        if path.endswith("/cancel"):
            self.cancels += 1
            self.during_cancel()
            if self.cancel_answer is not None:
                return self.cancel_answer
            self.cancelled.append(job)
            if job == f"sj-{len(self.jobs)}" and self.job_state != "done":
                self.job_state = "cancelled"
            return httpx.Response(200, json={"job_id": job, "state": "cancelled"})
        if request.method == "DELETE":
            self.deleted.append(job)
            return httpx.Response(200, json={"freed_bytes": 1})
        self.asked_of.append(job)
        if job in self.cancelled:
            return httpx.Response(200, json={"state": "cancelled"})
        # Every job's later life is the one the first stand-in tells.
        url = request.url.copy_with(path="/server/v1/jobs/sj-1")
        return super().handle(httpx.Request("GET", url, headers=request.headers))


class Clock:
    now = 1_000_000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock():
    return Clock()


def studio(tmp_path, fake, clock):
    app = make_app(tmp_path, server_client_factory=fake.client, poll_interval_s=0.01, clock=clock)
    return app, TestClient(app, headers=AUTH)


def failed_pass(client) -> tuple[str, str]:
    pid = client.post(f"{API}/projects", json={"name": "Late"}).json()["id"]
    run = client.post(f"{API}/projects/{pid}/runs", json={"manifest": HEADER}).json()["run_id"]
    upload(client, pid, run, 1)
    job = start(client, pid)
    assert wait_for(client, pid, job)["state"] == "failed"
    return pid, job


def job_of(client, pid, job) -> dict:
    return client.get(f"{API}/projects/{pid}/jobs/{job}").json()


def followed(app) -> None:
    """One look, as the node watch makes it; the thread of the failed pass has ended."""
    for thread in threading.enumerate():
        if thread.name.startswith(("fullpass-", "late-results")):
            thread.join(10)
    app.state.follow_late()


@pytest.mark.parametrize("state", ["running", "done"])
def test_a_job_the_server_takes_up_again_is_followed_to_its_result(tmp_path, clock, state):
    fake = Lapsing()
    app, client = studio(tmp_path, fake, clock)
    with client as c:
        pid, job = failed_pass(c)
        followed(app)
        assert job_of(c, pid, job)["state"] == "failed", "the server has not taken it up"
        assert fake.cancels == 0, "a node may still finish it"
        fake.job_state = state
        clock.now += 11 * 3600
        followed(app)
        assert job_of(c, pid, job)["state"] in ("running", "done")
        fake.job_state = "done"
        got = wait_for(c, pid, job, want=("done",))
        assert got["result"]["mesh"].endswith("mesh.ply") and not got["error"]
        assert len(fake.jobs) == 1, "no second pass"


def test_a_start_of_the_studio_follows_a_job_taken_up_meanwhile(tmp_path, clock):
    fake = Lapsing()
    _app, client = studio(tmp_path, fake, clock)
    with client as c:
        pid, job = failed_pass(c)
    fake.job_state = "done"
    _app, client = studio(tmp_path, fake, clock)
    with client as c:
        assert wait_for(c, pid, job, want=("done",))["result"]["mesh"]
        assert len(fake.jobs) == 1


def test_the_node_watch_looks_for_late_results(tmp_path, clock, monkeypatch):
    beats = []
    monkeypatch.setattr(app_mod, "watch_nodes", lambda notices, fetch, stop: beats.append(fetch))
    fake = Lapsing()
    app, client = studio(tmp_path, fake, clock)
    with client as c:
        pid, job = failed_pass(c)
        followed(app)
        fake.job_state = "done"
        beats[0]()
        assert wait_for(c, pid, job, want=("done",))["result"]["mesh"]


def stays_failed(app, client, fake, pid, job) -> None:
    fake.job_state = "done"
    followed(app)
    followed(app)
    assert job_of(client, pid, job)["state"] == "failed"
    assert len(fake.jobs) == 1


@pytest.mark.parametrize(
    "why",
    ["no gpu", "mesh/tsdf: ValueError: lease lapsed 3 times", "mesh/tsdf: MemoryError: too big"],
)
def test_a_job_that_failed_otherwise_stays_failed(tmp_path, clock, why):
    fake = Lapsing(why)
    app, client = studio(tmp_path, fake, clock)
    with client as c:
        pid, job = failed_pass(c)
        stays_failed(app, c, fake, pid, job)


def test_a_lapsed_job_is_left_after_a_day(tmp_path, clock):
    fake = Lapsing()
    app, client = studio(tmp_path, fake, clock)
    with client as c:
        pid, job = failed_pass(c)
        clock.now += 24 * 3600 + 1
        stays_failed(app, c, fake, pid, job)


class TwoDays(Lapsing):
    """A server whose owner set its late-result window to 48 h."""

    def _early_answer(self) -> httpx.Response | None:
        if self.job_state == "failed":
            said = {"state": "failed", "error": self.why, "late_result_h": 48}
            return httpx.Response(200, json=said)
        return super()._early_answer()


def test_a_lapsed_job_is_followed_as_long_as_its_server_takes_a_result(tmp_path, clock):
    fake = TwoDays()
    app, client = studio(tmp_path, fake, clock)
    with client as c:
        pid, job = failed_pass(c)
        clock.now += 47 * 3600
        fake.job_state = "done"
        followed(app)
        assert wait_for(c, pid, job)["state"] == "done"


def test_a_lapsed_job_deleted_from_its_server_stays_failed(tmp_path, clock):
    fake = Lapsing()
    app, client = studio(tmp_path, fake, clock)
    with client as c:
        pid, job = failed_pass(c)
        app.state.store.get(pid).set_server_job(job, None)  # as "delete from the server" does
        stays_failed(app, c, fake, pid, job)


def test_a_job_the_person_cancelled_is_never_taken_up(tmp_path, clock):
    fake = Lapsing()
    fake.job_state = "running"
    app, client = studio(tmp_path, fake, clock)
    with client as c:
        pid = c.post(f"{API}/projects", json={"name": "C"}).json()["id"]
        run = c.post(f"{API}/projects/{pid}/runs", json={"manifest": HEADER}).json()["run_id"]
        upload(c, pid, run, 1)
        job = start(c, pid)
        assert c.post(f"{API}/projects/{pid}/jobs/{job}/cancel").status_code == 200
        settled = wait_for(c, pid, job)["state"]
        fake.job_state = "done"
        followed(app)
        assert settled == job_of(c, pid, job)["state"] == "cancelled"


def test_a_lapsed_job_stays_failed_once_a_later_pass_stands(tmp_path, clock):
    fake = Lapsing()
    app, client = studio(tmp_path, fake, clock)
    with client as c:
        pid, job = failed_pass(c)
        fake.job_state = "done"
        later = app.state.store.get(pid).create_job("full_pass", SERVER)
        app.state.store.get(pid).update_job(later, "done", 1.0)
        stays_failed(app, c, fake, pid, job)


def note(app, pid, job) -> dict | None:
    return jobs_mod.lapse_note(app.state.store.get(pid), job)


def cancelled(client, pid, job) -> dict:
    return client.post(f"{API}/projects/{pid}/jobs/{job}/cancel").json()


@pytest.mark.parametrize("answer", ["cancelled", "failed"])
def test_a_cancel_that_meets_a_lapsed_job_ends_it_cancelled(tmp_path, clock, answer):
    """The third lease lapses, and the person cancels before the Studio has polled; the Studio
    then reads the failure while its cancel is being answered."""
    fake = Lapsing()
    fake.job_state = "running"
    app, client = studio(tmp_path, fake, clock)
    with client as c:
        pid = c.post(f"{API}/projects", json={"name": "C"}).json()["id"]
        run = c.post(f"{API}/projects/{pid}/runs", json={"manifest": HEADER}).json()["run_id"]
        upload(c, pid, run, 1)
        job = start(c, pid)
        until(lambda: fake.polls >= 1)

        def read_meanwhile() -> None:
            fake.job_state = "failed"
            seen = len(fake.asked_of)
            until(lambda: len(fake.asked_of) > seen)
            time.sleep(0.3)  # the thread has its answer and records what it can

        fake.during_cancel = read_meanwhile
        if answer == "failed":  # a server that takes no late result for it
            fake.cancel_answer = httpx.Response(200, json={"job_id": "sj-1", "state": "failed"})
        assert cancelled(c, pid, job)["state"] == "cancelled"
        followed(app)
        assert job_of(c, pid, job)["state"] == "cancelled" and note(app, pid, job) is None


@pytest.mark.parametrize("answers", [True, False])
def test_cancelling_a_job_already_failed_by_lapses_tells_the_server(tmp_path, clock, answers):
    fake = Lapsing()
    app, client = studio(tmp_path, fake, clock)
    with client as c:
        pid, job = failed_pass(c)
        followed(app)
        if not answers:
            fake.cancel_answer = httpx.Response(503)
        assert cancelled(c, pid, job)["state"] == "cancelled"
        assert fake.cancels == 1 and job_of(c, pid, job)["state"] == "cancelled"
        assert (note(app, pid, job) is None) == answers
        fake.cancel_answer, fake.job_state = None, "done"
        followed(app)
        assert fake.cancelled == ["sj-1"] and note(app, pid, job) is None
        assert job_of(c, pid, job)["state"] == "cancelled"


def test_deleting_a_lapsed_job_from_its_server_cancels_it_first(tmp_path, clock):
    fake = Lapsing()
    app, client = studio(tmp_path, fake, clock)
    with client as c:
        pid, job = failed_pass(c)
        followed(app)
        assert c.delete(f"{API}/projects/{pid}/jobs/{job}/server").status_code == 200
        assert fake.cancelled == ["sj-1"] and fake.deleted == ["sj-1"]
        assert note(app, pid, job) is None


def test_deleting_a_project_cancels_its_lapsed_jobs(tmp_path, clock):
    fake = Lapsing()
    app, client = studio(tmp_path, fake, clock)
    with client as c:
        pid, _job = failed_pass(c)
        followed(app)
        assert c.delete(f"{API}/projects/{pid}", params={"confirm": "Late"}).status_code == 200
        until(lambda: fake.cancelled == ["sj-1"])


@pytest.mark.parametrize("answers", [True, False])
def test_a_new_pass_cancels_the_lapsed_one_before_it(tmp_path, clock, answers):
    fake = Lapsing()
    app, client = studio(tmp_path, fake, clock)
    with client as c:
        pid, old = failed_pass(c)
        followed(app)
        if not answers:
            fake.cancel_answer = httpx.Response(503)
        fake.job_state = "running"
        new = c.post(f"{API}/projects/{pid}/full-pass", json={}).json()["job_id"]
        until(lambda: fake.cancels >= 1)
        followed(app)
        if not answers:  # kept, and said again: never followed
            assert note(app, pid, old)["cancel"] is True
            fake.cancel_answer = None
            followed(app)
        assert fake.cancelled == ["sj-1"] and note(app, pid, old) is None
        assert job_of(c, pid, old)["state"] == "failed"
        cancelled(c, pid, new)


def test_a_later_pass_that_was_cancelled_still_stands_for_the_lapsed_one(tmp_path, clock):
    fake = Lapsing()
    app, client = studio(tmp_path, fake, clock)
    with client as c:
        pid, old = failed_pass(c)
        followed(app)
        project = app.state.store.get(pid)
        later = project.create_job("full_pass", SERVER)
        project.update_job(later, "cancelled", 0.0)
        fake.job_state = "done"
        followed(app)
        followed(app)
        assert job_of(c, pid, old)["state"] == "failed" and note(app, pid, old) is None
        assert fake.cancelled == ["sj-1"]


def test_a_start_with_no_lapsed_job_opens_no_projects_database_in_the_background(
    tmp_path, clock, monkeypatch
):
    fake = Lapsing()
    app, client = studio(tmp_path, fake, clock)
    with client as c:
        pid = c.post(f"{API}/projects", json={"name": "Quiet"}).json()["id"]
    opened = []
    real = Project.db

    def db(self, *args, **kwargs):
        if threading.current_thread().name in ("late-results", "node-watch"):
            opened.append(self.id)
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Project, "db", db)
    app, client = studio(tmp_path, fake, clock)
    with client:
        app.state.moves.wait(10)
        app.state.follow_late()
        assert opened == [] and pid


def test_the_studio_is_not_at_rest_before_its_start_has_looked_for_late_results(
    tmp_path, clock, monkeypatch
):
    fake = Lapsing()
    app, client = studio(tmp_path, fake, clock)
    with client as c:
        failed_pass(c)
    release, looking = threading.Event(), threading.Event()
    real = jobs_mod.late_jobs

    def slow(project, now):
        looking.set()
        release.wait(10)
        return real(project, now)

    monkeypatch.setattr(jobs_mod, "late_jobs", slow)
    app, client = studio(tmp_path, fake, clock)
    with client:
        assert looking.wait(10)
        threading.Timer(0.3, release.set).start()
        app.state.moves.wait(10)
        assert not [t for t in threading.enumerate() if t.name == "late-results"]


def test_a_move_that_takes_the_catalog_after_the_first_check_is_not_written_under(
    tmp_path, clock, monkeypatch
):
    fake = Lapsing()
    app, client = studio(tmp_path, fake, clock)
    with client as c:
        failed_pass(c)
        fake.job_state = "done"
        followed_already = threading.enumerate()
        for thread in followed_already:
            if thread.name.startswith(("fullpass-", "late-results")):
                thread.join(10)
        root = app.state.store.root
        real, looked = jobs_mod.noted_folders, []

        def then_a_move_starts(where):
            found = real(where)
            app.state.moves.quiet.block(root, "mv-1")
            return found

        monkeypatch.setattr(jobs_mod, "noted_folders", then_a_move_starts)
        monkeypatch.setattr(jobs_mod, "late_jobs", lambda *a: looked.append(a) or ([], None))
        app.state.follow_late()
        assert looked == [], "the move has the catalog: nothing of it is opened"
        app.state.moves.quiet.release(root)


def test_a_move_waits_for_the_look_for_late_results(tmp_path, clock, monkeypatch):
    fake = Lapsing()
    app, client = studio(tmp_path, fake, clock)
    with client as c:
        failed_pass(c)
        for thread in threading.enumerate():
            if thread.name.startswith(("fullpass-", "late-results")):
                thread.join(10)
        root, inside = app.state.store.root, []
        real = jobs_mod.late_jobs

        def watched(project, now):
            inside.append(app.state.moves.quiet.answering(root))
            return real(project, now)

        monkeypatch.setattr(jobs_mod, "late_jobs", watched)
        app.state.follow_late()
        assert inside and all(inside), "counted while it works, so a move waits for it"
        assert app.state.moves.quiet.answering(root) == []
