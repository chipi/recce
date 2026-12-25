"""A print at true size 1:N: the route's scale, refusals and report."""

import io
import json
import math
import zipfile

import pytest
import trimesh
from fastapi.testclient import TestClient
from svc_helpers import AUTH, make_app
from test_measure import fake_full, refer

API = "/api/v1"


@pytest.fixture
def app(tmp_path):
    return make_app(tmp_path)


@pytest.fixture
def client(app):
    with TestClient(app, headers=AUTH) as c:
        yield c


@pytest.fixture
def pid(client):
    return client.post(f"{API}/projects", json={"name": "Room"}).json()["id"]


def with_box(app, pid, state, extents=(2.0, 1.0, 0.5)) -> str:
    rec = fake_full(app, pid, state)
    folder = app.state.store.get(pid).recce_dir / "reconstructions" / rec / "products"
    folder.mkdir()
    box = trimesh.creation.box(extents=extents)
    (folder / "mesh.glb").write_bytes(box.export(file_type="glb"))
    return rec


def export(client, pid, **query):
    query = {"formats": "stl", "fill": "enclosed"} | query
    return client.get(f"{API}/projects/{pid}/model-export", params=query)


def test_a_model_in_metres_prints_at_one_to_ten(client, app, pid):
    with_box(app, pid, "metric")
    got = export(client, pid, scale_ratio=10)
    assert got.status_code == 200, got.text
    report = json.loads(got.headers["x-recce-export"])["print"]
    assert report["scale_ratio"] == 10
    # The export's GLB is y-up: the box stands 1 unit tall in the print.
    assert report["true_size_mm"] == pytest.approx([200, 50, 100], abs=0.1)
    assert report["size_mm"] == pytest.approx([200, 50, 100], abs=2)
    names = zipfile.ZipFile(io.BytesIO(got.content)).namelist()
    assert any(n.endswith(".stl") for n in names)


def test_a_distance_the_person_gave_sizes_the_print(client, app, pid):
    rec = with_box(app, pid, "arbitrary")
    refer(client, pid, rec, [0, 0, 0], [2, 0, 0], distance="4", unit="m")
    got = export(client, pid, scale_ratio=100)
    assert got.status_code == 200, got.text
    true_size = json.loads(got.headers["x-recce-export"])["print"]["true_size_mm"]
    assert true_size == pytest.approx([40, 10, 20], abs=0.1)


def test_a_model_of_unknown_size_is_refused_with_what_to_do(client, app, pid):
    with_box(app, pid, "arbitrary")
    got = export(client, pid, scale_ratio=10)
    assert got.status_code == 409
    assert "measure a known distance" in got.json()["detail"]


@pytest.mark.parametrize("ratio", [0, -1, 10_001, "1.5", "nan", "inf", "ten"])
def test_a_ratio_out_of_bounds_is_refused(client, app, pid, ratio):
    with_box(app, pid, "metric")
    assert export(client, pid, scale_ratio=ratio).status_code == 422


def test_a_ratio_that_leaves_nothing_to_print_is_refused(client, app, pid):
    with_box(app, pid, "metric")
    got = export(client, pid, scale_ratio=10_000)
    assert got.status_code == 422 and "1:10000" in got.json()["detail"]


@pytest.mark.parametrize(
    "query",
    [
        {"bed_mm": "0x220x250"},
        {"bed_mm": "infx220x250"},
        {"bed_mm": "-5x220x250"},
        {"wall_mm": "nan"},
        {"wall_mm": math.inf},
        {"wall_mm": 1e9},
        {"size_mm": 10, "wall_mm": 20, "fill": "shell"},
    ],
)
def test_a_print_setting_that_is_no_size_is_refused(client, app, pid, query):
    with_box(app, pid, "metric")
    assert export(client, pid, **query).status_code == 422
