"""A later pass on the same inputs knows what ran out of memory where, a reduced dense mesh is not
reused where a node holds the asked size, and nor is an unguided camera solve where a node can
match guided (ADR-0023)."""

import hashlib
import json
import time

import pytest
import scene
from test_closing import _ask, _sfm_fleet, _sfm_job, _sfm_task
from test_release_review import EVERY, Worker
from test_retry_elsewhere import _dense_node, _dense_task, _kill_in, _lease, _node, _state

from recon.server.coordinator import STARVED_KEPT_S
from recon.stages import STAGES

B = "/server/v1"
REDUCED = {"faces": 10, "asked_faces": 20, "warning": "The dense mesh was reduced."}


def _task_of(server, job):
    db = server.app.state.coordinator._db
    return db.execute(
        "SELECT * FROM tasks WHERE job_id=? AND stage='mesh/openmvs'", (job,)
    ).fetchone()


def _dense_pass(server):
    """`_dense_task` with the datasheet's base, which a finished or reused mesh goes on to."""
    coord = server.app.state.coordinator
    spec = {
        "kind": "full_pass",
        "recipe": "e2e-1",
        "products": [],
        "counts": {"photos": 226, "depth_maps": 0},
        "long_side": 2421,
    }
    job = coord.create_job(spec, {}, {})
    base = {"inputs": {}, "params": {"job_id": job, "counts": spec["counts"], "fusion": None}}
    coord._db.execute("DELETE FROM tasks WHERE job_id=?", (job,))
    coord._db.execute(
        "UPDATE jobs SET outputs=? WHERE job_id=?", (json.dumps({"_datasheet": base}), job)
    )
    coord._add_task(job, 0, "mesh/openmvs", {}, {})
    coord._db.commit()
    return job


def _killed_twice(server, node):
    job = _dense_task(server)
    for _ in range(2):
        _kill_in(server, node, _lease(server, node))
    assert _state(server, job)["state"] == "failed"
    return job


def test_a_new_pass_is_not_given_unchanged_to_the_node_that_was_killed(server, clock):
    x3 = _dense_node(server, "x3", 24)
    _killed_twice(server, x3)
    job = _dense_task(server)
    assert _lease(server, x3) is None
    state = _state(server, job)
    assert state["state"] == "failed" and not state.get("blocked")
    today = time.strftime("%Y-%m-%d", time.gmtime(clock()))
    said = ("ran out of memory on x3", "23.6 GB", today, "more memory", "from scratch")
    for part in said:
        assert part in state["error"]


def test_a_new_pass_gets_the_tighter_plan_where_no_node_is_roomier(server):
    x3 = _dense_node(server, "x3", 24)
    job = _dense_task(server)
    _kill_in(server, x3, _lease(server, x3))
    server.app.state.coordinator.cancel_job(job)
    _dense_node(server, "mac", 24)
    mac = _dense_node(server, "mac", 24)
    again = _dense_task(server)
    assert _lease(server, mac) is None
    task = _lease(server, x3)
    assert task["params"]["tighter_plan"] is True and task["cache_key"] is None
    assert task["resume_key"] == STAGES["mesh/openmvs"].cache_key({}, {})
    assert _task_of(server, again)["attempts"] == 1


def test_a_new_pass_goes_to_the_roomier_node(server):
    x3 = _dense_node(server, "x3", 24)
    _killed_twice(server, x3)
    big = _dense_node(server, "dgx", 128)
    _dense_task(server)
    assert _lease(server, x3) is None
    assert "tighter_plan" not in _lease(server, big)["params"]


def test_two_nodes_that_were_killed_do_not_ask_each_other_for_ever(server):
    coord = server.app.state.coordinator
    x3, big = _dense_node(server, "x3", 24), _dense_node(server, "dgx", 32)
    for node, name, limit in ((x3, "x3", 23.6e9), (big, "dgx", 31e9)):
        job = _dense_task(server)
        coord._db.execute(
            "UPDATE tasks SET targets=? WHERE job_id=?", (json.dumps([name]), job)
        )  # fmt: skip
        _kill_in(server, node, _lease(server, node), limit=limit)
        coord.cancel_job(job)
    _dense_task(server)
    assert _lease(server, x3) is None  # the roomier one is preferred
    assert _lease(server, big)["params"]["tighter_plan"] is True


