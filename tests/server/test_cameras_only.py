"""A pass of photographs without depth may ask for no product (ADR-0033): the job is the camera
solve and the datasheet."""

import pytest
import scene
from test_release_review import Worker, _state
from test_server_hardening import B, _pair

from recon.server import ServerConfig, create_app


@pytest.fixture
def app(tmp_path, clock):
    return create_app(ServerConfig(root=tmp_path / "s", bundles_dir=tmp_path / "b"), clock)


@pytest.fixture
def owner(app):
    return _pair(app, "studio")


def _post(client, params):
    """A job of photographs alone."""
    body = scene.upload_scene(client)
    body["inputs"]["working_images"] = body["inputs"].pop("depth")
    del body["inputs"]["confidence"]
    body["params"] = params
    return client.post(f"{B}/jobs", json=body)


def _job(client, params):
    r = _post(client, params)
    assert r.status_code == 200, r.text
    return r.json()["job_id"]


def test_an_empty_list_of_products_is_the_cameras_and_the_datasheet(app, owner):
    node = Worker(app)
    job = _job(owner, {"products": []})

    assert node.run() == ["sfm/colmap", "datasheet/full"]
    state = _state(owner, job)
    assert state["state"] == "done", state
    assert {"sfm_cameras", "sfm_stats", "datasheet"} <= set(state["outputs"])
    assert not {"mesh_dense_glb", "splat_ply", "mesh"} & set(state["outputs"])


def test_products_left_unsaid_are_still_the_dense_mesh(app, owner):
    node = Worker(app)
    _job(owner, {})

    assert node.run() == ["sfm/colmap", "mesh/openmvs", "datasheet/full"]


def test_with_depth_an_empty_list_is_still_refused(app, owner):
    body = scene.upload_scene(owner)
    body["params"] = {"products": []}

    r = owner.post(f"{B}/jobs", json=body)

    assert r.status_code == 400 and "ask for at least one of" in r.json()["detail"]


def test_a_failed_solve_fails_the_job(app, owner):
    node = Worker(app)
    job = _job(owner, {"products": []})

    node.run(failing={"sfm/colmap"})

    assert _state(owner, job)["state"] == "failed"


def test_the_server_says_it_takes_a_job_of_cameras_alone(owner):
    assert "cameras_only" in owner.get(f"{B}/health").json()["features"]


def test_a_product_added_later_takes_the_stored_cameras(app, owner):
    node = Worker(app)
    _job(owner, {"products": []})
    node.run()

    job = _job(owner, {"products": ["splat"]})

    assert node.run() == ["splat/brush", "datasheet/full"]
    assert _state(owner, job)["state"] == "done"


def test_cameras_the_server_has_dropped_are_solved_again(app, owner):
    node = Worker(app)
    _job(owner, {"products": []})
    node.run()
    app.state.coordinator.clear_cache("sfm/colmap")

    _job(owner, {"products": ["splat"], "keep_cameras": True})

    assert node.run() == ["sfm/colmap", "splat/brush", "datasheet/full"]


def test_from_scratch_is_stronger_than_keeping_the_cameras(app, owner):
    node = Worker(app)
    _job(owner, {"products": [], "guided": "off"})
    node.run()

    _job(owner, {"products": ["splat"], "keep_cameras": True, "from_scratch": True})

    assert "sfm/colmap" in node.run()


@pytest.mark.parametrize(("keep", "solved_again"), [(True, False), (False, True)])
def test_adding_keeps_cameras_matched_the_faster_way(app, owner, keep, solved_again):
    """Without `keep_cameras` a faster solve is taken only while no node can match the thorough
    way (ADR-0023), and a product added then would get cameras nobody has seen."""
    node = Worker(app)
    _job(owner, {"products": [], "guided": "off"})  # as made while no such node was on
    node.run()

    _job(owner, {"products": ["splat"]} | ({"keep_cameras": True} if keep else {}))

    assert ("sfm/colmap" in node.run()) is solved_again


@pytest.mark.parametrize("made", [True, False])
def test_a_rough_surface_reaches_the_datasheet_and_the_job(app, owner, made):
    """It is optional: a node from before it, or a solve too small for one, sends none."""
    node = Worker(app)
    job = _job(owner, {"products": []})
    solve = node.lease()
    outputs = node.outputs(solve)
    if made:
        outputs["rough_ply"] = scene.put(node.client, b"a rough surface")
    assert node.complete(solve, outputs).status_code == 200

    sheet = node.lease()
    assert sheet["stage"] == "datasheet/full"
    assert ("rough_ply" in sheet["inputs"]) is made
    assert node.complete(sheet).status_code == 200
    state = _state(owner, job)
    assert state["state"] == "done", state
    assert ("rough_ply" in state["outputs"]) is made
