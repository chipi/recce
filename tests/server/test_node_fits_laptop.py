"""A node fits the machine it is on: default limits, battery and power (ADR-0039)."""

import os
import plistlib
import subprocess
import sys
import textwrap

import pytest

from recon.agent import __main__ as cli
from recon.agent import capabilities, settings


@pytest.mark.parametrize(
    ("total", "cores", "battery", "want"),
    [
        (8.6, 8, True, (4.3, 4)),
        (68.7, 16, True, (34.4, 8)),
        (8.6, 1, True, (4.3, 1)),
        (8.6, 8, False, (6.6, None)),  # 2 GB left to the system
        (128.0, 32, False, (115.2, None)),  # a tenth left
        (8.6, 8, None, (6.6, None)),  # not known: as a machine without a battery
        (0.0, 8, True, (None, 4)),
        (3.0, 4, False, (1.5, None)),  # never less than half
    ],
)
def test_the_default_limits_of_a_machine(total, cores, battery, want):
    assert capabilities.default_limits(total, cores, battery) == want


def _machine(monkeypatch, total=17.2, cores=8, battery=True):
    monkeypatch.setattr(capabilities, "total_memory_gb", lambda: total)
    monkeypatch.setattr(capabilities.os, "cpu_count", lambda: cores)
    monkeypatch.setattr(capabilities, "has_battery", lambda: battery)
    monkeypatch.delenv("RECCE_THREADS", raising=False)


def test_defaults_apply_only_where_the_owner_set_nothing(monkeypatch):
    _machine(monkeypatch)
    assert capabilities.fitted(None, None) == (8.6, 4, ["memory", "threads"])
    assert capabilities.fitted(12.0, None) == (12.0, 4, ["threads"])
    assert capabilities.fitted(None, 7) == (8.6, 7, ["memory"])
    assert capabilities.fitted(12.0, 7) == (12.0, 7, [])
    monkeypatch.setenv("RECCE_THREADS", "3")  # the owner's, by the environment
    assert capabilities.fitted(None, None) == (8.6, None, ["memory"])


class _Built:
    def __init__(self, *a, **kw):
        _Built.kw = kw

    def loop(self):
        pass


def test_a_run_holds_itself_to_the_defaults_and_writes_none_of_them(monkeypatch, tmp_path, caplog):
    _machine(monkeypatch)
    config = tmp_path / "agent.toml"
    monkeypatch.setenv("RECCE_AGENT_CONFIG", str(config))
    for name in ("RECCE_MAX_MEMORY_GB", "OMP_NUM_THREADS"):
        monkeypatch.setenv(name, "")  # put back after the test
        monkeypatch.delenv(name)
    fake = "not-a-token"
    stored = settings.Settings(server="http://x:8711", token=fake, node_id="n1")
    settings.save(stored, config)
    monkeypatch.setattr(cli, "Agent", _Built)
    monkeypatch.setattr(cli, "_client", lambda *a: None)
    # The node's handling of a stop belongs to its own process, not to the one that runs the tests.
    monkeypatch.setattr(cli.supervised, "hold_stop", lambda: None)
    monkeypatch.setattr(cli, "stop_hands_back", lambda: None)

    with caplog.at_level("INFO", logger="recon.agent"):
        cli.run(settings.load(config))

    assert _Built.kw["machine"].memory_gb == 8.6
    assert _Built.kw["defaults"] == ["memory", "threads"]
    assert os.environ["RECCE_THREADS"] == "4" and os.environ["RECCE_MAX_MEMORY_GB"] == "8.6"
    assert _Built.kw["conditions"].on_battery_allowed is False
    assert "defaults for this machine" in caplog.text
    back = settings.load(config)
    assert back.max_memory_gb is None and back.threads is None


def test_on_battery_is_stored_and_read_back(tmp_path):
    path = settings.save(settings.Settings(on_battery=True), tmp_path / "agent.toml")
    assert settings.load(path).on_battery is True
    assert settings.load(tmp_path / "none.toml").on_battery is False


def _supply(root, name, **files):
    (root / name).mkdir(parents=True)
    for key, value in files.items():
        (root / name / key).write_text(f"{value}\n")


def test_linux_power_is_read_from_the_system_supplies(tmp_path):
    read = capabilities._linux_power
    assert read(tmp_path / "missing") == capabilities.Power(None, None, None)
    assert read(tmp_path) == capabilities.Power(False, False, None)
    # A mouse has a battery of its own, which is not the machine's.
    _supply(tmp_path, "hid", type="Battery", scope="Device", status="Discharging", capacity=5)
    assert read(tmp_path) == capabilities.Power(False, False, None)
    _supply(tmp_path, "BAT0", type="Battery", status="Discharging", capacity=63)
    _supply(tmp_path, "AC", type="Mains", online=0)
    assert read(tmp_path) == capabilities.Power(True, True, 63)
    (tmp_path / "AC" / "online").write_text("1\n")
    assert read(tmp_path) == capabilities.Power(True, False, 63)


