"""The dense mesh's viewing copy: made with a pass, listed, carried over, never the pass's cost."""

import json

import pytest
import trimesh
from fastapi.testclient import TestClient
from PIL import Image
from svc_helpers import AUTH, make_app
from test_phone_copies import textured_glb
from test_points import API, PHOTOS_ONLY, Farm, finish, full, products_of, project, sheet_of

from recon.service import phone_copies

FACES = 2000


@pytest.fixture(autouse=True)
def small_target(monkeypatch, tmp_path):
    monkeypatch.setattr(phone_copies, "VIEW_FACES", FACES)
    # Its own staging folder: the module keeps the last Studio's, where another test's copy may
    # still be under way.
    monkeypatch.setattr(phone_copies, "_staging", tmp_path / "staging")
    # The phone's copies of these passes are not this file's, and would outlive its tests.
    monkeypatch.setattr(phone_copies, "after_pass", lambda *_: None)


def loaded(data: bytes) -> list:
    scene = trimesh.load(trimesh.util.wrap_as_stream(data), file_type="glb", force="scene")
    return list(scene.geometry.values())


class TexturedFarm(Farm):
    def __init__(self, tmp_path):
        super().__init__(tmp_path)
        textured_glb(tmp_path / "dense.glb")
        self.dense = (tmp_path / "dense.glb").read_bytes()

    def _outputs(self, task):
        made = super()._outputs(task)
        if task["stage"] == "mesh/openmvs":
            made["mesh_dense_glb"] = self.dense
        return made


@pytest.fixture
def farm(tmp_path):
    return TexturedFarm(tmp_path)


@pytest.fixture
def studio(tmp_path, farm):
    app = make_app(tmp_path / "studio", server_client_factory=farm.client, poll_interval_s=0.01)
    with TestClient(app, headers=AUTH) as c:
        yield c


def test_a_textured_mesh_gets_a_copy_under_the_target_that_keeps_its_texture(tmp_path):
    textured_glb(tmp_path / "full.glb")
    assert phone_copies.view_mesh(tmp_path / "full.glb", tmp_path / "view.glb")
    parts = loaded((tmp_path / "view.glb").read_bytes())
    assert 0 < sum(len(p.faces) for p in parts) <= FACES
    assert all(p.visual.kind == "texture" for p in parts)
    assert all(isinstance(p.visual.material.baseColorTexture, Image.Image) for p in parts)
    assert (tmp_path / "view.glb").stat().st_size < (tmp_path / "full.glb").stat().st_size
    assert not list(phone_copies._staging_base().glob("recce-phone-*"))


def test_a_mesh_with_colour_per_vertex_keeps_it(tmp_path):
    ball = trimesh.creation.icosphere(subdivisions=5)
    ball.visual.vertex_colors = [200, 40, 10, 255]
    ball.export(tmp_path / "full.glb")
    assert phone_copies.view_mesh(tmp_path / "full.glb", tmp_path / "view.glb")
    [part] = loaded((tmp_path / "view.glb").read_bytes())
    assert len(part.faces) <= FACES
    assert part.visual.vertex_attributes["color"][0].tolist() == [200, 40, 10, 255]


def test_a_mesh_under_the_target_or_not_readable_gets_no_copy(tmp_path):
    trimesh.creation.box().export(tmp_path / "small.glb")
    (tmp_path / "broken.glb").write_bytes(b"not a mesh")
    for name in ("small.glb", "broken.glb"):
        assert not phone_copies.view_mesh(tmp_path / name, tmp_path / "view.glb")
    assert not (tmp_path / "view.glb").exists()


def test_a_pass_lists_the_copy_and_adding_to_it_keeps_it(studio, farm, monkeypatch):
    made = []
    real = phone_copies.view_mesh
    monkeypatch.setattr(phone_copies, "view_mesh", lambda *a: made.append(1) or real(*a))
    farm.node("x3", PHOTOS_ONLY)
    pid, _ = project(studio, "camera")
    full(studio, farm, pid)

    listed = products_of(sheet_of(studio, pid))
    dense = listed["mesh_dense"]
    assert dense["view_path"].endswith("products/mesh_dense_view.glb")
    assert dense["bytes"] == len(farm.dense)
    # The plain mesh is the same file under a second name.
    assert listed["mesh"]["same_as"] == "mesh_dense"
    assert listed["mesh"]["view_path"] == dense["view_path"]
    view = studio.get(f"{API}/projects/{pid}/files/{dense['view_path']}").content
    assert sum(len(p.faces) for p in loaded(view)) <= FACES
    assert studio.get(f"{API}/projects/{pid}/files/{dense['path']}").content == farm.dense

    farm.node("mbp", ["splat/brush"])
    r = studio.post(f"{API}/projects/{pid}/full-pass", json={"add": ["splat"]})
    assert r.status_code == 200, r.text
    _finish(studio, farm, pid, r.json()["job_id"])
    again = products_of(sheet_of(studio, pid))
    assert again["mesh_dense"]["view_path"] != dense["view_path"]  # in the new reconstruction
    assert studio.get(f"{API}/projects/{pid}/files/{again['mesh_dense']['view_path']}").content


def _finish(studio, farm, pid, job_id):
    job = finish(studio, farm, pid, job_id)
    assert job["state"] == "done", json.dumps(job)


def test_a_copy_that_cannot_be_made_does_not_fail_the_pass(studio, farm, monkeypatch):
    monkeypatch.setattr(phone_copies, "_MEMORY_GB", 0.001)
    farm.node("x3", PHOTOS_ONLY)
    pid, _ = project(studio, "camera")
    full(studio, farm, pid)
    listed = products_of(sheet_of(studio, pid))
    assert listed["mesh_dense"]["path"] and "view_path" not in listed["mesh_dense"]
