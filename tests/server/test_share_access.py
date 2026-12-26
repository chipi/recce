"""Expiry, passwords and view counts: the settings the server writes and the gateway enforces."""

import json
import threading

import pytest
import scene
from fastapi.testclient import TestClient

from recon.share import build_bundle, create_gateway
from recon.share import gateway as gw_mod
from recon.share.access import hash_password

B = "/server/v1"
PW = "correct horse"


def _publish(server, **options) -> dict:
    bundle = build_bundle(b"glTF-fake", {})
    server.put(f"{B}/blobs/{scene.sha(bundle)}", content=bundle)
    resp = server.post(f"{B}/shares", json={"bundle": scene.sha(bundle), **options})
    assert resp.status_code == 200, resp.text
    return resp.json()


def _gateway(tmp_path, now=1000.0, **kw):
    t = {"now": now}
    app = create_gateway(tmp_path / "bundles", clock=lambda: t["now"], **kw)
    return TestClient(app, base_url="http://gw"), t


def _unlock(gw, share_id, password):
    return gw.post(
        f"/s/{share_id}/",
        content=f"password={password}",
        headers={"content-type": "application/x-www-form-urlencoded"},
        follow_redirects=False,
    )


# expiry


def test_an_expired_share_is_refused_with_a_page_in_words(server, tmp_path):
    share = _publish(server, expires_in_s=60)
    assert share["expires_at"].endswith("Z")
    gw, t = _gateway(tmp_path, now=1059.0)  # the server's test clock starts at 1000
    sid = share["share_id"]
    assert gw.get(f"/s/{sid}/").status_code == 200
    t["now"] = 1060.0
    for path in ("", "mesh.glb", "about.json"):
        r = gw.get(f"/s/{sid}/{path}")
        assert r.status_code == 410 and "expired" in r.text
        assert "text/html" in r.headers["content-type"]


def test_the_listing_says_a_share_expired(server, clock):
    share = _publish(server, expires_in_s=60)
    never = _publish(server)
    listed = {x["share_id"]: x for x in server.get(f"{B}/shares").json()}
    assert listed[share["share_id"]]["expired"] is False
    assert listed[never["share_id"]]["expires_at"] is None
    clock.now += 61
    listed = {x["share_id"]: x for x in server.get(f"{B}/shares").json()}
    assert listed[share["share_id"]]["expired"] is True
    assert listed[never["share_id"]]["expired"] is False
    assert listed[never["share_id"]]["kind"] == "anonymous"


@pytest.mark.parametrize("seconds", [0, -5, 366 * 86400])
def test_a_lifetime_out_of_range_is_refused(server, seconds):
    bundle = build_bundle(b"glTF-fake", {})
    server.put(f"{B}/blobs/{scene.sha(bundle)}", content=bundle)
    r = server.post(f"{B}/shares", json={"bundle": scene.sha(bundle), "expires_in_s": seconds})
    assert r.status_code == 400


def test_the_listing_needs_a_token(server):
    server.headers.pop("Authorization")
    assert server.get(f"{B}/shares").status_code == 401


# passwords


def test_only_a_slow_hash_is_stored_never_the_password(server, tmp_path):
    share = _publish(server, kind="protected", password=PW)
    sid = share["share_id"]
    meta_file = tmp_path / "bundles" / ".meta" / f"{sid}.json"
    meta = json.loads(meta_file.read_text())
    assert meta["kind"] == "protected" and meta["password"]["scheme"] == "scrypt"
    assert meta["password"]["n"] >= 2**14 and len(bytes.fromhex(meta["password"]["salt"])) >= 16
    for path in (tmp_path / "bundles").rglob("*"):
        if path.is_file():
            assert PW.encode() not in path.read_bytes()
    for path in (tmp_path / "server").rglob("*"):
        if path.is_file():
            assert PW.encode() not in path.read_bytes()
    assert hash_password(PW)["salt"] != hash_password(PW)["salt"]  # a salt per hash


