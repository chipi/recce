"""The point cloud and the splat as an extra, against the real Recce server with stand-in nodes:
the Studio's job runs while the test plays the node."""

import hashlib
import io
import json
import time
import zipfile

import numpy as np
import open3d as o3d
import pytest
import trimesh
from fastapi.testclient import TestClient
from svc_helpers import AUTH, HEADER, make_app, upload

from recon import pointcloud
from recon.server import ServerConfig, create_app
from recon.service import products
from recon.stages import STAGES, datasheet

API = "/api/v1"
B = "/server/v1"
LINK = {"server": "http://recce.test:9000", "token": "studio"}
PHOTOS_ONLY = ("sfm/colmap", "mesh/openmvs", "datasheet/full")


def cloud_bytes(tmp_path, count=50) -> bytes:
    pc = o3d.geometry.PointCloud(o3d.utility.Vector3dVector(np.random.rand(count, 3)))
    pc.colors = o3d.utility.Vector3dVector(np.random.rand(count, 3))
    o3d.io.write_point_cloud(str(tmp_path / "raw.ply"), pc)
    pointcloud.canonical(tmp_path / "raw.ply", tmp_path / "points.ply")
    return (tmp_path / "points.ply").read_bytes()


class Farm:
    def __init__(self, tmp_path):
        self.tmp = tmp_path
        self.app = create_app(ServerConfig(root=tmp_path / "server", bundles_dir=tmp_path / "b"))
        self.coord = self.app.state.coordinator
        self.coord.add_token(hashlib.sha256(b"studio").hexdigest(), "t")
        self.http = self.client("", "studio")
        self.nodes: list[str] = []
        self.ran: list[str] = []
        self.cloud = cloud_bytes(tmp_path)

    def client(self, server, token):
        return TestClient(
            self.app,
            base_url=f"http://recce.test:9000{B}/",
            headers={"Authorization": f"Bearer {token}"},
        )

    def node(self, name, stages, memory_gb=64):
        body = {
            "name": name,
            "stages": list(stages),
            "versions": {s: STAGES[s].version for s in stages},
            "backends": ["cpu", "cuda", "mps"],
            "memory_gb": memory_gb,
        }
        # A node is one pairing: each has a token of its own.
        self.coord.add_token(hashlib.sha256(name.encode()).hexdigest(), name)
        http = self.client("", name)
        r = http.post("agents/register", json=body)
        assert r.status_code == 200, r.text
        self.nodes.append((r.json()["agent_id"], http))

    def put(self, data: bytes) -> str:
        sha = hashlib.sha256(data).hexdigest()
        assert self.http.put(f"blobs/{sha}", content=data).status_code in (200, 201)
        return sha

    def _outputs(self, task) -> dict[str, bytes]:
        stage = task["stage"]
        inputs = {}
        for name, sha in task["inputs"].items():
            path = self.tmp / "in" / sha
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(self.http.get(f"blobs/{sha}").content)
            inputs[name] = path
        if stage == "datasheet/full":
            (self.tmp / "work").mkdir(exist_ok=True)
            made = datasheet.run(inputs, task["params"], self.tmp / "work")
            return {"datasheet": made["datasheet"].read_bytes()}
        if stage == "sfm/colmap":
            cameras = []
            for name in sorted(n for n in inputs if n.startswith("image/")):
                _, run, photo = name.split("/")
                cameras.append(
                    {
                        "run_id": run,
                        "photo_id": photo,
                        "position": [float(len(cameras)), 0.0, 1.0],
                        "rotation": np.eye(3).tolist(),
                        "width": 64,
                        "height": 48,
                        "fx": 50.0,
                        "fy": 50.0,
                        "cx": 32.0,
                        "cy": 24.0,
                        "model": "PINHOLE",
                    }
                )
            stats = {
                "images": len(cameras),
                "upright": {"determined": True},
                "scale": "scaled-by-markers",
                "markers": {"markers": 2, "from": "sheet"},
                "features": 8000,
                "image_long_side": 64,
                "dense": {"mesh_dense": {}},
            }
            return {
                "sfm_tar": json.dumps(cameras).encode(),
                "sfm_stats": json.dumps(stats).encode(),
                "sfm_cameras": json.dumps({"cameras": cameras, "points": []}).encode(),
            }
        if stage == "mesh/openmvs":
            glb = trimesh.Scene(trimesh.creation.box()).export(file_type="glb")
            return {"mesh_dense_glb": glb, "points_ply": self.cloud}
        assert stage == "splat/brush", stage
        return {"splat_ply": b"a splat"}

    def work(self) -> bool:
        for agent, http in self.nodes:
            r = http.post("tasks/lease", json={"agent_id": agent})
            if r.status_code != 200:
                continue
            task = r.json()
            self.ran.append(task["stage"])
            outputs = {k: self.put(v) for k, v in self._outputs(task).items()}
            done = http.post(
                f"tasks/{task['task_id']}/complete",
                json={"agent_id": agent, "outputs": outputs},
            )
            assert done.status_code == 200, done.text
            return True
        return False


