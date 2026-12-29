"""A full pass prepares several photographs at once, and sends what it sent one at a time."""

import threading
import time

import httpx
import pytest
from PIL import Image
from test_working_images import Blobs, photo, project_of

from recon import decode, side_by_side
from recon.develop import Recipe
from recon.project import inventory
from recon.service import fullpass as fp
from recon.service import renditions

PHOTOS = 8


@pytest.fixture
def four(monkeypatch):
    """Four at once, whatever machine runs the tests."""
    monkeypatch.setattr(side_by_side, "how_many", lambda *a: 4)


def a_project(tmp_path):
    return project_of(tmp_path, [photo(level=20 * i) for i in range(1, PHOTOS + 1)])


def sent_by(project, publish=lambda *a: None):
    server = Blobs()
    return fp.job_inputs(project, server.client, {}, publish), server


def test_photographs_are_prepared_at_once(tmp_path, monkeypatch, four):
    project, _ = a_project(tmp_path)
    together, copy = threading.Barrier(4, timeout=10), fp._copy

    def held(*args):
        together.wait()
        return copy(*args)

    monkeypatch.setattr(fp, "_copy", held)

    inputs, _ = sent_by(project)

    assert len(inputs["working_images"]) == PHOTOS


def test_what_is_sent_is_what_one_at_a_time_sends_in_its_order(tmp_path, monkeypatch):
    project, run = a_project(tmp_path)
    (project.run_dir(run) / "images" / "000003.jpeg").unlink()
    monkeypatch.setattr(fp, "OMITTED_SHARE", 1.0)
    copy, progress = fp._copy, []

    def the_first_last(path, *args):
        time.sleep(0.2 if path.name == "000001.jpeg" else 0)
        return copy(path, *args)

    monkeypatch.setattr(side_by_side, "how_many", lambda *a: 1)
    one, one_server = sent_by(project)
    monkeypatch.setattr(side_by_side, "how_many", lambda *a: 4)
    monkeypatch.setattr(fp, "_copy", the_first_last)
    many, many_server = sent_by(project, lambda state, at: progress.append(at))

    assert many == one and many_server.blobs == one_server.blobs
    assert [e["id"] for e in many["omitted"]] == [f"{run}/000003.jpeg"]
    assert progress == [fp.UPLOAD_SHARE * (i + 1) / PHOTOS for i in range(PHOTOS)]


class Counted(Blobs):
    """A server that says how many uploads it has at once, and refuses the named ones."""

    def __init__(self, refuse: dict[str, str] | None = None) -> None:
        super().__init__()
        self.lock = threading.Lock()
        self.now = self.most = self.puts = 0
        self.refuse = refuse or {}

    def handle(self, request: httpx.Request) -> httpx.Response:
        if request.method != "PUT":
            return super().handle(request)
        with self.lock:
            self.puts += 1
            self.now += 1
            self.most = max(self.most, self.now)
        try:
            time.sleep(0.05)
            if why := self.refuse.get(request.url.path.rsplit("/", 1)[1]):
                return httpx.Response(507, json={"detail": why})
            return super().handle(request)
        finally:
            with self.lock:
                self.now -= 1


def test_the_first_refused_upload_ends_the_pass_and_leaves_nothing_running(tmp_path, four):
    project, _ = a_project(tmp_path)
    inputs, _ = sent_by(project)
    shas = [e["sha256"] for e in inputs["working_images"]]
    server = Counted({shas[1]: "the first refused", shas[2]: "a later one"})

    with pytest.raises(fp.ServerError, match="the first refused"):
        fp.job_inputs(project, server.client, {}, lambda *a: None)

    assert server.now == 0 and server.puts < PHOTOS
    assert not [t for t in threading.enumerate() if t.name.startswith(side_by_side.THREADS)]
    assert server.most > 1


def test_a_cancel_stops_the_uploads(tmp_path, four):
    project, _ = a_project(tmp_path)
    server = Counted()

    def cancelled(*args):
        raise fp.JobCancelledError("on request")

    with pytest.raises(fp.JobCancelledError, match="on request"):
        fp.job_inputs(project, server.client, {}, cancelled)

    at_the_end = server.puts
    time.sleep(0.2)
    assert server.puts == at_the_end < PHOTOS and server.now == 0


def test_developing_leaves_a_decode_worker_for_the_person(tmp_path, monkeypatch, four):
    """A developed photograph is made through the decode pool, as an import's work."""
    project, _ = a_project(tmp_path)
    lock, seen = threading.Lock(), {"now": 0, "most": 0, "as_import": set()}

    def developed(project, run_id, photo_id, long_side=None):
        with lock:
            seen["now"] += 1
            seen["most"] = max(seen["most"], seen["now"])
            seen["as_import"].add(getattr(decode._context, "importing", False))
        time.sleep(0.1)
        with lock:
            seen["now"] -= 1
        out = tmp_path / f"{photo_id}.developed.jpg"
        Image.new("RGB", (64, 48)).save(out)
        return out

    monkeypatch.setattr(renditions, "developed_path", developed)
    monkeypatch.setattr(renditions, "recipe_key", lambda *a: Recipe(exposure=1).key())

    sent_by(project)

    assert seen["most"] == decode.WORKERS - 1 and seen["as_import"] == {True}


def test_an_ended_pass_develops_nothing_that_was_waiting_its_turn(tmp_path, monkeypatch):
    project, _ = a_project(tmp_path)
    calls, ended = [], threading.Event()
    ended.set()
    monkeypatch.setattr(renditions, "developed_path", lambda *a, **k: calls.append(a))

    with pytest.raises(fp.JobCancelledError):
        fp._working_image(project, project.photos()[0], 1600, stop=ended)

    assert not calls


def test_originals_are_hashed_at_once_and_said_in_order(tmp_path, monkeypatch, four):
    project, run = a_project(tmp_path)
    images = project.run_dir(run) / "images"
    for name in ("000002.jpeg", "000006.jpeg"):
        (images / name).write_bytes(b"changed")
    (images / "000004.jpeg").unlink()
    together, hashed = threading.Barrier(3, timeout=10), inventory.sha256_file

    def held(path):
        if path.name in ("000001.jpeg", "000002.jpeg", "000003.jpeg"):
            together.wait()
        time.sleep(0.1 if path.name == "000002.jpeg" else 0)
        return hashed(path)

    monkeypatch.setattr(inventory, "sha256_file", held)
    progress = []

    found = inventory.verify_files(project, lambda done, total: progress.append((done, total)))

    assert [e["id"] for e in found["mismatch"]] == ["000002.jpeg", "000006.jpeg"]
    assert [e["id"] for e in found["missing"]] == ["000004.jpeg"]
    assert (found["checked"], found["ok"]) == (PHOTOS, PHOTOS - 3)
    assert progress == [(i, PHOTOS) for i in range(1, PHOTOS + 1)]
