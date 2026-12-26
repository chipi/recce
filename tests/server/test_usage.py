"""Usage records, fair shares and the privacy of members' files on nodes (RFC-0021 sections 3, 5
and 6)."""

import hashlib
import itertools
import json
import os
import sqlite3
from collections import Counter
from datetime import datetime

import pytest
import scene
from test_members import NAMES, B, Node, _files, _join, _pair, _post_job, _sha

from recon.agent import Agent
from recon.server import ServerConfig, create_app
from recon.server.coordinator import SCHEMA_VERSION
from recon.server.upgrade import backup_before_upgrade
from recon.service.tls import load_or_create
from recon.stages import STAGES, datasheet


@pytest.fixture
def app(tmp_path, clock):
    tls = load_or_create(tmp_path / "tls", ["render.example.net"])
    cfg = ServerConfig(
        root=tmp_path / "s",
        bundles_dir=tmp_path / "b",
        tls_cert=tls.cert_path,
        tls_key=tls.key_path,
        server_name="attic",
    )
    return create_app(cfg, clock)


@pytest.fixture
def owner(app):
    return _pair(app, "studio")


def _scene(client, n):
    """A job of `n` photographs: another `n`, other documents, so nothing is reused."""
    return _post_job(client, scene.upload_scene(client, n=n))


def _state(client, job, stage="mesh/tsdf"):
    stages = client.get(f"{B}/jobs/{job}").json()["stages"]
    return next(s for s in stages if s["stage"] == stage)


def _usage(client, **params):
    r = client.get(f"{B}/usage", params=params)
    assert r.status_code == 200, r.text
    return r.json()


def _finish(node, task, clock, seconds=10.0, peak=None):
    clock.now += seconds
    body = {"agent_id": node.agent, "outputs": node.upload(task)}
    if peak:
        body["peak_rss_bytes"] = peak
    r = node.client.post(f"{B}/tasks/{task['task_id']}/complete", json=body)
    assert r.status_code == 200, r.text


def _fail(node, task, error, **more):
    body = {"agent_id": node.agent, "error": error} | more
    assert node.client.post(f"{B}/tasks/{task['task_id']}/fail", json=body).status_code == 200


# Usage records


def _rows(app) -> dict:
    found = app.state.coordinator._db.execute("SELECT * FROM usage").fetchall()
    return {(r["node"], r["outcome"]): dict(r) for r in found}


def test_a_row_per_attempt_with_its_member_node_and_outcome(app, owner, clock):
    alice = _join(app, owner, "alice")
    x3, mac = Node(app, name="x3"), Node(app, name="mac")
    job = _scene(alice, 4)

    task = x3.lease()
    clock.now += 7
    _fail(x3, task, "StageMemoryError: too large", retryable=True, not_this_node=True,
          peak_rss_bytes=5_000)  # fmt: skip
    task = mac.lease()
    clock.now += 100  # past the lease
    lapsed_after = mac.client.app.state.coordinator.lease_s
    assert owner.get(f"{B}/jobs/{job}").status_code == 200  # the lapse is collected
    task = mac.lease() or x3.lease()
    _finish(mac, task, clock, 12, peak=9_000)

    rows = _rows(app)
    assert set(rows) == {("x3", "memory"), ("mac", "lapsed"), ("mac", "done")}
    memory, lapsed, done = (rows[k] for k in (("x3", "memory"), ("mac", "lapsed"),
                                              ("mac", "done")))  # fmt: skip
    member = next(m for m in app.state.coordinator.members() if m["name"] == "alice")
    assert {(r["member_id"], r["job_id"], r["stage"]) for r in rows.values()} == {
        (member["member_id"], job, "mesh/tsdf")
    }
    assert (memory["wall_s"], memory["peak_bytes"], memory["output_bytes"]) == (7, 5_000, 0)
    # A lapsed attempt used the node until its lease ran out, not until someone looked.
    assert lapsed["wall_s"] == lapsed_after
    assert done["wall_s"] == 12 and done["peak_bytes"] == 9_000 and done["output_bytes"] > 0
    assert done["input_bytes"] == memory["input_bytes"] > 0
    assert done["ended_at"] - done["started_at"] == 12
    total = _usage(owner)["totals"]
    assert total["attempts"] == 3 and total["jobs"] == 1
    month = owner.get(f"{B}/members").json()
    assert {m["name"]: m["usage_month"]["attempts"] for m in month} == {"owner": 0, "alice": 3}


