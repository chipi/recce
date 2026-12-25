"""How photographs and videos get in: a quit mid-import, files that cannot be read, originals
damaged later, decoders that crash, and what an upload's sender is told."""

import hashlib
import io
import os
import shutil
import socket
import threading
from collections import namedtuple
from pathlib import Path

import cv2
import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageFile
from svc_helpers import AUTH, make_app
from test_import import folder_of, jpeg_bytes, settle
from test_videos import write_video

from recon import limits, video
from recon.service import app as app_mod
from recon.service import importing, videos
from recon.stages import child, external

API = "/api/v1"


def shot(n: int) -> bytes:
    return jpeg_bytes((n * 30 % 255, 40, 90), size=(64, 48))


def begin(client, project, **body) -> str:
    base = f"{API}/projects/{project}/uploads"
    return f"{base}/{client.post(base, json=body).json()['run_id']}"


def send(client, url, name, data, route="files", **form):
    return client.post(f"{url}/{route}", files={"file": (name, data)}, data=form)


def upload(client, project, files, query="", route="files") -> dict:
    url = begin(client, project)
    for index, (name, data) in enumerate(files, 1):
        assert send(client, url, name, data, route, index=index).status_code == 200
    done = client.post(f"{url}/finish{query}")
    assert done.status_code == 200, done.text
    for run in done.json()["runs"]:
        settle(client, project, run["run_id"], timeout=60)
    return done.json()


def stored(app, project) -> set[str]:
    return {p["sha256"] for p in app.state.store.get(project).photos()}


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def rows_of(app, project, status: str) -> list:
    with app.state.store.get(project).db() as conn:
        return conn.execute("select * from inventory where status = ?", (status,)).fetchall()


def staged(app) -> list[Path]:
    return sorted((app.state.store.root / ".uploads").glob("upl-*"))


def left_over(client) -> list[dict]:
    return client.get(f"{API}/storage").json()["catalog"]["staging"]["items"]


def waited(predicate, timeout=20):
    pause = threading.Event()
    for _ in range(int(timeout / 0.02)):
        if predicate():
            return
        pause.wait(0.02)
    raise AssertionError("it did not happen")


# B1: a quit or a crash in the middle of an import


@pytest.fixture
def freeze(monkeypatch):
    """Stops an import for good after `after` photographs, as a killed Studio would: its thread
    never runs another line while the test looks."""
    release, frozen = threading.Event(), threading.Event()
    real = app_mod.store_upload
    before, stopped = set(threading.enumerate()), []

    def arm(after: int):
        count = [0]

        def store(*args, **kw):
            mine = threading.current_thread() not in before
            if mine and count[0] >= after and not release.is_set():
                stopped.append(threading.current_thread())
                frozen.set()
                release.wait(60)
                raise SystemExit
            count[0] += 1
            return real(*args, **kw)

        monkeypatch.setattr(app_mod, "store_upload", store)
        return frozen

    yield arm
    release.set()
    for thread in stopped:
        thread.join(10)


@pytest.mark.parametrize("after", [0, 2])
def test_an_uploads_import_that_broke_off_is_finished_at_the_next_start(tmp_path, freeze, after):
    files = [(f"{n}.jpg", shot(n)) for n in range(1, 5)]
    frozen = freeze(after)
    with TestClient(make_app(tmp_path), headers=AUTH) as first:
        project = first.post(f"{API}/projects", json={"name": "P"}).json()["id"]
        url = begin(first, project)
        for index, (name, data) in enumerate(files, 1):
            send(first, url, name, data, index=index)
        done = first.post(f"{url}/finish").json()
        assert [i["status"] for i in done["items"]] == ["unverified"] * 4
        assert frozen.wait(20)
        freeze(10**6)
        first.app.state.die()  # a killed process holds no lock
        again = make_app(tmp_path)
        with TestClient(again, headers=AUTH) as second:
            run = settle(second, project, done["run_id"])
            assert stored(again, project) == {sha(data) for _, data in files}
            assert (run["import"]["stored"], run["import"]["failed"]) == (4, 0)
            waited(lambda: not staged(again))
            assert left_over(second) == []
            assert not again.state.store.get(project).open_runs()


