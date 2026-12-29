"""`recon server --port 8711`, and `recon server pair-code` on the same machine.

The server speaks TLS with a certificate it makes in `<dir>/tls/` and prints the pin of at start.
A data folder that already has pairings and no certificate keeps plain HTTP, with a warning,
until `recon server tls --enable`; `--no-tls` keeps plain HTTP whatever the folder holds.

With `--host` other than loopback the server listens on that address and on 127.0.0.1 too, so a
pairing code can still be started only from the server's own machine (RFC-0020):
`recon server pair-code --port 8711` asks for one over loopback and prints it. The code pairs a
render node; `pair-code --studio` makes one for a Studio. `recon server cache --clear` makes the
server render again instead of reusing stored results. `recon server logins` lists the Studios' and
nodes' logins, and `logins revoke <id>` ends a Studio's. `recon server scrub` names the stored
blobs that no longer hash to their name; with `--delete` they are removed, and the next job that
needs one uploads it again.

On a machine of its own (scripts/install-server.sh): `recon server install` writes the service,
`status` says what it holds, `update --from <Studio or server>` moves it to that source's build,
`uninstall` removes the service and the program and keeps the data folder.
"""

from __future__ import annotations

import argparse
import re
import secrets
import socket
import sqlite3
import sys
import time
from contextlib import closing
from datetime import datetime
from pathlib import Path

import httpx
import uvicorn

from ..stages import STAGES
from ..tlspin import TlsIdentity, cert_file_pin, load_or_create, server_client
from . import addresses, logs, service, status, update, upgrade
from .access import OWNER_HEADER, OWNER_KEY
from .app import create_app
from .config import ServerConfig
from .coordinator import SCHEMA_VERSION, Coordinator, LoginError, SchemaError
from .members import OWNER
from .store import BlobStore

LOOPBACK = "127.0.0.1"
KEEP_ALIVE_S = 75
_UPGRADE_CODE_S = 30 * 60  # for the code `tls --enable` leaves for after the restart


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


def _keep_private(root: Path) -> None:
    """The data folder holds the key, the pairings' hashes and members' photographs."""
    if not root.exists():
        root.mkdir(parents=True, mode=0o700)
        root.chmod(0o700)
    elif root.stat().st_mode & 0o077:
        try:
            root.chmod(0o700)
        except OSError as exc:
            print(f"recce-server: warning: {root} is readable by others: {exc}", file=sys.stderr)
        else:
            print(f"recce-server: {root} was readable by others: its mode is now 0700", flush=True)


def _served(root: Path) -> str:
    """What the server of this folder last served. A folder from before that was recorded is taken
    by its certificate, so that updating a server already on TLS ends nobody's login."""
    db = root / "server.sqlite"
    if db.is_file():
        with closing(sqlite3.connect(db)) as con:
            if con.execute("SELECT 1 FROM sqlite_master WHERE name='meta'").fetchone():
                if row := con.execute("SELECT value FROM meta WHERE key='served'").fetchone():
                    return row[0]
    return "https" if (root / "tls" / "cert.pem").is_file() else "http"


def _retire_plain_logins(coord: Coordinator) -> None:
    """Every token there is was sent in the clear at least once, or may have been: all end, and
    the owner's Studio pairs again with the code printed here."""
    if not (retired := coord.retire_all_logins()):
        return
    code = f"{secrets.randbelow(10**6):06d}"
    coord.keep_pairing_code(code, "studio", _UPGRADE_CODE_S)
    print(
        f"retired {retired} logins: every node, Studio and member's Studio has to pair or join"
        " again (members: Members → New invitation for this member…)"
    )
    print(
        f"for your own Studio, once it serves TLS: pairing code {code} (once, within"
        f" {_UPGRADE_CODE_S // 60} min; later: `recon server pair-code --studio`)"
    )


