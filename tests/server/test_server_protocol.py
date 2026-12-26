import json

import pytest
import scene
from fastapi.testclient import TestClient

from recon.agent import Agent
from recon.server import ServerConfig, create_app
from recon.stages import STAGES

B = "/server/v1"


def _versions(stages):
    return {s: STAGES[s].version for s in stages}


def _register(server, stages=("mesh/tsdf", "mesh/textured", "datasheet/full")):
    body = {"name": "a", "stages": list(stages), "versions": _versions(stages)}
    r = server.post(f"{B}/agents/register", json=body)
    return r.json()["agent_id"]


def _job(server):
    body = scene.upload_scene(server)
    return server.post(f"{B}/jobs", json=body).json()["job_id"]


def test_blob_roundtrip_and_hash_refusal(server):
    data = b"hello"
    h = scene.sha(data)
    assert server.head(f"{B}/blobs/{h}").status_code == 404
    assert server.put(f"{B}/blobs/{h}", content=data).status_code == 201
    assert server.head(f"{B}/blobs/{h}").status_code == 200
    assert server.get(f"{B}/blobs/{h}").content == data

    wrong = server.put(f"{B}/blobs/{scene.sha(b'other')}", content=data)
    assert wrong.status_code == 400
    assert server.head(f"{B}/blobs/{scene.sha(b'other')}").status_code == 404


def test_blob_name_must_be_a_hash(server):
    assert server.put(f"{B}/blobs/..%2F..%2Fetc", content=b"x").status_code in (400, 404)
    assert server.put(f"{B}/blobs/{'A' * 64}", content=b"x").status_code == 400


def test_bearer_token_required_and_pairing_is_single_use(tmp_path, clock):
    app = create_app(ServerConfig(root=tmp_path / "s"), clock)
    c = TestClient(app)
    assert c.get(f"{B}/jobs/job-x").status_code == 401
    assert c.put(f"{B}/blobs/{scene.sha(b'x')}", content=b"x").status_code == 401

    code = c.post(f"{B}/pairing/start", json={"role": "studio"}).json()["code"]
    assert len(code) == 6
    wrong = "000000" if code != "000000" else "111111"
    assert c.post(f"{B}/pair", json={"code": wrong}).status_code == 403
    first = c.post(f"{B}/pair", json={"code": code})
    assert first.status_code == 200
    assert c.post(f"{B}/pair", json={"code": code}).status_code == 403
    token = first.json()["token"]
    assert c.get(f"{B}/jobs/job-x", headers={"Authorization": f"Bearer {token}"}).status_code == 404


def test_pairing_code_expires(tmp_path, clock):
    c = TestClient(create_app(ServerConfig(root=tmp_path / "s"), clock))
    code = c.post(f"{B}/pairing/start").json()["code"]
    clock.now += 301
    assert c.post(f"{B}/pair", json={"code": code}).status_code == 403


def test_pairing_start_refused_off_machine(tmp_path, clock):
    c = TestClient(create_app(ServerConfig(root=tmp_path / "s"), clock), client=("203.0.113.9", 1))
    assert c.post(f"{B}/pairing/start").status_code == 403


def test_lease_heartbeat_expiry_and_reoffer(server, clock):
    a1, a2 = _register(server), _register(server)
    job = _job(server)

    t = server.post(f"{B}/tasks/lease", json={"agent_id": a1}).json()
    assert t["stage"] == "mesh/tsdf" and t["lease_s"] == 60
    # Nothing else is queued: the datasheet task exists only after the mesh is done.
    assert server.post(f"{B}/tasks/lease", json={"agent_id": a2}).status_code == 204
    assert server.get(f"{B}/jobs/{job}").json()["state"] == "running"

    clock.now += 50
    assert server.post(f"{B}/tasks/{t['task_id']}/heartbeat", json={"agent_id": a1}).json() == {
        "lease_s": 60
    }
    clock.now += 50  # 100 s after the lease, but only 50 s after the renewal
    assert server.post(f"{B}/tasks/lease", json={"agent_id": a2}).status_code == 204

    clock.now += 20  # the renewed lease lapses
    again = server.post(f"{B}/tasks/lease", json={"agent_id": a2}).json()
    assert again["task_id"] == t["task_id"]

    # The first agent has lost the task: it can neither renew nor complete it.
    assert (
        server.post(f"{B}/tasks/{t['task_id']}/heartbeat", json={"agent_id": a1}).status_code == 409
    )
    assert (
        server.post(
            f"{B}/tasks/{t['task_id']}/complete", json={"agent_id": a1, "outputs": {}}
        ).status_code
        == 409
    )


def test_lease_only_to_agents_advertising_the_stage(server):
    a = _register(server, stages=["datasheet/full"])
    _job(server)
    assert server.post(f"{B}/tasks/lease", json={"agent_id": a}).status_code == 204


