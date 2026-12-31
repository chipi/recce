"""The agent's stored settings and its service files (RFC-0020, steps 2 to 4).

`agent.toml` holds the server, its certificate pin, the token from pairing and the owner's
limits; it is written with mode 600 (on Windows under %LOCALAPPDATA%, which only the user can
read). The service files run
`recon agent run` with no arguments, so everything they need is in `agent.toml`.
"""

from __future__ import annotations

import os
import platform
import secrets
import sys
import tomllib
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .. import limits


@dataclass
class Settings:
    server: str = ""
    token: str = ""
    pin: str = ""  # the server's certificate key, "sha256/<base64>"; an https server's
    name: str = ""
    max_memory_gb: float | None = None
    threads: int | None = None
    stages: list[str] = field(default_factory=list)  # empty: every stage this machine can run
    cache: str = ""
    cache_max_gb: float = 20  # downloaded inputs kept, least recently used dropped first
    cache_max_days: int = 0  # and those not used for this long, too; 0: no age limit
    # How long a finished result the server has not taken is kept and offered again.
    keep_results_h: int = limits.RESULT_KEPT_H
    # The Docker context tools run in, for a machine with more than one engine: a node must not
    # touch the one its owner's services run on.
    docker_context: str = ""
    # This node's own id, which outlives a new pairing: two machines of one name stay two (m8).
    node_id: str = ""
    # Take work on battery too, and keep a running task at any charge (ADR-0039).
    on_battery: bool = False
    # On battery, take the work no other node of the server can do (ADR-0045).
    battery_when_alone: bool = True
    # The most kept of failed tasks' finished steps, and of matching databases.
    resume_max_gb: float = 20
    matching_max_gb: float = 20
    # Left free on the disk beyond what a task needs.
    keep_free_gb: float = 1


def node_id(settings: Settings) -> str:
    """The node's id, made the first time it is asked for."""
    if not settings.node_id:
        settings.node_id = secrets.token_hex(8)
    return settings.node_id


def config_path() -> Path:
    if os.environ.get("RECCE_AGENT_CONFIG"):
        return Path(os.environ["RECCE_AGENT_CONFIG"]).expanduser()
    if platform.system() == "Windows":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
        return base / "recce" / "agent.toml"
    return Path.home() / ".config" / "recce" / "agent.toml"


def drain_path() -> Path:
    """While this file is there the agent takes no more work: scripts/install-agent.sh writes it,
    beside agent.toml, before it waits for the running task."""
    return config_path().with_name("agent.drain")


def load(path: Path | None = None) -> Settings:
    path = path or config_path()
    if not path.is_file():
        return Settings()
    data = tomllib.loads(path.read_text())
    known = {k: v for k, v in data.items() if k in Settings.__dataclass_fields__}
    return Settings(**known)


def _toml_value(v: object) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int | float):
        return repr(v)
    if isinstance(v, list):
        return "[" + ", ".join(_toml_value(x) for x in v) + "]"
    text = str(v).replace("\\", "\\\\").replace('"', '\\"')
    return f'"{text}"'


def save(settings: Settings, path: Path | None = None) -> Path:
    path = path or config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [f"{k} = {_toml_value(v)}" for k, v in asdict(settings).items() if v not in (None, "")]
    # Created private before the token is written into it.
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write("\n".join(lines) + "\n")
    if platform.system() != "Windows":
        os.chmod(path, 0o600)
    return path


# Service files ------------------------------------------------------------------------------

UNIT_NAME = "recce-agent.service"
PLIST_LABEL = "net.recce.agent"


def run_command() -> list[str]:
    """The command a service runs: this Python, as the `recon` CLI would."""
    return [sys.executable, "-m", "recon.cli", "agent", "run"]


def _unit_arg(value: str) -> str:
    """Quoted as the server's unit quotes: a home folder may hold a space."""
    value = value.replace("\\", "\\\\").replace('"', '\\"')
    return '"' + value.replace("%", "%%").replace("$", "$$") + '"'


