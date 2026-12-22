"""`python -m recon.server --port 8711`."""

from __future__ import annotations

import argparse
from pathlib import Path

import uvicorn

from .app import create_app
from .config import ServerConfig


def main() -> None:
    p = argparse.ArgumentParser(prog="python -m recon.server")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8711)
    p.add_argument("--dir", type=Path, help="server data dir (default $RECCE_SERVER_DIR)")
    p.add_argument("--bundles", type=Path, help="the gateway's bundle dir")
    p.add_argument("--share-base-url", default="http://127.0.0.1:8712")
    args = p.parse_args()
    kwargs = {"bundles_dir": args.bundles, "share_base_url": args.share_base_url}
    if args.dir:
        kwargs["root"] = args.dir
    app = create_app(ServerConfig(**kwargs))
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
