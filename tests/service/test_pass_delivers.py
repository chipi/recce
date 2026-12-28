"""A pass delivers what succeeded (ADR-0022): what the Studio stores and serves of a pass with a
failed product, against the real Recce server with stand-in nodes."""

import json

import pytest
from fastapi.testclient import TestClient
from svc_helpers import AUTH, make_app
from test_points import API, PHOTOS_ONLY, Farm, finish, full, products_of, project, sheet_of, start

BROKEN = "ValueError: TextureMesh ran out of memory, which needs at least 40 GB"
SPLAT = "splat/brush"


class Failing(Farm):
    """Its nodes fail the stages in `failing`."""

    failing: frozenset = frozenset()

    def _outputs(self, task) -> dict[str, bytes]:
        made = super()._outputs(task)
        if stats := made.get("sfm_stats"):
            # As the real solve states them: the coach reads the list.
            made["sfm_stats"] = json.dumps(json.loads(stats) | {"cameras": []}).encode()
        return made

    def work(self) -> bool:
        for agent, http in self.nodes:
            r = http.post("tasks/lease", json={"agent_id": agent})
            if r.status_code != 200:
                continue
            task = r.json()
            self.ran.append(task["stage"])
            url = f"tasks/{task['task_id']}"
            if task["stage"] in self.failing:
                said = http.post(f"{url}/fail", json={"agent_id": agent, "error": BROKEN})
            else:
                outputs = {k: self.put(v) for k, v in self._outputs(task).items()}
                said = http.post(f"{url}/complete", json={"agent_id": agent, "outputs": outputs})
            assert said.status_code == 200, said.text
            return True
        return False


@pytest.fixture
def farm(tmp_path):
    farm = Failing(tmp_path)
    farm.node("x3", [*PHOTOS_ONLY, SPLAT])
    return farm


@pytest.fixture
def studio(tmp_path, farm):
    app = make_app(tmp_path / "studio", server_client_factory=farm.client, poll_interval_s=0.01)
    with TestClient(app, headers=AUTH) as c:
        yield c


@pytest.fixture
def pid(studio):
    return project(studio, "camera")[0]


def states(sheet):
    return {p["step"]: p["state"] for p in sheet["product_states"]}


def with_splat(studio, farm, pid, failing=(), **body):
    farm.failing = frozenset(failing)
    return full(studio, farm, pid, products=["mesh_dense", "splat"], **body)


def test_a_failed_dense_mesh_leaves_the_splat_and_the_cameras(studio, farm, pid):
    job = with_splat(studio, farm, pid, ["mesh/openmvs"])

    assert job["warnings"] == [f"No dense mesh or point cloud: it failed: {BROKEN}"]
    sheet = sheet_of(studio, pid)
    assert sheet["failed"] == [{"step": "dense", "error": BROKEN}]
    assert states(sheet) == {
        "fused": "not asked",
        "textured": "not asked",
        "dense": "failed",
        "splat": "made",
    }
    assert set(products_of(sheet)) == {"splat"}
    # The outcome stays what the cameras made it.
    assert sheet["outcome"]["state"] == "complete"
    assert f"No dense mesh or point cloud: it failed: {BROKEN}." in sheet["limits"]
    (listed,) = studio.get(f"{API}/projects/{pid}/jobs").json()
    assert listed["registration"] == {"photos": 3, "registered": 3}
    assert {"step": "dense", "state": "failed", "error": BROKEN} in listed["product_states"]


def test_a_pass_of_cameras_alone_is_stored_and_served(studio, farm, pid):
    with_splat(studio, farm, pid, ["mesh/openmvs", SPLAT])

    sheet = sheet_of(studio, pid)
    assert not products_of(sheet)
    assert [f["step"] for f in sheet["failed"]] == ["dense", "splat"]
    assert any(line.startswith("No surface was made") for line in sheet["limits"])
    cameras = studio.get(f"{API}/projects/{pid}/full-pass/cameras")
    assert cameras.status_code == 200 and len(cameras.json()["cameras"]) == 3
    phone = studio.get(f"{API}/projects/{pid}/phone").json()
    assert {p["id"]: p["state"] for p in phone["products"]} == {
        "mesh": "failed",
        "points": "failed",
        "splat": "failed",
    }
    assert studio.get(f"{API}/projects/{pid}/model-export?formats=ply").status_code == 404
    assert studio.get(f"{API}/projects/{pid}/findings").status_code in (200, 202)
    assert studio.get(f"{API}/projects/{pid}").status_code == 200


def test_a_product_added_that_fails_leaves_the_pass_as_it_was(studio, farm, pid):
    full(studio, farm, pid)
    before = sheet_of(studio, pid)
    farm.failing = frozenset([SPLAT])

    r = start(studio, pid, add=["splat"])
    job = finish(studio, farm, pid, r.json()["job_id"])

    assert job["state"] == "failed"
    assert job["error"] == f"The splat was not made: {BROKEN}. The pass is as it was."
    assert sheet_of(studio, pid) == before


def test_a_held_product_that_fails_as_one_is_added_is_carried_and_said(studio, farm, pid):
    full(studio, farm, pid)
    # A new dense mesh is asked of the node, which fails it.
    farm.coord.clear_cache("mesh/openmvs")
    farm.failing = frozenset(["mesh/openmvs"])

    full(studio, farm, pid, add=["splat"])

    sheet = sheet_of(studio, pid)
    assert states(sheet)["dense"] == "carried" and states(sheet)["splat"] == "made"
    assert {"mesh", "mesh_dense", "points", "splat"} <= set(products_of(sheet))
    assert (
        "The dense mesh shown is an earlier pass's: this pass did not make it." in sheet["limits"]
    )


def test_a_new_pass_says_what_the_previous_one_has_and_it_lacks(studio, farm, pid):
    with_splat(studio, farm, pid)
    first = sheet_of(studio, pid)["product_states"]
    assert [p["state"] for p in first] == ["not asked", "not asked", "made", "made"]

    with_splat(studio, farm, pid, ["mesh/openmvs"], from_scratch=True)

    sheet = sheet_of(studio, pid)
    (dense,) = [p for p in sheet["product_states"] if p["step"] == "dense"]
    assert dense["state"] == "failed" and dense["previous"].startswith("rec-")
    assert "The previous pass has a dense mesh." in sheet["limits"]
    assert "mesh_dense" not in products_of(sheet)


def test_a_splat_the_studio_left_out_is_skipped(studio, farm):
    pid = project(studio)[0]  # a workflow with a splat
    farm.coord.unpair(farm.coord.nodes()[0]["id"])
    farm.nodes.clear()
    farm.node("x3b", PHOTOS_ONLY)

    full(studio, farm, pid)

    assert states(sheet_of(studio, pid))["splat"] == "skipped"
