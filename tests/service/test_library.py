"""The Library: every photograph of a project listed, flagged, deleted into the project's trash
and brought back, at the Studio's HTTP boundary."""

import hashlib
import io
import json
import threading
import time
import zipfile
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from svc_helpers import AUTH, HEADER, make_app, png_bytes, record, upload
from test_fullpass import FakeServer, start, wait_for

from recon.project import Project, inventory, library
from recon.project import store as store_mod
from recon.project.store import DEFAULT_WORKFLOW
from recon.service import auth as auth_mod

API = "/api/v1"


def new_run(client, pid) -> str:
    made = client.post(f"{API}/projects/{pid}/runs", json={"manifest": HEADER})
    assert made.status_code == 200, made.text
    return made.json()["run_id"]


def end(client, pid, run):
    assert client.post(f"{API}/projects/{pid}/runs/{run}/end", json={}).status_code == 200


def listed(client, pid, **params):
    got = client.get(f"{API}/projects/{pid}/photos", params=params)
    assert got.status_code == 200, got.text
    return got.json()


def flag(client, pid, run, *indices, value="rejected"):
    body = {"photos": [ref(run, i) for i in indices], "flag": value}
    got = client.patch(f"{API}/projects/{pid}/photos", json=body)
    assert got.status_code == 200, got.text
    return got.json()


def ref(run, i):
    return {"run_id": run, "photo_id": f"{i:06d}.png"}


def delete_rejected(client, pid, **body):
    return client.post(f"{API}/projects/{pid}/photos/delete-rejected", json=body)


def trash(client, pid):
    return client.get(f"{API}/projects/{pid}/trash").json()["batches"]


def files_of(folder):
    return {
        p.relative_to(folder).as_posix(): p.read_bytes()
        for p in (folder / "runs").rglob("*")
        if p.is_file() and p.name != "images.json"
    }


@pytest.fixture
def filled(client, app, project, run):
    """Four photographs with depth and confidence in an ended run."""
    for i in range(1, 5):
        assert upload(client, project, run, i).status_code == 202
    app.state.drain(project)
    end(client, project, run)
    app.state.drain(project)
    return project, run


@pytest.fixture
def folder(app, filled):
    return app.state.store.get(filled[0]).path


# The list


def test_the_list_says_what_each_photograph_is(client, filled):
    pid, run = filled
    got = listed(client, pid)
    assert got["total"] == 4
    assert got["counts"] == {"all": 4, "rejected": 0, "held": 0, "damaged": 0}
    assert got["runs"] == [
        {
            "run_id": run,
            "label": "test",
            "photos": 4,
            "rejected": 0,
            "started_at": got["runs"][0]["started_at"],
        }
    ]
    first = got["photos"][0]
    assert first == {
        "run_id": run,
        "photo_id": "000001.png",
        "name": "000001.png",
        "taken": None,
        "width": 64,
        "height": 48,
        "raw": False,
        "bytes": len(png_bytes((7, 20, 30))),
        "flag": None,
        "held": None,
        "status": "unverified",
        "has_depth": True,
        "placed": None,
        "attention": None,
        "thumb": f"{API}/projects/{pid}/thumbs/{run}/000001.png",
        "thumb_large": f"{API}/projects/{pid}/thumbs/{run}/000001.png?size=512",
        "turn": 180,  # the fixture's identity pose, in an OpenCV z-up world
    }
    assert client.get(first["thumb"]).headers["content-type"] == "image/jpeg"


def fill_rows(app, pid, total=500):
    """Catalog rows with no files: two runs, every fifth rejected, every seventh held, every
    eleventh damaged."""
    project = app.state.store.get(pid)
    project.choose_workflow(DEFAULT_WORKFLOW)  # as any project with photographs has one
    a = project.create_run("capture_set", "phone", {})
    b = project.create_run("capture_set", "import", {"captured": {"from": "2026-12-03T10:00:00"}})
    photos, items = [], []
    for i in range(total):
        run, name = (a if i % 2 == 0 else b), f"{i:06d}.jpeg"
        held = {"held": "preview_error"} if i % 7 == 0 else {}
        photos.append(
            (run, name, i, f"{i:064x}", "cr2" if i % 2 else "jpeg", 64, 48,
             json.dumps({"file": f"images/{name}"} | held), f"DSC_{total - i:05d}.JPG",
             f"2026-01-01T{i // 3600:02d}:{i // 60 % 60:02d}:{i % 60:02d}Z", 1000 + i,
             "rejected" if i % 5 == 0 else None)
        )  # fmt: skip
        items.append(("run", run, name, "image", "mismatch" if i % 11 == 0 else "verified", "t"))
    with project.db() as conn:
        conn.executemany(
            "insert into photos (run, id, idx, sha256, format, width, height, record, name, taken,"
            " bytes, flag) values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            photos,
        )
        conn.executemany(
            "insert into inventory (scope, scope_id, item_id, role, status, at)"
            " values (?, ?, ?, ?, ?, ?)",
            items,
        )
    return a, b


