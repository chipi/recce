"""The Studio's flows with a catalog's originals, results and caches each in another folder."""

import errno
import io
import json
import os
import shutil
import zipfile
from pathlib import Path

import pytest
import trimesh
from fastapi.testclient import TestClient
from PIL import Image
from svc_helpers import AUTH, HEADER, make_app, upload
from test_fullpass import FakeServer, start, wait_for
from test_import import jpeg_bytes, settle
from test_videos import action, taken, write_video

from recon.project import inventory, layout
from recon.service import catalogs_api

API = "/api/v1"


@pytest.fixture
def disks(tmp_path):
    found = {kind: tmp_path / "disks" / kind for kind in layout.KINDS}
    for folder in found.values():
        folder.mkdir(parents=True)
    return found


@pytest.fixture
def fake():
    return FakeServer()


@pytest.fixture
def app(tmp_path, disks, fake):
    made = make_app(tmp_path, server_client_factory=fake.client, poll_interval_s=0.01)
    layout.configure(tmp_path / "projects", disks)
    return made


@pytest.fixture
def client(app):
    with TestClient(app, headers=AUTH) as c:
        yield c


@pytest.fixture
def two_disks(monkeypatch, disks, tmp_path):
    """`os.replace` and `rename` refuse to cross from one location to another, as two disks."""
    roots = [*disks.values(), tmp_path / "projects"]

    def disk_of(path):
        return next((r for r in roots if Path(path).is_relative_to(r)), None)

    for name in ("replace", "rename"):
        real = getattr(os, name)

        def crossing(source, target, *a, _real=real, **k):
            if disk_of(source) != disk_of(target):
                raise OSError(errno.EXDEV, "Invalid cross-device link")
            return _real(source, target, *a, **k)

        monkeypatch.setattr(os, name, crossing)


def new_project(client, name="Room"):
    return client.post(f"{API}/projects", json={"name": name}).json()["id"]


def captured(client, app, count=3):
    """A phone's ended capture with depth and confidence."""
    pid = new_project(client)
    run = client.post(f"{API}/projects/{pid}/runs", json={"manifest": HEADER}).json()["run_id"]
    for i in range(1, count + 1):
        assert upload(client, pid, run, i).status_code == 202
    app.state.drain(pid)
    assert client.post(f"{API}/projects/{pid}/runs/{run}/end", json={}).status_code == 200
    app.state.drain(pid)
    return pid, run


def files(folder: Path) -> dict[str, bytes]:
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*.*")
            if p.is_file() and p.name != layout.MARKER}  # fmt: skip


def apart(app, disks, kind, pid=None) -> Path:
    tree = disks[kind] / layout.read_config(app.state.store.root).uid
    return tree / pid if pid else tree


def unplug(folder: Path) -> Path:
    away = folder.with_name(folder.name + "-away")
    folder.rename(away)
    folder.mkdir()
    return away


def test_a_capture_is_stored_in_the_locations_and_read_back(client, app, disks):
    pid, run = captured(client, app)
    project = app.state.store.get(pid)
    originals = files(apart(app, disks, "originals", pid) / "runs" / run)
    assert sorted(originals) == sorted(
        f"{role}/{i:06d}.png" for role in ("images", "depth", "confidence") for i in (1, 2, 3)
    )
    assert not list(project.path.rglob("*.png"))
    assert (project.run_dir(run) / "images.json").is_file()
    check = client.post(f"{API}/projects/{pid}/verify").json()
    assert (check["checked"], check["ok"]) == (9, 9)
    photo = f"{API}/projects/{pid}/thumbs/{run}/000001.png"
    assert client.get(photo).status_code == 200
    assert (apart(app, disks, "caches", pid) / "recce" / "thumbs" / run / "000001.jpg").is_file()
    assert client.get(f"{API}/projects/{pid}/photos").json()["counts"]
    # The preview's database and documents are with the results.
    assert list(apart(app, disks, "results", pid).rglob("preview.json"))
    assert not list(project.recce_dir.rglob("preview.json"))


