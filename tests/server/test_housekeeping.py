"""What a node holds and the owner's commands to it, on the server and on the node."""

import hashlib
import json
import os
import time
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from test_late_results import _lapsed_out, _send
from test_server_hardening import B, _job, _lease, _pair

from recon import limits
from recon.agent import Agent, housekeeping, runner, settings
from recon.server import ServerConfig, create_app
from recon.server import housekeeping as server_side
from recon.stages import STAGES

NEW = {"housekeeping": True}
HOLDS = {
    "cache_bytes": 10**9, "cache_cap_bytes": 2 * 10**10, "cache_entries": 3, "results": 0,
    "results_bytes": 0, "results_oldest_s": None, "leftover_tasks": 0,
    "disk_free_bytes": 5 * 10**10, "running": False,
    "limits": {"keep_results_h": 24, "cache_max_gb": 20, "cache_max_days": 0},
}  # fmt: skip


@pytest.fixture
def app(tmp_path, clock):
    return create_app(ServerConfig(root=tmp_path / "s", bundles_dir=tmp_path / "b"), clock)


@pytest.fixture
def studio(app):
    return _pair(app, "studio")


def _node(app, machine=NEW):
    client = _pair(app, "node")
    body = {
        "name": "x3", "stages": ["mesh/tsdf"], "backends": ["cpu"], "machine": machine,
        "versions": {"mesh/tsdf": STAGES["mesh/tsdf"].version},
    }  # fmt: skip
    client.agent = client.post(f"{B}/agents/register", json=body).json()["agent_id"]
    client.node_id = hashlib.sha256(
        client.headers["Authorization"].removeprefix("Bearer ").encode()
    ).hexdigest()[:12]
    return client


def _ask(node, **said):
    return node.post(f"{B}/tasks/lease", json={"agent_id": node.agent} | said)


def _command(studio, node, kind="clear_cache", **more):
    return studio.post(f"{B}/nodes/{node.node_id}/commands", json={"kind": kind} | more)


def _listed(studio, node):
    (found,) = [n for n in studio.get(f"{B}/nodes").json()["nodes"] if n["id"] == node.node_id]
    return found


def test_what_a_node_says_it_holds_is_shown_to_the_owner(app, studio, clock):
    node = _node(app)
    assert _ask(node, holds=HOLDS).status_code == 204
    clock.now += 30

    said = _listed(studio, node)

    assert said["takes_commands"] is True
    assert said["holds"]["cache_bytes"] == 10**9 and said["holds"]["age_s"] == 30
    assert _ask(node).status_code == 204  # a poll with nothing to say keeps the last report
    assert _listed(studio, node)["holds"]["disk_free_bytes"] == 5 * 10**10
    assert _ask(node, holds=HOLDS | {"cache_bytes": -1}).status_code == 422


def test_a_command_waits_is_carried_and_its_outcome_kept(app, studio):
    node = _node(app)
    queued = _command(studio, node).json()
    assert _listed(studio, node)["commands"][0]["state"] == "waiting"

    carried = _ask(node).json()

    assert carried == {"commands": [{"id": queued["id"], "kind": "clear_cache", "params": {}}]}
    done = {"id": queued["id"], "ok": True, "freed_bytes": 42}
    assert _ask(node, outcomes=[done]).status_code == 204
    (said,) = _listed(studio, node)["commands"]
    assert (said["state"], said["freed_bytes"]) == ("done", 42)
    assert _ask(node, outcomes=[done]).status_code == 204  # told twice: once taken


def test_a_refused_command_says_why_and_only_the_last_outcomes_are_kept(app, studio, clock):
    node = _node(app)
    for n in range(7):
        number = _command(studio, node).json()["id"]
        clock.now += 1
        _ask(node, outcomes=[{"id": number, "ok": False, "reason": f"no {n}"}])

    kept = _listed(studio, node)["commands"]

    assert [c["reason"] for c in kept] == ["no 6", "no 5", "no 4", "no 3", "no 2"]
    assert {c["state"] for c in kept} == {"refused"}