@pytest.mark.parametrize(
    "options",
    [
        {"kind": "protected"},
        {"kind": "protected", "password": "short"},
        {"kind": "protected", "password": "x" * 257},
        {"kind": "anonymous", "password": PW},
        {"kind": "invite"},
    ],
)
def test_the_server_refuses_a_share_whose_options_do_not_fit(server, tmp_path, options):
    bundle = build_bundle(b"glTF-fake", {})
    server.put(f"{B}/blobs/{scene.sha(bundle)}", content=bundle)
    r = server.post(f"{B}/shares", json={"bundle": scene.sha(bundle), **options})
    assert r.status_code == 400
    assert not any(p.is_dir() and len(p.name) == 32 for p in (tmp_path / "bundles").glob("*"))
    assert not (tmp_path / "bundles" / ".meta").exists() or not any(
        (tmp_path / "bundles" / ".meta").iterdir()
    )


def test_a_protected_share_asks_for_the_password_and_serves_nothing_before(server, tmp_path):
    sid = _publish(server, kind="protected", password=PW)["share_id"]
    gw, _ = _gateway(tmp_path)
    page = gw.get(f"/s/{sid}/")
    assert page.status_code == 401 and "password" in page.text and "unpkg" not in page.text
    assert gw.get(f"/s/{sid}/mesh.glb").status_code == 401
    assert gw.get(f"/s/{sid}/about.json").status_code == 401
    assert gw.get(f"/s/{sid}/.meta/{sid}.json").status_code == 401


def test_a_wrong_password_is_refused_and_a_right_one_sets_a_scoped_cookie(server, tmp_path):
    sid = _publish(server, kind="protected", password=PW)["share_id"]
    gw, _ = _gateway(tmp_path)
    bad = _unlock(gw, sid, "wrong password")
    assert bad.status_code == 401 and "set-cookie" not in bad.headers

    ok = _unlock(gw, sid, PW.replace(" ", "+"))
    assert ok.status_code == 303 and ok.headers["location"] == f"/s/{sid}/"
    cookie = ok.headers["set-cookie"]
    assert f"Path=/s/{sid}/" in cookie and "HttpOnly" in cookie
    assert "SameSite=strict" in cookie and f"Max-Age={gw_mod.COOKIE_LIFETIME_S}" in cookie
    assert "Secure" not in cookie  # plain http

    assert gw.get(f"/s/{sid}/").status_code == 200  # the client keeps the cookie
    assert gw.get(f"/s/{sid}/mesh.glb").content == b"glTF-fake"


def test_the_cookie_is_secure_over_tls(server, tmp_path):
    sid = _publish(server, kind="protected", password=PW)["share_id"]
    app = create_gateway(tmp_path / "bundles")
    https = TestClient(app, base_url="https://gw")
    assert "Secure" in _unlock(https, sid, PW.replace(" ", "+")).headers["set-cookie"]
    proxied = TestClient(app, base_url="http://gw")
    r = proxied.post(
        f"/s/{sid}/",
        content=f"password={PW}".replace(" ", "+"),
        headers={
            "content-type": "application/x-www-form-urlencoded",
            "x-forwarded-proto": "https",
        },
        follow_redirects=False,
    )
    assert "Secure" in r.headers["set-cookie"]


def _cookie_value(response) -> str:
    return response.headers["set-cookie"].split(";")[0]


def test_one_shares_cookie_does_not_open_another(server, tmp_path):
    a = _publish(server, kind="protected", password=PW)["share_id"]
    b = _publish(server, kind="protected", password=PW)["share_id"]  # even the same password
    gw, _ = _gateway(tmp_path)
    cookie = _cookie_value(_unlock(gw, a, PW.replace(" ", "+")))
    fresh = TestClient(gw.app, base_url="http://gw")
    assert fresh.get(f"/s/{a}/", headers={"cookie": cookie}).status_code == 200
    assert fresh.get(f"/s/{b}/", headers={"cookie": cookie}).status_code == 401
    assert fresh.get(f"/s/{b}/mesh.glb", headers={"cookie": cookie}).status_code == 401