def test_a_folder_import_and_a_browser_upload_store_in_the_locations(
    client, app, disks, tmp_path, two_disks
):
    pid = new_project(client)
    card = tmp_path / "card"
    card.mkdir()
    red, blue = jpeg_bytes((200, 10, 10)), jpeg_bytes((10, 10, 200))
    (card / "a.jpg").write_bytes(red)
    answer = client.post(f"{API}/projects/{pid}/import", json={"folder": str(card)}).json()
    settle(client, pid, answer["runs"][0]["run_id"])

    base = f"{API}/projects/{pid}/uploads"
    upload_id = client.post(base, json={}).json()["run_id"]
    sent = client.post(f"{base}/{upload_id}/files", files={"file": ("b.jpg", blue, "image/jpeg")})
    assert sent.status_code == 200, sent.text
    assert (apart(app, disks, "caches") / ".uploads" / upload_id).is_dir()
    done = client.post(f"{base}/{upload_id}/finish").json()
    settle(client, pid, done["run_id"])

    stored = files(apart(app, disks, "originals", pid))
    assert sorted(stored.values()) == sorted([red, blue])
    assert not (apart(app, disks, "caches") / ".uploads" / upload_id).exists()
    assert (app.state.store.root / ".uploads" / "finished" / f"{upload_id}.json").is_file()
    assert client.post(f"{base}/{upload_id}/finish").json() == done


@pytest.mark.parametrize("source", ["folder", "upload"])
def test_a_video_crosses_to_the_originals_disk(client, app, disks, tmp_path, two_disks, source):
    pid = action(client)
    card = tmp_path / "card"
    card.mkdir()
    walk = write_video(card / "walk.mp4")
    data = walk.read_bytes()
    if source == "folder":
        _, (run,) = taken(client, pid, card)
    else:
        base = f"{API}/projects/{pid}/uploads"
        upload_id = client.post(base, json={}).json()["run_id"]
        sent = client.post(
            f"{base}/{upload_id}/videos", files={"file": ("walk.mp4", data, "video/mp4")}
        )
        assert sent.status_code == 200, sent.text
        done = client.post(f"{base}/{upload_id}/finish").json()
        run = settle(client, pid, done["run_id"])
    assert run["import"]["video"]["state"] == "done", run["import"]["video"]
    kept = apart(app, disks, "originals", pid) / "runs" / run["run_id"] / "video" / "walk.mp4"
    assert kept.read_bytes() == data
    assert client.post(f"{API}/projects/{pid}/verify").json()["mismatch"] == []


def test_a_full_pass_brings_its_products_to_the_results(client, app, disks, fake):
    pid, _ = captured(client, app)
    fake.mesh = trimesh.creation.box(extents=(2, 1, 0.5)).export(file_type="glb")
    job = wait_for(client, pid, start(client, pid))
    assert job["state"] == "done", job
    mesh = job["result"]["mesh"]
    assert mesh.startswith("recce/reconstructions/")
    assert (apart(app, disks, "results", pid) / mesh).read_bytes() == fake.mesh
    assert not (app.state.store.get(pid).path / mesh).exists()
    assert client.get(f"{API}/projects/{pid}/files/{mesh}").content == fake.mesh
    sheet = client.get(f"{API}/projects/{pid}/datasheet").json()
    product = next(p for p in sheet["products"] if p["kind"] == "mesh")
    assert product["path"] == mesh
    export = client.get(f"{API}/projects/{pid}/model-export?formats=obj")
    assert export.status_code == 200, export.text
    assert (apart(app, disks, "caches") / ".exports").is_dir()


def test_reject_delete_and_restore_stay_on_the_originals_disk(client, app, disks, two_disks):
    pid, run = captured(client, app)
    originals = apart(app, disks, "originals", pid)
    before = files(originals / "runs")
    assert client.get(f"{API}/projects/{pid}/thumbs/{run}/000002.png").status_code == 200
    body = {"photos": [{"run_id": run, "photo_id": "000002.png"}], "flag": "rejected"}
    assert client.patch(f"{API}/projects/{pid}/photos", json=body).status_code == 200
    deleted = client.post(f"{API}/projects/{pid}/photos/delete-rejected", json={})
    assert deleted.status_code == 200, deleted.text
    (batch,) = client.get(f"{API}/projects/{pid}/trash").json()["batches"]
    trashed = originals / ".trash" / "photos" / batch["id"] / run
    assert (trashed / "images" / "000002.png").read_bytes() == before[f"{run}/images/000002.png"]
    assert not (originals / "runs" / run / "images" / "000002.png").exists()
    caches = apart(app, disks, "caches", pid) / ".trash" / "photos" / batch["id"]
    assert (caches / run / "thumbs" / "000002.jpg").is_file()

    back = client.post(f"{API}/projects/{pid}/trash/{batch['id']}/restore")
    assert back.status_code == 200, back.text
    assert files(originals / "runs") == before
    assert not trashed.exists() and not caches.exists()