def test_a_node_of_a_build_without_commands_is_never_sent_one(app, studio):
    node = _node(app, machine={})
    said = _command(studio, node)

    assert said.status_code == 409 and "does not take commands: update it" in said.text
    assert _listed(studio, node)["takes_commands"] is False


def test_a_node_that_went_back_to_an_older_build_is_not_sent_what_waits(app, studio):
    node = _node(app)
    _command(studio, node)
    body = {"name": "x3", "stages": ["mesh/tsdf"], "backends": ["cpu"]}
    node.agent = node.post(f"{B}/agents/register", json=body).json()["agent_id"]

    assert _ask(node).status_code == 204  # not a body it would read as a task


def test_a_command_outlives_a_restart_and_a_node_that_never_comes_is_not_surprised(
    app, studio, clock, tmp_path
):
    node = _node(app)
    number = _command(studio, node, "reset").json()["id"]
    again = create_app(app.state.config, clock)
    node2 = TestClient(again, base_url="http://testserver", headers=dict(node.headers))
    node2.agent = node.agent
    assert _ask(node2).json()["commands"][0]["id"] == number

    clock.now += server_side.WAITS_S + 1

    assert _ask(node2).status_code == 204
    kept = again.state.coordinator.commands_of(again.state.coordinator._token_of(node.node_id))
    assert kept[0]["state"] == "refused" and "did not ask within 7 days" in kept[0]["reason"]


def test_the_queue_is_small_and_the_commands_a_fixed_set(app, studio):
    node = _node(app)
    for _ in range(server_side.MAX_WAITING):
        assert _command(studio, node).status_code == 200
    assert _command(studio, node).status_code == 409
    other = _node(app)
    assert _command(studio, other, "rm -rf").status_code == 409
    assert _command(studio, other, "restart").status_code == 409
    assert _command(studio, other, "clear_cache", params={"path": "/"}).status_code == 409
    assert studio.post(f"{B}/nodes/nothing/commands", json={"kind": "reset"}).status_code == 404


def test_limits_are_held_to_their_bounds_and_the_nodes_disk(app, studio):
    node = _node(app)
    _ask(node, holds=HOLDS)

    def limit(**params):
        return _command(studio, node, "set_limits", params=params).status_code

    assert limit(keep_results_h=336, cache_max_gb=51.0, cache_max_days=90) == 200
    assert limit(keep_results_h=0) == 409 and limit(keep_results_h=337) == 409
    assert limit(cache_max_gb=52.0) == 409 and limit(cache_max_days=91) == 409
    assert limit(memory_gb=4) == 409 and limit() == 409
    _ask(node, holds=HOLDS | {"limits": HOLDS["limits"] | {"keep_results_h": 48}})
    assert "server's 24 h are refused" in _listed(studio, node)["keep_note"]


@pytest.mark.parametrize("stop", [False, True])
def test_a_reset_waits_for_the_running_task_unless_told_to_stop_it(app, studio, stop):
    node = _node(app)
    job = _job(studio)
    task = _lease(node, node.agent).json()["task_id"]
    queued = _command(studio, node, "reset", stop_task=stop).json()
    beat = node.post(f"{B}/tasks/{task}/heartbeat", json={"agent_id": node.agent})

    if stop:
        assert queued["cancelled_job"] == job and beat.status_code == 409
        assert studio.get(f"{B}/jobs/{job}").json()["state"] == "cancelled"
    else:
        assert beat.status_code == 200 and "commands" not in beat.json()
        assert studio.get(f"{B}/jobs/{job}").json()["state"] == "running"
    assert _ask(node).json()["commands"][0]["kind"] == "reset"


def test_clearing_the_cache_reaches_a_busy_node_by_its_heartbeat(app, studio):
    node = _node(app)
    _job(studio)
    task = _lease(node, node.agent).json()["task_id"]
    _command(studio, node)

    beat = node.post(f"{B}/tasks/{task}/heartbeat", json={"agent_id": node.agent}).json()

    assert [c["kind"] for c in beat["commands"]] == ["clear_cache"]


def test_a_paused_node_still_takes_commands(app, studio):
    node = _node(app)
    studio.post(f"{B}/nodes/{node.node_id}/pause")
    _command(studio, node)

    assert _ask(node).json()["commands"]


