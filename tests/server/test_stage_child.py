"""A stage in its own process ends without taking the agent with it (RFC-0022 §8). The stages
here are functions in a module written for the test, named by `entry`."""

import json
import os
import signal
import subprocess
import sys
import textwrap
import threading
import time
from functools import partial

import pytest
from test_agent_integrity import FakeServer

from recon.agent import Agent, runner
from recon.agent.capabilities import Machine
from recon.stages import STAGES, child, external

STAGE_MODULE = """
    import os, signal, subprocess, sys, time
    from pathlib import Path

    from recon.stages import external

    SLEEP = [sys.executable, "-c", "import time; time.sleep(60)"]

    def ok(inputs, params, workdir):
        out = workdir / "mesh_ply"
        out.write_bytes(inputs["preview"].read_bytes() * params["times"])
        return {"mesh_ply": out}

    def raises(inputs, params, workdir):
        raise ValueError("no surface: here")

    def raises_with_something_to_keep(inputs, params, workdir):
        (workdir / "diagnosis").mkdir()
        (workdir / "diagnosis" / "diagnosis.json").write_text("{}")
        raise ValueError("no model: here")

    def hungry(inputs, params, workdir):
        held = []
        while True:  # it ends only by being stopped
            if len(held) < 60:
                held.append(bytearray(20_000_000))
            # Written again and again: macOS compresses pages left alone, and they stop counting
            # as resident.
            for block in held:
                block[::4096] = os.urandom(len(range(0, len(block), 4096)))
            time.sleep(0.05)

    def with_grandchild(inputs, params, workdir):
        proc = subprocess.Popen(SLEEP)
        Path(params["pid_file"]).write_text(str(proc.pid))
        time.sleep(60)

    def leaves_grandchild(inputs, params, workdir):
        Path(params["pid_file"]).write_text(str(subprocess.Popen(SLEEP).pid))
        return {}

    def external_program(inputs, params, workdir):
        try:
            external.run(SLEEP, workdir)
        except external.StoppedError:
            Path(params["cleaned"]).write_text("x")
            raise

    def killed(inputs, params, workdir):
        os.kill(os.getpid(), getattr(signal, params["signal"]))

    def dies_with_a_container(inputs, params, workdir):
        import threading

        threading.Timer(1.0, os.kill, (os.getpid(), signal.SIGKILL)).start()
        with open(os.environ[external.NOTED_IN], "a") as f:
            f.write("recce-x; rm -rf ~" + chr(10) + "../etc" + chr(10))
        external.run(SLEEP, workdir, "recce-openmvs-0123456789ab")

    def bad_result(inputs, params, workdir):
        (workdir / "recce-child-result.json.part").mkdir()

    def says(inputs, params, workdir):
        (workdir / "recce-child-result.json").write_text(params["result"])
        os._exit(params.get("code", 0))

    def environment(inputs, params, workdir):
        out = workdir / "env"
        out.write_text("\\n".join(f"{k}={v}" for k, v in os.environ.items()))
        return {"env": out}
"""


@pytest.fixture
def folder(tmp_path, monkeypatch):
    modules = tmp_path / "modules"
    modules.mkdir()
    (modules / "fake_stages.py").write_text(textwrap.dedent(STAGE_MODULE))
    monkeypatch.setenv("PYTHONPATH", str(modules))
    work = tmp_path / "work"
    work.mkdir()
    return work


def _run(folder, name, params=None, inputs=None, **kw):
    kw = {"memory_gb": None, "time_s": 60, **kw}
    return child.run(
        "mesh/tsdf", inputs or {}, params or {}, folder, entry=f"fake_stages:{name}", **kw
    )


def _gone(pid_file) -> bool:
    deadline = time.monotonic() + 5
    pid = int(pid_file.read_text())
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        time.sleep(0.05)
    return False


def _appears(path):
    deadline = time.monotonic() + 30
    while not (path.exists() and path.read_text()) and time.monotonic() < deadline:
        time.sleep(0.02)


def test_a_stage_returns_its_outputs(folder, tmp_path):
    preview = tmp_path / "preview"
    preview.write_bytes(b"ab")
    found = _run(folder, "ok", {"times": 3}, {"preview": preview})
    assert found == {"mesh_ply": folder / "mesh_ply"}
    assert found["mesh_ply"].read_bytes() == b"ababab"


def test_what_a_stage_raised_survives_with_its_type(folder):
    with pytest.raises(child.StageError) as caught:
        _run(folder, "raises")
    assert str(caught.value) == "ValueError: no surface: here"


def test_a_registered_stage_runs_by_its_name_alone(folder):
    with pytest.raises(child.StageError, match=r"^\w+: "):
        child.run("mesh/tsdf", {}, {}, folder, memory_gb=None, time_s=120)


def test_a_stage_over_its_memory_is_stopped(folder):
    # What stops it is under test, not how soon: the watcher reads with `ps`, and at a load of
    # 900 a test of this repository took ten times its usual time (2026-12-25), past a 60 s limit.
    with pytest.raises(child.StageMemoryError, match=r"may use 0\.20 GB here"):
        _run(folder, "hungry", memory_gb=0.2, time_s=600)


