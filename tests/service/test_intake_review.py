"""What a second review of the way in found: the records an import is finished from, the decode
worker, and the files set aside."""

import contextlib
import errno
import json
import os
import shutil
import signal
import subprocess
import tempfile
import threading
import time
from concurrent.futures import CancelledError
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from svc_helpers import AUTH, make_app
from test_import import folder_of, settle
from test_intake import (
    API,
    begin,
    left_over,
    phone,
    rows_of,
    send,
    sha,
    shot,
    staged,
    stored,
    upload,
    waited,
)
from test_videos import write_video

from recon import decode, limits
from recon.project import Project
from recon.service import app as app_mod
from recon.service import importing, integrity, pending, videos


def idle(app, project) -> None:
    waited(lambda: not app.state.runtime(app.state.store.get(project)).import_lock.locked(), 60)


def kill(app) -> None:
    """What the system does to a killed Studio: its locks are gone."""
    getattr(app.state, "die", lambda: None)()


class Stop:
    """Blocks the thread that reaches it, for good: a killed process runs no more lines."""

    def __init__(self) -> None:
        self.release, self.reached, self.armed = threading.Event(), threading.Event(), True
        # An import left running by an earlier test is not the one a test waits for.
        self.before, self.frozen = set(threading.enumerate()), None

    def here(self) -> None:
        thread = threading.current_thread()
        if not self.armed or self.release.is_set() or thread in self.before:
            return
        self.armed, self.frozen = False, thread
        self.reached.set()
        self.release.wait(60)
        raise SystemExit

    def wait(self) -> None:
        assert self.reached.wait(30), "the import never got there"


@pytest.fixture
def stop(monkeypatch):
    made: list[Stop] = []

    def at(owner, name: str, when=lambda *a, **k: True, after=False) -> Stop:
        point, real = Stop(), getattr(owner, name)

        def call(*args, **kw):
            if not after and when(*args, **kw):
                point.here()
            out = real(*args, **kw)
            if after and when(*args, **kw):
                point.here()
            return out

        monkeypatch.setattr(owner, name, call)
        made.append(point)
        return point

    yield at
    for point in made:
        point.release.set()
    for point in made:  # nothing of this test runs on into the next
        if point.frozen is not None and point.frozen.name.startswith("import-"):
            point.frozen.join(10)


@contextlib.contextmanager
def left_hanging(app):
    """A client whose request a kill leaves frozen: its exit says it was cancelled."""
    with contextlib.suppress(CancelledError), TestClient(app, headers=AUTH) as client:
        yield client


def new_project(client) -> str:
    return client.post(f"{API}/projects", json={"name": "P"}).json()["id"]


def send_all(client, project, files: dict[str, bytes], query="") -> tuple[str, dict]:
    url = begin(client, project)
    for index, (name, data) in enumerate(files.items(), 1):
        route = "videos" if name.endswith(".mp4") else "files"
        assert send(client, url, name, data, route, index=index).status_code == 200
    done = client.post(f"{url}/finish{query}")
    assert done.status_code == 200, done.text
    return url, done.json()


def holds(root: Path, data: bytes) -> list[Path]:
    found = []
    for p in root.rglob("*"):
        try:
            # A file gone between the listing and the reading (SQLite's side files) holds nothing.
            if p.is_file() and p.read_bytes() == data:
                found.append(p)
        except FileNotFoundError:
            continue
    return found


def a_video(tmp_path, seed=1) -> bytes:
    return write_video(tmp_path / f"v{seed}.mp4", seed=seed).read_bytes()


# 1. rejected bytes beside videos


@pytest.mark.parametrize("query", ["", "?only_new=true"])
def test_a_rejected_photograph_beside_only_a_video_is_kept(client, project, app, tmp_path, query):
    broken = b"not raw at all"
    _, done = send_all(client, project, {"walk.mp4": a_video(tmp_path), "b.nef": broken}, query)
    for run in done["runs"]:
        settle(client, project, run["run_id"], timeout=60)
    idle(app, project)
    assert holds(app.state.store.root, broken), "said to be kept, and gone"


def test_a_rejected_video_beside_a_video_is_kept(client, project, app, tmp_path):
    broken = b"not a video at all"
    _, done = send_all(client, project, {"walk.mp4": a_video(tmp_path), "b.mp4": broken})
    for run in done["runs"]:
        settle(client, project, run["run_id"], timeout=60)
    idle(app, project)
    assert holds(app.state.store.root, broken)