@pytest.mark.parametrize("status", ["Charging", "Full"])
def test_a_dock_that_says_offline_while_it_charges_is_mains_power(tmp_path, status):
    _supply(tmp_path, "BAT0", type="Battery", status=status, capacity=80)
    _supply(tmp_path, "AC", type="Mains", online=0)
    assert capabilities._linux_power(tmp_path) == capabilities.Power(True, False, 80)


def test_linux_power_without_a_mains_supply_goes_by_the_battery(tmp_path):
    _supply(tmp_path, "BAT0", type="Battery", status="Discharging", capacity=30)
    _supply(tmp_path, "BAT1", type="Battery", status="Unknown", capacity=50)
    assert capabilities._linux_power(tmp_path) == capabilities.Power(True, True, 40)


@pytest.mark.parametrize(
    ("line", "flag", "percent", "want"),
    [
        (0, 1, 55, (True, True, 55)),
        (1, 8, 100, (True, False, 100)),
        (1, 128, 255, (False, False, None)),
        (255, 255, 255, (None, None, None)),
    ],
)
def test_windows_power_status_is_read(line, flag, percent, want):
    assert capabilities._windows_reading(line, flag, percent) == capabilities.Power(*want)


@pytest.mark.parametrize(
    ("sources", "want"),
    [
        ([], (False, False, None)),
        ([{"Type": "UPS", "Power Source State": "Battery Power"}], (False, False, None)),
        (
            [{"Type": "InternalBattery", "Power Source State": "Battery Power",
              "Current Capacity": 31, "Max Capacity": 100}],
            (True, True, 31),
        ),
        ([{"Type": "InternalBattery", "Power Source State": "AC Power"}], (True, False, None)),
    ],
)  # fmt: skip
def test_the_macs_power_sources_are_read(sources, want):
    assert capabilities._mac_reading(sources) == capabilities.Power(*want)


def test_reading_the_power_never_raises(monkeypatch):
    def broken(*a):
        raise RuntimeError("no such call")

    for name in ("_linux_power", "_mac_power", "_windows_power"):
        monkeypatch.setattr(capabilities, name, broken)
    assert capabilities.power() == capabilities.Power(None, None, None)
    assert capabilities.has_battery() is None


def test_this_machines_power_and_memory_can_be_asked():
    found = capabilities.power()
    assert found.battery in (True, False, None)
    assert found.percent is None or 0 <= found.percent <= 100
    free = capabilities.available_memory_gb()
    assert free is None or 0 < free <= capabilities.total_memory_gb()


def test_linux_available_memory_is_the_kernels_estimate(tmp_path):
    info = tmp_path / "meminfo"
    info.write_text("MemTotal: 16000000 kB\nMemFree: 100 kB\nMemAvailable:   2000000 kB\n")
    assert capabilities._linux_available(info) == pytest.approx(2.048)


# priority

LOW = 10


def test_the_launchd_plist_runs_at_low_priority_without_being_starved(tmp_path):
    plist = plistlib.loads(
        settings.launchd_plist(settings.Settings(), tmp_path / "a", tmp_path / "l").encode()
    )
    assert plist["Nice"] == LOW and plist["ProcessType"] == "Standard"


@pytest.mark.skipif(sys.platform == "win32", reason="niceness is POSIX")
def test_a_real_stage_child_has_the_priority_of_the_agent(tmp_path):
    """What launchd gives the agent by `Nice` reaches the stage's process."""
    (tmp_path / "told.py").write_text(
        textwrap.dedent("""
            import os
            def run(inputs, params, workdir):
                out = workdir / "nice"
                out.write_text(str(os.getpriority(os.PRIO_PROCESS, 0)))
                return {"nice": out}
        """)
    )
    agent = textwrap.dedent(f"""
        import os
        from pathlib import Path
        from recon.stages import child
        os.nice(max({LOW} - os.getpriority(os.PRIO_PROCESS, 0), 0))
        out = child.run("mesh/tsdf", {{}}, {{}}, Path({str(tmp_path)!r}), memory_gb=None,
                        time_s=60, entry="told:run")
        print(out["nice"].read_text())
    """)
    path = os.pathsep.join([str(tmp_path), *(p for p in sys.path if p)])
    want = max(os.getpriority(os.PRIO_PROCESS, 0), LOW)  # the tests may themselves be niced
    said = subprocess.run(  # noqa: S603 - this interpreter, a fixed program
        [sys.executable, "-c", agent],
        env=os.environ | {"PYTHONPATH": path},
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert said.stdout.strip() == str(want), said.stderr


def test_a_windows_stage_is_started_below_normal(monkeypatch, tmp_path):
    from recon.stages import child

    seen = {}

    def popen(cmd, **kw):
        seen.update(kw)
        raise RuntimeError("enough")

    monkeypatch.setattr(child.subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0x4000, raising=False)
    monkeypatch.setattr(child.subprocess, "Popen", popen)
    with pytest.raises(RuntimeError):
        child.run("mesh/tsdf", {}, {}, tmp_path, memory_gb=None, time_s=1)
    assert seen["creationflags"] == 0x4000
