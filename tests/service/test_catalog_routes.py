"""Several catalogs, one open (ADR-0004): the routes, the switch and what each refuses."""

import json
import os
import shutil
import threading
import time

import pytest
from fastapi.testclient import TestClient
from svc_helpers import AUTH, HEADER, TOKEN, LiveServer, collect_events, make_app, png_bytes, upload

from recon.project import ProjectStore
from recon.service import app as app_mod
from recon.service import catalogs_api, create_app

API = "/api/v1"


def listing(client) -> dict:
    return client.get(f"{API}/catalogs").json()


def add(client, name, **body) -> dict:
    resp = client.post(f"{API}/catalogs", json={"name": name, **body})
    assert resp.status_code == 200, resp.text
    return resp.json()["catalogs"][-1]  # the answer is the list; the new one is last


def switch(client, catalog_id):
    return client.post(f"{API}/catalogs/{catalog_id}/open")


def names(client) -> list[str]:
    return [p["name"] for p in client.get(f"{API}/projects").json()]


def project_in(client, name) -> str:
    return client.post(f"{API}/projects", json={"name": name}).json()["id"]


def start_run(client, project) -> str:
    body = {"kind": "capture_set", "device": "test", "manifest": HEADER}
    return client.post(f"{API}/projects/{project}/runs", json=body).json()["run_id"]


def wait_for(check, timeout=10.0):
    deadline = time.monotonic() + timeout
    while not check():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.02)


@pytest.fixture
def default(client) -> str:
    return listing(client)["open"]


def test_the_list_holds_the_default_catalog(client, project, run, tmp_path):
    upload(client, project, run, 1)
    body = listing(client)
    (row,) = body["catalogs"]
    assert body["open"] == row["id"] and row["open"] is True and row["exists"] is True
    assert row["name"] == "Default" and row["path"] == str(tmp_path / "projects")
    assert row["projects"] == 1 and row["bytes"] > 0
    assert row["disk"]["total_bytes"] >= row["disk"]["free_bytes"] > 0


def test_every_catalog_route_needs_the_token(app):
    bare = TestClient(app)
    for method, path in (
        ("GET", "catalogs"),
        ("POST", "catalogs"),
        ("POST", "catalogs/x/open"),
        ("PATCH", "catalogs/x"),
        ("DELETE", "catalogs/x"),
        ("GET", "storage"),
        ("GET", "events"),
    ):
        assert bare.request(method, f"{API}/{path}").status_code == 401, path


def test_a_new_catalog_sits_beside_the_default_one(client, default, tmp_path):
    made = add(client, "Trips 2026 / Alps")
    assert made["path"] == str(tmp_path / "trips-2026-alps") and made["open"] is False
    assert made["name"] == "Trips 2026 / Alps" and made["projects"] == 0
    assert (tmp_path / "trips-2026-alps").is_dir()
    assert [c["id"] for c in listing(client)["catalogs"]] == [default, made["id"]]


def test_a_catalog_is_made_where_the_person_says(client, tmp_path):
    made = add(client, "Scratch", path=str(tmp_path / "disk" / "scratch"))
    assert made["path"] == str(tmp_path / "disk" / "scratch") and made["exists"] is True


def test_an_existing_catalog_folder_is_taken_in(client, tmp_path):
    ProjectStore(tmp_path / "old").create("Found")
    for extra in (".trash", ".exports", ".uploads"):
        (tmp_path / "old" / extra).mkdir()
    (tmp_path / "old" / ".DS_Store").write_bytes(b"x")
    made = add(client, "Old", path=str(tmp_path / "old"))
    assert made["projects"] == 1