# 2. a decoder that fails for no fault of the file


def test_a_worker_killed_while_idle_costs_no_file(tmp_path):
    path = tmp_path / "a.jpg"
    Image.new("RGB", (32, 32)).save(path)
    decode.shutdown()
    decode.isolate()
    try:
        decode.call(importing.read_header, path)
        found = subprocess.run(  # noqa: S603 - fixed program, our own pid
            ["/usr/bin/pgrep", "-f", "-P", str(os.getpid()), "recon.stages.child"],
            capture_output=True,
            text=True,
        ).stdout.split()
        assert found
        for pid in found:
            os.kill(int(pid), signal.SIGKILL)
        assert decode.call(importing.read_header, path)
    finally:
        decode.shutdown()


def test_a_decoder_that_cannot_start_is_not_the_files_fault(client, project, app, monkeypatch):
    real_group = app_mod.develop_api.import_group

    def no_more_workers(*args, **kw):
        real_group(*args, **kw)

        def refuse(self, *a, **k):
            raise decode.DecodeCrashError("the decoder did not start: no answer")

        decode.shutdown()
        monkeypatch.setattr(decode._Worker, "__init__", refuse)
        monkeypatch.setattr(importing, "forget", lambda: None, raising=False)
        getattr(importing, "forget_all", lambda: None)()

    monkeypatch.setattr(app_mod.develop_api, "import_group", no_more_workers)
    data = shot(1)
    _, done = send_all(client, project, {"a.jpg": data})
    settle(client, project, done["run_id"])
    idle(app, project)
    said = settle(client, project, done["run_id"])["import"]
    assert (said["unreadable"], said["failed"]) == (0, 1)
    assert staged(app) and [i["kind"] for i in left_over(client)] == ["pending"]


# 3. threads


def test_many_decode_calls_leave_few_threads(tmp_path):
    path = tmp_path / "a.jpg"
    Image.new("RGB", (32, 32)).save(path)
    decode.isolate()
    before = threading.active_count()
    for _ in range(1500):
        decode.call(importing.read_header, path)
    assert threading.active_count() < before + 12
    decode.shutdown()


# 4. deleting a project with something waiting


def full_disk(*args, **kw):
    raise OSError(errno.ENOSPC, "full")


def test_a_project_with_an_unfinished_import_is_not_deleted(client, project, app, monkeypatch):
    monkeypatch.setattr(app_mod, "store_upload", full_disk)
    upload(client, project, [("a.jpg", shot(1))])
    idle(app, project)
    name = app.state.store.get(project).name
    got = client.delete(f"{API}/projects/{project}", params={"confirm": name})
    assert got.status_code == 409 and "import" in got.json()["detail"], got.text
    assert [i["kind"] for i in left_over(client)] == ["pending"]


def test_a_record_in_the_trash_still_guards_its_staging(client, project, app, monkeypatch):
    monkeypatch.setattr(app_mod, "store_upload", full_disk)
    upload(client, project, [("a.jpg", shot(1))])
    idle(app, project)
    app.state.store.remove(project)  # as a Studio before the refusal did
    assert [i["kind"] for i in left_over(client)] == ["pending"]


def test_an_unfinished_import_can_be_put_aside(client, project, app, monkeypatch):
    monkeypatch.setattr(app_mod, "store_upload", full_disk)
    upload(client, project, [("a.jpg", shot(1))])
    idle(app, project)
    [item] = left_over(client)
    got = client.post(f"{API}/storage/staging/put-aside", json={"id": item["id"]})
    assert got.status_code == 200, got.text
    assert holds(app.state.store.root, shot(1)) and not staged(app) and left_over(client) == []
    name = app.state.store.get(project).name
    assert client.delete(f"{API}/projects/{project}", params={"confirm": name}).status_code == 200


# 5 and 6. what is in the staging is checked against what was received


def waiting(client, project, app, monkeypatch, files) -> Path:
    real = app_mod.store_upload
    monkeypatch.setattr(app_mod, "store_upload", full_disk)
    upload(client, project, list(files.items()))
    idle(app, project)
    monkeypatch.setattr(app_mod, "store_upload", real)
    return staged(app)[0]


def finish_left(client, app, project) -> None:
    [item] = left_over(client)
    client.post(f"{API}/storage/staging/finish", json={"id": item["id"]}).raise_for_status()
    idle(app, project)