def test_other_inputs_are_not_affected(server):
    x3 = _dense_node(server, "x3", 24)
    _killed_twice(server, x3)
    coord = server.app.state.coordinator
    job = _dense_task(server)
    coord._db.execute("DELETE FROM tasks WHERE job_id=?", (job,))
    coord._add_task(job, 0, "mesh/openmvs", {}, {"resolution_level": 2})
    coord._db.commit()
    task = _lease(server, x3)
    assert task["params"] == {"resolution_level": 2}


def test_a_node_that_comes_back_with_a_larger_allowance_is_given_it_again(server):
    x3 = _dense_node(server, "x3", 24)
    _killed_twice(server, x3)
    same = _dense_node(server, "x3", 24)
    refused = _dense_task(server)
    assert _lease(server, same) is None
    assert _state(server, refused)["state"] == "failed"
    more = _dense_node(server, "x3", 25)
    job = _dense_task(server)
    task = _lease(server, more)
    assert task and "tighter_plan" not in task["params"]
    assert _task_of(server, job)["state"] == "leased"


def test_the_record_expires(server, clock):
    x3 = _dense_node(server, "x3", 24)
    _killed_twice(server, x3)
    clock.now += STARVED_KEPT_S + 1
    _dense_task(server)
    task = _lease(server, x3)
    assert task and "tighter_plan" not in task["params"]


def test_the_lease_says_that_a_pass_is_from_scratch(server):
    x3 = _dense_node(server, "x3", 24)
    coord = server.app.state.coordinator
    job = _dense_task(server)
    coord._db.execute(
        "UPDATE jobs SET spec=json_set(spec, '$.from_scratch', json('true')) WHERE job_id=?", (job,)
    )
    first = _lease(server, x3)
    assert first["from_scratch"] is True
    _kill_in(server, x3, first)
    assert _lease(server, x3)["from_scratch"] is True
    server.app.state.coordinator.cancel_job(job)
    _dense_task(server)
    assert "from_scratch" not in _lease(server, _dense_node(server, "dgx", 128))


def _from_scratch(server, job):
    server.app.state.coordinator._db.execute(
        "UPDATE jobs SET spec=json_set(spec, '$.from_scratch', json('true')) WHERE job_id=?", (job,)
    )


def test_a_camera_solve_of_photographs_alone_does_not_wait_for_a_node_that_ran_out(server):
    node = Worker(server.app, name="x3", memory_gb=24, stages=list(EVERY))
    body = scene.upload_scene(server)
    body["inputs"]["working_images"] = body["inputs"].pop("depth")
    del body["inputs"]["confidence"]
    body["params"] = {"products": ["mesh_dense"]}
    first = server.post(f"{B}/jobs", json=body).json()["job_id"]
    assert node.fail(node.lease(), "StageMemoryError: the system killed it").status_code == 200
    assert _state(server, first)["state"] == "failed"
    again = server.post(f"{B}/jobs", json=body).json()["job_id"]
    assert node.lease() is None
    state = _state(server, again)
    assert state["state"] == "failed", state
    assert "sfm/colmap" in state["error"] and "ran out of memory on x3" in state["error"]


def test_a_pass_without_its_dense_mesh_goes_on_where_no_node_may_take_it(server):
    x3 = _dense_node(server, "x3", 24)
    _killed_twice(server, x3)
    job = _dense_pass(server)
    assert _lease(server, x3) is None
    assert _task_of(server, job)["state"] == "failed"
    assert "ran out of memory on x3" in _task_of(server, job)["error"]


def test_a_roomier_node_that_is_off_is_waited_for(server, clock):
    x3 = _dense_node(server, "x3", 24)
    _killed_twice(server, x3)
    _dense_node(server, "dgx", 128)
    clock.now += 200
    job = _dense_task(server)
    assert _lease(server, x3) is None
    assert _state(server, job)["state"] != "failed"
    assert _task_of(server, job)["state"] == "queued"


def test_a_pass_from_scratch_makes_a_new_attempt_and_its_kill_is_remembered(server, clock):
    x3 = _dense_node(server, "x3", 24)
    _killed_twice(server, x3)
    clock.now += STARVED_KEPT_S - 86400
    x3 = _dense_node(server, "x3", 24)
    job = _dense_task(server)
    _from_scratch(server, job)
    task = _lease(server, x3)
    assert task and "tighter_plan" not in task["params"]
    _kill_in(server, x3, task)
    server.app.state.coordinator.cancel_job(job)
    clock.now += 2 * 86400  # the first two kills are forgotten, this one is not
    x3 = _dense_node(server, "x3", 24)
    _dense_task(server)
    assert _lease(server, x3)["params"]["tighter_plan"] is True