@contextmanager
def counted(monkeypatch):
    """The database's work, whatever the machine's load: [statements, thousands of the engine's
    instructions] of every catalog connection opened meanwhile."""
    work = [0, 0]
    real = Project.db

    def said(_):
        work[0] += 1

    def ticked():
        work[1] += 1

    @contextmanager
    def db(self, *args, **kw):
        with real(self, *args, **kw) as conn:
            conn.set_trace_callback(said)
            conn.set_progress_handler(ticked, 1000)
            yield conn

    with monkeypatch.context() as patch:
        patch.setattr(Project, "db", db)
        yield work


def test_every_filter_and_page_over_500_rows_is_quick(client, app, project, monkeypatch):
    a, b = fill_rows(app, project)
    larger = client.post(f"{API}/projects", json={"name": "Larger"}).json()["id"]
    fill_rows(app, larger, total=2000)
    spent = {}
    for pid in (project, larger):
        with counted(monkeypatch) as work:
            listed(client, pid, status="mismatch")
            listed(client, pid, q="dsc_0001")
        spent[pid] = work
    (statements, ticks), (more_statements, more_ticks) = spent[project], spent[larger]
    # No statement per row: four times the rows ask the same number of questions.
    assert more_statements == statements, spent
    # And every row is found by an index: linear work is four times as much, a scan of one
    # table per row of another sixteen.
    assert more_ticks < 8 * ticks, spent
    got = listed(client, project)
    assert got["total"] == 500 and len(got["photos"]) == 200
    assert got["counts"] == {"all": 500, "rejected": 100, "held": 72, "damaged": 46}
    assert [(r["run_id"], r["label"], r["photos"], r["rejected"]) for r in got["runs"]] == [
        (a, "phone", 250, 50),
        (b, "Import, 3 Dec", 250, 50),
    ]
    assert listed(client, project, run=a)["total"] == 250
    assert listed(client, project, flag="rejected")["total"] == 100
    assert listed(client, project, flag="none")["total"] == 400
    assert listed(client, project, status="held")["total"] == 72
    assert listed(client, project, status="mismatch")["total"] == 46
    assert listed(client, project, status="verified")["total"] == 454
    assert listed(client, project, q="dsc_0050")["total"] == 1
    assert listed(client, project, q="dsc_0001")["total"] == 10
    assert listed(client, project, run=a, flag="rejected", status="held", q="dsc")["total"] == 8
    pages = [listed(client, project, offset=o, limit=200)["photos"] for o in (0, 200, 400, 600)]
    assert [len(p) for p in pages] == [200, 200, 100, 0]
    assert len({(r["run_id"], r["photo_id"]) for page in pages for r in page}) == 500
    assert pages[0][0]["photo_id"] == "000000.jpeg" and pages[0][1]["raw"] is True
    by_name = listed(client, project, sort="name", limit=2)["photos"]
    assert [p["name"] for p in by_name] == ["DSC_00001.JPG", "DSC_00002.JPG"]
    by_run = listed(client, project, sort="run", offset=249, limit=2)["photos"]
    assert [p["run_id"] for p in by_run] == [a, b]


@pytest.mark.parametrize(
    "params",
    [{"limit": 1001}, {"limit": 0}, {"offset": -1}, {"sort": "size"}, {"flag": "kept"},
     {"status": "bad"}],
)  # fmt: skip
def test_a_list_parameter_out_of_range_is_refused(client, project, params):
    assert client.get(f"{API}/projects/{project}/photos", params=params).status_code == 422


