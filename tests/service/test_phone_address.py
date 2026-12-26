"""Which addresses the iPhone app can use, and the order and advice the Studio gives from that."""

import plistlib
import urllib.parse
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from svc_helpers import AUTH, make_app

from recon.service import phone_address, tls
from recon.service.pairing import parse_pair_url
from recon.service.phone_address import classify, for_phone, reach

API = "/api/v1"
ANY = "0.0.0.0"  # noqa: S104
PLIST = Path(__file__).parents[2] / "apps" / "ios" / "Config" / "Info.plist"


@pytest.mark.parametrize(
    ("host", "kind", "works"),
    [
        ("192.168.1.20", "home network", True),
        ("10.0.0.5", "home network", True),
        ("172.16.0.1", "home network", True),
        ("172.31.255.254", "home network", True),
        ("172.15.255.255", "public address", False),
        ("172.32.0.1", "public address", False),
        ("169.254.10.1", "home network", True),
        ("100.63.255.255", "public address", False),
        ("100.64.0.0", "Tailscale", True),
        ("100.127.255.255", "Tailscale", True),
        ("100.128.0.0", "public address", False),
        ("203.0.113.7", "public address", False),
        ("192.0.2.4", "public address", False),
        ("fe80::1", "home network", True),
        ("fe80::1%en0", "home network", True),
        ("[fd12:3456::1]", "home network", True),
        ("fd7a:115c:a1e0::1", "Tailscale", True),
        ("2001:db8::1", "public address", False),
        ("::ffff:192.168.1.20", "home network", True),
        ("::ffff:100.64.0.7", "Tailscale", True),
        ("::ffff:203.0.113.7", "public address", False),
        ("::ffff:127.0.0.1", "loopback", False),
        ("127.0.0.1", "loopback", False),
        ("::1", "loopback", False),
        ("0.0.0.0", "loopback", False),  # noqa: S104
        ("::", "loopback", False),
        ("localhost", "loopback", False),
        ("app.localhost", "loopback", False),
        ("studio.local", "local name", True),
        ("studio.local.", "local name", True),
        ("Studio.LOCAL", "local name", True),
        ("studio", "local name", True),
        ("studio.tail0000.ts.net", "Tailscale", True),
        ("STUDIO.TAIL0000.TS.NET.", "Tailscale", True),
        ("ts.net", "Tailscale", True),
        ("evilts.net", "other name", False),
        ("ts.net.example.com", "other name", False),
        ("studio.local.example.com", "other name", False),
        ("studiolocal.example", "other name", False),
        ("studio.lan", "other name", False),
        ("studio.home.arpa", "other name", False),
        ("studio.example.org", "other name", False),
        ("", "other name", False),
    ],
)
def test_every_class_of_address(host, kind, works):
    found = classify(host)
    assert (found.kind, found.works) == (kind, works)
    assert found.host == host and found.reason


def test_the_classes_follow_what_the_app_is_configured_with():
    ats = plistlib.loads(PLIST.read_bytes())["NSAppTransportSecurity"]
    assert ats["NSAllowsLocalNetworking"] is True
    assert set(ats["NSExceptionDomains"]) == {"ts.net", "100.64.0.0/10", "fd7a:115c:a1e0::/48"}
    assert "NSAllowsArbitraryLoads" not in ats


def test_the_phone_order_puts_tailscale_first_and_the_unusable_last():
    hosts = ["studio.example.org", "192.168.1.20", "studio.local", "100.64.0.5", "10.0.0.5"]
    assert for_phone([*hosts, "studio.tail0000.ts.net"]) == [
        "studio.tail0000.ts.net",
        "192.168.1.20",
        "10.0.0.5",
        "studio.local",
        "100.64.0.5",
        "studio.example.org",
    ]


def test_a_tailscale_name_is_recommended():
    seen = reach(["192.168.1.20", "studio.tail0000.ts.net"], "https", 8710, loopback_only=False)
    assert seen["recommended"]["url"] == "https://studio.tail0000.ts.net:8710"
    assert "away" in seen["recommended"]["why"]
    assert seen["blockers"] == []


def test_a_bare_tailscale_address_follows_the_home_network_and_is_named_for_away():
    seen = reach(["100.64.0.5", "192.168.1.20"], "https", 8710, loopback_only=False)
    assert seen["recommended"]["host"] == "192.168.1.20"
    assert "https://100.64.0.5:8710" in seen["recommended"]["why"]


def test_a_tailscale_address_alone_is_recommended():
    seen = reach(["100.64.0.5"], "https", 8710, loopback_only=False)
    assert seen["recommended"]["host"] == "100.64.0.5"
    assert "Tailscale on both" in seen["recommended"]["why"]


@pytest.mark.parametrize(
    ("hostname", "name"),
    [
        ("Studio.local", "studio.local"),
        ("studio.local.", "studio.local"),
        ("studio", None),
        ("studio.lan", None),
        ("my studio.local", None),
    ],
)
def test_the_local_name_is_only_the_hosts_own(hostname, name):
    assert phone_address.local_name(hostname) == name


