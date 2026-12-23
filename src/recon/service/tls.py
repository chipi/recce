"""The Studio's TLS identity: a self-signed certificate the phone pins by its public key.

The pin is the SHA-256 of the certificate's SubjectPublicKeyInfo, base64, written
`sha256/<base64>`. The key outlives any one certificate, so a certificate reissued for a new
address set keeps the pin and no phone pairs again.
"""

import base64
import hashlib
import ipaddress
import logging
import os
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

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