def test_an_older_import_gets_its_capture_time_after_the_list_answered(client, app, project):
    held = app.state.store.get(project)
    run = held.create_run("capture_set", "import", {})
    exif = Image.Exif()
    exif.get_ifd(0x8769)[36867] = "2025:06:07 08:09:10"
    buf = io.BytesIO()
    Image.new("RGB", (8, 6)).save(buf, "JPEG", exif=exif)
    held.store_photo(run, 1, "jpeg", buf.getvalue(), "a" * 64, {"source_name": "a.jpg"}, 8, 6)
    with held.db() as conn:
        conn.execute("update photos set taken = null, bytes = null")
    listed(client, project)
    for _ in range(100):
        got = listed(client, project)["photos"][0]
        if got["taken"]:
            break
        time.sleep(0.05)
    assert (got["taken"], got["bytes"]) == ("2025-06-07T08:09:10", len(buf.getvalue()))


def test_an_import_records_capture_time_name_and_size(client, app, project, tmp_path):
    card = tmp_path / "card"
    card.mkdir()
    exif = Image.Exif()
    exif.get_ifd(0x8769)[36867] = "2025:06:07 08:09:10"
    Image.new("RGB", (8, 6)).save(card / "DSC_9.jpg", "JPEG", exif=exif)
    run = client.post(f"{API}/projects/{project}/import", json={"folder": str(card)}).json()
    held = app.state.store.get(project)
    for _ in range(200):
        if held.run(run["run_id"])["ended_at"]:
            break
        time.sleep(0.05)
    got = listed(client, project)["photos"][0]
    assert (got["name"], got["taken"]) == ("DSC_9.jpg", "2025-06-07T08:09:10")
    assert got["bytes"] == (card / "DSC_9.jpg").stat().st_size and got["status"] == "verified"


def test_one_photograph_in_full(client, filled):
    pid, run = filled
    got = client.get(f"{API}/projects/{pid}/photos/{run}/000002.png").json()
    assert got["info"]["format"] == "PNG" and got["info"]["megapixels"] == 0.0 and got["has_depth"]
    assert "format" not in got and "megapixels" not in got
    assert got["name"] == "000002.png" and got["thumb"].endswith(f"{run}/000002.png")
    assert {i["role"] for i in got["inventory"]} == {"image", "depth", "confidence"}
    assert all(i["sha256"] and i["bytes"] and i["at"] for i in got["inventory"])
    assert got["preview"] == {"state": "placed", "reason": None}
    assert client.get(f"{API}/projects/{pid}/photos/{run}/000009.png").status_code == 404


def test_the_numbers_beside_the_filters_follow_the_run_and_the_search(client, app, project):
    a, _ = fill_rows(app, project)
    whole = {"all": 500, "rejected": 100, "picks": 400, "attention": 111}
    assert listed(client, project)["filtered"] == whole
    one_run = listed(client, project, run=a, flag="rejected", status="held")
    assert one_run["filtered"] == {"all": 250, "rejected": 50, "picks": 200, "attention": 55}
    assert one_run["counts"]["all"] == 500
    assert listed(client, project, q="dsc_0001")["filtered"]["all"] == 10


def test_needs_attention_covers_held_and_any_damaged_file(client, app, filled):
    pid, run = filled
    held = app.state.store.get(pid)
    held.hold_photo(run, "000001.png", "preview_error")
    with held.db() as conn:
        sql = "update inventory set status = ? where item_id = ? and role = ?"
        conn.execute(sql, ("mismatch", "000002.png", "depth"))
        conn.execute(sql, ("missing", "000003.png", "confidence"))
        # What a phone's ledger could not match is on record under the phone's own number.
        inventory.add(conn, "run", run, [inventory.row("4", "depth", "mismatch", "0" * 64)])
    got = listed(client, pid, status="attention")
    assert [p["attention"] for p in got["photos"]] == [
        "held: preview error",
        "the depth map does not match",
        "the confidence map is missing",
        "the depth map does not match",
    ]
    assert got["total"] == got["filtered"]["attention"] == 4
    assert got["counts"]["damaged"] == 3
    assert [p["status"] for p in got["photos"]] == ["unverified"] * 4
    one = client.get(f"{API}/projects/{pid}/photos/{run}/000002.png").json()
    assert one["attention"] == "the depth map does not match"


