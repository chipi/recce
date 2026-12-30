"""Running out of memory moves a task to a roomier node, whoever the system killed; a container has
a limit and does not outlive its agent."""

import sys
import textwrap

import pytest
from PIL import Image

from recon.agent import Agent, runner
from recon.preview import compute
from recon.stages import child, external, memory, mesh_openmvs, sfm_colmap

# As mesh/openmvs and splat/brush are: an external program, and a RuntimeError when it fails.
STAGE_MODULE = """
    import sys

    from recon.stages import external

    def stand_in(inputs, params, workdir):
        if counts := params.get("oom_kills"):  # what the cgroup's counter says, in order
            said = iter(counts)
            external.oom_kills = lambda: next(said)
        done = external.run([sys.executable, "-c", params["program"]], workdir)
        if done.returncode != 0:
            raise RuntimeError(f"the program failed ({done.returncode})")
        return {}
"""


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX signals")
@pytest.mark.parametrize(
    "program",
    ["raise SystemExit(137)", "import os, signal; os.kill(os.getpid(), signal.SIGKILL)"],
    ids=["a container's exit 137", "the kernel's SIGKILL"],
)
def test_a_program_the_system_killed_is_short_of_memory(tmp_path, monkeypatch, program):
    (tmp_path / "fake_oom.py").write_text(textwrap.dedent(STAGE_MODULE))
    monkeypatch.setenv("PYTHONPATH", str(tmp_path))
    with pytest.raises(child.StageMemoryError, match="ran out of memory"):
        child.run(
            "splat/brush", {}, {"program": program, "oom_kills": [0, 1]}, tmp_path,
            memory_gb=None, time_s=60, entry="fake_oom:stand_in",
        )  # fmt: skip


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX signals")
def test_a_program_killed_with_no_evidence_is_the_nodes_fault(tmp_path, monkeypatch):
    (tmp_path / "fake_oom.py").write_text(textwrap.dedent(STAGE_MODULE))
    monkeypatch.setenv("PYTHONPATH", str(tmp_path))
    with pytest.raises(external.StageKilledError, match="the cause is not known"):
        child.run(
            "splat/brush", {}, {"program": "raise SystemExit(137)"}, tmp_path,
            memory_gb=None, time_s=60, entry="fake_oom:stand_in",
        )  # fmt: skip


def test_a_program_that_failed_by_itself_is_the_stages_failure(tmp_path, monkeypatch):
    (tmp_path / "fake_oom.py").write_text(textwrap.dedent(STAGE_MODULE))
    monkeypatch.setenv("PYTHONPATH", str(tmp_path))
    with pytest.raises(child.StageError, match=r"RuntimeError: the program failed \(1\)"):
        child.run(
            "splat/brush", {}, {"program": "raise SystemExit(1)"}, tmp_path,
            memory_gb=None, time_s=60, entry="fake_oom:stand_in",
        )  # fmt: skip


def test_a_restarted_agent_removes_the_containers_of_the_task_it_died_in(tmp_path, monkeypatch):
    removed = []
    monkeypatch.setattr(external, "_remove_container", removed.append)
    agent = Agent(client=None, cache_dir=tmp_path / "cache")
    folder = tmp_path / "work"
    folder.mkdir()
    (folder / runner.TASK_ID_FILE).write_text("tsk-1")
    (folder / "recce-child-containers").write_text("recce-openmvs-0123456789ab\n")
    assert agent._keep_for_report(folder)
    assert removed == ["recce-openmvs-0123456789ab"]


def _memory_flag(monkeypatch, tmp_path, env: dict) -> int:
    monkeypatch.setattr(mesh_openmvs.shutil, "which", lambda exe: None)
    monkeypatch.setattr(mesh_openmvs, "tool_path", lambda name: "recce/openmvs:develop")
    monkeypatch.setattr(mesh_openmvs, "total_memory_gb", lambda: 32.0)
    monkeypatch.setattr(mesh_openmvs, "_own_peak_bytes", lambda: 1e9)
    for name in ("RECCE_MAX_MEMORY_GB", "RECCE_STAGE_ALLOWED_GB"):
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    prefix, _ = mesh_openmvs._runner(tmp_path)
    return int(prefix[prefix.index("--memory") + 1].removesuffix("b"))


def test_openmvs_in_a_container_always_has_a_memory_limit(tmp_path, monkeypatch):
    # No cap: the machine's memory less a margin and less what the stage itself holds.
    assert 20e9 < _memory_flag(monkeypatch, tmp_path, {}) <= 29e9
    # What the agent allows the stage is the limit when it is known.
    assert _memory_flag(monkeypatch, tmp_path, {"RECCE_STAGE_ALLOWED_GB": "20"}) == 19e9


def test_the_stage_is_told_what_it_may_use_without_a_cap(tmp_path, monkeypatch):
    monkeypatch.delenv("RECCE_MAX_MEMORY_GB", raising=False)
    env = child._environment(21.5, tmp_path / "noted")
    assert env["RECCE_STAGE_ALLOWED_GB"] == "21.500"


def test_sfm_that_does_not_fit_here_goes_to_a_roomier_node(tmp_path, monkeypatch):
    Image.new("RGB", (3200, 3200)).save(tmp_path / "a.jpg")
    monkeypatch.setattr(compute, "_current", compute.Compute(threads=16, gpu=False))
    monkeypatch.setattr(sfm_colmap, "_allowed_gb", lambda: 4.0)
    with pytest.raises(child.StageMemoryError, match=r"working size of \d+ px or less"):
        sfm_colmap._fitting([tmp_path / "a.jpg"])


def test_sfms_estimate_takes_the_photographs_real_pixels():
    at_4_3 = memory.sfm_colmap(100, 3200, {})
    square = memory.sfm_colmap(100, 3200, {"image_pixels": 3200 * 3200})
    assert square == memory.sfm_gb(100, 3200 * 3200, 1) > at_4_3
    # A photograph reduced for extraction counts at its reduced size.
    assert memory.sfm_colmap(100, 6400, {"image_pixels": 6400 * 6400}) == square


def test_a_thorough_feature_search_asks_for_no_more_memory():
    plain = memory.sfm_colmap(100, 3200, {"sift": "standard"})
    assert memory.sfm_colmap(100, 3200, {"sift": "thorough"}) == plain


@pytest.mark.parametrize(("platform", "cache"), [("darwin", "0"), ("linux", None)])
def test_a_stage_on_a_mac_gives_freed_memory_back(tmp_path, monkeypatch, platform, cache):
    monkeypatch.delenv("MallocLargeCache", raising=False)
    monkeypatch.setattr(child.sys, "platform", platform)

    env = child._environment(21.5, tmp_path / "noted")

    assert env.get("MallocLargeCache") == cache


def test_more_features_a_photograph_ask_for_more_when_the_cameras_are_placed():
    usual = memory.sfm_colmap(2000, 1600, {"features": 8000})
    assert usual == memory.sfm_colmap(2000, 1600, {}) == memory.sfm_mapping_gb(2000)
    assert memory.sfm_colmap(2000, 1600, {"features": 16000}) == memory.sfm_mapping_gb(4000)
    assert memory.sfm_colmap(2000, 1600, {"features": 2000}) == usual