def test_a_folders_import_that_broke_off_is_ended_and_said_and_can_be_repeated(tmp_path, freeze):
    folder = folder_of(tmp_path, {f"{n}.jpg": shot(n) for n in range(1, 5)})
    frozen = freeze(2)
    with TestClient(make_app(tmp_path), headers=AUTH) as first:
        project = first.post(f"{API}/projects", json={"name": "P"}).json()["id"]
        answer = first.post(f"{API}/projects/{project}/import", json={"folder": str(folder)})
        run_id = answer.json()["run_id"]
        assert frozen.wait(20)
        freeze(10**6)
        first.app.state.die()  # a killed process holds no lock
        again = make_app(tmp_path)
        with TestClient(again, headers=AUTH) as second:
            run = settle(second, project, run_id, timeout=5)
            said = run["import"]
            assert (said["stored"], said["failed"]) == (2, 2)
            assert said["broken_off"].endswith(f"import it again from {folder}")
            more = second.post(f"{API}/projects/{project}/import", json={"folder": str(folder)})
            settle(second, project, more.json()["run_id"])
            assert len(stored(again, project)) == 4


def test_a_left_over_import_is_finished_and_never_cleared(client, project, app, monkeypatch):
    real = app_mod.store_upload

    def full_disk(*args, **kw):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(app_mod, "store_upload", full_disk)
    upload(client, project, [("a.jpg", shot(1))])
    waited(lambda: not app.state.runtime(app.state.store.get(project)).import_lock.locked())
    [item] = left_over(client)
    assert item["kind"] == "pending"
    cleared = client.post(f"{API}/storage/staging/clear", json={"ids": [item["id"]]}).json()
    assert cleared["removed"] == 0 and staged(app)
    monkeypatch.setattr(app_mod, "store_upload", real)
    got = client.post(f"{API}/storage/staging/finish", json={"id": item["id"]})
    assert got.status_code == 200, got.text
    waited(lambda: not staged(app))
    assert stored(app, project) == {sha(shot(1))} and left_over(client) == []


# B2: what cannot be read is not called held, and its bytes are kept


@pytest.mark.parametrize("query", ["", "?only_new=true"])
def test_a_file_that_cannot_be_read_is_rejected_and_kept(client, project, app, query):
    broken = b"not a raw file at all"
    done = upload(client, project, [("good.jpg", shot(1)), ("broken.nef", broken)], query)
    by_name = {i["name"]: i for i in done["items"]}
    assert by_name["good.jpg"]["status"] == "unverified"
    assert by_name["broken.nef"]["status"] == "rejected" and by_name["broken.nef"]["reason"]
    store = app.state.store.get(project)
    waited(lambda: not staged(app))
    [kept] = store.originals_dir(done["run_id"]).glob("unreadable/*broken.nef")
    assert kept.read_bytes() == broken
    [row] = rows_of(app, project, "rejected")
    assert row["item_id"] == f"unreadable/{kept.name}" and row["reason"]
    said = settle(client, project, done["run_id"])["import"]
    [listed] = said["not_imported_files"]
    assert listed["name"] == "broken.nef" and listed["reason"]


def test_an_upload_of_only_unreadable_files_keeps_them_and_makes_no_run(client, project, app):
    done = upload(client, project, [("broken.nef", b"junk")])
    assert done["runs"] == [] and [i["status"] for i in done["items"]] == ["rejected"]
    store = app.state.store.get(project)
    [kept] = store.path.glob("runs/upl-*/unreadable/*broken.nef")
    assert kept.read_bytes() == b"junk" and not staged(app)


# M1: an original damaged or gone is repaired by adding it again