def test_a_large_thumbnail_is_made_once_and_goes_with_its_photograph(client, project, run):
    buf = io.BytesIO()
    Image.new("RGB", (1200, 900), (90, 40, 10)).save(buf, "JPEG")
    meta = record(1)
    meta["intrinsics"] |= {"width": 1200, "height": 900}
    files = {"image": ("1.jpg", buf.getvalue(), "image/jpeg")}
    url = f"{API}/projects/{project}/runs/{run}/photos"
    assert client.post(url, files=files, data={"meta": json.dumps(meta)}).status_code == 202
    row = listed(client, project)["photos"][0]
    for address, side in ((row["thumb"], 192), (row["thumb_large"], 512)):
        got = client.get(address)
        assert got.status_code == 200
        assert max(Image.open(io.BytesIO(got.content)).size) == side
    assert client.get(row["thumb"] + "?size=4000").status_code == 422
    folder = client.app.state.store.get(project).path
    thumbs = folder / "recce" / "thumbs" / run
    assert len(list(thumbs.glob("*.jpg"))) == 2
    body = {"select": {}, "flag": "rejected"}
    client.patch(f"{API}/projects/{project}/photos", json=body)
    delete_rejected(client, project)
    assert list(thumbs.glob("*.jpg")) == []


def test_a_picture_chosen_from_a_photograph_is_not_overwritten(client, app, project):
    url = f"{API}/projects/{project}/thumbnail"
    chosen, snapshot = b"\xff\xd8chosen", b"\xff\xd8snapshot"

    def pinned():
        return client.get(f"{API}/projects/{project}").json()["picture_pinned"]

    assert client.put(url, content=snapshot).status_code == 200 and pinned() is False
    assert client.put(url, params={"pinned": True}, content=chosen).status_code == 200
    assert pinned() is True
    refused = client.put(url, content=snapshot)
    assert refused.status_code == 409 and client.get(url).content == chosen
    assert client.put(url, params={"pinned": True}, content=chosen).status_code == 200
    token = app.state.auth.pair(app.state.auth.start_pairing(), "phone")
    phone = {"Authorization": f"Bearer {token}"}
    assert client.delete(url, headers=phone).status_code == 403
    assert client.delete(url).status_code == 200 and pinned() is False
    assert client.get(url).status_code == 404
    assert client.put(url, content=snapshot).status_code == 200


# The flag


def test_flags_by_id_and_by_filter(client, app, filled):
    pid, run = filled
    got = flag(client, pid, run, 1, 2)
    assert got == {"changed": 2, "counts": {"all": 4, "rejected": 2, "held": 0, "damaged": 0}}
    assert flag(client, pid, run, 1)["changed"] == 0
    assert [p["flag"] for p in listed(client, pid)["photos"]] == ["rejected"] * 2 + [None] * 2
    detail = client.get(f"{API}/projects/{pid}").json()
    assert (detail["photo_count"], detail["rejected"], detail["runs"][0]["rejected"]) == (4, 2, 2)
    assert flag(client, pid, run, 1, 2, value=None)["counts"]["rejected"] == 0

    def select(value="rejected", **where):
        body = {"select": where, "flag": value}
        return client.patch(f"{API}/projects/{pid}/photos", json=body).json()

    assert select(q="000003")["changed"] == 1
    assert select(run=run, flag="none")["changed"] == 3
    assert select(None, flag="rejected")["changed"] == 4
    assert select(status="unverified")["changed"] == 4
    assert select(None)["counts"]["rejected"] == 0


def test_a_write_from_elsewhere_while_flagging_waits_its_turn(client, app, filled, monkeypatch):
    """The preview saving its result between the flag's read and its write answered 500,
    "database is locked"."""
    pid, _ = filled
    held = app.state.store.get(pid)
    other = threading.Thread(target=held.log, args=("meanwhile",))
    real = library._fold

    def fold(text):
        # Once, when the first stored name is read: inside the transaction.
        if str(text).endswith(".png") and other.ident is None:
            other.start()
            other.join(0.5)
        return real(text)

    monkeypatch.setattr(library, "_fold", fold)
    body = {"select": {"q": "0000"}, "flag": "rejected"}
    got = client.patch(f"{API}/projects/{pid}/photos", json=body)
    other.join(10)
    assert got.status_code == 200 and got.json()["changed"] == 4


def test_an_unknown_photograph_changes_nothing_and_is_named(client, filled):
    pid, run = filled
    body = {"photos": [ref(run, 1), ref(run, 8), ref(run, 9)], "flag": "rejected"}
    got = client.patch(f"{API}/projects/{pid}/photos", json=body)
    assert got.status_code == 404 and "000008.png" in got.json()["detail"]
    assert listed(client, pid)["counts"]["rejected"] == 0


