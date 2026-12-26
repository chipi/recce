"""What the Studio passes to and takes from the camera stage: the housing port and lens of a
workflow, a pass with no mesh, and a failed pass's reason in the person's words."""

import json

import pytest
from fastapi.testclient import TestClient
from svc_helpers import AUTH, HEADER, make_app, upload
from test_fullpass import DATASHEET, FakeServer, start, wait_for

from recon import workflows as wf
from recon.service.app import _from_workflow
from recon.service.fullpass import said_for_a_person
from recon.service.products import _SETTINGS

API = "/api/v1"
SPLAT = b"ply\nformat ascii 1.0\nelement vertex 0\nend_header\n"


@pytest.mark.parametrize(
    ("workflow", "port", "lens"),
    [
        ("uw-dslr", "unknown", None),
        ("uw-action", "unknown", "wide"),
        ("action", None, "wide"),
        ("dslr", None, None),
        ("iphone", None, None),
    ],
)
def test_a_full_pass_says_the_port_and_the_lens_of_its_workflow(tmp_path, workflow, port, lens):
    store = wf.WorkflowStore(tmp_path)
    _, params, _ = _from_workflow(store, {"id": workflow, "version": 1})
    assert (params.get("port"), params.get("lens")) == (port, lens)


def test_a_persons_workflow_keeps_the_port_it_was_given(tmp_path):
    store = wf.WorkflowStore(tmp_path)
    made = store.create("Reef", {"id": "uw-dslr"})
    steps = made["steps"]
    steps["sfm"]["settings"]["port"] = "flat"
    store.save(made["id"], steps)
    latest = store.get(made["id"])
    _, params, _ = _from_workflow(store, {"id": made["id"], "version": latest["version"]})
    assert params["port"] == "flat"
    assert {"port", "lens"} <= set(_SETTINGS)


def test_a_reason_for_the_person_is_said_without_its_wrapping():
    spot = (
        "These photographs were taken from one spot: "
        "move between photographs so the model has depth."
    )
    assert said_for_a_person(f"sfm/colmap: ValueError: {spot}") == spot
    assert said_for_a_person("sfm/colmap: KeyError: 'x'") is None
    assert said_for_a_person("no gpu") is None


class Splats(FakeServer):
    """A server whose job made a splat and a datasheet, and no mesh."""

    def handle(self, request):
        answer = super().handle(request)
        if request.url.path.endswith("jobs/sj-1") and answer.json().get("state") == "done":
            body = answer.json()
            outputs = body["outputs"]
            del outputs["mesh"]
            self.blobs[wf_sha(SPLAT)] = SPLAT
            outputs["splat_ply"] = wf_sha(SPLAT)
            return type(answer)(200, json=body)
        return answer


def wf_sha(data: bytes) -> str:
    import hashlib

    return hashlib.sha256(data).hexdigest()


def passed(tmp_path, fake):
    app = make_app(tmp_path, server_client_factory=fake.client, poll_interval_s=0.01)
    client = TestClient(app, headers=AUTH)
    client.__enter__()
    pid = client.post(f"{API}/projects", json={"name": "Reef"}).json()["id"]
    run = client.post(f"{API}/projects/{pid}/runs", json={"manifest": HEADER}).json()["run_id"]
    assert upload(client, pid, run, 1).status_code == 202
    app.state.drain(pid)
    return client, pid, wait_for(client, pid, start(client, pid))


def test_a_pass_that_made_only_a_splat_comes_home(tmp_path):
    fake = Splats()
    sheet = {k: v for k, v in DATASHEET.items() if k not in ("mesh", "products")}
    fake.sheet = sheet | {"products": [{"kind": "splat", "file": "products/splat.ply"}]}
    client, pid, job = passed(tmp_path, fake)
    with client:
        assert job["state"] == "done", job
        assert "mesh" not in job["result"] and job["result"]["splat"]
        got = client.get(f"{API}/projects/{pid}/datasheet").json()
        assert [p["kind"] for p in got["products"]] == ["splat"]
        assert client.get(f"{API}/projects/{pid}").json()["has_full_pass"] is True
        phone = client.get(f"{API}/projects/{pid}/phone").json()
        assert [p["id"] for p in phone["products"]] == ["splat"]


class OneSpot(FakeServer):
    def _early_answer(self):
        import httpx

        error = (
            "sfm/colmap: ValueError: These photographs were taken from one spot: move between"
            " photographs so the model has depth."
        )
        return httpx.Response(200, json={"state": "failed", "error": error})


def test_a_failed_pass_says_the_reason_as_the_jobs_message(tmp_path):
    client, _, job = passed(tmp_path, OneSpot())
    with client:
        assert job["state"] == "failed"
        assert job["error"].startswith("These photographs were taken from one spot"), job["error"]
        assert json.dumps(job).count("ValueError") == 0