@pytest.mark.parametrize("damage", ["missing", "mismatch"])
@pytest.mark.parametrize("by", ["folder", "upload"])
def test_adding_a_photograph_again_repairs_its_original(client, project, app, tmp_path, damage, by):
    folder = folder_of(tmp_path, {"a.jpg": shot(1), "b.jpg": shot(2)})
    body = {"folder": str(folder)}
    first = client.post(f"{API}/projects/{project}/import", json=body).json()
    settle(client, project, first["run_id"])
    store = app.state.store.get(project)
    victim = next(p for p in store.photos() if p["sha256"] == sha(shot(1)))
    path = store.stored(victim["run"], victim["record"]["file"])
    path.unlink() if damage == "missing" else path.write_bytes(b"rot")
    assert client.post(f"{API}/projects/{project}/verify").status_code == 200
    if by == "folder":
        answer = client.post(f"{API}/projects/{project}/import", json=body).json()
    else:
        answer = upload(client, project, [("a.jpg", shot(1))], "?only_new=true")
    assert answer["repaired"] == 1 and answer["runs"] == []
    assert path.read_bytes() == shot(1)
    assert not rows_of(app, project, damage)


# M2: what is not taken is counted and named


def test_formats_that_are_not_taken_are_counted_and_named(client, project, tmp_path):
    folder = folder_of(
        tmp_path,
        {"a.jpg": shot(1), "b.tif": b"x", "c.TIFF": b"x", "d.hif": b"x", "e.3fr": b"x",
         ".secret.jpg": b"x", "._a.jpg": b"x", "notes.txt": b"x"},
    )  # fmt: skip
    (folder / "link.jpg").symlink_to(folder / "a.jpg")
    place = {"root": root_of(client, folder), "rel": "shots"}
    seen = client.get(f"{API}/import/browse", params=place)
    assert seen.json()["here"]["not_supported"] == 4
    answer = client.post(f"{API}/projects/{project}/import", json={"folder": str(folder)}).json()
    names = {e["name"]: e["why"] for e in answer["not_supported"]}
    assert set(names) == {"b.tif", "c.TIFF", ".secret.jpg", "link.jpg"}
    assert answer["not_supported_count"] == 4
    said = settle(client, project, answer["run_id"])["import"]
    # The HEIF and RAW suffixes are read, each file deciding for itself.
    assert set(said["unreadable_names"]) == {"d.hif", "e.3fr"}


def root_of(client, folder: Path) -> str:
    places = client.get(f"{API}/import/places").json()["places"]
    for place in places:
        listed = client.get(f"{API}/import/browse", params={"root": place["root"]}).json()
        if Path(listed["path"]) == folder.parent:
            return place["root"]
    raise AssertionError(f"no place holds {folder}")


# M3: a video is not deleted for want of luck


def one_video(tmp_path) -> bytes:
    return write_video(tmp_path / "walk.mp4").read_bytes()


def video_left(app, project, data: bytes) -> list[Path]:
    store = app.state.store.get(project)
    where = [*store.catalog_layout.where(".uploads").rglob("*.mp4"), *store.path.rglob("*.mp4")]
    return [p for p in where if p.is_file() and p.read_bytes() == data]


@pytest.mark.parametrize("how", ["before", "mid", "crash", "disk"])
def test_a_video_that_was_cancelled_or_failed_is_kept(
    client, project, app, tmp_path, monkeypatch, how
):
    data = one_video(tmp_path)
    real_take = videos.take

    def take(proj, run_id, job, stop, store):
        stop.set()
        return real_take(proj, run_id, job, stop, store)

    def run(*args, stop, **kw):
        if how == "mid":
            stop.set()
            raise external.StoppedError
        if how == "crash":
            raise child.StageError("the stage process crashed with SIGSEGV")
        raise child.StageError("VideoError: the disk is too full for the frames of this video")

    if how == "before":
        monkeypatch.setattr(videos, "take", take)
    else:
        monkeypatch.setattr(child, "run", only_for("video/frames", run, child.run))
    done = upload(client, project, [("walk.mp4", data)], route="videos")
    state = settle(client, project, done["run_id"])["import"]["video"]["state"]
    assert state == ("cancelled" if how in ("before", "mid") else "failed")
    waited(lambda: not app.state.runtime(app.state.store.get(project)).import_lock.locked())
    assert video_left(app, project, data), "the only copy is gone"
    assert [i["kind"] for i in left_over(client)] == ["pending"]