def test_a_forged_or_old_cookie_is_refused(server, tmp_path):
    sid = _publish(server, kind="protected", password=PW)["share_id"]
    gw, t = _gateway(tmp_path)
    cookie = _cookie_value(_unlock(gw, sid, PW.replace(" ", "+")))
    fresh = TestClient(gw.app, base_url="http://gw")
    name, _, value = cookie.partition("=")
    expires, _, mac = value.partition(".")
    forged = f"{name}={int(expires) + 99999}.{mac}"
    assert fresh.get(f"/s/{sid}/", headers={"cookie": forged}).status_code == 401
    assert fresh.get(f"/s/{sid}/", headers={"cookie": f"{name}=junk"}).status_code == 401
    t["now"] += gw_mod.COOKIE_LIFETIME_S + 1
    assert fresh.get(f"/s/{sid}/", headers={"cookie": cookie}).status_code == 401


def test_the_cookie_outlives_a_gateway_restart(server, tmp_path):
    sid = _publish(server, kind="protected", password=PW)["share_id"]
    gw, _ = _gateway(tmp_path)
    cookie = _cookie_value(_unlock(gw, sid, PW.replace(" ", "+")))
    again, _ = _gateway(tmp_path)
    assert again.get(f"/s/{sid}/", headers={"cookie": cookie}).status_code == 200


def test_failures_are_rate_limited_per_share_and_a_right_password_does_not_bypass(server, tmp_path):
    a = _publish(server, kind="protected", password=PW)["share_id"]
    b = _publish(server, kind="protected", password=PW)["share_id"]
    gw, t = _gateway(tmp_path)
    for _ in range(gw_mod.MAX_FAILURES):
        assert _unlock(gw, a, "nope-nope").status_code == 401
    locked = _unlock(gw, a, PW.replace(" ", "+"))
    assert locked.status_code == 429 and int(locked.headers["retry-after"]) > 0
    assert "set-cookie" not in locked.headers
    assert _unlock(gw, b, PW.replace(" ", "+")).status_code == 303  # another link is unaffected
    t["now"] += gw_mod.FAILURE_WINDOW_S + 1
    assert _unlock(gw, a, PW.replace(" ", "+")).status_code == 303


def test_posting_to_an_anonymous_share_is_still_refused(server, tmp_path):
    sid = _publish(server)["share_id"]
    gw, _ = _gateway(tmp_path)
    assert _unlock(gw, sid, "x").status_code == 405


def test_a_protected_share_with_damaged_settings_is_closed(server, tmp_path):
    sid = _publish(server, kind="protected", password=PW)["share_id"]
    (tmp_path / "bundles" / ".meta" / f"{sid}.json").write_text("{")
    gw, _ = _gateway(tmp_path)
    assert gw.get(f"/s/{sid}/").status_code == 404
    assert gw.get(f"/s/{sid}/mesh.glb").status_code == 404


# views


def test_views_count_the_index_page_only_and_survive_a_restart(server, tmp_path):
    sid = _publish(server)["share_id"]
    gw, _ = _gateway(tmp_path)
    for _ in range(3):
        gw.get(f"/s/{sid}/")
    gw.get(f"/s/{sid}/mesh.glb")
    gw.get(f"/s/{sid}/about.json")
    gw.get(f"/s/{sid}/missing.bin")
    assert [x["views"] for x in server.get(f"{B}/shares").json()] == [3]

    restarted, _ = _gateway(tmp_path)
    restarted.get(f"/s/{sid}/")
    assert [x["views"] for x in server.get(f"{B}/shares").json()] == [4]
    files = list((tmp_path / "bundles" / ".views").iterdir())
    assert [f.name for f in files] == [f"{sid}.json"]  # no temporary file left behind


def test_a_form_shown_to_a_protected_share_is_not_a_view(server, tmp_path):
    sid = _publish(server, kind="protected", password=PW)["share_id"]
    gw, _ = _gateway(tmp_path)
    gw.get(f"/s/{sid}/")
    assert server.get(f"{B}/shares").json()[0]["views"] == 0
    _unlock(gw, sid, PW.replace(" ", "+"))
    gw.get(f"/s/{sid}/")
    assert server.get(f"{B}/shares").json()[0]["views"] == 1