@pytest.mark.parametrize(
    ("where", "reason"),
    [
        ("projects", "already"),
        ("projects/inside", "inside"),
        (".", "holds"),
        ("stuff", "not a catalog"),
        ("file.txt", "not a folder"),
        ("home/inside", "home"),
    ],
)
def test_a_folder_that_is_not_free_for_a_catalog_is_refused(client, tmp_path, where, reason):
    (tmp_path / "stuff").mkdir()
    (tmp_path / "stuff" / "letter.txt").write_text("mine")
    (tmp_path / "file.txt").write_text("a file")
    resp = client.post(f"{API}/catalogs", json={"name": "New", "path": str(tmp_path / where)})
    assert resp.status_code == 409, resp.text
    assert reason in resp.json()["detail"]
    assert len(listing(client)["catalogs"]) == 1


def test_a_name_and_an_absolute_path_are_needed(client):
    assert client.post(f"{API}/catalogs", json={"name": "  "}).status_code == 422
    assert client.post(f"{API}/catalogs", json={"name": "x" * 201}).status_code == 422
    bad = {"name": "Rel", "path": "relative/folder"}
    assert client.post(f"{API}/catalogs", json=bad).status_code == 422


def test_rename(client, default):
    resp = client.patch(f"{API}/catalogs/{default}", json={"name": " Work "})
    assert resp.status_code == 200 and resp.json()["catalogs"][0]["name"] == "Work"
    assert listing(client)["catalogs"][0]["name"] == "Work"
    assert client.patch(f"{API}/catalogs/{default}", json={"name": ""}).status_code == 422
    assert client.patch(f"{API}/catalogs/cat-none", json={"name": "a"}).status_code == 404


def test_switching_changes_what_every_project_route_answers(client, default):
    first = project_in(client, "In the first")
    other = add(client, "Other")
    opened = switch(client, other["id"])
    assert opened.status_code == 200 and opened.json()["open"] == other["id"]
    assert names(client) == []
    assert client.get(f"{API}/projects/{first}").status_code == 404
    assert client.get(f"{API}/projects/{first}/preview").status_code == 404
    assert client.get(f"{API}/projects/{first}/develop").status_code == 404
    second = project_in(client, "In the other")
    assert names(client) == ["In the other"]
    assert switch(client, default).status_code == 200
    assert names(client) == ["In the first"]
    assert client.get(f"{API}/projects/{second}").status_code == 404
    assert client.get(f"{API}/projects/{first}").status_code == 200


def test_two_copies_of_a_project_do_not_share_a_preview(client, app, project, run, tmp_path):
    upload(client, project, run, 1)
    client.post(f"{API}/projects/{project}/runs/{run}/end", json={})
    app.state.drain(project)
    shutil.copytree(tmp_path / "projects", tmp_path / "copy")
    made = add(client, "Copy", path=str(tmp_path / "copy"))
    switch(client, made["id"])
    assert app.state.runtime(app.state.store.get(project)).project.path.parent == tmp_path / "copy"


def test_the_last_open_catalog_comes_back_after_a_restart(client, tmp_path):
    other = add(client, "Other")
    switch(client, other["id"])
    again = create_app(launch_token=TOKEN, home=tmp_path / "home")
    assert TestClient(again, headers=AUTH).get(f"{API}/catalogs").json()["open"] == other["id"]


def test_switching_closes_the_open_projects(client, app, project, default):
    client.get(f"{API}/projects/{project}/preview")
    rt = app.state.runtime(app.state.store.get(project))
    switch(client, add(client, "Other")["id"])
    wait_for(lambda: rt._closed)
    assert rt not in app.state.runtimes.values()


def test_opening_the_open_one_and_an_unknown_one(client, default):
    assert switch(client, default).status_code == 200
    assert switch(client, "cat-none").status_code == 404


def test_a_missing_catalog_is_marked_and_cannot_be_opened(client, default):
    other = add(client, "Unplugged")
    shutil.rmtree(other["path"])
    row = listing(client)["catalogs"][1]
    assert row["exists"] is False
    assert row["projects"] is None and row["bytes"] is None and row["disk"] is None
    refused = switch(client, other["id"])
    assert refused.status_code == 409 and "not there" in refused.json()["detail"]
    assert listing(client)["open"] == default


