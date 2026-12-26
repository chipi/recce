"""What a linked server holds, shown and removed from the Studio, and the node commands."""

import sys
from pathlib import Path

from test_servers import OWNERS, Studio, invitation, link, node, recce_server

from recon import tlspin

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "fixtures" / "server"))
import scene
from tls_server import serve

API = "/api/v1"
B = "/server/v1"


def _server_job(url: str, pin: str, n: int, project: dict | None) -> str:
    """A job on the server, sent with the owner's login as the Studio's pass would."""
    with tlspin.server_client(url, pin) as client:
        client.base_url = url
        client.headers["Authorization"] = f"Bearer {OWNERS}"
        body = scene.upload_scene(client, n=n)
        if project:
            body["project"] = project
        said = client.post(f"{B}/jobs", json=body)
        assert said.status_code == 200, said.text
        return said.json()["job_id"]


def test_what_is_held_is_told_by_project_and_removed_leaving_the_catalog(tmp_path):
    ident, app = recce_server(tmp_path, "farm")
    with serve(app, ident) as server, Studio(tmp_path) as c:
        sid = link(c, server.url, ident.pin)["id"]
        label = c.get(f"{API}/servers").json()["servers"][0]["label"]
        pid = c.post(f"{API}/projects", json={"name": "Desk"}).json()["id"]
        mine = _server_job(server.url, ident.pin, 3, {"id": pid, "name": "Desk"})
        lost = _server_job(server.url, ident.pin, 4, {"id": "gone-id", "name": "Old shed"})
        project = c.app.state.store.get(pid)
        job = project.create_job("full_pass", server.url)
        project.set_server_job(job, mine)

        said = c.get(f"{API}/servers/{sid}/holdings").json()

        whose = {j["job_id"]: j["project"] for j in said["jobs"]}
        assert whose[mine] == {"state": "here", "id": pid, "name": "Desk"}
        assert whose[lost] == {"state": "gone", "id": "gone-id", "name": "Old shed"}
        here = c.get(f"{API}/projects/{pid}/holdings").json()["servers"]
        assert [(s["server_id"], s["jobs"]) for s in here] == [(sid, 1)]

        url = f"{API}/servers/{sid}/holdings/delete"
        assert c.post(url, json={"everything": True, "confirm": "nope"}).status_code == 409
        would = c.post(f"{API}/projects/{pid}/holdings/delete", json={"dry_run": True}).json()
        assert would["jobs"] == 1 and len(project.jobs()) == 1

        done = c.post(f"{API}/projects/{pid}/holdings/delete", json={}).json()

        assert done["jobs"] == 1 and done["freed_bytes"] == would["freed_bytes"]
        assert project.server_job(job) is None and project.job(job)  # the catalog keeps it
        assert c.get(f"{API}/projects/{pid}").status_code == 200
        assert c.get(f"{API}/projects/{pid}/holdings").json()["servers"] == []
        everything = c.post(url, json={"everything": True, "confirm": label}).json()
        assert everything["jobs"] == 1
        assert c.get(f"{API}/servers/{sid}/holdings").json()["jobs"] == []


def test_a_catalog_that_cannot_be_read_marks_no_project_gone(tmp_path, monkeypatch):
    from recon.project.store import ProjectStore

    ident, app = recce_server(tmp_path, "farm")
    with serve(app, ident) as server, Studio(tmp_path) as c:
        sid = link(c, server.url, ident.pin)["id"]
        _server_job(server.url, ident.pin, 3, {"id": "p", "name": "Desk"})

        def broken(self):
            raise OSError("the disk is away")

        monkeypatch.setattr(ProjectStore, "survey", broken)
        (job,) = c.get(f"{API}/servers/{sid}/holdings").json()["jobs"]

        assert job["project"]["state"] == "unknown"


def test_a_members_studio_reaches_only_its_own_and_steers_no_node(tmp_path):
    ident, app = recce_server(tmp_path, "farm")
    with (
        serve(app, ident) as server,
        Studio(tmp_path, "owner") as owner,
        Studio(tmp_path, "friend") as friend,
    ):
        mine = link(owner, server.url, ident.pin)["id"]
        line = invitation(owner, mine, server.url, "Ana")
        theirs = friend.post(f"{API}/servers/join", json={"line": line}).json()["id"]
        job = _server_job(server.url, ident.pin, 3, {"id": "p", "name": "Owner's loft"})
        node(server.url, ident.pin, "x3")
        owner_id = owner.get(f"{API}/servers/{mine}/holdings").json()["member_id"]

        seen = friend.get(f"{API}/servers/{theirs}/holdings")

        assert seen.json()["jobs"] == [] and "loft" not in seen.text
        url = f"{API}/servers/{theirs}/holdings"
        assert friend.get(url, params={"member_id": owner_id}).status_code == 403
        assert friend.post(f"{url}/delete", json={"jobs": [job]}).status_code == 404
        (row,) = owner.get(f"{API}/nodes").json()["servers"]
        nid = row["nodes"][0]["id"]
        command = {"kind": "clear_cache"}
        refused = friend.post(f"{API}/nodes/{nid}/commands?server={theirs}", json=command)
        assert refused.status_code == 409
        assert friend.get(f"{API}/servers/{theirs}/late-results").status_code == 409
        # The node of the test server is of no build that takes commands.
        said = owner.post(f"{API}/nodes/{nid}/commands?server={mine}", json=command)
        assert said.status_code == 409 and "update it" in said.json()["detail"]
        bad = {"kind": "set_limits", "params": {"keep_results_h": 1000}}
        assert owner.post(f"{API}/nodes/{nid}/commands?server={mine}", json=bad).status_code == 422
        other = {"kind": "shell", "params": {}}
        assert (
            owner.post(f"{API}/nodes/{nid}/commands?server={mine}", json=other).status_code == 422
        )
        window = f"{API}/servers/{mine}/late-results"
        assert owner.get(window).json() == {"hours": 24}
        assert owner.put(window, json={"hours": 48}).json() == {"hours": 48}