@pytest.fixture
def farm(tmp_path):
    return Farm(tmp_path)


@pytest.fixture
def studio(tmp_path, farm):
    app = make_app(tmp_path / "studio", server_client_factory=farm.client, poll_interval_s=0.01)
    with TestClient(app, headers=AUTH) as c:
        yield c


def project(studio, workflow="action", depth=False) -> tuple[str, str]:
    pid = studio.post(f"{API}/projects", json={"name": "Reef"}).json()["id"]
    r = studio.patch(f"{API}/projects/{pid}", json={"workflow": {"id": workflow}})
    assert r.status_code == 200, r.text
    run = studio.post(f"{API}/projects/{pid}/runs", json={"manifest": HEADER}).json()["run_id"]
    for i in (1, 2, 3):
        assert upload(studio, pid, run, i, color=(i * 40, 0, 0), depth=depth).status_code == 202
    return pid, run


def start(studio, pid, **body):
    assert studio.post(f"{API}/server", json=LINK).status_code == 200
    return studio.post(f"{API}/projects/{pid}/full-pass", json=body)


def finish(studio, farm, pid, job_id) -> dict:
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        job = studio.get(f"{API}/projects/{pid}/jobs/{job_id}").json()
        if job["state"] in ("done", "failed"):
            return job
        if not farm.work():
            time.sleep(0.02)
    raise AssertionError(job)


def full(studio, farm, pid, **body) -> dict:
    r = start(studio, pid, **body)
    assert r.status_code == 200, r.text
    job = finish(studio, farm, pid, r.json()["job_id"])
    assert job["state"] == "done", job
    return job | {"answer": r.json()}


def sheet_of(studio, pid) -> dict:
    return studio.get(f"{API}/projects/{pid}/datasheet").json()


def products_of(sheet) -> dict:
    return {p["kind"]: p for p in sheet["products"] if p.get("path")}


def test_the_cloud_comes_home_with_its_block_and_one_capped_view(studio, farm, monkeypatch):
    made = []
    real = pointcloud.view_copy
    monkeypatch.setattr(pointcloud, "VIEW_POINTS", 20)
    monkeypatch.setattr(pointcloud, "view_copy", lambda *a, **k: made.append(1) or real(*a, **k))
    farm.node("x3", PHOTOS_ONLY)
    pid, _ = project(studio, "camera")
    job = full(studio, farm, pid)
    assert job["result"]["points"].endswith("products/points.ply")

    sheet = sheet_of(studio, pid)
    assert sheet["points"] == {
        "count": 50,
        "bytes": len(farm.cloud),
        "colours": True,
        "normals": False,
        "view_count": 17,
        "unit": "m",
        "frame": "the mesh's",
    }
    cloud = products_of(sheet)["points"]
    got = studio.get(f"{API}/projects/{pid}/files/{cloud['path']}")
    assert got.content == farm.cloud
    view = studio.get(f"{API}/projects/{pid}/files/{cloud['view_path']}")
    assert b"element vertex 17\n" in view.content
    sheet_of(studio, pid)
    assert made == [1]
    items = studio.get(f"{API}/projects/{pid}/jobs/{job['job_id']}/inventory").json()
    assert "points_ply" in json.dumps(items)


def test_a_pass_goes_without_a_splat_nothing_can_train_and_says_so(studio, farm):
    farm.node("x3", PHOTOS_ONLY)
    pid, _ = project(studio)
    job = full(studio, farm, pid)
    said = "No splat: no render node here can train one"
    assert job["warnings"] == [said]
    sheet = sheet_of(studio, pid)
    assert f"{said}." in sheet["limits"]
    assert "splat" not in products_of(sheet)
    assert "splat/brush" not in farm.ran


def test_a_pass_has_its_splat_when_a_node_can_train_it(studio, farm):
    farm.node("x3", PHOTOS_ONLY)
    farm.node("mbp", ["splat/brush"])
    pid, _ = project(studio)
    job = full(studio, farm, pid)
    assert not job.get("warnings")
    assert {"mesh_dense", "points", "splat"} <= set(products_of(sheet_of(studio, pid)))


def test_a_required_stage_nothing_offers_is_refused_as_before(studio, farm):
    farm.node("x3", ["sfm/colmap", "datasheet/full"])
    pid, _ = project(studio, "camera")
    job = finish(studio, farm, pid, start(studio, pid).json()["job_id"])
    assert job["state"] == "failed"
    assert "no paired render agent can run mesh/openmvs" in job["error"]