def test_repeated_lapse_fails_the_job(server, clock):
    a = _register(server)
    job = _job(server)
    for _ in range(3):
        assert server.post(f"{B}/tasks/lease", json={"agent_id": a}).status_code == 200
        clock.now += 61
    assert server.post(f"{B}/tasks/lease", json={"agent_id": a}).status_code == 204
    state = server.get(f"{B}/jobs/{job}").json()
    assert state["state"] == "failed" and "lapsed" in state["error"]


def test_job_rejects_missing_blobs(server):
    body = scene.upload_scene(server)
    body["inputs"]["depth"][0]["sha256"] = scene.sha(b"never uploaded")
    assert server.post(f"{B}/jobs", json=body).status_code == 400


def test_full_job_with_in_process_agent(server, tmp_path):
    job = _job(server)
    agent = Agent(server, cache_dir=tmp_path / "agent")
    assert agent.run_once() and agent.run_once() and agent.run_once()
    assert not agent.run_once()

    done = server.get(f"{B}/jobs/{job}").json()
    assert done["state"] == "done" and done["progress"] == 1.0
    assert set(done["outputs"]) >= {"mesh", "datasheet", "texture_stats"}
    texture = json.loads(server.get(f"{B}/blobs/{done['outputs']['texture_stats']}").content)
    # The scene uploads no working images: nothing to texture, and the job still finishes.
    assert texture["textured"] is False and "mesh_textured" not in done["outputs"]

    sheet = json.loads(server.get(f"{B}/blobs/{done['outputs']['datasheet']}").content)
    assert sheet["datasheet"] == 1
    assert sheet["scale"]["state"] == "metric-from-priors"
    assert sheet["registration"] == {"photos": 4, "registered": 4}
    assert sheet["mesh"]["triangles"] > 100
    # Four views 0.4 m apart, each seeing ~1 m wide, cover about 2 m along x.
    assert sheet["mesh"]["bbox_max"][0] - sheet["mesh"]["bbox_min"][0] > 1.2
    assert abs(sheet["mesh"]["bbox_max"][2]) < 0.05  # the floor is at z = 0

    glb = server.get(f"{B}/blobs/{done['outputs']['mesh']}").content
    assert glb[:4] == b"glTF"


def test_agent_reports_stage_exception_as_task_failure(server, tmp_path):
    body = scene.upload_scene(server)
    # No pose anywhere: an empty preview and an empty (inline) poses document.
    empty = json.dumps({"scale_state": "arbitrary", "cameras": []}).encode()
    body["inputs"]["preview"] = scene.put(server, empty)
    body["inputs"]["poses"] = {}
    job = server.post(f"{B}/jobs", json=body).json()["job_id"]

    assert Agent(server, cache_dir=tmp_path / "agent").run_once()
    state = server.get(f"{B}/jobs/{job}").json()
    assert state["state"] == "failed"
    assert "nothing to fuse" in state["error"]


def test_same_inputs_reuse_the_mesh_by_cache_key(server, tmp_path):
    first = _job(server)
    agent = Agent(server, cache_dir=tmp_path / "agent")
    while agent.run_once():
        pass
    assert server.get(f"{B}/jobs/{first}").json()["state"] == "done"

    second = _job(server)
    # The mesh and texture tasks are cache hits, so the only task left to lease is the datasheet.
    lease = server.post(f"{B}/tasks/lease", json={"agent_id": agent.register()}).json()
    assert (
        lease["stage"] == "datasheet/full" and lease["version"] == STAGES["datasheet/full"].version
    )
    assert server.get(f"{B}/jobs/{second}").json()["outputs"]["mesh"]


def test_agent_without_a_usable_backend_gets_nothing(server):
    gpu_only = server.post(
        f"{B}/agents/register",
        json={
            "name": "g",
            "backends": ["quantum"],
            "stages": ["mesh/tsdf"],
            "versions": _versions(["mesh/tsdf"]),
        },
    ).json()["agent_id"]
    _job(server)
    assert server.post(f"{B}/tasks/lease", json={"agent_id": gpu_only}).status_code == 204


def test_pairing_answers_reserve_tls_fields(tmp_path, clock):
    c = TestClient(create_app(ServerConfig(root=tmp_path / "s"), clock))
    start = c.post(f"{B}/pairing/start").json()
    assert start["fingerprint"] is None and start["scheme"] == "http"
    paired = c.post(f"{B}/pair", json={"code": start["code"]}).json()
    assert paired["fingerprint"] is None and paired["scheme"] == "http"