def tls(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="recon server tls")
    p.add_argument("--enable", action="store_true", help="make the certificate; restart to use")
    p.add_argument("--host", default=LOOPBACK, help="the address the server listens on")
    p.add_argument("--dir", type=Path, help="server data dir (default $RECCE_SERVER_DIR)")
    args = p.parse_args(argv)
    root = service.data_dir(args.dir)
    if args.enable:
        if not root.is_dir():
            print(f"no server data folder at {root}", file=sys.stderr)
            return 1
        was = _served(root)
        print(f"certificate pin: {_identity(root, args.host).pin}")
        if was == "https":
            print("it served TLS already: no login is touched")
            return 0
        if (root / "server.sqlite").is_file():
            _backup(root)
            coord = Coordinator(root / "server.sqlite", time.time)
            _retire_plain_logins(coord)
            # Still `http`: what pairs before the restart is in the clear too, and ends at it.
            coord.note_served(was)
        print("restart the server to serve TLS, then pair each node and link each Studio again")
        return 0
    cert = root / "tls" / "cert.pem"
    if not cert.is_file():
        print(f"no certificate in {root}: `recon server tls --enable` makes one", file=sys.stderr)
        return 1
    print(f"certificate pin: {cert_file_pin(cert)}")
    return 0


def _own(root: Path) -> dict[str, str]:
    """The server's secret, which its own user can read (access.OWNER_KEY)."""
    try:
        return {OWNER_HEADER: (root / OWNER_KEY).read_text().strip()}
    except OSError:
        return {}


def _start_code(port: int, root: Path, role: str) -> tuple[httpx.Response, str]:
    """A pairing code over loopback, and the pin when the server answered over TLS."""
    cert = root / "tls" / "cert.pem"
    path = f"{LOOPBACK}:{port}/server/v1/pairing/start"
    if cert.is_file():
        pin = cert_file_pin(cert)
        try:
            with server_client(f"https://{path}", pin, timeout=10) as client:
                return client.post(f"https://{path}", json={"role": role}, headers=_own(root)), pin
        except httpx.ConnectError:
            pass  # started with --no-tls; over loopback, and the request holds no secret
    with server_client(f"http://{path}", timeout=10) as client:
        return client.post(f"http://{path}", json={"role": role}, headers=_own(root)), ""


def pair_code(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="recon server pair-code")
    p.add_argument("--port", type=int, help="default: the installed server's, else 8711")
    p.add_argument("--studio", action="store_true", help="pair a Studio, not a render node")
    p.add_argument("--dir", type=Path, help="server data dir (default $RECCE_SERVER_DIR)")
    args = p.parse_args(argv)
    role = "studio" if args.studio else "node"
    installed = service.load()
    port = args.port or (installed.port if installed else 8711)
    try:
        r, pin = _start_code(port, service.data_dir(args.dir), role)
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
                f"on the node: recon agent pair https://<this server>:{port} {body['code']}"
                f" --pin {pin}"
            )
    return 0


def cache(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="recon server cache")
    p.add_argument(
        "--clear",
        action="store_true",
        required=True,
        help="stop reusing results and forget memory failures",
    )
    p.add_argument("--stage", choices=sorted(STAGES), help="of this stage only")
    p.add_argument("--dir", type=Path, help="server data dir (default $RECCE_SERVER_DIR)")
    args = p.parse_args(argv)
    db = service.data_dir(args.dir) / "server.sqlite"
    if not db.is_file():
        print(f"no server database at {db}", file=sys.stderr)
        return 1
    try:
        _backup(db.parent)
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
    blobs = service.data_dir(args.dir) / "blobs"
    if not blobs.is_dir():
        print(f"no blob store at {blobs}", file=sys.stderr)
        return 1
    found = 0
    for sha in BlobStore(blobs).scrub(args.delete):
        found += 1
        print(f"{sha} is damaged{': removed' if args.delete else ''}")
    print(f"{found} damaged blobs")
    return 1 if found and not args.delete else 0


def _backup(root: Path) -> None:
    if copy := upgrade.backup_before_upgrade(root):
        print(f"recce-server: the database is from an older build; copied to {copy}", flush=True)