def test_the_late_result_window_is_the_owners_to_set(app, studio, clock):
    assert studio.get(f"{B}/settings/late-results").json() == {"hours": limits.RESULT_KEPT_H}
    for bad in (0, 337):
        said = studio.put(f"{B}/settings/late-results", json={"hours": bad})
        assert said.status_code == 422
    assert studio.put(f"{B}/settings/late-results", json={"hours": 48}).status_code == 200
    node, agent, job, task = _lapsed_out(app, studio, clock)
    assert studio.get(f"{B}/jobs/{job}").json()["late_result_h"] == 48
    clock.now += 47 * 3600

    assert _send(node, task, agent).status_code == 200


# on the node


def _agent(tmp_path, monkeypatch, answer=None, **more):
    def handle(request):
        if answer:
            return answer(request)
        return httpx.Response(200, json={"protocol": 2, "agent_id": "a"})

    client = httpx.Client(transport=httpx.MockTransport(handle), base_url="http://server")
    return Agent(client, tmp_path / "data", "n", **more)


def _fill(agent):
    blobs = []
    for n in range(3):
        data = bytes([n]) * 1000
        blobs.append(hashlib.sha256(data).hexdigest())
        (agent.cache / blobs[-1]).write_bytes(data)
    return blobs


def _result(agent, task, age=0.0):
    folder = agent.results / task
    folder.mkdir(parents=True)
    (folder / "0-mesh.ply").write_bytes(b"m" * 500)
    record = {
        "task_id": task, "sized": False, "files": {"mesh_ply": "0-mesh.ply"},
        "measured": {}, "made_at": time.time() - age,
    }  # fmt: skip
    (folder / "result.json").write_text(json.dumps(record))
    return folder


def test_a_node_measures_what_it_holds_without_following_links(tmp_path, monkeypatch):
    agent = _agent(tmp_path, monkeypatch)
    _fill(agent)
    _result(agent, "tsk-1", age=60)
    (tmp_path / "huge").write_bytes(b"x" * 10_000)
    (agent.cache / ("f" * 64)).symlink_to(tmp_path / "huge")
    (agent.cache.parent / f"{runner.TASK_PREFIX}999999999-old").mkdir()
    kept = agent.cache.parent / housekeeping.DIAGNOSIS_DIR / "tsk-2"
    kept.mkdir(parents=True)
    (kept / "database.db").write_bytes(b"d" * 500)

    said = agent.holds()

    assert (said["diagnosis"], said["diagnosis_bytes"]) == (1, 500)

    assert (said["cache_bytes"], said["cache_entries"]) == (3000, 3)
    assert said["results"] == 1 and said["results_oldest_s"] >= 60
    assert said["leftover_tasks"] == 1 and said["disk_free_bytes"] > 0
    assert said["limits"]["keep_results_h"] == limits.RESULT_KEPT_H


def test_a_node_looks_at_its_disk_only_now_and_then(tmp_path, monkeypatch):
    agent = _agent(tmp_path, monkeypatch)
    looks = []
    monkeypatch.setattr(agent, "holds", lambda: looks.append(1) or {"cache_bytes": 0})

    for _ in range(5):
        agent._was_said(agent._to_say())

    assert len(looks) == 1


def test_clearing_the_cache_keeps_what_the_running_task_holds(tmp_path, monkeypatch):
    agent = _agent(tmp_path, monkeypatch)
    held, *_ = _fill(agent)
    agent._held = {held}

    agent._obey([{"id": "c1", "kind": "clear_cache", "params": {}}], idle=False)

    assert [p.name for p in agent.cache.iterdir()] == [held]
    (said,) = agent._outcomes
    assert said == {"id": "c1", "ok": True, "freed_bytes": 2000, "reason": None}


