"""An open run says whether photographs are arriving, so that the Studio does not offer to end one
that is being captured."""

from svc_helpers import HEADER, upload
from test_roles import phone

from recon.service import activity

API = "/api/v1"


def test_an_open_run_says_whether_photographs_are_arriving(client, project, run):
    def row() -> dict:
        (found,) = client.get(f"{API}/projects/{project}").json()["runs"]
        return found

    assert row()["ended_at"] is None and row()["receiving"] is False

    assert upload(client, project, run, 1).status_code == 202
    assert row()["receiving"] is True

    assert client.post(f"{API}/projects/{project}/runs/{run}/end").status_code == 200
    assert row()["ended_at"] and "receiving" not in row()


def test_the_studio_does_not_end_a_phones_run_while_photographs_arrive(
    client, project, monkeypatch
):
    sender, other = phone(client), phone(client, "another")
    body = {"manifest": HEADER}
    run = sender.post(f"{API}/projects/{project}/runs", json=body).json()["run_id"]
    assert upload(sender, project, run, 1).status_code == 202
    url = f"{API}/projects/{project}/runs/{run}/end"

    refused = client.post(url)
    assert refused.status_code == 409
    assert refused.json()["detail"] == "Photographs are still arriving for this run."
    assert other.post(url).status_code == 409
    monkeypatch.setattr(activity, "CAPTURE_S", 0.0)  # the window has passed
    assert client.post(url).status_code == 200


def test_the_phone_ends_its_own_run_at_once(client, project):
    sender = phone(client)
    body = {"manifest": HEADER}
    run = sender.post(f"{API}/projects/{project}/runs", json=body).json()["run_id"]
    assert upload(sender, project, run, 1).status_code == 202
    assert sender.post(f"{API}/projects/{project}/runs/{run}/end").status_code == 200
