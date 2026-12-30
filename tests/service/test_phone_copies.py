"""The phone's results page (recon.service.phone_copies): the light copies of a finished pass's
products and the summary the page reads."""

import io
import json
import os
import subprocess
import sys
import threading
import time
import zipfile
from pathlib import Path

import numpy as np
import pytest
import trimesh
from fastapi.testclient import TestClient
from PIL import Image
from svc_helpers import AUTH, HEADER, make_app, upload

from recon import pointcloud
from recon.service import phone_copies
from recon.service.auth import ROUTES
from recon.stages import external

API = "/api/v1"


def textured_glb(path, divisions=60, pieces=2):
    """A wavy sheet in `pieces` texture charts that share their border vertices' positions."""
    meshes = []
    for k in range(pieces):
        u, v = np.meshgrid(np.linspace(0, 1, divisions), np.linspace(0, 1, divisions))
        xyz = np.column_stack([(u.ravel() + k) / pieces, v.ravel(), 0.05 * np.sin(6 * v.ravel())])
        i = np.arange(divisions * divisions).reshape(divisions, divisions)
        a, b, c, d = i[:-1, :-1], i[:-1, 1:], i[1:, 1:], i[1:, :-1]
        faces = np.concatenate(
            [np.stack(t, axis=-1).reshape(-1, 3) for t in ((a, b, c), (a, c, d))]
        )
        uv = np.column_stack([(u.ravel() + k) / pieces, v.ravel()])
        image = Image.new("RGB", (4096, 1024), (200, 40 * k, 30))
        material = trimesh.visual.material.PBRMaterial(baseColorTexture=image)
        visual = trimesh.visual.TextureVisuals(uv=uv, material=material)
        meshes.append(trimesh.Trimesh(xyz, faces, visual=visual, process=False))
    trimesh.Scene(meshes).export(path)


def cloud_ply(path, count):
    dtype = pointcloud.layout(colours=True, normals=True)
    rows = np.zeros(count, dtype)
    rows["x"] = np.arange(count) / count
    rows["red"] = 200
    with path.open("wb") as out:
        out.write(pointcloud.header_bytes(count, dtype))
        rows.tofile(out)


SPLAT_NAMES = (
    ["f_dc_0", "f_dc_1", "f_dc_2"]
    + [f"f_rest_{i}" for i in range(45)]
    + ["opacity", "rot_0", "rot_1", "rot_2", "rot_3", "scale_0", "scale_1", "scale_2"]
    + ["x", "y", "z"]
)


def splat_ply(path, count):
    """The i-th gaussian covers more than the one before it; `x` says which it is."""
    dtype = np.dtype([(n, "<f4") for n in SPLAT_NAMES])
    rows = np.zeros(count, dtype)
    rows["x"] = np.arange(count)
    rows["scale_0"] = rows["scale_1"] = rows["scale_2"] = np.linspace(-6, -2, count)
    rows["rot_0"] = 1
    rows["opacity"][-1] = np.nan
    with path.open("wb") as out:
        out.write(pointcloud.header_bytes(count, dtype))
        rows.tofile(out)


def test_a_mesh_is_clustered_and_stays_textured_and_whole(tmp_path, monkeypatch):
    src, dst = tmp_path / "mesh.glb", tmp_path / "light.glb"
    textured_glb(src)
    monkeypatch.setattr(phone_copies, "_MESH_TRIES", ((2000, 512),))
    phone_copies.light_mesh(src, dst)

    was = trimesh.load(src, force="scene")
    got = trimesh.load(dst, force="scene")
    faces = sum(len(g.faces) for g in got.geometry.values())
    assert 1000 < faces <= 2000
    assert np.allclose(got.bounds, was.bounds, atol=0.05)
    assert len(got.geometry) == 2
    for g in got.geometry.values():
        assert max(g.visual.material.baseColorTexture.size) == 512
        assert g.visual.uv.min() >= 0 and g.visual.uv.max() <= 1
    assert dst.stat().st_size < src.stat().st_size


