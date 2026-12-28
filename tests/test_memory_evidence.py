"""A kill is "out of memory" only with evidence, and every OpenMVS step says what it needed
(ADR-0020). No Docker and no OpenMVS here: `external._docker` and `external.run` are faked."""

import json
import sys
import textwrap

import pytest

from recon.server import faults
from recon.stages import STAGES, child, external, memory, mesh_openmvs
from test_dense_memory import _run

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="POSIX signals")

KILLED_137 = [sys.executable, "-c", "raise SystemExit(137)"]
SIGKILLED = [sys.executable, "-c", "import os, signal; os.kill(os.getpid(), signal.SIGKILL)"]


class Docker:
    """Stands in for the `docker` client: what it was asked, and what `inspect` says."""

    def __init__(self, verdict: str | None) -> None:
        self.verdict, self.asked = verdict, []

    def __call__(self, args):
        self.asked.append(args)
        if args[0] == "inspect" and "OOMKilled" in args[2]:
            if self.verdict is None:
                raise OSError("no such container")
            return self.verdict + "\n"
        return ""

    def removed(self):
        return [a[-1] for a in self.asked if a[:2] == ["rm", "-f"]]


def _container(monkeypatch, tmp_path, verdict, cmd=KILLED_137):
    docker = Docker(verdict)
    monkeypatch.setattr(external, "_docker", docker)
    try:
        return external.run(cmd, tmp_path, "recce-openmvs-1"), docker
    except Exception as exc:
        exc.docker = docker
        raise


def test_a_kill_docker_confirms_is_out_of_memory(tmp_path, monkeypatch):
    with pytest.raises(memory.StageMemoryError, match="ran out of memory") as said:
        _container(monkeypatch, tmp_path, "true 137")
    assert said.value.oom_confirmed is True and said.value.refused_before_start is False
    assert said.value.docker.removed() == ["recce-openmvs-1"]


@pytest.mark.parametrize("verdict", ["false 137", None], ids=["not OOM", "the container is gone"])
def test_a_137_docker_does_not_confirm_is_a_kill_from_outside(tmp_path, monkeypatch, verdict):
    with pytest.raises(external.StageKilledError, match="killed from outside") as said:
        _container(monkeypatch, tmp_path, verdict)
    assert not isinstance(said.value, memory.StageMemoryError)
    assert said.value.docker.removed() == ["recce-openmvs-1"]


def test_a_container_that_ended_well_is_removed(tmp_path, monkeypatch):
    done, docker = _container(monkeypatch, tmp_path, "false 0", [sys.executable, "-c", ""])
    assert done.returncode == 0 and docker.removed() == ["recce-openmvs-1"]


def test_a_container_that_failed_by_itself_is_removed(tmp_path, monkeypatch):
    fails = [sys.executable, "-c", "raise SystemExit(1)"]
    done, docker = _container(monkeypatch, tmp_path, "false 1", fails)
    assert done.returncode == 1 and docker.removed() == ["recce-openmvs-1"]


def test_openmvs_is_not_run_with_rm(tmp_path, monkeypatch):
    monkeypatch.setattr(mesh_openmvs.shutil, "which", lambda exe: None)
    monkeypatch.setattr(mesh_openmvs, "tool_path", lambda name: "recce/openmvs:develop")
    monkeypatch.setattr(mesh_openmvs, "total_memory_gb", lambda: 32.0)
    prefix, _ = mesh_openmvs._runner(tmp_path)
    assert "--rm" not in prefix


@pytest.mark.parametrize("cmd", [KILLED_137, SIGKILLED], ids=["137", "SIGKILL"])
def test_a_program_is_out_of_memory_where_the_cgroup_counted_a_kill(tmp_path, monkeypatch, cmd):
    counted = iter([3, 4])
    monkeypatch.setattr(external, "oom_kills", lambda: next(counted))
    with pytest.raises(memory.StageMemoryError, match="ran out of memory") as said:
        external.run(cmd, tmp_path)
    assert said.value.oom_confirmed is True