def only_for(stage: str, stub, real):
    def run(name, *args, **kw):
        return stub(name, *args, **kw) if name == stage else real(name, *args, **kw)

    return run


def test_a_cancelled_video_is_taken_when_the_import_is_finished(
    client, project, app, tmp_path, monkeypatch
):
    data = one_video(tmp_path)
    real = child.run

    def run(*args, stop, **kw):
        stop.set()
        raise external.StoppedError

    monkeypatch.setattr(child, "run", only_for("video/frames", run, real))
    upload(client, project, [("walk.mp4", data)], route="videos")
    waited(lambda: not app.state.runtime(app.state.store.get(project)).import_lock.locked())
    monkeypatch.setattr(child, "run", real)
    [item] = left_over(client)
    client.post(f"{API}/storage/staging/finish", json={"id": item["id"]}).raise_for_status()
    waited(lambda: not staged(app), timeout=60)
    assert app.state.store.get(project).photos() and video_left(app, project, data)


# M4: a decoder that hangs or crashes does not take the Studio or the import with it


@pytest.mark.parametrize(
    "bad, says", [("hang.jpg", "took too long to read"), ("crash.jpg", "crashed")]
)
def test_a_decoder_that_hangs_or_crashes_costs_that_file_only(
    client, project, tmp_path, monkeypatch, bad, says
):
    import decode_stubs

    from recon import decode

    monkeypatch.setenv("PYTHONPATH", str(Path(__file__).parent))
    decode.shutdown()  # a worker started now has the stubs on its path
    monkeypatch.setattr(importing, "read_header", decode_stubs.read_header)
    monkeypatch.setattr(limits, "DECODE_S", 3)
    folder = folder_of(tmp_path, {bad: shot(1), "ok.jpg": shot(2)})
    answer = client.post(f"{API}/projects/{project}/import", json={"folder": str(folder)}).json()
    [lost] = answer["not_imported_files"]
    assert lost["name"] == bad and says in lost["reason"]
    assert settle(client, project, answer["run_id"])["import"]["stored"] == 1
    decode.shutdown()


def test_a_png_without_exif_is_not_decoded_to_learn_that(tmp_path, monkeypatch):
    path = tmp_path / "a.png"
    Image.new("RGB", (32, 32)).save(path)
    loads = []
    real = ImageFile.ImageFile.load
    monkeypatch.setattr(ImageFile.ImageFile, "load", lambda im: loads.append(1) or real(im))
    assert importing.capture_time(path) is None and not loads


# The minors


def test_a_file_arriving_while_finish_runs_is_refused(client, project, app, monkeypatch):
    url = begin(client, project)
    send(client, url, "a.jpg", shot(1))
    real, late = app_mod.capture_time, []

    def arrives(path):
        if not late:
            sender = threading.Thread(
                target=lambda: late.append(send(client, url, "late.jpg", shot(2)))
            )
            sender.start()
            sender.join(20)
        return real(path)

    monkeypatch.setattr(app_mod, "capture_time", arrives)
    done = client.post(f"{url}/finish").json()
    settle(client, project, done["run_id"])
    assert late[0].status_code == 409, late[0].text


def phone(client) -> dict:
    code = client.post(f"{API}/pairing/start").json()["code"]
    token = client.post(f"{API}/pair", json={"code": code, "client_name": "p"}).json()["token"]
    return {"Authorization": f"Bearer {token}"}


