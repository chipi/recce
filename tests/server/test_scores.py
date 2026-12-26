"""Which node a task goes to (ADR-0008): measured speed, predicted finish, a bounded hold."""

import hashlib
import json
import random

import pytest
from fastapi.testclient import TestClient

from recon.server import ServerConfig, create_app, scores
from recon.server.coordinator import SCHEMA_VERSION, Coordinator
from recon.stages import STAGES

B = "/server/v1"
X3 = {"host": "omarchy", "cores": 32, "drops_members_files": True}
MBP = {"host": "macbook.local", "cores": 14, "drops_members_files": True}
OFFERED = ("sfm/colmap", "mesh/openmvs", "datasheet/full")


def _sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


class Fleet:
    """A coordinator with paired nodes, on a clock the test moves."""

    def __init__(self, database, clock):
        self.clock = clock
        self.coord = Coordinator(database, clock)
        self.ids, self.memory, self.jobs = {}, {}, 0

    def node(self, name, machine=None, memory_gb=None, stages=OFFERED, role="node"):
        sha = _sha(name)
        self.coord.add_token(sha, name, role=role)
        self.ids[name] = self.coord.register_agent(
            name, ["cpu"], memory_gb, list(stages), machine or {"host": f"{name}-host"}, sha,
            {s: STAGES[s].version for s in stages},
        )  # fmt: skip

    def ran(self, name, stage, wall_s, photos, long_side, outcome="done", ago=100.0):
        machine = self.coord._db.execute(
            "SELECT machine FROM agents WHERE agent_id=?", (self.ids[name],)
        ).fetchone()["machine"]
        with self.coord._db:
            self.coord._db.execute(
                "INSERT INTO usage (attempt_id, member_id, stage, node, machine, wall_s, outcome,"
                " photos, long_side, started_at, ended_at, attempts)"
                " VALUES (0, 'owner', ?,?,?,?,?,?,?,?,?,1)",
                (stage, name, scores.machine_of(name, json.loads(machine)), wall_s, outcome,
                 photos, long_side, self.clock() - ago - wall_s, self.clock() - ago),
            )  # fmt: skip

    def job(self, photos, long_side=1920, **params):
        self.jobs += 1
        spec = {"kind": "full_pass", "recipe": "e2e-1", "products": ["mesh_dense"],
                "counts": {"photos": photos, "depth_maps": 0}, "long_side": long_side,
                "params": params}  # fmt: skip
        return self.coord.create_job(spec, {"image/0": _sha(f"job{self.jobs}")}, params)

    def lease(self, name):
        return self.coord.lease(self.ids[name], _sha(name))

    def complete(self, name, task):
        outputs = {out: _sha(f"{task['task_id']}{out}") for out in STAGES[task["stage"]].outputs}
        self.coord.complete(task["task_id"], outputs, self.ids[name], _sha(name))

    def pass_time(self, seconds, *busy):
        """`busy`: (node, task) pairs that go on beating."""
        while seconds > 0:
            step = min(seconds, 20)
            self.clock.now += step
            seconds -= step
            for name, task in busy:
                self.coord.heartbeat(task["task_id"], self.ids[name], _sha(name))

    def because(self, job_id, stage="sfm/colmap"):
        return next(s for s in self.coord.job(job_id)["stages"] if s["stage"] == stage).get(
            "assigned_because"
        )


@pytest.fixture
def fleet(tmp_path, clock):
    return Fleet(tmp_path / "scores.sqlite", clock)


def _tonight(fleet):
    """x3 and the MacBook with the dev server's own runs of 2026-12-25; x3 at work on a task of
    38 photographs. Returns x3's task and how long it is predicted to take."""
    fleet.node("x3", X3, 24.0)
    fleet.node("mbp", MBP, 24.0)
    fleet.ran("x3", "sfm/colmap", 359.2, 38, 3200)
    fleet.ran("mbp", "sfm/colmap", 1833.7, 155, 3200)
    fleet.job(38, 3200)
    first = fleet.lease("x3")
    return first, 359.2