def test_an_expired_share_is_not_counted(server, tmp_path):
    sid = _publish(server, expires_in_s=10)["share_id"]
    gw, _ = _gateway(tmp_path, now=2000.0)
    assert gw.get(f"/s/{sid}/").status_code == 410
    assert server.get(f"{B}/shares").json()[0]["views"] == 0


def test_removing_a_share_removes_its_settings_and_count(server, tmp_path):
    sid = _publish(server, kind="protected", password=PW)["share_id"]
    gw, _ = _gateway(tmp_path)
    _unlock(gw, sid, PW.replace(" ", "+"))
    gw.get(f"/s/{sid}/")
    assert server.delete(f"{B}/shares/{sid}").status_code == 200
    assert not (tmp_path / "bundles" / ".meta" / f"{sid}.json").exists()
    assert not (tmp_path / "bundles" / ".views" / f"{sid}.json").exists()
    assert server.get(f"{B}/shares").json() == []
    assert gw.get(f"/s/{sid}/").status_code == 404


# hardening


def _cookie_client(server, tmp_path):
    sid = _publish(server, kind="protected", password=PW)["share_id"]
    gw, _ = _gateway(tmp_path)
    cookie = _cookie_value(_unlock(gw, sid, PW.replace(" ", "+")))
    return sid, TestClient(gw.app, base_url="http://gw"), cookie


@pytest.mark.parametrize("content", ["", "abcd", "00" * 31, "zz" * 32])
def test_a_short_or_damaged_key_is_refused_not_replaced(tmp_path, content):
    root = tmp_path / "bundles"
    root.mkdir()
    (root / ".gateway-key").write_text(content)
    with pytest.raises(RuntimeError, match="key"):
        create_gateway(root)
    assert (root / ".gateway-key").read_text() == content


def test_the_key_and_settings_are_private(server, tmp_path):
    sid = _publish(server, kind="protected", password=PW)["share_id"]
    root = tmp_path / "bundles"
    _gateway(tmp_path)
    (root / ".gateway-key").chmod(0o644)
    gw, _ = _gateway(tmp_path)  # starting again tightens it
    assert (root / ".gateway-key").stat().st_mode & 0o777 == 0o600
    assert len((root / ".gateway-key").read_text().strip()) == 64
    _unlock(gw, sid, PW.replace(" ", "+"))
    gw.get(f"/s/{sid}/")  # writes a view count
    for d in (".meta", ".views"):
        assert (root / d).stat().st_mode & 0o777 == 0o700
        for f in (root / d).iterdir():
            assert f.stat().st_mode & 0o777 == 0o600