def backup(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="recon server backup")
    p.add_argument("--dir", type=Path, help="server data dir (default: the installed one)")
    p.add_argument("--out", type=Path, help="where to put it (default: beside the data folder)")
    args = p.parse_args(argv)
    installed = service.load()
    root = args.dir or (Path(installed.dir) if installed else service.data_dir(None))
    if not (root / "server.sqlite").is_file():
        print(f"no server database in {root}", file=sys.stderr)
        return 1
    out = args.out or root.parent / f"{root.name}-backup-{time.strftime('%Y%m%d-%H%M%S')}"
    upgrade.backup(root, out)
    print(
        f"copied the database, settings and keys to {out} (photographs and results are not in"
        f" it).\nTo restore: stop the server, copy the files in {out} over those in {root},"
        " remove server.sqlite-wal and server.sqlite-shm there if they exist (they would undo the"
        " copy), and start it with the build they were made by."
    )
    return 0


def _where(p: argparse.ArgumentParser) -> None:
    p.add_argument("--host", help="the address to listen on (default 127.0.0.1)")
    p.add_argument("--port", type=int, help="default 8711")
    p.add_argument("--dir", type=Path, help="the data folder")


class _NotThisServerError(Exception):
    pass


def _local(port: int, root: Path, method: str, path: str) -> httpx.Response | None:
    """A request to the running server over loopback; None when none answers on the port."""
    cert = root / "tls" / "cert.pem"
    pins = [("https", cert_file_pin(cert))] if cert.is_file() else []
    for scheme, pin in [*pins, ("http", "")]:
        url = f"{scheme}://{LOOPBACK}:{port}/server/v1/local/{path}"
        try:
            with server_client(url, pin, timeout=10) as client:
                return client.request(method, url, headers=_own(root))
        except httpx.HTTPError:
            continue
    return None


def _running(port: int, root: Path) -> dict | None:
    """The logins as the server of `root` lists them; None when it is not the one running."""
    r = _local(port, root, "GET", "logins")
    if r is None:
        return None
    if r.status_code != 200:
        raise _NotThisServerError(
            f"the server on port {port} does not list logins (HTTP {r.status_code}): it is an older"
            " build (restart it on this one) or another program (--port)"
        )
    said = r.json()
    return said if said["folder"] == str(root.resolve()) else None


def _when(t: str | float | None) -> str:
    if t is None:
        return "-"
    at = datetime.fromisoformat(t) if isinstance(t, str) else datetime.fromtimestamp(t)
    return at.astimezone().strftime("%Y-%m-%d %H:%M")


def _table(logins_: list[dict], members: list[dict]) -> str:
    rows = [("ID", "NAME", "ROLE", "MEMBER", "CREATED", "LAST USED")]
    rows += [
        (
            x["login_id"],
            x["client_name"],
            x["role"],
            x["member_id"] or "-",
            _when(x["created_at"]),
            _when(x["last_used"]),
        )
        for x in logins_
    ]
    widths = [max(len(row[i]) for row in rows) for i in range(len(rows[0]))]
    lines = ["  ".join(v.ljust(w) for v, w in zip(row, widths, strict=True)) for row in rows]
    lines += [f"member {m['name']}: {m['logins']} login(s)" for m in members]
    return "\n".join(line.rstrip() for line in lines)


def _stored(db: Path) -> Coordinator | None:
    """The database itself, for a server that is stopped."""
    if not db.is_file():
        print(f"no server database at {db}", file=sys.stderr)
        return None
    _backup(db.parent)
    return Coordinator(db, time.time)


def _listing(coord: Coordinator) -> dict:
    counts = coord.login_counts()
    members = [
        {"name": m["name"], "logins": counts[m["member_id"]]}
        for m in coord.members()
        if m["member_id"] != OWNER and m["member_id"] in counts
    ]
    return {"logins": coord.logins(), "members": members}


def _revoke_stored(coord: Coordinator, login_id: str) -> str | None:
    """Why the login stays; None when it is removed."""
    try:
        return None if coord.remove_login(login_id) else "no such login"
    except LoginError as exc:
        return str(exc)


