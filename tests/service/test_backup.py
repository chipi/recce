"""A backup of a catalog (ADR-0040): one zip, streamed, that brings every project back, with no
secret in it, and that names what was missing or damaged."""

import hashlib
import io
import json
import shutil
import sqlite3
import time
import zipfile
from contextlib import closing

import httpx
import pytest
from fastapi.testclient import TestClient
from svc_helpers import AUTH, HEADER, TOKEN, LiveServer, make_app, upload

from recon.project import backup, layout
from recon.project.store import ProjectStore
from recon.service.auth import AGENT_ROUTES, ROUTES

API = "/api/v1"


@pytest.fixture
def studio(tmp_path):
    app = make_app(tmp_path)
    with TestClient(app, headers=AUTH) as client:
        yield client, app


def captured(client, app, name="Boat", photographs=2) -> tuple[str, str]:
    pid = client.post(f"{API}/projects", json={"name": name}).json()["id"]
    made = client.post(f"{API}/projects/{pid}/runs", json={"manifest": HEADER})
    assert made.status_code == 200, made.text
    run = made.json()["run_id"]
    for i in range(1, photographs + 1):
        assert upload(client, pid, run, i, color=(i, len(name), 9)).status_code == 202
    app.state.drain(pid)
    client.post(f"{API}/projects/{pid}/runs/{run}/end", json={})
    app.state.drain(pid)
    return pid, run


def passed(project, measured=True) -> str:
    """A finished full pass with a product, and a measurement and a scale reference on it."""
    rec, folder = project.new_reconstruction("full", "recipe")
    (folder / "products").mkdir()
    (folder / "products" / "mesh.ply").write_bytes(b"ply\n" * 1000)
    (folder / "datasheet.json").write_text(json.dumps({"products": []}))
    project.set_reconstruction_status(rec, "done")
    if measured:
        with project.db() as conn:
            conn.execute(
                "insert into measurements (id, reconstruction, a, b, name, created_at)"
                " values ('m-1', ?, '[0,0,0]', '[1,0,0]', 'beam', 'now')",
                (rec,),
            )
            conn.execute(
                "insert into scale_references (id, reconstruction, a, b, distance_m, sigma_m,"
                " created_at) values ('r-1', ?, '[0,0,0]', '[1,0,0]', 2.0, 0.01, 'now')",
                (rec,),
            )
    return rec


def default_id(client) -> str:
    return client.get(f"{API}/catalogs").json()["open"]


def downloaded(client, what="everything", catalog=None) -> bytes:
    catalog = catalog or default_id(client)
    answer = client.get(f"{API}/catalogs/{catalog}/backup/file?what={what}")
    assert answer.status_code == 200, answer.text
    assert answer.headers["content-disposition"].startswith("attachment;")
    return answer.content


def brought(client, data: bytes, catalog=None):
    catalog = catalog or default_id(client)
    return client.post(
        f"{API}/catalogs/{catalog}/backup/import",
        content=data,
        headers={"content-type": "application/zip"},
    )


