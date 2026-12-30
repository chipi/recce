"""`python -m recon.service`: run the Studio engine."""

import argparse
import contextlib
import json
import logging
import os
import socket
import sys
import threading
import time
import webbrowser
from pathlib import Path

import uvicorn

from recon.preview import compute
from recon.service import agent_logins, login
from recon.service.app import create_app
from recon.service.home import CatalogError, Catalogs, lock_home, studio_home
from recon.service.network import is_loopback_host, plan_addresses
from recon.service.own_cert import OwnCertificate, OwnCertificateError, parse_public_name
from recon.service.phone_address import host_port
from recon.service.serving import HttpsListener
from recon.service.stopping import REQUESTS_S
from recon.service.tls import load_or_create


def import_roots(extra: list[Path]) -> list[Path]:
    """The folders named for "Add photographs", besides the home folder, cards and disks.
    ~/Recce/imports, for files copied to this computer, is made here."""
    env = [Path(p) for p in os.environ.get("RECCE_IMPORT_FROM", "").split(os.pathsep) if p]
    (Path.home() / "Recce" / "imports").mkdir(parents=True, exist_ok=True)
    return [r.expanduser() for r in [*env, *extra]]


def _parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="python -m recon.service", description=__doc__)
    ap.add_argument("--host", default="127.0.0.1", help="use 0.0.0.0 to let a phone reach it")
    ap.add_argument("--port", type=int, default=8710)
    ap.add_argument(
        "--projects-dir",
        type=Path,
        help="at first start, the folder of the default catalog (default: $RECCE_PROJECTS_DIR or "
        "~/Recce); later, a catalog added to the list when new. It never changes which catalog is "
        "open: the one last open stays",
    )
    ap.add_argument(
        "--home",
        type=Path,
        help="the Studio's own folder: certificate, pairings, workflows, the catalog list "
        "(default: $RECCE_STUDIO_HOME or ~/.local/share/recce/studio); one Studio per home",
    )
    ap.add_argument("--name", help="the Studio's name, shown to a phone when it pairs")
    ap.add_argument(
        "--token",
        help="the Studio's token (default: $RECCE_STUDIO_TOKEN, or the one kept in --home)",
    )
    ap.add_argument(
        "--new-token",
        action="store_true",
        help="keep a new token in --home; browsers signed in with the old one sign in again",
    )
    ap.add_argument(
        "--open",
        action=argparse.BooleanOptionalAction,
        help="open the Studio in this computer's browser, signed in (default: when started in a "
        "terminal on a desktop)",
    )
    ap.add_argument(
        "--login-links",
        action=argparse.BooleanOptionalAction,
        help="let a browser sign in with a one-time link instead of a pasted token (default: on "
        "when the Studio opens its pages in this computer's browser, off otherwise; it adds one "
        "route that needs no token)",
    )
    ap.add_argument(
        "--login-link",
        action="store_true",
        help="print a link that signs a browser in to the Studio already running with --home",
    )
    ap.add_argument(
        "--agent-login",
        metavar="NAME",
        help="make a login for your own agent and print its token, once; for the Studio with "
        "--home, running or not",
    )
    ap.add_argument(
        "--scope",
        choices=agent_logins.SCOPES,
        default="read",
        help="what --agent-login may do: read (default), or act (read and act)",
    )
    ap.add_argument("--pair", action="store_true", help="print a pairing code at startup")
    ap.add_argument(
        "--no-tls",
        action="store_true",
        help="serve plain HTTP on --host, as before; by default a non-loopback --host gets HTTPS "
        "with a pinned certificate and the UI stays on plain HTTP at 127.0.0.1",
    )
    ap.add_argument(
        "--network-port",
        type=int,
        help="the HTTPS port phones reach (default: --port); --port stays the browser's",
    )
    ap.add_argument(
        "--tls-cert",
        type=Path,
        help="serve HTTPS with this certificate chain (PEM) instead of the Studio's own; needs "
        "--tls-key and --public-name",
    )
    ap.add_argument("--tls-key", type=Path, help="the certificate's ECDSA P-256 key (PEM)")
    ap.add_argument(
        "--public-name",
        help="the name, or name:port, that the certificate covers and phones use",
    )
    ap.add_argument("--ui", type=Path, help="serve the built web UI from this folder at /")
    ap.add_argument(
        "--local-compute",
        action="store_true",
        help="run a Recce server and render node on this computer and link them, for as long as "
        "the Studio runs (the desktop app's way)",
    )
    ap.add_argument(
        "--import-from",
        type=Path,
        action="append",
        default=[],
        help="a folder to add photographs from besides the home folder, cards, disks and "
        "~/Recce/imports (repeatable; also $RECCE_IMPORT_FROM, separated by the path separator)",
    )
    ap.add_argument(
        "--threads",
        type=int,
        help="CPU threads for feature extraction and matching "
        "(default: $RECCE_THREADS or every core but one)",
    )
    ap.add_argument(
        "--gpu",
        choices=["auto", "on", "off"],
        help="use the GPU where pycolmap has CUDA (default: $RECCE_GPU or auto)",
    )
    return ap


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        hw = compute.configure(args.threads, args.gpu)
    except ValueError as exc:
        print(f"recon studio: {exc}", file=sys.stderr)
        return 2

    try:
        own = _network_options(args)
    except OwnCertificateError as exc:
        print(f"recon studio: {exc}", file=sys.stderr)
        return 2
    logging.basicConfig(level=logging.INFO)
    home = (args.home or studio_home()).expanduser().absolute()
    if args.login_link:
        return _login_link(home)
    if args.agent_login is not None:
        return _agent_login(home, args.agent_login, args.scope)
    try:
        # Before anything reads the home.
        lock = lock_home(home, args.port)
    except (CatalogError, OSError) as exc:
        print(f"recon studio: {exc}", file=sys.stderr)
        return 2
    if args.login_links is None:
        args.login_links = args.ui is not None and _opens_pages(args)
    with lock:
        return _serve(args, home, hw, own)


