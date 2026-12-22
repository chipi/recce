from fastapi.testclient import TestClient
from svc_helpers import AUTH, TOKEN, make_app

API = "/api/v1"


def test_health_needs_no_token(client):
    bare = TestClient(client.app)
    body = bare.get(f"{API}/health").json()
    assert body["ok"] is True
    assert body["version"]


def test_protected_routes_refuse_a_missing_or_wrong_token(client):
    bare = TestClient(client.app)
    for headers in ({}, {"Authorization": "Bearer nope"}, {"Authorization": TOKEN}):
        assert bare.get(f"{API}/projects", headers=headers).status_code == 401
    assert bare.post(f"{API}/pairing/start").status_code == 401
    assert bare.get(f"{API}/projects", headers=AUTH).status_code == 200


def test_pairing_code_is_six_digits_and_single_use(client):
    start = client.post(f"{API}/pairing/start").json()
    assert len(start["code"]) == 6 and start["code"].isdigit()
    assert start["expires_in_s"] == 300
    assert start["addresses"]
    bare = TestClient(client.app)
    paired = bare.post(f"{API}/pair", json={"code": start["code"], "client_name": "iPhone"})
    body = paired.json()
    assert paired.status_code == 200
    assert body["token"] and body["studio_name"]
    assert body["fingerprint"] is None and body["scheme"] == "http"
    again = bare.post(f"{API}/pair", json={"code": start["code"], "client_name": "iPhone"})
    assert again.status_code == 403
    token = {"Authorization": f"Bearer {body['token']}"}
    assert bare.get(f"{API}/projects", headers=token).status_code == 200


def test_code_expires_after_300_seconds(tmp_path):
    now = [1000.0]
    app = make_app(tmp_path, clock=lambda: now[0])
    with TestClient(app, headers=AUTH) as c:
        code = c.post(f"{API}/pairing/start").json()["code"]
        now[0] += 301
        assert c.post(f"{API}/pair", json={"code": code}).status_code == 403
        code = c.post(f"{API}/pairing/start").json()["code"]
        now[0] += 299
        assert c.post(f"{API}/pair", json={"code": code}).status_code == 200


def test_wrong_codes_lock_pairing_out(client):
    code = client.post(f"{API}/pairing/start").json()["code"]
    wrong = "000000" if code != "000000" else "111111"
    statuses = [client.post(f"{API}/pair", json={"code": wrong}).status_code for _ in range(6)]
    assert statuses[:5] == [403] * 5
    assert statuses[5] == 429
    # The lockout also voided the live code.
    assert client.post(f"{API}/pair", json={"code": code}).status_code == 429


def test_paired_token_survives_a_restart(tmp_path):
    app = make_app(tmp_path)
    with TestClient(app, headers=AUTH) as c:
        code = c.post(f"{API}/pairing/start").json()["code"]
        token = TestClient(app).post(f"{API}/pair", json={"code": code}).json()["token"]
    stored = (tmp_path / "projects" / ".studio" / "tokens.json").read_text()
    assert token not in stored  # only the hash is kept
    restarted = TestClient(make_app(tmp_path))
    ok = restarted.get(f"{API}/projects", headers={"Authorization": f"Bearer {token}"})
    assert ok.status_code == 200
