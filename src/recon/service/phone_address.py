"""Which addresses the iPhone app can connect to a Studio at.

The app speaks only HTTPS and trusts the Studio's own certificate by its pin, which iOS lets it do
only for the addresses that `apps/ios/Config/Info.plist` relaxes App Transport Security for. A
change there is a change here.
"""

from __future__ import annotations

import ipaddress
from dataclasses import asdict, dataclass

HOME = "home network"
LOCAL = "local name"
TAILSCALE = "Tailscale"
NAME = "other name"
PUBLIC = "public address"
LOOPBACK = "loopback"

# Not `is_private`: it counts ranges iOS does not treat as local, and leaves a tailnet's out.
_HOME_V4 = ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16")
_HOME_NETWORKS = tuple(ipaddress.ip_network(n) for n in (*_HOME_V4, "fc00::/7", "fe80::/10"))
_TAILNETS = tuple(ipaddress.ip_network(n) for n in ("100.64.0.0/10", "fd7a:115c:a1e0::/48"))


@dataclass(frozen=True)
class Address:
    host: str
    kind: str
    works: bool
    reason: str
    # Covered by what the app is configured with, and never seen to connect.
    untried: bool = False


def classify(host: str) -> Address:
    """What the iPhone makes of `host`, an IP address or a name without a port."""
    bare = host.strip().removeprefix("[").removesuffix("]").split("%")[0].rstrip(".").lower()
    kind, works, reason = _judge(bare)
    return Address(host, kind, works, reason, works and _is_ipv6(bare))


def _is_ipv6(host: str) -> bool:
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return ip.version == 6 and ip.ipv4_mapped is None


def _judge(host: str) -> tuple[str, bool, str]:
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return _judge_name(host)
    ip = getattr(ip, "ipv4_mapped", None) or ip
    if ip.is_loopback or ip.is_unspecified:
        return LOOPBACK, False, "Means this computer only; no other device can use it."
    if any(ip in n for n in _TAILNETS):
        return TAILSCALE, True, "A Tailscale address. The phone needs Tailscale on too."
    if any(ip in n for n in _HOME_NETWORKS):
        return HOME, True, "An address on the home network, for a phone on the same Wi-Fi."
    return PUBLIC, False, "A public address. The iPhone does not accept the certificate there."


def _judge_name(name: str) -> tuple[str, bool, str]:
    if name == "localhost" or name.endswith(".localhost"):
        return LOOPBACK, False, "Means this computer only; no other device can use it."
    if name == "ts.net" or name.endswith(".ts.net"):
        return TAILSCALE, True, "A Tailscale name. The phone needs Tailscale on too."
    if name.endswith(".local"):
        return LOCAL, True, "A .local name: works on the same Wi-Fi."
    if name and "." not in name and ":" not in name:
        return LOCAL, True, "A name without a dot, for a phone on the same Wi-Fi."
    return (
        NAME,
        False,
        "The iPhone does not accept the certificate under this name. Use an IP address, a .local "
        "name or Tailscale.",
    )


def _preference(address: Address) -> int:
    """A Tailscale name fails its lookup at once on a phone without Tailscale, so it may lead; a
    bare Tailscale address would be waited for, so it follows the home network's. One never seen
    to connect follows all that have been."""
    if not address.works:
        return 5
    if address.untried:
        return 4
    if address.kind == TAILSCALE:
        return 3 if _is_ip(address.host) else 0
    return 1 if address.kind == HOME else 2


def _is_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True


def for_phone(hosts: list[str]) -> list[str]:
    """`hosts` in the order a phone should try them: Tailscale name, home network, local name,
    Tailscale address, IPv6 addresses (untried), then what it cannot use. The order within each
    is kept."""
    return sorted(hosts, key=lambda h: _preference(classify(h)))


def local_name(hostname: str) -> str | None:
    """This computer's `.local` name, when its host name is one; none is made up otherwise."""
    name = hostname.rstrip(".").lower()
    return name if name.endswith(".local") and " " not in name else None


def entries(
    hosts: list[str], port: int, public: tuple[Address, int] | None = None
) -> list[tuple[Address, int]]:
    """Every address with its port, in the order to try. A public name follows the home network
    and the `.local` name, so that a phone at home is not kept waiting for it; one that does not
    work comes last. A name the Studio already offers and that works keeps its place."""
    found = [(classify(h), port) for h in for_phone(hosts)]
    if public is None:
        return found
    name, named_port = public
    same = [(a, p) for a, p in found if (a.host.lower(), p) == (name.host, named_port)]
    if any(a.works for a, _ in same):
        return found
    rest = [entry for entry in found if entry not in same]
    if not name.works:
        return [*rest, public]
    # 3 and up: a bare Tailscale address, an untried one, then what cannot be used.
    at = next((i for i, (a, _) in enumerate(rest) if _preference(a) >= 3), len(rest))
    return [*rest[:at], public, *rest[at:]]


def host_port(host: str, port: int) -> str:
    return f"[{host}]:{port}" if ":" in host else f"{host}:{port}"


def reach(
    hosts: list[str],
    scheme: str,
    port: int,
    *,
    loopback_only: bool,
    public: tuple[Address, int] | None = None,
) -> dict:
    """The addresses to show for a phone, the one to use, and what keeps every phone out."""
    found = [(a, p) for a, p in entries(hosts, port, public) if a.kind != LOOPBACK]
    blockers = []
    if loopback_only:
        blockers.append(
            {
                "id": "loopback",
                "text": "This Studio answers only on this computer, so no phone can reach it. "
                "Switch phones on in the desktop app, or start it with "
                "recon studio --host 0.0.0.0.",
            }
        )
    else:
        if scheme != "https":
            blockers.append(
                {
                    "id": "tls_off",
                    "text": "This Studio was started with --no-tls, and the iPhone app connects "
                    "over HTTPS only. Start it without --no-tls.",
                }
            )
        if not found:
            blockers.append(
                {
                    "id": "no_network",
                    "text": "This computer has no network address. Connect it to a network, then "
                    "start the Studio again.",
                }
            )
    listed = [asdict(a) | {"url": f"{scheme}://{host_port(a.host, p)}"} for a, p in found]
    best = next((a for a in listed if a["works"] and not a["untried"]), None)
    recommended = None
    if best and not blockers:
        recommended = best | {"why": _why(best, listed)}
    return {"addresses": listed, "recommended": recommended, "blockers": blockers}


def _why(best: dict, listed: list[dict]) -> str:
    outside = "if your network lets the phone reach it from outside"
    if best["kind"] == "public name":
        return f"Works at home and away, {outside}."
    public = next((a["url"] for a in listed if a["kind"] == "public name" and a["works"]), None)
    if best["kind"] == TAILSCALE:
        also = f" Without Tailscale, use {public} away, {outside}." if public else ""
        return f"Works at home and away, with Tailscale on both.{also}"
    if public:
        return f"At home, on the same Wi-Fi; away, use {public}, {outside}."
    away = next(
        (a["url"] for a in listed if a["kind"] == TAILSCALE and a["works"] and not a["untried"]),
        None,
    )
    if away:
        return f"At home, on the same Wi-Fi. Away from home, use {away} with Tailscale on both."
    return "Works when the phone is on the same Wi-Fi."