def _network_options(args: argparse.Namespace) -> OwnCertificate | None:
    """The person's own certificate, checked before anything starts."""
    given = [args.tls_cert, args.tls_key, args.public_name]
    named = any(v is not None for v in given)
    if args.network_port is None and not named:
        return None
    if args.no_tls or is_loopback_host(args.host):
        raise OwnCertificateError(
            "--network-port and a certificate of your own need HTTPS on the network: "
            "--host 0.0.0.0, without --no-tls."
        )
    if args.network_port is not None and not 0 < args.network_port < 65536:
        raise OwnCertificateError("--network-port is a number from 1 to 65535.")
    if not named:
        return None
    if None in given:
        raise OwnCertificateError("--tls-cert, --tls-key and --public-name go together.")
    host, port = parse_public_name(args.public_name)
    return OwnCertificate(
        args.tls_cert.expanduser().absolute(),
        args.tls_key.expanduser().absolute(),
        host,
        port or args.network_port or args.port,
    )


def _login_link(home: Path) -> int:
    """For a Studio that runs already, as a service too: the link is made through its home."""
    if sys.platform != "win32":  # there, a home is not locked
        try:
            lock = lock_home(home, 0)
        except (CatalogError, OSError):
            pass  # held: a Studio is running
        else:
            lock.close()
            print(f"recon studio: no Studio is running with {home}", file=sys.stderr)
            return 2
    try:
        where = json.loads((home / "lock").read_text())["ui"]
    except (OSError, ValueError, KeyError, TypeError):
        print(
            "recon studio: the running Studio gives no login links: start it with --ui and"
            " --login-links",
            file=sys.stderr,
        )
        return 2
    print(login.link(home, where[0], where[1]))
    return 0


def _agent_login(home: Path, name: str, scope: str) -> int:
    """Written into the home, where a running Studio reads it at the agent's next request."""
    if not home.is_dir():
        print(f"recon studio: there is no Studio's folder at {home}", file=sys.stderr)
        return 2
    try:
        login, token = agent_logins.AgentLogins(home / agent_logins.FOLDER).make(name, scope)
    except (ValueError, OSError) as exc:
        print(f"recon studio: {exc}", file=sys.stderr)
        return 2
    print(
        f"Agent login {login['name']} ({login['scope']}). Its token, shown once:", file=sys.stderr
    )
    print(token)
    return 0


def _opens_pages(args: argparse.Namespace) -> bool:
    return args.open if args.open is not None else _on_a_desktop()


def _show_pages(args: argparse.Namespace, home: Path, host: str) -> None:
    """A login link for the pages, printed and, on a desktop, opened."""
    here = "127.0.0.1" if host in ("0.0.0.0", "::", "") else host  # noqa: S104
    with contextlib.suppress(OSError, ValueError):
        said = json.loads((home / "lock").read_text())
        (home / "lock").write_text(json.dumps(said | {"ui": [here, args.port]}))
    opening = _opens_pages(args)
    # A link signs in whoever reads it first: not into a service's log.
    if not (opening or sys.stderr.isatty()):
        print("Open the Studio with a link from: recon studio --login-link", file=sys.stderr)
        return
    url = login.link(home, here, args.port)
    print(f"Open the Studio (the link works once, for 5 minutes):\n  {url}", file=sys.stderr)
    print("Another link later: recon studio --login-link", file=sys.stderr)
    if opening:
        threading.Thread(target=_open_when_up, args=(url, here, args.port), daemon=True).start()