def test_tonight_a_large_task_waits_18_seconds_for_the_fast_node(fleet):
    first, whole = _tonight(fleet)
    fleet.pass_time(whole - 18, ("x3", first))
    large = fleet.job(448)

    assert fleet.lease("mbp") is None
    fleet.pass_time(18, ("x3", first))
    assert fleet.lease("mbp") is None  # x3 is at the end of its prediction and still has it
    fleet.complete("x3", first)

    assert fleet.lease("x3")["stage"] == "sfm/colmap"
    assert fleet.coord.job(large)["stages"][0]["state"] == "running"
    assert fleet.because(large) == "held 18 s for x3"


def test_with_the_fast_node_busy_for_an_hour_the_idle_one_takes_it(fleet):
    fleet.node("x3", X3, 24.0)
    fleet.node("mbp", MBP, 24.0)
    fleet.ran("x3", "sfm/colmap", 359.2, 38, 3200)
    fleet.ran("mbp", "sfm/colmap", 1833.7, 155, 3200)
    fleet.job(448, 3200)  # about an hour on x3
    fleet.lease("x3")
    large = fleet.job(448)

    assert fleet.lease("mbp")["stage"] == "sfm/colmap"
    assert fleet.because(large) == "fastest free node for this step"


def test_a_task_is_held_no_longer_than_the_cap(fleet):
    _tonight(fleet)
    fleet.coord.cancel_job(next(iter(fleet.coord.job_summaries()))["job_id"])
    large = fleet.job(448)  # x3 is idle, asked a moment ago, and never asks again

    assert fleet.lease("mbp") is None
    fleet.clock.now += scores.IDLE_SEEN_S - 1
    assert fleet.lease("mbp") is None
    fleet.clock.now += 2  # x3 is no longer heard from: released at once
    assert fleet.lease("mbp")["stage"] == "sfm/colmap"
    assert fleet.because(large) == "only node that can run it"


def test_a_live_node_that_does_not_take_it_loses_the_hold_at_the_cap(fleet):
    fleet.node("x3", X3, 24.0)
    fleet.node("mbp", MBP, 24.0)
    fleet.ran("x3", "sfm/colmap", 359.2, 38, 3200)
    fleet.ran("mbp", "sfm/colmap", 1833.7, 155, 3200)
    large = fleet.job(448)
    started = fleet.clock.now

    while (task := fleet.lease("mbp")) is None:
        fleet.clock.now += 2
        fleet.coord._db.execute(
            "UPDATE agents SET last_seen=? WHERE agent_id=?", (fleet.clock.now, fleet.ids["x3"])
        )
    assert task["stage"] == "sfm/colmap"
    assert fleet.clock.now - started == scores.HOLD_CAP_S
    assert fleet.because(large) == "x3 did not take it within 30 s"


def test_a_node_that_takes_another_task_releases_the_held_one(fleet):
    _tonight(fleet)
    fleet.coord.cancel_job(next(iter(fleet.coord.job_summaries()))["job_id"])
    fleet.job(448)
    fleet.job(448)

    assert fleet.lease("x3")["stage"] == "sfm/colmap"
    assert fleet.lease("mbp")["stage"] == "sfm/colmap"  # x3 is busy for 25 minutes


def test_one_idle_fast_node_holds_only_what_it_can_take_next(fleet):
    fleet.node("x3", X3, 24.0)
    fleet.node("mbp", MBP, 24.0)
    fleet.ran("x3", "sfm/colmap", 100, 38, 3200)
    fleet.ran("mbp", "sfm/colmap", 3000, 38, 3200)
    first, second = fleet.job(38, 3200), fleet.job(38, 3200)

    # x3 is left the first; it would be busy with that for 100 s, so the second is not held.
    assert fleet.lease("mbp") is not None
    assert fleet.lease("x3") is not None
    assert fleet.because(first) == "held 0 s for x3"
    assert fleet.because(second) is not None


def test_with_no_history_the_first_to_ask_gets_it(fleet):
    fleet.node("x3", X3, 24.0)
    fleet.node("mbp", MBP, 24.0)
    job = fleet.job(448)

    assert fleet.lease("mbp")["stage"] == "sfm/colmap"
    assert fleet.because(job) == "first to ask: no history yet"


