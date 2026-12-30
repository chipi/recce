"""What a paired phone may start, add and stop (ADR-0036), against the real Recce server with
stand-in nodes."""

import json
from pathlib import Path

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient
from svc_helpers import AUTH, make_app, upload
from test_pass_delivers import SPLAT, Failing
from test_points import API, LINK, PHOTOS_ONLY, finish, full, products_of, project, sheet_of
from test_roles import phone

from recon.service import phone_passes, studio_settings

FIXTURE = Path(__file__).parents[1] / "fixtures" / "additions.json"
SETTINGS = f"{API}/studio-settings"


@pytest.fixture
def farm(tmp_path):
    farm = Failing(tmp_path)
    farm.node("x3", [*PHOTOS_ONLY, SPLAT])
    return farm


@pytest.fixture
def studio(tmp_path, farm):
    app = make_app(tmp_path / "studio", server_client_factory=farm.client, poll_interval_s=0.01)
    with TestClient(app, headers=AUTH) as c:
        assert c.post(f"{API}/server", json=LINK).status_code == 200
        yield c


@pytest.fixture
def mobile(studio):
    assert studio.put(SETTINGS, json={"phones_run_passes": True}).status_code == 200
    return phone(studio)


def summary(mobile, pid) -> dict:
    r = mobile.get(f"{API}/projects/{pid}/phone")
    assert r.status_code == 200, r.text
    return r.json()


def offers(mobile, pid) -> dict:
    return summary(mobile, pid)["offers"]


def by_id(listed) -> dict:
    return {o["id"]: o for o in listed}


def go(mobile, pid, what, **body):
    body.setdefault("seen", offers(mobile, pid)["seen"])
    return mobile.post(f"{API}/projects/{pid}/phone/{what}", json=body)


def done(studio, farm, mobile, pid, what) -> dict:
    r = go(mobile, pid, what)
    assert r.status_code == 200, r.text
    job = finish(studio, farm, pid, r.json()["job_id"])
    assert job["state"] == "done", job
    return job


def workflow_of(studio, pid, job) -> dict:
    """What the job is recorded to have run."""
    return studio.app.state.store.get(pid).job_workflow(job["job_id"])


def jobs(studio, pid) -> list[dict]:
    return studio.get(f"{API}/projects/{pid}/jobs").json()


@pytest.mark.parametrize("case", json.loads(FIXTURE.read_text()), ids=lambda c: c["name"])
def test_the_additions_are_those_the_studio_offers(case):
    got = phone_passes.additions(
        case["kinds"], case["nodes"], case["named"], case["solved"], case["failed"]
    )
    assert got == case["offers"]


def test_the_switch_is_off_until_the_owner_turns_it_on(studio):
    pid, _ = project(studio, "camera")
    mobile = phone(studio)

    assert "offers" not in summary(mobile, pid)
    for path in ("start/first-look", "start/full-pass", "add/splat"):
        r = mobile.post(f"{API}/projects/{pid}/phone/{path}", json={"seen": None})
        assert r.status_code == 403, r.text
        assert "does not let phones" in r.json()["detail"]
    assert mobile.post(f"{API}/projects/{pid}/phone/stop/job-x").status_code == 403
    assert not jobs(studio, pid)
    assert mobile.put(SETTINGS, json={"phones_run_passes": True}).status_code == 403


def test_one_switch_does_not_turn_the_other(studio):
    studio.put(SETTINGS, json={"rented_nodes": True})
    got = studio.put(SETTINGS, json={"phones_run_passes": True}).json()
    assert got == {"rented_nodes": True, "phones_run_passes": True}


def test_a_phone_still_has_no_owners_route(studio, mobile):
    pid, _ = project(studio, "camera")
    assert mobile.post(f"{API}/projects/{pid}/full-pass", json={}).status_code == 403
    assert mobile.post(f"{API}/projects/{pid}/jobs/job-x/cancel").status_code == 403


