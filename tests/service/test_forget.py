"""Stop using a folder whose disk is gone for good, and what happens if it returns."""

import hashlib
import shutil
import time

import pytest
from fastapi.testclient import TestClient
from svc_helpers import AUTH, HEADER, depth_png, make_app, upload
from test_intake import phone, waited
from test_storage import API, captured

from recon.project import Project, layout


@pytest.fixture
def studio(tmp_path):
    app = make_app(tmp_path, import_from=[tmp_path])
    with TestClient(app, headers=AUTH) as client:
        yield app, client


def catalog_of(client) -> dict:
    return client.get(f"{API}/catalogs").json()["catalogs"][0]


def placed(tmp_path, client, *kinds):
    """The kinds named kept on a disk of their own."""
    disk = tmp_path / "disk"
    disk.mkdir(exist_ok=True)
    cat = catalog_of(client)
    layout.configure(tmp_path / "projects", {kind: disk for kind in kinds})
    return cat, disk


def gone(disk):
    disk.rename(disk.with_name("unplugged"))


def back(disk):
    disk.with_name("unplugged").rename(disk)


def forget(client, cat, kind, **body):
    url = f"{API}/catalogs/{cat['id']}/locations/{kind}/forget"
    return client.post(url, json={"confirm": cat["name"], **body})


def digests(folder) -> set[str]:
    return {hashlib.sha256(p.read_bytes()).hexdigest() for p in folder.rglob("*") if p.is_file()}


def photos(client, pid) -> list[dict]:
    return client.get(f"{API}/projects/{pid}/photos").json()["photos"]


def offered(client) -> list[dict]:
    return client.get(f"{API}/storage").json()["catalog"]["forgotten"]


def test_forgetting_is_refused_unless_the_disk_is_missing(tmp_path, studio):
    _app, client = studio
    cat, disk = placed(tmp_path, client, "originals")
    captured(client)
    assert forget(client, cat, "originals").status_code == 409, "it is connected"
    assert forget(client, cat, "results").status_code == 409, "it is inside the projects"
    token = phone(client)
    url = f"{API}/catalogs/{cat['id']}/locations/originals/forget"
    assert client.post(url, json={"confirm": cat["name"]}, headers=token).status_code == 403
    [marker] = disk.rglob(layout.MARKER)
    marker.rename(marker.with_name("kept"))
    got = forget(client, cat, "originals")
    assert got.status_code == 409 and "there" in got.json()["detail"]
    marker.with_name("kept").rename(marker)
    gone(disk)
    url = f"{API}/catalogs/{cat['id']}/locations/originals/forget"
    assert client.post(url, json={"confirm": "no"}).status_code == 409
    said = forget(client, cat, "originals", check=True).json()
    assert said["photographs"] == 3 and said["projects"][0]["names"]
    assert layout.read_config(tmp_path / "projects").locations, "a check changes nothing"


def test_forgotten_photographs_are_said_missing_and_new_ones_come_in(tmp_path, studio):
    _app, client = studio
    cat, disk = placed(tmp_path, client, "originals")
    pid, run = captured(client)
    body = {"kind": "capture_set", "device": "test", "manifest": HEADER}
    again = client.post(f"{API}/projects/{pid}/runs", json=body).json()["run_id"]
    gone(disk)
    assert upload(client, pid, again, 1, color=(1, 2, 3)).status_code == 503

    got = forget(client, cat, "originals")
    assert got.status_code == 200, got.text
    assert got.json()["photographs"] == 3 and got.json()["files"] == 9  # image, depth, confidence
    for row in [r for r in photos(client, pid) if r["run_id"] == run]:
        assert row["missing_from"] == str(disk)
        assert row["attention"] == f"missing: was on {disk}"
    for _ in range(2):
        checked = client.post(f"{API}/projects/{pid}/verify").json()
        assert {e["was_on"] for e in checked["missing"]} == {str(disk)}
    assert photos(client, pid)[0]["attention"] == f"missing: was on {disk}"
    refused = client.post(f"{API}/projects/{pid}/full-pass", json={})
    assert refused.status_code == 409 and "3 photographs" in refused.json()["detail"]
    assert str(disk) in refused.json()["detail"]

    assert upload(client, pid, again, 1, color=(1, 2, 3)).status_code == 202
    assert client.post(f"{API}/projects/{pid}/runs/{again}/end").status_code == 200
    [new] = [r for r in photos(client, pid) if r["run_id"] == again]
    assert new.get("missing_from") is None


def test_the_same_photographs_added_again_from_a_card_repair_them(tmp_path, studio):
    _app, client = studio
    cat, disk = placed(tmp_path, client, "originals")
    pid, _run = captured(client)
    card = tmp_path / "card"
    card.mkdir()
    for path in disk.rglob("images/*"):
        shutil.copyfile(path, card / f"IMG_{path.name}")
    gone(disk)
    assert forget(client, cat, "originals").status_code == 200
    got = client.post(f"{API}/projects/{pid}/import", json={"folder": str(card)})
    assert got.status_code == 200, got.text
    assert got.json()["repaired"] == 3
    # A card holds no depth map: that stays said, and the photograph is no longer greyed.
    assert {r["attention"] for r in photos(client, pid)} == {"the depth map is missing"}
    assert [r.get("missing_from") for r in photos(client, pid)] == [None, None, None]


