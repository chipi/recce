"""A certificate of the person's own (`--tls-cert`, `--tls-key`, `--public-name`).

The phone pins the key, not the certificate, so a renewal that keeps the key needs no new pairing.
A renewed file is read at the next connection. One that fails a check, or has another key, is not
taken: the certificate loaded before stays, since a new key would lock every paired phone out.
"""

from __future__ import annotations

import contextlib
import ipaddress
import logging
import ssl
import stat
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

from cryptography import x509
from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from recon.service.phone_address import Address
from recon.service.tls import TlsIdentity, spki_pin

log = logging.getLogger("recon.service")

WARN_DAYS = 21
KEY_HINT = "certbot makes one with --key-type ecdsa --elliptic-curve secp256r1"


class OwnCertificateError(Exception):
    """Why the certificate cannot be used, in one sentence."""


def parse_public_name(text: str) -> tuple[str, int | None]:
    """`host` or `host:port`, an IPv6 address in brackets."""
    bad = OwnCertificateError(
        "--public-name is a name, or name:port, without https:// or a path (an IPv6 address goes "
        "in brackets)."
    )
    text = text.strip()
    if not text or "/" in text or "@" in text or any(c.isspace() for c in text):
        raise bad
    try:
        parts = urlsplit("//" + text)
        host, port = parts.hostname, parts.port
    except ValueError:
        raise bad from None
    host = (host or "").rstrip(".")
    if not host or port == 0 or "?" in text or "#" in text:
        raise bad
    return host, port


def covers(cert: x509.Certificate, host: str) -> bool:
    """Whether the certificate's subject alternative names include `host`. A `*.` name stands for
    exactly one label."""
    try:
        names = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    except x509.ExtensionNotFound:
        return False
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        return address in names.get_values_for_type(x509.IPAddress)
    host = host.lower().rstrip(".")
    _, _, parent = host.partition(".")
    wanted = {host, f"*.{parent}"} if "." in parent else {host}
    return any(n.lower().rstrip(".") in wanted for n in names.get_values_for_type(x509.DNSName))


def _read(path: Path, what: str) -> bytes:
    try:
        return path.read_bytes()
    except OSError as exc:
        raise OwnCertificateError(f"The {what} {path} cannot be read ({exc.strerror}).") from None


def _load(cert_path: Path, key_path: Path, host: str) -> tuple[x509.Certificate, ssl.SSLContext]:
    """The leaf and a server context holding the chain, once every check has passed."""
    chain, pem = _read(cert_path, "certificate"), _read(key_path, "key")
    try:
        leaf = x509.load_pem_x509_certificates(chain)[0]
    except ValueError:
        raise OwnCertificateError(f"{cert_path} is not a PEM certificate.") from None
    try:
        key = serialization.load_pem_private_key(pem, password=None)
    except TypeError:
        raise OwnCertificateError(
            f"The key {key_path} is protected by a password, which the Studio cannot enter."
        ) from None
    except (ValueError, UnsupportedAlgorithm):
        raise OwnCertificateError(f"{key_path} is not a PEM private key.") from None
    if not (isinstance(key, ec.EllipticCurvePrivateKey) and isinstance(key.curve, ec.SECP256R1)):
        raise OwnCertificateError(
            f"The key {key_path} is not ECDSA P-256, the only kind the iPhone app can check "
            f"({KEY_HINT})."
        )
    if spki_pin(leaf.public_key()) != spki_pin(key.public_key()):
        raise OwnCertificateError(f"The certificate {cert_path} does not belong to {key_path}.")
    if not covers(leaf, host):
        raise OwnCertificateError(f"The certificate {cert_path} does not cover the name {host}.")
    if leaf.not_valid_after_utc <= datetime.now(UTC):
        raise OwnCertificateError(
            f"The certificate {cert_path} expired on {leaf.not_valid_after_utc:%Y-%m-%d}."
        )
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    try:
        context.load_cert_chain(cert_path, key_path)
        served = _served(context)
    except (ssl.SSLError, OSError):
        raise OwnCertificateError(f"{cert_path} and {key_path} cannot be loaded.") from None
    # The context read the files again: what it serves is what was checked, or it is not taken.
    if served != leaf.public_bytes(serialization.Encoding.DER):
        raise OwnCertificateError(f"{cert_path} and {key_path} changed while they were read.")
    return leaf, context


