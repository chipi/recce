"""`python -m recon.share --bundles DIR --port 8712`."""

from __future__ import annotations

import argparse
from pathlib import Path

import uvicorn

from .gateway import create_gateway


def main() -> None:
    p = argparse.ArgumentParser(prog="python -m recon.share")
    p.add_argument("--bundles", type=Path, required=True)
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8712)
    args = p.parse_args()
    args.bundles.mkdir(parents=True, exist_ok=True)
    uvicorn.run(create_gateway(args.bundles), host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
