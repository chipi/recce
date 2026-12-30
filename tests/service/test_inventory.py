"""What arrived whole, hop by hop, at the Studio's HTTP boundary (RFC-0022 sections 2 to 4)."""

import hashlib
import json

import httpx
import pytest
from fastapi.testclient import TestClient
from svc_helpers import AUTH, HEADER, depth_png, make_app, png_bytes, record, upload
from test_fullpass import DATASHEET, FakeServer, start, wait_for

from recon import cli
from recon.project import inventory as inventory_mod
from recon.project import store as store_mod
from recon.service import fullpass

API = "/api/v1"


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def new_project(client, name="Room") -> str:
    return client.post(f"{API}/projects", json={"name": name}).json()["id"]


def new_run(client, pid) -> str:
    made = client.post(f"{API}/projects/{pid}/runs", json={"manifest": HEADER})
    assert made.status_code == 200, made.text
    return made.json()["run_id"]


def photo(i: int, **declared):
    """One photograph's parts and the items a phone's ledger holds for them."""
    parts = {
        "image": png_bytes((i * 7 % 255, 20, 30)),
        "depth": depth_png(1000 + i),
        "confidence": depth_png(2),
    }
    hashes = {"sha256": sha(parts["image"]), "bytes": len(parts["image"])}
    for role in ("depth", "confidence"):
        hashes |= {f"{role}_sha256": sha(parts[role]), f"{role}_bytes": len(parts[role])}
    meta = record(i) | hashes | declared
    items = [
        {"id": str(i), "role": role, "bytes": len(data), "sha256": sha(data)}
        for role, data in parts.items()
    ]
    return parts, meta, items


def send(client, pid, run, parts, meta):
    files = {role: (f"{role}.png", data, "image/png") for role, data in parts.items()}
    return client.post(
        f"{API}/projects/{pid}/runs/{run}/photos",
        files=files,
        data={"meta": json.dumps(meta)},
    )


def end(client, pid, run, items):
    body = {"manifest": {"items": items}, "cameras": {}}
    return client.post(f"{API}/projects/{pid}/runs/{run}/end", json=body)


def inventory(client, pid, run, **params):
    got = client.get(f"{API}/projects/{pid}/runs/{run}/inventory", params=params)
    assert got.status_code == 200, got.text
    return got.json()


# I3, I4: every file of a photograph is verified


def test_a_wrong_depth_hash_stores_nothing_of_the_photograph(client, project, run, app):
    parts, meta, _ = photo(1, depth_sha256="0" * 64)
    got = send(client, project, run, parts, meta)
    assert got.status_code == 422, got.text
    detail = got.json()["detail"]
    assert detail["code"] == "hash_mismatch" and detail["role"] == "depth"
    assert detail["expected"] == "0" * 64 and detail["got"] == sha(parts["depth"])
    held = app.state.store.get(project)
    assert held.photos(run) == []
    assert not list(held.run_dir(run).rglob("*.png"))
    assert [i["status"] for i in inventory(client, project, run)["items"]] == ["mismatch"]


def test_each_file_is_answered_with_the_studios_hash_and_a_status(client, project, run, app):
    parts, meta, _ = photo(1)
    got = send(client, project, run, parts, meta)
    assert got.status_code == 202, got.text
    body = got.json()
    assert body["status"] == "verified" and body["photo_id"] == "000001.png"
    assert body["sha256"] == sha(parts["image"])
    assert body["files"] == [
        {"role": r, "bytes": len(d), "sha256": sha(d), "status": "verified"}
        for r, d in parts.items()
    ]
    kept = app.state.store.get(project).photos(run)[0]["record"]
    assert kept["depth_sha256"] == sha(parts["depth"])
    assert kept["confidence_bytes"] == len(parts["confidence"])
    again = send(client, project, run, parts, meta).json()
    assert again["status"] == "duplicate"
    assert [f["status"] for f in again["files"]] == ["duplicate"] * 3


def test_an_older_phone_is_answered_unverified_for_what_it_did_not_declare(client, project, run):
    got = upload(client, project, run, 1).json()
    assert [f["status"] for f in got["files"]] == ["unverified"] * 3
    assert got["status"] == "unverified"


def test_a_photograph_is_as_verified_as_its_weakest_file(client, project, run):
    parts, meta, _ = photo(1)
    assert send(client, project, run, parts, meta).json()["status"] == "verified"
    parts, meta, _ = photo(2)
    del meta["depth_sha256"]
    assert send(client, project, run, parts, meta).json()["status"] == "unverified"