def members(data: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        assert z.testzip() is None
        return {n: z.read(n) for n in z.namelist()}


def originals(project) -> dict[str, str]:
    found = {}
    for run in project.run_ids():
        for path in sorted(project.originals_dir(run).rglob("*")):
            if path.is_file() and path.parent.name in ("images", "depth", "confidence"):
                key = f"{run}/{path.parent.name}/{path.name}"
                found[key] = hashlib.sha256(path.read_bytes()).hexdigest()
    return found


def rows(project, table: str, columns: str) -> list[tuple]:
    with project.db() as conn:
        return [tuple(r) for r in conn.execute(f"select {columns} from {table} order by 1, 2")]  # noqa: S608


def kept(project) -> dict:
    return {
        "originals": originals(project),
        "photos": rows(project, "photos", "run, id, sha256, record, flag"),
        "passes": rows(project, "reconstructions", "id, kind, recipe, status, folder"),
        "measurements": rows(project, "measurements", "id, reconstruction, a, b, name"),
        "scale": rows(project, "scale_references", "id, reconstruction, distance_m, sigma_m"),
        "settings": (project.name, project.tags, project.workflow, project.archived),
    }


def test_a_backup_restores_every_original_pass_setting_and_measurement(studio, tmp_path):
    client, app = studio
    made = client.post(f"{API}/workflows", json={"name": "Mine"}).json()["id"]
    pid, _ = captured(client, app)
    other, _ = captured(client, app, name="Shed", photographs=1)
    client.patch(f"{API}/projects/{pid}", json={"tags": ["wreck"], "workflow": {"id": made}})
    passed(app.state.store.get(pid))
    before = {p: kept(app.state.store.get(p)) for p in (pid, other)}

    data = downloaded(client)

    held = members(data)
    assert "READ ME.txt" in held
    assert held["READ ME.txt"].startswith(b"Recce catalog backup")
    assert {n.split("/")[0] for n in held} == {"Boat", "Shed", "READ ME.txt", "Studio settings"}
    empty = tmp_path / "elsewhere"
    empty.mkdir()
    fresh = make_app(empty)
    with TestClient(fresh, headers=AUTH) as into:
        answer = brought(into, data)
        assert answer.status_code == 200, answer.text
        said = answer.json()
        assert sorted((p["name"], p["state"]) for p in said["projects"]) == [
            ("Boat", "imported"),
            ("Shed", "imported"),
        ]
        for project_id, was in before.items():
            assert kept(fresh.state.store.get(project_id)) == was
        assert into.get(f"{API}/workflows/{made}").json()["name"] == "Mine"


def test_a_single_projects_folder_imports_with_the_project_import(studio, tmp_path):
    client, app = studio
    pid, _ = captured(client, app)
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(downloaded(client))) as z, zipfile.ZipFile(out, "w") as one:
        for name in z.namelist():
            if name.startswith("Boat/"):
                one.writestr(name, z.read(name))
        one.writestr("__MACOSX/Boat/._x", b"mac")
    other = ProjectStore(tmp_path / "friend")
    (tmp_path / "one.zip").write_bytes(out.getvalue())
    got = other.import_archive(tmp_path / "one.zip")
    assert got.id == pid and got.photo_count() == 2


def test_a_project_that_is_there_is_left_as_it_is(studio):
    client, app = studio
    pid, _ = captured(client, app)
    data = downloaded(client)
    project = app.state.store.get(pid)
    project.update_meta(name="Renamed")
    said = brought(client, data).json()
    assert [(p["name"], p["state"]) for p in said["projects"]] == [("Boat", "already_there")]
    assert [p.name for p in app.state.store.list()] == ["Renamed"]


def test_without_what_can_be_made_again_leaves_results_and_keeps_originals(studio, tmp_path):
    client, app = studio
    pid, run = captured(client, app)
    project = app.state.store.get(pid)
    passed(project)
    (project.path / "recce" / "thumbs" / run).mkdir(parents=True)
    (project.path / "recce" / "thumbs" / run / "a.jpg").write_bytes(b"thumb")
    everything = members(downloaded(client))
    lean = members(downloaded(client, "lean"))
    assert any(n.endswith("mesh.ply") for n in everything)
    assert not any("reconstructions" in n or "/thumbs/" in n for n in lean)
    assert sorted(n for n in lean if "/images/" in n) == sorted(
        n for n in everything if "/images/" in n
    )
    said = client.get(f"{API}/catalogs/{default_id(client)}/backup/contents").json()
    assert said["projects"] == 1 and said["photographs"] == 2
    assert 0 < said["lean"]["bytes"] < said["everything"]["bytes"]
    empty = tmp_path / "elsewhere"
    empty.mkdir()
    fresh = make_app(empty)
    with TestClient(fresh, headers=AUTH) as into:
        brought(into, downloaded(client, "lean"))
        got = fresh.state.store.get(pid)
        assert got.latest_reconstruction("full", status="done") is None
        assert originals(got) == originals(project)
        assert [r[0] for r in rows(got, "measurements", "id, name")] == ["m-1"]


