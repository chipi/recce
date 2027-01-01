"""Where a person confirms a pass they pick Automatic or one render node (ADR-0059): the choice is
remembered for the project and used however a pass starts."""

import json
import time

import httpx
import pytest
from fastapi.testclient import TestClient
from svc_helpers import AUTH, HEADER, make_app, upload
from test_fullpass import API, FakeServer, link, wait_for

STAGES = ["sfm/colmap", "mesh/tsdf", "mesh/textured", "mesh/openmvs", "datasheet/full"]


def node(name, state="idle", stages=STAGES, **more):
    return {"name": name, "key": f"id-{name}", "state": state, "stages": list(stages),
            "behind": [], "memory_gb": 64, "machine": {}, "nameable": True} | more  # fmt: skip


class Server(FakeServer):
    def __init__(self, nodes, features=("job_node",), job_state="done"):
        super().__init__(job_state=job_state)
        self.nodes, self.features, self.freed = nodes, list(features), []
        self.mute = False

    def handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/server/v1/")
        if path == "nodes" and self.mute:
            return httpx.Response(503)
        if path == "nodes":
            return httpx.Response(200, json={"nodes": self.nodes, "queue": []})
        if path == "jobs/sj-1/automatic":
            self.freed.append("sj-1")
            return httpx.Response(200, json={"job_id": "sj-1"})
        response = super().handle(request)
        if path != "health":
            return response
        return httpx.Response(200, json=response.json() | {"features": self.features})


@pytest.fixture
def studio(tmp_path):
    opened: list[TestClient] = []

    def build(fake: Server):
        app = make_app(tmp_path, server_client_factory=fake.client, poll_interval_s=0.01)
        client = TestClient(app, headers=AUTH).__enter__()
        opened.append(client)
        pid = client.post(f"{API}/projects", json={"name": "Room"}).json()["id"]
        run = client.post(f"{API}/projects/{pid}/runs", json={"manifest": HEADER}).json()["run_id"]
        for i in (1, 2, 3):
            assert upload(client, pid, run, i).status_code == 202
        link(client)
        return client, pid

    yield build
    for client in opened:
        client.__exit__(None, None, None)


def start(client, pid, **body):
    r = client.post(f"{API}/projects/{pid}/full-pass", json=body)
    assert r.status_code == 200, r.text
    job_id = r.json()["job_id"]
    wait_for(client, pid, job_id)
    return job_id


def sent(fake):
    return [job["params"].get("node") for job in fake.jobs]


def offers(client, pid, **query):
    r = client.get(f"{API}/projects/{pid}/runs-on", params=query)
    assert r.status_code == 200, r.text
    return r.json()


def warnings(client, pid, job_id):
    return " ".join(client.get(f"{API}/projects/{pid}/jobs/{job_id}").json()["warnings"])


def test_the_choice_is_sent_and_remembered_until_another_is_made(studio):
    fake = Server([node("x3"), node("mbp")])
    client, pid = studio(fake)

    start(client, pid)
    start(client, pid, node="id-mbp")
    start(client, pid)
    start(client, pid, node="auto")
    start(client, pid)

    assert sent(fake) == [None, "id-mbp", "id-mbp", None, None]
    assert offers(client, pid)["chosen"] == "auto"


def test_the_confirm_step_lists_the_computers_and_how_each_is(studio):
    nodes = [node("x3", "busy"), node("mbp", resting="on battery"), node("dgx", "paused")]
    client, pid = studio(Server([*nodes, node("old", "offline")]))

    found = offers(client, pid)

    assert [(o["name"], o["state"]) for o in found["options"]] == [
        ("x3", "busy"), ("mbp", "on battery"), ("dgx", "paused"), ("old", "offline")
    ]  # fmt: skip


def test_one_computer_is_nothing_to_choose(studio):
    client, pid = studio(Server([node("x3")]))
    assert offers(client, pid) == {"options": [], "chosen": "auto", "said": None}


def test_what_the_chosen_computer_cannot_make_is_said_before_the_pass(studio):
    weak = node("mbp", stages=[s for s in STAGES if s != "mesh/textured"])
    client, pid = studio(Server([node("x3"), weak]))

    (x3, mbp) = offers(client, pid)["options"]

    assert x3["says"] is None
    assert mbp["says"] == "The texture is made on x3: mbp cannot make it."


def test_a_computer_that_is_gone_is_said_once_and_the_pass_runs_on_automatic(studio):
    fake = Server([node("x3"), node("mbp")])
    client, pid = studio(fake)
    start(client, pid, node="id-mbp")
    fake.nodes = [node("x3"), node("dgx")]

    before = offers(client, pid)
    job_id = start(client, pid)

    assert before["said"] == "mbp is no longer there: this runs on Automatic."
    assert "mbp is no longer there" in warnings(client, pid, job_id)
    assert sent(fake) == ["id-mbp", None]
    assert offers(client, pid)["said"] is None


