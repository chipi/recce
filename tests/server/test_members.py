"""Members, isolation between them, invitations and removal (RFC-0021 sections 1 and 2)."""

import hashlib
import json
import sqlite3

import pytest
import scene
from fastapi.testclient import TestClient

from recon.server import ServerConfig, create_app
from recon.server.coordinator import SCHEMA_VERSION
from recon.server.members import RemovedError
from recon.service.tls import load_or_create
from recon.share import build_bundle
from recon.stages import STAGES

B = "/server/v1"
ADDRESS = "https://render.example.net:8711"
NAMES = {
    "mesh/tsdf": ("mesh_ply", "mesh_glb"),
    "mesh/textured": ("texture_stats",),
    "datasheet/full": ("datasheet",),
}


def _sha(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


@pytest.fixture
def tls(tmp_path):
    return load_or_create(tmp_path / "tls", ["render.example.net"])


@pytest.fixture
def app(tmp_path, clock, tls):
    cfg = ServerConfig(
        root=tmp_path / "s",
        bundles_dir=tmp_path / "b",
        tls_cert=tls.cert_path,
        tls_key=tls.key_path,
    )
    return create_app(cfg, clock)


def _client(app, token=None):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    return TestClient(app, base_url="http://testserver", headers=headers)


def _pair(app, role):
    c = _client(app)
    code = c.post(f"{B}/pairing/start", json={"role": role}).json()["code"]
    got = c.post(f"{B}/pair", json={"code": code, "client_name": role}).json()
    return _client(app, got["token"])


def _code(owner, name="alice") -> str:
    r = owner.post(f"{B}/invitations", json={"name": name, "address": ADDRESS})
    assert r.status_code == 200, r.text
    return r.json()["line"].rsplit(":", 2)[1]


def _join(app, owner, name):
    got = _client(app).post(f"{B}/invitations/redeem", json={"code": _code(owner, name)}).json()
    member = _client(app, got["token"])
    member.id, member.name = got["member_id"], name
    return member


@pytest.fixture
def owner(app):
    return _pair(app, "studio")


class Node:
    def __init__(self, app, client=None, name="x3", drops=True):
        self.client = client or _pair(app, "node")
        body = {
            "name": name,
            "stages": list(NAMES),
            "backends": ["cpu"],
            "versions": {s: STAGES[s].version for s in NAMES},
            "machine": {"drops_members_files": True} if drops else {},
        }
        self.agent = self.client.post(f"{B}/agents/register", json=body).json()["agent_id"]

    def lease(self):
        r = self.client.post(f"{B}/tasks/lease", json={"agent_id": self.agent})
        return None if r.status_code == 204 else r.json()

    def upload(self, task):
        """Outputs that follow from the inputs, as a real stage's do."""
        seed = json.dumps(task["inputs"], sort_keys=True)
        return {n: scene.put(self.client, f"{n}:{seed}".encode()) for n in NAMES[task["stage"]]}

    def complete(self, task, outputs):
        body = {"agent_id": self.agent, "outputs": outputs}
        return self.client.post(f"{B}/tasks/{task['task_id']}/complete", json=body)

    def run(self) -> list[str]:
        """Every task there is; the stages that were really run."""
        ran = []
        while task := self.lease():
            assert self.complete(task, self.upload(task)).status_code == 200
            ran.append(task["stage"])
        return ran


def _post_job(client, body=None):
    r = client.post(f"{B}/jobs", json=body or scene.upload_scene(client))
    assert r.status_code == 200, r.text
    return r.json()["job_id"]


def _share(client, mesh=b"glTF-alice") -> tuple[str, str]:
    bundle = scene.put(client, build_bundle(mesh, {}))
    r = client.post(f"{B}/shares", json={"bundle": bundle})
    assert r.status_code == 200, r.text
    return bundle, r.json()["share_id"]


def _files(app) -> set[str]:
    root = app.state.store.root
    return {p.name for p in root.rglob("*") if p.is_file()}


@pytest.fixture
def world(app, owner):
    """An owner, two members and a node; alice has a finished job and a share, and one queued."""
    alice, bob = _join(app, owner, "alice"), _join(app, owner, "bob")
    node = Node(app)
    body = scene.upload_scene(alice)
    job = _post_job(alice, body)
    node.run()
    output = alice.get(f"{B}/jobs/{job}").json()["outputs"]["datasheet"]
    bundle, share = _share(alice)
    queued = _post_job(alice, scene.upload_scene(alice, n=5))
    node_id = owner.get(f"{B}/nodes").json()["nodes"][0]["id"]
    return {
        "owner": owner,
        "alice": alice,
        "bob": bob,
        "node": node,
        "body": body,
        "job": job,
        "queued": queued,
        "output": output,
        "bundle": bundle,
        "share": share,
        "node_id": node_id,
    }


# A2: every rule


REFUSED = [
    ("bob", "head", "blobs/{output}", None, 404),
    ("bob", "get", "blobs/{output}", None, 404),
    ("bob", "head", "blobs/{bundle}", None, 404),
    ("bob", "get", "jobs/{job}", None, 404),
    ("bob", "post", "jobs/{queued}/cancel", None, 404),
    ("bob", "delete", "shares/{share}", None, 404),
    ("bob", "post", "shares", {"bundle": "{bundle}"}, 400),
    ("bob", "post", "nodes/{node_id}/pause", None, 403),
    ("bob", "post", "nodes/{node_id}/resume", None, 403),
    ("bob", "delete", "nodes/{node_id}", None, 403),
    ("bob", "get", "members", None, 403),
    ("bob", "get", "invitations", None, 403),
    ("bob", "post", "invitations", {"name": "x", "address": ADDRESS}, 403),
    ("bob", "delete", "invitations/0123456789abcdef", None, 403),
    ("bob", "delete", "members/owner", None, 403),
    ("owner", "head", "blobs/{output}", None, 404),
    ("owner", "get", "blobs/{output}", None, 404),
    ("owner", "delete", "shares/{share}", None, 404),
    ("owner", "post", "shares", {"bundle": "{bundle}"}, 400),
]


@pytest.mark.parametrize(("who", "method", "path", "body", "status"), REFUSED)
def test_what_is_anothers_is_refused(world, who, method, path, body, status):
    sent = None if body is None else {k: v.format(**world) for k, v in body.items()}
    r = world[who].request(method.upper(), f"{B}/{path.format(**world)}", json=sent)
    assert r.status_code == status, r.text


def test_another_members_blob_looks_exactly_like_an_absent_one(world):
    bob, absent = world["bob"], "0" * 64
    for method in ("HEAD", "GET"):
        theirs = bob.request(method, f"{B}/blobs/{world['output']}")
        nothing = bob.request(method, f"{B}/blobs/{absent}")
        assert (theirs.status_code, theirs.content) == (nothing.status_code, nothing.content)
    theirs = bob.post(f"{B}/shares", json={"bundle": world["bundle"]})
    nothing = bob.post(f"{B}/shares", json={"bundle": absent})
    assert (theirs.status_code, theirs.json()) == (nothing.status_code, nothing.json())


def test_a_job_naming_anothers_hash_answers_as_for_an_absent_one(world):
    bob, hash_ = world["bob"], world["body"]["inputs"]["preview"]
    body = scene.upload_scene(bob, n=3)
    body["inputs"]["preview"] = hash_
    theirs = bob.post(f"{B}/jobs", json=body)
    assert theirs.status_code == 400
    assert theirs.json()["detail"] == f"blobs not uploaded: {[hash_]}"


def test_sending_the_bytes_grants_them(world):
    bob = world["bob"]
    data = world["alice"].get(f"{B}/blobs/{world['output']}").content
    assert bob.put(f"{B}/blobs/{world['output']}", content=data).status_code == 201
    assert bob.get(f"{B}/blobs/{world['output']}").content == data


def test_no_member_gets_anothers_cached_result(world):
    bob, node = world["bob"], world["node"]
    node.run()  # alice's queued job
    job = _post_job(bob, scene.upload_scene(bob))  # the very inputs alice had
    assert bob.get(f"{B}/jobs/{job}").json()["progress"] == 0
    assert node.run() == ["mesh/tsdf", "mesh/textured", "datasheet/full"]
    again = _post_job(bob, scene.upload_scene(bob))
    stages = bob.get(f"{B}/jobs/{again}").json()["stages"]
    assert [s["state"] for s in stages][:2] == ["done", "done"]  # their own are reused


def test_a_nodes_result_is_granted_to_the_jobs_member_only(world):
    owner, alice, bob = world["owner"], world["alice"], world["bob"]
    assert alice.get(f"{B}/blobs/{world['output']}").status_code == 200
    assert bob.get(f"{B}/blobs/{world['output']}").status_code == 404
    assert owner.get(f"{B}/blobs/{world['output']}").status_code == 404


def test_the_list_of_jobs(world):
    owner, alice, bob = world["owner"], world["alice"], world["bob"]
    mine = _post_job(bob, scene.upload_scene(bob, n=3))
    assert [j["job_id"] for j in bob.get(f"{B}/jobs").json()] == [mine]
    assert {j["job_id"] for j in alice.get(f"{B}/jobs").json()} == {world["job"], world["queued"]}
    every = owner.get(f"{B}/jobs").json()
    assert {j["job_id"] for j in every} == {world["job"], world["queued"], mine}
    for job in every:
        assert set(job) == {
            "job_id",
            "member_id",
            "member",
            "state",
            "stages",
            "counts",
            "created_at",
        }


def test_the_owner_sees_a_members_job_without_its_results(world):
    seen = world["owner"].get(f"{B}/jobs/{world['job']}?items=true").json()
    assert seen["state"] == "done" and seen["member"] == "alice"
    assert not {"outputs", "inventory", "error", "warnings", "spec"} & set(seen)
    assert set(seen["stages"][0]) == {"stage", "state"}
    assert world["output"] not in json.dumps(seen)


def test_the_owner_may_cancel_a_members_job(world):
    r = world["owner"].post(f"{B}/jobs/{world['queued']}/cancel")
    assert r.json() == {"job_id": world["queued"], "state": "cancelled"}


def test_the_switch_opens_blobs_jobs_and_shares_to_the_owner_and_nothing_else(world):
    owner, alice, bob = world["owner"], world["alice"], world["bob"]
    assert alice.patch(f"{B}/members/me", json={"allows_owner_access": True}).status_code == 200
    assert owner.get(f"{B}/blobs/{world['output']}").status_code == 200
    assert owner.head(f"{B}/blobs/{world['output']}").status_code == 404
    full = owner.get(f"{B}/jobs/{world['job']}").json()
    assert full["outputs"]["datasheet"] == world["output"]
    assert [s["share_id"] for s in owner.get(f"{B}/shares").json()] == [world["share"]]
    assert owner.post(f"{B}/shares", json={"bundle": world["bundle"]}).status_code == 400
    assert bob.get(f"{B}/blobs/{world['output']}").status_code == 404
    assert bob.get(f"{B}/shares").json() == []

    alice.patch(f"{B}/members/me", json={"allows_owner_access": False})
    assert owner.get(f"{B}/blobs/{world['output']}").status_code == 404
    assert "outputs" not in owner.get(f"{B}/jobs/{world['job']}").json()
    assert owner.get(f"{B}/shares").json() == []

    alice.patch(f"{B}/members/me", json={"allows_owner_access": True})
    assert owner.delete(f"{B}/shares/{world['share']}").status_code == 200


def test_a_member_sees_the_nodes_but_not_others_work(world):
    owner, alice, bob, node = world["owner"], world["alice"], world["bob"], world["node"]
    task = node.lease()  # alice's queued job
    mine = _post_job(bob, scene.upload_scene(bob, n=3))
    theirs = bob.get(f"{B}/nodes").json()
    assert theirs["nodes"][0]["state"] == "busy" and theirs["nodes"][0]["task"] is None
    assert not {"done", "failed"} & set(theirs["nodes"][0])
    assert [q["job_id"] for q in theirs["queue"]] == [mine]
    assert alice.get(f"{B}/nodes").json()["nodes"][0]["task"]["task_id"] == task["task_id"]
    assert alice.get(f"{B}/nodes").json()["queue"] == []
    full = owner.get(f"{B}/nodes").json()["nodes"][0]
    assert full["task"]["job_id"] == world["queued"] and full["done"] == 3


def test_a_member_cannot_act_as_a_node_and_health_says_members(world):
    bob = world["bob"]
    assert bob.post(f"{B}/tasks/lease", json={"agent_id": "x"}).status_code == 403
    assert "members" in bob.get(f"{B}/health").json()["features"]


def test_using_a_token_is_noted_at_most_once_a_minute(world, clock):
    owner, bob = world["owner"], world["bob"]

    def last():
        listed = {m["member_id"]: m for m in owner.get(f"{B}/members").json()}
        return listed[bob.id]["last_used"]

    bob.get(f"{B}/members/me")
    first = last()
    clock.now += 30
    bob.get(f"{B}/members/me")
    assert last() == first
    clock.now += 31
    bob.get(f"{B}/members/me")
    assert last() != first


# A token from before roles


def test_a_node_from_before_roles_is_a_node_from_the_next_start_on(app, owner, clock):
    app.state.coordinator.add_token(_sha("old-node"), "old")
    old = _client(app, "old-node")
    assert old.get(f"{B}/members").status_code == 200  # until it registers, it may be a Studio
    node = Node(app, old)
    for path in ("members", "invitations"):
        assert old.get(f"{B}/{path}").status_code == 403
    create_app(app.state.config, clock)  # the next start gives it its role

    alice = _join(app, owner, "alice")
    theirs = _post_job(alice)
    assert old.get(f"{B}/jobs/{theirs}").status_code == 403
    assert old.post(f"{B}/jobs/{theirs}/cancel").status_code == 403
    assert node.run() == ["mesh/tsdf", "mesh/textured", "datasheet/full"]
    output = alice.get(f"{B}/jobs/{theirs}").json()["outputs"]["datasheet"]
    # What it uploaded while working for her is not its own.
    assert old.get(f"{B}/blobs/{output}").status_code == 403
    assert old.head(f"{B}/blobs/{output}").status_code == 403
    # Nor is anything it uploads afterwards, a late result included.
    data = b"a late result"
    r = old.put(f"{B}/blobs/{scene.sha(data)}", content=data)
    assert r.status_code == 403 and scene.sha(data) not in _files(app)


# A1: a database from a server before members


def _schema_4(root):
    root.mkdir()
    db = sqlite3.connect(root / "server.sqlite")
    with db:
        db.executescript(
            "CREATE TABLE agents (agent_id TEXT PRIMARY KEY, name TEXT, backends TEXT,"
            " memory_gb REAL, stages TEXT, registered_at REAL, last_seen REAL,"
            " token_sha256 TEXT, machine TEXT, versions TEXT);"
            "CREATE TABLE jobs (job_id TEXT PRIMARY KEY, kind TEXT, recipe TEXT, spec TEXT,"
            " state TEXT, outputs TEXT, error TEXT, created_at REAL, inventory TEXT);"
            "CREATE TABLE tasks (task_id TEXT PRIMARY KEY, job_id TEXT, seq INTEGER,"
            " stage TEXT, inputs TEXT, params TEXT, state TEXT, agent_id TEXT,"
            " lease_expires REAL, attempts INTEGER DEFAULT 0, outputs TEXT, error TEXT,"
            " created_at REAL, cache_key TEXT, holders TEXT, produced_by TEXT, sizes TEXT);"
            "CREATE TABLE tokens (token_sha256 TEXT PRIMARY KEY, client_name TEXT,"
            " created_at REAL, paused INTEGER DEFAULT 0, role TEXT);"
            "CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);"
            "CREATE TABLE attempts (task_id TEXT, attempt INTEGER, node TEXT,"
            " started_at REAL, ended_at REAL, ending TEXT);"
            "INSERT INTO meta VALUES ('schema', '4');"
        )
        for token, role in (("studio", "studio"), ("shared", None), ("node", "node")):
            db.execute("INSERT INTO tokens VALUES (?,?,1.0,0,?)", (_sha(token), token, role))
        db.execute("INSERT INTO tokens VALUES (?,?,1.0,0,NULL)", (_sha("oldnode"), "oldnode"))
        db.execute(
            "INSERT INTO agents VALUES ('a','x3','[]',NULL,'[]',1.0,1.0,?,'{}','{}')",
            (_sha("oldnode"),),
        )
        db.execute(
            "INSERT INTO jobs VALUES ('job-1','full_pass','e2e-1','{}','done','{}',NULL,1.0,NULL)"
        )
    db.close()


def test_a_database_from_before_members_is_migrated_once(tmp_path, clock):
    cfg = ServerConfig(root=tmp_path / "s", bundles_dir=tmp_path / "b")
    _schema_4(cfg.root)
    data = b"a photograph"
    held = cfg.root / "blobs" / scene.sha(data)[:2] / scene.sha(data)
    held.parent.mkdir(parents=True)
    held.write_bytes(data)
    share = "a" * 32
    (cfg.bundles_dir / share).mkdir(parents=True)

    app = create_app(cfg, clock)
    for token in ("studio", "shared"):
        client = _client(app, token)
        assert client.get(f"{B}/blobs/{scene.sha(data)}").content == data
        assert [j["job_id"] for j in client.get(f"{B}/jobs").json()] == ["job-1"]
        assert client.get(f"{B}/members").status_code == 200
        assert [s["share_id"] for s in client.get(f"{B}/shares").json()] == [share]
    assert _client(app, "oldnode").get(f"{B}/members").status_code == 403
    assert _client(app, "node").get(f"{B}/jobs").status_code == 403

    later = b"left on disk by hand"
    stray = cfg.root / "blobs" / scene.sha(later)[:2] / scene.sha(later)
    stray.parent.mkdir(parents=True, exist_ok=True)
    stray.write_bytes(later)
    again = create_app(cfg, clock)
    assert _client(again, "studio").get(f"{B}/blobs/{scene.sha(later)}").status_code == 404
    db = sqlite3.connect(cfg.root / "server.sqlite")
    assert db.execute("SELECT value FROM meta WHERE key='schema'").fetchone()[0] == str(
        SCHEMA_VERSION
    )
    assert db.execute("SELECT member_id, role FROM members").fetchall() == [("owner", "owner")]
    assert dict(db.execute("SELECT client_name, member_id FROM tokens").fetchall()) == {
        "studio": "owner",
        "shared": "owner",
        "oldnode": None,
        "node": None,
    }
    assert dict(db.execute("SELECT client_name, role FROM tokens").fetchall()) == {
        "studio": "studio",
        "shared": "studio",
        "oldnode": "node",
        "node": "node",
    }


# A3: invitations


def test_the_invitation_line_pins_the_certificate(owner, tls):
    r = owner.post(f"{B}/invitations", json={"name": "alice", "address": ADDRESS + "/"}).json()
    head, code, pin = r["line"].rsplit(":", 2)
    assert head == f"recce-invite:v1:{ADDRESS}" and len(code) >= 22
    assert pin == tls.pin and pin.startswith("sha256/")
    assert r["expires_at"].endswith("Z")


def test_a_server_without_a_certificate_invites_nobody(tmp_path):
    app = create_app(ServerConfig(root=tmp_path / "plain"))
    r = _pair(app, "studio").post(f"{B}/invitations", json={"name": "a", "address": ADDRESS})
    assert r.status_code == 409
    assert r.json()["detail"] == (
        "this server has no certificate: start it with TLS to invite a Studio"
    )


def test_a_certificate_without_its_key_stops_the_server(tmp_path, tls):
    with pytest.raises(ValueError, match="key"):
        create_app(ServerConfig(root=tmp_path / "half", tls_cert=tls.cert_path))


@pytest.mark.parametrize(
    "address",
    [
        "http://render.example.net:8711",
        "https://127.0.0.1:8711",
        "https://127.1",
        "https://localhost:8711",
        "https://[::1]:8711",
        "https://[::ffff:127.0.0.1]",
        "https://0.0.0.0:8711",
        "https://user@render.example.net",
        "https://render.example.net?x=1",
        "render.example.net:8711",
        "https://render example.net",
        "https://render.example.net:port",
    ],
)
def test_an_address_a_friend_cannot_use_is_refused(owner, address):
    r = owner.post(f"{B}/invitations", json={"name": "a", "address": address})
    assert r.status_code == 422, r.text


def test_a_code_works_once_and_unknown_expired_and_used_answer_alike(app, owner, clock):
    anyone = _client(app)
    used, late = _code(owner, "a"), _code(owner, "b")
    first = anyone.post(f"{B}/invitations/redeem", json={"code": used, "name": "Ana"})
    assert first.status_code == 200 and first.json()["server_name"] == "recce-server"
    assert _client(app, first.json()["token"]).get(f"{B}/members/me").json()["name"] == "Ana"
    clock.now += 24 * 3600
    answers = [
        anyone.post(f"{B}/invitations/redeem", json={"code": c}) for c in (used, late, "unknown")
    ]
    assert {(r.status_code, r.text) for r in answers} == {(403, answers[0].text)}
    listed = owner.get(f"{B}/invitations").json()
    assert [(i["name"], i["expired"], i["used_at"] is not None) for i in listed] == [
        ("a", False, True),
        ("b", True, False),
    ]


def test_a_withdrawn_invitation_is_dead(app, owner):
    code = _code(owner)
    [one] = owner.get(f"{B}/invitations").json()
    assert owner.delete(f"{B}/invitations/{one['id']}").status_code == 200
    assert owner.delete(f"{B}/invitations/{one['id']}").status_code == 404
    r = _client(app).post(f"{B}/invitations/redeem", json={"code": code})
    assert r.status_code == 403


def test_wrong_codes_are_limited_and_a_valid_one_still_works(app, owner, clock):
    anyone, code = _client(app), _code(owner)

    def wrong():
        return anyone.post(f"{B}/invitations/redeem", json={"code": "wrong"}).status_code

    assert [wrong() for _ in range(20)] == [403] * 20
    assert wrong() == 429
    assert anyone.post(f"{B}/invitations/redeem", json={"code": code}).status_code == 200
    clock.now += 61
    assert wrong() == 403


def test_the_code_is_not_stored(app, owner, tmp_path):
    code = _code(owner)
    for path in (tmp_path / "s").rglob("*"):
        if path.is_file():
            assert code.encode() not in path.read_bytes()


# A3: removal deletes


def _remove(world, who="alice"):
    return world["owner"].delete(f"{B}/members/{world[who].id}?confirm={world[who].name}")


def test_removal_asks_for_the_members_name(world):
    owner, alice = world["owner"], world["alice"]
    for query in ("", "?confirm=bob", "?confirm=Alice"):
        assert owner.delete(f"{B}/members/{alice.id}{query}").status_code == 409
    assert alice.get(f"{B}/jobs/{world['job']}").status_code == 200
    assert owner.delete(f"{B}/members/mbr-none?confirm=x").status_code == 404
    assert owner.delete(f"{B}/members/owner?confirm=owner").status_code == 409
    assert owner.post(f"{B}/members/me/leave?confirm=owner").status_code == 409


def test_removal_deletes_what_only_the_member_held(app, world, tmp_path):
    owner, alice, bob = world["owner"], world["alice"], world["bob"]
    owner_keeps = b"the owner has these bytes too"
    for client in (owner, alice):
        scene.put(client, owner_keeps)
    bob_has = alice.get(f"{B}/blobs/{world['output']}").content
    scene.put(bob, bob_has)
    before = _files(app)

    r = _remove(world)
    assert r.status_code == 200, r.text
    said = r.json()
    assert said["removed"] is True and said["jobs"] == 2 and said["shares"] == 1
    gone = before - _files(app)
    assert said["blobs"] == len(gone) > 0 and said["bytes"] > 0
    assert world["bundle"] in gone
    assert world["output"] not in gone and scene.sha(owner_keeps) not in gone
    assert owner.get(f"{B}/blobs/{scene.sha(owner_keeps)}").content == owner_keeps
    assert bob.get(f"{B}/blobs/{world['output']}").content == bob_has
    assert not (tmp_path / "b" / world["share"]).exists()

    assert alice.get(f"{B}/members/me").status_code == 401
    assert owner.get(f"{B}/jobs").json() == []
    assert owner.get(f"{B}/jobs/{world['job']}").status_code == 404
    listed = {m["member_id"]: m for m in owner.get(f"{B}/members").json()}
    stone = listed[alice.id]
    assert stone["name"] == "alice" and stone["removed_at"]
    assert stone["created_at"] is None and stone["last_used"] is None
    assert stone["deleted"] == {k: said[k] for k in ("jobs", "shares", "blobs", "bytes")}
    assert _remove(world).status_code == 404

    db = sqlite3.connect(tmp_path / "s" / "server.sqlite")
    for table in ("jobs", "blob_grants", "tokens", "shares", "invitations"):
        n = db.execute(f"SELECT COUNT(*) FROM {table} WHERE member_id=?", (alice.id,))  # noqa: S608
        assert n.fetchone()[0] == 0, table
    emptied = db.execute(
        "SELECT DISTINCT inputs, params, outputs, cache_key, state FROM tasks WHERE member_id=?",
        (alice.id,),
    ).fetchall()
    assert emptied == [("{}", "{}", None, None, "cancelled")]


def test_nobody_gets_a_removed_members_cached_results(world):
    owner, bob = world["owner"], world["bob"]
    _remove(world)
    for client in (owner, bob):
        job = _post_job(client, scene.upload_scene(client))
        assert client.get(f"{B}/jobs/{job}").json()["progress"] == 0


def test_a_task_running_when_its_member_is_removed_leaves_nothing(app, world):
    node = world["node"]
    task = node.lease()
    before = _files(app)
    outputs = node.upload(task)
    assert set(outputs.values()) <= _files(app)

    assert _remove(world).status_code == 200
    assert not set(outputs.values()) & _files(app)
    r = node.complete(task, outputs)
    assert r.status_code == 409, r.text
    beat = node.client.post(f"{B}/tasks/{task['task_id']}/heartbeat", json={"agent_id": node.agent})
    assert beat.status_code == 409
    late = node.client.put(f"{B}/blobs/{scene.sha(b'late')}", content=b"late")
    assert late.status_code == 403
    assert _files(app) <= before


def test_an_upload_that_outlives_its_member_is_deleted(app, world):
    coord, store, alice = app.state.coordinator, app.state.store, world["alice"]
    data = b"in flight"
    store.put(scene.sha(data), data)
    assert _remove(world).status_code == 200
    with pytest.raises(RemovedError, match=alice.id):
        coord.accept_upload(scene.sha(data), alice.id, "gone", True)
    assert not store.has(scene.sha(data))


def test_an_upload_whose_task_was_taken_away_is_deleted(app, world):
    data = b"the node's, late"
    app.state.store.put(scene.sha(data), data)
    assert app.state.coordinator.accept_upload(scene.sha(data), None, "gone", False) is False
    assert not app.state.store.has(scene.sha(data))


def test_a_member_leaves_by_the_same_rule(app, world):
    alice, owner = world["alice"], world["owner"]
    assert alice.post(f"{B}/members/me/leave").status_code == 409
    r = alice.post(f"{B}/members/me/leave?confirm=alice")
    assert r.status_code == 200 and r.json()["jobs"] == 2
    assert alice.get(f"{B}/members/me").status_code == 401
    assert world["output"] not in _files(app)
    assert owner.get(f"{B}/jobs").json() == []
