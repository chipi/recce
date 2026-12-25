"""`recon server install|uninstall`: the server as a service of one user, no root.

The program (a Python and the wheels, scripts/install-server.sh) and the data folder are apart:
an update replaces the first and uninstall removes it, and neither touches the second.
`server.toml` remembers the address, port and data folder of the installed server.
"""

from __future__ import annotations

import json
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
import time
import tomllib
from dataclasses import dataclass
from pathlib import Path
from xml.sax.saxutils import escape

import httpx

from ..tlspin import cert_file_pin, normal_pin, server_client
from .config import default_server_dir
from .upgrade import refuse_older_build

UNIT_NAME = "recce-server.service"
PLIST_LABEL = "net.recce.server"
MARKER = "written by recon server install"
# What marks a program folder as one the installer made, and so one uninstall may remove.
BUILD_FILE = "python/recce-build.json"
LOOPBACK = "127.0.0.1"
ANY = ("0.0.0.0", "::")  # noqa: S104 - compared, not bound
_SERVER_COMMAND = re.compile(r"\brecon(\.cli)?\s+server\b|\brecon\.server\b")


class InstallError(RuntimeError):
    """Why the server is not installed, updated or removed; nothing was changed."""


@dataclass
class Installed:
    host: str = LOOPBACK
    port: int = 8711
    dir: str = ""


def config_path() -> Path:
    env = os.environ.get("RECCE_SERVER_CONFIG")
    if env:
        return Path(env).expanduser()
    return Path.home() / ".config" / "recce" / "server.toml"


def app_dir() -> Path:
    env = os.environ.get("RECCE_SERVER_APP")
    if env:
        return Path(env).expanduser()
    return Path.home() / ".local" / "share" / "recce" / "server-app"


def default_install_dir() -> Path:
    """Not the cache folder a server run by hand defaults to: a cache may be emptied."""
    return Path.home() / ".local" / "share" / "recce" / "server-data"


def load() -> Installed | None:
    path = config_path()
    if not path.is_file():
        return None
    data = tomllib.loads(path.read_text())
    return Installed(**{k: v for k, v in data.items() if k in Installed.__dataclass_fields__})


def save(installed: Installed) -> None:
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(f"{k} = {json.dumps(v)}\n" for k, v in vars(installed).items()))


def data_dir(given: Path | None = None) -> Path:
    """The data folder a command means: the one given, `$RECCE_SERVER_DIR`, the installed
    server's, else the default of a server run by hand."""
    if given:
        return given
    stored = load()
    if not os.environ.get("RECCE_SERVER_DIR") and stored and stored.dir:
        return Path(stored.dir)
    return default_server_dir()


def resolve(host: str | None, port: int | None, folder: Path | None) -> Installed:
    """What an install asks for: each value given, else the one it was installed with."""
    stored = load()
    if folder is None and os.environ.get("RECCE_SERVER_DIR"):
        folder = default_server_dir()
    if folder is None and stored and stored.dir:
        folder = Path(stored.dir)
    if folder is None:
        old = default_server_dir()
        if (old / "server.sqlite").is_file():
            raise InstallError(
                f"this machine already has server data in {old}; nothing was changed. Keep using"
                f" it with `--dir {old}`, or name another folder with --dir"
            )
        folder = default_install_dir()
    base = stored or Installed()
    return Installed(host or base.host, port or base.port, str(folder.expanduser().resolve()))


# Service files ------------------------------------------------------------------------------


def service_path() -> Path:
    system = platform.system()
    if system == "Darwin":
        return Path.home() / "Library" / "LaunchAgents" / f"{PLIST_LABEL}.plist"
    if system == "Linux":
        return Path.home() / ".config" / "systemd" / "user" / UNIT_NAME
    raise InstallError(f"no service file for {system}: run `recon server` yourself")


def run_command(s: Installed) -> list[str]:
    return [sys.executable, "-m", "recon.cli", "server",
            "--host", s.host, "--port", str(s.port), "--dir", s.dir]  # fmt: skip


def _unit_arg(value: str) -> str:
    value = value.replace("\\", "\\\\").replace('"', '\\"')
    return '"' + value.replace("%", "%%").replace("$", "$$") + '"'


def systemd_unit(s: Installed) -> str:
    log = str(Path(s.dir) / "server.log").replace("%", "%%")
    return "\n".join([
        f"# {MARKER}",
        "[Unit]",
        "Description=Recce server",
        "After=network-online.target",
        "",
        "[Service]",
        "ExecStart=" + " ".join(_unit_arg(a) for a in run_command(s)),
        "Restart=on-failure",
        "RestartSec=5",
        f"StandardOutput=append:{log}",
        f"StandardError=append:{log}",
        "UMask=0077",
        "",
        "[Install]",
        "WantedBy=default.target",
        "",
    ])  # fmt: skip


