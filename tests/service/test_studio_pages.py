import json

import httpx
import pytest
from fastapi.testclient import TestClient
from svc_helpers import AUTH, HEADER, make_app, upload
from test_fullpass import (
    API,
    SERVER,
    SERVER_TOKEN,
    FakeServer,
    start,
    wait_for,
)


def test_project_detail_and_library_rows(client, project, run):
    upload(client, project, run, 1)
    upload(client, project, run, 2)
    d = client.get(f"/api/v1/projects/{project}").json()
    assert set(d) == {
        "id", "name", "created_at", "photo_count", "latest_photo", "runs", "history",
        "tags", "archived", "updated_at", "has_full_pass", "thumbnail", "workflow",
        "rejected", "preview_stale", "picture_pinned", "scale", "placed_share", "protected",
        "outcome",
    }  # fmt: skip
    assert d["photo_count"] == 2 and d["latest_photo"] == {"run_id": run, "photo_id": "000002.png"}
    assert d["runs"][0]["run_id"] == run and d["runs"][0]["device"] == "test"
    assert d["runs"][0]["photos"] == 2
    row = next(p for p in client.get("/api/v1/projects").json() if p["id"] == project)
    assert row["latest_photo"] == d["latest_photo"]
    assert client.get("/api/v1/projects/prj-nope").status_code == 404


def test_an_empty_project_has_no_latest_photo(client, project):
    assert client.get(f"/api/v1/projects/{project}").json()["latest_photo"] is None


def stages(*pairs):
    return [{"stage": s, "state": st, "attempts": a} for s, st, a in pairs]


class StagedServer(FakeServer):
    """Reports a stage list that moves with the polls."""

    def handle(self, request):
        resp = super().handle(request)
        if request.url.path.endswith("jobs/sj-1") and resp.status_code == 200:
            body = resp.json()
            if body["state"] == "done":
                st = stages(("mesh/tsdf", "done", 1), ("datasheet/full", "done", 1))
            else:
                st = stages(("mesh/tsdf", "running", 1), ("datasheet/full", "waiting", 0))
            return httpx.Response(200, json={**body, "stages": st})
        return resp


def test_jobs_list_and_stages(tmp_path):
    fake = StagedServer()
    app = make_app(tmp_path, server_client_factory=fake.client, poll_interval_s=0.01)
    with TestClient(app, headers=AUTH) as c:
        pid = c.post(f"{API}/projects", json={"name": "J"}).json()["id"]
        run = c.post(f"{API}/projects/{pid}/runs", json={"manifest": HEADER}).json()["run_id"]
        upload(c, pid, run, 1)
        assert c.get(f"{API}/projects/{pid}/jobs").json() == []
        job_id = start(c, pid)
        job = wait_for(c, pid, job_id)
        assert job["stages"] == stages(("mesh/tsdf", "done", 1), ("datasheet/full", "done", 1))
        assert job["server"] == SERVER and job["created_at"]
        second = wait_for(c, pid, start(c, pid))
        listed = c.get(f"{API}/projects/{pid}/jobs").json()
        assert [j["job_id"] for j in listed] == [second["job_id"], job_id]
        assert set(listed[0]) == {
            "job_id", "kind", "state", "progress", "created_at", "server", "error", "stages",
                "warnings", "server_label", "on_server", "outcome",
        }  # fmt: skip
        assert listed[0]["on_server"] is True
        assert listed[0]["kind"] == "full_pass"


def test_a_job_has_no_stages_before_the_server_reports_any(tmp_path):
    fake = FakeServer()
    app = make_app(tmp_path, server_client_factory=fake.client, poll_interval_s=0.01)
    with TestClient(app, headers=AUTH) as c:
        pid = c.post(f"{API}/projects", json={"name": "N"}).json()["id"]
        run = c.post(f"{API}/projects/{pid}/runs", json={"manifest": HEADER}).json()["run_id"]
        upload(c, pid, run, 1)
        assert wait_for(c, pid, start(c, pid))["stages"] == []


def test_job_status_events_carry_the_stages(tmp_path):
    fake = StagedServer()
    app = make_app(tmp_path, server_client_factory=fake.client, poll_interval_s=0.01)
    seen = []
    app.state.bus.publish = lambda pid, kind, data: seen.append((kind, data))
    with TestClient(app, headers=AUTH) as c:
        pid = c.post(f"{API}/projects", json={"name": "E"}).json()["id"]
        run = c.post(f"{API}/projects/{pid}/runs", json={"manifest": HEADER}).json()["run_id"]
        upload(c, pid, run, 1)
        wait_for(c, pid, start(c, pid))
    jobs = [d for k, d in seen if k == "job_status"]
    assert all("stages" in d for d in jobs)
    assert any(d["stages"] and d["stages"][0]["state"] == "running" for d in jobs)