@pytest.mark.parametrize("counts", [[3, 3], [None, None]], ids=["no kill counted", "no counter"])
def test_a_program_killed_with_no_evidence_is_not_called_out_of_memory(
    tmp_path, monkeypatch, counts
):
    counted = iter(counts)
    monkeypatch.setattr(external, "oom_kills", lambda: next(counted))
    with pytest.raises(external.StageKilledError, match="the cause is not known"):
        external.run(SIGKILLED, tmp_path)


def test_the_kill_counter_is_read_from_the_units_cgroup(tmp_path, monkeypatch):
    (tmp_path / "self").write_text("0::/user.slice/recce-agent.service\n")
    monkeypatch.setattr(external, "_CGROUP_OF_SELF", tmp_path / "self")
    monkeypatch.setattr(external, "_CGROUPS", tmp_path)
    assert external.oom_kills() is None
    events = tmp_path / "user.slice" / "recce-agent.service" / "memory.events"
    events.parent.mkdir(parents=True)
    events.write_text("low 0\nhigh 7\nmax 1\noom 1\noom_kill 2\n")
    assert external.oom_kills() == 2


def test_a_kill_from_outside_does_not_count_against_the_node():
    ending = "failed: StageKilledError: OpenMVS TextureMesh: the container was killed"
    assert faults.blames_the_stage(ending) is None


# every step's record

STEPS = ["InterfaceCOLMAP", "DensifyPointCloud", "ReconstructMesh", "TextureMesh"]


def test_a_pass_records_what_every_step_needed(tmp_path, monkeypatch):
    peaks = {"DensifyPointCloud": 10_900_000_000, "TextureMesh": 21_800_000_000}
    made, _ = _run(
        tmp_path, monkeypatch, 56, photos=226, points=20_217_631, faces=7_768_394, peaks=peaks
    )  # fmt: skip
    said = json.loads(made["mesh_dense_stats"].read_text())
    steps = {s["step"]: s for s in said["steps"]}
    assert list(steps) == STEPS
    assert all(s["ended"] == "ok" and s["limit_bytes"] == 56e9 for s in steps.values())
    assert all(s["seconds"] >= 0 for s in steps.values())
    assert steps["DensifyPointCloud"]["drivers"]["depth_pixels"] == pytest.approx(
        226 * 1210 * 1210 * 1820 / 2421, rel=0.01
    )
    assert steps["ReconstructMesh"]["drivers"]["dense_points"] == 20_217_631
    assert steps["TextureMesh"]["drivers"] == {
        "faces": 7_768_394,
        "picture_pixels": 226 * 2421 * 1820,
    }
    assert steps["TextureMesh"]["peak_bytes"] == 21_800_000_000
    assert steps["ReconstructMesh"]["peak_bytes"] is None
    assert said["plan"] == {"usable_share": memory.USABLE, "after_out_of_memory": False}
    assert "warning" not in said


def test_a_killed_step_leaves_its_record_and_those_before_it(tmp_path, monkeypatch):
    with pytest.raises(memory.StageMemoryError) as said:
        _run(tmp_path, monkeypatch, 22, photos=3, killed="ReconstructMesh")
    assert said.value.step == "ReconstructMesh" and said.value.limit_bytes == 22e9
    steps = external.read_steps(tmp_path / "work")
    assert [(s["step"], s["ended"]) for s in steps] == [
        ("InterfaceCOLMAP", "ok"),
        ("DensifyPointCloud", "ok"),
        ("ReconstructMesh", "oom"),
    ]


def test_a_refusal_states_whether_anything_had_run(tmp_path, monkeypatch):
    (tmp_path / "a").mkdir(), (tmp_path / "b").mkdir()
    with pytest.raises(memory.StageMemoryError) as before:
        _run(tmp_path / "a", monkeypatch, 10, photos=226)
    assert before.value.step == "TextureMesh" and before.value.refused_before_start
    assert before.value.need_gb > 10 and before.value.oom_confirmed is False
    with pytest.raises(memory.StageMemoryError) as during:
        _run(tmp_path / "b", monkeypatch, 10, photos=20, points=90_000_000)
    assert during.value.step == "ReconstructMesh" and not during.value.refused_before_start


