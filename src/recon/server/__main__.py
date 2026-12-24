"""`recon server --port 8711`, and `recon server pair-code` on the same machine.

With `--host` other than loopback the server listens on that address and on 127.0.0.1 too, so a
pairing code can still be started only from the server's own machine (RFC-0020):
`recon server pair-code --port 8711` asks for one over loopback and prints it.
"""

from __future__ import annotations

import argparse
import socket
import sys
from pathlib import Path

import httpx
import uvicorn

from .app import create_app
from .config import ServerConfig

LOOPBACK = "127.0.0.1"


def _socket(host: str, port: int) -> socket.socket:
    s = socket.socket(socket.AF_INET6 if ":" in host else socket.AF_INET, socket.SOCK_STREAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind((host, port))
    return s


def pair_code(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="recon server pair-code")
    p.add_argument("--port", type=int, default=8711)
    args = p.parse_args(argv)
    r = httpx.post(f"http://{LOOPBACK}:{args.port}/server/v1/pairing/start", timeout=10)
    if r.status_code != 200:
        print(f"the server refused: HTTP {r.status_code} {r.text}", file=sys.stderr)
        return 1
    body = r.json()
    print(f"pairing code {body['code']} (valid {body['expires_in_s']} s)")
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == "pair-code":
        return pair_code(argv[1:])
    p = argparse.ArgumentParser(prog="recon server")
    p.add_argument("--host", default=LOOPBACK)
    p.add_argument("--port", type=int, default=8711)
    p.add_argument("--dir", type=Path, help="server data dir (default $RECCE_SERVER_DIR)")
    p.add_argument("--bundles", type=Path, help="the gateway's bundle dir")
    p.add_argument("--share-base-url", default="http://127.0.0.1:8712")
    args = p.parse_args(argv)
    kwargs = {"bundles_dir": args.bundles, "share_base_url": args.share_base_url}
    if args.dir:
        kwargs["root"] = args.dir
    app = create_app(ServerConfig(**kwargs))
    # Loopback, or every address (which includes loopback): one socket is enough.
    if args.host in (LOOPBACK, "localhost", "0.0.0.0", "::"):  # noqa: S104 - compared, not bound
        uvicorn.run(app, host=args.host, port=args.port, log_level="info")
        return 0
    sockets = [_socket(args.host, args.port), _socket(LOOPBACK, args.port)]
    uvicorn.Server(uvicorn.Config(app, log_level="info")).run(sockets=sockets)
    return 0


if __name__ == "__main__":
    sys.exit(main())
