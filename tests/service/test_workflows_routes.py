"""The Studio's workflow routes, and what projects, imports and full passes take from them."""

import json
import sqlite3

import pytest
from fastapi.testclient import TestClient
from svc_helpers import AUTH, HEADER, make_app, png_bytes, upload
from test_fullpass import API, SERVER, FakeServer, link, start, wait_for
from test_import import settle

IPHONE = {"id": "iphone", "version": 1, "name": "iPhone with LiDAR", "latest_version": 1}


def mine(client, name="Mine", source=None):
    body = {"name": name} | ({"from": source} if source else {})
    resp = client.post(f"{API}/workflows", json=body)
    assert resp.status_code == 200, resp.text
    return resp.json()


def save(client, wid, steps, **extra):
    resp = client.put(f"{API}/workflows/{wid}", json={"steps": steps, **extra})
    assert resp.status_code == 200, resp.text
    return resp.json()


def new_project(client, name="Room", workflow=None):
    body = {"name": name} | ({"workflow": workflow} if workflow else {})
    resp = client.post(f"{API}/projects", json=body)
    assert resp.status_code == 200, resp.text
    return resp.json()["id"]


def project_workflow(client, pid):
    return client.get(f"{API}/projects/{pid}").json()["workflow"]


def meta_file(app, pid):
    return app.state.store.get(pid).recce_dir / "project.json"


def choose(client, pid, wid="iphone"):
    assert client.patch(f"{API}/projects/{pid}", json={"workflow": {"id": wid}}).is_success


def test_the_list_carries_the_catalogue_and_who_uses_what(client, project):
    choose(client, project)
    body = client.get(f"{API}/workflows").json()
    assert set(body) == {"catalogue", "workflows"}
    assert set(body["catalogue"]) == {"phases", "steps"}
    assert body["workflows"][0]["id"] == "iphone"
    row = body["workflows"][0]
    assert set(row) == {
        "id", "name", "system", "version", "description", "used_by", "used_elsewhere",
    }  # fmt: skip
    assert row["used_elsewhere"] == 0
    assert row["used_by"] == {"1": [{"id": project, "name": "Test place"}]}
    assert body["workflows"][1]["used_by"] == {}


def test_one_workflow_is_resolved(client):
    body = client.get(f"{API}/workflows/iphone").json()
    assert set(body) == {
        "id", "name", "system", "version", "versions", "description", "based_on", "steps", "server",
    }  # fmt: skip
    assert body["versions"] == [1] and body["based_on"] is None
    catalogue = client.get(f"{API}/workflows").json()["catalogue"]
    assert list(body["steps"]) == [s["id"] for s in catalogue["steps"]]
    assert body["steps"]["fused"] == {"on": True, "settings": {"min_confidence": 1}, "nodes": None}
    assert client.get(f"{API}/workflows/nope").status_code == 404
    assert client.get(f"{API}/workflows/iphone?version=2").status_code == 404


def test_create_duplicate_and_save(client):
    plain = mine(client, "Plain")
    assert plain["version"] == 1 and plain["system"] is False
    copy = mine(client, "Deep", {"id": "uw-dslr"})
    assert copy["based_on"] == {"id": "uw-dslr", "version": 1}
    two = save(client, copy["id"], {"dense": {"on": True, "nodes": ["x3"]}}, name="Deeper")
    assert two["version"] == 2 and two["versions"] == [1, 2] and two["name"] == "Deeper"
    assert two["steps"]["dense"]["nodes"] == ["x3"]
    # The editor sends every step back as it got it.
    assert save(client, copy["id"], two["steps"])["version"] == 2
    old = client.get(f"{API}/workflows/{copy['id']}?version=1").json()
    assert old["name"] == "Deep" and old["versions"] == [1, 2]


def test_refusals(client):
    made = mine(client)
    url = f"{API}/workflows/{made['id']}"
    assert client.put(url, json={"steps": {"warp": {}}}).status_code == 422
    assert client.put(url, json={"steps": {"sfm": {"on": False}}}).status_code == 422
    assert client.put(f"{API}/workflows/iphone", json={"steps": {}}).status_code == 403
    assert client.delete(f"{API}/workflows/iphone").status_code == 403
    assert client.put(f"{API}/workflows/nope", json={"steps": {}}).status_code == 404
    assert client.delete(f"{API}/workflows/nope").status_code == 404
    assert client.post(f"{API}/workflows", json={"name": " "}).status_code == 422
    bad = {"name": "x", "from": {"id": "nope"}}
    assert client.post(f"{API}/workflows", json=bad).status_code == 422


def test_delete_is_refused_while_a_project_uses_it(client):
    made = mine(client)
    pid = new_project(client, "Harbour", {"id": made["id"]})
    refused = client.delete(f"{API}/workflows/{made['id']}")
    assert refused.status_code == 409 and "Harbour" in refused.json()["detail"]
    client.patch(f"{API}/projects/{pid}", json={"workflow": {"id": "camera"}})
    gone = client.delete(f"{API}/workflows/{made['id']}")
    assert gone.status_code == 200 and gone.json() == {"deleted": made["id"]}
    assert client.get(f"{API}/workflows/{made['id']}").status_code == 404