def test_a_whole_run_goes_to_the_trash_and_is_purged_from_every_location(client, app, disks):
    pid, run = captured(client, app)
    deleted = client.delete(f"{API}/projects/{pid}/runs/{run}")
    assert deleted.status_code == 200, deleted.text
    originals = apart(app, disks, "originals", pid)
    assert not (originals / "runs" / run).exists()
    assert not (app.state.store.get(pid).run_dir(run)).exists()
    (batch,) = client.get(f"{API}/projects/{pid}/trash").json()["batches"]
    assert client.delete(f"{API}/projects/{pid}/trash/{batch['id']}").status_code == 200
    assert not (originals / ".trash" / "photos" / batch["id"]).exists()


@pytest.mark.parametrize("into_split", [False, True])
def test_an_export_is_the_same_zip_and_imports_byte_equal(tmp_path, client, app, disks, into_split):
    pid, run = captured(client, app)
    assert client.get(f"{API}/projects/{pid}/thumbs/{run}/000001.png").status_code == 200
    photographs = files(apart(app, disks, "originals", pid) / "runs")
    exported = client.get(f"{API}/projects/{pid}/export")
    assert exported.status_code == 200, exported.text
    names = zipfile.ZipFile(io.BytesIO(exported.content)).namelist()
    for expected in (f"runs/{run}/images/000001.png", f"runs/{run}/images.json",
                     f"recce/thumbs/{run}/000001.jpg", "recce/catalog.sqlite3"):  # fmt: skip
        assert f"Room/{expected}" in names
    assert any(n.startswith("Room/recce/reconstructions/") for n in names)

    other = tmp_path / "other"
    made = make_app(other)
    targets = {kind: other / "disks" / kind for kind in layout.KINDS}
    if into_split:
        for folder in targets.values():
            folder.mkdir(parents=True)
        layout.configure(other / "projects", targets)
    with TestClient(made, headers=AUTH) as theirs:
        got = theirs.post(
            f"{API}/projects/import-archive", files={"file": ("p.zip", exported.content)}
        )
        assert got.status_code == 200, got.text
        project = made.state.store.get(got.json()["id"])
        root = project.layout.root("originals")
        assert (root != project.path) is into_split
        assert {n: (root / "runs" / n).read_bytes() for n in photographs} == photographs
        assert theirs.post(f"{API}/projects/{project.id}/verify").json()["ok"] == 9
        assert list(project.layout.root("results").rglob("preview.json"))
        if into_split:
            assert not list(project.path.rglob("*.png"))
            assert not list(targets["originals"].rglob(".importing-*"))


def test_the_sizes_and_the_delete_of_a_catalog_cover_every_location(client, app, disks, tmp_path):
    second = client.post(f"{API}/catalogs", json={"name": "Second"}).json()["catalogs"][-1]
    folder = Path(second["path"])
    layout.configure(folder, disks)
    assert client.post(f"{API}/catalogs/{second['id']}/open").status_code == 200
    pid, run = captured(client, app)
    assert client.get(f"{API}/projects/{pid}/thumbs/{run}/000001.png").status_code == 200
    parts = catalogs_api.measure(folder)
    assert parts["originals"] == sum(map(len, files(disks["originals"]).values()))
    assert parts["caches"] > 0 and parts["results"] > 0 and parts["catalog"] > 0

    first = client.get(f"{API}/catalogs").json()["catalogs"][0]["id"]
    uid = layout.read_config(folder).uid
    assert client.post(f"{API}/catalogs/{first}/open").status_code == 200
    unplugged = unplug(disks["caches"])
    gone = client.delete(
        f"{API}/catalogs/{second['id']}", params={"delete_files": True, "confirm": "Second"}
    )
    assert gone.status_code == 200, gone.text
    said = gone.json()
    deleted = {d["path"] for d in said["deleted"]}
    assert deleted == {str(disks[k] / uid) for k in ("originals", "results")}
    assert all(d["bytes"] > 0 for d in said["deleted"])
    assert said["left_behind"] == [{"path": str(disks["caches"] / uid), "why": "not connected"}]
    assert not (disks["originals"] / uid).exists() and not folder.exists()
    assert (unplugged / uid).is_dir()