def test_a_mesh_keeps_its_texture_coordinates(tmp_path):
    src, dst = tmp_path / "mesh.glb", tmp_path / "light.glb"
    textured_glb(src, divisions=5, pieces=1)
    phone_copies.light_mesh(src, dst)
    was = next(iter(trimesh.load(src, force="scene").geometry.values()))
    got = next(iter(trimesh.load(dst, force="scene").geometry.values()))
    assert np.allclose(got.visual.uv, was.visual.uv, atol=1e-4)


def test_a_cloud_is_thinned_and_loses_its_normals(tmp_path, monkeypatch):
    src, dst = tmp_path / "points.ply", tmp_path / "light.ply"
    cloud_ply(src, 3000)
    monkeypatch.setattr(phone_copies, "POINTS", 1000)
    phone_copies.light_points(src, dst)
    head = pointcloud.header(dst)
    assert 900 <= head.count <= 1000 and head.colours and not head.normals
    assert dst.stat().st_size == head.offset + head.count * head.dtype.itemsize

    cloud_ply(src, 100)  # within the cap: every point, still without normals
    phone_copies.light_points(src, dst)
    head = pointcloud.header(dst)
    assert head.count == 100 and not head.normals


def test_a_splat_keeps_the_gaussians_that_cover_the_most(tmp_path):
    src, dst = tmp_path / "splat.ply", tmp_path / "light.ply"
    splat_ply(src, 1000)
    phone_copies.light_splat(src, dst, cap=100)
    head = pointcloud.header(dst)
    assert head.count == 100
    assert list(head.dtype.names) == list(phone_copies._SPLAT_FIELDS)
    rows = next(pointcloud.chunks(dst, head))
    assert rows["x"].tolist() == list(range(899, 999))  # the last one is not a number
    assert dst.stat().st_size == head.offset + 100 * head.dtype.itemsize


def test_what_is_not_a_splat_is_refused(tmp_path):
    cloud_ply(tmp_path / "points.ply", 10)
    with pytest.raises(ValueError, match="not a gaussian splat"):
        phone_copies.light_splat(tmp_path / "points.ply", tmp_path / "out.ply")


@pytest.fixture
def studio(tmp_path):
    app = make_app(tmp_path)
    with TestClient(app, headers=AUTH) as client:
        yield client, app


def new_project(client, app) -> str:
    pid = client.post(f"{API}/projects", json={"name": "Boat"}).json()["id"]
    run = client.post(f"{API}/projects/{pid}/runs", json={"manifest": HEADER}).json()["run_id"]
    assert upload(client, pid, run, 1).status_code == 202
    assert upload(client, pid, run, 2).status_code == 202
    app.state.drain(pid)
    return pid