def published(fclient, pid):
    wait_for(fclient, pid, start(fclient, pid))
    return fclient.post(f"{API}/projects/{pid}/shares", json={}).json()


def test_shares_list_and_revoke(tmp_path):
    fake = FakeServer()
    removed = []
    inner = fake.handle

    def handle(request):
        if request.method == "DELETE":
            removed.append(request.url.path)
            return httpx.Response(204)
        return inner(request)

    fake.handle = handle
    app = make_app(tmp_path, server_client_factory=fake.client, poll_interval_s=0.01)
    with TestClient(app, headers=AUTH) as c:
        pid = c.post(f"{API}/projects", json={"name": "S"}).json()["id"]
        run = c.post(f"{API}/projects/{pid}/runs", json={"manifest": HEADER}).json()["run_id"]
        upload(c, pid, run, 1)
        assert c.get(f"{API}/projects/{pid}/shares").json() == []
        shared = published(c, pid)
        listed = c.get(f"{API}/projects/{pid}/shares").json()
        assert set(listed[0]) == {
            "share_id", "url", "kind", "created_at", "reconstruction", "revoked_at", "server",
            "expires_at", "expired", "views", "reach", "reach_words",
        }  # fmt: skip
        assert listed[0]["reach_words"]
        assert listed[0]["url"] == shared["url"] and listed[0]["revoked_at"] is None
        assert listed[0]["reconstruction"].startswith("rec-")
        gone = c.delete(f"{API}/projects/{pid}/shares/{shared['share_id']}")
        assert gone.status_code == 200 and gone.json()["ok"] is True
        assert removed == [f"/server/v1/shares/{shared['share_id']}"]
        assert (
            c.get(f"{API}/projects/{pid}/shares").json()[0]["revoked_at"]
            == gone.json()["revoked_at"]
        )
        assert c.delete(f"{API}/projects/{pid}/shares/shr-nope").status_code == 404


def test_revoking_with_a_failing_server_marks_nothing(tmp_path):
    fake = FakeServer()
    inner = fake.handle
    fake.handle = lambda r: httpx.Response(500) if r.method == "DELETE" else inner(r)
    app = make_app(tmp_path, server_client_factory=fake.client, poll_interval_s=0.01)
    with TestClient(app, headers=AUTH) as c:
        pid = c.post(f"{API}/projects", json={"name": "S"}).json()["id"]
        run = c.post(f"{API}/projects/{pid}/runs", json={"manifest": HEADER}).json()["run_id"]
        upload(c, pid, run, 1)
        shared = published(c, pid)
        assert c.delete(f"{API}/projects/{pid}/shares/{shared['share_id']}").status_code == 502
        assert c.get(f"{API}/projects/{pid}/shares").json()[0]["revoked_at"] is None


def test_a_server_without_the_route_does_not_count_as_removed(tmp_path):
    # An older server answers its generic 404 for a route it lacks: the share is still public.
    fake = FakeServer()
    inner = fake.handle
    fake.handle = lambda r: (
        httpx.Response(404, json={"detail": "Not Found"}) if r.method == "DELETE" else inner(r)
    )
    app = make_app(tmp_path, server_client_factory=fake.client, poll_interval_s=0.01)
    with TestClient(app, headers=AUTH) as c:
        pid = c.post(f"{API}/projects", json={"name": "S"}).json()["id"]
        run = c.post(f"{API}/projects/{pid}/runs", json={"manifest": HEADER}).json()["run_id"]
        upload(c, pid, run, 1)
        shared = published(c, pid)
        assert c.delete(f"{API}/projects/{pid}/shares/{shared['share_id']}").status_code == 502
        assert c.get(f"{API}/projects/{pid}/shares").json()[0]["revoked_at"] is None


