"""An open run says whether photographs are arriving, so that the Studio does not offer to end one
that is being captured."""

from svc_helpers import upload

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
