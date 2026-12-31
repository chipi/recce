"""`recon agent run|pair|install|uninstall|show|busy` (RFC-0020).

    recon agent pair https://server:8711 123456 --pin sha256/... --max-memory-gb 6
    recon agent install --start
    recon agent run                      # what the service runs; reads agent.toml

The old form, `recon agent --server URL --token T`, still runs an agent with no stored settings.
"""

from __future__ import annotations

import argparse
import logging
import os
import platform
import signal
import socket
import subprocess
import sys
from pathlib import Path

import httpx

from ..tlspin import normal_pin, same_server, server_client
from . import settings as settings_mod
from .capabilities import fitted, probe, total_memory_gb
from .conditions import Conditions
from .runner import Agent, busy_with, default_cache_dir, mismatch


def _limits(p: argparse.ArgumentParser) -> None:
    p.add_argument("--max-memory-gb", type=float, help="the most memory this agent may use")
    p.add_argument("--threads", type=int, help="CPU threads for a task")
    p.add_argument("--stages", help="comma-separated stages to offer (default: all it can run)")
    p.add_argument("--name", help="the name the server shows (default: this machine's)")
    p.add_argument("--cache", type=Path, help="where inputs and outputs are cached")
    p.add_argument("--cache-max-gb", type=float, help="the most the cache keeps (default 20)")
    p.add_argument("--docker-context", help="the Docker context containers run in (e.g. dev)")
    p.add_argument(
        "--on-battery",
        action=argparse.BooleanOptionalAction,
        help="take work on battery too (default: no)",
    )
    p.add_argument(
        "--battery-when-alone",
        action=argparse.BooleanOptionalAction,
        help="on battery, take the work no other node can do (default: yes)",
    )


def _apply(s: settings_mod.Settings, args: argparse.Namespace) -> settings_mod.Settings:
    if args.max_memory_gb is not None:
        s.max_memory_gb = args.max_memory_gb
    if args.threads is not None:
        s.threads = args.threads
    if args.stages is not None:
        s.stages = [x for x in args.stages.split(",") if x]
    if args.name:
        s.name = args.name
    if args.cache:
        s.cache = str(args.cache)
    if args.cache_max_gb is not None:
        s.cache_max_gb = args.cache_max_gb
    if args.docker_context:
        s.docker_context = args.docker_context
    if args.on_battery is not None:
        s.on_battery = args.on_battery
    if args.battery_when_alone is not None:
        s.battery_when_alone = args.battery_when_alone
    return s


def _client(server: str, pin: str, token: str) -> httpx.Client:
    try:
        return server_client(
            server,
            pin,
            base_url=server.rstrip("/"),
            headers={"Authorization": f"Bearer {token}"},
            timeout=httpx.Timeout(30.0, read=120.0),
        )
    except ValueError as exc:
        sys.exit(f"{exc}: pair this node again")


def _keep_limits(changes: dict) -> None:
    """Limits set from the Studio, written into the node's settings file."""
    stored = settings_mod.load()
    for name, value in changes.items():
        setattr(stored, name, value)
    settings_mod.save(stored)