def test_no_token_key_share_or_paired_phone_is_in_it(studio, tmp_path):
    client, app = studio
    code = client.post(f"{API}/pairing/start").json()["code"]
    phone = client.post(f"{API}/pair", json={"code": code, "client_name": "Zanzibar phone"}).json()
    token = phone["token"]
    mine = {"Authorization": f"Bearer {token}"}
    pid = client.post(f"{API}/projects", json={"name": "Boat"}).json()["id"]
    run = client.post(f"{API}/projects/{pid}/runs", json={"manifest": HEADER}, headers=mine)
    run = run.json()["run_id"]
    upload(client, pid, run, 1)
    app.state.drain(pid)
    project = app.state.store.get(pid)
    project.log("started from the phone", who="phone", client="Zanzibar phone")
    project.add_share("shr-capability", "https://x.example/s/secret-capability", "anonymous", None)
    (tmp_path / "home" / "servers.json").write_text('{"token": "server-token-zzz"}')
    pairing = hashlib.sha256(token.encode()).hexdigest()[:12]
    secrets = [
        token, TOKEN, "server-token-zzz", "secret-capability", "shr-capability",
        "Zanzibar", f"pairing:{pairing}", hashlib.sha256(token.encode()).hexdigest(),
    ]  # fmt: skip
    data = downloaded(client)
    for name, held in members(data).items():
        for secret in secrets:
            assert secret.encode() not in held, f"{secret} is in {name}"
    assert project.shares(), "the live project keeps its share"


def test_a_missing_and_a_damaged_file_are_named_and_it_still_restores(studio, tmp_path):
    client, app = studio
    pid, run = captured(client, app)
    project = app.state.store.get(pid)
    images = project.originals_dir(run) / "images"
    first, second = sorted(images.iterdir())
    first.unlink()
    second.write_bytes(b"rotted")

    data = downloaded(client)

    said = members(data)["READ ME.txt"].decode()
    assert f"{first.name} is missing" in said and f"{second.name} is not what was recorded" in said
    last = client.get(f"{API}/catalogs/{default_id(client)}/backup").json()["last"]
    assert last["missing"] == 1 and last["damaged"] == 1
    assert any(first.name in line for line in last["named"])
    empty = tmp_path / "elsewhere"
    empty.mkdir()
    fresh = make_app(empty)
    with TestClient(fresh, headers=AUTH) as into:
        row = brought(into, data).json()["projects"][0]
        assert row["state"] == "imported", row
        got = fresh.state.store.get(pid)
        kept_damaged = got.originals_dir(run) / "images" / second.name
        assert kept_damaged.read_bytes() == b"rotted"
        with got.db() as conn:
            found = dict(
                conn.execute(
                    "select item_id, status from inventory where role = 'image' and scope = 'run'"
                )
            )
        assert found[first.name] == "missing" and found[second.name] == "mismatch"


def test_originals_and_results_kept_elsewhere_are_in_it(studio, tmp_path):
    client, app = studio
    catalog = app.state.store.root
    for kind in ("originals", "results"):
        (tmp_path / kind).mkdir()
    layout.configure(
        catalog, {"originals": tmp_path / "originals", "results": tmp_path / "results"}
    )
    pid, _ = captured(client, app)
    passed(app.state.store.get(pid))
    held = members(downloaded(client))
    assert any(n.startswith("Boat/runs/") and "/images/" in n for n in held)
    assert any(n.endswith("mesh.ply") for n in held)

    shutil.move(tmp_path / "originals", tmp_path / "unplugged")
    at = f"{API}/catalogs/{default_id(client)}/backup"
    refused = client.get(f"{at}/file?what=lean")
    assert refused.status_code == 409 and "photographs" in refused.json()["detail"]
    assert client.get(f"{at}/contents").status_code == 409


def test_a_read_only_catalog_backs_up_and_is_not_written_to(studio):
    client, app = studio
    captured(client, app)
    root = app.state.store.root
    app.state.runtimes.clear()
    folders = [root, *[p for p in root.rglob("*") if p.is_dir()]]
    for folder in folders:
        folder.chmod(0o555)
    try:
        held = members(downloaded(client))
    finally:
        for folder in folders:
            folder.chmod(0o755)
    assert any("/images/" in n for n in held)


