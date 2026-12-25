"""The server's logins: listed, ended, replaced by a Studio pairing again, and `recon server
logins` on the server's own machine."""

import hashlib
import sqlite3

import pytest
from fastapi.testclient import TestClient

from recon.server import ServerConfig, create_app, service
from recon.server.__main__ import main
from recon.server.coordinator import SCHEMA_VERSION
from recon.server.status import report
from recon.server.upgrade import backup_before_upgrade

B = "/server/v1"


def _sha(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


@pytest.fixture
def app(tmp_path, clock):
    return create_app(ServerConfig(root=tmp_path / "s", bundles_dir=tmp_path / "b"), clock)


def _client(app, token=None):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    return TestClient(app, base_url="http://testserver", headers=headers)


def _paired(app, role="studio", name=None, **body):
    c = _client(app)
    code = c.post(f"{B}/pairing/start", json={"role": role}).json()["code"]
    got = c.post(f"{B}/pair", json={"code": code, "client_name": name or role} | body)
    assert got.status_code == 200, got.text
    client = _client(app, got.json()["token"])
    client.token = got.json()["token"]
    return client


def _member(app, name="alice"):
    code = app.state.coordinator.invite(name)[0]
    token = _client(app).post(f"{B}/invitations/redeem", json={"code": code}).json()["token"]
    client = _client(app, token)
    client.token = token
    return client


def _register(node):
    node.post(f"{B}/agents/register", json={"name": "x3", "stages": []}).raise_for_status()


def _logins(owner) -> dict:
    return {x["client_name"]: x for x in owner.get(f"{B}/logins").json()}


def test_the_owners_studios_and_the_nodes_are_listed_and_members_only_counted(app, clock):
    mine = _paired(app, name="desk")
    _paired(app, "node", name="x3")
    app.state.coordinator.add_token(_sha("old"), "studio-dev")
    alice = _member(app)
    listed = _logins(mine)
    assert {n: (x["role"], x["member_id"], x["current"]) for n, x in listed.items()} == {
        "desk": ("studio", "owner", True),
        "x3": ("node", None, False),
        "studio-dev": ("studio", "owner", False),
    }
    assert listed["desk"]["created_at"] and listed["desk"]["last_used"]
    assert listed["x3"]["last_used"] is None
    ids = [x["login_id"] for x in listed.values()]
    assert len(set(ids)) == 3 and all(len(i) == 16 for i in ids)
    for token in (mine.token, "old"):
        assert not any(i in _sha(token) or i in token for i in ids)
    members = {m["name"]: m["logins"] for m in mine.get(f"{B}/members").json()}
    assert members == {"owner": 2, "alice": 1}
    assert alice.get(f"{B}/logins").status_code == 403


def test_a_removed_login_is_shut_out_at_once(app):
    mine, other = _paired(app, name="desk"), _paired(app, name="laptop")
    assert other.get(f"{B}/jobs").status_code == 200
    gone = _logins(mine)["laptop"]["login_id"]
    assert mine.delete(f"{B}/logins/{gone}").json() == {"removed": True}
    assert other.get(f"{B}/jobs").status_code == 401
    assert list(_logins(mine)) == ["desk"]
    assert mine.delete(f"{B}/logins/{gone}").status_code == 404


def test_the_three_refusals(app):
    mine = _paired(app, name="desk")
    node = _paired(app, "node", name="x3")
    app.state.coordinator.add_token(_sha("old-node"), "old-node")
    _register(_client(app, "old-node"))
    listed = _logins(mine)
    r = mine.delete(f"{B}/logins/{listed['desk']['login_id']}")
    assert (r.status_code, r.json()["detail"]) == (409, "this is the login you are using")
    for name in ("x3", "old-node"):
        r = mine.delete(f"{B}/logins/{listed[name]['login_id']}")
        assert r.status_code == 409 and "unpair" in r.json()["detail"]
    local = _client(app)
    r = local.delete(f"{B}/local/logins/{listed['desk']['login_id']}")
    assert r.status_code == 409 and "last" in r.json()["detail"]
    assert node.get(f"{B}/health").status_code == 200
    assert len(_logins(mine)) == 3


def test_a_members_login_is_not_removed_by_its_id(app):
    mine = _paired(app)
    alice = _member(app)
    db = app.state.coordinator._db
    theirs = db.execute("SELECT login_id FROM tokens WHERE member_id != 'owner'").fetchone()[0]
    assert mine.delete(f"{B}/logins/{theirs}").status_code == 404
    assert alice.get(f"{B}/members/me").status_code == 200


def test_the_local_routes_are_for_the_servers_own_machine(app):
    mine = _paired(app)
    far = TestClient(app, client=("10.0.0.9", 5), headers=mine.headers)
    forwarded = {"X-Forwarded-For": "10.0.0.9"}
    assert far.get(f"{B}/local/logins").status_code == 403
    assert _client(app).get(f"{B}/local/logins", headers=forwarded).status_code == 403
    assert _client(app).get(f"{B}/logins").status_code == 401


def test_last_used_moves_at_most_once_a_minute(app, clock):
    mine, other = _paired(app, name="desk"), _paired(app, name="laptop")

    def seen():
        return _logins(mine)["laptop"]["last_used"]

    assert seen() is None
    other.get(f"{B}/jobs")
    first = seen()
    clock.now += 30
    other.get(f"{B}/jobs")
    assert seen() == first
    clock.now += 31
    other.get(f"{B}/jobs")
    assert seen() > first


def _replacing(app, old: str, role="studio"):
    c = _client(app)
    code = c.post(f"{B}/pairing/start", json={"role": role}).json()["code"]
    body = {"code": code, "client_name": "again"}
    return c.post(f"{B}/pair", json=body | {"replaces": old}), body


def test_a_studio_pairing_again_replaces_its_login(app):
    old = _paired(app, name="desk")
    new = _paired(app, name="desk-again", replaces=old.token)
    assert old.get(f"{B}/jobs").status_code == 401
    assert list(_logins(new)) == ["desk-again"]


def test_replaces_that_a_studios_code_may_not_take(app):
    mine = _paired(app, name="desk")
    node = _paired(app, "node", name="x3")
    alice = _member(app)
    for token in ("not-a-token", node.token, alice.token):
        r, body = _replacing(app, token)
        assert r.status_code == 409, r.text
        assert len(_logins(mine)) == 2 and alice.get(f"{B}/members/me").status_code == 200
    assert _client(app).post(f"{B}/pair", json=body).status_code == 200  # the code was not spent
    assert len(_logins(mine)) == 3


def test_a_nodes_code_takes_no_studios_login_with_it(app):
    mine = _paired(app, name="desk")
    r, _ = _replacing(app, mine.token, "node")
    assert r.status_code == 200
    assert mine.get(f"{B}/logins").status_code == 200


def test_a_link_by_token_retires_the_old_login_by_holding_both(app):
    first, second = _paired(app, name="desk"), _paired(app, name="desk-again")
    node = _paired(app, "node", name="x3")
    alice = _member(app)

    def replace(client, token):
        return client.post(f"{B}/logins/replace", json={"replaces": token}).status_code

    for client, token in (
        (second, "not-a-token"),
        (second, node.token),
        (second, alice.token),
        (second, second.token),
        (alice, first.token),
    ):
        assert replace(client, token) == 409
    assert len(_logins(second)) == 3
    assert replace(second, first.token) == 200
    assert first.get(f"{B}/jobs").status_code == 401


def _schema_5(root):
    root.mkdir()
    db = sqlite3.connect(root / "server.sqlite")
    with db:
        db.executescript(
            "CREATE TABLE tokens (token_sha256 TEXT PRIMARY KEY, client_name TEXT,"
            " created_at REAL, paused INTEGER DEFAULT 0, role TEXT, member_id TEXT);"
            "CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);"
            "INSERT INTO meta VALUES ('schema', '5');"
        )
        for name in ("studio-dev", "x3-studio"):
            db.execute("INSERT INTO tokens VALUES (?,?,1.0,0,NULL,'owner')", (_sha(name), name))
    db.close()


def test_a_schema_5_database_gets_ids_and_is_backed_up_first(tmp_path, clock):
    cfg = ServerConfig(root=tmp_path / "s", bundles_dir=tmp_path / "b")
    _schema_5(cfg.root)
    copy = backup_before_upgrade(cfg.root)
    assert copy.name.startswith(f"server.sqlite.before-schema{SCHEMA_VERSION}-")
    app = create_app(cfg, clock)
    listed = _logins(_client(app, "studio-dev"))
    ids = {x["login_id"] for x in listed.values()}
    assert len(ids) == 2 and None not in ids
    assert listed["x3-studio"]["last_used"] is None
    again = create_app(cfg, clock)
    assert {x["login_id"] for x in _logins(_client(again, "studio-dev")).values()} == ids
    db = sqlite3.connect(cfg.root / "server.sqlite")
    stored = db.execute("SELECT value FROM meta WHERE key='schema'").fetchone()
    assert stored == (str(SCHEMA_VERSION),)


@pytest.fixture
def stopped(tmp_path, monkeypatch):
    """A data folder whose server does not run, with two owner logins and a member."""
    monkeypatch.setattr(service, "load", lambda: None)
    root = tmp_path / "s"
    app = create_app(ServerConfig(root=root, bundles_dir=tmp_path / "b"))
    _paired(app, name="desk"), _paired(app, name="laptop"), _member(app)
    # A port nothing listens on: the command must never reach a server of this machine.
    return app, ["--dir", str(root), "--port", "1"]


def test_the_command_lists_and_revokes_with_the_server_stopped(stopped, capsys):
    app, where = stopped
    assert main(["logins", *where]) == 0
    out = capsys.readouterr().out
    assert "desk" in out and "laptop" in out and "member alice: 1 login(s)" in out
    ids = {x["client_name"]: x["login_id"] for x in app.state.coordinator.logins()}
    assert main(["logins", "revoke", ids["laptop"], *where]) == 0
    assert [x["client_name"] for x in app.state.coordinator.logins()] == ["desk"]
    assert main(["logins", "revoke", ids["desk"], *where]) == 1
    assert "last" in capsys.readouterr().err
    assert main(["logins", "revoke", "../x", *where]) == 1


def test_status_counts_the_owners_studio_logins(stopped):
    app, _ = stopped
    assert "owner's Studio logins: 2" in report(app.state.config.root, None)