@pytest.mark.parametrize(
    "body",
    [
        {"flag": "rejected"},
        {"photos": [], "select": {}, "flag": "rejected"},
        {"photos": []},
        {"select": {"folder": "x"}, "flag": "rejected"},
        {"photos": [], "flag": "picked"},
        {"photos": [{"run_id": "r", "photo_id": "p"}] * 50_001, "flag": None},
    ],
)
def test_a_flag_request_that_says_nothing_clear_is_refused(client, project, body):
    assert client.patch(f"{API}/projects/{project}/photos", json=body).status_code == 422


def test_a_flag_change_marks_the_preview_stale_and_a_rebuilt_one_leaves_it_out(
    client, app, filled, tmp_path
):
    pid, run = filled
    assert client.get(f"{API}/projects/{pid}").json()["preview_stale"] is False
    flag(client, pid, run, 2)
    assert client.get(f"{API}/projects/{pid}").json()["preview_stale"] is True
    again = make_app(tmp_path)
    with TestClient(again, headers=AUTH) as c:
        added = new_run(c, pid)
        upload(c, pid, added, 1, color=(1, 2, 3))
        again.state.drain(pid)
        fed = {(m.run_id, m.photo_id) for m in again.state.sessions[-1].metas}
        assert fed == {(run, f"{i:06d}.png") for i in (1, 3, 4)} | {(added, "000001.png")}
        assert c.get(f"{API}/projects/{pid}").json()["preview_stale"] is False
        flag(c, pid, run, 2, value=None)
        assert c.get(f"{API}/projects/{pid}").json()["preview_stale"] is True


# The full pass


def test_a_full_pass_leaves_the_rejected_out_and_half_rejected_still_runs(tmp_path):
    fake = FakeServer()
    app = make_app(tmp_path, server_client_factory=fake.client, poll_interval_s=0.01)
    with TestClient(app, headers=AUTH) as client:
        pid = client.post(f"{API}/projects", json={"name": "Cull"}).json()["id"]
        run = new_run(client, pid)
        for i in range(1, 5):
            upload(client, pid, run, i)
        end(client, pid, run)
        flag(client, pid, run, 1, 2)
        job = start(client, pid)
        found = wait_for(client, pid, job)
        assert found["state"] == "done", found["error"]
        inputs = fake.jobs[0]["inputs"]
        assert [e["photo_id"] for e in inputs["working_images"]] == ["000003.png", "000004.png"]
        assert inputs["omitted"] == [
            {"id": f"{run}/{i:06d}.png", "reason": "rejected by the person"} for i in (1, 2)
        ]
        made = json.loads(fake.blobs[inputs["preview"]])["inputs"]
        assert made["omitted"] == inputs["omitted"]
        kept = client.get(f"{API}/projects/{pid}/jobs/{job}/inventory").json()["items"]
        out = [i for i in kept if i["status"] == "omitted"]
        assert [i["reason"] for i in out] == ["rejected by the person"] * 2
        flag(client, pid, run, 3, 4)
        refused = client.post(f"{API}/projects/{pid}/full-pass", json={})
        assert refused.status_code == 409 and "rejected" in refused.json()["detail"]


# The trash


def test_delete_rejected_moves_the_files_and_rows_and_restore_brings_them_back(
    client, app, filled, folder
):
    pid, run = filled
    before = files_of(folder)
    client.get(listed(client, pid)["photos"][0]["thumb"])
    flag(client, pid, run, 1, 3)
    got = delete_rejected(client, pid).json()
    batch = got["trash"].rsplit("/", 1)[1]
    assert got["deleted"] == 2 and got["trash"] == f".trash/photos/{batch}" and got["bytes"] > 0
    assert {p["photo_id"] for p in listed(client, pid)["photos"]} == {"000002.png", "000004.png"}
    assert len(files_of(folder)) == len(before) - 6
    binned = folder / got["trash"] / run
    assert (binned / "images" / "000001.png").read_bytes() == before[
        f"runs/{run}/images/000001.png"
    ]
    assert list((binned / "thumbs").iterdir())
    assert not (folder / "recce" / "thumbs" / run / "000001.jpg").exists()
    record_file = json.loads((folder / "runs" / run / "images.json").read_text())
    assert [r["index"] for r in record_file["images"]] == [2, 4]
    detail = client.get(f"{API}/projects/{pid}").json()
    assert (detail["photo_count"], detail["rejected"], detail["preview_stale"]) == (2, 0, True)
    with app.state.store.get(pid).db() as conn:
        rows = conn.execute("select status, reason from inventory where scope = 'cull'").fetchall()
    assert [tuple(r) for r in rows] == [("dropped", "deleted by the person")] * 6
    assert trash(client, pid) == [
        {"id": batch, "at": trash(client, pid)[0]["at"], "photos": 2, "bytes": got["bytes"]}
    ]

    back = client.post(f"{API}/projects/{pid}/trash/{batch}/restore").json()
    assert back == {"restored": 2, "skipped": 0}
    assert files_of(folder) == before and trash(client, pid) == []
    found = listed(client, pid)
    assert [p["flag"] for p in found["photos"]] == ["rejected", None, "rejected", None]
    assert found["photos"][0]["status"] == "unverified"
    with app.state.store.get(pid).db() as conn:
        assert (
            conn.execute("select count(*) from inventory where scope = 'cull'").fetchone()[0] == 0
        )
        assert conn.execute("select count(*) from priors").fetchone()[0] == 4