def test_a_staged_file_damaged_while_waiting_is_not_stored(client, project, app, monkeypatch):
    folder = waiting(client, project, app, monkeypatch, {"a.jpg": shot(1)})
    [path] = folder.glob("*a.jpg")
    path.write_bytes(shot(2))
    finish_left(client, app, project)
    assert stored(app, project) == set() and path.is_file()
    assert rows_of(app, project, "mismatch")
    assert [i["kind"] for i in left_over(client)] == ["pending"]


def test_a_staged_file_gone_while_waiting_is_counted_missing(client, project, app, monkeypatch):
    folder = waiting(client, project, app, monkeypatch, {"a.jpg": shot(1), "b.jpg": shot(2)})
    next(folder.glob("*a.jpg")).unlink()
    finish_left(client, app, project)
    [run] = client.get(f"{API}/projects/{project}").json()["runs"]
    said = run["import"]
    assert (said["found"], said["stored"], said["failed"]) == (2, 1, 1)
    assert rows_of(app, project, "missing")
    assert [i["kind"] for i in left_over(client)] == ["pending"]


# 7. a second Studio on the same catalog


def test_a_second_studio_leaves_a_running_import_alone(tmp_path, stop):
    point = stop(app_mod, "store_upload")
    with TestClient(make_app(tmp_path), headers=AUTH) as first:
        project = new_project(first)
        send_all(first, project, {"a.jpg": shot(1)})
        point.wait()
        other = make_app(tmp_path, home=tmp_path / "other-home")
        with TestClient(other, headers=AUTH) as second:
            time.sleep(1)
            run = second.get(f"{API}/projects/{project}").json()["runs"][0]
            assert run["ended_at"] is None and "broken_off" not in run["import"]
            assert stored(other, project) == set()
            refused = second.post(f"{API}/projects/{project}/uploads", json={})
            assert refused.status_code == 503, refused.text


# 8. a file that kills the Studio


def test_a_file_that_stops_the_studio_twice_is_set_aside(tmp_path, stop):
    def is_b(project, rt, run_id, record, up, **kw):
        return record["source_name"] == "b.jpg"

    point = stop(app_mod, "store_upload", is_b)
    app = make_app(tmp_path)
    with TestClient(app, headers=AUTH) as first:
        project = new_project(first)
        send_all(first, project, {"a.jpg": shot(1), "b.jpg": shot(2), "c.jpg": shot(3)})
        point.wait()
        kill(app)
        point = stop(app_mod, "store_upload", is_b)
        app = make_app(tmp_path)
        with TestClient(app, headers=AUTH):
            point.wait()
            kill(app)
            point = stop(app_mod, "store_upload", is_b)
            app = make_app(tmp_path)
            with TestClient(app, headers=AUTH):
                idle(app, project)
                waited(lambda: not staged(app))
                assert not point.reached.is_set(), "read a third time"
                assert stored(app, project) == {sha(shot(1)), sha(shot(3))}
                assert holds(app.state.store.root, shot(2))
                [row] = rows_of(app, project, "rejected")
                assert "stopped the Studio twice" in row["reason"]
                # The import frees its lock before it ends its last run.
                waited(lambda: not app.state.store.get(project).open_runs())


def test_nothing_of_a_file_not_yet_stored_is_read_in_the_studio(
    client, project, app, tmp_path, monkeypatch
):
    opened = []
    real = Image.open

    def spy(source, *args, **kw):
        if isinstance(source, str | Path):
            opened.append(Path(source))
        return real(source, *args, **kw)

    monkeypatch.setattr(Image, "open", spy)
    folder = folder_of(tmp_path, {"a.jpg": shot(1)})
    answer = client.post(f"{API}/projects/{project}/import", json={"folder": str(folder)}).json()
    settle(client, project, answer["run_id"])
    assert [p for p in opened if p.parent == folder] == []


def test_a_heic_thumbnail_is_decoded_in_the_worker(tmp_path, monkeypatch):
    from recon.service import thumbnails

    path = tmp_path / "a.heic"
    path.write_bytes(shot(1))  # the decoder asked is what matters, not what it reads
    asked = []
    real = decode.call
    monkeypatch.setattr(decode, "call", lambda fn, *a, **k: asked.append(fn) or real(fn, *a, **k))
    thumbnails.render(path, 32)
    assert asked