def test_one_members_failure_does_not_bar_anothers_task(server):
    node = Worker(server.app, name="x3", memory_gb=24, stages=["mesh/openmvs"])
    x3 = ({"Authorization": node.client.headers["Authorization"]}, node.agent)
    _killed_twice(server, x3)
    job = _dense_task(server)
    server.app.state.coordinator._db.execute(
        "UPDATE tasks SET member_id='m-other' WHERE job_id=?", (job,)
    )
    task = _lease(server, x3)
    assert task and "tighter_plan" not in task["params"]


@pytest.mark.parametrize(
    ("stage", "forgotten"), [(None, True), ("mesh/openmvs", True), ("sfm/colmap", False)]
)
def test_clearing_the_cache_forgets_memory_failures(server, stage, forgotten):
    x3 = _dense_node(server, "x3", 24)
    _killed_twice(server, x3)
    server.app.state.coordinator.clear_cache(stage)
    _dense_task(server)
    assert (_lease(server, x3) is not None) is forgotten


# a reduced result


def _finish(server, node, task, stats):
    headers, agent = node
    outputs = {}
    for name, data in (
        ("mesh_dense_glb", b"glTF" + task["task_id"].encode()),
        ("mesh_dense_stats", json.dumps(stats | {"by": task["task_id"]}).encode()),
    ):
        sha = hashlib.sha256(data).hexdigest()
        assert server.put(f"{B}/blobs/{sha}", content=data, headers=headers).status_code == 201
        outputs[name] = sha
    body = {"agent_id": agent, "outputs": outputs}
    url = f"{B}/tasks/{task['task_id']}/complete"
    assert server.post(url, json=body, headers=headers).status_code == 200
    return outputs


def _outputs(server, job):
    return json.loads(_task_of(server, job)["outputs"])


def _note(server, job):
    return _task_of(server, job)["note"]


def test_a_reduced_mesh_is_reused_while_no_node_holds_the_asked_size_and_says_so(server):
    x3 = _dense_node(server, "x3", 24)
    _dense_pass(server)
    made = _finish(server, x3, _lease(server, x3), REDUCED)
    job = _dense_pass(server)
    assert _task_of(server, job)["state"] == "done" and _outputs(server, job) == made
    assert "reduced" in _note(server, job) and "no live node" in _note(server, job)


def test_a_roomier_node_makes_it_again_and_its_result_replaces_the_reduced_one(server):
    x3 = _dense_node(server, "x3", 24)
    _dense_pass(server)
    _finish(server, x3, _lease(server, x3), REDUCED)
    big = _dense_node(server, "dgx", 128)
    job = _dense_pass(server)
    assert _task_of(server, job)["state"] == "queued"
    whole = _finish(server, big, _lease(server, big), {})
    later = _dense_pass(server)
    assert _outputs(server, later) == whole and _note(server, later) is None


def test_a_roomy_node_that_still_reduced_it_is_not_asked_again(server):
    big = _dense_node(server, "dgx", 128)
    _dense_pass(server)
    made = _finish(server, big, _lease(server, big), REDUCED)
    job = _dense_pass(server)
    assert _outputs(server, job) == made


def test_a_whole_mesh_is_reused_without_a_word(server):
    x3 = _dense_node(server, "x3", 24)
    _dense_pass(server)
    _finish(server, x3, _lease(server, x3), {"plan": {}})
    _dense_node(server, "dgx", 128)
    job = _dense_pass(server)
    assert _task_of(server, job)["state"] == "done" and _note(server, job) is None


# the asked size is the node's: photographs alone are not held to OpenMVS's 2,560 px


def _large_pass(server, depth_maps):
    """A dense mesh of 100 photographs at 6,400 px: a node makes depth maps of 3,200 px from
    photographs alone (80.8 GB), of 2,560 px beside depth (64.2 GB)."""
    coord = server.app.state.coordinator
    spec = {
        "kind": "full_pass",
        "recipe": "e2e-1",
        "products": [],
        "counts": {"photos": 100, "depth_maps": depth_maps},
        "long_side": 6400,
    }
    job = coord.create_job(spec, {}, {})
    base = {"inputs": {}, "params": {"job_id": job, "counts": spec["counts"], "fusion": None}}
    coord._db.execute("DELETE FROM tasks WHERE job_id=?", (job,))
    coord._db.execute(
        "UPDATE jobs SET outputs=? WHERE job_id=?", (json.dumps({"_datasheet": base}), job)
    )
    coord._add_task(job, 0, "mesh/openmvs", {}, {})
    coord._db.commit()
    return job