@pytest.mark.skipif(sys.platform == "win32", reason="no process groups")
def test_a_stage_past_its_time_is_stopped_with_what_it_started(folder, tmp_path):
    pid_file = tmp_path / "pid"
    started = time.monotonic()
    with pytest.raises(child.StageTimeoutError, match="limit of 3 s"):
        _run(folder, "with_grandchild", {"pid_file": str(pid_file)}, time_s=3)
    assert time.monotonic() - started < 40 and _gone(pid_file)


@pytest.mark.skipif(sys.platform == "win32", reason="no process groups")
def test_what_a_finished_stage_left_running_is_stopped(folder, tmp_path):
    pid_file = tmp_path / "pid"
    assert _run(folder, "leaves_grandchild", {"pid_file": str(pid_file)}) == {}
    assert _gone(pid_file)


@pytest.mark.parametrize("name", ["with_grandchild", "external_program"])
def test_a_lost_lease_stops_the_stage(folder, tmp_path, name):
    pid_file, cleaned, stop = tmp_path / "pid", tmp_path / "cleaned", threading.Event()

    def lose():
        if name == "with_grandchild":
            _appears(pid_file)
        else:
            time.sleep(3)
        stop.set()

    threading.Thread(target=lose).start()
    params = {"pid_file": str(pid_file), "cleaned": str(cleaned)}
    started = time.monotonic()
    with pytest.raises(external.StoppedError):
        _run(folder, name, params, stop=stop)
    assert time.monotonic() - started < 50
    if name == "external_program":  # asked first: it could take down its container
        assert cleaned.exists()


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX signals")
def test_a_stage_the_system_killed_is_short_of_memory(folder, monkeypatch):
    monkeypatch.setattr(external, "counted_a_kill", lambda before: True)
    with pytest.raises(child.StageMemoryError, match=r"SIGKILL.*ran out of memory"):
        _run(folder, "killed", {"signal": "SIGKILL"})


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX signals")
def test_a_stage_killed_with_no_evidence_is_not_called_out_of_memory(folder, monkeypatch):
    monkeypatch.setattr(external, "counted_a_kill", lambda before: False)
    with pytest.raises(external.StageKilledError, match="the cause is not known"):
        _run(folder, "killed", {"signal": "SIGKILL"})


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX signals")
def test_a_stage_that_crashed_is_a_failure_of_the_stage(folder):
    with pytest.raises(child.StageError, match="crashed with SIGSEGV"):
        _run(folder, "killed", {"signal": "SIGSEGV"})


@pytest.mark.parametrize(
    "result", ["", "not json", "[1]", "{}", '{"outputs": [1]}', '{"outputs": {"a": 1}}', "[" * 9999]
)
def test_a_malformed_result_is_a_failure(folder, result):
    with pytest.raises(child.StageError, match="no usable result"):
        _run(folder, "says", {"result": result})


def test_outputs_from_a_process_that_failed_are_not_taken(folder):
    with pytest.raises(child.StageError, match="code 3"):
        _run(folder, "says", {"result": '{"outputs": {}}', "code": 3})


@pytest.mark.skipif(sys.platform == "win32", reason="no pipes by path")
def test_a_result_that_is_a_link_a_pipe_or_missing_is_a_failure(tmp_path):
    with pytest.raises(child.StageError, match="no usable result: there is none"):
        child._outcome(0, tmp_path / "absent")
    os.mkfifo(tmp_path / "pipe")
    with pytest.raises(child.StageError, match="there is none"):
        child._outcome(0, tmp_path / "pipe")
    (tmp_path / "real").write_text('{"outputs": {}}')
    (tmp_path / "link").symlink_to(tmp_path / "real")
    with pytest.raises(child.StageError, match="there is none"):
        child._outcome(0, tmp_path / "link")


def test_the_stage_is_not_given_the_token(folder, monkeypatch):
    monkeypatch.setenv("RECCE_STUDIO_TOKEN", "s3cret-studio")
    monkeypatch.setenv("RECCE_SERVER_TOKEN", "s3cret-server")
    monkeypatch.setenv("RECCE_AGENT_CONFIG", "/somewhere/agent.toml")
    monkeypatch.setenv("RECCE_MAX_MEMORY_GB", "3")
    said = _run(folder, "environment", allowed_gb=2.5)["env"].read_text()
    assert "s3cret" not in said and "agent.toml" not in said
    assert "RECCE_MAX_MEMORY_GB=2.500" in said
    spec = json.loads((folder / "recce-child-spec.json").read_text())
    assert set(spec) == {"stage", "inputs", "params", "workdir", "entry"}