def test_identical_nodes_behave_as_first_asker(fleet):
    for name in ("a", "b"):
        fleet.node(name, {"host": name, "cores": 8})
        fleet.ran(name, "sfm/colmap", 900, 100, 1920)
    fleet.job(448)
    fleet.job(448)
    fleet.job(448)

    first = fleet.lease("b")
    assert first is not None
    assert fleet.lease("a") is not None
    fleet.complete("b", first)
    assert fleet.lease("b") is not None


def test_a_node_without_history_is_judged_by_what_it_declares(fleet):
    fleet.node("old", {"host": "old", "cores": 4})
    fleet.node("new", {"host": "new", "cores": 64})
    fleet.ran("old", "sfm/colmap", 900, 100, 1920)
    fleet.job(448)

    assert fleet.lease("old") is None  # "new" is idle and four times faster on paper
    assert fleet.lease("new") is not None


def test_history_is_the_machines_not_the_registrations(fleet):
    fleet.node("x3", X3, 24.0)
    fleet.ran("x3", "sfm/colmap", 359.2, 38, 3200)
    fleet.node("x3 again", X3, 24.0)

    node = next(n for n in fleet.coord.nodes() if n["name"] == "x3 again")
    assert node["speed"]["stages"] == [{
        "stage": "sfm/colmap", "seconds_per_photo": 9.19, "long_side": 3200, "runs": 1,
        "words": "camera positions: about 9.2 s a photograph at 3200 px, from 1 run",
    }]  # fmt: skip
    assert node["speed"]["rating"] is None  # nothing to compare it with


def test_the_rating_compares_shared_stages_and_leaves_the_datasheet_out(fleet):
    fleet.node("x3", X3)
    fleet.node("mbp", MBP)
    for name, sfm, sheet in (("x3", 100, 60), ("mbp", 300, 2.5)):
        fleet.ran(name, "sfm/colmap", sfm, 100, 1000)
        fleet.ran(name, "datasheet/full", sheet, 1000, 1000)

    speeds = {n["name"]: n["speed"] for n in fleet.coord.nodes()}
    assert speeds["x3"]["rating"] == "faster than the other nodes"
    assert speeds["mbp"]["rating"] == "slower than the other nodes"
    assert speeds["mbp"]["stages"][-1]["words"] == (
        "datasheet: under 0.1 s a photograph, from 1 run"
    )


def test_the_rate_is_a_median_and_counts_only_finished_runs(fleet):
    fleet.node("x3", X3, 24.0)
    for wall, outcome in ((105, "done"), (115, "done"), (3000, "done"), (9000, "lapsed"),
                          (7, "failed"), (8, "cancelled")):  # fmt: skip
        fleet.ran("x3", "datasheet/full", wall, 100, 1920, outcome)

    rate, runs, _ = fleet.coord._fleet().measured("omarchy", "datasheet/full")
    assert (runs, rate) == (3, pytest.approx(1.13))


@pytest.mark.parametrize(
    ("asker", "other", "sooner"),
    [(1000, 800, True), (1000, 870, False), (200, 141, False), (200, 100, True), (100, 100, False)],
)
def test_clearly_sooner_needs_both_margins(asker, other, sooner):
    assert scores.clearly_sooner(asker, other) is sooner


def test_a_node_that_stopped_answering_is_marked_down_and_still_gets_work_alone(fleet):
    fleet.node("mbp", MBP, 24.0)
    fleet.job(38)
    fleet.lease("mbp")
    fleet.clock.now += 61  # the lease lapses

    marked = fleet.coord.nodes()[0]["marked_down"]
    assert marked["why"] == "stopped answering"
    assert marked["words"].startswith("marked down until ")
    task = fleet.lease("mbp")  # alone: the penalty excludes nobody
    assert task is not None
    fleet.complete("mbp", task)
    assert "marked_down" not in fleet.coord.nodes()[0]


