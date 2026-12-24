"""RFC-0022 on the server: declared inputs and outputs, the blob check, limits, route callers."""

from __future__ import annotations

import dataclasses
import hashlib

import pytest
import scene
from fastapi.testclient import TestClient

from recon.server import ServerConfig, create_app
from recon.server.__main__ import main as server_main
from recon.stages import STAGES

B = "/server/v1"
ALL = sorted(STAGES)


def _register(server, stages=ALL):
    body = {"name": "a", "stages": list(stages), "backends": ["cpu", "mps"],
            "versions": {s: STAGES[s].version for s in stages}}  # fmt: skip
    return server.post(f"{B}/agents/register", json=body).json()["agent_id"]


def _lease(server, agent):
    return server.post(f"{B}/tasks/lease", json={"agent_id": agent})


def _complete(server, task, agent, outputs):
    body = {"agent_id": agent, "outputs": outputs}
    return server.post(f"{B}/tasks/{task}/complete", json=body)


def _post_job(server, body):
    return server.post(f"{B}/jobs", json=body)


def _uid(entry):
    return f"{entry['run_id']}/{entry['photo_id']}" if entry.get("run_id") else entry["photo_id"]


def _items(server, body):
    items = []
    for key, role in (("depth", "depth"), ("confidence", "confidence")):
        for entry in body["inputs"].get(key, []):
            size = len(server.get(f"{B}/blobs/{entry['sha256']}").content)
            items.append({"key": f"{role}/{_uid(entry)}", "role": role, "bytes": size,
                          "sha256": entry["sha256"]})  # fmt: skip
    return items


def _stage_of(server, job, name):
    stages = server.get(f"{B}/jobs/{job}").json()["stages"]
    return next(s for s in stages if s["stage"] == name)


def _out(server, *names):
    return {n: scene.put(server, f"result {n}".encode()) for n in names}


# I10: inputs are a declared list


def test_a_job_with_two_inputs_under_one_key_is_refused(server):
    body = scene.upload_scene(server)
    body["inputs"]["depth"].append(dict(body["inputs"]["depth"][0]))
    r = _post_job(server, body)
    assert r.status_code == 422 and "depth/000000.jpg" in r.json()["detail"]


@pytest.mark.parametrize("damage", ["size", "missing", "extra", "hash"])
def test_declared_items_must_agree_with_the_blobs_and_the_lists(server, damage):
    body = scene.upload_scene(server)
    items = _items(server, body)
    if damage == "size":
        items[0]["bytes"] += 1
    elif damage == "missing":
        del items[0]
    elif damage == "extra":
        items.append({**items[0], "key": "depth/999999.jpg"})
    else:
        items[0]["sha256"] = scene.put(server, b"another depth map")
        items[0]["bytes"] = len(b"another depth map")
    body["inputs"]["items"] = items
    r = _post_job(server, body)
    assert r.status_code == 422, r.text
    assert ("depth/999999.jpg" if damage == "extra" else "depth/000000.jpg") in r.json()["detail"]


def test_a_job_answers_its_inventory(server):
    body = scene.upload_scene(server)
    body["inputs"]["items"] = _items(server, body)
    body["inputs"]["omitted"] = [{"id": "run-a/000009.jpg", "reason": "unreadable"}]
    made = _post_job(server, body)
    assert made.status_code == 200 and "warnings" not in made.json()
    job = made.json()["job_id"]

    answer = server.get(f"{B}/jobs/{job}").json()["inventory"]
    assert answer["inputs"] == {"declared": 8, "verified": 8}
    assert answer["omitted"] == [{"id": "run-a/000009.jpg", "reason": "unreadable"}]
    assert answer["tasks"] == [{"stage": "mesh/tsdf", "inputs": 11, "outputs": []}]

    listed = server.get(f"{B}/jobs/{job}?items=true").json()["inventory"]["inputs"]["items"]
    assert listed == body["inputs"]["items"]

    agent = _register(server)
    task = _lease(server, agent).json()["task_id"]
    outputs = _out(server, "mesh_ply", "mesh_glb")
    assert _complete(server, task, agent, outputs).status_code == 200
    tsdf = server.get(f"{B}/jobs/{job}").json()["inventory"]["tasks"][0]
    assert tsdf["outputs"] == [
        {"name": n, "bytes": len(f"result {n}"), "sha256": outputs[n]}
        for n in ("mesh_glb", "mesh_ply")
    ]


def test_a_job_without_items_is_accepted_with_a_warning(server):
    made = _post_job(server, scene.upload_scene(server))
    assert made.status_code == 200
    assert any("items" in w for w in made.json()["warnings"])
    inventory = server.get(f"{B}/jobs/{made.json()['job_id']}").json()["inventory"]
    assert inventory["inputs"] == {"declared": 8, "verified": 8}


# H7: outputs are declared


def test_every_stage_declares_its_outputs():
    for stage in STAGES.values():
        assert stage.outputs, stage.name


