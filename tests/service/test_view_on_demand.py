"""A pass stored without a viewing copy gets one when the Studio is asked for it."""

import io
import json
import threading
import time
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from svc_helpers import AUTH, make_app
from test_mesh_view import FACES, TexturedFarm, loaded, small_target  # noqa: F401
from test_phone_copies import splat_ply
from test_points import API, PHOTOS_ONLY, full, products_of, project, sheet_of

from recon import pointcloud
from recon.service import passes, phone_copies, view_copies
from recon.stages import external

REAL = phone_copies.view_mesh


def quick(full_file, view, stop=None):
    view.write_bytes(b"a light copy")
    return True


class Maker:
    """`view_mesh`, counted, and held back until the test lets it go; `make` does the work."""

    def __init__(self):
        self.make = quick
        self.calls = self.at_once = self.most = 0
        self.go = threading.Event()
        self.go.set()
        self._lock = threading.Lock()

    def __call__(self, full_file, view, stop=None):
        with self._lock:
            self.calls += 1
            self.at_once += 1
            self.most = max(self.most, self.at_once)
        try:
            assert self.go.wait(30)
            return self.make(full_file, view, stop)
        finally:
            with self._lock:
                self.at_once -= 1


@pytest.fixture(autouse=True)
def no_copy_left():
    """The copies are the module's: none runs on, or is remembered, into the next test."""
    yield
    for job in list(view_copies._making.values()):
        job.stop.set()
        assert job.done.wait(60)
    view_copies._making.clear()


class SplatFarm(TexturedFarm):
    splat = b"a splat"

    def _outputs(self, task):
        made = super()._outputs(task)
        if task["stage"] == "splat/brush":
            made["splat_ply"] = self.splat
        return made


@pytest.fixture
def farm(tmp_path):
    return SplatFarm(tmp_path)


@pytest.fixture
def studio(tmp_path, farm):
    app = make_app(tmp_path / "studio", server_client_factory=farm.client, poll_interval_s=0.01)
    with TestClient(app, headers=AUTH) as c:
        yield c


def old_pass(studio, farm, monkeypatch) -> str:
    """A finished pass as one stored before viewing copies were made."""
    monkeypatch.setattr(phone_copies, "view_mesh", lambda *_: False)
    pid, _ = project(studio, "camera")
    full(studio, farm, pid)
    monkeypatch.setattr(phone_copies, "view_mesh", REAL)
    return pid


@pytest.fixture
def maker(monkeypatch):
    held = Maker()
    yield held
    held.go.set()


def use(monkeypatch, maker):
    monkeypatch.setattr(phone_copies, "view_mesh", maker)


def settled(studio, pid, kind="mesh_dense") -> dict:
    """The product as listed once no copy of it is being made."""
    for _ in range(600):
        listed = products_of(sheet_of(studio, pid))[kind]
        if not listed.get("view_making"):
            return listed
        time.sleep(0.05)
    raise AssertionError("still making")


def stored(studio, pid) -> Path:
    runtime_project = studio.app.state.store.get(pid)
    return runtime_project.latest_reconstruction("full", status="done")


def test_the_first_opening_does_not_wait_and_a_later_one_has_the_copy(
    studio, farm, monkeypatch, maker
):
    farm.node("x3", PHOTOS_ONLY)
    pid = old_pass(studio, farm, monkeypatch)
    rec = stored(studio, pid)
    record = (rec / "datasheet.json").read_bytes()
    use(monkeypatch, maker)
    maker.make = REAL
    maker.go.clear()

    listed = products_of(sheet_of(studio, pid))
    for kind in ("mesh_dense", "mesh"):
        assert listed[kind]["view_making"] is True and "view_path" not in listed[kind]
        assert listed[kind]["bytes"] == len(farm.dense)
    sheet_of(studio, pid)
    assert not (rec / "products" / "mesh_dense_view.glb").exists()
    maker.go.set()

    dense = settled(studio, pid)
    assert dense["view_path"].endswith("products/mesh_dense_view.glb")
    assert dense["view_file"] == "products/mesh_dense_view.glb"
    assert dense["bytes"] == len(farm.dense)
    again = products_of(sheet_of(studio, pid))
    assert again["mesh"]["view_path"] == dense["view_path"]
    view = studio.get(f"{API}/projects/{pid}/files/{dense['view_path']}").content
    assert sum(len(p.faces) for p in loaded(view)) <= FACES
    assert maker.calls == 1
    assert (rec / "datasheet.json").read_bytes() == record
    assert not list(rec.rglob("*.part"))
    assert not list(phone_copies._staging_base().glob("recce-phone-*"))


