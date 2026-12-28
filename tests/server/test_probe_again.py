"""A node looks at its tools again: when a stage finds one missing, and on a slow timer
(ADR-0023). The stage and the probe are faked."""

import dataclasses
import hashlib

import pytest
import scene
from fastapi.testclient import TestClient

from recon.agent import Agent, runner
from recon.agent.capabilities import Machine
from recon.stages import STAGES, child, external, mesh_openmvs

B = "/server/v1"
HAS = Machine("linux", "arm64", 2, 3.0, ("cpu",), ("open3d",))
HASNT = dataclasses.replace(HAS, tools=())


@pytest.fixture
def missing(monkeypatch):
    def gone(inputs, params, workdir):
        raise external.ToolMissingError("Open3D is not installed on this node")

    monkeypatch.setitem(STAGES, "mesh/tsdf", dataclasses.replace(STAGES["mesh/tsdf"], fn=gone))


def _agent(server, tmp_path, found):
    token = "node-x3"  # noqa: S105
    server.app.state.coordinator.add_token(hashlib.sha256(token.encode()).hexdigest(), "x3", "node")
    node = TestClient(server.app, base_url="http://testserver")
    node.headers["Authorization"] = f"Bearer {token}"
    agent = Agent(
        node,
        cache_dir=tmp_path / "x3",
        name="x3",
        machine=HAS,
        allowed=["mesh/tsdf"],
        in_process=True,
        probe=lambda: found[-1],
    )
    agent.register()
    return agent


def _job(server):
    return server.post(f"{B}/jobs", json=scene.upload_scene(server)).json()["job_id"]


def _stage(server, job):
    return server.get(f"{B}/jobs/{job}").json()["stages"][0]


def _offered(server):
    return server.app.state.coordinator.offered_stages()


def test_a_missing_tool_hands_the_task_back_and_withdraws_the_stage(server, tmp_path, missing):
    job, found = _job(server), [HASNT]
    agent = _agent(server, tmp_path, found)
    assert agent.run_once()
    stage = _stage(server, job)
    assert stage["state"] == "waiting for a node" and stage["attempts"] == 0
    assert "no paired node offers mesh/tsdf" in stage["reason"]
    assert "mesh/tsdf" not in _offered(server)
    assert not agent.run_once()
    found.append(HAS)
    assert agent.probe_again()
    assert "mesh/tsdf" in _offered(server)


def test_a_probe_that_still_finds_the_tool_does_not_ask_for_the_task_again(
    server, tmp_path, missing
):
    job = _job(server)
    agent = _agent(server, tmp_path, [HAS])
    assert agent.run_once()
    assert not agent.run_once()
    stage = _stage(server, job)
    assert stage["attempts"] == 0 and "refused mesh/tsdf" in stage["reason"]


def test_the_timer_notices_a_tool_that_vanishes(server, tmp_path, monkeypatch):
    found = [HAS]
    agent = _agent(server, tmp_path, found)
    now = [1000.0]
    monkeypatch.setattr(runner.time, "monotonic", lambda: now[0])
    agent._probed_at = now[0]
    found.append(HASNT)
    agent._probe_if_due()
    assert "mesh/tsdf" in _offered(server)
    now[0] += runner.PROBE_EVERY_S + 1
    agent._probe_if_due()
    assert "mesh/tsdf" not in _offered(server)


def test_openmvs_says_its_tool_is_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(mesh_openmvs.shutil, "which", lambda exe: None)
    monkeypatch.setattr(mesh_openmvs, "tool_path", lambda name: None)
    with pytest.raises(external.ToolMissingError, match="not installed on this node"):
        mesh_openmvs._runner(tmp_path)


def test_the_missing_tool_crosses_from_the_stages_process(tmp_path):
    result = tmp_path / "result.json"
    result.write_text(
        '{"error": "ToolMissingError: it is not installed on this node",'
        ' "kind": "ToolMissingError"}'
    )
    with pytest.raises(external.ToolMissingError):
        child._outcome(1, result)