def test_job_inputs_are_validated(server):
    ok = scene.upload_scene(server)

    def post(**changes):
        inputs = {**ok["inputs"], **changes}
        return server.post(f"{B}/jobs", json={**ok, "inputs": inputs}).status_code

    assert post(depth=[]) == 400
    assert post(preview=None, poses=None) == 400
    assert post(preview="nothex") == 400
    assert server.post(f"{B}/jobs", json={**ok, "params": {"poses": "magic"}}).status_code == 422
    assert server.post(f"{B}/jobs", json={**ok, "recipe": "other"}).status_code == 400


def _stages(server, job):
    return server.get(f"{B}/jobs/{job}").json()["stages"]


def test_a_job_lists_the_recipe_stages_in_order(server, tmp_path):
    job = _job(server)
    waiting = {"state": "waiting", "attempts": 0}
    assert _stages(server, job) == [
        {
            "stage": "mesh/tsdf",
            "state": "waiting for a node",
            "attempts": 0,
            "reason": "waiting: no paired node offers mesh/tsdf",
        },
        {"stage": "mesh/textured", **waiting},
        {"stage": "datasheet/full", **waiting},
    ]
    agent = Agent(server, cache_dir=tmp_path / "agent")
    assert agent.run_once()
    assert [(s["stage"], s["state"], s["attempts"]) for s in _stages(server, job)] == [
        ("mesh/tsdf", "done", 1),
        ("mesh/textured", "queued", 0),
        ("datasheet/full", "waiting", 0),
    ]
    assert agent.run_once()
    assert agent.run_once()
    assert {s["state"] for s in _stages(server, job)} == {"done"}


def test_a_leased_stage_shows_as_running_and_a_failed_one_as_failed(server, clock):
    job = _job(server)
    agent_id = _register(server)
    task = server.post(f"{B}/tasks/lease", json={"agent_id": agent_id}).json()
    assert _stages(server, job)[0] == {
        "stage": "mesh/tsdf",
        "state": "running",
        "attempts": 1,
        "assigned_because": "only node that can run it",
    }
    server.post(f"{B}/tasks/{task['task_id']}/fail", json={"agent_id": agent_id, "error": "x"})
    assert _stages(server, job)[0]["state"] == "failed"


def test_an_agent_never_leases_more_than_its_memory_cap(server):
    """RFC-0020: a task needs its stage's base plus a share per photograph; mesh/tsdf needs about
    1 GB for the four-photograph scene."""
    _job(server)
    small = server.post(
        f"{B}/agents/register",
        json={
            "name": "small",
            "stages": ["mesh/tsdf"],
            "versions": _versions(["mesh/tsdf"]),
            "backends": ["cpu"],
            "memory_gb": 0.5,
        },
    ).json()["agent_id"]
    assert server.post(f"{B}/tasks/lease", json={"agent_id": small}).status_code == 204
    big = server.post(
        f"{B}/agents/register",
        json={
            "name": "big",
            "stages": ["mesh/tsdf"],
            "versions": _versions(["mesh/tsdf"]),
            "backends": ["cpu"],
            "memory_gb": 4,
        },
    ).json()["agent_id"]
    assert server.post(f"{B}/tasks/lease", json={"agent_id": big}).json()["stage"] == "mesh/tsdf"


def _fake_stage(produced: dict[str, bytes]):
    """A stage function that writes fixed bytes under the given output names."""

    def fn(inputs, params, workdir):
        out = {}
        for name, data in produced.items():
            (workdir / name).write_bytes(data)
            out[name] = workdir / name
        return out

    return fn


def test_dense_products_run_after_the_model_and_the_datasheet_waits_for_both(
    server, tmp_path, monkeypatch
):
    """plan-products-and-nodes: mesh/textured, then sfm/colmap, then mesh/openmvs and
    splat/brush (on any agent that offers them), then the datasheet with both."""
    import dataclasses

    from recon.stages import STAGES

    fakes = {
        "sfm/colmap": {"sfm_tar": b"tar", "sfm_stats": b'{"points": 3}', "sfm_cameras": b"{}"},
        "mesh/openmvs": {"mesh_dense_glb": b"glTF-dense"},
        "splat/brush": {"splat_ply": b"ply-splat"},
    }
    for name, produced in fakes.items():
        fake = dataclasses.replace(STAGES[name], fn=_fake_stage(produced))
        monkeypatch.setitem(STAGES, name, fake)
    body = scene.upload_scene(server)
    body["params"] = {"products": ["mesh_textured", "mesh_dense", "splat"]}
    # No agent offers the dense stages yet: refused at once, with the reason.
    _register(server)
    refused = server.post(f"{B}/jobs", json=body)
    assert refused.status_code == 409 and "mesh/openmvs" in refused.json()["detail"]

    every = ["mesh/tsdf", "mesh/textured", "sfm/colmap", "mesh/openmvs", "splat/brush",
             "datasheet/full"]  # fmt: skip
    agent = Agent(server, cache_dir=tmp_path / "agent", in_process=True)
    agent.register = lambda: _register_as(server, agent, every)  # type: ignore[method-assign]
    agent.register()
    job = server.post(f"{B}/jobs", json=body).json()["job_id"]
    assert [s["stage"] for s in _stages(server, job)] == every
    while agent.run_once():
        pass
    done = server.get(f"{B}/jobs/{job}").json()
    assert done["state"] == "done" and done["progress"] == 1.0
    assert {"mesh_dense_glb", "splat_ply", "datasheet"} <= set(done["outputs"])
    sheet = json.loads(server.get(f"{B}/blobs/{done['outputs']['datasheet']}").content)
    kinds = {p["kind"] for p in sheet["products"]}
    assert {"mesh", "mesh_dense", "splat"} <= kinds and sheet["sfm"] == {"points": 3}