def test_only_clearing_runs_beside_a_task_and_an_unknown_command_is_refused(tmp_path, monkeypatch):
    agent = _agent(tmp_path, monkeypatch)
    _fill(agent)

    agent._obey([{"id": "r", "kind": "reset"}], idle=False)
    assert agent._outcomes == [] and len(list(agent.cache.iterdir())) == 3
    agent._obey([{"id": "x", "kind": "run", "params": {"cmd": "id"}}], idle=True)
    agent._obey([{"id": "y", "kind": "clear_cache", "params": {"path": "/"}}], idle=True)

    assert [o["ok"] for o in agent._outcomes] == [False, False]
    assert len(list(agent.cache.iterdir())) == 3


def test_a_reset_hands_in_what_it_can_and_keeps_what_it_cannot_yet(tmp_path, monkeypatch):
    def answer(request):
        path = request.url.path
        if path.endswith("/health") or path.endswith("/agents/register"):
            return httpx.Response(200, json={"protocol": 2, "agent_id": "a"})
        if "/tsk-gone/claim" in path:
            return httpx.Response(410, json={"detail": "gone"})
        if "/tsk-busy/claim" in path:
            return httpx.Response(409, json={"detail": "busy"})
        return httpx.Response(200, json={})

    agent = _agent(tmp_path, monkeypatch, answer)
    _fill(agent)
    _result(agent, "tsk-gone")
    busy = _result(agent, "tsk-busy")
    _result(agent, "tsk-old", age=25 * 3600)
    (agent.results / "half").mkdir()
    left = agent.cache.parent / f"{runner.TASK_PREFIX}999999999-old"
    left.mkdir()
    (left / "scrap").write_bytes(b"s" * 100)

    agent._obey([{"id": "r", "kind": "reset"}], idle=True)

    assert [p.name for p in agent.results.iterdir()] == ["tsk-busy"] and busy.is_dir()
    assert not left.exists() and list(agent.cache.iterdir()) == []
    (said,) = agent._outcomes
    assert said["ok"] and said["freed_bytes"] > 3000
    assert said["reason"] == "1 result could not be handed in yet and is kept"


def _tree(path: Path) -> list[str]:
    return sorted(str(p.relative_to(path)) for p in path.rglob("*"))


def test_nothing_outside_the_data_folder_is_deleted(tmp_path, monkeypatch):
    outside = tmp_path / "precious"
    (outside / "inner").mkdir(parents=True)
    (outside / "inner" / "photo").write_bytes(b"p" * 100)
    (outside / ("a" * 64)).write_bytes(b"q")
    before = _tree(outside)
    agent = _agent(tmp_path, monkeypatch)
    data = agent.cache.parent
    agent.results.mkdir()
    (agent.cache / ("a" * 64)).symlink_to(outside / ("a" * 64))
    (agent.cache / ("b" * 64)).symlink_to(outside)
    (agent.results / "tsk-link").symlink_to(outside)
    (data / f"{runner.TASK_PREFIX}999999999-link").symlink_to(outside)
    scrap = data / f"{runner.TASK_PREFIX}999999999-real"
    scrap.mkdir()
    (scrap / "into").symlink_to(outside)

    agent._obey([{"id": "r", "kind": "reset"}], idle=True)

    assert _tree(outside) == before
    assert agent._outcomes[0]["ok"]
    assert list(agent.cache.iterdir()) == [] and list(agent.results.iterdir()) == []
    assert not scrap.exists()


@pytest.mark.parametrize("folder", ["blobs", "results", "kept"])
def test_a_folder_that_leads_outside_refuses_the_command(tmp_path, monkeypatch, folder):
    outside = tmp_path / "precious"
    outside.mkdir()
    (outside / ("c" * 64)).write_bytes(b"keep me")
    agent = _agent(tmp_path, monkeypatch)
    target = agent.cache.parent / folder
    if target.exists():
        target.rmdir()
    target.symlink_to(outside)

    agent._obey([{"id": "r", "kind": "reset"}], idle=True)

    assert (outside / ("c" * 64)).read_bytes() == b"keep me"
    (said,) = agent._outcomes
    assert not said["ok"] and "leads outside" in said["reason"]


def test_an_entry_outside_the_data_folder_is_never_removed(tmp_path):
    (tmp_path / "data").mkdir()
    (tmp_path / "other").write_text("x")

    with pytest.raises(housekeeping.OutsideError):
        housekeeping.remove(tmp_path / "data", tmp_path / "other")
    assert (tmp_path / "other").exists()