@pytest.mark.parametrize(("depth_maps", "taken"), [(0, False), (100, True)])
def test_a_large_working_size_is_left_for_a_node_that_holds_it(server, depth_maps, taken):
    small = _dense_node(server, "x3", 70)
    _dense_node(server, "dgx", 128)
    _large_pass(server, depth_maps)
    assert bool(_lease(server, small)) is taken


def test_a_reduced_large_mesh_is_not_reused_over_a_node_that_holds_the_asked_size(server):
    x3 = _dense_node(server, "x3", 70)
    _large_pass(server, 0)
    _finish(server, x3, _lease(server, x3), REDUCED)
    _dense_node(server, "mac", 70)
    again = _large_pass(server, 0)
    assert _task_of(server, again)["state"] == "done"
    assert "80.82 GB" in _note(server, again)
    _dense_node(server, "dgx", 128)
    job = _large_pass(server, 0)
    assert _task_of(server, job)["state"] == "queued"


# the matching


def _solved(coord):
    """The latest solve is taken to have been made."""
    coord._db.execute(
        "UPDATE tasks SET state='done', outputs=? WHERE task_id="
        "(SELECT task_id FROM tasks WHERE stage='sfm/colmap' ORDER BY rowid DESC LIMIT 1)",
        (json.dumps({n: "0" * 64 for n in STAGES["sfm/colmap"].outputs}),),
    )
    coord._db.commit()


def _solve_state(coord):
    return coord._db.execute(
        "SELECT state, note FROM tasks WHERE stage='sfm/colmap' ORDER BY rowid DESC"
    ).fetchone()


def test_a_guided_solve_serves_a_pass_that_could_only_be_unguided(tmp_path, clock):
    coord, ids = _sfm_fleet(tmp_path, clock, 1024.0, 12.0)
    _sfm_job(coord, photos=500)
    assert _ask(coord, ids, 1024.0)["params"]["guided"] == "required"
    _solved(coord)
    clock.now += coord.LIVE_S + 1  # the big node is off
    _ask(coord, ids, 12.0)
    _sfm_job(coord, photos=500)
    assert _solve_state(coord)["state"] == "done"
    assert _sfm_task(coord)[0]["guided"] == "required"


def test_an_unguided_solve_serves_while_no_node_can_match_guided_and_says_so(tmp_path, clock):
    coord, _ = _sfm_fleet(tmp_path, clock, 12.0)
    _sfm_job(coord, photos=500)
    _solved(coord)
    _sfm_job(coord, photos=500)
    assert _solve_state(coord)["state"] == "done"
    assert "reused" in _solve_state(coord)["note"] and "faster" in _solve_state(coord)["note"]


def test_an_unguided_solve_is_made_again_once_a_node_can_match_guided(tmp_path, clock):
    coord, ids = _sfm_fleet(tmp_path, clock, 1024.0, 12.0)
    clock.now += coord.LIVE_S + 1
    _ask(coord, ids, 12.0)
    _sfm_job(coord, photos=500)
    _solved(coord)
    _ask(coord, ids, 1024.0)  # it is back
    _sfm_job(coord, photos=500)
    assert _solve_state(coord)["state"] == "queued"
    task = _ask(coord, ids, 1024.0)
    assert task["params"]["guided"] == "required"
    _solved(coord)
    clock.now += coord.LIVE_S + 1  # and gone again: the guided result is the one served
    _ask(coord, ids, 12.0)
    _sfm_job(coord, photos=500)
    assert _sfm_task(coord)[0]["guided"] == "required"
    assert _solve_state(coord)["state"] == "done"


def test_a_matching_the_studio_named_takes_only_that_one(tmp_path, clock):
    coord, _ = _sfm_fleet(tmp_path, clock, 1024.0)
    _sfm_job(coord, photos=500, guided="off")
    _solved(coord)
    _sfm_job(coord, photos=500, guided="required")
    assert _solve_state(coord)["state"] == "queued"


def test_a_result_records_the_matching_it_was_made_with(server):
    coord = server.app.state.coordinator
    x3 = _dense_node(server, "x3", 24)
    agent = x3[1]
    assert json.loads(coord._producer(agent, "sfm/colmap", {"guided": "off"}))["matching"] == "off"
    assert "matching" not in json.loads(coord._producer(agent, "mesh/openmvs", {}))


assert _node  # the registration the dense node is made with
