"""`recon server --port 8711`, and `recon server pair-code` on the same machine.

The server speaks TLS with a certificate it makes in `<dir>/tls/` and prints the pin of at start.
A data folder that already has pairings and no certificate keeps plain HTTP, with a warning,
until `recon server tls --enable`; `--no-tls` keeps plain HTTP whatever the folder holds.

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
import sqlite3
import sys
import time
from pathlib import Path

import httpx
import uvicorn

from ..stages import STAGES
from ..tlspin import TlsIdentity, cert_file_pin, load_or_create, server_client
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


def _has_pairings(root: Path) -> bool:
    db = root / "server.sqlite"
    if not db.is_file():
        return False
    con = sqlite3.connect(db)
    try:
        if not con.execute("SELECT 1 FROM sqlite_master WHERE name='tokens'").fetchone():
            return False
        return con.execute("SELECT 1 FROM tokens LIMIT 1").fetchone() is not None
    finally:
        con.close()


def _identity(root: Path, host: str) -> TlsIdentity:
    # Here, not at the top: recon.service imports the whole Studio.
    from ..service.network import plan_addresses

    listening, _ = plan_addresses(host)
    return load_or_create(root / "tls", [*listening, socket.gethostname()], "Recce server")


def tls_identity(root: Path, host: str, no_tls: bool) -> TlsIdentity | None:
    """What the server serves TLS with; None for plain HTTP. A folder with pairings and no
    certificate stays plain: turning TLS on would cut off every node and Studio."""
    if no_tls:
        return None
    if not (root / "tls").is_dir() and _has_pairings(root):
        print(
            "recce-server: warning: serving plain HTTP, as before: this data folder has pairings"
            " and no certificate. Turn TLS on with `recon server tls --enable`"
            f" --dir {root}, restart, then pair each node and link each Studio again.",
            file=sys.stderr,
            flush=True,
        )
        return None
    return _identity(root, host)


def tls(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="recon server tls")
    p.add_argument("--enable", action="store_true", help="make the certificate; restart to use")
    p.add_argument("--host", default=LOOPBACK, help="the address the server listens on")
    p.add_argument("--dir", type=Path, help="server data dir (default $RECCE_SERVER_DIR)")
    args = p.parse_args(argv)
    root = args.dir or default_server_dir()
    if args.enable:
        if not root.is_dir():
            print(f"no server data folder at {root}", file=sys.stderr)
            return 1
        print(f"certificate pin: {_identity(root, args.host).pin}")
        print("restart the server to serve TLS, then pair each node and link each Studio again")
        return 0
    cert = root / "tls" / "cert.pem"
    if not cert.is_file():
        print(f"no certificate in {root}: `recon server tls --enable` makes one", file=sys.stderr)
        return 1
    print(f"certificate pin: {cert_file_pin(cert)}")
    return 0


def _start_code(port: int, root: Path, role: str) -> tuple[httpx.Response, str]:
    """A pairing code over loopback, and the pin when the server answered over TLS."""
    cert = root / "tls" / "cert.pem"
    path = f"{LOOPBACK}:{port}/server/v1/pairing/start"
    if cert.is_file():
        pin = cert_file_pin(cert)
        try:
            with server_client(f"https://{path}", pin, timeout=10) as client:
                return client.post(f"https://{path}", json={"role": role}), pin
        except httpx.ConnectError:
            pass  # started with --no-tls; over loopback, and the request holds no secret
    with server_client(f"http://{path}", timeout=10) as client:
        return client.post(f"http://{path}", json={"role": role}), ""


def pair_code(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="recon server pair-code")
    p.add_argument("--port", type=int, default=8711)
    p.add_argument("--studio", action="store_true", help="pair a Studio, not a render node")
    p.add_argument("--dir", type=Path, help="server data dir (default $RECCE_SERVER_DIR)")
    args = p.parse_args(argv)
    role = "studio" if args.studio else "node"
    try:
        r, pin = _start_code(args.port, args.dir or default_server_dir(), role)
    except httpx.HTTPError as exc:
        print(f"the server does not answer: {exc} (its data folder: --dir)", file=sys.stderr)
        return 1
    if r.status_code != 200:
        print(f"the server refused: HTTP {r.status_code} {r.text}", file=sys.stderr)
        return 1
    body = r.json()
    print(f"pairing code {body['code']} (valid {body['expires_in_s']} s)")
    if pin:
        print(f"certificate pin: {pin}")
        if not args.studio:
            print(
                f"on the node: recon agent pair https://<this server>:{args.port} {body['code']}"
                f" --pin {pin}"
            )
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
    if argv and argv[0] == "tls":
        return tls(argv[1:])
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
    p.add_argument("--no-tls", action="store_true", help="plain HTTP: no pin, no invitations")
    args = p.parse_args(argv)
    kwargs = {"bundles_dir": args.bundles, "share_base_url": args.share_base_url}
    root = args.dir or default_server_dir()
    kwargs["root"] = root
    ssl_files: dict = {}
    try:
        identity = tls_identity(root, args.host, args.no_tls)
        if identity:
            kwargs |= {"tls_cert": identity.cert_path, "tls_key": identity.key_path}
            ssl_files = {
                "ssl_certfile": str(identity.cert_path),
                "ssl_keyfile": str(identity.key_path),
            }
            print(f"recce-server certificate pin: {identity.pin}", flush=True)
        app = create_app(ServerConfig(**kwargs))
    except SchemaError as exc:
        print(exc, file=sys.stderr)
        return 1
    # Loopback, or every address (which includes loopback): one socket is enough.
    if args.host in (LOOPBACK, "localhost", "0.0.0.0", "::"):  # noqa: S104 - compared, not bound
        uvicorn.run(app, host=args.host, port=args.port, log_level="info", **ssl_files)
        return 0
    sockets = [_socket(args.host, args.port), _socket(LOOPBACK, args.port)]
    uvicorn.Server(uvicorn.Config(app, log_level="info", **ssl_files)).run(sockets=sockets)
    return 0


if __name__ == "__main__":
    sys.exit(main())