def test_failed_and_cancelled_attempts_are_counted(app, owner, clock):
    node = Node(app)
    _scene(owner, 3)
    task = node.lease()
    clock.now += 3
    _fail(node, task, "ValueError: broken")
    job = _scene(owner, 4)
    node.lease()
    clock.now += 4
    owner.post(f"{B}/jobs/{job}/cancel")
    found = _usage(owner)["totals"]
    assert found["outcomes"] == {"failed": 1, "cancelled": 1} and found["wall_s"] == 7


def test_a_beat_after_a_pause_takes_the_lapse_back(app, owner, clock):
    node = Node(app)
    _scene(owner, 3)
    task = node.lease()
    clock.now += 100
    owner.get(f"{B}/nodes")
    assert _usage(owner)["totals"]["outcomes"] == {"lapsed": 1}
    beat = node.client.post(f"{B}/tasks/{task['task_id']}/heartbeat", json={"agent_id": node.agent})
    assert beat.status_code == 200
    assert _usage(owner)["totals"]["attempts"] == 0
    _finish(node, task, clock, 1)
    assert _usage(owner)["totals"] | {"wall_s": 101} == _usage(owner)["totals"]


def test_from_to_and_the_dimensions(app, owner, clock):
    node = Node(app)
    clock.now = datetime.fromisoformat("2026-11-30T12:00:00+00:00").timestamp()
    _scene(owner, 3)
    _finish(node, node.lease(), clock)
    clock.now = datetime.fromisoformat("2026-12-02T12:00:00+00:00").timestamp()
    _finish(node, node.lease(), clock)
    rows = _usage(owner, by="month")["rows"]
    assert [(r["month"], r["attempts"]) for r in rows] == [("2026-11", 1), ("2026-12", 1)]
    assert _usage(owner, **{"from": "2026-12-01"})["totals"]["attempts"] == 1
    assert _usage(owner, to="2026-12-01")["totals"]["attempts"] == 1
    assert owner.get(f"{B}/usage", params={"by": "file"}).status_code == 422
    assert owner.get(f"{B}/usage", params={"from": "last week"}).status_code == 422


def test_a_member_sees_its_own_usage_and_nothing_of_others(app, owner, clock):
    alice, bob = _join(app, owner, "alice"), _join(app, owner, "bob")
    node = Node(app, name="x3")
    jobs = [_scene(owner, 3), _scene(alice, 4), _scene(bob, 5)]
    for _ in range(3):
        _finish(node, node.lease(), clock)
    ids = {m["name"]: m["member_id"] for m in owner.get(f"{B}/members").json()}
    for by in ("member", "month", "stage", "node", "month,stage,node"):
        said = bob.get(f"{B}/usage", params={"by": by})
        assert said.status_code == 200
        assert {r["member"] for r in said.json()["rows"]} == {"bob"}
        assert said.json()["totals"]["attempts"] == 1
        for hidden in (ids["alice"], ids["owner"], "alice", jobs[0], jobs[1]):
            assert hidden not in said.text
    for path in ("members", "settings/queue"):
        assert bob.get(f"{B}/{path}").status_code == 403
    assert bob.patch(f"{B}/members/{ids['bob']}", json={"weight": 9}).status_code == 403
    assert bob.put(f"{B}/settings/queue", json={}).status_code == 403
    assert bob.get(f"{B}/settings/scores").status_code == 403
    assert bob.put(f"{B}/settings/scores", json={"on": False}).status_code == 403
    assert node.client.get(f"{B}/usage").status_code == 403


def test_every_answer_a_member_gets_while_others_wait_names_nobody(app, owner, clock):
    alice, bob = _join(app, owner, "alice"), _join(app, owner, "bob")
    node = Node(app, name="x3")
    theirs = [_scene(alice, 3), _scene(alice, 4)]
    node.lease()
    mine = _scene(bob, 5)
    ids = {m["name"]: m["member_id"] for m in owner.get(f"{B}/members").json()}
    job, nodes = bob.get(f"{B}/jobs/{mine}"), bob.get(f"{B}/nodes")
    # One of alice's runs; bob's turn comes before her second.
    assert _state(bob, mine)["reason"] == "1 task of other members ahead on x3"
    assert [q["standing"] for q in nodes.json()["queue"]] == ["1 task of other members ahead on x3"]
    assert nodes.json()["nodes"][0]["task"] is None and "warning" not in nodes.json()["nodes"][0]
    for said in (job.text, nodes.text, bob.get(f"{B}/jobs").text, bob.get(f"{B}/usage").text):
        for hidden in (ids["alice"], "alice", *theirs):
            assert hidden not in said
    assert "reason" not in _state(owner, theirs[1])