def test_a_pass_that_is_running_is_left_out_and_named(studio):
    client, app = studio
    pid, _ = captured(client, app)
    project = app.state.store.get(pid)
    rec, folder = project.new_reconstruction("full", "recipe")
    (folder / "half.ply").write_bytes(b"half")
    project.create_job("full_pass", "srv")
    held = members(downloaded(client))
    assert not any(n.endswith("half.ply") for n in held)
    assert "a pass was running" in held["READ ME.txt"].decode()
    database = held["Boat/recce/catalog.sqlite3"]
    with closing(sqlite3.connect(":memory:")) as conn:
        conn.deserialize(database)
        assert (
            conn.execute("select status from reconstructions where id = ?", (rec,)).fetchone()[0]
            == "lost"
        )
        assert [r[0] for r in conn.execute("select state from jobs")] == ["failed"]
    assert project.job(project.jobs()[0]["job_id"])["state"] == "queued", "the live one goes on"


def test_a_project_whose_records_are_damaged_keeps_its_originals(studio):
    client, app = studio
    pid, _ = captured(client, app)
    project = app.state.store.get(pid)
    app.state.runtimes.clear()
    for side in ("-wal", "-shm"):
        project.catalog_path.with_name(project.catalog_path.name + side).unlink(missing_ok=True)
    project.catalog_path.write_bytes(b"not a database at all")
    held = members(downloaded(client))
    assert sum("/images/" in n for n in held) == 2
    assert "cannot be imported" in held["READ ME.txt"].decode()


