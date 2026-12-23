"""Expiry, passwords and view counts: the settings the server writes and the gateway enforces."""

import json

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