def test_a_running_full_pass_blocks_a_switch(client, app, project, default):
    other = add(client, "Other")
    app.state.store.get(project).create_job("full_pass", "http://srv:8711")
    refused = switch(client, other["id"])
    assert refused.status_code == 409 and "full pass" in refused.json()["detail"]
    assert listing(client)["open"] == default


def test_a_running_import_blocks_a_switch(client, app, project, default, tmp_path, monkeypatch):
    other = add(client, "Other")
    (tmp_path / "card").mkdir()
    (tmp_path / "card" / "a.png").write_bytes(png_bytes())
    release = threading.Event()
    read = app_mod.read_photograph
    monkeypatch.setattr(app_mod, "read_photograph", lambda p: release.wait(20) and read(p))
    body = {"folder": str(tmp_path / "card")}
    assert client.post(f"{API}/projects/{project}/import", json=body).status_code == 200
    refused = switch(client, other["id"])
    assert refused.status_code == 409 and "import" in refused.json()["detail"]
    assert listing(client)["open"] == default
    release.set()
    wait_for(lambda: switch(client, other["id"]).status_code == 200)


def test_a_capture_in_progress_finishes_into_the_catalog_it_started_in(
    client, app, project, run, default
):
    assert upload(client, project, run, 1).status_code == 202
    switch(client, add(client, "Other")["id"])
    assert upload(client, project, run, 2).status_code == 202
    end = client.post(f"{API}/projects/{project}/runs/{run}/end", json={})
    assert end.status_code == 200
    assert client.get(f"{API}/projects/{project}").status_code == 404
    assert names(client) == []
    body = {"kind": "capture_set"}
    assert client.post(f"{API}/projects/{project}/runs", json=body).status_code == 404
    switch(client, default)
    (only,) = client.get(f"{API}/projects/{project}").json()["runs"]
    assert only["photos"] == 2 and only["ended_at"]


def test_an_upload_in_progress_finishes_into_the_catalog_it_started_in(client, project, default):
    base = f"{API}/projects/{project}/uploads"
    upload_id = client.post(base, json={}).json()["run_id"]
    switch(client, add(client, "Other")["id"])
    from svc_helpers import png_bytes

    files = {"file": ("a.png", png_bytes(), "image/png")}
    assert client.post(f"{base}/{upload_id}/files", files=files).status_code == 200
    assert client.post(f"{base}/{upload_id}/finish").status_code == 200
    assert client.post(base, json={}).status_code == 404
    switch(client, default)

    def stored() -> bool:
        runs = client.get(f"{API}/projects/{project}").json()["runs"]
        return bool(runs) and bool(runs[0]["ended_at"]) and runs[0]["photos"] == 1

    wait_for(stored)


def test_unfinished_jobs_of_the_opened_catalog_are_taken_up(client, tmp_path):
    left = ProjectStore(tmp_path / "left").create("Left")
    job = left.create_job("full_pass", "http://srv:8711")
    made = add(client, "Left", path=str(tmp_path / "left"))
    assert left.job(job)["state"] == "queued"
    switch(client, made["id"])
    assert left.job(job)["state"] == "failed"
    assert "restarted" in left.job(job)["error"]


def test_remove_takes_it_off_the_list_and_keeps_the_files(client, default):
    other = add(client, "Other")
    resp = client.delete(f"{API}/catalogs/{other['id']}")
    assert resp.status_code == 200
    assert [c["id"] for c in resp.json()["catalogs"]] == [default]
    from pathlib import Path

    assert Path(other["path"]).is_dir()
    assert client.delete(f"{API}/catalogs/{other['id']}").status_code == 404