def systemd_unit(settings: Settings, config: Path) -> str:
    """A systemd user unit. With a memory cap the kernel holds the agent to it, without swap, so a
    shared machine is never pushed into swap by a render task (RFC-0020)."""
    lines = [
        "[Unit]",
        "Description=Recce render agent",
        "After=network-online.target",
        "",
        "[Service]",
        "ExecStart=" + " ".join(_unit_arg(a) for a in run_command()),
        f"Environment={_unit_arg(f'RECCE_AGENT_CONFIG={config}')}",
        "Restart=on-failure",
        "RestartSec=10",
        "Nice=15",
        "IOWeight=50",
    ]
    if settings.threads:
        lines += [
            f"Environment=OMP_NUM_THREADS={settings.threads}",
            f"Environment=RECCE_THREADS={settings.threads}",
            f"CPUQuota={settings.threads * 100}%",
        ]
    if settings.max_memory_gb:
        cap = int(settings.max_memory_gb * 1e9)  # bytes: systemd reads M and G as powers of two
        lines += [
            f"MemoryHigh={int(cap * 0.9)}",
            f"MemoryMax={cap}",
            "MemorySwapMax=0",
            # The stage runs in a child that the kernel takes first (recon.stages.child): the agent
            # stays up to say so and the task goes to a roomier node.
            "OOMPolicy=continue",
        ]
    lines += ["", "[Install]", "WantedBy=default.target", ""]
    return "\n".join(lines)


# Below the person's own programs, and still given every idle core. A choice, not measured.
MAC_NICE = 10


def launchd_plist(settings: Settings, config: Path, log: Path) -> str:
    """A launchd agent. launchd cannot cap memory: on a Mac the cap is the agent's own promise.
    `Background` would let macOS starve it (a COLMAP model stalled for minutes, 2026-12-24)."""
    args = "".join(f"\n      <string>{a}</string>" for a in run_command())
    env = {"RECCE_AGENT_CONFIG": str(config)}
    if settings.threads:
        env |= {"OMP_NUM_THREADS": str(settings.threads), "RECCE_THREADS": str(settings.threads)}
    env_xml = "".join(f"\n      <key>{k}</key><string>{v}</string>" for k, v in env.items())
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
  <dict>
    <key>Label</key><string>{PLIST_LABEL}</string>
    <key>ProgramArguments</key>
    <array>{args}
    </array>
    <key>EnvironmentVariables</key>
    <dict>{env_xml}
    </dict>
    <key>RunAtLoad</key><true/>
    <key>KeepAlive</key><true/>
    <key>ProcessType</key><string>Standard</string>
    <key>Nice</key><integer>{MAC_NICE}</integer>
    <key>StandardOutPath</key><string>{log}</string>
    <key>StandardErrorPath</key><string>{log}</string>
  </dict>
</plist>
"""


def service_path() -> Path:
    system = platform.system()
    if system == "Darwin":
        return Path.home() / "Library" / "LaunchAgents" / f"{PLIST_LABEL}.plist"
    if system == "Linux":
        return Path.home() / ".config" / "systemd" / "user" / UNIT_NAME
    raise OSError(f"no service file for {system} yet: run `recon agent run` at logon")


def start_commands() -> list[list[str]]:
    """What starts the written service; printed, and run with `install --start`."""
    system = platform.system()
    if system == "Darwin":
        # unload first (an error when not loaded is fine), so a reinstall runs the new plist.
        return [
            ["launchctl", "unload", str(service_path())],
            ["launchctl", "load", "-w", str(service_path())],
        ]
    user = os.environ.get("USER", "")
    return [
        ["systemctl", "--user", "daemon-reload"],
        ["systemctl", "--user", "enable", UNIT_NAME],
        # restart, not start: an agent already running must pick up the new unit and settings
        # (the DGX's reinstall left the old process running, 2026-12-24).
        ["systemctl", "--user", "restart", UNIT_NAME],
        # Keeps user services running after logout.
        ["loginctl", "enable-linger", user],
    ]


def stop_commands() -> list[list[str]]:
    if platform.system() == "Darwin":
        return [["launchctl", "unload", "-w", str(service_path())]]
    return [["systemctl", "--user", "disable", "--now", UNIT_NAME]]