def test_only_its_sender_and_the_studio_use_an_upload(client, project):
    mine, other = phone(client), phone(client)
    base = f"{API}/projects/{project}/uploads"
    url = f"{base}/{client.post(base, json={}, headers=mine).json()['run_id']}"
    for route in ("files", "videos"):
        got = client.post(f"{url}/{route}", files={"file": ("a.jpg", shot(1))}, headers=other)
        assert got.status_code == 404, route
    assert client.post(f"{url}/finish", headers=other).status_code == 404
    client.post(f"{url}/files", files={"file": ("a.jpg", shot(1))}, headers=mine)
    assert client.get(f"{API}/storage", headers=other).json()["catalog"]["staging"]["items"] == []
    assert client.post(f"{url}/finish").status_code == 200
    assert client.post(f"{url}/finish", headers=other).status_code == 404
    done = client.post(f"{url}/finish", headers=mine).json()
    settle(client, project, done["run_id"])


def test_a_hash_the_sender_never_gave_is_not_verified(client, project, app):
    done = upload(client, project, [("a.jpg", shot(1))])
    waited(lambda: not staged(app))
    assert [r["item_id"] for r in rows_of(app, project, "unverified")]
    assert not rows_of(app, project, "verified")
    assert done["items"][0]["status"] == "unverified"


def test_the_staged_bytes_of_all_of_a_senders_uploads_must_fit(client, project, monkeypatch):
    usage = namedtuple("Usage", "total used free")
    free = limits.FREE_RESERVE_BYTES + 2000
    monkeypatch.setattr(shutil, "disk_usage", lambda path: usage(free * 2, free, free))
    one, two = begin(client, project), begin(client, project)
    data = b"\xff\xd8\xff" + b"0" * 1500
    assert send(client, one, "a.jpg", data).status_code == 200
    assert send(client, two, "b.jpg", data).status_code == 507