def launchd_plist(s: Installed) -> str:
    args = "".join(f"\n      <string>{escape(a)}</string>" for a in run_command(s))
    log = escape(str(Path(s.dir) / "server.log"))
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<!-- {MARKER} -->
<plist version="1.0">
  <dict>
    <key>Label</key><string>{PLIST_LABEL}</string>
    <key>ProgramArguments</key>
    <array>{args}
    </array>
    <key>RunAtLoad</key><true/>
    <key>KeepAlive</key><dict><key>SuccessfulExit</key><false/></dict>
    <key>ProcessType</key><string>Standard</string>
    <key>Umask</key><integer>63</integer>
    <key>StandardOutPath</key><string>{log}</string>
    <key>StandardErrorPath</key><string>{log}</string>
  </dict>
</plist>
"""


def start_commands() -> list[list[str]]:
    if platform.system() == "Darwin":
        return [
            ["launchctl", "unload", str(service_path())],
            ["launchctl", "load", "-w", str(service_path())],
        ]
    return [
        ["systemctl", "--user", "daemon-reload"],
        ["systemctl", "--user", "enable", UNIT_NAME],
        ["systemctl", "--user", "restart", UNIT_NAME],
    ]


def stop_commands() -> list[list[str]]:
    if platform.system() == "Darwin":
        return [["launchctl", "unload", "-w", str(service_path())]]
    return [["systemctl", "--user", "disable", "--now", UNIT_NAME]]


def run_commands(commands: list[list[str]]) -> None:
    for cmd in commands:
        subprocess.run(cmd, check=False)  # noqa: S603 - fixed argument lists, no shell


def _asked(cmd: list[str]) -> str | None:
    try:
        done = subprocess.run(cmd, capture_output=True, text=True, timeout=10)  # noqa: S603
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.stdout.strip()


def service_state() -> str:
    path = service_path()
    if not path.is_file():
        return "not installed"
    if platform.system() == "Darwin":
        said = _asked(["launchctl", "list", PLIST_LABEL])
        if said is None:
            return "unknown"
        return "running" if '"PID"' in said else "stopped"
    said = _asked(["systemctl", "--user", "is-active", UNIT_NAME])
    return {"active": "running", None: "unknown"}.get(said, said or "stopped")


def lingering_advice() -> str | None:
    """Without lingering a user's services stop at logout; turning it on is the person's call."""
    if platform.system() != "Linux":
        return None
    user = os.environ.get("USER", "")
    if _asked(["loginctl", "show-user", user, "--property=Linger"]) == "Linger=yes":
        return None
    return (
        "the server stops when you log out and does not start at boot until lingering is on:"
        f" `loginctl enable-linger {user}`"
    )


# Other services -----------------------------------------------------------------------------


def _service_folders() -> list[tuple[Path, str]]:
    if platform.system() == "Darwin":
        return [
            (Path.home() / "Library" / "LaunchAgents", "*.plist"),
            (Path("/Library/LaunchAgents"), "*.plist"),
            (Path("/Library/LaunchDaemons"), "*.plist"),
        ]
    return [
        (Path.home() / ".config" / "systemd" / "user", "*.service"),
        (Path("/etc/systemd/system"), "*.service"),
    ]


def other_services() -> list[tuple[Path, str]]:
    """Services that run a Recce server and are not the one this installer writes, with their
    text. They are never changed."""
    ours = service_path()
    found = []
    for folder, pattern in _service_folders():
        for path in sorted(folder.glob(pattern)):
            if path == ours:
                continue
            try:
                text = path.read_text(errors="replace")
            except OSError:
                continue
            words = " ".join(re.sub(r"<[^>]*>", " ", text).split())
            if path.name.startswith(PLIST_LABEL) or _SERVER_COMMAND.search(words):
                found.append((path, text))
    return found


def _port_taken(host: str, port: int) -> bool:
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    with socket.socket(family, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind((host, port))
        except OSError:
            return True
    return False


def preflight(s: Installed, schema: int) -> list[str]:
    """Everything that stops an install, before anything is written. Returns what to tell."""
    path = service_path()
    if path.is_file() and MARKER not in path.read_text(errors="replace"):
        raise InstallError(
            f"{path} exists and this installer did not write it; nothing was changed. Stop it and"
            " move it away, or keep it and do not install"
        )
    folder, program = Path(s.dir), app_dir().resolve()
    if folder == program or program in folder.parents or folder in program.parents:
        raise InstallError(f"the data folder cannot hold, or be inside, the program in {program}")
    told = []
    for other, text in other_services():
        if re.search(re.escape(s.dir) + r"""(?=$|[\s<"'/])""", text):
            raise InstallError(
                f"{other} already runs a server on {s.dir}; two servers must not share a data"
                " folder. Nothing was changed"
            )
        told.append(f"another Recce server service is here and is left as it is: {other}")
    if not path.is_file() and _port_taken(s.host, s.port):
        raise InstallError(f"{s.host}:{s.port} is in use or not an address of this machine")
    refuse_older_build(folder, schema)
    return told


def write_service(s: Installed) -> Path:
    path = service_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    text = launchd_plist(s) if platform.system() == "Darwin" else systemd_unit(s)
    path.write_text(text)
    return path


# What a person is told -----------------------------------------------------------------------


def machine_addresses() -> list[str]:
    from ..service.network import plan_addresses

    hosts, _ = plan_addresses("0.0.0.0")  # noqa: S104 - a list of names, nothing is bound
    return [h for h in hosts if h not in (LOOPBACK, "localhost")]


def _url(scheme: str, host: str, port: int) -> str:
    return f"{scheme}://{f'[{host}]' if ':' in host else host}:{port}"


def pin_of(folder: Path) -> str:
    cert = folder / "tls" / "cert.pem"
    return cert_file_pin(cert) if cert.is_file() else ""


def addresses(s: Installed) -> list[str]:
    """What a Studio or a node may call the server by."""
    scheme = "https" if pin_of(Path(s.dir)) else "http"
    hosts = machine_addresses() or [LOOPBACK] if s.host in ANY else [s.host]
    return [_url(scheme, h, s.port) for h in hosts]


def wait_until_serving(s: Installed, seconds: float = 60) -> bool:
    """Whether the server answers over loopback, with this data folder's key."""
    pin = pin_of(Path(s.dir))
    url = _url("https" if pin else "http", LOOPBACK, s.port)
    until = time.monotonic() + seconds
    while True:
        try:
            with server_client(url, pin, timeout=5) as client:
                if client.get(url + "/server/v1/health").status_code == 200:
                    return True
        except httpx.HTTPError:
            pass
        if time.monotonic() >= until:
            return False
        time.sleep(1)


def node_line(source: str, source_pin: str, server: str, pin: str) -> str:
    """The node installer's line, with the build taken from `source` and the node paired here."""
    from ..service import install

    curl = install.curl_form(normal_pin(source_pin)) if source_pin else ""
    return install.install_line(source.rstrip("/"), curl, server, "CODE", server_pin=pin)


def serves_node_build(source: str, source_pin: str) -> bool:
    from ..service import install

    return install.server_build(source, source_pin) is not None


def guide(s: Installed, source: str, source_pin: str) -> str:
    """What to do next, without the codes."""
    pin = pin_of(Path(s.dir))
    urls = addresses(s)
    program = app_dir() / "recon-server"
    command = str(program) if program.is_file() else "recon server"
    lines = [f"address: {', '.join(urls)}"]
    lines.append(
        f"certificate pin: {pin}"
        if pin
        else "no TLS: this data folder has pairings from before TLS"
        f" (`{command} tls --enable --dir {s.dir}`, then pair each node and Studio again)"
    )
    if s.host in (LOOPBACK, "localhost"):
        lines.append(
            "only this machine reaches it. For other machines run the installer again with"
            f" --host <one of: {', '.join(machine_addresses()) or 'no address found'}>"
        )
    lines.append(f"data folder: {s.dir} (log: server.log)")
    if source and serves_node_build(source, source_pin):
        lines += [
            f"to add a render node: `{command} pair-code` here, then on the node, with that code"
            " for CODE:",
            f"  {node_line(source, source_pin, urls[0], pin)}",
        ]
    else:
        lines.append(
            "to add a render node: this server serves no node build; link it to a Studio and use"
            " the Studio's Render nodes page"
        )
    if advice := lingering_advice():
        lines.append(advice)
    if platform.system() == "Darwin":
        lines.append("on macOS the server runs while you are logged in")
    return "\n".join(lines)


# Uninstall -----------------------------------------------------------------------------------


def folder_bytes(folder: Path) -> int:
    total = 0
    for path in folder.rglob("*"):
        try:
            if path.is_file() and not path.is_symlink():
                total += path.stat().st_size
        except OSError:
            continue
    return total


def uninstall() -> str:
    """Stop and remove the service and the program. The data folder is never removed."""
    stored = load()
    path = service_path()
    said = []
    if path.is_file():
        if MARKER not in path.read_text(errors="replace"):
            raise InstallError(f"{path} was not written by this installer; nothing was changed")
        run_commands(stop_commands())
        path.unlink()
        said.append(f"removed the service {path}")
    else:
        said.append("no service was installed")
    program = app_dir()
    if (program / BUILD_FILE).is_file():
        shutil.rmtree(program)
        said.append(f"removed the program {program}")
    folder = Path(stored.dir) if stored and stored.dir else None
    if folder and folder.is_dir():
        said.append(
            f"kept the data folder {folder} ({folder_bytes(folder) / 1e9:.2f} GB): the database,"
            f" the blobs, the certificate. To remove it for good: rm -r {folder}"
        )
    return "\n".join(said)