def _on_a_desktop() -> bool:
    """Started by a person at this computer's screen: a browser can be shown to them."""
    if not (sys.stdin.isatty() and sys.stderr.isatty()) or os.environ.get("SSH_CONNECTION"):
        return False
    if sys.platform in ("darwin", "win32"):
        return True
    return bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


def _open_when_up(url: str, host: str, port: int) -> None:
    for _ in range(100):
        try:
            socket.create_connection((host, port), timeout=0.2).close()
        except OSError:
            time.sleep(0.2)
            continue
        webbrowser.open(url)
        return


def _say_own(own: OwnCertificate | None) -> None:
    if not own:
        return
    print(f"Phones use https://{host_port(own.host, own.port)}", file=sys.stderr)
    for warning in filter(None, [own.key_warning(), *own.warnings()]):
        print(f"recon studio: warning: {warning}", file=sys.stderr)


def _say_token(args: argparse.Namespace, home: Path, token: str) -> None:
    """With login links, where the token is and never the token itself. Without them the person
    pastes it, so it is printed."""
    if not args.login_links:
        print(f"Studio token: {token}", file=sys.stderr)
        return
    given = args.token or os.environ.get("RECCE_STUDIO_TOKEN")
    where = "the one given at the start" if given else f"kept in {home / 'token'}"
    print(f"Studio token: {where}", file=sys.stderr)


def _serve(
    args: argparse.Namespace, home: Path, hw: compute.Compute, own: OwnCertificate | None
) -> int:
    catalogs = Catalogs(home)
    try:
        # Before the certificate is read: the first start moves it into the home.
        opened = catalogs.start(args.projects_dir)
    except (CatalogError, OSError) as exc:
        print(f"recon studio: {exc}", file=sys.stderr)
        return 2
    for warning in catalogs.warnings:
        print(f"recon studio: warning: {warning}", file=sys.stderr)
    missing = "" if opened.path.is_dir() else " (its folder is not there: connect the disk)"
    print(f"Catalog: {opened.name} at {opened.path}{missing}", file=sys.stderr)
    token = args.token or os.environ.get("RECCE_STUDIO_TOKEN")
    if not token:
        token = login.launch_token(home, rotate=args.new_token)
    use_tls = not args.no_tls and not is_loopback_host(args.host)
    identity = None
    hosts = bind_ips = None
    if use_tls:
        # One lookup: the certificate, the sockets and the pairing answer all use these.
        hosts, bind_ips = plan_addresses(args.host)
        if not bind_ips:
            print("recon studio: no network address to serve HTTPS on", file=sys.stderr)
            return 2
        identity = (
            own.identity
            if own
            else load_or_create(
                home / "tls", [*hosts, socket.gethostname()], args.name or "Recce Studio"
            )
        )
    app = create_app(
        projects_dir=args.projects_dir,
        home=home,
        launch_token=token,
        studio_name=args.name,
        bind_host=args.host,
        port=args.port,
        ui_dir=args.ui,
        tls=identity,
        hosts=(lambda: hosts) if hosts else None,
        import_from=import_roots(args.import_from),
        login_links=args.login_links,
        network_port=args.network_port,
        own_cert=own,
        local_compute=args.local_compute,
    )
    listener = None
    if identity:
        network_port = args.network_port or args.port
        context = {"context": own.server_context()} if own else {}
        listener = HttpsListener(app, bind_ips, network_port, identity, **context)
        listener.start()
        where = f"https://{', '.join(bind_ips)}:{network_port}/api/v1"
        print(f"Studio engine on {where}", file=sys.stderr)
        print(f"Certificate pin: {identity.pin}", file=sys.stderr)
        _say_own(own)
        print(f"Studio UI on http://127.0.0.1:{args.port}/ (loopback only)", file=sys.stderr)
        host = "127.0.0.1"
    else:
        host = args.host
        print(f"Studio engine on http://{host}:{args.port}/api/v1", file=sys.stderr)
    _say_token(args, home, token)
    if args.ui and args.login_links:
        _show_pages(args, home, host)
    gpu = "on" if hw.gpu else "off"
    print(f"Preview compute: {hw.threads} threads, GPU {gpu}", file=sys.stderr)
    if args.pair:
        print(f"Pairing code (300 s): {app.state.auth.start_pairing()}", file=sys.stderr)
    try:
        uvicorn.run(app, host=host, port=args.port, timeout_graceful_shutdown=REQUESTS_S)
    finally:
        if listener:
            listener.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