def test_a_removed_member_keeps_totals_without_ids(app, owner, clock, tmp_path):
    alice = _join(app, owner, "alice")
    node = Node(app, name="x3")
    jobs = [_scene(alice, 3), _scene(alice, 4)]
    _finish(node, node.lease(), clock, 20, peak=4_000)
    node.lease()  # still running when she is removed
    clock.now += 5
    before = _usage(owner)["totals"]
    ids = {m["name"]: m["member_id"] for m in owner.get(f"{B}/members").json()}
    owner.delete(f"{B}/members/{ids['alice']}", params={"confirm": "alice"})
    (row,) = _usage(owner)["rows"]
    assert row["member"] == "alice" and row["wall_s"] == 25 and row["jobs"] == 2
    assert row["attempts"] == before["attempts"] + 1
    assert row["outcomes"] == {"done": 1, "cancelled": 1}
    assert (row["input_bytes"], row["output_bytes"], row["peak_bytes"]) == (0, 0, None)
    db = sqlite3.connect(tmp_path / "s" / "server.sqlite")
    named = db.execute(
        "SELECT job_id, task_id, node, attempt_id, input_bytes, output_bytes, peak_bytes FROM usage"
    ).fetchall()
    assert named and all(set(r) == {None} for r in named)
    assert not set(jobs) & {r[0] for r in db.execute("SELECT job_id FROM usage")}


def _schema_6(app_root):
    db = sqlite3.connect(app_root / "server.sqlite")
    with db:
        db.execute("DROP TABLE usage")
        db.execute("ALTER TABLE members DROP COLUMN weight")
        db.execute("ALTER TABLE members DROP COLUMN max_running_jobs")
        db.execute("UPDATE meta SET value='6' WHERE key='schema'")
    db.close()


def test_a_schema_6_database_is_backed_up_and_migrated(app, owner, clock, tmp_path):
    _join(app, owner, "alice")
    _schema_6(tmp_path / "s")
    copy = backup_before_upgrade(tmp_path / "s")
    assert copy.name.startswith("server.sqlite.before-schema10-") and SCHEMA_VERSION == 10
    again = create_app(app.state.config, clock)
    coord = again.state.coordinator
    assert [(m["name"], m["weight"], m["max_running_jobs"]) for m in coord.members()] == [
        ("owner", 1, None),
        ("alice", 1, None),
    ]
    assert coord.usage()["rows"] == []


# Fair shares


def _limits(owner, name, **limits):
    ids = {m["name"]: m["member_id"] for m in owner.get(f"{B}/members").json()}
    r = owner.patch(f"{B}/members/{ids[name]}", json=limits)
    assert r.status_code == 200, r.text
    return r.json()


def test_the_member_who_used_least_goes_next(app, owner, clock):
    alice, bob = _join(app, owner, "alice"), _join(app, owner, "bob")
    node = Node(app)
    first, second = _scene(alice, 3), _scene(alice, 4)
    bobs = _scene(bob, 5)
    task = node.lease()
    assert _state(alice, first)["state"] == "running"  # nobody has used any: the oldest
    _finish(node, task, clock, 100)
    node.lease()
    assert _state(bob, bobs)["state"] == "running"
    assert _state(alice, second)["state"] == "queued"


def test_a_weight_divides_the_usage(app, owner, clock):
    alice, bob = _join(app, owner, "alice"), _join(app, owner, "bob")
    node = Node(app)
    assert _limits(owner, "alice", weight=10)["weight"] == 10
    for n in (3, 4):
        _scene(alice, n)
    bobs = _scene(bob, 5)
    _finish(node, node.lease(), clock, 100)  # alice's: 100 s of 10 shares
    _finish(node, node.lease(), clock, 20)  # bob's: 20 s of one
    _scene(bob, 6)
    node.lease()
    assert bob.get(f"{B}/jobs/{bobs}").json()["progress"] > 0
    assert _usage(owner)["totals"]["attempts"] == 2
    assert owner.get(f"{B}/jobs").json()[2]["stages"][0]["state"] == "running"  # alice's second