def test_a_share_is_removed_from_the_server_it_was_made_on(tmp_path):
    # The last server a full pass used may not be the one a share lives on.
    fake = FakeServer()
    app = make_app(tmp_path, server_client_factory=fake.client, poll_interval_s=0.01)
    with TestClient(app, headers=AUTH) as c:
        pid = c.post(f"{API}/projects", json={"name": "S"}).json()["id"]
        run = c.post(f"{API}/projects/{pid}/runs", json={"manifest": HEADER}).json()["run_id"]
        upload(c, pid, run, 1)
        shared = published(c, pid)
        project = app.state.store.get(pid)
        with project.db() as conn:
            conn.execute("update shares set server = 'http://elsewhere:9'")
        gone = c.delete(f"{API}/projects/{pid}/shares/{shared['share_id']}")
        assert gone.status_code == 409 and "elsewhere" in gone.json()["detail"]
        assert c.get(f"{API}/projects/{pid}/shares").json()[0]["revoked_at"] is None


def test_revoking_needs_a_known_server(tmp_path):
    fake = FakeServer()
    app = make_app(tmp_path, server_client_factory=fake.client, poll_interval_s=0.01)
    with TestClient(app, headers=AUTH) as c:
        pid = c.post(f"{API}/projects", json={"name": "S"}).json()["id"]
        app.state.store.get(pid).add_share("shr-x", "http://s/s/x/", "anonymous", None)
        assert c.delete(f"{API}/projects/{pid}/shares/shr-x").status_code == 409


def test_share_options_go_to_the_server_and_the_expiry_is_kept(tmp_path):
    fake = FakeServer()
    inner = fake.handle

    def handle(request):
        if request.url.path.endswith("/shares") and request.method == "POST":
            body = json.loads(request.content)
            sid = f"{len(fake.shares):032x}"
            answer = {"share_id": sid, "url": f"/s/{sid}/", "kind": body["kind"]}
            if body.get("expires_in_s"):
                answer["expires_at"] = "2999-01-01T00:00:00Z"
            fake.shares.append(body)
            return httpx.Response(200, json=answer)
        return inner(request)

    fake.handle = handle
    app = make_app(tmp_path, server_client_factory=fake.client, poll_interval_s=0.01)
    with TestClient(app, headers=AUTH) as c:
        pid = c.post(f"{API}/projects", json={"name": "O"}).json()["id"]
        run = c.post(f"{API}/projects/{pid}/runs", json={"manifest": HEADER}).json()["run_id"]
        upload(c, pid, run, 1)
        wait_for(c, pid, start(c, pid))
        body = {"kind": "protected", "password": "long enough pw", "expires_in_s": 86400}
        assert c.post(f"{API}/projects/{pid}/shares", json=body).status_code == 200
        assert fake.shares[-1] == {"bundle": fake.shares[-1]["bundle"], **body}
        c.post(f"{API}/projects/{pid}/shares", json={})
        assert set(fake.shares[-1]) == {"bundle", "kind"}  # nothing asked, nothing sent
        listed = c.get(f"{API}/projects/{pid}/shares").json()
        assert [(x["kind"], x["expires_at"], x["expired"]) for x in listed] == [
            ("anonymous", None, False),
            ("protected", "2999-01-01T00:00:00Z", False),
        ]
        assert "long enough pw" not in json.dumps(listed)
        with app.state.store.get(pid).db() as conn:
            dump = " ".join(str(v) for row in conn.execute("select * from shares") for v in row)
        assert "long enough pw" not in dump  # the catalog keeps no password


@pytest.mark.parametrize(
    "body",
    [
        {"kind": "protected"},
        {"kind": "protected", "password": "short"},
        {"kind": "anonymous", "password": "long enough pw"},
        {"kind": "invite"},
        {"expires_in_s": 0},
        {"expires_in_s": 366 * 86400},
    ],
)
def test_share_options_that_do_not_fit_are_refused_before_anything_is_sent(tmp_path, body):
    fake = FakeServer()
    app = make_app(tmp_path, server_client_factory=fake.client, poll_interval_s=0.01)
    with TestClient(app, headers=AUTH) as c:
        pid = c.post(f"{API}/projects", json={"name": "O"}).json()["id"]
        assert c.post(f"{API}/projects/{pid}/shares", json=body).status_code == 422
    assert fake.puts == []


def test_a_server_that_ignores_the_lifetime_has_the_share_taken_down(tmp_path):
    fake = FakeServer()  # answers a share without expires_at, as a server from before expiry did
    removed = []
    inner = fake.handle

    def handle(request):
        if request.method == "DELETE":
            removed.append(request.url.path)
            return httpx.Response(204)
        return inner(request)

    fake.handle = handle
    app = make_app(tmp_path, server_client_factory=fake.client, poll_interval_s=0.01)
    with TestClient(app, headers=AUTH) as c:
        pid = c.post(f"{API}/projects", json={"name": "O"}).json()["id"]
        run = c.post(f"{API}/projects/{pid}/runs", json={"manifest": HEADER}).json()["run_id"]
        upload(c, pid, run, 1)
        wait_for(c, pid, start(c, pid))
        r = c.post(f"{API}/projects/{pid}/shares", json={"expires_in_s": 3600})
        assert r.status_code == 502 and "expiry" in r.json()["detail"]
        assert removed == [f"/server/v1/shares/{'s' * 22}"]
        assert c.get(f"{API}/projects/{pid}/shares").json() == []