def test_delete_rejected_of_one_run_and_of_nothing(client, filled):
    pid, run = filled
    assert delete_rejected(client, pid).json() == {"deleted": 0, "bytes": 0, "trash": None}
    other = new_run(client, pid)
    upload(client, pid, other, 1, color=(9, 9, 9))
    flag(client, pid, run, 1)
    flag(client, pid, other, 1)
    assert delete_rejected(client, pid, run=other).json()["deleted"] == 1
    assert listed(client, pid)["total"] == 4
    assert delete_rejected(client, pid, run="run-nope").status_code == 404
    assert delete_rejected(client, pid, runs=other).status_code == 422


def test_a_restore_skips_what_is_back_and_renumbers_a_taken_name(client, filled, folder):
    pid, run = filled
    flag(client, pid, run, 1, 2)
    batch = delete_rejected(client, pid).json()["trash"].rsplit("/", 1)[1]
    other = new_run(client, pid)
    assert upload(client, pid, other, 1, color=(7, 20, 30)).status_code == 202  # 1 again
    got = client.post(f"{API}/projects/{pid}/trash/{batch}/restore").json()
    assert got == {"restored": 1, "skipped": 1}
    assert [b["photos"] for b in trash(client, pid)] == [1]
    assert (folder / ".trash" / "photos" / batch / run / "images" / "000001.png").is_file()

    # A new photograph under the number of the one in the trash.
    flag(client, pid, run, 4)
    second = delete_rejected(client, pid, run=run).json()["trash"].rsplit("/", 1)[1]
    held = store_mod.Project(folder)
    held.store_photo(run, 4, "png", png_bytes((1, 1, 1)), "f" * 64, record(4), 64, 48)
    back = client.post(f"{API}/projects/{pid}/trash/{second}/restore").json()
    assert back == {"restored": 2, "skipped": 0}
    ids = [p["photo_id"] for p in listed(client, pid, run=run)["photos"]]
    assert len(ids) == len(set(ids)) and "000005.png" in ids
    assert (folder / "runs" / run / "depth" / "000005.png").is_file()


def test_a_deleted_number_is_not_given_out_again(client, filled):
    pid, _ = filled
    other = new_run(client, pid)
    upload(client, pid, other, 1, color=(9, 9, 9))
    flag(client, pid, other, 1)
    delete_rejected(client, pid)
    meta = record(1)
    del meta["index"]
    got = upload(client, pid, other, 2, color=(8, 8, 8), meta=meta).json()
    assert got["photo_id"] == "000002.png"


def test_a_batch_removed_for_good_says_what_it_freed(client, filled, folder):
    pid, run = filled
    flag(client, pid, run, 1)
    got = delete_rejected(client, pid).json()
    batch = got["trash"].rsplit("/", 1)[1]
    freed = client.delete(f"{API}/projects/{pid}/trash/{batch}").json()
    assert freed["bytes"] >= got["bytes"] and not (folder / got["trash"]).exists()
    assert trash(client, pid) == []
    for path in (f"trash/{batch}", "trash/.hidden", "trash/nope"):
        assert client.delete(f"{API}/projects/{pid}/{path}").status_code in (404, 405)
    assert client.post(f"{API}/projects/{pid}/trash/{batch}/restore").status_code == 404