def test_a_video_that_ends_early_says_so(client, project, tmp_path):
    folder = tmp_path / "card"
    folder.mkdir()
    path = write_video(folder / "cut.avi", moving=40, still=0, fourcc="MJPG")
    path.write_bytes(path.read_bytes()[: path.stat().st_size // 2])
    answer = client.post(f"{API}/projects/{project}/import", json={"folder": str(folder)}).json()
    said = settle(client, project, answer["run_id"], timeout=60)["import"]["video"]
    assert said["state"] == "done_short" and "ends early at 00:" in said["reason"]


def test_a_listing_is_bounded(client, project, tmp_path, monkeypatch):
    folder = folder_of(tmp_path, {f"{n}.jpg": shot(n) for n in range(1, 7)})
    monkeypatch.setattr(limits, "LISTED_ENTRIES", 3)
    root = root_of(client, folder)
    seen = client.get(f"{API}/import/browse", params={"root": root, "rel": "shots"}).json()
    assert seen["truncated"] and seen["here"]["photographs"] == 3
    monkeypatch.setattr(limits, "FOLDER_FILES", 2)
    got = client.post(f"{API}/projects/{project}/import", json={"folder": str(folder)})
    assert got.status_code == 422 and "more than 2" in got.json()["detail"]


def test_past_the_cap_of_an_import_nothing_is_read(client, project, tmp_path, monkeypatch):
    monkeypatch.setattr(app_mod, "MAX_IMPORT_PHOTOS", 2)
    probed, real = [], app_mod.why_unreadable
    monkeypatch.setattr(app_mod, "why_unreadable", lambda p: probed.append(p) or real(p))
    folder = folder_of(tmp_path, {f"{n}.jpg": shot(n) for n in range(1, 6)})
    answer = client.post(f"{API}/projects/{project}/import", json={"folder": str(folder)}).json()
    assert (answer["not_imported"], len(probed)) == (3, 2)
    settle(client, project, answer["run_id"])


def test_deleting_the_run_that_keeps_a_video_leaves_it_to_the_other(client, app, tmp_path):
    project = client.post(
        f"{API}/projects", json={"name": "Dive", "workflow": {"id": "action"}}
    ).json()["id"]
    folder = tmp_path / "card"
    folder.mkdir()
    write_video(folder / "walk.mp4")
    url = f"{API}/projects/{project}/import"

    def run_of(body):
        answer = client.post(url, json=body).json()
        settle(client, project, answer["run_id"], timeout=60)
        return answer["run_id"]

    first = run_of({"folder": str(folder)})
    store = app.state.store.get(project)
    photo = store.photos(first)[0]
    body = {"photos": [{"run_id": first, "photo_id": photo["id"]}], "flag": "rejected"}
    client.patch(f"{API}/projects/{project}/photos", json=body).raise_for_status()
    client.post(f"{API}/projects/{project}/photos/delete-rejected").raise_for_status()
    second = run_of({"folder": str(folder), "include_deleted": True})
    assert store.run(second)["header"]["video"]["stored_in"] == first
    client.delete(f"{API}/projects/{project}/runs/{first}").raise_for_status()
    checked = client.post(f"{API}/projects/{project}/verify").text
    assert store.run(second)["header"]["video"]["file"] == "video/walk.mp4"
    assert (store.originals_dir(second) / "video/walk.mp4").is_file(), checked


def test_the_video_decoder_may_open_files_only(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENCV_FFMPEG_CAPTURE_OPTIONS", raising=False)
    seen = {}

    def extract(*args):
        seen["options"] = os.environ.get("OPENCV_FFMPEG_CAPTURE_OPTIONS")
        return {"frames": []}

    monkeypatch.setattr(video, "extract", extract)
    video.stage({"video": tmp_path / "v.mp4"}, {}, tmp_path)
    assert seen["options"] == "protocol_whitelist;file"
    # And OpenCV obeys it: no connection is made to an address it is given.
    with socket.create_server(("127.0.0.1", 0)) as server:
        server.settimeout(0.5)
        port = server.getsockname()[1]
        cv2.VideoCapture(f"http://127.0.0.1:{port}/a.mp4", cv2.CAP_FFMPEG)
        with pytest.raises(TimeoutError):
            server.accept()


def test_two_files_alike_at_both_ends_are_told_apart(client, project, tmp_path):
    a = io.BytesIO()
    Image.effect_noise((900, 900), 90).convert("RGB").save(a, "JPEG", quality=95)
    one = a.getvalue()
    middle = len(one) // 2
    two = one[:middle] + bytes(64) + one[middle + 64 :]
    assert len(one) > 300_000 and one[: 64 * 1024] == two[: 64 * 1024]
    folder = folder_of(tmp_path, {"a.jpg": one})
    body = {"folder": str(folder)}
    first = client.post(f"{API}/projects/{project}/import", json=body).json()
    settle(client, project, first["run_id"])
    when = (folder / "a.jpg").stat().st_mtime_ns
    (folder / "a.jpg").write_bytes(two)
    os.utime(folder / "a.jpg", ns=(when, when))
    again = client.post(f"{API}/projects/{project}/import", json=body).json()
    assert again["already"] == 0 and again["found"] == 1
    settle(client, project, again["run_id"])


def test_a_broken_off_import_whose_staging_is_gone_still_ends_its_run(tmp_path, freeze):
    frozen = freeze(0)
    with TestClient(make_app(tmp_path), headers=AUTH) as first:
        project = first.post(f"{API}/projects", json={"name": "P"}).json()["id"]
        url = begin(first, project)
        send(first, url, "a.jpg", shot(1))
        run_id = first.post(f"{url}/finish").json()["run_id"]
        assert frozen.wait(20)
        freeze(10**6)
        first.app.state.die()  # a killed process holds no lock
        shutil.rmtree(tmp_path / "projects" / ".uploads" / url.rsplit("/", 1)[1])
        with TestClient(make_app(tmp_path), headers=AUTH) as second:
            run = settle(second, project, run_id, timeout=5)
            assert (run["import"]["stored"], run["import"]["failed"]) == (0, 1)
            # Kept and listed: the sender was told the file is held.
            assert [i["kind"] for i in left_over(second)] == ["pending"]