def test_a_marked_down_node_is_passed_over_for_an_equal_one(fleet):
    for name in ("a", "b"):
        fleet.node(name, {"host": name, "cores": 8})
        fleet.ran(name, "sfm/colmap", 900, 100, 1920, ago=500)
    fleet.ran("a", "sfm/colmap", 60, 10, 1920, "memory", ago=10)
    fleet.job(448)

    assert fleet.lease("a") is None
    assert fleet.lease("b") is not None


def test_a_mark_ends_after_its_hour_and_its_penalty_falls_with_it(fleet, clock):
    fleet.node("a")
    fleet.ran("a", "sfm/colmap", 60, 10, 1920, "lapsed", ago=10)
    assert fleet.coord.nodes()[0]["marked_down"]["until"] == clock() - 10 + scores.DOWN_S
    clock.now += scores.DOWN_S
    assert "marked_down" not in fleet.coord.nodes()[0]
    assert [scores.penalty(age) for age in (0, scores.DOWN_S / 2, scores.DOWN_S * 2)] == [
        2.0, 1.5, 1.0,
    ]  # fmt: skip


def test_a_later_finished_run_clears_the_mark(fleet):
    fleet.node("a")
    fleet.ran("a", "sfm/colmap", 60, 10, 1920, "lapsed", ago=50)
    fleet.ran("a", "sfm/colmap", 60, 10, 1920, "done", ago=10)

    assert "marked_down" not in fleet.coord.nodes()[0]


def test_a_small_task_leaves_the_only_big_node_to_the_large_one(fleet):
    fleet.node("big", memory_gb=24.0)
    fleet.node("small", memory_gb=4.0)
    # Unguided, so that the small one fits the small node at all.
    small, large = fleet.job(38, guided="off"), fleet.job(448, guided="off")

    task = fleet.lease("big")
    assert task["need_gb"] > 4.0
    assert fleet.because(large) == "only node that can run it"
    assert fleet.lease("small")["need_gb"] <= 4.0
    assert fleet.because(small) is not None


def test_scoring_off_is_first_asker(fleet):
    first, whole = _tonight(fleet)
    fleet.pass_time(whole - 18, ("x3", first))
    large = fleet.job(448)
    fleet.coord.set_scores(False)

    assert fleet.lease("mbp") is not None
    assert fleet.because(large) == "first to ask: scoring is off"


def test_switched_off_a_held_task_goes_to_the_next_node_that_asks(fleet):
    first, whole = _tonight(fleet)
    fleet.pass_time(whole - 18, ("x3", first))
    large = fleet.job(448)
    assert fleet.lease("mbp") is None
    fleet.coord.set_scores(False)

    assert fleet.lease("mbp")["stage"] == "sfm/colmap"
    assert fleet.because(large) == "first to ask: scoring is off"


def test_no_node_is_waited_for_that_may_not_run_a_members_work(fleet):
    fleet.node("mbp", MBP, 24.0)
    fleet.node("x3", X3, 24.0, role="studio")  # not a node's own login: no member's task
    fleet.ran("x3", "sfm/colmap", 100, 38, 3200)
    fleet.ran("mbp", "sfm/colmap", 3000, 38, 3200)
    fleet.coord._db.execute(
        "INSERT INTO members (member_id, name, role) VALUES ('mem-1', 'bob', 'member')"
    )
    fleet.job(38, 3200)
    with fleet.coord._db:
        fleet.coord._db.execute("UPDATE tasks SET member_id='mem-1'")

    assert fleet.lease("mbp") is not None


def test_a_paused_node_or_one_of_another_version_is_not_waited_for(fleet):
    fleet.node("mbp", MBP, 24.0)
    fleet.node("x3", X3, 24.0)
    fleet.ran("x3", "sfm/colmap", 100, 38, 3200)
    fleet.ran("mbp", "sfm/colmap", 3000, 38, 3200)
    fleet.job(38, 3200)
    fleet.coord.set_paused(_sha("x3")[:12], True)

    assert fleet.lease("mbp") is not None