def test_asking_for_a_computer_that_is_not_there_starts_nothing(studio):
    fake = Server([node("x3"), node("mbp")])
    client, pid = studio(fake)

    r = client.post(f"{API}/projects/{pid}/full-pass", json={"node": "id-gone"})

    assert r.status_code == 409 and fake.jobs == []


def test_a_computer_that_does_not_take_your_work_is_not_offered_or_sent(studio):
    fake = Server([node("x3"), node("mbp"), node("theirs", nameable=False)])
    client, pid = studio(fake)

    assert [o["name"] for o in offers(client, pid)["options"]] == ["x3", "mbp"]
    r = client.post(f"{API}/projects/{pid}/full-pass", json={"node": "id-theirs"})
    assert r.status_code == 409 and fake.jobs == []


def test_an_older_server_is_refused_a_choice_and_told_of_a_remembered_one(studio):
    fake = Server([node("x3"), node("mbp")])
    client, pid = studio(fake)
    start(client, pid, node="id-mbp")
    fake.features = []

    r = client.post(f"{API}/projects/{pid}/full-pass", json={"node": "id-mbp"})
    job_id = start(client, pid)

    assert r.status_code == 409 and "older" in r.json()["detail"]
    assert sent(fake) == ["id-mbp", None]
    assert "older" in warnings(client, pid, job_id)
    assert offers(client, pid)["options"] == []


def test_a_retry_takes_the_choice_of_today(studio):
    fake = Server([node("x3"), node("mbp")], job_state="failed")
    client, pid = studio(fake)
    failed = start(client, pid, node="id-mbp")
    start(client, pid, node="id-x3")

    r = client.post(f"{API}/projects/{pid}/jobs/{failed}/retry")

    assert r.status_code == 200, r.text
    wait_for(client, pid, r.json()["job_id"])
    assert sent(fake) == ["id-mbp", "id-x3", "id-x3"]


def test_a_waiting_job_is_continued_on_automatic(studio):
    fake = Server([node("x3"), node("mbp", "paused")], job_state="running")
    client, pid = studio(fake)
    r = client.post(f"{API}/projects/{pid}/full-pass", json={"node": "id-mbp"})
    job_id = r.json()["job_id"]
    wait_for(client, pid, job_id, want=("running",))
    while not fake.polls:  # the server's job is recorded before it is asked for
        time.sleep(0.01)

    freed = client.post(f"{API}/projects/{pid}/jobs/{job_id}/automatic")

    assert freed.status_code == 200, freed.text
    assert fake.freed == ["sj-1"]
    client.post(f"{API}/projects/{pid}/jobs/{job_id}/cancel")


def test_a_phones_offer_names_the_computer_the_pass_goes_to(studio):
    fake = Server([node("x3"), node("mbp")])
    client, pid = studio(fake)
    start(client, pid, node="id-mbp")
    client.put(f"{API}/studio-settings", json={"phones_run_passes": True})
    run = client.post(f"{API}/projects/{pid}/runs", json={"manifest": HEADER}).json()["run_id"]
    assert upload(client, pid, run, 9).status_code == 202

    said = json.dumps(client.get(f"{API}/projects/{pid}/phone").json()["offers"])

    assert "runs on mbp" in said and "x3" not in said


def test_a_server_that_does_not_say_its_computers_is_said_so(studio):
    fake = Server([node("x3"), node("mbp")])
    client, pid = studio(fake)
    fake.mute = True

    r = client.post(f"{API}/projects/{pid}/full-pass", json={"node": "id-mbp"})

    assert r.status_code == 409 and "does not answer" in r.json()["detail"]
    assert fake.jobs == []


def test_a_computer_remembered_by_its_host_is_found_once_it_has_an_id(studio):
    old = node("mbp", key="laptop-host", machine={"host": "laptop-host"})
    fake = Server([node("x3"), old])
    client, pid = studio(fake)
    start(client, pid, node="laptop-host")
    fake.nodes = [node("x3"), old | {"key": "id-new", "machine": {"host": "laptop-host",
                                                                 "node_id": "id-new"}}]  # fmt: skip

    chosen = offers(client, pid)
    job_id = start(client, pid)

    assert (chosen["chosen"], chosen["said"]) == ("id-new", None)
    assert sent(fake) == ["laptop-host", "id-new"]
    assert "no longer there" not in warnings(client, pid, job_id)


def test_a_dense_mesh_that_will_come_out_smaller_is_said_before(studio, monkeypatch):
    fake = Server([node("x3"), node("mbp", memory_gb=10)])
    client, pid = studio(fake)
    # 200 photographs: 8.6 GB reduced, 15 GB at the asked size.
    monkeypatch.setattr("recon.service.app.pass_size", lambda *a: (200, 1920, 2_000_000))

    (x3, mbp) = offers(client, pid, add="dense")["options"]

    assert x3["says"] is None
    assert mbp["says"] == "The dense mesh comes out smaller on mbp: it has too little memory."