def test_export_and_import_over_http(client):
    made = mine(client, "Wreck")
    got = client.get(f"{API}/workflows/{made['id']}/export")
    assert got.status_code == 200 and "attachment" in got.headers["content-disposition"]
    assert got.json()["id"] == made["id"]
    back = client.post(f"{API}/workflows/import", files={"file": ("w.json", got.content)})
    assert back.status_code == 200
    assert back.json()["id"] != made["id"] and back.json()["name"] == "Wreck"
    for bad in (b"not json", b"\xff\xfe", b"[]"):
        r = client.post(f"{API}/workflows/import", files={"file": ("w.json", bad)})
        assert r.status_code == 422, bad


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("get", "/workflows"),
        ("get", "/workflows/iphone"),
        ("post", "/workflows"),
        ("put", "/workflows/iphone"),
        ("delete", "/workflows/iphone"),
        ("get", "/workflows/iphone/export"),
        ("post", "/workflows/import"),
    ],
)
def test_the_routes_need_a_token(app, method, path):
    with TestClient(app) as anonymous:
        assert getattr(anonymous, method)(API + path).status_code == 401


def test_a_project_has_a_workflow(client, app):
    pid = new_project(client, workflow={"id": "iphone"})
    assert project_workflow(client, pid) == IPHONE
    assert client.get(f"{API}/projects").json()[0]["workflow"] == IPHONE
    assert json.loads(meta_file(app, pid).read_text())["workflow"] == {"id": "iphone", "version": 1}

    made = mine(client, "Mine")
    save(client, made["id"], {"dense": {"on": True}})
    other = new_project(client, "Other", {"id": made["id"]})
    assert project_workflow(client, other) == {
        "id": made["id"], "version": 2, "name": "Mine", "latest_version": 2,
    }  # fmt: skip
    r = client.post(f"{API}/projects", json={"name": "x", "workflow": {"id": "nope"}})
    assert r.status_code == 422
    assert len(client.get(f"{API}/projects").json()) == 2, "a refused project is not made"


def test_an_older_project_reads_as_iphone_without_being_rewritten(client, app):
    pid = new_project(client)
    path = meta_file(app, pid)
    meta = json.loads(path.read_text())
    del meta["workflow"]
    path.write_text(json.dumps(meta))
    before = path.read_bytes()
    assert project_workflow(client, pid) == IPHONE
    client.get(f"{API}/projects")
    assert path.read_bytes() == before


def test_a_project_stays_on_its_version_until_moved(client):
    made = mine(client, "Mine")
    pid = new_project(client, workflow={"id": made["id"]})
    save(client, made["id"], {"dense": {"on": True}})
    assert project_workflow(client, pid) == {
        "id": made["id"], "version": 1, "name": "Mine", "latest_version": 2,
    }  # fmt: skip
    url = f"{API}/projects/{pid}"
    moved = client.patch(url, json={"workflow": {"id": made["id"]}})
    assert moved.status_code == 200 and moved.json()["workflow"]["version"] == 2
    back = client.patch(url, json={"workflow": {"id": made["id"], "version": 1}})
    assert back.json()["workflow"]["version"] == 1
    for bad in ({"id": "nope"}, {"id": made["id"], "version": 9}):
        r = client.patch(url, json={"workflow": bad, "name": "changed"})
        assert r.status_code == 422
    assert client.get(url).json()["name"] == "Room", "a refused edit changes nothing"
    assert client.patch(url, json={"tags": ["a"]}).json()["workflow"]["version"] == 1


def test_a_workflow_that_is_gone_has_no_name(client, app):
    pid = new_project(client)
    path = meta_file(app, pid)
    meta = json.loads(path.read_text())
    meta["workflow"] = {"id": "gone-abcdef", "version": 3}
    path.write_text(json.dumps(meta))
    assert project_workflow(client, pid) == {
        "id": "gone-abcdef", "version": 3, "name": None, "latest_version": None,
    }  # fmt: skip


def test_an_import_may_choose_another_workflow(client, project, app, tmp_path):
    choose(client, project)
    folder = tmp_path / "shots"
    folder.mkdir()
    (folder / "a.png").write_bytes(png_bytes())
    url = f"{API}/projects/{project}/import"
    bad = client.post(url, json={"folder": str(folder), "workflow": {"id": "nope"}})
    assert bad.status_code == 422
    assert client.get(f"{API}/projects/{project}").json()["runs"] == []
    got = client.post(url, json={"folder": str(folder), "workflow": {"id": "dslr"}})
    run_id = got.json()["run_id"]
    settle(client, project, run_id)
    header = app.state.store.get(project).run(run_id)["header"]
    assert header["workflow"] == {"id": "dslr", "version": 1}
    assert project_workflow(client, project) == IPHONE