def _register_as(server, agent, stages):
    r = server.post(
        f"{B}/agents/register",
        json={
            "name": "all",
            "stages": stages,
            "versions": _versions(stages),
            "backends": ["cpu", "mps"],
        },
    )
    agent.agent_id = r.json()["agent_id"]
    return agent.agent_id


def test_an_unknown_product_is_refused(server):
    body = scene.upload_scene(server)
    body["params"] = {"products": ["hologram"]}
    assert server.post(f"{B}/jobs", json=body).status_code == 400


def test_a_failed_product_cancels_its_sibling_and_hides_the_stash(server, tmp_path, monkeypatch):
    import dataclasses

    from recon.stages import STAGES

    def boom(inputs, params, workdir):
        raise RuntimeError("no GPU today")

    fakes = {
        "sfm/colmap": _fake_stage({"sfm_tar": b"tar", "sfm_stats": b"{}", "sfm_cameras": b"{}"}),
        "mesh/openmvs": boom,
        "splat/brush": _fake_stage({"splat_ply": b"ply"}),
    }
    for name, fn in fakes.items():
        monkeypatch.setitem(STAGES, name, dataclasses.replace(STAGES[name], fn=fn))
    every = ["mesh/tsdf", "mesh/textured", "sfm/colmap", "mesh/openmvs", "splat/brush",
             "datasheet/full"]  # fmt: skip
    agent = Agent(server, cache_dir=tmp_path / "agent", in_process=True)
    agent.register = lambda: _register_as(server, agent, every)  # type: ignore[method-assign]
    agent.register()
    body = scene.upload_scene(server)
    body["params"] = {"products": ["mesh_textured", "mesh_dense", "splat"]}
    job = server.post(f"{B}/jobs", json=body).json()["job_id"]
    while agent.run_once():
        pass
    state = server.get(f"{B}/jobs/{job}").json()
    assert state["state"] == "failed" and "no GPU today" in state["error"]
    by_stage = {s["stage"]: s["state"] for s in state["stages"]}
    assert by_stage["mesh/openmvs"] == "failed" and by_stage["splat/brush"] == "cancelled"
    assert "_datasheet" not in state["outputs"]


def test_products_must_be_a_list_of_names(server):
    body = scene.upload_scene(server)
    for bad in (7, None, "splat", [1]):
        body["params"] = {"products": bad}
        assert server.post(f"{B}/jobs", json=body).status_code == 400


def test_only_agents_seen_lately_make_a_dense_product_possible(server, clock):
    body = scene.upload_scene(server)
    body["params"] = {"products": ["mesh_textured", "splat"]}
    server.post(
        f"{B}/agents/register",
        json={
            "name": "gpu",
            "stages": ["sfm/colmap", "splat/brush"],
            "versions": _versions(["sfm/colmap", "splat/brush"]),
            "backends": ["mps"],
        },
    )
    assert server.post(f"{B}/jobs", json=body).status_code == 200
    clock.now += 3600  # the GPU node has not asked for work in an hour
    assert server.post(f"{B}/jobs", json=body).status_code == 409