def _revoke_running(port: int, root: Path, login_id: str) -> str | None:
    if not re.fullmatch("[0-9a-f]+", login_id):  # it goes into the request's path
        return "no such login"
    r = _local(port, root, "DELETE", f"logins/{login_id}")
    if r is None:
        return "the server stopped answering: run the command again"
    return None if r.status_code == 200 else r.json().get("detail", r.text)


def logins(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="recon server logins")
    p.add_argument("action", nargs="?", choices=["revoke"])
    p.add_argument("login_id", nargs="?")
    p.add_argument("--port", type=int, help="default: the installed server's, else 8711")
    p.add_argument("--dir", type=Path, help="server data dir (default $RECCE_SERVER_DIR)")
    args = p.parse_args(argv)
    if bool(args.action) != bool(args.login_id):
        p.error("revoke takes a login id, as `recon server logins` shows it")
    root = service.data_dir(args.dir)
    installed = service.load()
    port = args.port or (installed.port if installed else 8711)
    try:
        said = _running(port, root)
    except _NotThisServerError as exc:
        print(exc, file=sys.stderr)
        return 1
    coord = None
    if said is None and (coord := _stored(root / "server.sqlite")) is None:
        return 1
    if not args.action:
        said = said or _listing(coord)
        print(_table(said["logins"], said["members"]))
        return 0
    if coord:
        refused = _revoke_stored(coord, args.login_id)
    else:
        refused = _revoke_running(port, root, args.login_id)
    if refused:
        print(f"not removed: {refused}", file=sys.stderr)
        return 1
    print(f"login {args.login_id} is removed")
    return 0


def check(argv: list[str]) -> int:
    """What the installer asks before it swaps the program: may this build run here?"""
    p = argparse.ArgumentParser(prog="recon server check")
    _where(p)
    args = p.parse_args(argv)
    service.preflight(service.resolve(args.host, args.port, args.dir), SCHEMA_VERSION)
    return 0


def _owner_code(s: service.Installed) -> str:
    r, _ = _start_code(s.port, Path(s.dir), "studio")
    if r.status_code != 200:
        return f"no pairing code: HTTP {r.status_code}; `recon server pair-code --studio`"
    body = r.json()
    return (
        f"pairing code {body['code']} (valid {body['expires_in_s']} s): in your Studio, type the"
        " address and this code under Settings → Recce servers → Link a server → Pairing code"
        " (a new one: `recon server pair-code --studio`)"
    )


def install(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="recon server install")
    _where(p)
    p.add_argument("--start", action="store_true", help="also start it now")
    p.add_argument("--node-source", default="", help="where a node takes its build from")
    p.add_argument("--node-source-pin", default="", help="that source's certificate pin")
    args = p.parse_args(argv)
    s = service.resolve(args.host, args.port, args.dir)
    told = service.preflight(s, SCHEMA_VERSION)
    root = Path(s.dir)
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    # A new folder gets its key and certificate now, so the pin can be told before the first start.
    tls_identity(root, s.host, False)
    print(f"service file: {service.write_service(s)}")
    service.save(s)
    for line in told:
        print(line)
    if not args.start:
        for cmd in service.start_commands():
            print(" ".join(cmd))
        print(service.guide(s, args.node_source, args.node_source_pin))
        return 0
    service.run_commands(service.start_commands())
    if not service.wait_until_serving(s):
        print(f"the server does not answer; see {root / 'server.log'}", file=sys.stderr)
        return 1
    print(service.guide(s, args.node_source, args.node_source_pin))
    print(_owner_code(s))
    return 0


def uninstall(argv: list[str]) -> int:
    argparse.ArgumentParser(prog="recon server uninstall").parse_args(argv)
    print(service.uninstall())
    return 0


def show_status(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="recon server status")
    p.add_argument("--dir", type=Path, help="server data dir (default: the installed one)")
    args = p.parse_args(argv)
    print(status.report(service.data_dir(args.dir), service.load()))
    return 0


def do_update(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="recon server update")
    p.add_argument("--from", dest="source", required=True, help="a Studio or Recce server's URL")
    p.add_argument("--pin", default="", help="that source's certificate pin, sha256/...")
    p.add_argument(
        "--insecure", action="store_true", help="take the build over plain HTTP, unprotected"
    )
    args = p.parse_args(argv)
    print(update.update(args.source, args.pin, args.insecure))
    return 0