def test_an_agent_gets_none_of_it(studio, mobile):
    pid, _ = project(studio, "camera")
    made = studio.post(f"{API}/agent-logins", json={"name": "a", "scope": "read"})
    assert made.status_code == 200, made.text
    agent = TestClient(studio.app, headers={"Authorization": f"Bearer {made.json()['token']}"})
    r = agent.post(f"{API}/projects/{pid}/phone/start/first-look", json={"seen": None})
    assert r.status_code in (401, 403), r.text
    assert not jobs(studio, pid)


def test_before_a_pass_the_two_starts_say_what_runs_and_where(studio, mobile):
    pid, _ = project(studio, "camera")
    got = offers(mobile, pid)

    assert got["seen"] is None and got["stop"] is None and got["additions"] == []
    look, whole = got["starts"]
    assert (look["id"], look["label"]) == ("first-look", "Make a first look")
    assert look["confirm"] == "Makes the cameras and their points · runs on x3"
    assert (whole["id"], whole["label"]) == ("full-pass", "Full pass")
    assert whole["confirm"] == "Dense mesh, from the workflow Camera photographs · runs on x3"
    assert look["reason"] is None and whole["reason"] is None


def test_a_project_without_photographs_is_offered_nothing(studio, mobile):
    pid = studio.post(f"{API}/projects", json={"name": "Empty"}).json()["id"]
    got = offers(mobile, pid)
    assert got["starts"] == [] and got["additions"] == []
    assert go(mobile, pid, "start/full-pass").status_code == 409


def test_a_first_look_makes_cameras_alone_and_then_offers_the_products(studio, farm, mobile):
    pid, _ = project(studio, "camera")

    job = done(studio, farm, mobile, pid, "start/first-look")

    assert farm.ran == ["sfm/colmap", "datasheet/full"]
    assert workflow_of(studio, pid, job)["id"] == "cameras"
    assert studio.get(f"{API}/projects/{pid}").json()["workflow"]["id"] == "camera"
    got = offers(mobile, pid)
    assert got["starts"] == [] and got["seen"] == job["job_id"]
    assert [(a["id"], a["label"], a["reason"]) for a in got["additions"]] == [
        ("dense", "Dense mesh", None),
        ("splat", "Splat", None),
    ]
    assert "out of date" not in got["additions"][0]["confirm"]


def test_adding_makes_only_that_product_on_the_same_cameras(studio, farm, mobile):
    # The camera workflow has the dense mesh on; a splat added from the phone brings no mesh.
    pid, _ = project(studio, "camera")
    done(studio, farm, mobile, pid, "start/first-look")
    farm.ran.clear()

    done(studio, farm, mobile, pid, "add/splat")

    assert farm.ran == [SPLAT, "datasheet/full"]
    assert set(products_of(sheet_of(studio, pid))) == {"splat"}

    farm.ran.clear()
    done(studio, farm, mobile, pid, "add/dense")
    assert "sfm/colmap" not in farm.ran and "mesh/openmvs" in farm.ran
    assert {"splat", "mesh_dense", "points"} <= set(products_of(sheet_of(studio, pid)))
    assert offers(mobile, pid)["additions"] == []


def test_the_first_look_is_told_the_housing_and_lens_of_the_project(studio, farm, mobile):
    pid, _ = project(studio, "uw-action")
    done(studio, farm, mobile, pid, "start/first-look")
    assert "out of date" not in by_id(offers(mobile, pid)["additions"])["splat"]["confirm"]
    farm.ran.clear()

    done(studio, farm, mobile, pid, "add/splat")

    assert farm.ran == [SPLAT, "datasheet/full"]


def test_new_photographs_offer_the_starts_again_and_say_all_is_made_again(studio, farm, mobile):
    pid, run = project(studio, "camera")
    done(studio, farm, mobile, pid, "start/first-look")
    assert upload(studio, pid, run, 4, color=(9, 9, 9), depth=False).status_code == 202

    got = offers(mobile, pid)

    assert [s["id"] for s in got["starts"]] == ["first-look", "full-pass"]
    for added in got["additions"]:
        assert "The pass is out of date: all of it is made again." in added["confirm"]