def test_the_copy_does_not_make_the_pass_picture_stale(studio, farm, monkeypatch, maker):
    farm.node("x3", PHOTOS_ONLY)
    pid = old_pass(studio, farm, monkeypatch)
    use(monkeypatch, maker)
    rec = stored(studio, pid)
    passes.keep_picture(rec, b"jpeg")
    sheet_of(studio, pid)
    assert settled(studio, pid)["view_path"]
    assert passes.picture_of(rec)["picture_stale"] is False


def test_a_copy_that_cannot_be_made_is_not_tried_at_every_opening(studio, farm, monkeypatch, maker):
    farm.node("x3", PHOTOS_ONLY)
    pid = old_pass(studio, farm, monkeypatch)
    # Unreadable rather than too large for a memory limit, which is only looked at now and then.
    (stored(studio, pid) / "products" / "mesh_dense.glb").write_bytes(b"not a mesh")
    use(monkeypatch, maker)
    maker.make = REAL
    sheet_of(studio, pid)
    dense = settled(studio, pid)
    assert dense["path"] and "view_path" not in dense
    assert "view_making" not in products_of(sheet_of(studio, pid))["mesh_dense"]
    assert maker.calls == 1
    assert not (stored(studio, pid) / "products" / "mesh_dense_view.glb").exists()


def test_a_full_disk_leaves_no_part_of_a_copy(studio, farm, monkeypatch, maker):
    farm.node("x3", PHOTOS_ONLY)
    pid = old_pass(studio, farm, monkeypatch)
    use(monkeypatch, maker)

    def full_disk(src, dst, *_):
        dst.write(src.read(100))
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(view_copies.shutil, "copyfileobj", full_disk)
    sheet_of(studio, pid)
    assert "view_path" not in settled(studio, pid)
    sheet_of(studio, pid)
    assert maker.calls == 1
    rec = stored(studio, pid)
    assert not list((rec / "products").glob("mesh_dense_view*"))


def test_one_is_made_at_a_time_and_none_while_the_project_stores_a_pass(
    studio, farm, monkeypatch, maker
):
    farm.node("x3", PHOTOS_ONLY)
    first = old_pass(studio, farm, monkeypatch)
    second = old_pass(studio, farm, monkeypatch)
    use(monkeypatch, maker)
    with view_copies.storing(studio.app.state.store.get(first)):
        assert products_of(sheet_of(studio, first))["mesh_dense"]["view_making"]
        time.sleep(0.5)
        assert maker.calls == 0
    maker.go.clear()
    sheet_of(studio, second)
    time.sleep(0.5)
    assert maker.calls == 1
    maker.go.set()
    assert settled(studio, first)["view_path"] and settled(studio, second)["view_path"]
    assert maker.most == 1 and maker.calls == 2


