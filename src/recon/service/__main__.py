"""`python -m recon.service`: run the Studio engine."""

import argparse
import logging
import os
import secrets
import socket
import sys
from pathlib import Path

import uvicorn

from recon.preview import compute
from recon.service.app import create_app
from recon.service.home import CatalogError, Catalogs, lock_home, studio_home
from recon.service.importing import default_source_roots
from recon.service.network import is_loopback_host, plan_addresses
from recon.service.serving import HttpsListener
from recon.service.tls import load_or_create


def import_roots(extra: list[Path]) -> list[Path]:
    """Where the Import page looks: removable volumes (a camera's card), ~/Recce/imports (a card
    copied to disk), and any folders named. Not ~/Pictures: on a Mac, a service reading it waits
    on a privacy prompt nobody sees (2026-12-24)."""
    env = [Path(p) for p in os.environ.get("RECCE_IMPORT_FROM", "").split(os.pathsep) if p]
    imports = Path.home() / "Recce" / "imports"
    imports.mkdir(parents=True, exist_ok=True)
    roots = [*default_source_roots(), imports, *env, *extra]
    return [r.expanduser() for r in roots]


def main(argv: list[str] | None = None) -> int:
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
    ap.add_argument("--token", help="the launch token (default: $RECCE_STUDIO_TOKEN or random)")
    ap.add_argument("--pair", action="store_true", help="print a pairing code at startup")
    ap.add_argument(
        "--no-tls",
        action="store_true",
        help="serve plain HTTP on --host, as before; by default a non-loopback --host gets HTTPS "
        "with a pinned certificate and the UI stays on plain HTTP at 127.0.0.1",
    )
    ap.add_argument("--ui", type=Path, help="serve the built web UI from this folder at /")
    ap.add_argument(
        "--import-from",
        type=Path,
        action="append",
        default=[],
        help="a folder the Import page lists besides removable volumes and ~/Recce/imports "
        "(repeatable; also $RECCE_IMPORT_FROM, separated by the path separator)",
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
    args = ap.parse_args(argv)
    try:
        hw = compute.configure(args.threads, args.gpu)
    except ValueError as exc:
        print(f"recon studio: {exc}", file=sys.stderr)
        return 2

    logging.basicConfig(level=logging.INFO)
    home = (args.home or studio_home()).expanduser().absolute()
    try:
        # Before anything reads the home.
        lock = lock_home(home, args.port)
    except (CatalogError, OSError) as exc:
        print(f"recon studio: {exc}", file=sys.stderr)
        return 2
    with lock:
        return _serve(args, home, hw)


def _serve(args: argparse.Namespace, home: Path, hw: compute.Compute) -> int:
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
    token = args.token or os.environ.get("RECCE_STUDIO_TOKEN") or secrets.token_urlsafe(24)
    use_tls = not args.no_tls and not is_loopback_host(args.host)
    identity = None
    hosts = bind_ips = None
    if use_tls:
        # One lookup: the certificate, the sockets and the pairing answer all use these.
        hosts, bind_ips = plan_addresses(args.host)
        if not bind_ips:
            print("recon studio: no network address to serve HTTPS on", file=sys.stderr)
            return 2
        identity = load_or_create(
            home / "tls", [*hosts, socket.gethostname()], args.name or "Recce Studio"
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
        source_roots=import_roots(args.import_from),
    )
    listener = None
    if identity:
        listener = HttpsListener(app, bind_ips, args.port, identity)
        listener.start()
        print(f"Studio engine on https://{', '.join(bind_ips)}:{args.port}/api/v1", file=sys.stderr)
        print(f"Certificate pin: {identity.pin}", file=sys.stderr)
        print(f"Studio UI on http://127.0.0.1:{args.port}/ (loopback only)", file=sys.stderr)
        host = "127.0.0.1"
    else:
        host = args.host
        print(f"Studio engine on http://{host}:{args.port}/api/v1", file=sys.stderr)
    print(f"Studio token: {token}", file=sys.stderr)
    gpu = "on" if hw.gpu else "off"
    print(f"Preview compute: {hw.threads} threads, GPU {gpu}", file=sys.stderr)
    if args.pair:
        print(f"Pairing code (300 s): {app.state.auth.start_pairing()}", file=sys.stderr)
    try:
        uvicorn.run(app, host=host, port=args.port, timeout_graceful_shutdown=3)
    finally:
        if listener:
            listener.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