def test_a_refused_photograph_is_on_record_with_its_reason(client, project, run):
    got = client.post(
        f"{API}/projects/{project}/runs/{run}/photos",
        files={"image": ("x.png", b"not a photograph", "image/png")},
        data={"meta": json.dumps(record(4))},
    )
    assert got.status_code == 422
    (item,) = inventory(client, project, run)["items"]
    assert item["status"] == "rejected" and "HEIC" in item["reason"]


# I2: the end of a run is reconciled against the phone's own list


def test_an_end_naming_an_item_never_sent_keeps_the_run_open(client, project, run, app):
    one, two = photo(1), photo(2)
    assert send(client, project, run, one[0], one[1]).status_code == 202
    ledger = one[2] + two[2]
    got = end(client, project, run, ledger)
    assert got.status_code == 409, got.text
    detail = got.json()["detail"]
    assert detail["code"] == "incomplete"
    missing = {(m["id"], m["role"]) for m in detail["missing"]}
    # The confidence map's bytes are those the first photograph already brought.
    assert missing == {("2", "image"), ("2", "depth")}
    assert detail["mismatch"] == [] and detail["unexpected"] == []
    assert app.state.store.get(project).run(run)["ended_at"] is None
    assert send(client, project, run, two[0], two[1]).status_code == 202
    got = end(client, project, run, ledger)
    assert got.status_code == 200, got.text
    found = got.json()["inventory"]
    assert (found["declared"], found["received"], found["verified"]) == (6, 6, 6)
    assert app.state.store.get(project).run(run)["ended_at"]
    again = end(client, project, run, [])
    assert again.status_code == 200 and again.json()["inventory"] == found
    assert inventory(client, project, run, items="false")["missing"] == 0


def test_what_the_phone_dropped_and_the_studio_refused_do_not_hold_the_run(client, project, run):
    one = photo(1)
    assert send(client, project, run, one[0], one[1]).status_code == 202
    bad = b"not a photograph"
    client.post(
        f"{API}/projects/{project}/runs/{run}/photos",
        files={"image": ("x.png", bad, "image/png")},
        data={"meta": json.dumps(record(2))},
    )
    ledger = one[2] + [
        {"id": "2", "role": "image", "bytes": len(bad), "sha256": sha(bad)},
        {"id": "3", "role": "image", "status": "dropped", "reason": "cancelled"},
    ]
    got = end(client, project, run, ledger)
    assert got.status_code == 200, got.text
    by_id = {(i["id"], i["role"]): i for i in got.json()["inventory"]["items"]}
    assert by_id["2", "image"]["status"] == "rejected"
    assert by_id["3", "image"]["status"] == "dropped"


def test_an_item_held_with_other_bytes_is_a_mismatch(client, project, run):
    one = photo(1)
    assert send(client, project, run, one[0], one[1]).status_code == 202
    ledger = [{**one[2][0], "sha256": "1" * 64}]
    got = end(client, project, run, ledger)
    assert got.status_code == 409
    assert got.json()["detail"]["mismatch"] == [{"id": "1", "role": "image"}]
    assert {u["role"] for u in got.json()["detail"]["unexpected"]} == {
        "image", "depth", "confidence"
    }  # fmt: skip


# I5: staged uploads


def begin(client, pid, files: dict[int, bytes]):
    items = [{"index": i, "name": f"{i}.png", "bytes": len(d)} for i, d in files.items()]
    got = client.post(f"{API}/projects/{pid}/uploads", json={"items": items})
    assert got.status_code == 200, got.text
    return got.json()["run_id"]


def put(client, pid, upl, index, data, **form):
    return client.post(
        f"{API}/projects/{pid}/uploads/{upl}/files",
        files={"file": (f"{index}.png", data, "image/png")},
        data={"index": str(index), **form},
    )


def finish(client, pid, upl):
    return client.post(f"{API}/projects/{pid}/uploads/{upl}/finish")