def test_without_tailscale_the_home_network_address_is_recommended():
    seen = reach(["203.0.113.7", "192.168.1.20"], "https", 8710, loopback_only=False)
    assert seen["recommended"]["url"] == "https://192.168.1.20:8710"
    assert "same Wi-Fi" in seen["recommended"]["why"]
    assert [a["works"] for a in seen["addresses"]] == [True, False]


def test_nothing_is_recommended_when_no_address_works():
    seen = reach(["studio.lan"], "https", 8710, loopback_only=False)
    assert seen["recommended"] is None and seen["blockers"] == []


def test_an_ipv6_address_is_bracketed():
    seen = reach(["fd12::1"], "https", 8710, loopback_only=False)
    assert seen["addresses"][0]["url"] == "https://[fd12::1]:8710"


def test_loopback_is_never_offered_and_is_said():
    seen = reach(["127.0.0.1"], "http", 8710, loopback_only=True)
    assert seen["addresses"] == [] and seen["recommended"] is None
    assert [b["id"] for b in seen["blockers"]] == ["loopback"]
    assert "--host 0.0.0.0" in seen["blockers"][0]["text"]


def test_plain_http_keeps_the_phone_out():
    seen = reach(["192.168.1.20"], "http", 8710, loopback_only=False)
    assert [b["id"] for b in seen["blockers"]] == ["tls_off"]
    assert seen["recommended"] is None


def test_no_network_is_said():
    seen = reach(["127.0.0.1"], "http", 8710, loopback_only=False)
    assert [b["id"] for b in seen["blockers"]] == ["tls_off", "no_network"]


HOSTS = ["192.168.1.20", "studio.example.org", "100.64.0.5"]


@pytest.fixture(autouse=True)
def _a_host_without_a_local_name(monkeypatch):
    monkeypatch.setattr("socket.gethostname", lambda: "studio")


def _app(tmp_path, *, tls_on: bool = True, bind_host: str = ANY):
    ident = tls.load_or_create(tmp_path / "tls", HOSTS) if tls_on else None
    return make_app(tmp_path, tls=ident, bind_host=bind_host, port=8712, hosts=lambda: list(HOSTS))


def test_the_route_is_the_owners(tmp_path):
    with TestClient(_app(tmp_path)) as c:
        assert c.get(f"{API}/pairing/addresses").status_code == 401
        code = c.post(f"{API}/pairing/start", headers=AUTH).json()["code"]
        phone = c.post(f"{API}/pair", json={"code": code}).json()["token"]
        said = c.get(f"{API}/pairing/addresses", headers={"Authorization": f"Bearer {phone}"})
        assert said.status_code == 403


def test_the_route_answers_without_starting_a_pairing_code(tmp_path):
    app = _app(tmp_path)
    with TestClient(app, headers=AUTH) as c:
        body = c.get(f"{API}/pairing/addresses").json()
    assert app.state.auth.current_code() is None
    assert [a["url"] for a in body["addresses"]] == [
        "https://192.168.1.20:8712",
        "https://100.64.0.5:8712",
        "https://studio.example.org:8712",
    ]
    assert body["recommended"]["host"] == "192.168.1.20" and body["blockers"] == []
    assert body["warnings"] == []


def test_the_pairing_code_leads_with_the_recommended_address(tmp_path):
    with TestClient(_app(tmp_path), headers=AUTH) as c:
        body = c.post(f"{API}/pairing/start").json()
    tried = parse_pair_url(body["pair_url"])["addr"]
    assert tried == ["192.168.1.20:8712", "100.64.0.5:8712", "studio.example.org:8712"]
    assert [urllib.parse.urlsplit(a).netloc for a in body["addresses"]] == tried
    assert body["usable_addresses"] == body["addresses"][:2]


def test_the_hosts_local_name_is_offered_after_the_home_address(tmp_path, monkeypatch):
    monkeypatch.setattr("socket.gethostname", lambda: "Studio.local")
    with TestClient(_app(tmp_path), headers=AUTH) as c:
        found = c.get(f"{API}/pairing/addresses").json()["addresses"]
        code = c.post(f"{API}/pairing/start").json()
    assert [a["host"] for a in found][:3] == ["192.168.1.20", "studio.local", "100.64.0.5"]
    assert "same Wi-Fi" in found[1]["reason"]
    assert code["usable_addresses"][1] == "https://studio.local:8712"


def test_a_studio_bound_to_one_address_offers_no_local_name(tmp_path, monkeypatch):
    monkeypatch.setattr("socket.gethostname", lambda: "studio.local")
    with TestClient(_app(tmp_path, bind_host="192.168.1.20"), headers=AUTH) as c:
        found = c.get(f"{API}/pairing/addresses").json()["addresses"]
    assert "studio.local" not in [a["host"] for a in found]


