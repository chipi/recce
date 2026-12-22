"""`python -m recon.service`: run the Studio engine."""

import argparse
import logging
import os
import secrets
import sys
from pathlib import Path

import uvicorn

from recon.service.app import create_app


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m recon.service", description=__doc__)
    ap.add_argument("--host", default="127.0.0.1", help="use 0.0.0.0 to let a phone reach it")
    ap.add_argument("--port", type=int, default=8710)
    ap.add_argument("--projects-dir", type=Path, help="default: $RECCE_PROJECTS_DIR or ~/Recce")
    ap.add_argument("--name", help="the Studio's name, shown to a phone when it pairs")
    ap.add_argument("--token", help="the launch token (default: $RECCE_STUDIO_TOKEN or random)")
    ap.add_argument("--pair", action="store_true", help="print a pairing code at startup")
    ap.add_argument("--ui", type=Path, help="serve the built web UI from this folder at /")
    args = ap.parse_args(argv)

    logging.basicConfig(level=logging.INFO)
    token = args.token or os.environ.get("RECCE_STUDIO_TOKEN") or secrets.token_urlsafe(24)
    app = create_app(
        projects_dir=args.projects_dir,
        launch_token=token,
        studio_name=args.name,
        bind_host=args.host,
        port=args.port,
        ui_dir=args.ui,
    )
    print(f"Studio engine on http://{args.host}:{args.port}/api/v1", file=sys.stderr)
    print(f"Studio token: {token}", file=sys.stderr)
    if args.pair:
        print(f"Pairing code (300 s): {app.state.auth.start_pairing()}", file=sys.stderr)
    uvicorn.run(app, host=args.host, port=args.port, timeout_graceful_shutdown=3)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