def test_files_are_deleted_only_when_confirmed_by_name(client, tmp_path):
    ProjectStore(tmp_path / "doomed").create("Gone")
    made = add(client, "Doomed", path=str(tmp_path / "doomed"))
    url = f"{API}/catalogs/{made['id']}"
    assert client.delete(f"{url}?delete_files=true").status_code == 409
    assert client.delete(f"{url}?delete_files=true&confirm=doomed").status_code == 409
    assert (tmp_path / "doomed" / "Gone").is_dir()
    assert client.delete(f"{url}?delete_files=true&confirm=Doomed").status_code == 200
    assert not (tmp_path / "doomed").exists()


def test_deleting_never_takes_what_is_not_the_catalogs(client, tmp_path):
    ProjectStore(tmp_path / "mixed").create("Gone")
    made = add(client, "Mixed", path=str(tmp_path / "mixed"))
    (tmp_path / "mixed" / "imports").mkdir()
    (tmp_path / "mixed" / "imports" / "card.jpg").write_bytes(b"x")
    url = f"{API}/catalogs/{made['id']}?delete_files=true&confirm=Mixed"
    assert client.delete(url).status_code == 200
    assert not (tmp_path / "mixed" / "Gone").exists()
    assert (tmp_path / "mixed" / "imports" / "card.jpg").is_file()


def test_the_open_catalog_cannot_be_removed(client, default, tmp_path):
    for query in ("", "?delete_files=true&confirm=Default"):
        refused = client.delete(f"{API}/catalogs/{default}{query}")
        assert refused.status_code == 409 and "open" in refused.json()["detail"]
    assert (tmp_path / "projects").is_dir()


def test_a_catalog_with_an_import_still_running_is_not_deleted(client, app, project, default):
    rt = app.state.runtime(app.state.store.get(project))
    rt.import_lock.acquire()
    other = add(client, "Other")
    app.state.runtimes.clear()
    switch(client, other["id"])
    app.state.runtimes[str(rt.project.path)] = rt
    url = f"{API}/catalogs/{default}?delete_files=true&confirm=Default"
    refused = client.delete(url)
    assert refused.status_code == 409 and "import" in refused.json()["detail"]
    rt.import_lock.release()
    assert client.delete(url).status_code == 200


def test_storage_says_what_the_open_catalog_holds(client, app, project, run, tmp_path):
    upload(client, project, run, 1)
    app.state.drain(project)
    path = app.state.store.get(project).path
    rec = path / "recce" / "reconstructions" / "full-x" / "products"
    rec.mkdir(parents=True)
    (rec / "mesh.glb").write_bytes(b"m" * 1000)
    (path / "recce" / "thumbs").mkdir()
    (path / "recce" / "thumbs" / "t.jpg").write_bytes(b"t" * 100)
    images = sum(f.stat().st_size for f in (path / "runs" / run).glob("*/*"))
    body = client.get(f"{API}/storage").json()
    assert body["home"]["path"] == str(tmp_path / "home") and body["home"]["bytes"] > 0
    assert body["home"]["disk"]["free_bytes"] > 0
    catalog = body["catalog"]
    assert catalog["name"] == "Default" and catalog["path"] == str(tmp_path / "projects")
    parts = catalog["parts"]
    assert set(parts) == {"originals", "results", "caches", "catalog"}
    assert parts["originals"] == images and parts["results"] >= 1000 and parts["caches"] == 100
    assert parts["catalog"] > 0 and catalog["bytes"] == sum(parts.values())


def test_a_slow_count_answers_null_and_then_the_count(client, monkeypatch):
    release = threading.Event()
    measure = catalogs_api.measure

    def slow(path):
        release.wait(20)
        return measure(path)

    monkeypatch.setattr(catalogs_api, "measure", slow)
    monkeypatch.setattr(catalogs_api, "SIZE_WAIT_S", 0.05)
    assert listing(client)["catalogs"][0]["bytes"] is None
    storage = client.get(f"{API}/storage").json()["catalog"]
    assert storage["bytes"] is None and storage["parts"] is None
    release.set()
    wait_for(lambda: listing(client)["catalogs"][0]["bytes"] is not None)