def test_forgotten_results_are_listed_as_lost(tmp_path, studio):
    app, client = studio
    cat, disk = placed(tmp_path, client, "results")
    pid, _run = captured(client)
    app.state.drain(pid)
    project = app.state.store.get(pid)
    rec, folder = project.new_reconstruction("full", "e2e-1")
    (folder / "datasheet.json").write_text("{}")
    project.set_reconstruction_status(rec, "done")
    assert client.get(f"{API}/projects/{pid}").json()["has_full_pass"]
    gone(disk)
    assert forget(client, cat, "results").status_code == 200
    said = client.get(f"{API}/projects/{pid}").json()
    assert not said["has_full_pass"]
    assert rec in {r["id"] for r in said["lost"]}
    assert {r["was_on"] for r in said["lost"]} == {str(disk)}
    assert app.state.store.get(pid).latest_reconstruction("preview") is None
    assert client.get(f"{API}/projects/{pid}/preview").status_code == 200
    _new, made = app.state.store.get(pid).new_reconstruction("full")
    assert made.is_relative_to(tmp_path / "projects")

    back(disk)
    [item] = offered(client)
    assert item["kind"] == "results" and item["files"] >= 1
    url = f"{API}/catalogs/{cat['id']}/forgotten/{item['id']}"
    got = client.post(f"{url}/bring-back").json()
    assert got["copied"] == item["files"] and not got["differs"] and not got["failed"]
    said = client.get(f"{API}/projects/{pid}").json()
    assert said["has_full_pass"] and "lost" not in said and offered(client) == []


def test_bringing_back_copies_what_is_lacking_and_overwrites_nothing(tmp_path, studio):
    _app, client = studio
    cat, disk = placed(tmp_path, client, "originals")
    pid, run = captured(client)
    before = digests(disk)
    gone(disk)
    assert offered(client) == []
    assert forget(client, cat, "originals").status_code == 200
    assert offered(client) == [], "not connected"
    back(disk)
    [item] = offered(client)
    assert item["files"] == 9 and item["path"] == str(disk)
    folder = tmp_path / "projects" / "Room" / "runs" / run
    (folder / "images").mkdir(parents=True, exist_ok=True)
    name = sorted(disk.rglob("images/*"))[0].name
    (folder / "images" / name).write_bytes(b"something else")

    url = f"{API}/catalogs/{cat['id']}/forgotten/{item['id']}"
    got = client.post(f"{url}/bring-back").json()
    assert got["copied"] == 8 and got["differs"] == [str(folder / "images" / name)]
    assert (folder / "images" / name).read_bytes() == b"something else"
    assert before <= digests(disk), "the returned disk is only read"
    [still] = offered(client)
    assert still["files"] == 0 and still["differ"] == 1
    assert sum(r.get("missing_from") is None for r in photos(client, pid)) == 2
    assert client.post(f"{url}/leave").status_code == 200
    assert offered(client) == [] and before <= digests(disk)


def test_a_photograph_deleted_since_is_brought_back_into_the_trash(tmp_path, studio):
    _app, client = studio
    cat, disk = placed(tmp_path, client, "originals")
    pid, run = captured(client)
    gone(disk)
    assert forget(client, cat, "originals").status_code == 200
    first = photos(client, pid)[0]
    chosen = {"photos": [{"run_id": run, "photo_id": first["photo_id"]}], "flag": "rejected"}
    assert client.patch(f"{API}/projects/{pid}/photos", json=chosen).status_code == 200
    batch = client.post(f"{API}/projects/{pid}/photos/delete-rejected", json={})
    assert batch.status_code == 200, batch.text
    back(disk)
    [item] = offered(client)
    client.post(f"{API}/catalogs/{cat['id']}/forgotten/{item['id']}/bring-back").raise_for_status()
    assert len(list((tmp_path / "projects" / "Room" / ".trash").rglob("images/*"))) == 1
    assert offered(client) == []


def test_staged_copies_of_an_unfinished_import_come_back(tmp_path, studio, monkeypatch):
    from recon.service import app as app_mod

    app, client = studio
    cat, disk = placed(tmp_path, client, "caches")
    pid = client.post(f"{API}/projects", json={"name": "P"}).json()["id"]

    def full(*args, **kw):
        raise OSError(28, "No space left on device")

    with monkeypatch.context() as patch:
        patch.setattr(app_mod, "store_upload", full)
        base = f"{API}/projects/{pid}/uploads"
        url = f"{base}/{client.post(base, json={}).json()['run_id']}"
        client.post(f"{url}/files", files={"file": ("a.png", depth_png(), "image/png")})
        client.post(f"{url}/finish")
        lock = app.state.runtime(app.state.store.get(pid)).import_lock
        waited(lambda: not lock.locked())
    gone(disk)
    said = forget(client, cat, "caches")
    assert said.status_code == 200 and said.json()["files"] == 1
    back(disk)
    [item] = offered(client)
    client.post(f"{API}/catalogs/{cat['id']}/forgotten/{item['id']}/bring-back").raise_for_status()
    assert list((tmp_path / "projects" / ".uploads").rglob("*a.png"))