def test_a_cut_off_download_and_a_plain_export_are_refused(studio):
    client, app = studio
    pid, _ = captured(client, app)
    data = downloaded(client)
    cut = brought(client, data[: len(data) // 2])
    assert cut.status_code == 422 and "cut off" in cut.json()["detail"]
    one = client.get(f"{API}/projects/{pid}/export").content
    assert brought(client, one).status_code == 422
    root = app.state.store.root
    assert not list(root.glob(".importing-*")) and not list((root / ".exports").glob("*"))


def test_a_hostile_member_refuses_its_project_alone(studio, tmp_path):
    client, app = studio
    captured(client, app)
    captured(client, app, name="Shed", photographs=1)
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(downloaded(client))) as z, zipfile.ZipFile(out, "w") as bad:
        for name in z.namelist():
            bad.writestr(name, z.read(name))
        bad.writestr("Boat/../../escape", b"x")
    empty = tmp_path / "elsewhere"
    empty.mkdir()
    fresh = make_app(empty)
    with TestClient(fresh, headers=AUTH) as into:
        said = {p["name"]: p for p in brought(into, out.getvalue()).json()["projects"]}
    assert said["Boat"]["state"] == "refused" and "unsafe path" in said["Boat"]["detail"]
    assert said["Shed"]["state"] == "imported"
    assert not (empty / "escape").exists()


def test_a_full_disk_stops_the_restore_and_says_so(studio, tmp_path, monkeypatch):
    client, app = studio
    captured(client, app)
    data = downloaded(client)
    from recon import limits

    monkeypatch.setattr(limits, "FREE_RESERVE_BYTES", 1 << 62)
    answer = brought(client, data)
    assert answer.status_code == 507
    assert not list((app.state.store.root / ".exports").glob("*"))


def test_only_the_studio_itself_may(studio):
    client, _ = studio
    catalog = default_id(client)
    code = client.post(f"{API}/pairing/start").json()["code"]
    token = client.post(f"{API}/pair", json={"code": code, "client_name": "p"}).json()["token"]
    agent = client.post(f"{API}/agent-logins", json={"name": "a", "scope": "act"}).json()["token"]
    at = f"{API}/catalogs/{catalog}/backup"
    for bearer in (token, agent):
        headers = {"Authorization": f"Bearer {bearer}"}
        for method, path in (("GET", ""), ("GET", "/contents"), ("GET", "/file"),
                             ("POST", "/import")):  # fmt: skip
            assert client.request(method, at + path, headers=headers).status_code == 403
    mine = {k: v for k, v in ROUTES.items() if "/backup" in k[1]}
    assert len(mine) == 4 and set(mine.values()) == {"owner"}
    assert not set(mine) & set(AGENT_ROUTES)


def test_the_last_backup_is_remembered_and_a_broken_one_is_not(studio):
    client, app = studio
    pid, run = captured(client, app)
    project = app.state.store.get(pid)
    at = f"{API}/catalogs/{default_id(client)}/backup"
    assert client.get(at).json()["last"] is None
    big = project.originals_dir(run) / "video" / "big.mp4"
    big.parent.mkdir()
    with big.open("wb") as out:
        out.truncate(96 << 20)
    with LiveServer(app) as srv:
        with httpx.stream("GET", f"{srv.url}{at}/file", headers=AUTH, timeout=60) as answer:
            next(answer.iter_bytes(1 << 16))
        for _ in range(100):
            said = client.get(at).json()
            if said["running"] is None:
                break
            time.sleep(0.1)
        assert said["running"] is None and said["last"] is None and said["ended"]["whole"] is False
        httpx.get(f"{srv.url}{at}/file", headers=AUTH, timeout=60).raise_for_status()
    said = client.get(at).json()
    assert said["last"]["at"] and said["last"]["projects"] == 1 and said["ended"]["whole"]


def test_while_it_streams_the_catalog_is_neither_moved_nor_backed_up_twice(studio, tmp_path):
    client, app = studio
    pid, run = captured(client, app)
    big = app.state.store.get(pid).originals_dir(run) / "video" / "big.mp4"
    big.parent.mkdir()
    with big.open("wb") as out:
        out.truncate(96 << 20)
    catalog = default_id(client)
    at = f"{API}/catalogs/{catalog}/backup"
    target = tmp_path / "disk"
    target.mkdir()
    with LiveServer(app) as srv:
        with httpx.stream("GET", f"{srv.url}{at}/file", headers=AUTH, timeout=60) as answer:
            chunks = answer.iter_bytes(1 << 16)
            next(chunks)
            assert client.get(f"{at}/file").status_code == 409
            places = client.get(f"{API}/import/places").json()["places"]
            root = next(p["root"] for p in places if p["label"] == tmp_path.name)
            moved = client.put(
                f"{API}/catalogs/{catalog}/locations/originals",
                json={"to": {"root": root, "rel": "disk"}},
            )
            assert moved.status_code == 409 and "backup" in moved.json()["detail"]
            busy = client.get(f"{API}/activity").json()["items"]
            assert any(i["kind"] == "backup" for i in busy)
            for _ in chunks:
                pass


def test_a_ticket_lets_the_browser_fetch_it(studio):
    client, app = studio
    captured(client, app)
    catalog = default_id(client)
    made = client.post(f"{API}/downloads", json={"path": f"/catalogs/{catalog}/backup/file"})
    assert made.status_code == 200, made.text
    got = client.get(made.json()["url"], headers={"Authorization": ""})
    assert got.status_code == 200 and got.content[:2] == b"PK"


def test_names_that_differ_in_case_alone_do_not_merge(tmp_path):
    store = ProjectStore(tmp_path / "catalog")
    store.create("boat")
    store.create("Boat")
    made = backup.Backup(store.root, "c", lean=False)
    tops = {n.split("/")[0].casefold() for n in members(b"".join(made.chunks()))}
    assert len(tops) == 3


def test_a_disk_that_goes_away_midway_ends_the_download_without_a_zip(studio, tmp_path):
    client, app = studio
    catalog = app.state.store.root
    (tmp_path / "originals").mkdir()
    layout.configure(catalog, {"originals": tmp_path / "originals"})
    captured(client, app)
    captured(client, app, name="Shed")
    made = backup.Backup(catalog, "c", lean=False)
    big = next(catalog.glob("Boat")) / "references"
    (big / "big.bin").write_bytes(bytes(3 << 20))
    chunks = made.chunks()
    got = next(chunks)
    shutil.move(tmp_path / "originals", tmp_path / "unplugged")
    with pytest.raises(backup.BackupError):
        for chunk in chunks:
            got += chunk
    assert not made.complete
    with pytest.raises(zipfile.BadZipFile):
        zipfile.ZipFile(io.BytesIO(got))