def _splat_task(server):
    body = scene.upload_scene(server)
    body["params"] = {"products": ["splat"]}
    agent = _register(server)
    job = _post_job(server, body).json()["job_id"]
    sfm = _lease(server, agent).json()["task_id"]
    made = _out(server, "sfm_tar", "sfm_stats", "sfm_cameras")
    assert _complete(server, sfm, agent, made).status_code == 200
    return job, agent, _lease(server, agent).json()["task_id"]


def test_a_node_cannot_set_a_job_field_by_naming_an_output(server):
    job, agent, task = _splat_task(server)
    for name in ("datasheet", "_datasheet", "mesh"):
        r = _complete(server, task, agent, _out(server, "splat_ply", name))
        assert r.status_code == 422 and name in r.json()["detail"], name
    assert _stage_of(server, job, "splat/brush")["state"] == "running"
    assert "datasheet" not in server.get(f"{B}/jobs/{job}").json()["outputs"]
    assert _complete(server, task, agent, _out(server, "splat_ply")).status_code == 200


@pytest.mark.parametrize("given", [(), ("mesh_ply",)])
def test_a_missing_output_is_refused_and_the_task_stays_the_nodes(server, given):
    agent = _register(server)
    _post_job(server, scene.upload_scene(server))
    task = _lease(server, agent).json()["task_id"]
    r = _complete(server, task, agent, _out(server, *given))
    assert r.status_code == 422 and "mesh_glb" in r.json()["detail"], r.text
    assert _complete(server, task, agent, _out(server, "mesh_ply", "mesh_glb")).status_code == 200


def test_empty_outputs_of_the_texture_are_not_no_such_task(server):
    agent = _register(server)
    _post_job(server, scene.upload_scene(server))
    task = _lease(server, agent).json()["task_id"]
    _complete(server, task, agent, _out(server, "mesh_ply", "mesh_glb"))
    textured = _lease(server, agent).json()
    assert textured["stage"] == "mesh/textured"
    r = _complete(server, textured["task_id"], agent, {})
    assert r.status_code == 422 and "texture_stats" in r.json()["detail"]


def test_outputs_with_sizes_are_checked_and_the_old_form_warns(server):
    agent = _register(server)
    _post_job(server, scene.upload_scene(server))
    leased = _lease(server, agent).json()
    assert leased["sized_outputs"] is True
    hashes = _out(server, "mesh_ply", "mesh_glb")
    sized = {n: {"sha256": h, "bytes": len(f"result {n}")} for n, h in hashes.items()}

    wrong = {**sized, "mesh_glb": {**sized["mesh_glb"], "bytes": 3}}
    r = _complete(server, leased["task_id"], agent, wrong)
    assert r.status_code == 422 and "mesh_glb" in r.json()["detail"]
    r = _complete(server, leased["task_id"], agent, sized)
    assert r.status_code == 200 and r.json() == {"ok": True}
    # The same result again, the first answer lost on the way.
    assert _complete(server, leased["task_id"], agent, sized).status_code == 200
    old = _complete(server, leased["task_id"], agent, hashes)
    assert old.status_code == 200 and old.json()["warnings"]


# I9: a damaged blob does not stay


def _damage(server, sha, data=b"rotten"):
    server.app.state.store.path(sha).write_bytes(data)


def test_a_second_upload_replaces_a_damaged_blob(server, caplog):
    good = b"the good bytes"
    sha = scene.put(server, good)
    _damage(server, sha)
    assert server.put(f"{B}/blobs/{sha}", content=good).status_code == 201
    assert server.get(f"{B}/blobs/{sha}").content == good
    assert sha in caplog.text


def test_head_says_how_big_the_stored_blob_is(server):
    sha = scene.put(server, b"12345")
    assert server.head(f"{B}/blobs/{sha}").headers["content-length"] == "5"


def test_scrub_names_and_deletes_damaged_blobs(tmp_path, capsys):
    app = create_app(ServerConfig(root=tmp_path / "server"))
    store = app.state.store
    good, bad = (hashlib.sha256(x).hexdigest() for x in (b"good", b"bad"))
    store.put(good, b"good")
    store.put(bad, b"bad")
    store.path(bad).write_bytes(b"rot")
    where = ["--dir", str(tmp_path / "server")]
    assert server_main(["scrub", *where]) == 1
    assert bad in capsys.readouterr().out and store.has(bad)
    assert server_main(["scrub", "--delete", *where]) == 0
    assert not store.has(bad) and store.has(good)


@pytest.mark.parametrize("harm", ["gone", "short"])
def test_the_cache_does_not_serve_a_result_that_is_no_longer_whole(server, harm):
    agent = _register(server)
    _post_job(server, scene.upload_scene(server))
    task = _lease(server, agent).json()["task_id"]
    outputs = _out(server, "mesh_ply", "mesh_glb")
    _complete(server, task, agent, outputs)
    if harm == "gone":
        server.app.state.store.path(outputs["mesh_glb"]).unlink()
    else:
        _damage(server, outputs["mesh_glb"], b"r")
    second = _post_job(server, scene.upload_scene(server)).json()["job_id"]
    assert _stage_of(server, second, "mesh/tsdf")["state"] == "queued"


# H8: parameters


