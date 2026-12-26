"""What the Studio passes on to a server: deleting a finished job there, the public address of
share links, and who can open each share."""

import httpx
from test_fullpass import FakeServer
from test_pipeline_wiring import passed
from test_servers import API, Studio, invitation, link, recce_server, serve

from recon.service.auth import ROUTES


def test_the_new_routes_are_the_studios_own():
    for method, path in (
        ("DELETE", "/api/v1/projects/{project_id}/jobs/{job_id}/server"),
        ("GET", "/api/v1/servers/{server_id}/public-url"),
        ("PUT", "/api/v1/servers/{server_id}/public-url"),
    ):
        assert ROUTES[(method, path)] == "owner"


class Forgets(FakeServer):
    deleted: int = 0

    def handle(self, request):
        if request.method == "DELETE" and request.url.path.endswith("jobs/sj-1"):
            self.deleted += 1
            return httpx.Response(200, json={"job_id": "sj-1", "freed_bytes": 1234})
        return super().handle(request)


def test_a_finished_job_is_deleted_from_the_server_once(tmp_path):
    fake = Forgets()
    client, pid, job = passed(tmp_path, fake)
    with client:
        url = f"{API}/projects/{pid}/jobs/{job['job_id']}"
        assert client.get(f"{API}/projects/{pid}/jobs").json()[0]["on_server"] is True
        answer = client.delete(f"{url}/server")
        assert answer.status_code == 200 and answer.json() == {"freed_bytes": 1234}
        assert fake.deleted == 1
        assert client.get(f"{API}/projects/{pid}/jobs").json()[0]["on_server"] is False
        assert client.delete(f"{url}/server").status_code == 409 and fake.deleted == 1
        # The job and its results stay in the project.
        assert client.get(url).json()["state"] == "done"
        assert client.delete(f"{API}/projects/{pid}/jobs/job-none/server").status_code == 404


def test_a_job_that_runs_is_not_deleted_from_the_server(tmp_path):
    client, pid, job = passed(tmp_path, Forgets())
    with client:
        project = client.app.state.store.get(pid)
        project.update_job(job["job_id"], "running", 0.5)
        answer = client.delete(f"{API}/projects/{pid}/jobs/{job['job_id']}/server")
        assert answer.status_code == 409 and "cancel" in answer.json()["detail"]


def test_the_owner_sets_the_address_share_links_start_with(tmp_path):
    ident, app = recce_server(tmp_path, "farm")
    with (
        serve(app, ident) as server,
        Studio(tmp_path, "owner") as owner,
        Studio(tmp_path, "friend") as friend,
    ):
        mine = link(owner, server.url, ident.pin)["id"]
        line = invitation(owner, mine, server.url, "Ana")
        theirs = friend.post(f"{API}/servers/join", json={"line": line}).json()["id"]
        url = f"{API}/servers/{mine}/public-url"
        assert owner.get(url).json() == {"url": None}
        said = {"url": "https://recce.example.org"}
        assert owner.put(url, json=said).json() == said
        assert owner.get(url).json() == said
        assert owner.put(url, json={"url": "nonsense"}).status_code == 422
        assert owner.put(url, json={"url": None}).json() == {"url": None}
        assert friend.get(f"{API}/servers/{theirs}/public-url").status_code == 409


def test_each_share_says_who_can_open_it(tmp_path):
    client, pid, _ = passed(tmp_path, FakeServer())
    with client:
        project = client.app.state.store.get(pid)
        project.add_share("s1", "https://recce.example.org/s/s1/", "anonymous", None)
        project.add_share("s2", "http://127.0.0.1:9/s/s2/", "anonymous", None)
        shares = client.get(f"{API}/projects/{pid}/shares").json()
        said = {x["share_id"]: x["reach_words"] for x in shares}
        assert said["s1"].startswith("Anyone who has this link")
        assert said["s2"] == "Only this computer can open this link."


class Old(FakeServer):
    """A server from before jobs could be deleted."""

    def handle(self, request):
        if request.method == "DELETE" and request.url.path.endswith("jobs/sj-1"):
            return httpx.Response(404, json={"detail": "Not Found"})
        return super().handle(request)


def test_an_old_server_is_not_taken_to_have_deleted_the_job(tmp_path):
    client, pid, job = passed(tmp_path, Old())
    with client:
        answer = client.delete(f"{API}/projects/{pid}/jobs/{job['job_id']}/server")
        assert answer.status_code == 502, answer.text
        assert client.get(f"{API}/projects/{pid}/jobs").json()[0]["on_server"] is True


def test_a_share_without_a_public_address_says_it_stays_on_the_network(tmp_path):
    client, pid, _ = passed(tmp_path, FakeServer())
    with client:
        project = client.app.state.store.get(pid)
        for share_id, host in (("s1", "192.168.1.20:8711"), ("s2", "box.tail1234.ts.net")):
            project.add_share(share_id, f"http://{host}/s/{share_id}/", "anonymous", None)
        shares = client.get(f"{API}/projects/{pid}/shares").json()
        for share in shares:
            assert share["reach"] == "network"
            assert share["reach_words"] == "Opens only on your network or Tailscale"
        made = client.post(f"{API}/projects/{pid}/shares", json={})
        assert made.status_code == 200, made.text
        said = made.json()
        assert said["reach"] in ("computer", "network", "public") and said["reach_words"]