def test_deleting_a_copy_of_a_catalog_leaves_the_originals(client, app, disks, tmp_path):
    second = client.post(f"{API}/catalogs", json={"name": "Second"}).json()["catalogs"][-1]
    folder = Path(second["path"])
    layout.configure(folder, disks)
    client.post(f"{API}/catalogs/{second['id']}/open")
    captured(client, app)
    first = client.get(f"{API}/catalogs").json()["catalogs"][0]["id"]
    client.post(f"{API}/catalogs/{first}/open")
    shutil.copytree(folder, tmp_path / "copy")
    copy = client.post(f"{API}/catalogs", json={"name": "Copy", "path": str(tmp_path / "copy")})
    assert copy.status_code == 200, copy.text
    before = files(disks["originals"])
    gone = client.delete(
        f"{API}/catalogs/{copy.json()['catalogs'][-1]['id']}",
        params={"delete_files": True, "confirm": "Copy"},
    )
    assert gone.status_code == 200, gone.text
    assert "deleted" not in gone.json() and len(gone.json()["left_behind"]) == 3
    assert files(disks["originals"]) == before


def test_deleting_a_copy_opened_while_the_original_is_unplugged_keeps_its_photographs(
    client, app, disks, tmp_path
):
    second = client.post(f"{API}/catalogs", json={"name": "Second"}).json()["catalogs"][-1]
    folder = Path(second["path"])
    layout.configure(folder, disks)
    client.post(f"{API}/catalogs/{second['id']}/open")
    captured(client, app)
    first = client.get(f"{API}/catalogs").json()["catalogs"][0]["id"]
    client.post(f"{API}/catalogs/{first}/open")
    before = {kind: files(disks[kind]) for kind in layout.KINDS}
    shutil.copytree(folder, tmp_path / "copy")
    folder.rename(tmp_path / "unplugged")
    copy = client.post(f"{API}/catalogs", json={"name": "Copy", "path": str(tmp_path / "copy")})
    copy_id = copy.json()["catalogs"][-1]["id"]
    assert client.post(f"{API}/catalogs/{copy_id}/open").status_code == 200
    (pid,) = [p["id"] for p in client.get(f"{API}/projects").json()]
    refused = client.post(f"{API}/projects/{pid}/uploads", json={})
    assert refused.status_code == 503 and f"was at {folder}" in refused.json()["detail"]
    client.post(f"{API}/catalogs/{first}/open")

    gone = client.delete(
        f"{API}/catalogs/{copy_id}", params={"delete_files": True, "confirm": "Copy"}
    )
    assert gone.status_code == 200, gone.text
    assert "deleted" not in gone.json()
    why = {left["why"] for left in gone.json()["left_behind"]}
    assert why == {f"it belongs to a catalog that was at {folder}"}
    assert {kind: files(disks[kind]) for kind in layout.KINDS} == before


def test_a_catalog_moved_by_hand_is_deleted_with_its_trees_once_adopted(
    client, app, disks, tmp_path
):
    second = client.post(f"{API}/catalogs", json={"name": "Second"}).json()["catalogs"][-1]
    folder = Path(second["path"])
    layout.configure(folder, disks)
    client.post(f"{API}/catalogs/{second['id']}/open")
    captured(client, app)
    first = client.get(f"{API}/catalogs").json()["catalogs"][0]["id"]
    client.post(f"{API}/catalogs/{first}/open")
    client.delete(f"{API}/catalogs/{second['id']}")
    moved = tmp_path / "moved"
    folder.rename(moved)
    again = client.post(f"{API}/catalogs", json={"name": "Moved", "path": str(moved)})
    for kind in layout.KINDS:
        layout.adopt(moved, kind)
    gone = client.delete(
        f"{API}/catalogs/{again.json()['catalogs'][-1]['id']}",
        params={"delete_files": True, "confirm": "Moved"},
    )
    assert gone.status_code == 200, gone.text
    assert len(gone.json()["deleted"]) == 3 and "left_behind" not in gone.json()
    assert not any(files(disks[kind]) for kind in layout.KINDS)