def test_the_studio_stream_says_when_the_catalog_changes(app):
    with LiveServer(app) as live, TestClient(app, headers=AUTH) as client:
        other = add(client, "Other")
        events, ready, done = collect_events(f"{live.url}{API}/events", 1)
        assert ready.wait(10)
        switch(client, other["id"])
        assert done.wait(10)
    assert events == [("catalog_opened", {"id": other["id"], "name": "Other"})]


def test_pairing_names_the_open_catalog_and_health_does_not(client, default):
    catalog = {"id": default, "name": "Default"}
    assert "catalog" not in client.get(f"{API}/health", headers={"Authorization": ""}).json()
    started = client.post(f"{API}/pairing/start").json()
    assert started["catalog"] == catalog
    paired = client.post(f"{API}/pair", json={"code": started["code"]}).json()
    assert paired["catalog"] == catalog


def test_a_workflow_used_in_the_open_catalog_is_counted(client, default):
    pid = project_in(client, "Uses it")
    client.patch(f"{API}/projects/{pid}", json={"workflow": {"id": "iphone"}}).raise_for_status()

    def used() -> dict:
        rows = client.get(f"{API}/workflows").json()["workflows"]
        return next(w["used_by"] for w in rows if w["id"] == "iphone")

    assert used()
    switch(client, add(client, "Empty")["id"])
    assert used() == {}


def test_make_app_keeps_its_home_under_the_tests_folder(tmp_path):
    assert make_app(tmp_path).state.catalogs.home == tmp_path / "home"


def phone(client) -> TestClient:
    code = client.post(f"{API}/pairing/start").json()["code"]
    token = client.post(f"{API}/pair", json={"code": code}).json()["token"]
    return TestClient(client.app, headers={"Authorization": f"Bearer {token}"})


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("POST", "catalogs", {"name": "Mine"}),
        ("POST", "catalogs/{other}/open", None),
        ("PATCH", "catalogs/{other}", {"name": "Renamed"}),
        ("DELETE", "catalogs/{other}", None),
    ],
)
def test_only_the_studios_own_token_changes_catalogs(client, method, path, body):
    other = add(client, "Other")
    url = f"{API}/{path.format(other=other['id'])}"
    before = listing(client)
    refused = phone(client).request(method, url, json=body)
    assert refused.status_code == 403, refused.text
    assert refused.json()["detail"] == "only the Studio itself changes catalogs"
    after = listing(client)
    assert [(c["id"], c["name"]) for c in after["catalogs"]] == [
        (c["id"], c["name"]) for c in before["catalogs"]
    ]
    assert after["open"] == before["open"]
    assert client.request(method, url, json=body).status_code == 200


def test_a_paired_phone_reads_the_catalogs(client):
    mine = phone(client)
    assert mine.get(f"{API}/catalogs").status_code == 200
    assert mine.get(f"{API}/storage").status_code == 200


def test_a_paired_phones_events_stream_is_open(app):
    with LiveServer(app) as live, TestClient(app, headers=AUTH) as client:
        other = add(client, "Other")
        auth = phone(client).headers["Authorization"]
        events, ready, done = collect_events(
            f"{live.url}{API}/events", 1, headers={"Authorization": auth}
        )
        assert ready.wait(10)
        switch(client, other["id"])
        assert done.wait(10)
    assert events[0][0] == "catalog_opened"


def test_a_new_run_says_which_catalog_it_is_in(client, project, default):
    body = {"kind": "capture_set", "device": "test", "manifest": HEADER}
    answer = client.post(f"{API}/projects/{project}/runs", json=body).json()
    assert answer["catalog"] == {"id": default, "name": "Default"}


def test_a_catalog_that_left_the_disk_is_not_made_again(client, project, default, tmp_path):
    shutil.rmtree(tmp_path / "projects")
    assert names(client) == []
    for resp in (
        client.post(f"{API}/projects", json={"name": "p"}),
        client.post(
            f"{API}/projects/import-archive", files={"file": ("a.zip", b"x", "application/zip")}
        ),
        client.post(f"{API}/projects/{project}/uploads", json={}),
        client.post(f"{API}/projects/{project}/runs", json={"kind": "capture_set"}),
    ):
        assert resp.status_code == 503, resp.text
        assert "its folder is not there: connect the disk" in resp.json()["detail"]
    assert not (tmp_path / "projects").exists()


