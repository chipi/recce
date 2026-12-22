"""`python -m recon.agent --server URL --token T`."""

from __future__ import annotations

import argparse
import logging
from pathlib import Path

import httpx

from .runner import Agent


def main() -> None:
    p = argparse.ArgumentParser(prog="python -m recon.agent")
    p.add_argument("--server", required=True)
    p.add_argument("--token", required=True)
    p.add_argument("--cache", type=Path)
    p.add_argument("--name")
    p.add_argument("--poll", type=float, default=2.0)
    args = p.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    client = httpx.Client(
        base_url=args.server.rstrip("/"),
        headers={"Authorization": f"Bearer {args.token}"},
        timeout=httpx.Timeout(30.0, read=120.0),
    )
    Agent(client, args.cache, args.name, args.poll).loop()


if __name__ == "__main__":
    main()