def test_adding_a_splat_runs_only_the_splat_and_keeps_the_rest(studio, farm):
    farm.node("x3", PHOTOS_ONLY)
    pid, _ = project(studio, "camera")
    full(studio, farm, pid)

    r = start(studio, pid, add=["splat"])
    assert r.status_code == 409 and r.json()["detail"] == "No render node here can train a splat"
    assert start(studio, pid, add=["texture"]).status_code == 422

    farm.node("mbp", ["splat/brush"])
    farm.ran.clear()
    job = full(studio, farm, pid, add=["splat"])
    assert job["answer"]["redo"] is False
    assert farm.ran == ["splat/brush", "datasheet/full"]
    held = products_of(sheet_of(studio, pid))
    assert {"mesh_dense", "points", "splat"} <= set(held)

    # The node that trained it is gone: the splat is kept with the next addition all the same.
    farm.coord.unpair(farm.nodes.pop()[0])
    full(studio, farm, pid, add=["dense"])
    held = products_of(sheet_of(studio, pid))
    assert {"mesh_dense", "points", "splat"} <= set(held)
    assert studio.get(f"{API}/projects/{pid}/files/{held['splat']['path']}").content == b"a splat"


def test_adding_to_a_pass_out_of_date_redoes_everything_and_says_so(studio, farm):
    farm.node("x3", [*PHOTOS_ONLY, "splat/brush"])
    pid, run = project(studio, "camera")
    full(studio, farm, pid)
    assert upload(studio, pid, run, 4, color=(9, 9, 9), depth=False).status_code == 202
    farm.ran.clear()
    job = full(studio, farm, pid, add=["splat"])
    assert job["answer"]["redo"] is True
    assert sorted(farm.ran) == ["datasheet/full", "mesh/openmvs", "sfm/colmap", "splat/brush"]


@pytest.mark.parametrize("ratio", [None, 10])
def test_the_cloud_is_exported_in_full_with_and_without_true_size(studio, farm, ratio):
    farm.node("x3", PHOTOS_ONLY)
    pid, _ = project(studio, "camera")
    full(studio, farm, pid)
    query = {"formats": "points"} | ({"scale_ratio": ratio} if ratio else {})
    r = studio.get(f"{API}/projects/{pid}/model-export", params=query)
    assert r.status_code == 200, r.text
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        (name,) = [n for n in z.namelist() if n.endswith("-points.ply")]
        out = trimesh.load(io.BytesIO(z.read(name)), file_type="ply")
    (farm.tmp / "sent.ply").write_bytes(farm.cloud)
    rows = np.concatenate(list(pointcloud.chunks(farm.tmp / "sent.ply")))
    y_up = np.column_stack([rows["x"], rows["z"], -rows["y"]])
    assert np.allclose(out.vertices, y_up * (1000 / ratio if ratio else 1), atol=1e-4)


def test_what_is_left_out_and_what_stays():
    node = {"name": "x3", "state": "busy", "stages": ["mesh/openmvs", "splat/brush"]}
    view = {"nodes": [node]}
    wanted = ["mesh_textured", "mesh_dense", "splat"]
    params = {"splat_steps": 1000, "resolution_level": 1, "targets": {"splat/brush": ["dgx"]}}
    kept, left, said = products.leave_out(wanted, params, view)
    assert kept == ["mesh_textured", "mesh_dense"] and left == {"resolution_level": 1}
    assert said == ["No splat: no render node here can train one"]
    kept, left, said = products.leave_out(wanted, params, {"nodes": []})
    assert kept == ["mesh_textured"] and left == {} and len(said) == 2
    # Without depth the dense mesh is the mesh: it is waited for.
    assert products.leave_out(["mesh_dense", "splat"], {}, {"nodes": []})[0] == ["mesh_dense"]
    node["behind"] = ["splat/brush"]
    assert not products.offered(view, "splat/brush")


def test_an_addition_makes_no_other_product_of_the_workflow(studio, farm):
    farm.node("x3", [*PHOTOS_ONLY, "splat/brush"])
    pid, _ = project(studio, "camera")
    # The workflow has the dense mesh on; the pass was made without it.
    full(studio, farm, pid, products=[])
    farm.ran.clear()

    full(studio, farm, pid, add=["splat"])

    assert farm.ran == ["splat/brush", "datasheet/full"]
    assert set(products_of(sheet_of(studio, pid))) == {"splat"}


@pytest.mark.parametrize("listed", [True, False], ids=["nodes listed", "nodes not listed"])
def test_an_addition_to_a_stale_pass_makes_again_what_it_holds(studio, farm, monkeypatch, listed):
    farm.node("x3", [*PHOTOS_ONLY, "splat/brush"])
    pid, run = project(studio, "camera")
    full(studio, farm, pid)
    assert upload(studio, pid, run, 4, color=(9, 9, 9), depth=False).status_code == 202
    if not listed:
        monkeypatch.setattr("recon.service.app.nodes_view", lambda *a, **kw: None)
    farm.ran.clear()

    full(studio, farm, pid, add=["splat"])

    assert sorted(farm.ran) == ["datasheet/full", "mesh/openmvs", "sfm/colmap", "splat/brush"]
    assert {"mesh_dense", "points", "splat"} <= set(products_of(sheet_of(studio, pid)))