@pytest.fixture
def fake():
    return FakeServer()


@pytest.fixture
def fapp(tmp_path, fake):
    return make_app(tmp_path, server_client_factory=fake.client, poll_interval_s=0.01)


@pytest.fixture
def fclient(fapp):
    with TestClient(fapp, headers=AUTH) as c:
        yield c


def filled(client, workflow=None, depth=True):
    pid = new_project(client, workflow=workflow)
    run = client.post(f"{API}/projects/{pid}/runs", json={"manifest": HEADER}).json()["run_id"]
    for i in (1, 2, 3):
        assert upload(client, pid, run, i, depth=depth).status_code == 202
    return pid


def recorded(app, pid, job_id):
    with sqlite3.connect(app.state.store.get(pid).catalog_path) as conn:
        row = conn.execute("select workflow from jobs where id = ?", (job_id,)).fetchone()
    return row[0] and json.loads(row[0])


def test_full_pass_takes_products_and_nodes_from_the_projects_version(fclient, fapp, fake):
    made = mine(fclient)
    two = {
        "fused": {"on": True, "settings": {"min_confidence": 2}},
        "dense": {"on": True, "nodes": ["x3"]},
        "splat": {"on": True},
        "sfm": {"nodes": ["x3", "mbp"]},
    }
    save(fclient, made["id"], two)
    pid = filled(fclient, {"id": made["id"]})
    save(fclient, made["id"], {})  # a newer version the project has not moved to
    job_id = start(fclient, pid)
    wait_for(fclient, pid, job_id)
    assert fake.jobs[0]["params"] == {
        "min_confidence": 2,
        # Each node step that is on sends its own settings.
        "resolution_level": 1,
        "splat_resolution": 1920,
        "splat_steps": 15000,
        "products": ["mesh_textured", "mesh_dense", "splat"],
        "targets": {"sfm/colmap": ["x3", "mbp"], "mesh/openmvs": ["x3"]},
        "workflow": {"id": made["id"], "version": 2},
    }
    assert recorded(fapp, pid, job_id) == {"id": made["id"], "version": 2}


def test_a_thorough_feature_search_is_sent_with_the_pass(fclient, fake):
    made = mine(fclient)
    save(fclient, made["id"], {"dense": {"on": True}, "sfm": {"settings": {"sift": "thorough"}}})
    pid = filled(fclient, {"id": made["id"]})
    wait_for(fclient, pid, start(fclient, pid))
    assert fake.jobs[0]["params"]["sift"] == "thorough"


def test_without_depth_the_dense_mesh_still_replaces_the_textured_one(fclient, fake):
    pid = filled(fclient, depth=False)
    wait_for(fclient, pid, start(fclient, pid))
    assert fake.jobs[0]["params"]["products"] == ["mesh_dense"]


def with_products(client, pid, products):
    link(client)
    body = {"products": products}
    return client.post(f"{API}/projects/{pid}/full-pass", json=body)


def test_explicit_products_still_take_nodes_and_the_record_from_the_workflow(fclient, fapp, fake):
    made = mine(fclient)
    steps = {"fused": {"settings": {"min_confidence": 0}}, "sfm": {"nodes": ["x3"]}}
    save(fclient, made["id"], steps)
    pid = filled(fclient, {"id": made["id"]})
    job_id = with_products(fclient, pid, ["splat"]).json()["job_id"]
    wait_for(fclient, pid, job_id)
    assert fake.jobs[0]["params"] == {
        "min_confidence": 0,
        "products": ["splat"],
        "targets": {"sfm/colmap": ["x3"]},
        "workflow": {"id": made["id"], "version": 2},
    }
    assert recorded(fapp, pid, job_id) == {"id": made["id"], "version": 2}


@pytest.mark.parametrize("products", [None, ["mesh_textured"]])
def test_full_pass_refuses_a_workflow_that_is_gone(fclient, fapp, products):
    pid = filled(fclient)
    path = meta_file(fapp, pid)
    meta = json.loads(path.read_text())
    meta["workflow"] = {"id": "gone-abcdef", "version": 1}
    path.write_text(json.dumps(meta))
    link(fclient)
    body = {"products": products} if products else {}
    r = fclient.post(f"{API}/projects/{pid}/full-pass", json=body)
    assert r.status_code == 409 and "gone-abcdef" in r.json()["detail"]
    assert fclient.get(f"{API}/projects/{pid}/jobs").json() == []


def test_an_older_catalog_gains_the_jobs_workflow_column(tmp_path):
    from recon.project import Project, ProjectStore
    from recon.project import store as store_mod

    project = ProjectStore(tmp_path / "p").create("Old")
    with sqlite3.connect(project.catalog_path) as conn:
        conn.execute("alter table jobs drop column workflow")
    store_mod._migrated.clear()
    job_id = Project(project.path).create_job("full_pass", SERVER, {"id": "iphone", "version": 1})
    assert Project(project.path).job(job_id)["state"] == "queued"