def test_a_phone_and_a_light_mesh_start_nothing(studio, farm, monkeypatch, maker):
    farm.node("x3", PHOTOS_ONLY)
    pid = old_pass(studio, farm, monkeypatch)
    use(monkeypatch, maker)
    code = studio.post(f"{API}/pairing/start").json()["code"]
    token = studio.post(f"{API}/pair", json={"code": code}).json()["token"]
    r = studio.get(f"{API}/projects/{pid}/datasheet", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200, r.text
    assert "view_making" not in json.dumps(r.json()) and "view_path" not in json.dumps(r.json())
    monkeypatch.setattr(phone_copies, "VIEW_FACES", 10_000_000)
    assert "view_making" not in products_of(sheet_of(studio, pid))["mesh_dense"]
    time.sleep(0.2)
    assert maker.calls == 0


def test_the_phones_results_page_still_offers_the_full_file(studio, farm, monkeypatch, maker):
    farm.node("x3", PHOTOS_ONLY)
    pid = old_pass(studio, farm, monkeypatch)
    use(monkeypatch, maker)
    sheet_of(studio, pid)
    assert settled(studio, pid)["view_path"]
    r = studio.get(f"{API}/projects/{pid}/phone")
    [mesh] = [p for p in r.json()["products"] if p["id"] == "mesh"]
    assert not mesh["path"].endswith("mesh_dense_view.glb")


def free(lock) -> bool:
    if not lock.acquire(timeout=5):
        return False
    lock.release()
    return True


def test_a_pass_being_stored_stops_a_running_copy_which_is_made_later(studio, farm, monkeypatch):
    farm.node("x3", PHOTOS_ONLY)
    pid = old_pass(studio, farm, monkeypatch)
    running, over, runs = threading.Event(), threading.Event(), []

    def child_run(stage, inputs, params, workdir, *, stop=None, **_):
        runs.append(1)
        if len(runs) == 1:
            running.set()
            if (stop or over).wait(20):
                raise external.StoppedError
        made = workdir / "view.glb"
        made.write_bytes(b"a light copy")
        return {"out": made}

    monkeypatch.setattr(phone_copies.child, "run", child_run)
    sheet_of(studio, pid)
    assert running.wait(10)
    try:
        # Another project's pass too: the lock is the Studio's.
        with view_copies.storing(studio.app.state.store.get(project(studio, "camera")[0])):
            assert free(view_copies.ONE), "the pass being stored waits for the copy"
            sheet_of(studio, pid)
            time.sleep(0.5)
            assert len(runs) == 1
    finally:
        over.set()
    assert settled(studio, pid)["view_path"] and len(runs) == 2


def test_a_pass_being_stored_does_not_wait_for_a_copy_that_waits_its_turn(
    studio, farm, monkeypatch
):
    farm.node("x3", PHOTOS_ONLY)
    pid = old_pass(studio, farm, monkeypatch)
    slots = [phone_copies._slots.acquire(timeout=10) for _ in range(phone_copies._MAKERS_AT_ONCE)]
    try:
        assert all(slots)
        sheet_of(studio, pid)
        deadline = time.monotonic() + 5
        while not view_copies.ONE.locked() and time.monotonic() < deadline:
            time.sleep(0.01)
        assert view_copies.ONE.locked()
        with view_copies.storing(studio.app.state.store.get(pid)):
            assert free(view_copies.ONE), "the pass being stored waits for the copy"
    finally:
        for _ in [s for s in slots if s]:
            phone_copies._slots.release()


def test_an_offer_without_a_pass_folder_does_not_raise(studio, farm, monkeypatch):
    farm.node("x3", PHOTOS_ONLY)
    pid = old_pass(studio, farm, monkeypatch)
    sheet = {"products": [{"kind": "mesh_dense", "path": "somewhere"}]}
    view_copies.offer(studio.app.state.store.get(pid), None, sheet)
    assert sheet == {"products": [{"kind": "mesh_dense", "path": "somewhere"}]}


def test_a_made_copy_is_put_in_once_the_disk_has_room_again(studio, farm, monkeypatch, maker):
    farm.node("x3", PHOTOS_ONLY)
    pid = old_pass(studio, farm, monkeypatch)
    use(monkeypatch, maker)
    real_copy = view_copies.shutil.copyfileobj

    def full_disk(src, dst, *_):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(view_copies.shutil, "copyfileobj", full_disk)
    sheet_of(studio, pid)
    assert "view_path" not in settled(studio, pid)

    monkeypatch.setattr(view_copies.shutil, "copyfileobj", real_copy)
    assert settled(studio, pid)["view_path"].endswith("mesh_dense_view.glb")
    assert maker.calls == 1


def test_a_copy_that_ends_after_it_was_stopped_leaves_nothing(tmp_path, monkeypatch):
    def ends_all_the_same(full_file, view, stop=None):
        assert stop.wait(20)
        return quick(full_file, view)

    monkeypatch.setattr(phone_copies, "view_mesh", ends_all_the_same)
    job = view_copies._Making(tmp_path / "mesh_dense.glb")
    job.stop.set()

    assert job.done.wait(20)
    assert not job.work.exists()


def splat_pass(studio, farm, monkeypatch, tmp_path, count=1000) -> str:
    """A finished pass with a splat of `count` gaussians."""
    splat_ply(tmp_path / "splat.ply", count)
    farm.splat = (tmp_path / "splat.ply").read_bytes()
    farm.node("x3", PHOTOS_ONLY)
    farm.node("mbp", ["splat/brush"])
    monkeypatch.setattr(phone_copies, "view_mesh", lambda *_: False)
    pid, _ = project(studio)
    full(studio, farm, pid)
    monkeypatch.setattr(phone_copies, "view_mesh", REAL)
    return pid


def test_a_large_splat_gets_a_viewing_copy_and_stays_what_it_was(
    studio, farm, monkeypatch, tmp_path
):
    pid = splat_pass(studio, farm, monkeypatch, tmp_path)
    monkeypatch.setattr(phone_copies, "STUDIO_SPLATS", 100)
    rec = stored(studio, pid)
    record = (rec / "datasheet.json").read_bytes()
    passes.keep_picture(rec, b"jpeg")

    first = products_of(sheet_of(studio, pid))["splat"]
    assert first["view_making"] is True and "view_path" not in first
    assert first["bytes"] == len(farm.splat)
    splat = settled(studio, pid, "splat")
    assert splat["view_file"] == "products/splat_view.ply"
    assert splat["view_path"].endswith("products/splat_view.ply")
    assert splat["path"].endswith("products/splat.ply") and splat["bytes"] == len(farm.splat)

    head = pointcloud.header(rec / "products" / "splat_view.ply")
    assert head.count == 100
    assert list(head.dtype.names) == list(phone_copies._SPLAT_FIELDS)
    served = studio.get(f"{API}/projects/{pid}/files/{splat['view_path']}").content
    assert served == (rec / "products" / "splat_view.ply").read_bytes()
    assert (rec / "products" / "splat.ply").read_bytes() == farm.splat
    assert (rec / "datasheet.json").read_bytes() == record
    assert passes.picture_of(rec)["picture_stale"] is False
    listed = studio.get(f"{API}/projects/{pid}/phone").json()["products"]
    [phone] = [p for p in listed if p["id"] == "splat"]
    assert phone["path"].endswith("products/splat.ply") and phone["full_bytes"] == len(farm.splat)
    assert not list(phone_copies._staging_base().glob("recce-phone-*"))


def test_a_splat_that_loads_quickly_as_it_is_gets_no_copy(studio, farm, monkeypatch, tmp_path):
    pid = splat_pass(studio, farm, monkeypatch, tmp_path)
    splat = products_of(sheet_of(studio, pid))["splat"]
    assert "view_making" not in splat and "view_path" not in splat
    assert not (stored(studio, pid) / "products" / "splat_view.ply").exists()


def test_an_export_leaves_the_viewing_copies_out_and_an_import_makes_them_again(
    studio, farm, monkeypatch, tmp_path
):
    # A pass stored with its mesh's copy, and a splat whose copy was asked for since.
    splat_ply(tmp_path / "splat.ply", 1000)
    farm.splat = (tmp_path / "splat.ply").read_bytes()
    farm.node("x3", PHOTOS_ONLY)
    farm.node("mbp", ["splat/brush"])
    monkeypatch.setattr(phone_copies, "STUDIO_SPLATS", 100)
    pid, _ = project(studio)
    full(studio, farm, pid)
    for kind in ("mesh_dense", "splat"):
        assert settled(studio, pid, kind)["view_path"]
    copies = {"mesh_dense_view.glb", "splat_view.ply"}
    assert copies <= {p.name for p in (stored(studio, pid) / "products").iterdir()}

    archive = studio.get(f"{API}/projects/{pid}/export?results=true")
    assert archive.status_code == 200, archive.text
    held = {Path(n).name for n in zipfile.ZipFile(io.BytesIO(archive.content)).namelist()}
    assert not copies & held
    assert {"mesh_dense.glb", "splat.ply", "datasheet.json"} <= held

    other = make_app(tmp_path / "other")
    with TestClient(other, headers=AUTH) as there:
        sent = {"file": ("p.zip", archive.content, "application/zip")}
        r = there.post(f"{API}/projects/import-archive", files=sent)
        assert r.status_code == 200, r.text
        copy = r.json()["id"]
        for kind in ("mesh_dense", "splat"):
            product = settled(there, copy, kind)
            got = there.get(f"{API}/projects/{copy}/files/{product['view_path']}")
            assert got.status_code == 200, got.text