def test_two_taps_start_one_pass(studio, mobile):
    pid, _ = project(studio, "camera")

    first = go(mobile, pid, "start/first-look", seen=None)
    second = go(mobile, pid, "start/first-look", seen=None)

    assert first.status_code == 200, first.text
    assert second.status_code == 409, second.text
    assert len(jobs(studio, pid)) == 1
    got = offers(mobile, pid)
    assert got["seen"] == got["stop"] == first.json()["job_id"]
    assert got["starts"] == [] and got["additions"] == []


def test_a_screen_read_before_a_pass_that_has_ended_starts_nothing(studio, farm, mobile):
    pid, _ = project(studio, "camera")
    done(studio, farm, mobile, pid, "start/first-look")

    r = go(mobile, pid, "add/splat", seen=None)

    assert r.status_code == 409 and "since this screen was read" in r.json()["detail"]
    assert len(jobs(studio, pid)) == 1


@pytest.mark.parametrize(
    "extra",
    [
        {"from_scratch": True},
        {"products": ["splat"]},
        {"add": ["dense"]},
        {"server": "x"},
        {"workflow": {"id": "action"}},
        {"nodes": ["x3"]},
    ],
)
def test_the_request_takes_nothing_else(studio, mobile, extra):
    pid, _ = project(studio, "camera")
    assert go(mobile, pid, "start/first-look", **extra).status_code == 422
    assert not jobs(studio, pid)


def test_what_is_not_offered_is_not_started(studio, farm, mobile):
    pid, _ = project(studio, "camera")
    assert go(mobile, pid, "start/from-scratch").status_code == 404
    assert go(mobile, pid, "add/textured").status_code == 404
    assert go(mobile, pid, "add/splat").status_code == 409  # no pass to add to
    done(studio, farm, mobile, pid, "start/full-pass")
    assert go(mobile, pid, "start/full-pass").status_code == 409  # the pass is current
    assert go(mobile, pid, "add/dense").status_code == 409  # the pass has it
    assert len(jobs(studio, pid)) == 1


def test_a_full_pass_takes_the_projects_workflow(studio, farm, mobile):
    pid, _ = project(studio, "action")
    job = done(studio, farm, mobile, pid, "start/full-pass")
    assert workflow_of(studio, pid, job)["id"] == "action"
    assert {"mesh/openmvs", SPLAT} <= set(farm.ran)


def test_a_product_no_node_can_make_says_why_and_is_refused(tmp_path):
    farm = Failing(tmp_path)
    farm.node("x3", PHOTOS_ONLY)
    app = make_app(tmp_path / "s", server_client_factory=farm.client, poll_interval_s=0.01)
    with TestClient(app, headers=AUTH) as studio:
        assert studio.post(f"{API}/server", json=LINK).status_code == 200
        studio.put(SETTINGS, json={"phones_run_passes": True})
        mobile = phone(studio)
        pid, _ = project(studio, "cameras")
        full(studio, farm, pid)

        splat = by_id(offers(mobile, pid)["additions"])["splat"]
        assert splat["reason"] == "No render node here can train a splat"
        r = go(mobile, pid, "add/splat")
        assert r.status_code == 409 and r.json()["detail"] == splat["reason"]


def test_a_set_too_large_for_every_node_says_so(tmp_path):
    farm = Failing(tmp_path)
    farm.node("x3", PHOTOS_ONLY, memory_gb=0.5)
    app = make_app(tmp_path / "s", server_client_factory=farm.client, poll_interval_s=0.01)
    with TestClient(app, headers=AUTH) as studio:
        assert studio.post(f"{API}/server", json=LINK).status_code == 200
        studio.put(SETTINGS, json={"phones_run_passes": True})
        mobile = phone(studio)
        pid, _ = project(studio, "camera")

        look, whole = offers(mobile, pid)["starts"]
        assert "needs about" in look["reason"] and "needs about" in whole["reason"]
        assert go(mobile, pid, "start/first-look").status_code == 409
        assert not jobs(studio, pid)