def test_new_limits_are_written_to_the_nodes_settings_and_take_effect(tmp_path, monkeypatch):
    monkeypatch.setenv("RECCE_AGENT_CONFIG", str(tmp_path / "agent.toml"))
    from recon.agent.__main__ import _keep_limits

    agent = _agent(tmp_path, monkeypatch, on_limits=_keep_limits)
    old, *_ = _fill(agent)
    then = time.time() - 3 * 86400
    os.utime(agent.cache / old, (then, then))

    changes = {"keep_results_h": 72, "cache_max_days": 2}
    agent._obey([{"id": "s", "kind": "set_limits", "params": changes}], idle=True)

    stored = settings.load()
    assert (stored.keep_results_h, stored.cache_max_days) == (72, 2)
    assert agent.keep_results_h == 72 and not (agent.cache / old).exists()
    agent._obey([{"id": "t", "kind": "set_limits", "params": {"cache_max_gb": 0}}], idle=True)
    assert list(agent.cache.iterdir()) == []
    bad = {"keep_results_h": 1000}
    agent._obey([{"id": "u", "kind": "set_limits", "params": bad}], idle=True)
    assert not agent._outcomes[-1]["ok"] and settings.load().keep_results_h == 72


def test_a_node_keeps_a_result_as_long_as_its_setting_says(tmp_path):
    folder = tmp_path / "results" / "tsk-1"
    folder.mkdir(parents=True)
    (folder / "result.json").write_text(json.dumps({"made_at": time.time() - 30 * 3600}))

    assert runner.busy_with(tmp_path) is None
    assert runner.busy_with(tmp_path, keep_s=48 * 3600) == "sending the result of task tsk-1"


def test_a_command_travels_from_the_owner_to_the_node_and_back(app, studio, tmp_path):
    node = _node(app)
    agent = Agent(node, tmp_path / "data", "x3", machine=None, allowed=["mesh/tsdf"])
    agent.register()
    agent.run_once()
    held = _fill(agent)
    assert held and _command(studio, node).status_code == 200

    agent.run_once()
    agent.run_once()

    (said,) = _listed(studio, node)["commands"]
    assert (said["state"], said["freed_bytes"]) == ("done", 3000)
    assert _listed(studio, node)["holds"]["cache_bytes"] == 0


# what a failed task leaves to find out why


def _left(folder: Path, size: int = 1000) -> Path:
    source = folder / "work" / housekeeping.DIAGNOSIS_DIR
    source.mkdir(parents=True)
    (source / "diagnosis.json").write_text("{}")
    (source / "database.db").write_bytes(b"d" * size)
    return source.parent


def _diagnoses(agent) -> list[str]:
    return sorted(p.name for p in (agent.cache.parent / housekeeping.DIAGNOSIS_DIR).glob("*"))


def test_a_failed_tasks_database_is_kept_and_said(tmp_path, monkeypatch):
    agent = _agent(tmp_path, monkeypatch)

    agent._keep_diagnosis({"task_id": "tsk-1"}, _left(agent.cache.parent))

    assert _diagnoses(agent) == ["tsk-1"]
    assert (agent.cache.parent / "diagnosis" / "tsk-1" / "database.db").is_file()
    assert "diagnosis/tsk-1" in agent._kept_note and "72 h" in agent._kept_note
    assert str(tmp_path) not in agent._kept_note  # the node's own path stays on the node


def test_nothing_of_a_members_task_is_kept(tmp_path, monkeypatch):
    agent = _agent(tmp_path, monkeypatch)

    agent._keep_diagnosis({"task_id": "tsk-1", "keep": False}, _left(agent.cache.parent))

    assert _diagnoses(agent) == [] and agent._kept_note == ""