def test_a_cap_holds_a_second_job_back_with_its_reason(app, owner, clock):
    alice = _join(app, owner, "alice")
    node, other = Node(app, name="x3"), Node(app, name="mac")
    first, second = _scene(alice, 3), _scene(alice, 4)
    assert _limits(owner, "alice", max_running_jobs=1)["max_running_jobs"] == 1
    task = node.lease()
    assert other.lease() is None
    assert _state(alice, second)["reason"] == "waiting: your limit of 1 running job"
    assert _state(owner, second).get("reason") is None  # not the owner's to read without leave
    (queued,) = alice.get(f"{B}/nodes").json()["queue"]
    assert queued["reason"] == "waiting: your limit of 1 running job" and queued["can_run"] == []
    (seen,) = owner.get(f"{B}/nodes").json()["queue"]
    assert seen["reason"] == "waiting: the member's limit of 1 running job"
    _finish(node, task, clock)
    assert other.lease() is not None
    assert first != second
    _limits(owner, "alice", max_running_jobs=None)
    assert node.lease() is not None


def test_the_owners_hours_hold_members_back(app, owner, clock):
    alice = _join(app, owner, "alice")
    node = Node(app)
    clock.now = datetime(2026, 12, 25, 23, 30).timestamp()  # the server's local time
    body = {"window_hours": 24, "owner_hours": {"from": "22:00", "to": "06:00"}}
    assert owner.put(f"{B}/settings/queue", json=body).json() == body
    theirs = _scene(alice, 3)
    assert node.lease() is None
    assert _state(alice, theirs)["reason"] == "waiting: the owner's hours until 06:00"
    mine = _scene(owner, 4)
    assert node.lease() is not None
    assert _state(owner, mine)["state"] == "running"
    clock.now = datetime(2026, 12, 26, 6, 0).timestamp()
    assert node.lease() is not None
    same = {"window_hours": 24, "owner_hours": {"from": "06:00", "to": "06:00"}}
    assert owner.put(f"{B}/settings/queue", json=same).status_code == 422


def test_one_member_is_served_oldest_first_whatever_its_usage(app, owner, clock):
    node = Node(app)
    jobs = [_scene(owner, n) for n in (3, 4, 5)]
    order = []
    while task := node.lease():
        order.append((task["stage"], task["params"].get("job_id")))
        _finish(node, task, clock, 1000)
    states = [owner.get(f"{B}/jobs/{j}").json()["state"] for j in jobs]
    assert states == ["done"] * 3
    stages = [stage for stage, _ in order]
    assert stages == [s for s in ("mesh/tsdf", "mesh/textured", "datasheet/full") for _ in jobs]


# How long each member's tasks take, and how many it wants.
LOADS = {"owner": 600, "heavy": 1800, "light": 120}