def test_a_missing_folder_is_not_made_by_starting_the_app(tmp_path):
    home, disk = tmp_path / "home", tmp_path / "disk" / "cat"
    create_app(projects_dir=disk, launch_token=TOKEN, home=home)
    shutil.rmtree(tmp_path / "disk")
    create_app(projects_dir=disk, launch_token=TOKEN, home=home)
    create_app(launch_token=TOKEN, home=home)
    assert not (tmp_path / "disk").exists()


def left_behind(client, default) -> str:
    """Another catalog is opened; answers the delete URL of the one left."""
    switch(client, add(client, "Other")["id"])
    return f"{API}/catalogs/{default}"


DELETES = ["", "?delete_files=true&confirm=Default"]


@pytest.mark.parametrize("query", DELETES)
def test_a_catalog_with_a_run_still_open_stays(client, project, run, default, tmp_path, query):
    upload(client, project, run, 1)
    url = left_behind(client, default)
    refused = client.delete(url + query)
    assert refused.status_code == 409 and "still open" in refused.json()["detail"]
    assert (tmp_path / "projects").is_dir() and len(listing(client)["catalogs"]) == 2
    assert client.post(f"{API}/projects/{project}/runs/{run}/end", json={}).status_code == 200
    removed = client.delete(url + query)
    # The reason is said: CI once had a 409 here and its log kept only the number (2026-12-28).
    assert removed.status_code == 200, removed.text


def test_a_run_left_open_before_a_restart_holds_its_catalog(
    client, project, run, default, tmp_path
):
    url = left_behind(client, default)
    again = TestClient(create_app(launch_token=TOKEN, home=tmp_path / "home"), headers=AUTH)
    refused = again.delete(url + DELETES[1])
    assert refused.status_code == 409 and "still open" in refused.json()["detail"]


def test_a_catalog_with_an_upload_not_finished_keeps_its_files(client, project, default, tmp_path):
    assert client.post(f"{API}/projects/{project}/uploads", json={}).status_code == 200
    url = left_behind(client, default)
    refused = client.delete(url + DELETES[1])
    assert refused.status_code == 409 and "upload" in refused.json()["detail"]
    assert (tmp_path / "projects").is_dir()


def test_a_catalog_holding_the_home_keeps_its_files(tmp_path):
    folder, first = tmp_path / "cat", tmp_path / "first"
    ProjectStore(folder).create("P")
    first.mkdir()
    # A list made before a folder holding the home was refused.
    home = folder / ".studio"
    home.mkdir()
    rows = [
        {"id": "cat-a", "name": "First", "path": str(first)},
        {"id": "cat-b", "name": "Cat", "path": str(folder)},
    ]
    (home / "catalogs.json").write_text(json.dumps({"open": "cat-a", "catalogs": rows}))
    client = TestClient(create_app(launch_token=TOKEN, home=home), headers=AUTH)
    refused = client.delete(f"{API}/catalogs/cat-b?delete_files=true&confirm=Cat")
    assert refused.status_code == 409 and "Studio's home" in refused.json()["detail"]
    assert (home / "catalogs.json").is_file() and (folder / "P").is_dir()


def test_deleting_a_linked_catalog_empties_it_and_leaves_the_link(client, tmp_path):
    ProjectStore(tmp_path / "real").create("Gone")
    (tmp_path / "link").symlink_to(tmp_path / "real")
    made = add(client, "Linked", path=str(tmp_path / "link"))
    resp = client.delete(f"{API}/catalogs/{made['id']}?delete_files=true&confirm=Linked")
    assert resp.status_code == 200, resp.text
    assert not (tmp_path / "real" / "Gone").exists() and (tmp_path / "link").is_symlink()
    assert len(resp.json()["catalogs"]) == 1


