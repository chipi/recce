"""The addresses a phone can reach the Studio on, in the order it should try them."""

import ipaddress
import json
import shutil
import socket
import subprocess
from dataclasses import dataclass
from pathlib import Path

SYS_NET = Path("/sys/class/net")
BRIDGE_PREFIXES = ("docker", "br-", "veth", "virbr", "cni", "flannel", "podman", "lxcbr", "lxdbr")
TAILSCALE_APP = "/Applications/Tailscale.app/Contents/MacOS/Tailscale"
LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "::1")


@dataclass(frozen=True)
class Interface:
    name: str
    ip: str


def is_loopback_host(host: str) -> bool:
    return host in LOOPBACK_HOSTS


def is_bridge_name(name: str, sys_net: Path = SYS_NET) -> bool:
    """A container or virtual-machine bridge, by name or by the kernel's own marker."""
    return name.startswith(BRIDGE_PREFIXES) or (sys_net / name / "bridge").is_dir()


def looks_like_bridge_ip(ip: str) -> bool:
    """Without an interface name: a docker or libvirt host address is the network's `.1`."""
    parts = ip.split(".")
    if len(parts) != 4 or parts[3] != "1":
        return False
    return parts[:2] == ["192", "168"] or (parts[0] == "172" and 17 <= int(parts[1]) <= 31)


def _linux_interfaces() -> list[Interface]:
    import fcntl
    import struct

    found = []
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        for _, name in socket.if_nameindex():
            try:
                packed = fcntl.ioctl(s.fileno(), 0x8915, struct.pack("256s", name.encode()[:15]))
            except OSError:  # SIOCGIFADDR: the interface has no IPv4 address
                continue
            found.append(Interface(name, socket.inet_ntoa(packed[20:24])))
    return found


def list_interfaces() -> list[Interface]:
    """Named IPv4 interfaces on Linux; an empty list elsewhere, where names are unknown."""
    if not SYS_NET.is_dir():
        return []
    try:
        return _linux_interfaces()
    except (ImportError, OSError):
        return []


def _guess_ips() -> list[str]:
    found: list[str] = []
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))  # no packet is sent; this picks the outbound interface
            found.append(s.getsockname()[0])
    except OSError:
        pass
    try:
        found += [i[4][0] for i in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)]
    except OSError:
        pass
    return found


def tailscale_name(timeout_s: float = 2.0) -> str | None:
    """This machine's MagicDNS name, or None when Tailscale is absent, down or slow."""
    binary = shutil.which("tailscale") or (TAILSCALE_APP if Path(TAILSCALE_APP).exists() else None)
    if not binary:
        return None
    try:
        out = subprocess.run(  # noqa: S603 - a fixed argument list, no shell
            [binary, "status", "--json"],
            capture_output=True,
            text=True,
            timeout=timeout_s,
            check=True,
        ).stdout
        name = json.loads(out)["Self"]["DNSName"].rstrip(".")
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, AttributeError):
        return None
    return name or None


def _rank(ip: str) -> int:
    addr = ipaddress.ip_address(ip)
    return 0 if addr.is_private and not addr.is_link_local else 1


def phone_hosts(
    bind_host: str,
    interfaces: list[Interface] | None = None,
    magic_dns: str | None = None,
    guessed_ips: list[str] | None = None,
) -> list[str]:
    """Hosts for the phone: the MagicDNS name, then LAN addresses, then others. No bridges.

    A loopback-only Studio offers just loopback. A named bind address comes first of the rest.
    """
    if is_loopback_host(bind_host):
        return ["127.0.0.1"]
    if interfaces:
        ips = [i.ip for i in interfaces if not is_bridge_name(i.name)]
    else:
        ips = [ip for ip in (_guess_ips() if guessed_ips is None else guessed_ips)]
        ips = [ip for ip in ips if not looks_like_bridge_ip(ip)]
    ips = [ip for ip in ips if not ip.startswith("127.") and not ip.startswith("169.254.")]
    named = [bind_host] if bind_host not in ("0.0.0.0", "::") else []  # noqa: S104
    ordered: list[str] = []
    for ip in [*named, *sorted(dict.fromkeys(ips), key=_rank)]:
        if ip not in ordered:
            ordered.append(ip)
    # sorted() is stable, so within a rank the interface order is kept
    return ([magic_dns] if magic_dns else []) + (ordered or ["127.0.0.1"])