def _simulate(app, owner, clock, weights=None, day=86400):
    """Three members with standing work on two nodes over a day: who was given what, and when."""
    coord = app.state.coordinator
    coord.lease_s = 10 * day  # no heartbeats here
    members = {"owner": "owner"}
    for name in ("heavy", "light"):
        _join(app, owner, name)
    members |= {m["name"]: m["member_id"] for m in coord.members() if m["role"] == "member"}
    for name, weight in (weights or {}).items():
        coord.set_member_limits(members[name], {"weight": weight})
    nodes = [Node(app, name="x3"), Node(app, name="mac")]
    names = {v: k for k, v in members.items()}
    made = Counter()

    def queue_one(name):
        made[name] += 1
        spec = {"kind": "full_pass", "recipe": "e2e-1", "counts": {"depth_maps": 1},
                "products": ["mesh"]}  # fmt: skip
        sha = hashlib.sha256(f"{name}{made[name]}".encode()).hexdigest()
        coord.create_job(spec, {"depth/1": sha}, {}, None, members[name])

    for _ in range(3):
        for name in LOADS:
            queue_one(name)
    start, free_at, held, given, served = clock.now, [clock.now] * 2, [None, None], [], Counter()
    while clock.now < start + day:
        i = min(range(2), key=lambda i: free_at[i])
        clock.now = free_at[i]
        if held[i]:
            name, task, took = held[i]
            coord.complete(
                task["task_id"], {n: task["inputs"]["depth/1"] for n in ("mesh_ply", "mesh_glb")}
                if task["stage"] == "mesh/tsdf" else {"datasheet": "0" * 64}, nodes[i].agent
            )  # fmt: skip
            held[i] = None
        # What each member had used when the node asked, running attempts included.
        used = coord._used()
        task = coord.lease(nodes[i].agent)
        assert task, "a node went idle with work waiting"
        owner_of = coord._db.execute(
            "SELECT member_id FROM tasks WHERE task_id=?", (task["task_id"],)
        ).fetchone()[0]
        name = names[owner_of]
        shares = {n: used[m] / (weights or {}).get(n, 1) for n, m in members.items()}
        assert shares[name] <= min(shares.values()) + 1e-6, (name, shares)
        given.append((clock.now - start, name, nodes[i].agent))
        took = LOADS[name]
        served[name] += took
        held[i] = (name, task, took)
        free_at[i] = clock.now + took
        # Keep each member's work standing: there is always another of theirs to take.
        waiting = Counter(
            names[r["member_id"]]
            for r in coord._db.execute("SELECT member_id FROM tasks WHERE state='queued'")
        )
        for n in LOADS:
            while waiting[n] < 3:
                queue_one(n)
                waiting[n] += 1
    return served, given


def test_three_members_share_two_nodes_over_a_day(app, owner, clock):
    served, given = _simulate(app, owner, clock)
    share = {n: s / sum(served.values()) for n, s in served.items()}
    print("\nseconds served:", dict(served), "tasks:", Counter(n for _, n, _ in given))
    assert max(served.values()) - min(served.values()) <= 2 * max(LOADS.values())
    assert all(0.31 < s < 0.36 for s in share.values()), share
    # Between two turns of one member, at most a longest task for each member.
    waits = {}
    for name in LOADS:
        times = [t for t, n, _ in given if n == name]
        waits[name] = max(b - a for a, b in itertools.pairwise(times))
    print("longest wait between a member's turns:", waits)
    assert max(waits.values()) <= len(LOADS) * max(LOADS.values()), waits


def test_a_weight_of_two_is_served_twice_as_much(app, owner, clock):
    served, _ = _simulate(app, owner, clock, {"light": 2})
    print("\nseconds served with light at weight 2:", dict(served))
    assert 1.8 < served["light"] / served["owner"] < 2.2


def test_a_heavy_queue_does_not_delay_a_light_members_one_task(app, owner, clock):
    heavy, light = _join(app, owner, "heavy"), _join(app, owner, "light")
    node = Node(app)
    owner.put(f"{B}/settings/limits", json={"max_stored_gb": 100, "max_open_jobs": 1000})
    for n in range(50):
        _scene(heavy, 2 + n)
    task = node.lease()
    one = _scene(light, 60)
    asked = clock.now
    _finish(node, task, clock, 500)
    node.lease()
    assert _state(light, one)["state"] == "running"
    assert clock.now - asked == 500  # the one task already on the node, no more


# Members' files on nodes


def _cached(agent) -> set[str]:
    return {p.name for p in agent.cache.iterdir()}


def test_the_lease_says_whether_the_node_keeps_the_files(app, owner):
    alice = _join(app, owner, "alice")
    node = Node(app)
    _scene(owner, 3)
    _scene(alice, 4)
    assert [node.lease()["keep"], node.lease()["keep"]] == [True, False]


def test_a_node_without_the_feature_is_named_to_the_owner_alone(app, owner, clock):
    node = Node(app, drops=False)
    assert "warning" not in owner.get(f"{B}/nodes").json()["nodes"][0]  # no member to keep
    alice = _join(app, owner, "alice")
    (listed,) = owner.get(f"{B}/nodes").json()["nodes"]
    assert listed["warning"] == (
        "this node keeps members' files, so it takes no member's work: update it"
    )
    assert "warning" not in alice.get(f"{B}/nodes").json()["nodes"][0]
    clock.now += 1
    Agent(node.client, cache_dir=None, name="x3").register()
    assert "warning" not in owner.get(f"{B}/nodes").json()["nodes"][0]