def test_a_damaged_or_truncated_staged_file_does_not_count_as_arrived(client, project):
    files = {1: png_bytes((1, 1, 1)), 2: png_bytes((2, 2, 2))}
    upl = begin(client, project, files)
    wrong = put(client, project, upl, 1, files[1], sha256="0" * 64)
    assert wrong.status_code == 422, wrong.text
    assert wrong.json()["detail"]["code"] == "hash_mismatch"
    short = put(client, project, upl, 2, files[2][:-7])
    assert short.status_code == 422
    assert short.json()["detail"]["code"] == "size_mismatch"
    got = finish(client, project, upl)
    assert got.status_code == 409 and got.json()["detail"]["missing"] == 2
    ok = put(client, project, upl, 1, files[1], sha256=sha(files[1]))
    assert ok.json()["status"] == "verified"
    assert put(client, project, upl, 1, files[1]).json()["status"] == "duplicate"
    assert put(client, project, upl, 2, files[2]).json()["status"] == "unverified"
    done = finish(client, project, upl)
    assert done.status_code == 200, done.text
    assert [(i["index"], i["name"], i["status"]) for i in done.json()["items"]] == [
        (1, "1.png", "verified"),
        (2, "2.png", "unverified"),
    ]


def test_a_repeated_finish_gives_the_same_answer_even_after_a_restart(tmp_path):
    files = {1: png_bytes((1, 1, 1))}
    with TestClient(make_app(tmp_path), headers=AUTH) as c:
        pid = new_project(c)
        upl = begin(c, pid, files)
        put(c, pid, upl, 1, files[1])
        first = finish(c, pid, upl)
        assert first.status_code == 200
        assert finish(c, pid, upl).json() == first.json()
    with TestClient(make_app(tmp_path), headers=AUTH) as c:
        again = finish(c, pid, upl)
        assert again.status_code == 200, again.text
        assert again.json() == first.json()


# I6: a folder import reads its copies back


def imported(client, app, pid, folder):
    import time

    got = client.post(f"{API}/projects/{pid}/import", json={"folder": str(folder)})
    assert got.status_code == 200, got.text
    run = got.json()["run_id"]
    for _ in range(500):
        if app.state.store.get(pid).run(run)["ended_at"]:
            return run
        time.sleep(0.02)
    raise AssertionError("the import did not end")


def card(tmp_path):
    folder = tmp_path / "card"
    (folder / "a").mkdir(parents=True)
    (folder / "a" / "1.png").write_bytes(png_bytes((1, 1, 1)))
    (folder / "a" / "2.png").write_bytes(png_bytes((1, 1, 1)))
    (folder / "bad.png").write_bytes(b"nothing")
    return folder


def test_an_import_records_what_became_of_every_file(client, app, project, tmp_path):
    run = imported(client, app, project, card(tmp_path))
    found = inventory(client, project, run)
    assert found["scope"] == "import" and found["scope_id"] == run
    by_id = {i["id"]: i for i in found["items"]}
    assert by_id["000001.png"]["status"] == "verified"
    assert by_id["a/2.png"]["status"] == "duplicate"
    assert by_id["bad.png"]["status"] == "rejected" and by_id["bad.png"]["reason"]


def test_a_copy_that_reads_back_differently_is_not_counted_stored(
    client, app, project, tmp_path, monkeypatch
):
    real = store_mod.write_original
    monkeypatch.setattr(store_mod, "write_original", lambda path, data: real(path, data[:-1]))
    run = imported(client, app, project, card(tmp_path))
    held = app.state.store.get(project)
    assert held.photos(run) == []
    assert not list(held.run_dir(run).rglob("*.png"))
    assert held.run(run)["header"]["import"]["failed"] == 2
    statuses = [i["status"] for i in inventory(client, project, run)["items"]]
    assert statuses.count("mismatch") == 2


# I8: on disk before the answer


def test_an_original_is_flushed_before_the_studio_answers(client, project, run, monkeypatch):
    flushed, durable = [], []
    real_flush, real_db = store_mod.flush, store_mod.Project.db
    monkeypatch.setattr(store_mod, "flush", lambda p: flushed.append(p) or real_flush(p))

    def db(self, durable_commit=False):
        durable.append(durable_commit)
        return real_db(self, durable_commit)

    monkeypatch.setattr(store_mod.Project, "db", db)
    parts, meta, _ = photo(1)
    assert send(client, project, run, parts, meta).status_code == 202
    names = {f"{p.parent.name}/{p.name}".split(".")[1 if p.name.startswith(".") else 0]
             for p in flushed}  # fmt: skip
    folders = {p.name for p in flushed if p.is_dir()}
    assert {"images", "depth", "confidence", run} <= folders
    assert len([p for p in flushed if not p.is_dir()]) == 3, names
    assert True in durable


# I7, E: originals at rest


