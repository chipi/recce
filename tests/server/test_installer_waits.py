"""An update of a node does not cut off the task it is running."""

import json
import os
import signal
import sys
import time

import pytest
import scene
from test_closing import _install

from recon.agent import Agent, runner, settings
from recon.agent import __main__ as agent_cli


def _busy_node(tmp_path):
    """A node with an install and a task running, and a `sleep` that ends the task on its second
    call, noting what had been done to the machine by then."""
    home = tmp_path / "home"
    old = home / ".local" / "share" / "recce-agent"
    old.mkdir(parents=True)
    (old / "old-build").write_text("here")
    (home / "busy").write_text("")
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    (bin_ / "sleep").write_text(
        "#!/bin/sh\n"
        '[ "$1" = 10 ] || exit 0\n'  # only the waits between two looks count
        '{ ls "$HOME/.local/share/recce-agent"; grep "agent pair" "$HOME/ran"; } >> "$HOME/slept"\n'
        'echo >> "$HOME/naps"\n'
        '[ "$(wc -l < "$HOME/naps")" -lt 2 ] || rm "$HOME/busy"\n'
    )
    (bin_ / "sleep").chmod(0o755)
    return home, old


def test_the_installer_waits_for_a_running_task(tmp_path):
    home, _ = _busy_node(tmp_path)

    ran, _ = _install(tmp_path)

    assert ran.returncode == 0, ran.stderr + ran.stdout
    assert "a task is running" in ran.stdout
    # While it waited the old install stood and the old pairing was not replaced.
    assert (home / "slept").read_text().split() == ["old-build", "old-build"]
    assert "agent pair" in (home / "ran").read_text()


def test_the_installer_waits_for_a_result_not_yet_sent(tmp_path):
    """No task runs, but a finished one's result waits for the server."""
    home, _ = _busy_node(tmp_path)
    cache, config = tmp_path / "cache", tmp_path / "agent.toml"
    config.write_text(f'cache = "{cache}"\n')
    result = cache / "results" / "tsk-9" / "result.json"
    result.parent.mkdir(parents=True)
    result.write_text(json.dumps({"task_id": "tsk-9", "made_at": time.time()}))
    (tmp_path / "bin" / "sleep").write_text(
        "#!/bin/sh\n"
        '[ "$1" = 10 ] || exit 0\n'
        'echo >> "$HOME/naps"\n'
        f'[ "$(wc -l < "$HOME/naps")" -lt 2 ] || rm "{result}"\n'
    )

    ran, _ = _install(
        tmp_path,
        busy=f'exec "{sys.executable}" -m recon.cli agent busy',
        extra_env={"RECCE_AGENT_CONFIG": str(config), "RECCE_INSTALL_WAIT_S": "60"},
    )

    assert ran.returncode == 0, ran.stderr + ran.stdout
    assert "sending the result of task tsk-9" in ran.stdout
    assert len((home / "naps").read_text().splitlines()) == 2
    assert "agent pair" in (home / "ran").read_text()


def test_now_skips_the_wait(tmp_path):
    home, _ = _busy_node(tmp_path)

    ran, _ = _install(tmp_path, args=("--name", "my node", "--now"))

    assert ran.returncode == 0, ran.stderr + ran.stdout
    assert not (home / "naps").exists()
    said = (home / "ran").read_text()
    assert "agent pair https://server:8711 123456 --name my node\n" in said


def test_the_wait_is_bounded_and_then_nothing_is_changed(tmp_path):
    home, old = _busy_node(tmp_path)

    ran, _ = _install(tmp_path, extra_env={"RECCE_INSTALL_WAIT_S": "10"})

    assert ran.returncode != 0 and "--now" in ran.stderr, ran.stderr + ran.stdout
    assert (old / "old-build").read_text() == "here"
    assert "agent pair" not in (home / "ran").read_text()


