"""The phone's results page (recon.service.phone_copies): the light copies of a finished pass's
products and the summary the page reads."""

import io
import json
import zipfile

import numpy as np
import pytest
import trimesh
from fastapi.testclient import TestClient
from PIL import Image
from svc_helpers import AUTH, HEADER, make_app, upload

from recon import pointcloud
from recon.service import phone_copies
from recon.service.auth import ROUTES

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
    monkeypatch.setattr(
        phone_copies.child, "run", lambda *a, **k: runs.append(a[2]["kind"]) or real(*a, **k)
    )

    before = client.get(f"{API}/projects/{pid}/phone", headers=phone).json()
    assert [p["id"] for p in before["products"]] == ["mesh", "points", "splat"]
    assert all(p["state"] == "ready" and p["bytes"] is None for p in before["products"])
    originals = sorted(p.name for p in (folder / "products").iterdir())

    for product in ("mesh", "points", "splat"):
        first = client.get(f"{API}/projects/{pid}/phone/{product}", headers=phone)
        assert first.status_code == 200, first.text
        assert int(first.headers["x-recce-bytes"]) == len(first.content)
        assert int(first.headers["x-recce-full-bytes"]) > 0
        assert client.get(f"{API}/projects/{pid}/phone/{product}").content == first.content
    assert runs == ["mesh", "points", "splat"]

    cache = project.layout.where(f"recce/renditions/phone/{rec}")
    assert project.layout.logical(cache).startswith("recce/renditions/")
    assert len(list(cache.iterdir())) == 3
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
    assert client.get(f"{API}/projects/{pid}/phone/points").status_code == 200
    _, second, _ = finished_pass(app, pid, kinds=("points",))
    assert client.get(f"{API}/projects/{pid}/phone/points").status_code == 200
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
    answer = client.get(f"{API}/projects/{pid}/phone/splat")
    assert answer.status_code == 422 and "light copy" in answer.json()["detail"]


def test_a_project_with_light_copies_exports_and_imports_again(studio, tmp_path):
    client, app = studio
    pid = new_project(client, app)
    finished_pass(app, pid, kinds=("points",))
    assert client.get(f"{API}/projects/{pid}/phone/points").status_code == 200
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