def test_a_database_of_schema_8_gets_the_machines_of_its_runs(tmp_path, clock):
    fleet = Fleet(tmp_path / "scores.sqlite", clock)
    fleet.node("x3", X3, 24.0)
    fleet.job(38, 3200)
    task = fleet.lease("x3")
    clock.now += 40
    fleet.complete("x3", task)
    with fleet.coord._db:
        fleet.coord._db.execute("UPDATE usage SET machine=NULL, photos=NULL, long_side=NULL")
        fleet.coord._db.execute("UPDATE meta SET value='8' WHERE key='schema'")

    again = Coordinator(tmp_path / "scores.sqlite", clock)

    assert SCHEMA_VERSION >= 9
    row = again._db.execute("SELECT machine, photos, long_side FROM usage").fetchone()
    assert tuple(row) == ("omarchy", 38, 3200)


# Properties, over seeded random fleets and arrival orders.

_PER_PHOTO_S = 3.0


def _turned_away_only_within_the_hold(fleet):
    for held in fleet.coord._db.execute("SELECT held_since FROM tasks WHERE state='queued'"):
        assert held["held_since"] is not None
        assert fleet.clock.now - held["held_since"] < scores.HOLD_CAP_S


def _work(fleet, running, finished, second):
    """Finish what is due and beat for the rest."""
    for name, (task, ends) in list(running.items()):
        if second >= ends:
            fleet.complete(name, task)
            finished[task["task_id"]] = second
            del running[name]
        else:
            fleet.coord.heartbeat(task["task_id"], fleet.ids[name], _sha(name))


def _simulate(clock, seed, scored, identical=False):
    """Nodes that ask every 2 s when idle, and jobs that arrive; a task takes what the node's own
    speed says. Every refusal is checked against the cap as it happens."""
    rng = random.Random(seed)  # noqa: S311 - a seeded simulation
    clock.now = 1000.0
    fleet = Fleet(":memory:", clock)
    names = [f"n{i}" for i in range(rng.randint(2, 4))]
    speed = {n: rng.choice((1.0, 1.0, 1.5, 3.0, 6.0)) for n in names}
    speed = dict.fromkeys(names, 1.0) if identical else speed
    for name in names:
        fleet.node(name, {"host": name, "cores": 8})
        for stage in OFFERED:
            took = scores.overhead(stage) + _PER_PHOTO_S * speed[name] * 100
            fleet.ran(name, stage, took, 100, 1000)
    fleet.coord.set_scores(scored)
    arrivals = sorted((rng.randrange(0, 900, 2), rng.choice((10, 40, 150))) for _ in range(8))
    jobs, running, assigned, finished = len(arrivals), {}, [], {}
    for second in range(0, 200_000, 2):
        clock.now = 1000.0 + second
        while arrivals and arrivals[0][0] <= second:
            fleet.job(arrivals.pop(0)[1], 1000)
        _work(fleet, running, finished, second)
        for name in rng.sample(names, len(names)):
            if name in running:
                fleet.coord._db.execute(
                    "UPDATE agents SET last_seen=? WHERE agent_id=?", (clock.now, fleet.ids[name])
                )
                continue
            task = fleet.lease(name)
            if task is None:
                _turned_away_only_within_the_hold(fleet)
                continue
            photos = fleet.coord._db.execute(
                "SELECT photos FROM tasks WHERE task_id=?", (task["task_id"],)
            ).fetchone()["photos"]
            took = scores.overhead(task["stage"]) + _PER_PHOTO_S * speed[name] * photos
            assigned.append((second, name, task["stage"], photos))
            running[name] = (task, second + int(took))
        if len(finished) == jobs * len(OFFERED):
            break
    assert len(finished) == jobs * len(OFFERED), "a task was never assigned"
    return assigned, finished


@pytest.mark.parametrize("seed", range(20))
def test_no_task_starves(clock, seed):
    _simulate(clock, seed, scored=True)


@pytest.mark.parametrize("seed", range(10))
def test_identical_nodes_are_assigned_as_first_asker_assigns_them(clock, seed):
    scored, _ = _simulate(clock, seed, scored=True, identical=True)
    plain, _ = _simulate(clock, seed, scored=False, identical=True)

    assert scored == plain