def test_nothing_is_moved_into_a_folder_with_files_still_waiting(tmp_path, studio):
    _app, client = studio
    cat, disk = placed(tmp_path, client, "originals")
    captured(client)
    gone(disk)
    assert forget(client, cat, "originals").status_code == 200
    back(disk)
    places = client.get(f"{API}/import/places").json()["places"]
    root = next(p["root"] for p in places if p["label"] == tmp_path.name)
    body = {"to": {"root": root, "rel": "disk"}, "check": True}
    said = client.put(f"{API}/catalogs/{cat['id']}/locations/originals", json=body).json()
    assert "forgotten" in said["refused"]


def test_the_record_stays_with_the_catalog(tmp_path, studio):
    app, client = studio
    cat, disk = placed(tmp_path, client, "originals")
    captured(client)
    gone(disk)
    assert forget(client, cat, "originals").status_code == 200
    assert (tmp_path / "projects" / "forgotten.json").is_file()
    app.state.die()
    again = make_app(tmp_path)
    with TestClient(again, headers=AUTH) as fresh:
        back(disk)
        assert offered(fresh)[0]["files"] == 9


def test_a_project_is_still_readable(tmp_path, studio):
    app, client = studio
    cat, disk = placed(tmp_path, client, "originals", "results", "caches")
    pid, _run = captured(client)
    app.state.drain(pid)
    gone(disk)
    for kind in ("originals", "results", "caches"):
        got = forget(client, cat, kind)
        assert got.status_code == 200, got.text
    assert client.get(f"{API}/projects/{pid}").status_code == 200
    assert len(photos(client, pid)) == 3
    assert Project(tmp_path / "projects" / "Room").photo_count() == 3
    captured(client, name="Next")


def test_deleting_a_catalog_says_what_is_on_a_forgotten_disk_and_leaves_it(tmp_path, studio):
    app, client = studio
    disk = tmp_path / "disk"
    disk.mkdir()
    made = client.post(f"{API}/catalogs", json={"name": "B", "path": str(tmp_path / "b")})
    cat = made.json()["catalogs"][1]
    first = made.json()["catalogs"][0]["id"]
    client.post(f"{API}/catalogs/{cat['id']}/open").raise_for_status()
    layout.configure(tmp_path / "b", {"originals": disk, "results": disk})
    pid, _run = captured(client)
    app.state.drain(pid)
    before = digests(disk)
    gone(disk)
    assert forget(client, cat, "originals").status_code == 200
    back(disk)
    client.post(f"{API}/catalogs/{first}/open").raise_for_status()

    said = client.get(f"{API}/catalogs/{cat['id']}/delete-preview").json()
    [line] = [x for x in said["left_behind"] if "stopped using" in x["why"]]
    assert line["path"].startswith(str(disk)) and "not deleted" in line["why"]
    assert not [f for f in said["folders"] if f["path"].startswith(str(disk))]
    got = client.delete(
        f"{API}/catalogs/{cat['id']}", params={"delete_files": True, "confirm": "B"}
    )
    assert got.status_code == 200, got.text
    assert line["path"] in [x["path"] for x in got.json()["left_behind"]]
    assert before <= digests(disk)


@pytest.mark.parametrize("trashed", ["before", "after"])
def test_a_photograph_restored_from_the_trash_reads_as_it_is_at_once(tmp_path, studio, trashed):
    _app, client = studio
    cat, disk = placed(tmp_path, client, "originals")
    pid, run = captured(client)
    first = photos(client, pid)[0]
    chosen = {"photos": [{"run_id": run, "photo_id": first["photo_id"]}], "flag": "rejected"}

    def trash() -> str:
        assert client.patch(f"{API}/projects/{pid}/photos", json=chosen).status_code == 200
        batch = client.post(f"{API}/projects/{pid}/photos/delete-rejected", json={})
        assert batch.status_code == 200, batch.text
        return client.get(f"{API}/projects/{pid}/trash").json()["batches"][0]["id"]

    def restored(batch: str) -> dict:
        got = client.post(f"{API}/projects/{pid}/trash/{batch}/restore")
        assert got.status_code == 200, got.text
        return next(r for r in photos(client, pid) if r["photo_id"] == first["photo_id"])

    if trashed == "before":
        batch = trash()
    gone(disk)
    assert forget(client, cat, "originals").status_code == 200
    if trashed == "after":
        batch = trash()
    row = restored(batch)
    assert row["attention"] == f"missing: was on {disk}", "the file is nowhere"
    time.sleep(1.1)  # a batch is named by its second: this one has another name
    batch = trash()
    back(disk)
    [item] = offered(client)
    client.post(f"{API}/catalogs/{cat['id']}/forgotten/{item['id']}/bring-back").raise_for_status()
    assert restored(batch)["attention"] is None