def run(s: settings_mod.Settings) -> None:
    if not s.server or not s.token:
        sys.exit("no server or token: pair first (`recon agent pair <server> <code>`)")
    # Before anything below loads pycolmap: from then on a stop without this ends in its crash
    # handler, which can hang.
    stop_hands_back()
    # The machine's defaults, where the owner set nothing; never written to the settings file.
    memory_gb, threads, defaults = fitted(s.max_memory_gb, s.threads)
    if threads:
        os.environ["RECCE_THREADS"] = os.environ["OMP_NUM_THREADS"] = str(threads)
        try:  # pycolmap has no wheel for every platform (none for ARM Linux); stages that
            from recon.preview import compute  # need it are then simply not run here

            compute.configure(threads)
        except ImportError:
            pass
    if memory_gb:
        os.environ["RECCE_MAX_MEMORY_GB"] = str(memory_gb)  # for tools run in containers
    if s.docker_context:
        os.environ["DOCKER_CONTEXT"] = s.docker_context  # the docker CLI reads it
    if not s.node_id:
        settings_mod.node_id(s)
        stored = settings_mod.load()
        stored.node_id = s.node_id
        settings_mod.save(stored)
    machine = probe(memory_gb)
    client = _client(s.server, s.pin, s.token)
    logging.getLogger("recon.agent").info("machine %s", machine)
    if defaults:
        said = {"memory": f"{memory_gb} GB of memory", "threads": f"{threads} threads"}
        logging.getLogger("recon.agent").info(
            "defaults for this machine, as none were set: %s",
            ", ".join(said[name] for name in defaults),
        )
    agent = Agent(
        client,
        Path(s.cache) if s.cache else None,
        s.name or None,
        machine=machine,
        allowed=s.stages,
        cache_max_gb=s.cache_max_gb,
        node_id=s.node_id,
        drain=settings_mod.drain_path(),
        keep_results_h=s.keep_results_h,
        cache_max_days=s.cache_max_days,
        on_limits=_keep_limits,
        probe=lambda: probe(memory_gb),
        conditions=Conditions(
            total_memory_gb(),
            on_battery_allowed=s.on_battery,
            battery_when_alone=s.battery_when_alone,
        ),
        resume_max_gb=s.resume_max_gb,
        matching_max_gb=s.matching_max_gb,
        keep_free_gb=s.keep_free_gb,
        defaults=defaults,
        beat_client=lambda: _client(s.server, s.pin, s.token),
    )
    agent.loop()


def hold_stop() -> None:
    """A stop that arrives from here on waits for `stop_hands_back`. Called before a thread is
    started, so that every thread holds it and the main thread is the one that takes it."""
    if hasattr(signal, "pthread_sigmask"):
        signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGTERM})


def stop_hands_back() -> None:
    """The service is stopped with SIGTERM: a task being run is handed back, not left to lapse.

    pycolmap's logging library takes SIGTERM for itself while it is loaded, and its handler can
    hang there. So a stop is held while pycolmap loads, this handler is set after it, and only then
    is the stop let through, to this handler."""
    hold_stop()
    try:
        try:
            import pycolmap  # noqa: F401
        except ImportError:  # no wheel for every platform (none for ARM Linux)
            pass
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    finally:
        if hasattr(signal, "pthread_sigmask"):
            signal.pthread_sigmask(signal.SIG_UNBLOCK, {signal.SIGTERM})


def _another_key(old: str, new: str) -> bool:
    """Whether a token sent under the pin `old` would now go to another key, or to none."""
    if not old:
        return False
    try:
        return not new or normal_pin(old) != normal_pin(new)
    except ValueError:
        return True


def pair(server: str, code: str, s: settings_mod.Settings) -> Path:
    name = s.name or platform.node() or socket.gethostname()
    body = {"code": code, "client_name": name}
    server = server.rstrip("/")
    try:
        pin = normal_pin(s.pin) if s.pin else ""
        client = server_client(server, pin, timeout=30)
    except ValueError as exc:
        sys.exit(str(exc))
    if s.token and same_server(s.server, server):
        body["replaces"] = s.token  # paired before: this pairing replaces that one
    with client as http:
        try:
            # Asked before pairing: pairing retires the old token, and a server this agent cannot
            # work with must not cost the node the pairing it has.
            health = http.get(server + "/server/v1/health")
            if health.status_code != 200:
                sys.exit(f"the server does not answer: HTTP {health.status_code}")
            if why := mismatch(health.json().get("protocol")):
                sys.exit(why)
            r = http.post(server + "/server/v1/pair", json=body)
        except httpx.HTTPError as exc:
            hint = "" if pin or not server.startswith("https:") else " (its own certificate: --pin)"
            sys.exit(f"cannot reach {server}: {exc}{hint}")
    if r.status_code != 200:
        if "replaces" not in body or not _still_paired(server, pin, s.token):
            sys.exit(f"pairing refused: HTTP {r.status_code} {r.text}")
        # An update run with the line it was installed with: the pairing it has goes on.
        print("the code is spent; this node's pairing still works and is kept")
        s.server, s.name, s.pin = server, name, pin
        return settings_mod.save(s)
    s.server, s.token, s.name, s.pin = server, r.json()["token"], name, pin
    return settings_mod.save(s)