def test_concurrent_wrong_guesses_cannot_pass_the_limit(server, tmp_path):
    sid = _publish(server, kind="protected", password=PW)["share_id"]
    app = create_gateway(tmp_path / "bundles", clock=lambda: 1000.0)
    codes: list[int] = []

    def guess():
        c = TestClient(app, base_url="http://gw")
        codes.append(_unlock(c, sid, "wrong-wrong").status_code)

    threads = [threading.Thread(target=guess) for _ in range(gw_mod.MAX_FAILURES * 2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert codes.count(401) == gw_mod.MAX_FAILURES
    assert codes.count(429) == gw_mod.MAX_FAILURES


def test_a_huge_cookie_is_refused_not_an_error(server, tmp_path):
    sid, c, _ = _cookie_client(server, tmp_path)
    for value in ("9" * 5000 + ".abc", "9" * 13 + ".abc"):
        r = c.get(f"/s/{sid}/", headers={"cookie": f"recce_share={value}"})
        assert r.status_code == 401


def test_a_protected_share_whose_settings_are_gone_is_not_served(server, tmp_path):
    sid = _publish(server, kind="protected", password=PW)["share_id"]
    gw, _ = _gateway(tmp_path)
    (tmp_path / "bundles" / ".meta" / f"{sid}.json").unlink()
    for path in ("", "mesh.glb"):
        assert gw.get(f"/s/{sid}/{path}").status_code == 404
    assert _unlock(gw, sid, PW.replace(" ", "+")).status_code == 404


def test_a_bundle_from_before_settings_is_adopted_as_anonymous_at_start(tmp_path):
    root = tmp_path / "bundles"
    sid = "e" * 32
    (root / sid).mkdir(parents=True)
    (root / sid / "mesh.glb").write_bytes(b"glTF-old")
    gw = TestClient(create_gateway(root))
    assert gw.get(f"/s/{sid}/mesh.glb").content == b"glTF-old"
    assert json.loads((root / ".meta" / f"{sid}.json").read_text()) == {"kind": "anonymous"}


@pytest.mark.parametrize(
    "meta",
    [
        {"kind": "weird"},
        {"kind": "anonymous", "expires_at": "soon"},
        {"kind": "anonymous", "expires_at": True},
        {"kind": "protected"},
        {"kind": "protected", "password": {"scheme": 1}},
        [],
    ],
)
def test_mistyped_settings_close_the_share_and_do_not_break_the_listing(server, tmp_path, meta):
    bad = _publish(server)["share_id"]
    good = _publish(server)["share_id"]
    (tmp_path / "bundles" / ".meta" / f"{bad}.json").write_text(json.dumps(meta))
    gw, _ = _gateway(tmp_path)
    assert gw.get(f"/s/{bad}/").status_code == 404
    assert gw.get(f"/s/{good}/").status_code == 200
    listing = server.get(f"{B}/shares")
    assert listing.status_code == 200
    assert [x["share_id"] for x in listing.json()] == [good]


def test_a_password_is_compared_after_unicode_normalisation(server, tmp_path):
    composed, decomposed = "café-secret", "café-secret"
    sid = _publish(server, kind="protected", password=composed)["share_id"]
    gw, _ = _gateway(tmp_path)
    assert _unlock(gw, sid, decomposed).status_code == 303


def test_guarded_shares_are_not_cached_and_open_ones_are(server, tmp_path):
    plain = _publish(server)["share_id"]
    timed = _publish(server, expires_in_s=3600)["share_id"]
    locked = _publish(server, kind="protected", password=PW)["share_id"]
    gw, _ = _gateway(tmp_path)
    assert "no-store" not in gw.get(f"/s/{plain}/mesh.glb").headers["cache-control"]
    assert gw.get(f"/s/{timed}/").headers["cache-control"] == "no-store"
    assert gw.get(f"/s/{timed}/mesh.glb").headers["cache-control"] == "no-store"
    _unlock(gw, locked, PW.replace(" ", "+"))
    assert gw.get(f"/s/{locked}/").headers["cache-control"] == "no-store"
    assert gw.get(f"/s/{locked}/mesh.glb").headers["cache-control"] == "no-store"


def test_head_and_odd_paths_on_a_protected_share_are_refused(server, tmp_path):
    sid, c, cookie = _cookie_client(server, tmp_path)
    anon = TestClient(c.app, base_url="http://gw")
    head = anon.head(f"/s/{sid}/mesh.glb")
    assert head.status_code in (401, 405) and head.content == b""
    assert anon.get(f"/s/{sid}/mesh.glb/").status_code == 401
    assert anon.get(f"/s/{sid}/./mesh.glb").status_code in (401, 404)
    assert c.get(f"/s/{sid}/mesh.glb/", headers={"cookie": cookie}).status_code == 404
    assert c.head(f"/s/{sid}/mesh.glb", headers={"cookie": cookie}).content == b""


def test_traversal_and_internal_files_are_refused_even_with_a_valid_cookie(server, tmp_path):
    sid, c, cookie = _cookie_client(server, tmp_path)
    other = _publish(server)["share_id"]
    h = {"cookie": cookie}
    paths = [
        f"/s/{sid}/..%2f{other}%2fmesh.glb",
        f"/s/{sid}/%2e%2e/{other}/mesh.glb",
        f"/s/{sid}/%2e%2e%2f.meta%2f{sid}.json",
        f"/s/{sid}/.meta/{sid}.json",
        f"/s/{sid}/.views/{sid}.json",
        f"/s/{sid}/.gateway-key",
        f"/s/{sid}/../.gateway-key",
        "/s/.meta/" + sid + ".json",
        "/s/.views/" + sid + ".json",
        "/s/.gateway-key",
        "/.gateway-key",
    ]
    for path in paths:
        r = c.get(path, headers=h)
        assert r.status_code == 404, path
        assert "scrypt" not in r.text


# bounds on what a stranger can make the gateway do


def _from(app, address):
    return TestClient(app, base_url="http://gw", client=(address, 1234))


def _views(server):
    return server.get(f"{B}/shares").json()[0]["views"]


def test_one_clients_repeated_opens_stop_counting_for_a_while(server, tmp_path):
    sid = _publish(server)["share_id"]
    gw, t = _gateway(tmp_path)

    codes = {gw.get(f"/s/{sid}/").status_code for _ in range(30)}

    assert codes == {200} and _views(server) == 10
    _from(gw.app, "203.0.113.7").get(f"/s/{sid}/")
    assert _views(server) == 11
    t["now"] += 3601
    gw.get(f"/s/{sid}/")
    assert _views(server) == 12


def test_the_table_of_viewers_is_capped(server, tmp_path, monkeypatch):
    monkeypatch.setattr(gw_mod, "MAX_VIEWERS", 2)
    sid = _publish(server)["share_id"]
    gw, t = _gateway(tmp_path)

    for n in range(5):
        assert _from(gw.app, f"203.0.113.{n}").get(f"/s/{sid}/").status_code == 200

    assert _views(server) == 2
    t["now"] += 3601  # the old entries make room
    _from(gw.app, "203.0.113.9").get(f"/s/{sid}/")
    assert _views(server) == 3


def test_an_ipv6_network_is_one_client(server, tmp_path):
    sid = _publish(server)["share_id"]
    gw, _ = _gateway(tmp_path)

    for n in range(30):
        _from(gw.app, f"2001:db8:1:2::{n:x}").get(f"/s/{sid}/")

    assert _views(server) == 10


def test_only_a_few_passwords_are_checked_at_once(server, tmp_path, monkeypatch):
    shares = [_publish(server, kind="protected", password=PW)["share_id"] for _ in range(3)]
    app = create_gateway(tmp_path / "bundles", clock=lambda: 1000.0)
    checking, release = threading.Semaphore(0), threading.Event()

    def slow(password, record):
        checking.release()
        assert release.wait(30)
        return False

    monkeypatch.setattr(gw_mod, "check_password", slow)
    codes: list[int] = []

    def guess(sid):
        codes.append(_unlock(TestClient(app, base_url="http://gw"), sid, "wrong").status_code)

    threads = [threading.Thread(target=guess, args=(sid,)) for sid in shares[:2]]
    for thread in threads:
        thread.start()
    try:
        assert checking.acquire(timeout=30) and checking.acquire(timeout=30)
        third = threading.Thread(target=guess, args=(shares[2],))
        third.start()
        third.join(10)
        assert not third.is_alive(), "a third password check ran beside the two"
        assert codes == [429]
        refused = _unlock(TestClient(app, base_url="http://gw"), shares[2], "wrong")
        assert refused.status_code == 429 and int(refused.headers["retry-after"]) >= 1
    finally:
        release.set()
        for thread in threads:
            thread.join(30)
    # A refusal for being busy is no wrong password: the share is not nearer its lockout.
    monkeypatch.setattr(gw_mod, "check_password", lambda password, record: False)
    after = [_unlock(TestClient(app, base_url="http://gw"), shares[2], "x") for _ in range(5)]
    assert [r.status_code for r in after] == [401] * 5


def test_an_ipv4_client_of_a_dual_stack_server_counts_as_itself(server, tmp_path):
    sid = _publish(server)["share_id"]
    gw, _ = _gateway(tmp_path)

    for _ in range(30):
        _from(gw.app, "::ffff:203.0.113.1").get(f"/s/{sid}/")
    _from(gw.app, "::ffff:203.0.113.2").get(f"/s/{sid}/")

    assert _views(server) == 11
    _from(gw.app, "203.0.113.1").get(f"/s/{sid}/")  # the same client, over IPv4
    assert _views(server) == 11