@pytest.mark.parametrize(("pid", "status"), [(os.getpid(), 3), (2**22 + 12345, 0), (None, 0)])
def test_busy_says_whether_a_task_folder_has_a_living_agent(
    tmp_path, monkeypatch, capsys, pid, status
):
    cache = tmp_path / "cache"
    monkeypatch.setenv("RECCE_AGENT_CONFIG", str(tmp_path / "agent.toml"))
    (tmp_path / "agent.toml").write_text(f'cache = "{cache}"\n')
    if pid is not None:
        folder = cache / f"{runner.TASK_PREFIX}{pid}-abc"
        folder.mkdir(parents=True)
        (folder / runner.TASK_ID_FILE).write_text("tsk-1")

    said = 0
    try:
        agent_cli.main(["busy"])
    except SystemExit as exc:
        said = exc.code

    assert said == status
    assert ("tsk-1" in capsys.readouterr().out) == (status == 3)


MARKER = (".config", "recce", "agent.drain")


def _node_with_queued_work(tmp_path, then=""):
    """A node that takes the next task as soon as one ends: it is idle only after it was told to
    take no more. `then` runs in the installer's second nap."""
    home, old = _busy_node(tmp_path)
    (tmp_path / "bin" / "sleep").write_text(
        "#!/bin/sh\n"
        'echo >> "$HOME/naps"\n'
        'if [ -f "$HOME/.config/recce/agent.drain" ]; then\n'
        '  echo drained >> "$HOME/slept"\n'
        '  [ "$(wc -l < "$HOME/naps")" -lt 2 ] || { ' + (then or 'rm -f "$HOME/busy"') + "; }\n"
        "fi\n"
    )
    return home, old


def test_the_installer_has_a_busy_node_take_no_more_work(tmp_path):
    home, _ = _node_with_queued_work(tmp_path)

    ran, _ = _install(tmp_path, extra_env={"RECCE_INSTALL_WAIT_S": "60"})

    assert ran.returncode == 0, ran.stderr + ran.stdout
    assert "drained" in (home / "slept").read_text()
    assert not home.joinpath(*MARKER).exists()


@pytest.mark.parametrize("ending", ["timeout", "pairing fails"])
def test_a_failed_install_leaves_no_drain_marker(tmp_path, ending):
    home, _ = _node_with_queued_work(tmp_path, then=":" if ending == "timeout" else "")

    ran, _ = _install(
        tmp_path, pairs=ending != "pairing fails", extra_env={"RECCE_INSTALL_WAIT_S": "20"}
    )

    assert ran.returncode != 0
    assert "drained" in (home / "slept").read_text()
    assert not home.joinpath(*MARKER).exists()


@pytest.mark.parametrize("sent", ["INT", "TERM", "HUP"])
def test_an_interrupted_install_leaves_no_drain_marker(tmp_path, sent):
    home, old = _node_with_queued_work(tmp_path, then=f"kill -{sent} $PPID")
    # A shell started with the signal ignored cannot trap it.
    number = getattr(signal, f"SIG{sent}")
    before = signal.signal(number, signal.default_int_handler)
    try:
        ran, _ = _install(tmp_path, extra_env={"RECCE_INSTALL_WAIT_S": "60"})
    finally:
        signal.signal(number, before)

    assert ran.returncode != 0
    assert "drained" in (home / "slept").read_text()
    assert not home.joinpath(*MARKER).exists()
    assert (old / "old-build").read_text() == "here"


def test_now_leaves_no_marker_an_earlier_run_left(tmp_path):
    home, _ = _busy_node(tmp_path)
    marker = home.joinpath(*MARKER)
    marker.parent.mkdir(parents=True)
    marker.write_text("")

    ran, _ = _install(tmp_path, args=("--now",))

    assert ran.returncode == 0 and not marker.exists(), ran.stderr


def test_an_agent_told_to_drain_leases_nothing(server, tmp_path):
    body = scene.upload_scene(server)
    assert server.post("/server/v1/jobs", json=body).status_code == 200
    marker = tmp_path / "agent.drain"
    agent = Agent(server, cache_dir=tmp_path / "agent", drain=marker)
    marker.write_text("")

    assert not agent.run_once()
    assert server.get("/server/v1/nodes").json()["queue"]

    then = time.time() - runner.DRAIN_STALE_S - 60
    os.utime(marker, (then, then))  # the installer that wrote it is long gone
    assert agent.run_once()
    assert not marker.exists()


def test_the_service_watches_the_marker_the_installer_writes(tmp_path, monkeypatch):
    monkeypatch.delenv("RECCE_AGENT_CONFIG", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))

    assert settings.drain_path() == tmp_path.joinpath(*MARKER)