def test_nodes_show_state_task_and_queue_and_can_be_paused_and_unpaired(tmp_path, clock):
    """The Studio's node view: one entry per pairing, its state, what it runs, the queue."""
    from fastapi.testclient import TestClient

    from recon.server.app import create_app
    from recon.server.config import ServerConfig

    app = create_app(ServerConfig(root=tmp_path / "s", bundles_dir=tmp_path / "b"), clock)
    studio, node = TestClient(app), TestClient(app)
    for client, name in ((studio, "studio"), (node, "x3")):
        role = {"role": "studio" if name == "studio" else "node"}
        code = client.post(f"{B}/pairing/start", json=role).json()["code"]
        token = client.post(f"{B}/pair", json={"code": code, "client_name": name}).json()["token"]
        client.headers["Authorization"] = f"Bearer {token}"
    agent = node.post(
        f"{B}/agents/register",
        json={"name": "x3", "stages": ["mesh/tsdf"], "backends": ["cpu"], "memory_gb": 8,
              "versions": _versions(["mesh/tsdf"]),
              "machine": {"os": "linux", "arch": "x86_64", "cores": 32}},
    ).json()["agent_id"]  # fmt: skip
    body = scene.upload_scene(studio)
    studio.post(f"{B}/jobs", json=body)

    view = studio.get(f"{B}/nodes").json()
    (x3,) = view["nodes"]
    assert x3["name"] == "x3" and x3["state"] == "idle" and x3["machine"]["cores"] == 32
    assert view["queue"][0]["stage"] == "mesh/tsdf" and view["queue"][0]["can_run"] == ["x3"]
    assert view["offered_stages"] == ["mesh/tsdf"]

    task = node.post(f"{B}/tasks/lease", json={"agent_id": agent}).json()
    busy = studio.get(f"{B}/nodes").json()["nodes"][0]
    assert busy["state"] == "busy" and busy["task"]["stage"] == "mesh/tsdf"
    # Working for ten minutes, heartbeating: still busy, never offline.
    for _ in range(20):
        clock.now += 30
        node.post(f"{B}/tasks/{task['task_id']}/heartbeat", json={"agent_id": agent})
    working = studio.get(f"{B}/nodes").json()["nodes"][0]
    assert working["state"] == "busy" and working["last_seen_s"] < 1

    assert studio.post(f"{B}/nodes/{x3['id']}/pause").status_code == 200
    assert studio.get(f"{B}/nodes").json()["nodes"][0]["state"] == "paused"
    studio.post(f"{B}/jobs", json=body)
    assert node.post(f"{B}/tasks/lease", json={"agent_id": agent}).status_code == 204
    studio.post(f"{B}/nodes/{x3['id']}/resume")

    clock.now += 600  # silent for ten minutes
    assert studio.get(f"{B}/nodes").json()["nodes"][0]["state"] == "offline"

    assert studio.delete(f"{B}/nodes/{x3['id']}").status_code == 200
    assert node.post(f"{B}/tasks/lease", json={"agent_id": agent}).status_code == 401
    assert studio.get(f"{B}/nodes").json()["nodes"] == []


def test_photographs_without_depth_make_the_dense_products_from_the_images(
    server, tmp_path, monkeypatch
):
    """An action camera or a DSLR: no depth, no poses. The job starts at the model from the
    photographs, makes the dense mesh, and the datasheet says the size is unknown."""
    import dataclasses

    from recon.stages import STAGES

    monkeypatch.setitem(STAGES, "sfm/colmap", dataclasses.replace(
        STAGES["sfm/colmap"], fn=_fake_stage(
        {"sfm_tar": b"tar", "sfm_stats": b"{}", "sfm_cameras": b"{}"})))  # fmt: skip
    import io

    import trimesh

    glb = io.BytesIO()
    trimesh.creation.box().export(glb, file_type="glb")
    monkeypatch.setitem(STAGES, "mesh/openmvs", dataclasses.replace(
        STAGES["mesh/openmvs"], fn=_fake_stage({"mesh_dense_glb": glb.getvalue()})))  # fmt: skip
    import numpy as np

    image = scene.put(server, scene.png(128, np.uint8))
    photos = [{"photo_id": f"{i:06d}.jpg", "sha256": image} for i in range(4)]
    body = {"kind": "full_pass", "recipe": "e2e-1", "inputs": {"working_images": photos}}
    every = ["sfm/colmap", "mesh/openmvs", "datasheet/full"]
    agent = Agent(server, cache_dir=tmp_path / "agent", in_process=True)
    agent.register = lambda: _register_as(server, agent, every)  # type: ignore[method-assign]
    agent.register()

    textured = {**body, "params": {"products": ["mesh_textured"]}}
    assert server.post(f"{B}/jobs", json=textured).status_code == 400
    job = server.post(f"{B}/jobs", json=body).json()["job_id"]  # mesh_dense by default
    assert [s["stage"] for s in _stages(server, job)] == every
    while agent.run_once():
        pass
    done = server.get(f"{B}/jobs/{job}").json()
    assert done["state"] == "done" and "mesh_dense_glb" in done["outputs"]
    sheet = json.loads(server.get(f"{B}/blobs/{done['outputs']['datasheet']}").content)
    assert sheet["scale"]["state"] == "arbitrary" and sheet["mesh"]["triangles"] == 12
    assert [p["kind"] for p in sheet["products"]] == ["mesh_dense"]
    assert any("photographs alone" in limit for limit in sheet["limits"])