def test_what_is_kept_goes_with_age_room_and_a_reset(tmp_path, monkeypatch):
    agent = _agent(tmp_path, monkeypatch)
    monkeypatch.setattr(housekeeping, "DIAGNOSIS_MAX_BYTES", 3000)
    for n in range(2):
        agent._keep_diagnosis({"task_id": f"tsk-{n}"}, _left(agent.cache.parent / str(n)))
    old = agent.cache.parent / "diagnosis" / "tsk-0"
    os.utime(old, (time.time() - 60,) * 2)

    agent._keep_diagnosis({"task_id": "tsk-2"}, _left(agent.cache.parent / "2"))
    assert _diagnoses(agent) == ["tsk-1", "tsk-2"]  # the oldest gave way

    past = time.time() - (housekeeping.DIAGNOSIS_KEPT_H * 3600 + 1)
    os.utime(agent.cache.parent / "diagnosis" / "tsk-1", (past, past))
    agent.holds()
    assert _diagnoses(agent) == ["tsk-2"]

    agent._obey([{"id": "r", "kind": "reset"}], idle=True)
    assert _diagnoses(agent) == []


def test_a_database_alone_over_the_room_is_kept_up_to_a_higher_bound(tmp_path, monkeypatch):
    agent = _agent(tmp_path, monkeypatch)
    monkeypatch.setattr(housekeeping, "DIAGNOSIS_MAX_BYTES", 500)
    monkeypatch.setattr(housekeeping, "DIAGNOSIS_ONE_MAX_BYTES", 5000)
    agent._keep_diagnosis({"task_id": "tsk-0"}, _left(agent.cache.parent / "0", 100))

    agent._keep_diagnosis({"task_id": "tsk-1"}, _left(agent.cache.parent / "1", 1000))
    agent.holds()

    kept = agent.cache.parent / "diagnosis" / "tsk-1"
    assert _diagnoses(agent) == ["tsk-1"]  # the older folder gave way
    assert sorted(p.name for p in kept.iterdir()) == ["database.db", "diagnosis.json"]
    agent._prune_diagnosis(room=0)  # a disk too full for a task takes it all
    assert _diagnoses(agent) == []


def test_a_database_over_the_higher_bound_is_left_and_the_counts_kept(tmp_path, monkeypatch):
    agent = _agent(tmp_path, monkeypatch)
    monkeypatch.setattr(housekeeping, "DIAGNOSIS_MAX_BYTES", 500)
    monkeypatch.setattr(housekeeping, "DIAGNOSIS_ONE_MAX_BYTES", 900)

    agent._keep_diagnosis({"task_id": "tsk-1"}, _left(agent.cache.parent))

    kept = agent.cache.parent / "diagnosis" / "tsk-1"
    assert [p.name for p in kept.iterdir()] == ["diagnosis.json"]


def test_a_node_from_before_says_nothing_of_diagnosis_folders(app, studio):
    node = _node(app)
    _ask(node, holds=HOLDS)
    assert _listed(studio, node)["holds"]["diagnosis"] is None
    _ask(node, holds=HOLDS | {"diagnosis": 2, "diagnosis_bytes": 7})
    said = _listed(studio, node)["holds"]
    assert (said["diagnosis"], said["diagnosis_bytes"]) == (2, 7)


@pytest.mark.parametrize("features", [None, ["cameras_only"], ["cameras_only", "rough_surface"]])
def test_an_older_server_gets_the_solve_without_the_rough_surface_it_would_refuse(
    tmp_path, monkeypatch, features
):
    sent = []

    def answer(request):
        if request.url.path.endswith("/complete"):
            sent.append(sorted(json.loads(request.content)["outputs"]))
        health = {} if features is None else {"features": features}
        return httpx.Response(200, json={"protocol": 2, "agent_id": "a"} | health)

    agent = _agent(tmp_path, monkeypatch, answer)
    folder = _result(agent, "tsk-1")
    (folder / "1-rough.ply").write_bytes(b"r")
    record = json.loads((folder / "result.json").read_text())
    record["files"]["rough_ply"] = "1-rough.ply"
    (folder / "result.json").write_text(json.dumps(record))

    agent.deliver()

    knows = "rough_surface" in (features or ())
    assert sent == [["mesh_ply", "rough_ply"] if knows else ["mesh_ply"]]
    assert not folder.exists()