# minors


def test_recovery_leaves_a_catalog_with_an_open_move_alone(tmp_path, stop, monkeypatch):
    from recon.service.moving import Moves

    point = stop(app_mod, "store_upload")
    app = make_app(tmp_path)
    with TestClient(app, headers=AUTH) as first:
        project = new_project(first)
        send_all(first, project, {"a.jpg": shot(1)})
        point.wait()
        kill(app)
        held = [("move-x", "a move of this catalog is not over")]
        monkeypatch.setattr(Moves, "unfinished_in", lambda self, folder: held[0] if held else None)
        monkeypatch.setattr(app_mod, "RETRY_S", 0.2, raising=False)
        app = make_app(tmp_path)
        with TestClient(app, headers=AUTH):
            time.sleep(0.6)
            assert stored(app, project) == set()
            held.clear()  # the move is over
            waited(lambda: stored(app, project) == {sha(shot(1))})


def test_two_broken_off_imports_of_a_project_are_both_finished(tmp_path, stop):
    point = stop(app_mod, "store_upload")
    app = make_app(tmp_path)
    with TestClient(app, headers=AUTH) as first:
        project = new_project(first)
        send_all(first, project, {"a.jpg": shot(1)})
        point.wait()
        held = app.state.store.get(project)
        [record] = pending.of_project(held)
        # A second record, as a move or a failed retry can leave one.
        other = json.loads(json.dumps(record))
        other["id"], other["staging"] = "upl-zzzzzz", ".uploads/upl-zzzzzz"
        other["runs"][0]["run_id"] = None
        folder = held.catalog_layout.where(".uploads/upl-zzzzzz")
        folder.mkdir()
        for entry in other["files"]:
            (folder / entry["file"]).write_bytes(shot(2))
            entry["sha256"], entry["bytes"] = sha(shot(2)), len(shot(2))
        pending.save(held, other)
        kill(app)
        app = make_app(tmp_path)
        with TestClient(app, headers=AUTH):
            waited(lambda: stored(app, project) == {sha(shot(1)), sha(shot(2))})
            waited(lambda: not app.state.store.get(project).open_runs())
            runs = app.state.store.get(project)
            assert all("broken_off" not in runs.run(r)["header"]["import"] for r in runs.run_ids())


def test_a_finish_asked_again_after_a_crash_gets_the_same_answer(tmp_path, stop):
    point = stop(integrity, "save_finished")
    app = make_app(tmp_path)
    with left_hanging(app) as first:
        project = new_project(first)
        url = begin(first, project)
        send(first, url, "a.jpg", shot(1), index=1)
        threading.Thread(target=lambda: first.post(f"{url}/finish"), daemon=True).start()
        point.wait()
        kill(app)
        app = make_app(tmp_path)
        with TestClient(app, headers=AUTH) as second:
            got = second.post(f"{url}/finish")
            assert got.status_code == 200, got.text
            assert [i["status"] for i in got.json()["items"]] == ["unverified"]
            assert len(got.json()["runs"]) == 1
        point.release.set()


POINTS = {
    "record removed": (pending, "remove", True),
    "record not yet removed": (pending, "remove", False),
    "before the run ends": (app_mod, "finish_run", False),
}


@pytest.mark.parametrize("point", POINTS)
def test_a_crash_at_the_end_of_an_import_leaves_a_true_state(tmp_path, stop, point):
    owner, name, after = POINTS[point]
    held = stop(owner, name, after=after)
    app = make_app(tmp_path)
    with TestClient(app, headers=AUTH) as first:
        project = new_project(first)
        send_all(first, project, {"a.jpg": shot(1), "b.jpg": shot(1)})
        held.wait()
        kill(app)
        app = make_app(tmp_path)
        with TestClient(app, headers=AUTH) as second:
            idle(app, project)
            waited(lambda: not app.state.store.get(project).open_runs())
            [run] = second.get(f"{API}/projects/{project}").json()["runs"]
            said = run["import"]
            assert (said["stored"], said["duplicates"], said["failed"]) == (1, 1, 0), said
            assert "broken_off" not in said and not staged(app)


