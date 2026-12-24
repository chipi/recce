"""`recon server --port 8711`, and `recon server pair-code` on the same machine.

With `--host` other than loopback the server listens on that address and on 127.0.0.1 too, so a
pairing code can still be started only from the server's own machine (RFC-0020):
`recon server pair-code --port 8711` asks for one over loopback and prints it. The code pairs a
render node; `pair-code --studio` makes one for a Studio. `recon server cache --clear` makes the
server render again instead of reusing stored results. `recon server scrub` names the stored
blobs that no longer hash to their name; with `--delete` they are removed, and the next job that
needs one uploads it again.
"""

from __future__ import annotations

import argparse
import socket
import sys
import time
from pathlib import Path

import httpx
import uvicorn

from ..stages import STAGES
from .app import create_app
from .config import ServerConfig, default_server_dir
from .coordinator import Coordinator, SchemaError
from .store import BlobStore

LOOPBACK = "127.0.0.1"


def _socket(host: str, port: int) -> socket.socket:
    s = socket.socket(socket.AF_INET6 if ":" in host else socket.AF_INET, socket.SOCK_STREAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind((host, port))
    return s


def pair_code(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="recon server pair-code")
    p.add_argument("--port", type=int, default=8711)
    p.add_argument("--studio", action="store_true", help="pair a Studio, not a render node")
    args = p.parse_args(argv)
    r = httpx.post(
        f"http://{LOOPBACK}:{args.port}/server/v1/pairing/start",
        json={"role": "studio" if args.studio else "node"},
        timeout=10,
    )
    if r.status_code != 200:
        print(f"the server refused: HTTP {r.status_code} {r.text}", file=sys.stderr)
        return 1
    body = r.json()
    print(f"pairing code {body['code']} (valid {body['expires_in_s']} s)")
    return 0


def cache(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="recon server cache")
    p.add_argument("--clear", action="store_true", required=True, help="stop reusing results")
    p.add_argument("--stage", choices=sorted(STAGES), help="of this stage only")
    p.add_argument("--dir", type=Path, help="server data dir (default $RECCE_SERVER_DIR)")
    args = p.parse_args(argv)
    db = (args.dir or default_server_dir()) / "server.sqlite"
    if not db.is_file():
        print(f"no server database at {db}", file=sys.stderr)
        return 1
    try:
        cleared = Coordinator(db, time.time).clear_cache(args.stage)
    except SchemaError as exc:
        print(exc, file=sys.stderr)
        return 1
    print(f"{cleared} stored results will not be reused")
    return 0


def scrub(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="recon server scrub")
    p.add_argument("--delete", action="store_true", help="remove the damaged blobs")
    p.add_argument("--dir", type=Path, help="server data dir (default $RECCE_SERVER_DIR)")
    args = p.parse_args(argv)
    blobs = (args.dir or default_server_dir()) / "blobs"
    if not blobs.is_dir():
        print(f"no blob store at {blobs}", file=sys.stderr)
        return 1
    found = 0
    for sha in BlobStore(blobs).scrub(args.delete):
        found += 1
        print(f"{sha} is damaged{': removed' if args.delete else ''}")
    print(f"{found} damaged blobs")
    return 1 if found and not args.delete else 0


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == "pair-code":
        return pair_code(argv[1:])
    if argv and argv[0] == "cache":
        return cache(argv[1:])
    if argv and argv[0] == "scrub":
        return scrub(argv[1:])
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
    try:
        app = create_app(ServerConfig(**kwargs))
    except SchemaError as exc:
        print(exc, file=sys.stderr)
        return 1
    # Loopback, or every address (which includes loopback): one socket is enough.
    if args.host in (LOOPBACK, "localhost", "0.0.0.0", "::"):  # noqa: S104 - compared, not bound
        uvicorn.run(app, host=args.host, port=args.port, log_level="info")
        return 0
    sockets = [_socket(args.host, args.port), _socket(LOOPBACK, args.port)]
    uvicorn.Server(uvicorn.Config(app, log_level="info")).run(sockets=sockets)
    return 0


if __name__ == "__main__":
    sys.exit(main())