def test_pairing_again_retires_the_old_pairing(tmp_path, clock):
    """A node that pairs again (the installer run twice) proves its old token and replaces it, so
    the node list keeps one entry, paused if the old one was; a wrong old token retires nothing."""
    from fastapi.testclient import TestClient

    from recon.server.app import create_app
    from recon.server.config import ServerConfig

    app = create_app(ServerConfig(root=tmp_path / "s", bundles_dir=tmp_path / "b"), clock)
    studio, node = TestClient(app), TestClient(app)

    def pair(client, name, replaces=None):
        role = {"role": "studio" if name == "studio" else "node"}
        code = client.post(f"{B}/pairing/start", json=role).json()["code"]
        body = {"code": code, "client_name": name} | ({"replaces": replaces} if replaces else {})
        token = client.post(f"{B}/pair", json=body).json()["token"]
        client.headers["Authorization"] = f"Bearer {token}"
        if name != "studio":
            client.post(f"{B}/agents/register", json={"name": name, "stages": ["mesh/tsdf"],
                        "versions": _versions(["mesh/tsdf"]), "backends": ["cpu"],
                        "memory_gb": 8})  # fmt: skip
        return token

    pair(studio, "studio")
    old = pair(node, "x3")
    (first,) = [n for n in studio.get(f"{B}/nodes").json()["nodes"] if n["name"] == "x3"]
    studio.post(f"{B}/nodes/{first['id']}/pause")
    pair(node, "x3", replaces=old)
    x3s = [n for n in studio.get(f"{B}/nodes").json()["nodes"] if n["name"] == "x3"]
    assert len(x3s) == 1 and x3s[0]["id"] != first["id"] and x3s[0]["state"] == "paused"
    assert (
        TestClient(app, headers={"Authorization": f"Bearer {old}"}).get(f"{B}/nodes").status_code
        == 401
    )
    pair(node, "x3", replaces="not-a-token")
    assert len([n for n in studio.get(f"{B}/nodes").json()["nodes"] if n["name"] == "x3"]) == 2


def test_jobs_of_two_projects_spread_over_nodes_or_queue_on_one(server):
    """Two jobs at once (owner, 2026-12-24): with two nodes each takes one; with one node the
    second waits in the queue, oldest first, and no job blocks the other."""

    def leased(job):
        stages = server.get(f"{B}/jobs/{job}").json()["stages"]
        return any(st["state"] == "running" for st in stages)

    a1, a2 = _register(server), _register(server)
    j1, j2 = _job(server), _job(server)
    server.post(f"{B}/tasks/lease", json={"agent_id": a1})
    server.post(f"{B}/tasks/lease", json={"agent_id": a2})
    assert leased(j1) and leased(j2)

    one = _register(server, stages=("mesh/tsdf",))
    j3, j4 = _job(server), _job(server)
    server.post(f"{B}/tasks/lease", json={"agent_id": one})
    assert leased(j3) and not leased(j4)  # oldest first
    queue = server.get(f"{B}/nodes").json()["queue"]
    assert [(q["job_id"], q["stage"]) for q in queue] == [(j4, "mesh/tsdf")]
    states = {job: server.get(f"{B}/jobs/{job}").json()["state"] for job in (j1, j2, j3, j4)}
    assert states == {j1: "running", j2: "running", j3: "running", j4: "queued"}


def _lease(server, agent_id):
    return server.post(f"{B}/tasks/lease", json={"agent_id": agent_id})


def test_cancelling_a_queued_job_stops_it_being_leased(server):
    a = _register(server)
    job = _job(server)

    r = server.post(f"{B}/jobs/{job}/cancel")
    assert r.status_code == 200 and r.json() == {"job_id": job, "state": "cancelled"}
    assert _lease(server, a).status_code == 204

    seen = server.get(f"{B}/jobs/{job}").json()
    assert seen["state"] == "cancelled" and "error" not in seen
    assert [s["state"] for s in seen["stages"]] == ["cancelled"] * 3
    assert server.get(f"{B}/nodes").json()["queue"] == []


def test_the_holder_of_a_cancelled_task_is_refused_and_nothing_follows(server):
    a = _register(server)
    job = _job(server)
    task = _lease(server, a).json()["task_id"]

    assert server.post(f"{B}/jobs/{job}/cancel").status_code == 200
    who = {"agent_id": a}
    assert server.post(f"{B}/tasks/{task}/heartbeat", json=who).status_code == 409
    done = {**who, "outputs": {}}
    assert server.post(f"{B}/tasks/{task}/complete", json=done).status_code == 409
    failed = {**who, "error": "late"}
    assert server.post(f"{B}/tasks/{task}/fail", json=failed).status_code == 409
    assert _lease(server, a).status_code == 204
    seen = server.get(f"{B}/jobs/{job}").json()
    assert seen["state"] == "cancelled" and seen["progress"] == 0.0