def test_a_disk_that_is_away_answers_503_and_changes_nothing(client, app, disks):
    pid, run = captured(client, app)
    body = {"photos": [{"run_id": run, "photo_id": "000001.png"}], "flag": "rejected"}
    client.patch(f"{API}/projects/{pid}/photos", json=body)
    away = unplug(disks["originals"])
    said = f"the photographs' disk is not connected: {disks['originals']}"

    assert client.get(f"{API}/projects/{pid}").status_code == 200
    assert client.get(f"{API}/projects").status_code == 200
    assert client.get(f"{API}/projects/{pid}/photos").status_code == 200
    refused = [
        client.post(f"{API}/projects/{pid}/photos/delete-rejected", json={}),
        client.delete(f"{API}/projects/{pid}/runs/{run}"),
        client.post(f"{API}/projects/{pid}/verify"),
        client.post(f"{API}/projects/{pid}/runs", json={"manifest": HEADER}),
        client.get(f"{API}/projects/{pid}/thumbs/{run}/000002.png"),
        client.post(f"{API}/projects/{pid}/uploads", json={}),
    ]
    for answer in refused:
        assert (answer.status_code, answer.json()["detail"]) == (503, said)
    assert app.state.store.get(pid).photo_count() == 3
    assert not list(disks["originals"].iterdir())
    disks["originals"].rmdir()
    away.rename(disks["originals"])
    assert client.post(f"{API}/projects/{pid}/photos/delete-rejected", json={}).status_code == 200


def test_a_batch_whose_listing_cannot_be_read_is_still_purged(client, app, disks):
    pid, run = captured(client, app)
    client.delete(f"{API}/projects/{pid}/runs/{run}")
    (batch,) = client.get(f"{API}/projects/{pid}/trash").json()["batches"]
    listing = app.state.store.get(pid).path / ".trash" / "photos" / batch["id"] / "batch.json"
    listing.write_text("{")
    assert client.delete(f"{API}/projects/{pid}/trash/{batch['id']}").status_code == 200
    assert not list(disks["originals"].rglob("*.png"))


def test_a_delete_cut_off_waits_for_the_disk(client, app, disks, monkeypatch):
    from recon.project import library, store

    pid, run = captured(client, app)
    body = {"photos": [{"run_id": run, "photo_id": "000001.png"}], "flag": "rejected"}
    client.patch(f"{API}/projects/{pid}/photos", json=body)
    with monkeypatch.context() as cut:
        cut.setattr(library, "_move", lambda moves: (_ for _ in ()).throw(KeyboardInterrupt()))
        with pytest.raises(KeyboardInterrupt):
            library.delete_rejected(app.state.store.get(pid))
    away = unplug(disks["originals"])
    store._migrated.clear()
    assert app.state.store.get(pid).photo_count() == 3
    disks["originals"].rmdir()
    away.rename(disks["originals"])
    assert app.state.store.get(pid).photo_count() == 2


def test_results_away_answers_503_for_what_reads_them(client, app, disks):
    pid, _ = captured(client, app)
    job = wait_for(client, pid, start(client, pid))
    unplug(disks["results"])
    assert client.get(f"{API}/projects/{pid}").json()["has_full_pass"] is True
    for path in ("datasheet", "full-pass/cameras", f"files/{job['result']['mesh']}",
                 "model-export", "measurements"):  # fmt: skip
        answer = client.get(f"{API}/projects/{pid}/{path}")
        assert answer.status_code == 503, (path, answer.text)
    assert client.post(f"{API}/projects/{pid}/full-pass", json={
        "server": "http://recce.test:9000", "server_token": "server-token",
    }).status_code == 503  # fmt: skip
    assert not list(disks["results"].iterdir())


def test_without_the_caches_disk_a_thumbnail_is_still_made(client, app, disks):
    pid, run = captured(client, app)
    unplug(disks["caches"])
    answer = client.get(f"{API}/projects/{pid}/thumbs/{run}/000001.png")
    assert answer.status_code == 200
    assert Image.open(io.BytesIO(answer.content)).format == "JPEG"
    assert not list(disks["caches"].iterdir())
    assert client.post(f"{API}/projects/{pid}/uploads", json={}).status_code == 503


def test_a_rendition_is_made_and_served_from_the_caches(client, app, disks):
    pid, run = captured(client, app)
    project = app.state.store.get(pid)
    entry = {"preset": "custom", "matching": {"exposure": 0.5}, "look": None}
    from recon.service import renditions

    renditions.save_group(project, run, entry)
    answer = client.get(f"{API}/projects/{pid}/thumbs/{run}/000001.png")
    assert answer.status_code == 200, answer.text
    made = list(apart(app, disks, "caches", pid).glob("recce/renditions/*/*/000001.jpg"))
    assert len(made) == 1
    assert not (project.recce_dir / "renditions").exists()
    assert renditions.stats(project, run, renditions.group(project, run)[1])["count"] == 1
    assert inventory.verify_files(project)["mismatch"] == []
    json.dumps(renditions.used_recipes(project))