def test_twins_are_counted_the_same_after_a_resume(tmp_path, stop):
    point = stop(app_mod, "store_upload", lambda *a, **k: a[3]["source_name"] == "c.jpg")
    app = make_app(tmp_path)
    with TestClient(app, headers=AUTH) as first:
        project = new_project(first)
        send_all(first, project, {"a.jpg": shot(1), "b.jpg": shot(1), "c.jpg": shot(3)})
        point.wait()
        kill(app)
        app = make_app(tmp_path)
        with TestClient(app, headers=AUTH) as second:
            idle(app, project)
            waited(lambda: not app.state.store.get(project).open_runs())
            [run] = second.get(f"{API}/projects/{project}").json()["runs"]
            assert (run["import"]["stored"], run["import"]["duplicates"]) == (2, 1)


def test_a_crash_as_a_run_is_made_leaves_one_run(tmp_path, stop):
    point = stop(Project, "create_run", after=True)
    app = make_app(tmp_path)
    with left_hanging(app) as first:
        project = new_project(first)
        url = begin(first, project)
        send(first, url, "a.jpg", shot(1), index=1)
        threading.Thread(target=lambda: first.post(f"{url}/finish"), daemon=True).start()
        point.wait()
        kill(app)
        app = make_app(tmp_path)
        with TestClient(app, headers=AUTH) as second:
            idle(app, project)
            waited(lambda: not app.state.store.get(project).open_runs())
            [run] = second.get(f"{API}/projects/{project}").json()["runs"]
            assert run["import"]["stored"] == 1
        point.release.set()


def test_a_resumed_import_whose_video_is_done_ends_its_run(tmp_path, stop):
    held = stop(videos, "take", after=True)  # the video is in, its record not yet settled
    app = make_app(tmp_path)
    with TestClient(app, headers=AUTH) as first:
        project = new_project(first)
        send_all(first, project, {"walk.mp4": a_video(tmp_path)})
        held.wait()
        kill(app)
        app = make_app(tmp_path)
        with TestClient(app, headers=AUTH):
            idle(app, project)
            waited(lambda: not app.state.store.get(project).open_runs())


def test_a_video_held_elsewhere_stays_staged_until_its_frames_are_in(tmp_path, stop):
    data = a_video(tmp_path)
    app = make_app(tmp_path)
    with TestClient(app, headers=AUTH) as first:
        project = new_project(first)
        _, done = send_all(first, project, {"walk.mp4": data})
        settle(first, project, done["run_id"], timeout=60)
        idle(app, project)
        frames = app.state.store.get(project).photos()
        body = {"photos": [{"run_id": frames[0]["run"], "photo_id": frames[0]["id"]}]}
        first.patch(f"{API}/projects/{project}/photos", json=body | {"flag": "rejected"})
        first.post(f"{API}/projects/{project}/photos/delete-rejected").raise_for_status()
        point = stop(app_mod, "store_upload")
        send_all(first, project, {"walk.mp4": data})
        point.wait()
        kill(app)
        app = make_app(tmp_path)
        with TestClient(app, headers=AUTH):
            idle(app, project)
            waited(lambda: not app.state.store.get(project).open_runs())
            waited(lambda: not staged(app))
            assert app.state.store.get(project).photo_count() == len(frames)