@pytest.mark.skipif(sys.platform == "win32", reason="no process groups")
def test_a_stage_whose_agent_is_gone_ends(folder, tmp_path):
    pid_file = tmp_path / "pid"
    spec = folder / "spec.json"
    spec.write_text(
        json.dumps(
            {
                "stage": "mesh/tsdf",
                "inputs": {},
                "params": {"pid_file": str(pid_file)},
                "workdir": str(folder),
                "entry": "fake_stages:with_grandchild",
            }
        )
    )
    proc = subprocess.Popen(  # noqa: S603
        [sys.executable, "-m", "recon.stages.child", str(spec)],
        stdin=subprocess.PIPE,
        start_new_session=True,
    )
    try:
        _appears(pid_file)
        proc.stdin.close()  # what the agent's death does to the pipe
        assert proc.wait(timeout=40) == -signal.SIGKILL and _gone(pid_file)
    finally:
        if proc.poll() is None:
            os.killpg(proc.pid, signal.SIGKILL)


# the agent


def _agent(tmp_path, monkeypatch, name, **forced):
    """An agent whose mesh/tsdf task runs `fake_stages:<name>` in a child."""
    real = child.run

    def run(*args, **kw):
        return real(*args, **{**kw, "entry": f"fake_stages:{name}", **forced})

    monkeypatch.setattr(child, "run", run)
    server = FakeServer({})
    client = runner.httpx.Client(
        transport=runner.httpx.MockTransport(server), base_url="http://server"
    )
    agent = Agent(client, cache_dir=tmp_path / "agent")
    agent.agent_id = "agt-1"
    return server, agent


@pytest.mark.parametrize(
    ("name", "forced", "error", "elsewhere"),
    [
        ("hungry", {"memory_gb": 0.2}, "StageMemoryError: the stage used", True),
        ("raises", {}, "ValueError: no surface: here", False),
        ("hungry", {"time_s": 1}, "StageTimeoutError: the stage ran past", False),
    ],
)
def test_the_agent_outlives_the_stage_and_reports_it(
    folder, tmp_path, monkeypatch, name, forced, error, elsewhere
):
    server, agent = _agent(tmp_path, monkeypatch, name, **forced)
    assert agent.run_once()
    ((verb, body),) = server.said
    assert verb == "fail" and body["error"].startswith(error), body
    assert body["retryable"] is elsewhere and body["not_this_node"] is elsewhere


def test_what_a_failed_stage_left_is_kept_and_named_in_its_failure(folder, tmp_path, monkeypatch):
    server, agent = _agent(tmp_path, monkeypatch, "raises_with_something_to_keep")

    assert agent.run_once()

    ((_, body),) = server.said
    assert body["error"].startswith("ValueError: no model: here Kept 72 h on the node")
    assert (tmp_path / "agent" / "diagnosis" / "tsk-1" / "diagnosis.json").is_file()
    assert body["retryable"] is False


def test_the_limit_is_what_the_node_has_less_what_the_agent_holds(tmp_path, monkeypatch):
    seen = {}
    monkeypatch.setattr(child, "run", lambda *a, **kw: seen.update(kw) or {})
    monkeypatch.setattr(child, "own_resident_bytes", lambda: 0.5e9)
    stage = STAGES["mesh/tsdf"]
    machine = Machine("linux", "arm64", 2, 4.0, ("cpu",), ("open3d",))
    # A stage fills 0.85 of what it is allowed: on Linux no more than it is stopped at.
    on_linux = 4.0 * 0.85 - 0.5
    for platform_, limit, allowed in (("linux", on_linux, on_linux / 0.85), ("darwin", 3.5, 3.5)):
        monkeypatch.setattr(runner.sys, "platform", platform_)
        agent = Agent(None, cache_dir=tmp_path / "a", machine=machine)  # type: ignore[arg-type]
        agent._run_stage(stage, {}, {}, tmp_path, threading.Event())
        assert seen["memory_gb"] == pytest.approx(limit)
        assert seen["allowed_gb"] == pytest.approx(allowed)
        assert seen["time_s"] == stage.time_limit_s
    unknown = Agent(None, cache_dir=tmp_path / "a")  # type: ignore[arg-type]
    unknown._run_stage(stage, {}, {}, tmp_path, threading.Event())
    assert seen["memory_gb"] is None


def test_an_agent_can_run_a_stage_in_its_own_process(tmp_path, monkeypatch):
    monkeypatch.setattr(child, "run", partial(pytest.fail, "a child was started"))
    agent = Agent(None, cache_dir=tmp_path / "a", in_process=True)  # type: ignore[arg-type]
    stage = type(STAGES["mesh/tsdf"])("x", "1", ("cpu",), lambda i, p, w: {"pid": os.getpid()})
    assert agent._run_stage(stage, {}, {}, tmp_path, threading.Event()) == {"pid": os.getpid()}


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX signals")
def test_a_killed_stage_has_its_containers_removed_by_the_agent(folder, monkeypatch):
    removed = []
    monkeypatch.setattr(external, "_remove_container", removed.append)
    with pytest.raises(external.StageKilledError):
        _run(folder, "dies_with_a_container")
    assert removed == ["recce-openmvs-0123456789ab"]


def test_a_stage_that_ended_well_has_nothing_removed(folder, tmp_path, monkeypatch):
    removed = []
    monkeypatch.setattr(external, "_remove_container", removed.append)
    (tmp_path / "in").write_bytes(b"ab")
    _run(folder, "ok", {"times": 1}, {"preview": tmp_path / "in"})
    assert removed == []