def finished_pass(app, pid, kinds=("mesh", "points", "splat"), **sheet):
    project = app.state.store.get(pid)
    rec, folder = project.new_reconstruction("full")
    products = folder / "products"
    products.mkdir()
    photos = [{"run_id": p["run"], "photo_id": p["id"]} for p in project.photos()]
    listed = []
    for kind in kinds:
        name = {"mesh": "mesh.glb", "points": "points.ply", "splat": "splat.ply"}[kind]
        {"mesh": textured_glb, "points": lambda p: cloud_ply(p, 500)}.get(
            kind, lambda p: splat_ply(p, 500)
        )(products / name)
        listed.append({"kind": kind, "file": f"products/{name}"})
    doc = {
        "kind": "full",
        "made_at": "2026-12-23T14:05:00Z",
        "products": listed,
        "inputs": {"photos": photos},
        "registration": {"photos": 2, "registered": 1},
        **sheet,
    }
    (folder / "datasheet.json").write_text(json.dumps(doc))
    camera = photos[0] | {
        "position": [0.0, 0.0, 0.0],
        "rotation": [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
        "width": 64,
        "height": 48,
        "fx": 50.0,
        "fy": 50.0,
        "cx": 32.0,
        "cy": 24.0,
        "model": "PINHOLE",
    }
    (folder / "cameras.json").write_text(
        json.dumps({"cameras": [camera], "points": [[0, 0, 4, 1, 2, 3]]})
    )
    project.set_reconstruction_status(rec, "done")
    return project, rec, folder


def fetched(client, pid, product, headers=None):
    """The answer once the copy is no longer being made."""
    deadline = time.monotonic() + 60
    while True:
        answer = client.get(f"{API}/projects/{pid}/phone/{product}", headers=headers)
        if answer.status_code != 202:
            return answer
        assert answer.json() == {"state": "making"} and time.monotonic() < deadline
        time.sleep(0.05)


def phone_token(client) -> dict:
    code = client.post(f"{API}/pairing/start").json()["code"]
    token = client.post(f"{API}/pair", json={"code": code, "client_name": "p"}).json()["token"]
    return {"Authorization": f"Bearer {token}"}


def test_the_routes_are_a_phones():
    assert ROUTES[("GET", "/api/v1/projects/{project_id}/phone")] == "phone"
    assert ROUTES[("GET", "/api/v1/projects/{project_id}/phone/{product}")] == "phone"


def test_a_phone_reads_the_light_copies_made_once_and_kept_with_the_caches(studio, monkeypatch):
    client, app = studio
    pid = new_project(client, app)
    project, rec, folder = finished_pass(app, pid)
    phone = phone_token(client)
    runs = []
    real = phone_copies.child.run

    def run(*a, **k):
        # This pass's own: a copy another test's pass started may still be under way.
        if folder in Path(a[1]["src"]).parents:
            runs.append(a[2]["kind"])
        return real(*a, **k)

    monkeypatch.setattr(phone_copies.child, "run", run)

    before = client.get(f"{API}/projects/{pid}/phone", headers=phone).json()
    assert [p["id"] for p in before["products"]] == ["mesh", "points", "splat"]
    assert all(p["state"] == "ready" and p["bytes"] is None for p in before["products"])
    originals = sorted(p.name for p in (folder / "products").iterdir())

    for product in ("mesh", "points", "splat"):
        first = fetched(client, pid, product, phone)
        assert first.status_code == 200, first.text
        assert int(first.headers["x-recce-bytes"]) == len(first.content)
        assert int(first.headers["x-recce-full-bytes"]) > 0
        assert client.get(f"{API}/projects/{pid}/phone/{product}").content == first.content
    assert runs == ["mesh", "points", "splat"]

    cache = project.layout.where(f"recce/renditions/phone/{rec}")
    assert project.layout.logical(cache).startswith("recce/renditions/")
    assert len(list(cache.iterdir())) == 6  # each with its size
    assert sorted(p.name for p in (folder / "products").iterdir()) == originals

    after = client.get(f"{API}/projects/{pid}/phone", headers=phone).json()
    assert all(p["bytes"] and p["full_bytes"] for p in after["products"])
    assert after["pass"] == {"reconstruction": rec, "made_at": "2026-12-23T14:05:00Z"}
    assert after["photographs"]["placed"] == 1 and after["photographs"]["sent"] == 2
    assert len(after["photographs"]["unplaced"]) == 1
    assert after["viewpoint"]["depth_m"] == 4.0
    path = after["products"][0]["path"]
    assert client.get(f"{API}/projects/{pid}/files/{path}", headers=phone).status_code == 200


def test_a_new_pass_drops_the_copies_of_the_one_before(studio):
    client, app = studio
    pid = new_project(client, app)
    project, _, _ = finished_pass(app, pid, kinds=("points",))
    assert fetched(client, pid, "points").status_code == 200
    _, second, _ = finished_pass(app, pid, kinds=("points",))
    assert fetched(client, pid, "points").status_code == 200
    held = project.layout.where("recce/renditions/phone")
    assert [p.name for p in held.iterdir()] == [second]


def test_a_failed_extra_is_listed_and_said(studio):
    client, app = studio
    pid = new_project(client, app)
    finished_pass(app, pid, kinds=("mesh",), failed=[{"step": "splat", "error": "out of memory"}])
    got = client.get(f"{API}/projects/{pid}/phone").json()
    assert [(p["id"], p["state"]) for p in got["products"]] == [
        ("mesh", "ready"),
        ("splat", "failed"),
    ]
    assert got["warnings"] == ["Splat failed: out of memory"]


def test_each_failed_step_is_named(studio):
    client, app = studio
    pid = new_project(client, app)
    failed = [
        {"step": s, "error": "out of memory"} for s in ("fused", "textured", "dense", "splat")
    ]
    finished_pass(app, pid, kinds=(), failed=failed)
    got = client.get(f"{API}/projects/{pid}/phone").json()
    assert got["warnings"] == [
        "Mesh failed: out of memory",
        "Textured mesh failed: out of memory",
        "Dense mesh failed: out of memory",
        "Splat failed: out of memory",
    ]
    assert [(p["id"], p["step"]) for p in got["products"]] == [
        ("mesh", "fused"),
        ("points", "dense"),
        ("splat", "splat"),
    ]


def test_a_product_says_its_kind_its_viewing_copy_and_that_it_was_carried(studio):
    client, app = studio
    pid = new_project(client, app)
    carried = [{"step": "dense", "state": "carried"}, {"step": "splat", "state": "made"}]
    _, _, folder = finished_pass(app, pid, kinds=("points", "splat"), product_states=carried)
    textured_glb(folder / "products" / "mesh_dense.glb")
    textured_glb(folder / "products" / "mesh_dense_view.glb")
    sheet = json.loads((folder / "datasheet.json").read_text())
    sheet["products"].insert(
        0,
        {
            "kind": "mesh_dense",
            "file": "products/mesh_dense.glb",
            "view_file": "products/mesh_dense_view.glb",
        },
    )
    (folder / "datasheet.json").write_text(json.dumps(sheet))

    got = client.get(f"{API}/projects/{pid}/phone").json()
    mesh, points, splat = got["products"]
    assert mesh["viewing"] is True and mesh["path"].endswith("mesh_dense_view.glb")
    # The mesh.glb a photographs pass keeps beside its dense mesh stands in for it.
    assert mesh["kind"] in ("mesh", "mesh_dense") and mesh["carried"] is True
    assert points["kind"] == "points" and points["carried"] is True and "viewing" not in points
    assert splat["kind"] == "splat" and "carried" not in splat


def test_the_summary_says_a_pass_is_running_or_that_the_last_one_failed(studio):
    client, app = studio
    pid = new_project(client, app)
    project = app.state.store.get(pid)
    phone = phone_token(client)

    def said():
        return client.get(f"{API}/projects/{pid}/phone", headers=phone).json()

    assert "latest_job" not in said()
    job = project.create_job("full_pass", "http://node")
    assert said()["latest_job"] == {"state": "queued", "progress": 0.0}
    project.update_job(job, "running", 0.4)
    assert said()["latest_job"] == {"state": "running", "progress": 0.4}
    project.update_job(job, "failed", 0.4, error="x" * 400)
    assert said()["latest_job"] == {"state": "failed", "error": "x" * 300}
    assert said()["running"] is False

    finished_pass(app, pid, kinds=("points",))
    assert said()["latest_job"]["state"] == "failed"
    project.update_job(project.create_job("full_pass", "http://node"), "done", 1.0)
    assert "latest_job" not in said()
    project.update_job(project.create_job("full_pass", "http://node"), "cancelled", 0.1)
    assert "latest_job" not in said()


def test_another_projects_id_no_pass_and_no_such_product_are_404(studio):
    client, app = studio
    pid = new_project(client, app)
    assert client.get(f"{API}/projects/{pid}/phone/mesh").status_code == 404
    got = client.get(f"{API}/projects/{pid}/phone").json()
    assert got["pass"] is None and got["products"] == []
    finished_pass(app, pid, kinds=("points",))
    assert client.get(f"{API}/projects/{pid}/phone/splat").status_code == 404
    assert client.get(f"{API}/projects/{pid}/phone/other").status_code == 404
    assert client.get(f"{API}/projects/prj-nothere/phone").status_code == 404
    assert client.get(f"{API}/projects/prj-nothere/phone/points").status_code == 404
    other = new_project(client, app)
    assert client.get(f"{API}/projects/{other}/phone/points").status_code == 404
    assert client.get(f"{API}/projects/{pid}/phone", headers={}).status_code == 200
    with TestClient(app) as bare:
        assert bare.get(f"{API}/projects/{pid}/phone").status_code == 401


def test_a_product_that_cannot_be_read_says_so(studio):
    client, app = studio
    pid = new_project(client, app)
    _, _, folder = finished_pass(app, pid, kinds=("splat",))
    (folder / "products/splat.ply").write_bytes(b"not a splat")
    answer = fetched(client, pid, "splat")
    assert answer.status_code == 422 and answer.json()["detail"] == "not a PLY"


def test_a_project_with_light_copies_exports_and_imports_again(studio, tmp_path):
    client, app = studio
    pid = new_project(client, app)
    finished_pass(app, pid, kinds=("points",))
    assert fetched(client, pid, "points").status_code == 200
    archive = client.get(f"{API}/projects/{pid}/export")
    assert archive.status_code == 200, archive.text
    with zipfile.ZipFile(io.BytesIO(archive.content)) as z:
        assert not [n for n in z.namelist() if "/phone/" in n]
    other = make_app(tmp_path / "other")
    with TestClient(other, headers=AUTH) as there:
        answer = there.post(
            f"{API}/projects/import-archive",
            files={"file": ("p.zip", archive.content, "application/zip")},
        )
        assert answer.status_code == 200, answer.text


@pytest.fixture(autouse=True)
def forgotten():
    phone_copies._making.clear()
    phone_copies._failed.clear()


class Children:
    """A stand-in for `child.run` that holds each child until let go."""

    def __init__(self, monkeypatch, fail: str = "") -> None:
        self.go, self.fail = threading.Event(), fail
        self.started, self.stopped, self.running, self.most = [], [], 0, 0
        monkeypatch.setattr(phone_copies.child, "run", self.run)

    def run(self, stage, inputs, params, work, *, stop, measured, **_):
        self.started.append(params["kind"])
        self.running += 1
        self.most = max(self.most, self.running)
        try:
            while not self.go.wait(0.02):
                measured(0)
                if stop.is_set():
                    self.stopped.append(params["kind"])
                    raise external.StoppedError
            if self.fail:
                raise phone_copies.child.StageError(self.fail)
            (work / "out").write_bytes(b"made " + params["kind"].encode())
            return {"out": work / "out"}
        finally:
            self.running -= 1


def until(condition) -> None:
    deadline = time.monotonic() + 30
    while not condition():
        assert time.monotonic() < deadline
        time.sleep(0.02)


def test_two_children_at_once_and_one_nobody_asks_about_is_stopped(studio, monkeypatch):
    client, app = studio
    pid = new_project(client, app)
    finished_pass(app, pid)
    children = Children(monkeypatch)
    monkeypatch.setattr(phone_copies, "_ANSWER_WITHIN_S", 0.05)
    for product in ("mesh", "points", "splat"):
        assert client.get(f"{API}/projects/{pid}/phone/{product}").status_code == 202
    until(lambda: children.running == 2)
    assert len(children.started) == 2
    time.sleep(0.3)  # all three were last asked about longer ago than the limit set now
    monkeypatch.setattr(phone_copies, "_ABANDON_S", 0.1)
    until(lambda: not any(not j.done.is_set() for j in phone_copies._making.values()))
    assert children.most == 2 and sorted(children.stopped) == sorted(children.started)
    assert len(children.started) == 2  # the third gave up while it waited
    assert not phone_copies._failed

    monkeypatch.setattr(phone_copies, "_ABANDON_S", 15.0)
    children.go.set()
    assert fetched(client, pid, "splat").content == b"made splat"


def test_a_copy_that_failed_is_not_made_again(studio, monkeypatch):
    client, app = studio
    pid = new_project(client, app)
    _, _, folder = finished_pass(app, pid, kinds=("points",))
    children = Children(monkeypatch, fail="the stage ran out")
    children.go.set()
    for _ in range(3):
        answer = fetched(client, pid, "points")
        assert answer.status_code == 422 and answer.json()["detail"] == "the stage ran out"
    assert children.started == ["points"]
    with (folder / "products/points.ply").open("ab") as fh:
        fh.write(b"another file")
    assert fetched(client, pid, "points").status_code == 422
    assert children.started == ["points", "points"]


def test_a_cut_short_or_empty_copy_is_made_again(studio):
    client, app = studio
    pid = new_project(client, app)
    project, rec, _ = finished_pass(app, pid, kinds=("points",))
    whole = fetched(client, pid, "points").content
    held = next(project.layout.where(f"recce/renditions/phone/{rec}").glob("*.ply"))
    for spoiled in (whole[:-7], b""):
        held.write_bytes(spoiled)
        listed = client.get(f"{API}/projects/{pid}/phone").json()["products"]
        assert listed[0]["bytes"] is None
        assert fetched(client, pid, "points").content == whole


def test_what_a_killed_studio_left_is_removed_and_nothing_of_a_live_one(
    studio, tmp_path, monkeypatch
):
    client, app = studio
    staging = tmp_path / "home" / "phone-staging"
    gone = subprocess.Popen([sys.executable, "-c", ""])
    gone.wait()
    dead = staging / f"recce-phone-{gone.pid}-x"
    alive = staging / f"recce-phone-{os.getpid()}-x"
    dead.mkdir()
    alive.mkdir()
    phone_copies._sweep_staging()
    assert not dead.exists() and alive.exists()

    pid = new_project(client, app)
    project, rec, _ = finished_pass(app, pid, kinds=("points",))
    left = project.layout.where(f"recce/renditions/phone/{rec}")
    (left / ".making-old").mkdir(parents=True)
    assert fetched(client, pid, "points").status_code == 200
    assert not (left / ".making-old").exists()


def made(count: int) -> None:
    until(lambda: len(phone_copies._making) == count)
    until(lambda: all(j.done.is_set() for j in phone_copies._making.values()))


def test_a_pass_that_comes_home_does_not_wait_for_its_copies(studio, monkeypatch):
    client, app = studio
    pid = new_project(client, app)
    project, _, folder = finished_pass(app, pid)
    sheet = json.loads((folder / "datasheet.json").read_text())
    children = Children(monkeypatch)
    monkeypatch.setattr(phone_copies, "_ABANDON_S", 0.0)  # nobody asks, and none is stopped
    passing = threading.Thread(target=phone_copies.after_pass, args=(project, folder, sheet))
    passing.start()
    passing.join(10)
    waited = passing.is_alive()
    children.go.set()
    passing.join(30)
    assert not waited, "the pass waited for its light copies"
    made(3)
    assert not children.stopped and sorted(children.started) == ["mesh", "points", "splat"]


def test_the_copies_of_a_pass_are_put_in_by_the_next_request(studio):
    client, app = studio
    pid = new_project(client, app)
    project, rec, folder = finished_pass(app, pid)
    sheet = json.loads((folder / "datasheet.json").read_text())
    phone_copies.after_pass(project, folder, sheet)
    made(3)
    # Nothing is written into the catalog by the pass's own threads.
    assert not list(project.layout.where(f"recce/renditions/phone/{rec}").glob("*"))
    listed = client.get(f"{API}/projects/{pid}/phone").json()["products"]
    assert [p["id"] for p in listed] == ["mesh", "points", "splat"]
    assert all(p["bytes"] for p in listed)


def test_copies_that_cannot_be_made_do_not_fail_the_pass(studio, monkeypatch):
    client, app = studio
    pid = new_project(client, app)
    project, _, folder = finished_pass(app, pid)
    sheet = json.loads((folder / "datasheet.json").read_text())
    children = Children(monkeypatch, fail="no")
    children.go.set()
    phone_copies.after_pass(project, folder, sheet)
    until(lambda: len(phone_copies._failed) == 3)
    listed = client.get(f"{API}/projects/{pid}/phone").json()["products"]
    assert all(p["bytes"] is None for p in listed)

    def broken(*_):
        raise RuntimeError("anything at all")

    monkeypatch.setattr(phone_copies, "_sources", broken)
    phone_copies.after_pass(project, folder, sheet)


# restored: a concurrent edit of this file dropped these (the code they pin is unchanged)


LIDAR = {
    "registration": {"photos": 102, "registered": 102},
    "scale": {"state": "metric-from-priors"},
    "mesh": {
        "poses": "prior",
        "bbox_min": [-3.7, -3.5, -0.1],
        "bbox_max": [3.7, 3.5, 3.0],
        "unit": "m",
    },
}


def lidar_pass(client, app, sheet) -> dict:
    pid = new_project(client, app)
    _, _, folder = finished_pass(app, pid, kinds=("mesh",), **sheet)
    (folder / "cameras.json").unlink()
    return client.get(f"{API}/projects/{pid}/phone").json()


def test_a_pass_at_the_phones_poses_is_summed_up_from_its_datasheet(studio):
    got = lidar_pass(*studio, LIDAR)
    said = got["photographs"]
    assert (said["sent"], said["added"], said["removed"]) == (2, 0, 0) and "placed" not in said
    assert got["line"] == (
        "102 of 102 photographs used · positions from the phone · about 7.4 \u00d7 7.0 \u00d7 3.1 m"
    )


def test_a_size_that_is_not_in_metres_is_not_given(studio):
    got = lidar_pass(*studio, LIDAR | {"scale": {"state": "arbitrary"}})
    assert got["line"] == "102 of 102 photographs used · positions from the phone · size unknown"


def test_a_photographs_pass_keeps_its_own_line(studio):
    client, app = studio
    pid = new_project(client, app)
    finished_pass(app, pid, kinds=("mesh",))
    got = client.get(f"{API}/projects/{pid}/phone").json()
    assert got["photographs"]["placed"] == 1 and got["line"] is None


def test_a_pass_at_the_phones_poses_goes_out_of_date(studio):
    client, app = studio
    pid = new_project(client, app)
    _, _, folder = finished_pass(app, pid, kinds=("mesh",), **LIDAR)
    (folder / "cameras.json").unlink()
    run = app.state.store.get(pid).run_ids()[0]
    assert upload(client, pid, run, 3).status_code == 202
    app.state.drain(pid)
    one = f"{API}/projects/{pid}/photos"
    client.patch(
        one, json={"photos": [{"run_id": run, "photo_id": "000001.png"}], "flag": "rejected"}
    ).raise_for_status()
    said = client.get(f"{API}/projects/{pid}/phone").json()
    got = said["photographs"]
    assert (got["sent"], got["added"], got["removed"]) == (2, 1, 1)
    assert "placed" not in got and got["unplaced"] == []
    assert said["line"].startswith("102 of 102 photographs used")


def test_the_staging_folder_is_never_pythons_own_temporary_folder(tmp_path, monkeypatch):
    """Asking Python for its folder would set it for the process, and the Studio keeps that one on
    the open catalog's disk. Copies are made under the Studio's home, or else the data folder."""
    import tempfile

    monkeypatch.setattr(tempfile, "tempdir", None)
    monkeypatch.setattr(phone_copies, "_staging", None)
    assert phone_copies._staging_base() == tmp_path / "data" / "phone-staging"
    phone_copies._sweep_staging()
    assert tempfile.tempdir is None
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "catalog" / ".uploads" / "tmp"))
    monkeypatch.setattr(phone_copies, "_staging", tmp_path / "home" / "phone-staging")
    assert phone_copies._staging_base() == tmp_path / "home" / "phone-staging"