def _served(context: ssl.SSLContext) -> bytes:
    """The certificate a server with this context presents, from a handshake held in memory."""
    client = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    client.check_hostname = False
    client.verify_mode = ssl.CERT_NONE  # nothing is trusted here: the bytes are compared
    to_client, to_server = ssl.MemoryBIO(), ssl.MemoryBIO()
    from_client, from_server = ssl.MemoryBIO(), ssl.MemoryBIO()
    server = context.wrap_bio(to_server, from_server, server_side=True)
    peer = client.wrap_bio(to_client, from_client)
    for _ in range(10):
        for side in (peer, server):
            with contextlib.suppress(ssl.SSLWantReadError):
                side.do_handshake()
        to_server.write(from_client.read())
        to_client.write(from_server.read())
    return peer.getpeercert(binary_form=True) or b""


class OwnCertificate:
    def __init__(self, cert_path: Path, key_path: Path, host: str, port: int) -> None:
        self.cert_path, self.key_path = Path(cert_path), Path(key_path)
        self.host, self.port = host, port
        self._lock = threading.Lock()
        self._seen = self._stamp()
        self._leaf, self._context = _load(self.cert_path, self.key_path, host)
        self._problem: str | None = None
        self.pin = spki_pin(self._leaf.public_key())
        self.identity = TlsIdentity(self.cert_path, self.key_path, self.pin)

    def _stamp(self) -> tuple:
        found = []
        for path in (self.cert_path, self.key_path):
            try:
                st = path.stat()  # follows certbot's `live/` links
            except OSError:
                found.append(None)
            else:
                found.append((st.st_mtime_ns, st.st_size, st.st_ino))
        return tuple(found)

    def refresh(self) -> None:
        """Takes the files' new content when they changed and it passes every check."""
        with self._lock:
            stamp = self._stamp()
            if stamp == self._seen:
                return
            self._seen = stamp
            try:
                leaf, context = _load(self.cert_path, self.key_path, self.host)
                if spki_pin(leaf.public_key()) != self.pin:
                    raise OwnCertificateError(
                        "The new certificate has another key, so paired phones would refuse it: "
                        "restart the Studio to use it, then pair each phone again."
                    )
            except OwnCertificateError as exc:
                self._problem = f"The changed certificate is not used. {exc}"
                log.warning("%s", self._problem)
                return
            self._leaf, self._context, self._problem = leaf, context, None
            log.info("the renewed certificate %s is in use", self.cert_path)

    def server_context(self) -> ssl.SSLContext:
        """The listener's context; each new connection gets the certificate as it is now."""
        outer = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        outer.load_cert_chain(self.cert_path, self.key_path)

        def pick(connection, _name, _context) -> None:  # called with or without SNI
            self.refresh()
            connection.context = self._context

        outer.sni_callback = pick
        return outer

    def public(self) -> Address:
        """The public name as the pairing page says it. Whether the iPhone trusts the issuer
        cannot be checked from here, so it is not claimed."""
        leaf = self._leaf
        works = False
        if leaf.not_valid_after_utc <= datetime.now(UTC):
            reason = "Your certificate has expired; renew it."
        elif leaf.issuer == leaf.subject:
            reason = (
                "Your certificate is signed by itself, so the iPhone refuses it under this name "
                "unless you installed it there as trusted."
            )
        else:
            works = True
            reason = (
                f"Your certificate, issued by {_issuer(leaf)}. The iPhone must trust that "
                "authority, as it does a public one such as Let's Encrypt."
            )
        return Address(self.host, "public name", works, reason)

    def warnings(self) -> list[str]:
        self.refresh()
        said = [self._problem] if self._problem else []
        ends = self._leaf.not_valid_after_utc
        if ends <= datetime.now(UTC):
            said.append(f"The certificate for {self.host} expired on {ends:%Y-%m-%d}: renew it.")
        elif ends <= datetime.now(UTC) + timedelta(days=WARN_DAYS):
            said.append(f"The certificate for {self.host} expires on {ends:%Y-%m-%d}: renew it.")
        return said

    def key_warning(self) -> str | None:
        try:
            mode = stat.S_IMODE(self.key_path.stat().st_mode)
        except OSError:
            return None
        if mode & 0o077:
            return f"Other users of this computer can read {self.key_path}: chmod 600 it."
        return None


def _issuer(cert: x509.Certificate) -> str:
    for oid in (NameOID.ORGANIZATION_NAME, NameOID.COMMON_NAME):
        if found := cert.issuer.get_attributes_for_oid(oid):
            return str(found[0].value)
    return "an unnamed authority"