def test_verify_finds_a_file_changed_on_disk_and_one_deleted(client, project, run, app, capsys):
    for i in (1, 2):
        parts, meta, _ = photo(i)
        assert send(client, project, run, parts, meta).status_code == 202
    held = app.state.store.get(project)
    assert client.post(f"{API}/projects/{project}/verify").json() == {
        "checked": 6, "ok": 6, "mismatch": [], "missing": [], "unhashed": 0
    }  # fmt: skip
    assert cli.main(["verify", str(held.path)]) == 0
    changed = held.run_dir(run) / "images" / "000001.png"
    changed.write_bytes(png_bytes((250, 0, 0)))
    (held.run_dir(run) / "depth" / "000002.png").unlink()
    got = client.post(f"{API}/projects/{project}/verify").json()
    assert got["mismatch"] == [
        {"run": run, "id": "000001.png", "role": "image",
         "expected": sha(photo(1)[0]["image"]), "got": sha(png_bytes((250, 0, 0)))}
    ]  # fmt: skip
    assert got["missing"] == [{"run": run, "id": "000002.png", "role": "depth"}]
    by_key = {(i["id"], i["role"]): i["status"] for i in inventory(client, project, run)["items"]}
    assert by_key["000001.png", "image"] == "mismatch"
    assert by_key["000002.png", "depth"] == "missing"
    capsys.readouterr()
    assert cli.main(["verify", project, "--catalog", str(held.path.parent)]) == 1
    assert "000001.png" in capsys.readouterr().out


# I11, section 4: a full pass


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


def filled(client, n=3):
    pid = new_project(client)
    run = new_run(client, pid)
    for i in range(1, n + 1):
        parts, meta, _ = photo(i)
        assert send(client, pid, run, parts, meta).status_code == 202
    return pid, run


def job_inventory(client, pid, job):
    got = client.get(f"{API}/projects/{pid}/jobs/{job}/inventory")
    assert got.status_code == 200, got.text
    return got.json()


def test_a_full_pass_stops_before_sending_a_changed_original(fclient, fapp, fake):
    pid, run = filled(fclient)
    held = fapp.state.store.get(pid)
    (held.run_dir(run) / "images" / "000002.png").write_bytes(png_bytes((250, 0, 0)))
    job = wait_for(fclient, pid, start(fclient, pid))
    assert job["state"] == "failed" and "000002.png" in job["error"]
    assert fake.blobs == {} and fake.jobs == []
    (item,) = [i for i in job_inventory(fclient, pid, job["job_id"])["items"]]
    assert item["status"] == "mismatch"


def test_a_job_declares_its_inputs_and_keeps_an_inventory(fclient, fapp, fake):
    pid, run = filled(fclient)
    job = wait_for(fclient, pid, start(fclient, pid))
    assert job["state"] == "done", job
    inputs = fake.jobs[0]["inputs"]
    assert inputs["omitted"] == []
    items = {i["key"]: i for i in inputs["items"]}
    assert set(items) == {
        f"{prefix}/{run}/00000{i}.png"
        for prefix in ("depth", "confidence", "image")
        for i in (1, 2, 3)
    }
    one = items[f"image/{run}/000001.png"]
    assert one["role"] == "working" and one["source_sha256"] == sha(photo(1)[0]["image"])
    assert one["bytes"] == len(fake.blobs[one["sha256"]])
    assert items[f"depth/{run}/000001.png"]["role"] == "depth"
    said = json.loads(fake.blobs[inputs["preview"]])["inputs"]
    assert said["omitted"] == []
    assert said["photos"][0]["sha256"] == sha(photo(1)[0]["image"])
    assert said["photos"][0]["working_sha256"] == one["sha256"]
    found = job_inventory(fclient, pid, job["job_id"])
    assert found["scope"] == "job" and found["scope_id"] == job["job_id"]
    assert {i["role"] for i in found["items"]} == {"depth", "confidence", "working", "product"}
    assert next(i for i in found["items"] if i["role"] == "product")["status"] == "verified"


def test_an_unpreparable_photograph_is_omitted_and_said_so(fclient, fapp, fake, monkeypatch):
    monkeypatch.setattr(fullpass, "OMITTED_SHARE", 0.5)
    pid, run = filled(fclient)
    held = fapp.state.store.get(pid)
    (held.run_dir(run) / "images" / "000002.png").unlink()
    job = wait_for(fclient, pid, start(fclient, pid))
    assert job["state"] == "done", job
    inputs = fake.jobs[0]["inputs"]
    assert [o["id"] for o in inputs["omitted"]] == [f"{run}/000002.png"]
    assert not any("000002" in i["key"] for i in inputs["items"])
    found = job_inventory(fclient, pid, job["job_id"])
    assert found["omitted"] == 1
    notices = fclient.get(f"{API}/notifications").json()
    assert "1 of 3 photographs could not be prepared" in json.dumps(notices)