def _still_paired(server: str, pin: str, token: str) -> bool:
    """Whether the server still knows the token: it says "no such blob", not "who are you"."""
    try:
        with server_client(server, pin, timeout=30) as http:
            r = http.head(
                f"{server}/server/v1/blobs/{'0' * 64}",
                headers={"Authorization": f"Bearer {token}"},
            )
    except (httpx.HTTPError, ValueError):
        return False
    return r.status_code in (200, 403, 404)


# `busy` exits with this while a restart would cost work; scripts/install-agent.sh reads it.
BUSY = 3


def install(s: settings_mod.Settings, start: bool) -> Path:
    config = settings_mod.config_path()
    path = settings_mod.service_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    if platform.system() == "Darwin":
        log = Path(s.cache or default_cache_dir()) / "agent.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(settings_mod.launchd_plist(s, config, log))
    else:
        path.write_text(settings_mod.systemd_unit(s, config))
    commands = settings_mod.start_commands()
    for cmd in commands:
        if start:
            subprocess.run(cmd, check=False)  # noqa: S603 - fixed argument lists, no shell
        else:
            print(" ".join(cmd))
    return path


def main(argv: list[str] | None = None) -> None:  # noqa: C901 -- one branch per command
    argv = sys.argv[1:] if argv is None else argv
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    # Every idle poll is a request; the agent logs what matters (registered, tasks, outages).
    logging.getLogger("httpx").setLevel(logging.WARNING)
    if not argv or argv[0].startswith("-"):
        old = argparse.ArgumentParser(prog="recon agent")
        old.add_argument("--server", required=True)
        old.add_argument("--token", required=True)
        old.add_argument("--cache", type=Path)
        old.add_argument("--name")
        old.add_argument("--poll", type=float, default=2.0)
        old.add_argument("--pin", default="", help="the server's certificate pin")
        a = old.parse_args(argv)
        client = _client(a.server, a.pin, a.token)
        beat_client = lambda: _client(a.server, a.pin, a.token)  # noqa: E731
        Agent(client, a.cache, a.name, a.poll, beat_client=beat_client).loop()
        return

    p = argparse.ArgumentParser(prog="recon agent")
    sub = p.add_subparsers(dest="command", required=True)
    r = sub.add_parser("run", help="run the agent with its stored settings")
    _limits(r)
    pr = sub.add_parser("pair", help="pair with a server using the code it shows")
    pr.add_argument("server")
    pr.add_argument("code")
    pr.add_argument("--pin", default="", help="the server's certificate pin, sha256/...")
    _limits(pr)
    ins = sub.add_parser("install", help="write the service file that keeps the agent running")
    ins.add_argument("--start", action="store_true", help="also start it now")
    _limits(ins)
    sub.add_parser("uninstall", help="stop the service and remove its file")
    sub.add_parser("show", help="print the stored settings (without the token) and this machine")
    sub.add_parser("busy", help=f"exit {BUSY} while a task runs or a result waits to be sent")
    args = p.parse_args(argv)

    stored = settings_mod.load()
    if args.command == "run":
        run(_apply(stored, args))
    elif args.command == "pair":
        # The old token goes to the key it was sent to, or to the first one: never to another.
        if _another_key(stored.pin, args.pin):
            stored.token = ""
        stored.pin = args.pin  # the pin belongs to this pairing, never to the one before
        print(f"paired; settings in {pair(args.server, args.code, _apply(stored, args))}")
    elif args.command == "install":
        s = _apply(stored, args)
        settings_mod.save(s)
        print(f"service file: {install(s, args.start)}")
    elif args.command == "uninstall":
        for cmd in settings_mod.stop_commands():
            subprocess.run(cmd, check=False)  # noqa: S603 - fixed argument lists, no shell
        settings_mod.service_path().unlink(missing_ok=True)
        print("removed")
    elif args.command == "busy":
        cache = Path(stored.cache) if stored.cache else default_cache_dir()
        if what := busy_with(cache, stored.keep_results_h * 3600):
            print(what)
            sys.exit(BUSY)
    elif args.command == "show":
        shown = {k: v for k, v in vars(stored).items() if k != "token"}
        memory_gb, threads, defaults = fitted(stored.max_memory_gb, stored.threads)
        print(shown, "token set" if stored.token else "no token", probe(memory_gb))
        print(f"threads {threads or 'all'}; defaults: {', '.join(defaults) or 'none'}")


if __name__ == "__main__":
    main()