def test_uploads_together_may_not_reserve_more_than_fits(client, project, app, monkeypatch):
    real = app_mod.shutil.disk_usage
    free = limits.FREE_RESERVE_BYTES + 2000
    usage = lambda path: real(path)._replace(free=free)  # noqa: E731
    monkeypatch.setattr(app_mod.shutil, "disk_usage", usage)
    urls = [begin(client, project), begin(client, project)]
    gate, held = threading.Barrier(2, timeout=10), threading.local()
    real_replace = Path.replace

    def replace(self, target):
        if self.name.endswith(".part") and not getattr(held, "met", False):
            held.met = True
            try:
                gate.wait()  # both are past the room check before either is counted
            except threading.BrokenBarrierError:
                pass
        return real_replace(self, target)

    monkeypatch.setattr(Path, "replace", replace)
    got = []
    data = b"\xff\xd8\xff" + b"0" * 1500
    threads = [
        threading.Thread(target=lambda u=u: got.append(send(client, u, "a.jpg", data).status_code))
        for u in urls
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    assert sorted(got) == [200, 507]


def test_pictures_being_browsed_do_not_hold_up_an_import(tmp_path, monkeypatch):
    import decode_stubs

    monkeypatch.setenv("PYTHONPATH", str(Path(__file__).parent))
    decode.shutdown()
    decode.isolate()
    path = tmp_path / "a.jpg"
    Image.new("RGB", (32, 32)).save(path)

    def browse():
        try:
            decode.call(decode_stubs.sleep, 8)
        except decode.DecodeError:
            pass

    for _ in range(3):
        threading.Thread(target=browse, daemon=True).start()
    time.sleep(2.5)
    started = time.monotonic()
    with decode.for_import():
        decode.call(importing.read_header, path)
    assert time.monotonic() - started < 4
    decode.shutdown()


def test_a_picture_that_hangs_is_tried_once(tmp_path, monkeypatch):
    from recon.service import browse

    calls = []

    def hang(*args, **kw):
        calls.append(1)
        raise decode.DecodeTimeoutError("took too long to read")

    monkeypatch.setattr(decode, "call", hang)
    path = tmp_path / "a.jpg"
    path.write_bytes(shot(1))
    pictures = browse.Thumbnails()
    assert pictures.get(path) is None and pictures.get(path) is None
    assert len(calls) == 1


def test_a_raw_file_that_times_out_is_not_tried_again_for_its_size(tmp_path, monkeypatch):
    calls = []

    def hang(*args, **kw):
        calls.append(1)
        raise decode.DecodeTimeoutError("took too long to read")

    monkeypatch.setattr(decode, "call", hang)
    path = tmp_path / "a.nef"
    path.write_bytes(b"x" * 100)
    assert "took too long" in app_mod.why_unreadable(path)
    assert len(calls) == 1


def test_a_repaired_original_nobody_vouched_for_stays_unverified(client, project, app, tmp_path):
    upload(client, project, [("a.jpg", shot(1))])
    store = app.state.store.get(project)
    [photo] = store.photos()
    path = store.stored(photo["run"], photo["record"]["file"])
    path.write_bytes(b"rot")
    client.post(f"{API}/projects/{project}/verify").raise_for_status()
    upload(client, project, [("a.jpg", shot(1))], "?only_new=true")
    with store.db() as conn:
        [status] = [r[0] for r in conn.execute("select status from inventory where role='image'")]
    assert path.read_bytes() == shot(1) and status == "unverified"


def test_the_edge_blocks_are_read_once_and_old_deletions_cost_no_full_read(
    client, project, app, tmp_path, monkeypatch
):
    from recon.project import imported
    from recon.service import adding

    store = app.state.store.get(project)
    other = shot(1)[:-1] + b"\x00"
    with store.db() as conn:  # a deletion from before the quarter blocks
        old = tmp_path / "old.jpg"
        old.write_bytes(other)
        conn.execute(
            "insert into deleted_photos (sha256, bytes, edge_sha256, deleted_at)"
            " values ('0', ?, ?, 'then')",
            (len(other), imported.edges(old)[1]),
        )
    full = []
    real = adding._full
    monkeypatch.setattr(adding, "_full", lambda p: full.append(p) or real(p))
    folder = folder_of(tmp_path, {"a.jpg": shot(1)})
    answer = client.post(f"{API}/projects/{project}/import", json={"folder": str(folder)}).json()
    settle(client, project, answer["run_id"])
    assert full == []


def test_a_phone_sees_only_its_own_set_aside_names(client, project, app):
    mine, other = phone(client), phone(client)
    base = f"{API}/projects/{project}/uploads"
    url = f"{base}/{client.post(base, json={}, headers=mine).json()['run_id']}"
    client.post(f"{url}/files", files={"file": ("a.jpg", shot(1))}, headers=mine)
    client.post(f"{url}/files", files={"file": ("secret.nef", b"junk")}, headers=mine)
    done = client.post(f"{url}/finish", headers=mine).json()
    settle(client, project, done["run_id"])
    idle(app, project)
    at = f"{API}/projects/{project}/runs/{done['run_id']}/inventory"

    def names(headers):
        return [i["id"] for i in client.get(at, headers=headers).json()["items"]]

    assert any("secret.nef" in n for n in names(mine))
    assert not any("secret.nef" in n for n in names(other))


def test_what_was_set_aside_is_listed_checked_retried_and_deleted(client, project, app):
    broken = b"junk that is no raw file"
    upload(client, project, [("broken.jpg", broken)])  # no run at all
    at = f"{API}/projects/{project}/set-aside"
    found = client.get(at).json()
    assert (found["count"], found["bytes"]) == (1, len(broken))
    [item] = found["items"]
    assert item["name"] == "broken.jpg" and item["reason"] and Path(item["path"]).is_file()
    Path(item["path"]).write_bytes(b"rot")
    checked = client.post(f"{API}/projects/{project}/verify").text
    assert "broken.jpg" in checked
    Path(item["path"]).write_bytes(shot(1))  # as if a newer decoder could read it
    again = client.post(f"{at}/{item['id']}/retry")
    assert again.status_code == 200, again.text
    idle(app, project)
    assert client.get(at).json()["count"] == 0 and len(stored(app, project)) == 1
    upload(client, project, [("b.jpg", broken)])
    [item] = client.get(at).json()["items"]
    client.delete(f"{at}/{item['id']}").raise_for_status()
    assert client.get(at).json()["count"] == 0 and not Path(item["path"]).exists()


# found by the model (test_intake_model.py)


def test_a_stop_in_a_finish_that_imports_nothing_is_taken_up(tmp_path, stop):
    point = stop(pending, "set_aside")
    app = make_app(tmp_path)
    with left_hanging(app) as first:
        project = new_project(first)
        url = begin(first, project)
        send(first, url, "bad.nef", b"junk", index=1)
        threading.Thread(target=lambda: first.post(f"{url}/finish"), daemon=True).start()
        point.wait()
        kill(app)
        app = make_app(tmp_path)
        with TestClient(app, headers=AUTH) as second:
            waited(lambda: not staged(app))
            found = second.get(f"{API}/projects/{project}/set-aside").json()
            assert [i["name"] for i in found["items"]] == ["bad.nef"]
            assert second.post(f"{url}/finish").status_code == 200
        point.release.set()


def test_an_upload_is_not_read_through_once_more_before_its_import(client, project, monkeypatch):
    hashed, real = [], pending.sha256_file
    monkeypatch.setattr(pending, "sha256_file", lambda p: hashed.append(p) or real(p))
    send_all(client, project, {"a.jpg": shot(1), "b.jpg": shot(2)})
    assert hashed == []


@pytest.mark.parametrize("where", ["../../../outside.txt", "images/000001.jpeg", "unreadable/../x"])
def test_an_archive_cannot_point_a_set_aside_row_outside_its_folder(
    client, project, app, tmp_path, where
):
    upload(client, project, [("broken.jpg", b"junk")])
    exported = client.get(f"{API}/projects/{project}/export")
    assert exported.status_code == 200
    upload_again = client.post(
        f"{API}/projects/import-archive", files={"file": ("p.zip", exported.content)}
    )
    assert upload_again.status_code in (200, 409), upload_again.text  # its own export is taken
    with app.state.store.get(project).db() as conn:
        conn.execute("update set_aside set file = ?", (where,))
    tampered = client.get(f"{API}/projects/{project}/export").content
    name = app.state.store.get(project).name
    client.delete(f"{API}/projects/{project}", params={"confirm": name}).raise_for_status()
    got = client.post(f"{API}/projects/import-archive", files={"file": ("p.zip", tampered)})
    assert got.status_code == 422 and "set-aside" in got.json()["detail"], got.text


# the decoder's own folder (CI on Linux, where no TMPDIR is set)


@pytest.fixture
def no_tmpdir(monkeypatch):
    """As on a Linux machine: the only temporary folder named is Python's own, which the Studio
    keeps on the open catalog's disk."""
    for name in ("TMPDIR", "TEMP", "TMP"):
        monkeypatch.delenv(name, raising=False)
    decode.shutdown()
    yield
    decode.shutdown()


def a_picture(tmp_path) -> Path:
    path = tmp_path / "picture.jpg"
    path.write_bytes(shot(1))
    return path


def test_the_decoder_works_in_no_catalogs_folder(client, project, app, tmp_path, no_tmpdir):
    path = a_picture(tmp_path)
    assert decode.call(importing.read_header, path)
    other = {"name": "B", "path": str(tmp_path / "second")}
    client.post(f"{API}/catalogs", json=other).raise_for_status()
    listed = client.get(f"{API}/catalogs").json()["catalogs"]
    client.post(f"{API}/catalogs/{listed[-1]['id']}/open").raise_for_status()
    decode.shutdown()  # the next call starts a worker, with the other catalog open
    assert decode.call(importing.read_header, path)
    for catalog in (tmp_path / "projects", tmp_path / "second"):
        assert list(catalog.rglob("recce-decode-*")) == []


def test_a_temporary_folder_that_went_away_stops_no_decode(tmp_path, monkeypatch, no_tmpdir):
    gone = tmp_path / "catalog" / ".uploads" / "tmp"
    gone.mkdir(parents=True)
    monkeypatch.setattr(tempfile, "tempdir", str(gone))
    decode.isolate()
    path = a_picture(tmp_path)
    assert decode.call(importing.read_header, path)
    shutil.rmtree(tmp_path / "catalog")
    decode.shutdown()
    assert decode.call(importing.read_header, path)


def test_a_worker_whose_folder_went_is_started_again(tmp_path, no_tmpdir):
    decode.isolate(scratch=tmp_path / "scratch")
    path = a_picture(tmp_path)
    assert decode.call(importing.read_header, path)
    [first] = (tmp_path / "scratch").iterdir()
    shutil.rmtree(tmp_path / "scratch")
    assert decode.call(importing.read_header, path)
    [second] = (tmp_path / "scratch").iterdir()
    assert second.name != first.name


# shutting down while an import runs (found through a test that saw another test's import)


def import_threads() -> set[threading.Thread]:
    return {t for t in threading.enumerate() if t.name.startswith("import-")}


def slow_store(monkeypatch, seconds: float) -> None:
    real = app_mod.store_upload

    def store(*args, **kw):
        time.sleep(seconds)
        return real(*args, **kw)

    monkeypatch.setattr(app_mod, "store_upload", store)


def test_a_studio_that_shuts_down_lets_its_import_finish(tmp_path, monkeypatch):
    slow_store(monkeypatch, 0.5)
    before = import_threads()
    app = make_app(tmp_path)
    with TestClient(app, headers=AUTH) as client:
        project = new_project(client)
        send_all(client, project, {"a.jpg": shot(1), "b.jpg": shot(2)})
    assert not import_threads() - before, "still importing after the shutdown"
    assert stored(app, project) == {sha(shot(1)), sha(shot(2))}


def test_a_shutdown_that_cannot_wait_keeps_the_catalog_its_own(tmp_path, stop, monkeypatch):
    monkeypatch.setattr(app_mod, "SHUTDOWN_WAIT_S", 0.2, raising=False)
    point = stop(app_mod, "store_upload")
    first = make_app(tmp_path)
    with TestClient(first, headers=AUTH) as client:
        project = new_project(client)
        send_all(client, project, {"a.jpg": shot(1)})
        point.wait()
    # Its import is still running: another Studio must not take the same record up.
    second = make_app(tmp_path)
    with TestClient(second, headers=AUTH):
        time.sleep(0.5)
        assert stored(second, project) == set()
    point.release.set()


def test_a_shutdown_starts_no_further_import(tmp_path, monkeypatch):
    monkeypatch.setattr(app_mod, "SHUTDOWN_WAIT_S", 10.0, raising=False)
    slow_store(monkeypatch, 1.5)
    app = make_app(tmp_path)
    with TestClient(app, headers=AUTH) as client:
        project = new_project(client)
        send_all(client, project, {"a.jpg": shot(1)})
        held = app.state.store.get(project)
        [record] = pending.of_project(held)
        other = json.loads(json.dumps(record))
        other["id"], other["staging"] = "upl-zzzzzz", ".uploads/upl-zzzzzz"
        other["runs"][0].update(run_id=None, made=False)
        folder = held.catalog_layout.where(".uploads/upl-zzzzzz")
        folder.mkdir()
        for entry in other["files"]:
            (folder / entry["file"]).write_bytes(shot(2))
            entry["sha256"], entry["bytes"] = sha(shot(2)), len(shot(2))
        pending.save(held, other)
    time.sleep(5)  # long enough for a second import, had one begun
    assert sha(shot(2)) not in stored(app, project), "begun after the shutdown"
    assert [r["id"] for r in pending.of_project(held)] == ["upl-zzzzzz"]


def test_a_stop_is_not_tripped_by_an_import_left_from_elsewhere(monkeypatch, stop):
    called = threading.Event()

    class Owner:
        @staticmethod
        def call():
            called.set()

    go = threading.Event()
    left_over_thread = threading.Thread(target=lambda: (go.wait(5), Owner.call()), daemon=True)
    left_over_thread.start()
    point = stop(Owner, "call")
    go.set()
    left_over_thread.join(5)
    assert called.is_set() and not point.reached.is_set()
