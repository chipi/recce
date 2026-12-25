"""Self-made TLS identities, and clients that trust them by public key (Studio and server).

The pin is the SHA-256 of the certificate's SubjectPublicKeyInfo, base64, written
`sha256/<base64>`. The key outlives any one certificate, so a certificate reissued for a new
address set keeps the pin and nothing pairs again.
"""

import base64
import binascii
import hashlib
import ipaddress
import logging
import os
import socket
import ssl
import threading
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from cryptography import x509
from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

log = logging.getLogger("recon.service")
# iOS refuses a TLS server certificate valid for more than 825 days, pinned or not; 397 stays
# under the 398 browsers allow. The pin covers the key, so a reissue keeps it.
VALID_DAYS = 397
RENEW_BEFORE_DAYS = 30
PROBE_TIMEOUT_S = 5.0


@dataclass(frozen=True)
class TlsIdentity:
    cert_path: Path
    key_path: Path
    pin: str  # "sha256/<base64 SPKI>"


def spki_pin(public_key) -> str:
    der = public_key.public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    return "sha256/" + base64.b64encode(hashlib.sha256(der).digest()).decode()


def cert_pin(cert: x509.Certificate) -> str:
    return spki_pin(cert.public_key())


def cert_file_pin(path: Path) -> str:
    return cert_pin(x509.load_pem_x509_certificate(path.read_bytes()))


def normal_pin(text: str) -> str:
    """`sha256/<base64>` from that form or curl's `sha256//<base64>`; ValueError otherwise."""
    value = text.strip()
    # 44 is a SHA-256 in base64, which may itself begin with a slash.
    if value.startswith("sha256//") and len(value) == len("sha256//") + 44:
        value = "sha256/" + value.removeprefix("sha256//")
    kind, _, digest = value.partition("/")
    try:
        if kind != "sha256" or len(base64.b64decode(digest, validate=True)) != 32:
            raise ValueError
    except (binascii.Error, ValueError):
        raise ValueError("a certificate pin is sha256/<base64 of 32 bytes>") from None
    return value


def san_set(hosts: list[str]) -> set[str]:
    """Hosts as SAN entries, normalised: 'ip:<addr>' or 'dns:<name>'; localhost is always in."""
    out = {"dns:localhost", "ip:127.0.0.1", "ip:::1"}
    for host in hosts:
        try:
            out.add(f"ip:{ipaddress.ip_address(host)}")
        except ValueError:
            out.add(f"dns:{host.lower()}")
    return out


def cert_sans(cert: x509.Certificate) -> set[str]:
    try:
        ext = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    except x509.ExtensionNotFound:
        return set()
    return {f"dns:{n.lower()}" for n in ext.get_values_for_type(x509.DNSName)} | {
        f"ip:{ip}" for ip in ext.get_values_for_type(x509.IPAddress)
    }


def _load_or_make_key(key_path: Path) -> ec.EllipticCurvePrivateKey:
    if key_path.exists():
        try:
            key = serialization.load_pem_private_key(key_path.read_bytes(), password=None)
        except (ValueError, TypeError, UnsupportedAlgorithm):
            key = None
        if isinstance(key, ec.EllipticCurvePrivateKey):
            os.chmod(key_path, 0o600)
            return key
        log.warning("replacing %s: it is not a readable EC key, so the pin changes", key_path)
    key = ec.generate_private_key(ec.SECP256R1())
    pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    tmp = key_path.with_suffix(".tmp")
    tmp.unlink(missing_ok=True)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(pem)
        fh.flush()
        os.fsync(fh.fileno())
    tmp.replace(key_path)
    return key


def _make_cert(key, sans: set[str], common_name: str) -> x509.Certificate:
    names: list[x509.GeneralName] = []
    for entry in sorted(sans):
        kind, _, value = entry.partition(":")
        names.append(
            x509.IPAddress(ipaddress.ip_address(value)) if kind == "ip" else x509.DNSName(value)
        )
    now = datetime.now(UTC)
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, common_name[:64])])
    return (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=VALID_DAYS))
        .add_extension(x509.SubjectAlternativeName(names), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .sign(key, hashes.SHA256())
    )


def load_or_create(
    state_dir: Path, hosts: list[str], common_name: str = "Recce Studio"
) -> TlsIdentity:
    """Reuse the certificate in `state_dir` while it covers `hosts`; reissue it otherwise.

    The key is created once (mode 0600) and kept through every reissue.
    """
    state_dir.mkdir(parents=True, exist_ok=True)
    key_path, cert_path = state_dir / "key.pem", state_dir / "cert.pem"
    key = _load_or_make_key(key_path)
    want = san_set(hosts)
    cert: x509.Certificate | None = None
    if cert_path.is_file():
        try:
            cert = x509.load_pem_x509_certificate(cert_path.read_bytes())
        except ValueError:
            cert = None
    renew_at = datetime.now(UTC) + timedelta(days=RENEW_BEFORE_DAYS)
    if (
        cert is None
        or cert_pin(cert) != spki_pin(key.public_key())
        or cert_sans(cert) != want
        or cert.not_valid_after_utc < renew_at
        or (cert.not_valid_after_utc - cert.not_valid_before_utc).days > VALID_DAYS + 1
    ):
        cert = _make_cert(key, want, common_name)
        tmp = cert_path.with_suffix(".tmp")
        tmp.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
        tmp.replace(cert_path)
    return TlsIdentity(cert_path, key_path, cert_pin(cert))


# Clients ------------------------------------------------------------------------------------

WRONG_KEY = (
    "the certificate at this address is not the pinned one: nothing was sent. If the server's key"
    " was replaced, pair or link again with the pin it prints"
)


class ServerIsTlsError(httpx.ConnectError):
    """A plain-HTTP address that now answers TLS."""


