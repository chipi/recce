"""A pass delivers what succeeded (ADR-0022): after the camera solve, a product's failure fails
that product alone."""

import pytest
import scene
from test_release_review import DENSE, EVERY, Worker, _job, _stage, _state
from test_server_hardening import B, _pair

from recon.server import ServerConfig, create_app


@pytest.fixture
def app(tmp_path, clock):
    return create_app(ServerConfig(root=tmp_path / "s", bundles_dir=tmp_path / "b"), clock)


@pytest.fixture
def owner(app):
    return _pair(app, "studio")


def _photos_job(client, products, extras=None):
    """A job of photographs alone: no depth, so the camera model comes first."""
    body = scene.upload_scene(client)
    body["inputs"]["working_images"] = body["inputs"].pop("depth")
    del body["inputs"]["confidence"]
    body["params"] = {"products": products} | ({"extras": extras} if extras else {})
    r = client.post(f"{B}/jobs", json=body)
    assert r.status_code == 200, r.text
    return r.json()["job_id"]


def test_the_dense_mesh_failing_leaves_the_splat_and_the_cameras(app, owner):
    """The reported pass: cameras solved, splat made, dense mesh failed, nothing delivered."""
    node = Worker(app)
    job = _photos_job(owner, ["mesh_dense", "splat"], ["splat/brush"])
    node.run(failing={"mesh/openmvs"})
    state = _state(owner, job)
    assert state["state"] == "done", state
    assert {"sfm_cameras", "splat_ply", "datasheet"} <= set(state["outputs"])
    assert "no GPU today" in _stage(state, "mesh/openmvs")["error"]
    assert any("mesh/openmvs" in w and "no GPU today" in w for w in state["warnings"])


@pytest.mark.parametrize("products", [["mesh_dense"], ["mesh_dense", "splat"]])
def test_every_product_failing_still_delivers_the_cameras_and_the_datasheet(app, owner, products):
    node = Worker(app)
    job = _photos_job(owner, products)
    node.run(failing={"mesh/openmvs", "splat/brush"})
    state = _state(owner, job)
    assert state["state"] == "done", state
    assert {"sfm_cameras", "datasheet"} <= set(state["outputs"])


@pytest.mark.parametrize("failing", ["sfm/colmap", "datasheet/full"])
def test_the_camera_solve_and_the_datasheet_still_fail_the_job(app, owner, failing):
    node = Worker(app)
    job = _photos_job(owner, ["mesh_dense", "splat"], ["splat/brush"])
    node.run(failing={failing})
    state = _state(owner, job)
    assert state["state"] == "failed" and "no GPU today" in state["error"], state


def test_a_products_failure_cancels_nothing_that_is_running(app, owner):
    first, second = Worker(app, name="a"), Worker(app, name="b")
    job = _photos_job(owner, ["mesh_dense", "splat"])
    assert first.complete(first.lease()).status_code == 200
    dense, splat = first.lease(), second.lease()
    assert [dense["stage"], splat["stage"]] == ["mesh/openmvs", "splat/brush"]
    assert first.fail(dense).status_code == 200
    assert _stage(_state(owner, job), "splat/brush")["state"] == "running"
    assert second.complete(splat).status_code == 200
    second.run()
    assert _state(owner, job)["state"] == "done"


@pytest.mark.parametrize(
    "failing", ["mesh/tsdf", "mesh/textured", "sfm/colmap", "mesh/openmvs", "splat/brush"]
)
def test_with_depth_and_a_camera_model_every_product_may_fail(app, owner, failing):
    node = Worker(app)
    job = _job(owner, {"products": DENSE}).json()["job_id"]
    ran = node.run(failing={failing})
    state = _state(owner, job)
    assert state["state"] == "done", state
    assert "datasheet" in state["outputs"]
    assert "no GPU today" in _stage(state, failing)["error"]
    assert len(ran) == len(set(ran)), ran
    others = [s for s in ("mesh/openmvs", "splat/brush") if failing not in ("sfm/colmap", s)]
    assert all(_stage(state, s)["state"] == "done" for s in others), state


def test_a_failed_fusion_leaves_no_texture_to_run(app, owner):
    node = Worker(app)
    job = _job(owner, {"products": DENSE}).json()["job_id"]
    ran = node.run(failing={"mesh/tsdf"})
    state = _state(owner, job)
    assert "mesh/textured" not in ran
    assert _stage(state, "mesh/textured")["error"] == "not run: there is no fused mesh"
    assert {"mesh_dense_glb", "splat_ply"} <= set(state["outputs"])
    assert "mesh" not in state["outputs"]


def test_a_failed_texture_keeps_the_fused_mesh(app, owner):
    node = Worker(app)
    job = _job(owner).json()["job_id"]
    node.run(failing={"mesh/textured"})
    state = _state(owner, job)
    assert state["state"] == "done", state
    assert {"mesh", "datasheet"} <= set(state["outputs"])


def test_a_fused_mesh_that_is_the_jobs_only_route_still_fails_it(app, owner):
    """Depth and no camera model: without the fusion there is nothing to deliver."""
    node = Worker(app)
    job = _job(owner).json()["job_id"]
    node.run(failing={"mesh/tsdf"})
    assert _state(owner, job)["state"] == "failed"


def test_a_studio_that_names_no_extras_gets_the_same(app, owner):
    node = Worker(app, stages=list(EVERY))
    job = _photos_job(owner, ["mesh_dense", "splat"])
    node.run(failing={"splat/brush"})
    state = _state(owner, job)
    assert state["state"] == "done" and "mesh_dense_glb" in state["outputs"], state