def test_a_whole_run_to_the_trash_and_back(client, app, filled, folder):
    pid, run = filled
    before = files_of(folder)
    got = client.delete(f"{API}/projects/{pid}/runs/{run}")
    assert got.status_code == 200, got.text
    assert got.json()["deleted"] == 4 and not (folder / "runs" / run).exists()
    assert listed(client, pid)["total"] == 0 and listed(client, pid)["runs"] == []
    batch = got.json()["trash"].rsplit("/", 1)[1]
    back = client.post(f"{API}/projects/{pid}/trash/{batch}/restore").json()
    assert back == {"restored": 4, "skipped": 0}
    assert files_of(folder) == before
    found = listed(client, pid)
    assert [r["photos"] for r in found["runs"]] == [4] and found["counts"]["rejected"] == 4
    assert client.get(f"{API}/projects/{pid}/runs/{run}/inventory").json()["declared"] == 12
    assert client.delete(f"{API}/projects/{pid}/runs/run-nope").status_code == 404


def test_an_open_run_is_not_deleted(client, project, run):
    upload(client, project, run, 1)
    got = client.delete(f"{API}/projects/{project}/runs/{run}")
    assert got.status_code == 409 and listed(client, project)["total"] == 1


@pytest.mark.parametrize("what", ["import", "full pass"])
def test_nothing_is_moved_while_an_import_or_a_pass_runs(client, app, filled, what):
    pid, run = filled
    flag(client, pid, run, 1)
    held = app.state.store.get(pid)
    lock = app.state.runtime(held).import_lock
    if what == "import":
        lock.acquire()
    else:
        job = held.create_job("full_pass", "http://s")
    for got in (delete_rejected(client, pid), client.delete(f"{API}/projects/{pid}/runs/{run}")):
        assert got.status_code == 409 and what in got.json()["detail"]
    assert listed(client, pid)["total"] == 4
    if what == "import":
        lock.release()
    else:
        held.update_job(job, "done", 1.0)
    assert delete_rejected(client, pid).status_code == 200


def test_a_phone_may_list_and_read_but_change_nothing(client, app, filled):
    pid, run = filled
    token = app.state.auth.pair(app.state.auth.start_pairing(), "phone")
    phone = {"Authorization": f"Bearer {token}"}
    one = f"{API}/projects/{pid}/photos/{run}/000001.png"
    for path in (f"{API}/projects/{pid}/photos", one):
        assert client.get(path, headers=phone).status_code == 200
    body = {"select": {}, "flag": "rejected"}
    refused = [
        client.patch(f"{API}/projects/{pid}/photos", json=body, headers=phone),
        client.post(f"{API}/projects/{pid}/photos/delete-rejected", headers=phone),
        client.get(f"{API}/projects/{pid}/trash", headers=phone),
        client.post(f"{API}/projects/{pid}/trash/x/restore", headers=phone),
        client.delete(f"{API}/projects/{pid}/trash/x", headers=phone),
    ]
    assert [r.status_code for r in refused] == [403] * 5
    # A phone may drop a run of its own that is empty, and no other.
    assert client.delete(f"{API}/projects/{pid}/runs/{run}", headers=phone).status_code == 409
    assert listed(client, pid)["counts"]["rejected"] == 0
    assert auth_mod.ROUTES[("PATCH", "/api/v1/projects/{project_id}/photos")] == "owner"


def test_a_run_ends_after_a_photograph_of_it_was_deleted(client, project, run):
    """The phone still lists it: it arrived, so it is not asked for again."""
    sent = {}
    for i in (1, 2):
        upload(client, project, run, i, depth=False)
        data = png_bytes((i * 7 % 255, 20, 30))
        sent[i] = hashlib.sha256(data).hexdigest()
    flag(client, project, run, 1)
    delete_rejected(client, project)
    items = [{"id": str(i), "role": "image", "sha256": s, "bytes": 1} for i, s in sent.items()]
    url = f"{API}/projects/{project}/runs/{run}/end"
    got = client.post(url, json={"manifest": {"items": items}})
    assert got.status_code == 200, got.text
    assert [i["status"] for i in got.json()["inventory"]["items"]] == ["dropped", "verified"]