def test_too_many_omitted_stops_the_pass(fclient, fapp, fake):
    pid, run = filled(fclient)
    held = fapp.state.store.get(pid)
    for name in ("000002.png", "000003.png"):
        (held.run_dir(run) / "images" / name).unlink()
    job = wait_for(fclient, pid, start(fclient, pid))
    assert job["state"] == "failed" and "2 of 3 photographs" in job["error"]
    assert fake.jobs == []
    assert job_inventory(fclient, pid, job["job_id"])["omitted"] == 2


def test_one_unpreparable_photograph_never_stops_a_small_set(fclient, fapp, fake):
    pid, run = filled(fclient)
    (fapp.state.store.get(pid).run_dir(run) / "images" / "000002.png").unlink()
    job = wait_for(fclient, pid, start(fclient, pid))
    assert job["state"] == "done", job
    assert job_inventory(fclient, pid, job["job_id"])["omitted"] == 1


def test_a_product_the_datasheet_does_not_list_fails_the_job(fclient, fake, monkeypatch):
    lying = DATASHEET | {"products": [{"kind": "mesh", "sha256": "0" * 64}]}
    monkeypatch.setattr("test_fullpass.DATASHEET", lying)
    pid, _ = filled(fclient)
    job = wait_for(fclient, pid, start(fclient, pid))
    assert job["state"] == "failed" and "datasheet" in job["error"]
    assert fclient.get(f"{API}/projects/{pid}/datasheet").json()["kind"] == "preview"


def test_a_blob_the_server_holds_at_another_size_is_sent_again():
    held = {sha(b"photo"): b"ph"}

    def handle(request: httpx.Request) -> httpx.Response:
        key = request.url.path.rsplit("/", 1)[1]
        if request.method == "HEAD":
            return httpx.Response(200, headers={"content-length": str(len(held[key]))})
        held[key] = request.content
        return httpx.Response(201)

    client = httpx.Client(transport=httpx.MockTransport(handle), base_url="http://s/")
    fullpass.put_blob(client, b"photo")
    assert held[sha(b"photo")] == b"photo"


def test_the_real_server_takes_the_declared_items_and_answers_with_its_own(tmp_path):
    """Both ends as they are, not a stand-in: no warning about items, and every declared input
    comes back confirmed."""
    from recon.server import ServerConfig
    from recon.server import create_app as server_app

    server = server_app(ServerConfig(root=tmp_path / "server"))
    server.state.coordinator.add_token(sha(b"t"), "studio", "studio")
    app = make_app(tmp_path)
    with TestClient(app, headers=AUTH) as c:
        pid, _ = filled(c)
    project = app.state.store.get(pid)
    job_id = project.create_job("full_pass", "http://s")
    bearer = {"Authorization": "Bearer t"}
    with TestClient(server, base_url="http://s/server/v1/", headers=bearer) as remote:
        inputs = fullpass.job_inputs(project, remote, {}, lambda *a: None, job_id=job_id)
        body = {"kind": "full_pass", "inputs": inputs, "recipe": fullpass.RECIPE}
        posted = remote.post("jobs", json=body)
        assert posted.status_code == 200, posted.text
        assert not [w for w in posted.json().get("warnings", []) if "items" in w]
        fullpass._confirm_inputs(project, remote, posted.json()["job_id"], job_id)
    with project.db() as conn:
        found = inventory_mod.items(conn, ("job",), job_id)
    assert len(found) == 9 and {i["status"] for i in found} == {"verified"}


# Who may read and check


def test_a_phone_reads_an_inventory_and_may_not_verify(client, project, run, app):
    code = client.post(f"{API}/pairing/start").json()["code"]
    token = client.post(f"{API}/pair", json={"code": code, "client_name": "p"}).json()["token"]
    phone = {"Authorization": f"Bearer {token}"}
    base = f"{API}/projects/{project}"
    assert client.get(f"{base}/runs/{run}/inventory", headers=phone).status_code == 200
    assert client.post(f"{base}/verify", headers=phone).status_code == 403
    assert client.get(f"{base}/jobs/job-none/inventory", headers=phone).status_code == 404