def test_cancelling_keeps_the_stages_already_done(server, tmp_path):
    job = _job(server)
    agent = Agent(server, cache_dir=tmp_path / "agent")
    assert agent.run_once()
    assert server.post(f"{B}/jobs/{job}/cancel").status_code == 200
    seen = server.get(f"{B}/jobs/{job}").json()
    assert [s["state"] for s in seen["stages"]] == ["done", "cancelled", "cancelled"]
    assert not agent.run_once()


def test_cancelling_a_finished_job_reports_its_real_state(server, tmp_path):
    job = _job(server)
    agent = Agent(server, cache_dir=tmp_path / "agent")
    while agent.run_once():
        pass
    assert server.post(f"{B}/jobs/{job}/cancel").json() == {"job_id": job, "state": "done"}
    assert server.get(f"{B}/jobs/{job}").json()["state"] == "done"


def test_cancelling_an_unknown_job_is_a_404_and_needs_a_token(server):
    assert server.post(f"{B}/jobs/job-x/cancel").status_code == 404
    bare = TestClient(server.app)
    assert bare.post(f"{B}/jobs/job-x/cancel").status_code == 401


def _named(server, name, stages=("mesh/tsdf", "mesh/textured", "datasheet/full")):
    body = {"name": name, "stages": list(stages), "versions": _versions(stages)}
    r = server.post(f"{B}/agents/register", json=body)
    return r.json()["agent_id"]


def _targeted(server, targets, **params):
    body = scene.upload_scene(server)
    body["params"] = {"targets": targets, **params}
    return server.post(f"{B}/jobs", json=body)


def _lease(server, agent):
    return server.post(f"{B}/tasks/lease", json={"agent_id": agent})


@pytest.mark.parametrize(
    "targets",
    [
        ["a"],
        {"mesh/tsdf": "a"},
        {"mesh/tsdf": []},
        {"mesh/tsdf": [""]},
        {"mesh/tsdf": [1]},
        {"mesh/nope": ["a"]},
        None,
    ],
)
def test_bad_targets_are_refused(server, targets):
    r = _targeted(server, targets)
    assert r.status_code == 400 and "targets" in r.json()["detail"]


def test_a_targeted_stage_is_leased_only_to_the_named_node(server):
    other, wanted = _named(server, "other"), _named(server, "x3")
    job = _targeted(server, {"mesh/tsdf": ["x3"]}).json()["job_id"]
    assert _lease(server, other).status_code == 204
    task = _lease(server, wanted).json()
    assert task["stage"] == "mesh/tsdf" and "targets" not in task["params"]
    assert server.get(f"{B}/jobs/{job}").json()["state"] == "running"


def test_the_queue_respects_targets_and_a_node_that_is_not_asking_is_waited_for(server):
    other = _named(server, "other")
    _named(server, "absent", stages=())
    job = _targeted(server, {"mesh/tsdf": ["absent"]})
    assert job.status_code == 200
    assert _lease(server, other).status_code == 204
    queued = server.get(f"{B}/nodes").json()["queue"]
    assert [q["can_run"] for q in queued] == [[]]


def test_the_queue_names_only_the_targeted_node(server):
    _named(server, "other")
    _targeted(server, {"mesh/tsdf": ["other", "absent"]})
    queued = server.get(f"{B}/nodes").json()["queue"]
    assert [q["can_run"] for q in queued] == [["other"]]


def test_a_targeted_dense_stage_nobody_offers_waits_instead_of_being_refused(server):
    body = scene.upload_scene(server)
    body["params"] = {"products": ["splat"]}
    assert server.post(f"{B}/jobs", json=body).status_code == 409
    body["params"]["targets"] = {s: ["gone"] for s in ("sfm/colmap", "splat/brush")}
    assert server.post(f"{B}/jobs", json=body).status_code == 409  # no node was ever called so
    _named(server, "gone", stages=())
    assert server.post(f"{B}/jobs", json=body).status_code == 200


@pytest.mark.parametrize("workflow", ["iphone", {"id": "iphone"}, {"id": 1, "version": 1}])
def test_a_bad_workflow_record_is_refused(server, workflow):
    body = scene.upload_scene(server)
    body["params"] = {"workflow": workflow}
    assert server.post(f"{B}/jobs", json=body).status_code == 400


def test_the_datasheet_task_carries_the_workflow(server, tmp_path):
    body = scene.upload_scene(server)
    body["params"] = {"workflow": {"id": "iphone", "version": 1}}
    job = server.post(f"{B}/jobs", json=body).json()["job_id"]
    agent = Agent(server, cache_dir=tmp_path / "agent")
    while agent.run_once():
        pass
    done = server.get(f"{B}/jobs/{job}").json()
    assert done["state"] == "done"
    sheet = json.loads(server.get(f"{B}/blobs/{done['outputs']['datasheet']}").content)
    assert sheet["provenance"]["workflow"] == {"id": "iphone", "version": 1}