def slow_archive(monkeypatch) -> tuple[threading.Event, threading.Event]:
    began, release = threading.Event(), threading.Event()
    real = ProjectStore.import_archive

    def slow(self, archive):
        began.set()
        release.wait(20)
        return real(self, archive)

    monkeypatch.setattr(ProjectStore, "import_archive", slow)
    return began, release


def test_an_archive_import_blocks_a_switch_and_a_delete(client, default, monkeypatch, tmp_path):
    exported = ProjectStore(tmp_path / "src")
    zipped = exported.export(exported.create("Z").id, tmp_path / "z.zip")
    other = add(client, "Other")
    began, release = slow_archive(monkeypatch)
    answers = []
    sender = threading.Thread(
        target=lambda: answers.append(
            client.post(
                f"{API}/projects/import-archive",
                files={"file": ("z.zip", zipped.read_bytes(), "application/zip")},
            )
        )
    )
    sender.start()
    assert began.wait(10)
    refused = switch(client, other["id"])
    release.set()
    sender.join(20)
    assert refused.status_code == 409 and "import" in refused.json()["detail"]
    assert answers[0].status_code == 200
    assert switch(client, other["id"]).status_code == 200


def own_workflow(client) -> str:
    return client.post(f"{API}/workflows", json={"name": "Mine"}).json()["id"]


def used_in_default(client, wid) -> None:
    body = {"name": "Uses it", "workflow": {"id": wid, "version": 1}}
    assert client.post(f"{API}/projects", json=body).status_code == 200


def test_a_workflow_used_in_another_catalog_is_not_deleted(client, default, app):
    wid = own_workflow(client)
    used_in_default(client, wid)
    switch(client, add(client, "Other")["id"])
    rows = client.get(f"{API}/workflows").json()["workflows"]
    row = next(w for w in rows if w["id"] == wid)
    assert row["used_by"] == {} and row["used_elsewhere"] == 1
    for query in ("", "?force=true"):
        refused = client.delete(f"{API}/workflows/{wid}{query}")
        assert refused.status_code == 409, refused.text
        assert "Uses it" in refused.json()["detail"] and "Default" in refused.json()["detail"]


def test_a_workflow_is_not_deleted_past_a_catalog_that_cannot_be_checked(client):
    wid = own_workflow(client)
    other = add(client, "Unplugged")
    shutil.rmtree(other["path"])
    refused = client.delete(f"{API}/workflows/{wid}")
    assert refused.status_code == 409
    assert "cannot check Unplugged: its folder is not there" in refused.json()["detail"]
    assert client.delete(f"{API}/workflows/{wid}?force=true").status_code == 200


def test_an_upload_whose_disk_left_is_told_so(client, project, tmp_path):
    base = f"{API}/projects/{project}/uploads"
    upload_id = client.post(base, json={}).json()["run_id"]
    shutil.rmtree(tmp_path / "projects")
    files = {"file": ("a.png", b"x", "image/png")}
    for resp in (
        client.post(f"{base}/{upload_id}/files", files=files),
        client.post(f"{base}/{upload_id}/finish"),
    ):
        assert resp.status_code == 503, resp.text
        assert "connect the disk" in resp.json()["detail"]
    assert not (tmp_path / "projects").exists()


def test_a_catalog_that_cannot_be_read_does_not_fail_the_workflow_list(client):
    wid = own_workflow(client)
    other = add(client, "Locked")
    os.chmod(other["path"], 0)
    try:
        assert client.get(f"{API}/workflows").status_code == 200
        refused = client.delete(f"{API}/workflows/{wid}")
    finally:
        os.chmod(other["path"], 0o700)
    assert refused.status_code == 409 and "cannot check Locked" in refused.json()["detail"]
    assert "cannot be read" in refused.json()["detail"]