@pytest.mark.parametrize(
    "params",
    [
        {"voxel_length": 1e-6},
        {"voxel_length": "0.02"},
        {"target_faces": 10**400},
        {"sdf_trunc": 1e9},
        {"min_confidence": 7},
        {"min_confidence": True},
        {"poses": "magic"},
        {"job_id": "job-other"},
        {"rm_rf": 1},
    ],
)
def test_a_job_with_an_unknown_or_out_of_range_parameter_is_refused(server, params):
    body = scene.upload_scene(server) | {"params": params}
    r = _post_job(server, body)
    assert r.status_code == 422 and next(iter(params)) in r.json()["detail"], r.text


def test_a_parameter_of_a_stage_the_job_does_not_run_is_left_out_of_the_task(server):
    agent = _register(server)
    body = scene.upload_scene(server) | {"params": {"min_confidence": 1, "splat_steps": 4000}}
    made = _post_job(server, body)
    assert made.status_code == 200 and any("splat_steps" in w for w in made.json()["warnings"])
    assert _lease(server, agent).json()["params"] == {"min_confidence": 1}


# Limits and names


def _small(tmp_path, **caps):
    app = create_app(ServerConfig(root=tmp_path / "s", **caps))
    client = TestClient(app)
    app.state.coordinator.add_token(hashlib.sha256(b"t").hexdigest(), "t", "studio")
    client.headers["Authorization"] = "Bearer t"
    return client


def test_a_blob_over_the_cap_is_refused_and_not_kept(tmp_path):
    client = _small(tmp_path, max_studio_blob_bytes=100, max_image_bytes=20)
    for data in (b"x" * 101, b"\xff\xd8\xff" + b"x" * 30):
        sha = hashlib.sha256(data).hexdigest()
        assert client.put(f"{B}/blobs/{sha}", content=data).status_code == 413
        # Sent in pieces, with no Content-Length to believe.
        chunks = iter([data[:10], data[10:]])
        assert client.put(f"{B}/blobs/{sha}", content=chunks).status_code == 413
        assert not client.app.state.store.has(sha)
    assert not list((tmp_path / "s" / "blobs").rglob(".part-*"))
    assert scene.put(client, b"y" * 100)


def test_a_job_body_and_its_photograph_lists_are_capped(tmp_path):
    client = _small(tmp_path, max_job_bytes=2000, max_photos=3)
    body = scene.upload_scene(client, n=2)
    body["params"] = {"workflow": {"id": "w" * 3000, "version": 1}}
    assert _post_job(client, body).status_code == 413
    client = _small(tmp_path / "b", max_photos=3)
    r = _post_job(client, scene.upload_scene(client, n=4))
    assert r.status_code == 413 and "3" in r.json()["detail"]


def test_a_bundle_too_big_is_refused_before_it_is_read(tmp_path, monkeypatch):
    client = _small(tmp_path, max_bundle_bytes=10)
    sha = scene.put(client, b"z" * 50)
    monkeypatch.setattr(
        client.app.state.store, "get", lambda sha256: pytest.fail("read into memory")
    )
    assert client.post(f"{B}/shares", json={"bundle": sha}).status_code == 413


@pytest.mark.parametrize("bad", ["..", "a/b", "../../etc", ".hidden", "-rf", "x\n", "n" * 300])
def test_photograph_and_run_ids_that_are_not_names_are_refused(server, bad):
    for key in ("photo_id", "run_id"):
        body = scene.upload_scene(server)
        body["inputs"]["depth"][0][key] = bad
        assert _post_job(server, body).status_code == 422, (key, bad)


def test_a_body_without_a_token_is_refused_before_it_is_read(tmp_path):
    client = _small(tmp_path, max_job_bytes=10)
    del client.headers["Authorization"]
    r = client.post(f"{B}/jobs", content=b"{" * 100, headers={"content-type": "application/json"})
    assert r.status_code == 401


# Section 9: every route says who may call it


def test_every_route_declares_its_caller_and_an_undeclared_one_is_denied(tmp_path):
    from recon.server.access import CALLERS, caller_of

    app = create_app(ServerConfig(root=tmp_path / "s"))
    for route in app.routes:
        assert caller_of(route) in CALLERS, route.path

    @app.get(f"{B}/forgotten")
    def forgotten() -> dict:
        return {"secret": 1}

    client = TestClient(app)
    app.state.coordinator.add_token(hashlib.sha256(b"t").hexdigest(), "t")
    assert client.get(f"{B}/forgotten", headers={"Authorization": "Bearer t"}).status_code == 403
    assert client.get(f"{B}/forgotten").status_code == 403


def test_stage_output_lists_are_what_the_registry_says(server, monkeypatch):
    """A stage given another output by a later version is accepted as soon as it declares it."""
    stage = STAGES["mesh/tsdf"]
    more = dataclasses.replace(stage, outputs=(*stage.outputs, "extra"))
    monkeypatch.setitem(STAGES, "mesh/tsdf", more)
    agent = _register(server)
    _post_job(server, scene.upload_scene(server))
    task = _lease(server, agent).json()["task_id"]
    r = _complete(server, task, agent, _out(server, "mesh_ply", "mesh_glb"))
    assert r.status_code == 422 and "extra" in r.json()["detail"]