def test_an_agent_deletes_a_members_files_and_keeps_the_owners(app, owner, tmp_path):
    alice = _join(app, owner, "alice")
    agent = Agent(_pair(app, "node"), cache_dir=tmp_path / "agent", in_process=True)
    mine = _scene(owner, 4)
    while agent.run_once():
        pass
    kept = _cached(agent)
    assert kept
    body = scene.upload_scene(alice, n=5)
    theirs = _post_job(alice, body)
    while agent.run_once():
        pass
    assert alice.get(f"{B}/jobs/{theirs}").json()["state"] == "done"
    assert owner.get(f"{B}/jobs/{mine}").json()["state"] == "done"
    # The depth map both jobs use is the owner's too and stays; what only hers used is gone.
    assert body["inputs"]["depth"][0]["sha256"] in kept
    assert body["inputs"]["confidence"][0]["sha256"] in kept
    assert body["inputs"]["preview"] not in _cached(agent)
    assert _cached(agent) == kept
    assert not list(agent.drops.iterdir())
    assert not list(agent.cache.parent.glob("recce-task-*"))


def test_what_a_crash_left_of_a_members_task_goes_at_start(app, owner, tmp_path):
    alice = _join(app, owner, "alice")
    agent = Agent(_pair(app, "node"), cache_dir=tmp_path / "agent", in_process=True)
    _scene(owner, 4)
    assert agent.run_once()
    kept = _cached(agent)
    _post_job(alice, scene.upload_scene(alice, n=5, conf_value=1))

    def killed(*args, **kw):
        raise KeyboardInterrupt  # not an Exception: nothing of the agent's runs as usual

    agent._run_stage = killed
    drop = agent._drop
    agent._drop = lambda path: None
    while True:
        try:
            if not agent.run_once():
                break
        except KeyboardInterrupt:
            break
    left = _cached(agent) - kept
    assert left and list(agent.drops.iterdir())
    agent._drop = drop
    agent._remove_leftovers()
    assert _cached(agent) == kept and not list(agent.drops.iterdir())


def test_the_first_start_of_this_build_empties_an_older_cache(tmp_path):
    agent = Agent(client=None, cache_dir=tmp_path / "agent")
    old = agent.cache / _sha("a member's photograph, from the old build")
    old.write_bytes(b"x")
    agent._remove_leftovers()
    assert not old.exists() and agent.kept.is_dir()
    owners = agent.cache / _sha("downloaded since")
    owners.write_bytes(b"x")
    agent._remove_leftovers()
    assert owners.exists()


def test_a_running_agents_list_is_not_touched_by_another(tmp_path):
    agent = Agent(client=None, cache_dir=tmp_path / "agent")
    agent._remove_leftovers()
    sha = _sha("in use")
    (agent.cache / sha).write_bytes(b"x")
    agent.drops.mkdir()
    (agent.drops / f"{os.getppid()}-tsk-1").write_text(sha)
    (agent.drops / f"{os.getpid()}-tsk-2").write_text(sha)
    agent._remove_leftovers()
    assert (agent.cache / sha).exists()


def test_the_stages_peak_memory_reaches_the_record(app, owner, tmp_path):
    agent = Agent(_pair(app, "node"), cache_dir=tmp_path / "agent")
    _scene(owner, 4)
    assert agent.run_once()
    assert _usage(owner)["totals"]["peak_bytes"] > 1_000_000


# Provenance


def test_the_datasheet_names_the_server_and_each_stages_node(app, owner, tmp_path):
    node = Node(app, name="x3")
    _scene(owner, 4)
    node_task = [node.lease()]
    while node_task[-1]["stage"] != "datasheet/full":
        assert node.complete(node_task[-1], node.upload(node_task[-1])).status_code == 200
        node_task.append(node.lease())
    made_by = node_task[-1]["params"]["made_by"]
    assert made_by["server"]["name"] == "attic" and len(made_by["server"]["pin"]) == 12
    assert made_by["stages"] == [{"stage": s, "node": "x3"} for s in NAMES]
    STAGES["datasheet/full"].check_params(node_task[-1]["params"])

    out = datasheet.run({}, {"job_id": "job-1", "made_by": made_by}, tmp_path)
    assert json.loads(out["datasheet"].read_text())["provenance"]["made_by"] == made_by
    assert not _files(app) & {"made_by"}