def test_with_no_server_linked_nothing_can_start(tmp_path):
    with TestClient(make_app(tmp_path), headers=AUTH) as studio:
        studio.put(SETTINGS, json={"phones_run_passes": True})
        mobile = phone(studio)
        pid, _ = project(studio, "camera")
        for start in offers(mobile, pid)["starts"]:
            assert start["reason"] == "no Recce server linked: add one in Settings"
        assert go(mobile, pid, "start/first-look").status_code == 409


def test_depth_from_a_phone_has_no_first_look(studio, mobile):
    pid, _ = project(studio, "iphone", depth=True)
    assert [s["id"] for s in offers(mobile, pid)["starts"]] == ["full-pass"]


def test_stop_stops_the_running_pass_and_only_it(studio, farm, mobile):
    pid, _ = project(studio, "camera")
    other, _ = project(studio, "camera")
    job_id = go(mobile, pid, "start/first-look").json()["job_id"]

    assert mobile.post(f"{API}/projects/{other}/phone/stop/{job_id}").status_code == 404
    assert mobile.post(f"{API}/projects/{pid}/phone/stop/job-none").status_code == 404
    r = mobile.post(f"{API}/projects/{pid}/phone/stop/{job_id}")

    assert r.status_code == 200 and r.json() == {"job_id": job_id, "state": "cancelled"}
    again = mobile.post(f"{API}/projects/{pid}/phone/stop/{job_id}")
    assert again.json()["state"] == "cancelled"
    assert offers(mobile, pid)["stop"] is None


def test_a_project_that_is_not_there_is_404(studio, mobile):
    for path in ("start/full-pass", "add/splat"):
        r = mobile.post(f"{API}/projects/prj-none/phone/{path}", json={"seen": None})
        assert r.status_code == 404, r.text
    assert mobile.post(f"{API}/projects/prj-none/phone/stop/job-x").status_code == 404


def test_a_removed_phone_starts_nothing(studio, mobile):
    pid, _ = project(studio, "camera")
    (paired,) = studio.get(f"{API}/pairings").json()["pairings"]
    studio.delete(f"{API}/pairings/{paired['id']}")
    r = mobile.post(f"{API}/projects/{pid}/phone/start/first-look", json={"seen": None})
    assert r.status_code == 401
    assert not jobs(studio, pid)


@pytest.mark.parametrize("path", ["start/first-look", "add/splat"])
def test_the_switch_is_read_once_the_request_has_its_turn(tmp_path, path):
    """A request that waited behind another finds what the owner set meanwhile."""
    switch = tmp_path / studio_settings.FILE
    switch.write_text('{"phones_run_passes": true}')

    class TurnedOffWhileWaiting:
        def __enter__(self):
            switch.write_text('{"phones_run_passes": false}')

        def __exit__(self, *exc):
            return False

    def unused(*args, **kwargs):
        raise AssertionError("nothing is looked at with the switch off")

    routes = APIRouter()
    wired = phone_passes.Studio(tmp_path, *[unused] * 8)
    phone_passes.add_routes(routes, wired, TurnedOffWhileWaiting(), lambda request: "abc")
    app = FastAPI()
    app.include_router(routes)

    r = TestClient(app).post(f"/projects/prj-a/phone/{path}", json={"seen": None})

    assert r.status_code == 403, r.text


def history(studio, pid) -> list[str]:
    return [h["what"] for h in studio.get(f"{API}/projects/{pid}").json()["history"]]


def test_the_history_says_which_phone_started_and_stopped_a_pass(studio, mobile):
    pid, _ = project(studio, "camera")
    (paired,) = studio.get(f"{API}/pairings").json()["pairings"]

    job_id = go(mobile, pid, "start/first-look").json()["job_id"]
    assert mobile.post(f"{API}/projects/{pid}/phone/stop/{job_id}").status_code == 200

    name = paired["client_name"]
    said = [line for line in history(studio, pid) if "paired phone" in line]
    assert said == [
        f"full pass {job_id}: stopped from the paired phone {name}",
        f"full pass {job_id}: started from the paired phone {name}",
    ]
    with studio.app.state.store.get(pid).db() as conn:
        rows = conn.execute("select who, client from history where what like '%paired phone%'")
        assert {tuple(row) for row in rows} == {("phone", paired["id"])}