COMMANDS = {
    "pair-code": pair_code,
    "tls": tls,
    "cache": cache,
    "logins": logins,
    "scrub": scrub,
    "check": check,
    "install": install,
    "uninstall": uninstall,
    "status": show_status,
    "update": do_update,
    "backup": backup,
}


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] in COMMANDS:
        try:
            return COMMANDS[argv[0]](argv[1:])
        except (service.InstallError, SchemaError) as exc:
            print(exc, file=sys.stderr)
            return 1
    p = argparse.ArgumentParser(prog="recon server")
    p.add_argument("--host", default=LOOPBACK)
    p.add_argument("--port", type=int, default=8711)
    p.add_argument("--dir", type=Path, help="server data dir (default $RECCE_SERVER_DIR)")
    p.add_argument("--bundles", type=Path, help="the gateway's bundle dir")
    p.add_argument("--share-base-url", help="a separate share gateway's address")
    p.add_argument(
        "--public-url", help="the address share links start with (default: as the server is asked)"
    )
    p.add_argument(
        "--no-scores",
        action="store_true",
        help="give each task to the node that asks first, not the one that would finish it first",
    )
    p.add_argument(
        "--guided-wait-s",
        type=float,
        default=300.0,
        help="how long a model waits for an unreachable node that could match guided (default 300)",
    )
    p.add_argument("--no-tls", action="store_true", help="plain HTTP: no pin, no invitations")
    p.add_argument(
        "--forwarded-allow-ips",
        help="the addresses of reverse proxies whose X-Forwarded-For is believed, comma-separated"
        " (default: uvicorn's, this machine only)",
    )
    args = p.parse_args(argv)
    kwargs = {"bundles_dir": args.bundles, "share_base_url": args.share_base_url}
    root = service.data_dir(args.dir)
    kwargs["root"] = root
    if args.public_url:
        kwargs["public_url"] = addresses.normal(args.public_url)
        if kwargs["public_url"] is None:
            p.error("--public-url is an address like https://recce.example.org")
    kwargs["score_nodes"] = not args.no_scores
    kwargs["guided_wait_s"] = args.guided_wait_s
    ssl_files: dict = {}
    try:
        _keep_private(root)
        _backup(root)
        was = _served(root)
        identity = tls_identity(root, args.host, args.no_tls)
        coord = Coordinator(root / "server.sqlite", time.time)
        if was == "http" and identity:
            _retire_plain_logins(coord)
        coord.note_served("https" if identity else "http")
        if identity:
            kwargs |= {"tls_cert": identity.cert_path, "tls_key": identity.key_path}
            ssl_files = {
                "ssl_certfile": str(identity.cert_path),
                "ssl_keyfile": str(identity.key_path),
            }
            print(f"recce-server certificate pin: {identity.pin}", flush=True)
        logs.setup(root)
        app = create_app(ServerConfig(**kwargs))
    except SchemaError as exc:
        print(exc, file=sys.stderr)
        return 1
    # Longer than a client keeps an idle connection (httpx: 5 s, uvicorn's own limit too): at the
    # same limit a node sends on one the server is closing, and takes the server for gone.
    options = {"forwarded_allow_ips": args.forwarded_allow_ips, "timeout_keep_alive": KEEP_ALIVE_S}
    # Loopback, or every address (which includes loopback): one socket is enough.
    if args.host in (LOOPBACK, "localhost", "0.0.0.0", "::"):  # noqa: S104 - compared, not bound
        uvicorn.run(app, host=args.host, port=args.port, log_level="info", **options, **ssl_files)
        return 0
    sockets = [_socket(args.host, args.port), _socket(LOOPBACK, args.port)]
    config = uvicorn.Config(app, log_level="info", **options, **ssl_files)
    uvicorn.Server(config).run(sockets=sockets)
    return 0


if __name__ == "__main__":
    sys.exit(main())
