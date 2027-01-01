"""A finished pass with a small made mesh of known answers, and the calls on its shapes."""

import json
import time

import numpy as np
import trimesh

from recon.capture_set import YUP_TO_ZUP
from test_shapes_bodies import block_on_floor

API = "/api/v1"
HELD = {"determined": True, "method": "level camera axes", "from": "how the camera was held"}


def write_ply(path, mesh):
    trimesh.Trimesh(mesh.vertices, mesh.triangles, process=False).export(path)


def write_glb(path, mesh):
    """As a product GLB holds it: y-up."""
    turned = mesh.vertices @ np.array(YUP_TO_ZUP)[:3, :3]
    made = trimesh.Trimesh(turned, mesh.triangles, process=False)
    path.write_bytes(trimesh.exchange.gltf.export_glb(trimesh.Scene(made)))


def fake_pass(app, pid, body=None, state="arbitrary", files=("mesh_dense",), **sheet_more):
    """`files`: which of "mesh_dense" (GLB) and "mesh_ply" (the fused surface) the pass holds."""
    project = app.state.store.get(pid)
    rec, folder = project.new_reconstruction("full")
    products = folder / "products"
    products.mkdir()
    body = block_on_floor() if body is None else body
    listed = []
    if "mesh_dense" in files:
        write_glb(products / "mesh_dense.glb", body)
        listed.append({"kind": "mesh_dense", "file": "products/mesh_dense.glb", "sha256": "d" * 64})
    if "mesh_ply" in files:
        write_ply(products / "mesh.ply", body)
        listed.append({"kind": "mesh_ply", "file": "products/mesh.ply", "sha256": "f" * 64})
    sheet = {"datasheet": 1, "kind": "full", "scale": {"state": state}, "limits": []}
    sheet |= {"frame": {"name": "model", "up": "+z"}, "sfm": {"upright": HELD}}
    sheet |= {"products": listed} | sheet_more
    (folder / "datasheet.json").write_text(json.dumps(sheet))
    project.set_reconstruction_status(rec, "done")
    return rec


def spots(points, **more):
    return [{"at": [float(v) for v in p]} | more for p in points]


def square(x0, x1, y0, y1, z=0.0):
    return spots([[x0, y0, z], [x1, y0, z], [x1, y1, z], [x0, y1, z]])


FLOOR = square(0.1, 0.9, 0.1, 0.9)
# Round the block of block_on_floor, on the floor: 4 model units of volume above, none below.
RIM = square(0.5, 3.5, 0.5, 3.5)


def add(client, pid, rec, kind, shape, on="mesh_dense", **more):
    body = {"reconstruction": rec, "on": on, "kind": kind, "shape": shape} | more
    return client.post(f"{API}/projects/{pid}/shapes", json=body)


def listed(client, pid):
    got = client.get(f"{API}/projects/{pid}/shapes")
    assert got.status_code == 200, got.text
    return got.json()["shapes"]


def waited(client, pid, sid, seconds=90):
    end = time.monotonic() + seconds
    while True:
        (row,) = [r for r in listed(client, pid) if r["id"] == sid]
        if row["state"] != "working":
            return row
        assert time.monotonic() < end, "still working"
        time.sleep(0.05)


def made(client, pid, rec, kind, shape, **more):
    got = add(client, pid, rec, kind, shape, **more)
    assert got.status_code == 201, got.text
    return waited(client, pid, got.json()["id"])


def figures(row):
    return {f["figure"]: f for f in row["figures"]}


def notes(row):
    return {n["code"] for n in row["notes"]}