def test_the_listing_carries_the_view_counts_the_server_reports(tmp_path):
    fake = FakeServer()
    inner = fake.handle

    def handle(request):
        if request.url.path == "/server/v1/shares" and request.method == "GET":
            return httpx.Response(200, json=[{"share_id": "s" * 22, "views": 7}])
        return inner(request)

    fake.handle = handle
    app = make_app(tmp_path, server_client_factory=fake.client, poll_interval_s=0.01)
    with TestClient(app, headers=AUTH) as c:
        pid = c.post(f"{API}/projects", json={"name": "V"}).json()["id"]
        run = c.post(f"{API}/projects/{pid}/runs", json={"manifest": HEADER}).json()["run_id"]
        upload(c, pid, run, 1)
        published(c, pid)
        assert c.get(f"{API}/projects/{pid}/shares").json()[0]["views"] == 7
        fake.handle = inner  # a server with no listing: the count is unknown, not zero
        assert c.get(f"{API}/projects/{pid}/shares").json()[0]["views"] is None


@pytest.mark.parametrize("path", ["jobs", "shares"])
def test_new_routes_need_a_token(client, project, path):
    assert TestClient(client.app).get(f"/api/v1/projects/{project}/{path}").status_code == 401


def test_the_project_picture_is_kept_and_served(client, project):
    """The Studio takes a project's picture from its 3D view (owner, 2026-12-24)."""
    url = f"/api/v1/projects/{project}/thumbnail"
    assert client.get(url).status_code == 404
    assert client.put(url, content=b"not a jpeg").status_code == 422
    jpeg = b"\xff\xd8\xff\xe0" + b"x" * 100
    assert client.put(url, content=jpeg).json()["thumbnail"]
    assert client.get(url).content == jpeg
    row = next(p for p in client.get("/api/v1/projects").json() if p["id"] == project)
    assert row["thumbnail"]


def test_marker_sheets_are_pdfs_with_fresh_ids(client):
    first = client.get("/api/v1/markers/sheet.pdf")
    second = client.get("/api/v1/markers/sheet.pdf")
    assert first.content.startswith(b"%PDF") and first.headers["content-type"] == "application/pdf"
    assert "recce-markers-0.pdf" in first.headers["content-disposition"]
    assert "recce-markers-2.pdf" in second.headers["content-disposition"]
    assert client.get("/api/v1/markers/sheet.pdf?first=3").status_code == 422


def _linked(tmp_path, health: dict, nodes_status: int = 200):
    fake = FakeServer()
    inner = fake.handle

    def handle(request):
        if request.url.path == "/server/v1/health":
            return httpx.Response(200, json=health)
        if request.url.path == "/server/v1/nodes":
            return httpx.Response(nodes_status, json={"nodes": [], "queue": []})
        return inner(request)

    fake.handle = handle
    app = make_app(tmp_path, server_client_factory=fake.client)
    with TestClient(app, headers=AUTH) as c:
        return c.post(f"{API}/server", json={"server": SERVER, "token": SERVER_TOKEN}).json()


def test_a_server_of_this_studios_protocol_links_without_a_warning(tmp_path):
    import recon

    link = _linked(tmp_path, {"ok": True, "name": "s", "protocol": recon.SERVER_PROTOCOL})
    assert link["reachable"] is True and "warning" not in link


@pytest.mark.parametrize(("protocol", "word"), [(None, "older"), (1, "older"), (99, "newer")])
def test_a_server_of_another_protocol_is_said_so(tmp_path, protocol, word):
    health = {"ok": True, "name": "s"} | ({} if protocol is None else {"protocol": protocol})
    assert word in _linked(tmp_path, health)["warning"]


def test_a_render_nodes_token_is_said_so(tmp_path):
    import recon

    link = _linked(tmp_path, {"ok": True, "protocol": recon.SERVER_PROTOCOL}, nodes_status=403)
    assert "render node" in link["warning"] and "--studio" in link["warning"]