def test_a_tighter_plan_reduces_more_and_says_why(tmp_path, monkeypatch):
    (tmp_path / "a").mkdir(), (tmp_path / "b").mkdir()
    asked = {"photos": 226, "points": 20_217_631, "faces": 7_768_394}
    made, _ = _run(tmp_path / "a", monkeypatch, 23.6, **asked)
    tight, _ = _run(
        tmp_path / "b", monkeypatch, 23.6, **asked, params={"tighter_plan": True}
    )  # fmt: skip
    first = json.loads(made["mesh_dense_stats"].read_text())
    second = json.loads(tight["mesh_dense_stats"].read_text())
    assert second["faces"] < first["faces"]
    pictures = 226 * 2421 * 1820
    assert memory.texture_gb(pictures, second["faces"]) <= memory.USABLE_TIGHT * 23.6 + 0.01
    assert second["plan"] == {"usable_share": memory.USABLE_TIGHT, "after_out_of_memory": True}
    assert second["warning"].endswith(
        "to fit this node's memory, after the first attempt ran out of memory."
    )
    assert all(s["limit_bytes"] == 23.6e9 for s in second["steps"])


def test_a_tighter_plan_says_why_even_where_nothing_was_reduced(tmp_path, monkeypatch):
    made, _ = _run(tmp_path, monkeypatch, 56, photos=3, params={"tighter_plan": True})
    said = json.loads(made["mesh_dense_stats"].read_text())
    assert said["warning"] == memory.dense_reduced(None, None, False, again=True)
    assert "after the first attempt ran out of memory" in said["warning"]


def test_the_stage_takes_the_tighter_plan_from_the_server_only():
    param = STAGES["mesh/openmvs"].params["tighter_plan"]
    assert param.by_server and STAGES["mesh/openmvs"].plans_tighter
    assert [s for s, stage in STAGES.items() if stage.plans_tighter] == ["mesh/openmvs"]


def test_the_datasheet_says_the_mesh_followed_a_kill(tmp_path):
    from recon.stages import datasheet

    (tmp_path / "stats").write_text(
        json.dumps({"plan": {"usable_share": 0.7, "after_out_of_memory": True}})
    )
    limits: list[str] = []
    inputs = {"mesh_dense_glb": tmp_path / "glb", "mesh_dense_stats": tmp_path / "stats"}
    datasheet._say_dense_reduced(inputs, limits, {})
    assert limits == [memory.dense_reduced(None, None, False, again=True)]


STAGE_MODULE = """
    from recon.stages import external, memory

    def stand_in(inputs, params, workdir):
        external.write_steps(workdir, [{"step": "TextureMesh", "ended": "running"}])
        if params["how"] == "killed":
            raise external.StageKilledError("the container was killed from outside")
        raise memory.StageMemoryError(
            "it ran out", step="TextureMesh", limit_bytes=23.6e9, oom_confirmed=True
        )
"""


@pytest.mark.parametrize("how", ["oom", "killed"])
def test_the_failure_crosses_from_the_stages_process_with_its_fields(tmp_path, monkeypatch, how):
    (tmp_path / "fake_facts.py").write_text(textwrap.dedent(STAGE_MODULE))
    monkeypatch.setenv("PYTHONPATH", str(tmp_path))
    kind = memory.StageMemoryError if how == "oom" else external.StageKilledError
    with pytest.raises(kind) as said:
        child.run(
            "mesh/openmvs", {}, {"how": how}, tmp_path,
            memory_gb=None, time_s=60, entry="fake_facts:stand_in",
        )  # fmt: skip
    if how == "oom":
        assert said.value.facts() == {
            "step": "TextureMesh",
            "limit_bytes": 23_600_000_000,
            "oom_confirmed": True,
            "refused_before_start": False,
            "need_gb": None,
        }
