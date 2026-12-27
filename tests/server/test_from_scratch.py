"""A pass computed from scratch takes no earlier result, so that three runs of one set are three
runs (the ruler's ranges). A default pass reuses as it always has."""

import json

import numpy as np
import pytest
import scene

from recon.stages import STAGES, ParamError, check_job_params

B = "/server/v1"
ALL = ["mesh/tsdf", "mesh/textured", "sfm/colmap", "mesh/openmvs", "datasheet/full"]
OUTPUTS = {
    "mesh/tsdf": ("mesh_ply", "mesh_glb"),
    "mesh/textured": ("texture_stats", "mesh_textured_glb"),
    "sfm/colmap": ("sfm_tar", "sfm_stats", "sfm_cameras"),
    "mesh/openmvs": ("mesh_dense_glb",),
    "datasheet/full": ("datasheet",),
}


@pytest.fixture
def agent(server) -> str:
    said = {
        "name": "all",
        "stages": ALL,
        "versions": {s: STAGES[s].version for s in ALL},
        "backends": ["cpu", "mps"],
    }
    return server.post(f"{B}/agents/register", json=said).json()["agent_id"]


def _job(server, clock, **params):
    clock.now += 60
    body = scene.upload_scene(server)
    image = scene.put(server, scene.png(128, np.uint8))
    body["inputs"]["working_images"] = [
        {"photo_id": pid, "sha256": image} for pid in scene.photo_ids(4)
    ]
    body["params"] = {"products": ["mesh_textured", "mesh_dense"]} | params
    return server.post(f"{B}/jobs", json=body)


def _run(server, agent, made: str) -> dict:
    """Complete every task there is, its outputs naming `made`; the tasks by stage."""
    leased = {}
    while (r := server.post(f"{B}/tasks/lease", json={"agent_id": agent})).status_code == 200:
        task = r.json()
        leased[task["stage"]] = task
        outputs = {
            name: scene.put(server, json.dumps({"made": made, "name": name}).encode())
            for name in OUTPUTS[task["stage"]]
        }
        done = {"agent_id": agent, "outputs": outputs}
        r = server.post(f"{B}/tasks/{task['task_id']}/complete", json=done)
        assert r.status_code == 200, r.text
    return leased


def _pass(server, clock, agent, made: str, **params) -> tuple[dict, dict]:
    """A job run to its end: the tasks that were computed, and its outputs."""
    created = _job(server, clock, **params)
    assert created.status_code == 200, created.text
    leased = _run(server, agent, made)
    job = server.get(f"{B}/jobs/{created.json()['job_id']}").json()
    assert job["state"] == "done", job
    return leased, job["outputs"]


def test_a_default_pass_reuses_an_earlier_default_pass(server, clock, agent):
    first, made = _pass(server, clock, agent, "one")
    assert set(first) == set(ALL)

    second, again = _pass(server, clock, agent, "two")

    # The datasheet names its job, so it is made for every job.
    assert set(second) == {"datasheet/full"}
    assert {k: v for k, v in again.items() if k != "datasheet"} == {
        k: v for k, v in made.items() if k != "datasheet"
    }


@pytest.mark.parametrize("second_makes", ["other bytes", "one"])
def test_a_pass_from_scratch_computes_every_stage(server, clock, agent, second_makes):
    """Also when a stage's outputs come out byte for byte as before: what follows it is computed
    all the same."""
    _pass(server, clock, agent, "one")

    leased, _ = _pass(server, clock, agent, second_makes, from_scratch=True)

    assert set(leased) == set(ALL)


def test_a_default_pass_after_one_from_scratch_takes_the_latest_results(server, clock, agent):
    """The latest, because a product added to the pass from scratch is a default job, and it
    keeps that pass's cameras only by taking them."""
    _, first = _pass(server, clock, agent, "one")
    _, scratch = _pass(server, clock, agent, "two", from_scratch=True)
    assert scratch["mesh"] != first["mesh"]

    leased, outputs = _pass(server, clock, agent, "three")

    assert set(leased) == {"datasheet/full"}
    for name in ("mesh", "mesh_textured", "mesh_dense_glb", "sfm_cameras", "sfm_stats"):
        assert outputs[name] == scratch[name], name


def test_two_passes_from_scratch_share_nothing(server, clock, agent):
    _pass(server, clock, agent, "one", from_scratch=True)

    leased, _ = _pass(server, clock, agent, "one", from_scratch=True)

    assert set(leased) == set(ALL)


def test_from_scratch_false_is_a_default_pass(server, clock, agent):
    _pass(server, clock, agent, "one")

    leased, _ = _pass(server, clock, agent, "two", from_scratch=False)

    assert set(leased) == {"datasheet/full"}
    assert "from_scratch" not in leased["datasheet/full"]["params"]["made_by"]


def test_no_node_is_given_a_new_parameter_and_the_datasheet_is_told(server, clock, agent):
    """An older node refuses a parameter its stages do not declare, so the word travels inside
    `made_by`, which a node copies into the datasheet's provenance as it is."""
    leased, _ = _pass(server, clock, agent, "one", from_scratch=True)

    for stage, task in leased.items():
        assert "from_scratch" not in task["params"], stage
        STAGES[stage].check_params(task["params"])
    assert leased["datasheet/full"]["params"]["made_by"]["from_scratch"] is True


def test_a_server_without_the_option_refuses_it_rather_than_reusing():
    """What an older server does with `params.from_scratch`: it is no stage's parameter."""
    with pytest.raises(ParamError, match="no stage takes"):
        check_job_params({"from_scratch": True})


@pytest.mark.parametrize("value", ["yes", 1, None])
def test_from_scratch_is_true_or_false(server, clock, agent, value):
    r = _job(server, clock, from_scratch=value)

    assert r.status_code == 422
    assert "from_scratch" in r.json()["detail"]


def test_health_says_the_server_computes_from_scratch(server):
    assert "from_scratch" in server.get(f"{B}/health").json()["features"]
