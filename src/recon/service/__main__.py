"""`python -m recon.service`: run the Studio engine."""

import argparse
import logging
import os
import secrets
import socket
import sys
from pathlib import Path

import uvicorn

from recon.project import ProjectStore
from recon.service.app import create_app, default_hosts
from recon.service.network import is_loopback_host
from recon.service.serving import HttpsListener
from recon.service.tls import load_or_create


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m recon.service", description=__doc__)
    ap.add_argument("--host", default="127.0.0.1", help="use 0.0.0.0 to let a phone reach it")
    ap.add_argument("--port", type=int, default=8710)
    ap.add_argument("--projects-dir", type=Path, help="default: $RECCE_PROJECTS_DIR or ~/Recce")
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
    args = ap.parse_args(argv)

    logging.basicConfig(level=logging.INFO)
    token = args.token or os.environ.get("RECCE_STUDIO_TOKEN") or secrets.token_urlsafe(24)
    use_tls = not args.no_tls and not is_loopback_host(args.host)
    identity = None
    if use_tls:
        hosts = default_hosts(args.host)
        state_dir = ProjectStore(args.projects_dir).root / ".studio" / "tls"
        identity = load_or_create(
            state_dir, [*hosts, socket.gethostname()], args.name or "Recce Studio"
        )
    app = create_app(
        projects_dir=args.projects_dir,
        launch_token=token,
        studio_name=args.name,
        bind_host=args.host,
        port=args.port,
        ui_dir=args.ui,
        tls=identity,
    )
    listener = None
    if identity:
        ips = [h for h in hosts if h.replace(".", "").isdigit()] or [args.host]
        listener = HttpsListener(app, ips, args.port, identity)
        listener.start()
        print(
            f"Studio engine on https://{args.host}:{args.port}/api/v1 for phones", file=sys.stderr
        )
        print(f"Certificate pin: {identity.pin}", file=sys.stderr)
        print(f"Studio UI on http://127.0.0.1:{args.port}/ (loopback only)", file=sys.stderr)
        host = "127.0.0.1"
    else:
        host = args.host
        print(f"Studio engine on http://{host}:{args.port}/api/v1", file=sys.stderr)
    print(f"Studio token: {token}", file=sys.stderr)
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