class _PinnedSocket(ssl.SSLSocket):
    def do_handshake(self, *args, **kwargs) -> None:
        super().do_handshake(*args, **kwargs)
        # Here, so that no byte of a request is written before the key is known to be the pinned
        # one. The handshake itself proves the peer holds that certificate's private key.
        der = self.getpeercert(binary_form=True)
        try:
            found = cert_pin(x509.load_der_x509_certificate(der)) if der else None
        except (ValueError, UnsupportedAlgorithm):
            found = None
        if found != self.context.pin:
            raise ssl.SSLCertVerificationError(WRONG_KEY)


class _PinnedContext(ssl.SSLContext):
    sslsocket_class = _PinnedSocket
    # The buffered form would skip the check above; it fails instead.
    sslobject_class = None

    def __new__(cls, pin: str):
        return super().__new__(cls, ssl.PROTOCOL_TLS_CLIENT)

    def __init__(self, pin: str) -> None:
        self.pin = pin
        self.minimum_version = ssl.TLSVersion.TLSv1_2
        # A self-made certificate has no authority to check and may be reached by any name: the
        # pin check in `_PinnedSocket` stands in for both.
        self.check_hostname = False
        self.verify_mode = ssl.CERT_NONE


def speaks_tls(host: str, port: int) -> bool:
    """Whether a TLS handshake completes there. Nothing is sent over it."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    try:
        with (
            socket.create_connection((host, port), timeout=PROBE_TIMEOUT_S) as raw,
            context.wrap_socket(raw),
        ):
            return True
    except OSError:
        return False


class _PinnedClient(httpx.Client):
    def send(self, request: httpx.Request, **kwargs) -> httpx.Response:
        if request.url.scheme != "https":
            raise httpx.UnsupportedProtocol("a pinned client speaks only https", request=request)
        return super().send(request, **kwargs)


# Plain-HTTP addresses found to speak TLS. Kept for the process, not the client: callers make a
# client per call.
_turned: set[tuple[str, int]] = set()
_turned_lock = threading.Lock()


def _where(url: str) -> tuple[str, int]:
    parts = urlsplit(url)
    return (parts.hostname or ""), parts.port or 80


def forget_turned(server: str) -> None:
    """A link was made anew: its address is asked again."""
    with _turned_lock:
        _turned.discard(_where(server))


class _PlainClient(httpx.Client):
    """For an `http://` address. Before anything that carries a credential or a body, the address
    is asked for its health without either; one that answers as TLS gets nothing more."""

    def send(self, request: httpx.Request, **kwargs) -> httpx.Response:
        url = request.url
        if url.scheme != "http":
            return super().send(request, **kwargs)
        where = (url.host, url.port or 80)
        said = (
            f"{url.host}:{where[1]} serves TLS now: pair or link again with its https address and"
            " the pin it prints"
        )
        with _turned_lock:
            if where in _turned:
                raise ServerIsTlsError(said, request=request)

        def turned(cause: Exception | None) -> ServerIsTlsError:
            with _turned_lock:
                _turned.add(where)
            error = ServerIsTlsError(said, request=request)
            error.__cause__ = cause
            return error

        anonymous = (
            request.method in ("GET", "HEAD")
            and "authorization" not in request.headers
            and not url.query
        )
        if not anonymous:
            self._ask_first(request, where, turned)
        try:
            return super().send(request, **kwargs)
        except (httpx.ConnectError, httpx.ConnectTimeout):
            raise
        except httpx.TransportError as exc:
            if not speaks_tls(*where):
                raise
            raise turned(exc) from exc

    def _ask_first(self, request: httpx.Request, where: tuple[str, int], turned) -> None:
        # Every time, not once: a server may turn to TLS between two calls.
        health = request.url.copy_with(path="/server/v1/health", query=None)
        probe = httpx.Request("GET", health, extensions=request.extensions)
        try:
            answer = super().send(probe)
        except httpx.ConnectTimeout:
            raise
        except httpx.TransportError as exc:
            if speaks_tls(*where):
                raise turned(exc) from exc
            # Nothing of the request was sent, so it is safe to try again.
            raise httpx.ConnectError(str(exc), request=request) from exc
        # A proxy says "plain HTTP sent to an HTTPS port" with a 400.
        if answer.status_code == 400 and speaks_tls(*where):
            raise turned(None)


def server_client(server: str, pin: str = "", **kwargs) -> httpx.Client:
    """The client for a Recce server at `server`: by its pin when there is one, else as any
    client (an `https://` address then needs a certificate a public authority signed)."""
    scheme = urlsplit(server).scheme.lower()
    if pin:
        if scheme != "https":
            raise ValueError("a certificate pin needs an https:// address")
        return _PinnedClient(verify=_PinnedContext(normal_pin(pin)), **kwargs)
    if scheme == "http":
        return _PlainClient(**kwargs)
    return httpx.Client(**kwargs)


def normal_server(url: str) -> str:
    """scheme://host[:port][/path]: scheme and host lower-cased, a default port left out."""
    parts = urlsplit(url.strip().rstrip("/"))
    scheme, netloc = parts.scheme.lower(), parts.netloc.lower()
    netloc = netloc.removesuffix({"http": ":80", "https": ":443"}.get(scheme, ""))
    return f"{scheme}://{netloc}{parts.path}"


def same_server(recorded: str, current: str) -> bool:
    """Whether `current` is the server `recorded` names: the same address, or that address now
    over https. Never the other way round: nothing is downgraded to plain HTTP."""
    a, b = urlsplit(normal_server(recorded)), urlsplit(normal_server(current))
    if a == b:
        return True
    return b.scheme == "https" and (a.netloc, a.path) == (b.netloc, b.path)