@pytest.mark.parametrize("seed", range(40))
def test_a_lone_task_never_ends_later_than_first_asker_by_more_than_the_cap(clock, seed):
    """Random speeds, a random first asker: what the wait costs one task is bounded."""
    ends = []
    for scored in (True, False):
        rng = random.Random(seed)  # noqa: S311 - a seeded simulation
        clock.now = 1000.0
        fleet = Fleet(":memory:", clock)
        names = [f"n{i}" for i in range(rng.randint(2, 4))]
        speed = {n: rng.choice((1.0, 1.5, 3.0, 6.0)) for n in names}
        for name in names:
            fleet.node(name, {"host": name, "cores": 8})
            fleet.ran(name, "sfm/colmap", 10 + 3.0 * speed[name] * 100, 100, 1000)
        fleet.coord.set_scores(scored)
        fleet.job(rng.choice((10, 40, 150)), 1000)
        order = rng.sample(names, len(names))
        task = None
        while task is None:
            for name in order:
                if task := fleet.lease(name):
                    break
            else:
                clock.now += 2
                for other in names:
                    fleet.coord._db.execute(
                        "UPDATE agents SET last_seen=? WHERE agent_id=?",
                        (clock.now, fleet.ids[other]),
                    )
        photos = fleet.coord._db.execute(
            "SELECT photos FROM tasks WHERE task_id=?", (task["task_id"],)
        ).fetchone()["photos"]
        ends.append(clock.now - 1000.0 + 10 + 3.0 * speed[name] * photos)

    assert ends[0] <= ends[1] + scores.HOLD_CAP_S


def test_over_many_fleets_the_work_is_done_sooner(clock):
    """A sum, not a promise for each run: a choice that is right when it is made can leave a
    later arrival worse off, as in any placing without knowledge of what comes."""
    makespans = {True: 0, False: 0}
    for seed in range(40):
        for scored in makespans:
            _, finished = _simulate(clock, seed, scored)
            makespans[scored] += max(finished.values())

    assert makespans[True] < makespans[False]


def test_the_health_answer_and_the_switch_are_additive(tmp_path, clock):
    cfg = ServerConfig(root=tmp_path / "server", bundles_dir=tmp_path / "bundles")
    app = create_app(cfg, clock)
    client = TestClient(app, base_url="http://testserver")
    bearer = "a-token-from-before-roles"
    app.state.coordinator.add_token(_sha(bearer), "t")
    client.headers["Authorization"] = f"Bearer {bearer}"

    assert "scores" in client.get(f"{B}/health").json()["features"]
    assert client.get(f"{B}/settings/scores").json() == {"on": True}
    assert client.put(f"{B}/settings/scores", json={"on": False}).json() == {"on": False}
    # An agent and a Studio from before scoring send what they always sent.
    body = {"name": "old", "backends": ["cpu"], "stages": ["datasheet/full"]}
    app.state.coordinator.add_token(_sha("node-token"), "old", role="node")
    as_node = {"Authorization": "Bearer node-token"}
    agent = client.post(f"{B}/agents/register", json=body, headers=as_node).json()["agent_id"]
    lease = client.post(f"{B}/tasks/lease", json={"agent_id": agent}, headers=as_node)
    assert lease.status_code == 204
    nodes = client.get(f"{B}/nodes").json()["nodes"]
    assert [n["name"] for n in nodes] == ["old"] and "speed" not in nodes[0]
    queue = client.put(f"{B}/settings/queue", json={"window_hours": 24, "owner_hours": None})
    assert queue.json() == {"window_hours": 24, "owner_hours": None}
    assert client.get(f"{B}/settings/scores").json() == {"on": False}


def test_started_without_scores_the_stored_setting_does_not_turn_them_on(tmp_path, clock):
    cfg = ServerConfig(root=tmp_path / "server", score_nodes=False)
    coord = create_app(cfg, clock).state.coordinator
    coord.set_scores(True)

    assert coord.scores_on() is False