@pytest.mark.parametrize(
    ("tls_on", "bind_host", "blocker"), [(False, ANY, "tls_off"), (False, "127.0.0.1", "loopback")]
)
def test_the_route_says_what_keeps_phones_out(tmp_path, tls_on, bind_host, blocker):
    with TestClient(_app(tmp_path, tls_on=tls_on, bind_host=bind_host), headers=AUTH) as c:
        body = c.get(f"{API}/pairing/addresses").json()
    assert [b["id"] for b in body["blockers"]] == [blocker]
    assert body["recommended"] is None


def test_nothing_is_usable_under_the_code_without_tls(tmp_path):
    with TestClient(_app(tmp_path, tls_on=False), headers=AUTH) as c:
        assert c.post(f"{API}/pairing/start").json()["usable_addresses"] == []


def test_the_plain_words_name_no_jargon():
    hosts = ["127.0.0.1", "192.168.1.20", "100.64.0.5", "studio", "studio.local", "203.0.113.7"]
    said = " ".join(classify(h).reason for h in [*hosts, "studio.lan"])
    assert "ATS" not in said and phone_address.classify("studio.lan").reason in said


def _public(host: str = "studio.example.org", works: bool = True):
    return phone_address.Address(host, "public name", works, "r"), 443


def test_a_public_name_follows_home_and_local_and_precedes_a_bare_tailscale_address():
    hosts = ["100.64.0.5", "studio.local", "192.168.1.20", "studio.tail0000.ts.net", "studio.lan"]
    found = phone_address.entries(hosts, 8710, _public())
    assert [a.host for a, _ in found] == [
        "studio.tail0000.ts.net",
        "192.168.1.20",
        "studio.local",
        "studio.example.org",
        "100.64.0.5",
        "studio.lan",
    ]
    assert phone_address.entries(hosts, 8710, _public(works=False))[-1][1] == 443


def test_at_home_the_home_address_is_recommended_and_the_public_name_for_away():
    hosts = ["100.64.0.5", "192.168.1.20"]
    seen = reach(hosts, "https", 8710, loopback_only=False, public=_public())
    assert seen["recommended"]["host"] == "192.168.1.20"
    assert "away, use https://studio.example.org:443" in seen["recommended"]["why"]


def test_a_public_name_alone_is_recommended():
    seen = reach(["100.64.0.5"], "https", 8710, loopback_only=False, public=_public())
    assert seen["recommended"]["kind"] == "public name"


def test_a_public_name_the_studio_already_offers_keeps_its_place():
    public = _public("studio.tail0000.ts.net")[0], 8710
    hosts = ["192.168.1.20", "studio.tail0000.ts.net"]
    found = phone_address.entries(hosts, 8710, public)
    assert [a.host for a, _ in found] == ["studio.tail0000.ts.net", "192.168.1.20"]


@pytest.mark.parametrize(
    ("host", "untried"),
    [
        ("fd7a:115c:a1e0::1", True),
        ("[fd12:3456::1]", True),
        ("fe80::1%en0", True),
        ("2001:db8::1", False),
        ("::ffff:100.64.0.7", False),
        ("100.64.0.5", False),
        ("192.168.1.20", False),
        ("studio.tail0000.ts.net", False),
    ],
)
def test_no_ipv6_address_is_said_to_have_been_tried(host, untried):
    assert classify(host).untried is untried


def test_an_untried_address_follows_every_tried_one_and_is_never_recommended():
    v6 = "fd7a:115c:a1e0::1"
    hosts = [v6, "studio.lan", "100.64.0.5", "192.168.1.20"]
    assert for_phone(hosts) == ["192.168.1.20", "100.64.0.5", v6, "studio.lan"]
    found = phone_address.entries(hosts, 8710, _public())
    assert [a.host for a, _ in found][-3:] == ["100.64.0.5", v6, "studio.lan"]
    alone = reach([v6], "https", 8710, loopback_only=False)
    assert alone["recommended"] is None and alone["addresses"][0]["untried"] is True
    home = reach([v6, "192.168.1.20"], "https", 8710, loopback_only=False)
    assert v6 not in home["recommended"]["why"]


def test_an_untried_address_is_in_the_pair_code_and_not_listed_under_it(tmp_path):
    hosts = ["fd7a:115c:a1e0::1", "192.168.1.20"]
    ident = tls.load_or_create(tmp_path / "tls", ["192.168.1.20"])
    app = make_app(tmp_path, tls=ident, bind_host=ANY, port=8712, hosts=lambda: hosts)
    with TestClient(app, headers=AUTH) as c:
        body = c.post(f"{API}/pairing/start").json()
    assert parse_pair_url(body["pair_url"])["addr"][1] == "[fd7a:115c:a1e0::1]:8712"
    assert body["usable_addresses"] == ["https://192.168.1.20:8712"]