def test_a_run_ended_by_hashes_does_not_ask_for_a_deleted_photograph(client, project, run):
    hashes = [upload(client, project, run, i).json()["sha256"] for i in (1, 2)]
    flag(client, project, run, 1)
    delete_rejected(client, project)
    url = f"{API}/projects/{project}/runs/{run}/end"
    assert client.post(url, json={"manifest": {"sha256": hashes}}).status_code == 200


def test_a_rejected_photograph_sent_again_stays_rejected(client, project, run):
    upload(client, project, run, 1)
    flag(client, project, run, 1)
    assert upload(client, project, run, 1).json()["status"] == "duplicate"
    assert [p["flag"] for p in listed(client, project)["photos"]] == ["rejected"]


def test_a_culled_photograph_sent_again_is_held_not_stored_again(client, project, run):
    """A phone that never heard the answer sends it again: it is in the trash, not new."""
    first = upload(client, project, run, 1).json()
    upload(client, project, run, 2)
    flag(client, project, run, 1)
    batch = delete_rejected(client, project).json()["trash"].rsplit("/", 1)[1]
    again = upload(client, project, run, 1)
    assert again.status_code == 202, again.text
    assert again.json()["status"] == "duplicate"
    assert (again.json()["photo_id"], again.json()["sha256"]) == ("000001.png", first["sha256"])
    assert [p["photo_id"] for p in listed(client, project)["photos"]] == ["000002.png"]
    back = client.post(f"{API}/projects/{project}/trash/{batch}/restore").json()
    assert back == {"restored": 1, "skipped": 0}
    assert listed(client, project)["counts"]["rejected"] == 1


# A move that was cut off


class CutError(Exception):
    pass


def reopen(app, pid):
    store_mod._migrated.clear()  # a fresh process
    return app.state.store.get(pid)


@pytest.mark.parametrize("where", ["listed, nothing moved", "moved, rows not yet removed"])
def test_a_delete_cut_off_is_finished_at_the_next_open(
    client, app, filled, folder, monkeypatch, where
):
    pid, run = filled
    before = files_of(folder)
    flag(client, pid, run, 1, 2)
    held = app.state.store.get(pid)
    real = library._move

    def cut(moves):
        if where == "moved, rows not yet removed":
            real(moves)
        raise CutError

    monkeypatch.setattr(library, "_move", cut)
    with pytest.raises(CutError):
        library.delete_rejected(held)
    monkeypatch.undo()
    assert held.photo_count() == 4
    there = (folder / "runs" / run / "images" / "000001.png").is_file()
    assert there == (where == "listed, nothing moved")
    project = reopen(app, pid)
    assert [p["id"] for p in project.photos()] == ["000003.png", "000004.png"]
    assert not (folder / "runs" / run / "images" / "000001.png").exists()
    batch = trash(client, pid)[0]
    assert batch["photos"] == 2
    got = client.post(f"{API}/projects/{pid}/trash/{batch['id']}/restore").json()
    assert got == {"restored": 2, "skipped": 0} and files_of(folder) == before


@pytest.mark.parametrize("where", ["listed, nothing moved", "moved, rows not yet added"])
def test_a_restore_cut_off_is_finished_at_the_next_open(
    client, app, filled, folder, monkeypatch, where
):
    pid, run = filled
    before = files_of(folder)
    got = client.delete(f"{API}/projects/{pid}/runs/{run}").json()
    batch = got["trash"].rsplit("/", 1)[1]
    real = library._move

    def cut(moves):
        if where == "moved, rows not yet added":
            real(moves)
        raise CutError

    monkeypatch.setattr(library, "_move", cut)
    with pytest.raises(CutError):
        library.restore(app.state.store.get(pid), batch)
    monkeypatch.undo()
    project = reopen(app, pid)
    assert len(project.photos(run)) == 4 and files_of(folder) == before
    assert trash(client, pid) == []


def test_an_export_leaves_the_trash_behind_and_an_archive_cannot_bring_one(
    client, app, filled, tmp_path
):
    pid, run = filled
    flag(client, pid, run, 1)
    delete_rejected(client, pid)
    store = app.state.store
    out = store.export(pid, tmp_path / "out.zip")
    with zipfile.ZipFile(out) as z:
        assert not [n for n in z.namelist() if ".trash" in n]
        top = z.namelist()[0].split("/")[0]
    with zipfile.ZipFile(out, "a") as z:
        z.writestr(f"{top}/.trash/photos/x/batch.json", "{}")
    imported = store.import_archive(out)
    assert not (imported.path / ".trash").exists() and imported.photo_count() == 3