def test_with_depth_the_products_asked_for_decide_the_stages(server, tmp_path, monkeypatch):
    """A workflow that switches the fused mesh or its texture off is honoured (owner,
    2026-12-24: the server ran both whatever was asked)."""
    import dataclasses

    from recon.stages import STAGES

    fakes = {
        "sfm/colmap": {"sfm_tar": b"tar", "sfm_stats": b'{"points": 3}', "sfm_cameras": b"{}"},
        "mesh/openmvs": {"mesh_dense_glb": trimesh_box()},
    }
    for name, produced in fakes.items():
        monkeypatch.setitem(
            STAGES, name, dataclasses.replace(STAGES[name], fn=_fake_stage(produced))
        )
    every = ["mesh/tsdf", "mesh/textured", "sfm/colmap", "mesh/openmvs", "datasheet/full"]
    agent = Agent(server, cache_dir=tmp_path / "agent", in_process=True)
    agent.register = lambda: _register_as(server, agent, every)  # type: ignore[method-assign]
    agent.register()

    def run(products):
        body = scene.upload_scene(server)
        body["params"] = {"products": products}
        job = server.post(f"{B}/jobs", json=body).json()["job_id"]
        stages = [s["stage"] for s in _stages(server, job)]
        while agent.run_once():
            pass
        done = server.get(f"{B}/jobs/{job}").json()
        assert done["state"] == "done", done
        sheet = json.loads(server.get(f"{B}/blobs/{done['outputs']['datasheet']}").content)
        return stages, set(done["outputs"]), {p["kind"] for p in sheet["products"]}

    # The fused mesh without its texture.
    stages, outputs, kinds = run(["mesh"])
    assert stages == ["mesh/tsdf", "datasheet/full"]
    assert "mesh" in outputs and "mesh_textured" not in outputs and "mesh_textured" not in kinds
    # The dense mesh alone, from photographs that happen to have depth: no fusion at all.
    stages, outputs, kinds = run(["mesh_dense"])
    assert stages == ["sfm/colmap", "mesh/openmvs", "datasheet/full"]
    assert "mesh_dense_glb" in outputs and "mesh" not in outputs
    assert "sfm_cameras" in outputs  # the pass's cameras come home with its products
    # Nothing asked for is refused.
    body = scene.upload_scene(server)
    body["params"] = {"products": []}
    assert server.post(f"{B}/jobs", json=body).status_code == 400


def trimesh_box() -> bytes:
    import trimesh

    return trimesh.creation.box().export(file_type="glb")


def test_a_job_says_what_a_finished_stage_left_out_and_takes_the_matching_budget(
    server, tmp_path, monkeypatch
):
    """A pass that placed 31 of 155 photographs read as a plain success (2026-12-24)."""
    import dataclasses
    import io

    import numpy as np
    import trimesh

    from recon.stages import STAGES

    said = "124 of 155 photographs were not placed"
    glb = io.BytesIO()
    trimesh.creation.box().export(glb, file_type="glb")
    fakes = {
        "sfm/colmap": {
            "sfm_tar": b"tar",
            "sfm_stats": json.dumps({"warning": said}).encode(),
            "sfm_cameras": b"{}",
        },
        "mesh/openmvs": {"mesh_dense_glb": glb.getvalue()},
    }
    for name, produced in fakes.items():
        fake = dataclasses.replace(STAGES[name], fn=_fake_stage(produced))
        monkeypatch.setitem(STAGES, name, fake)
    image = scene.put(server, scene.png(128, np.uint8))
    photos = [{"photo_id": f"{i:06d}.jpg", "sha256": image} for i in range(4)]
    body = {"kind": "full_pass", "recipe": "e2e-1", "inputs": {"working_images": photos}}
    every = ["sfm/colmap", "mesh/openmvs", "datasheet/full"]
    agent = Agent(server, cache_dir=tmp_path / "agent", in_process=True)
    agent.register = lambda: _register_as(server, agent, every)  # type: ignore[method-assign]
    agent.register()
    params = {"match_minutes": 45, "sift": "thorough"}
    answer = server.post(f"{B}/jobs", json={**body, "params": params}).json()
    assert not any("match_minutes" in w for w in answer.get("warnings", []))
    lease = server.app.state.coordinator._db.execute(
        "SELECT params FROM tasks WHERE stage='sfm/colmap'"
    ).fetchone()
    assert json.loads(lease["params"])["match_minutes"] == 45
    assert json.loads(lease["params"])["sift"] == "thorough"
    assert not any("sift" in w for w in answer.get("warnings", []))
    while agent.run_once():
        pass
    done = server.get(f"{B}/jobs/{answer['job_id']}").json()
    assert done["state"] == "done" and done["warnings"] == [said]
    assert [s.get("warning") for s in done["stages"]] == [said, None, None]
