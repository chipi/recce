"""A node whose beat is late does not lose its hours (ADR-0029): a lapsed task is kept for its
holder for a bounded time before another node may have it."""

import pytest
from test_closing import _sfm_fleet, _sfm_job, _sfm_task, _sha
from test_members import Node, _join, _post_job
from test_server_hardening import B, _job, _lease, _pair, _register

from recon.server import ServerConfig, coordinator, create_app
from recon.server.coordinator import LAPSE_GRACE_MAX_S
from recon.service.tls import load_or_create


@pytest.fixture
def app(tmp_path, clock):
    return create_app(ServerConfig(root=tmp_path / "s", bundles_dir=tmp_path / "b"), clock)


@pytest.fixture
def studio(app):
    return _pair(app, "studio")


class Holder:
    """A node at work on a task, and another that asks for it."""

    def __init__(self, app, studio, clock, ran_s):
        self.app, self.clock, self.studio = app, clock, studio
        self.node, self.other = _pair(app, "node", "x3"), _pair(app, "node", "dgx")
        self.agent = _register(self.node)
        self.job = _job(studio)
        self.task = _lease(self.node, self.agent).json()["task_id"]
        self.second = _register(self.other, "dgx")
        for _ in range(int(ran_s // 50)):
            clock.now += 50
            assert self.beat().status_code == 200

    def beat(self):
        return self.node.post(f"{B}/tasks/{self.task}/heartbeat", json={"agent_id": self.agent})

    def asks(self):
        return _lease(self.other, self.second)

    def stage(self):
        return self.studio.get(f"{B}/jobs/{self.job}").json()["stages"][0]

    def rows(self, what="ending"):
        db = self.app.state.coordinator._db
        sql = "SELECT ending, detail FROM attempts WHERE task_id=? ORDER BY rowid"
        return [r[what] for r in db.execute(sql, (self.task,))]

    def spent(self):
        db = self.app.state.coordinator._db
        sql = "SELECT attempts FROM tasks WHERE task_id=?"
        return db.execute(sql, (self.task,)).fetchone()[0]


def test_a_late_beat_after_hours_of_work_keeps_the_task(app, studio, clock):
    h = Holder(app, studio, clock, ran_s=5000)
    clock.now += 64

    # The same transaction collects the lapse and refuses to hand the task over.
    assert h.asks().status_code == 204
    assert h.stage()["reason"] == (
        "waiting: for x3, which stopped answering, to answer again; attempt 2; before: x3"
        " stopped answering"
    )
    clock.now += 8
    assert h.beat().status_code == 200

    assert h.stage()["state"] == "running" and h.spent() == 1 and h.rows() == [None]
    assert h.stage()["reason"] == "x3 stopped answering for 72 s, then went on"
    assert h.asks().status_code == 204


def test_a_second_silence_is_counted_with_the_first(app, studio, clock):
    h = Holder(app, studio, clock, ran_s=5000)
    for silent in (70, 90):
        clock.now += silent
        assert h.asks().status_code == 204
        assert h.beat().status_code == 200

    assert h.stage()["reason"] == "x3 stopped answering 2 times, for up to 90 s, then went on"


def test_a_node_that_died_still_loses_the_task_after_the_grace(app, studio, clock):
    h = Holder(app, studio, clock, ran_s=5000)
    clock.now += 61
    assert h.asks().status_code == 204
    clock.now += LAPSE_GRACE_MAX_S - 1
    assert h.asks().status_code == 204
    clock.now += 1

    assert h.asks().json()["task_id"] == h.task


def test_the_grace_grows_with_what_the_attempt_had_run(app, studio, clock):
    h = Holder(app, studio, clock, ran_s=1500)
    clock.now += 61  # ran 1561 s: a tenth of what is over ten minutes is 96 s
    assert h.asks().status_code == 204
    clock.now += 95
    assert h.asks().status_code == 204
    clock.now += 2

    assert h.asks().json()["task_id"] == h.task


def test_a_short_attempt_moves_on_at_once(app, studio, clock):
    h = Holder(app, studio, clock, ran_s=400)
    clock.now += 61

    assert h.asks().json()["task_id"] == h.task


def test_a_beat_before_anything_collected_the_lapse_leaves_no_record(app, studio, clock):
    h = Holder(app, studio, clock, ran_s=5000)
    clock.now += 90

    assert h.beat().status_code == 200
    assert h.rows() == [None] and h.rows("detail") == [None]


def test_once_given_away_the_first_node_is_refused_and_one_result_is_kept(app, studio, clock):
    h = Holder(app, studio, clock, ran_s=5000)
    clock.now += 61
    assert h.asks().status_code == 204
    clock.now += LAPSE_GRACE_MAX_S
    assert h.asks().json()["task_id"] == h.task

    assert h.beat().status_code == 409
    body = {"agent_id": h.agent, "outputs": {}}
    assert h.node.post(f"{B}/tasks/{h.task}/complete", json=body).status_code == 409


def test_a_node_that_comes_back_after_another_finished_is_refused(app, studio, clock):
    node, other = Node(app, name="x3"), Node(app, _pair(app, "node", "dgx"), name="dgx")
    _post_job(studio)
    task = node.lease()
    clock.now += 61
    again = other.lease()
    assert again["task_id"] == task["task_id"]
    outputs = other.upload(again)
    assert other.complete(again, outputs).status_code == 200

    assert node.complete(task, outputs).status_code == 409
    url = f"{B}/tasks/{task['task_id']}/heartbeat"
    assert node.client.post(url, json={"agent_id": node.agent}).status_code == 409


def test_a_job_cancelled_in_the_grace_refuses_its_holder(app, studio, clock):
    h = Holder(app, studio, clock, ran_s=5000)
    clock.now += 61
    assert h.asks().status_code == 204
    assert studio.post(f"{B}/jobs/{h.job}/cancel").status_code == 200

    assert h.beat().status_code == 409
    clock.now += LAPSE_GRACE_MAX_S
    assert h.asks().status_code == 204


def test_a_holder_that_restarted_and_gave_the_task_back_holds_it_no_longer(app, studio, clock):
    h = Holder(app, studio, clock, ran_s=5000)
    clock.now += 61
    assert h.asks().status_code == 204
    body = {"agent_id": h.agent, "error": "handed back: the node is being stopped"}
    body["retryable"] = True
    assert h.node.post(f"{B}/tasks/{h.task}/fail", json=body).status_code == 200

    assert h.asks().json()["task_id"] == h.task


def test_an_unpaired_holder_is_not_waited_for(app, studio, clock):
    h = Holder(app, studio, clock, ran_s=5000)
    (x3,) = [n for n in studio.get(f"{B}/nodes").json()["nodes"] if n["name"] == "x3"]
    clock.now += 61
    assert studio.delete(f"{B}/nodes/{x3['id']}").status_code == 200

    assert h.asks().json()["task_id"] == h.task


def test_the_holder_asking_for_work_is_not_kept_from_its_own_task(app, studio, clock):
    node = _pair(app, "node", "x3")
    agent = _register(node)
    _job(studio)
    task = _lease(node, agent).json()["task_id"]
    for _ in range(100):
        clock.now += 50
        url = f"{B}/tasks/{task}/heartbeat"
        assert node.post(url, json={"agent_id": agent}).status_code == 200
    clock.now += 61

    assert _lease(node, agent).json()["task_id"] == task


def test_a_members_task_is_kept_for_its_holder_too(tmp_path, clock):
    tls = load_or_create(tmp_path / "tls", ["render.example.net"])
    cfg = ServerConfig(
        root=tmp_path / "s",
        bundles_dir=tmp_path / "b",
        tls_cert=tls.cert_path,
        tls_key=tls.key_path,
    )
    app = create_app(cfg, clock)
    studio = _pair(app, "studio")
    alice = _join(app, studio, "alice")
    node, other = Node(app, name="x3"), Node(app, _pair(app, "node", "dgx"), name="dgx")
    job = _post_job(alice)
    task = node.lease()
    url = f"{B}/tasks/{task['task_id']}/heartbeat"
    for _ in range(100):
        clock.now += 50
        assert node.client.post(url, json={"agent_id": node.agent}).status_code == 200
    clock.now += 61

    assert other.lease() is None
    assert node.client.post(url, json={"agent_id": node.agent}).status_code == 200
    assert node.complete(task, node.upload(task)).status_code == 200
    assert alice.get(f"{B}/jobs/{job}").json()["stages"][0]["state"] == "done"


def test_a_solve_that_is_waited_for_keeps_its_holder_and_its_guided_matching(
    tmp_path, clock, monkeypatch
):
    """The wait for a silent node outlasts the wait for a node that can match guided."""
    monkeypatch.setattr(coordinator, "LAPSE_GRACE_AFTER_S", 0.0)
    monkeypatch.setattr(coordinator, "LAPSE_GRACE_SHARE", 10.0)
    coord, ids = _sfm_fleet(tmp_path, clock, 1024.0, 12.0)
    coord.LIVE_S, coord.guided_wait_s = 30.0, 10.0
    big, small = (ids[1024.0], _sha("n1024.0")), (ids[12.0], _sha("n12.0"))
    _sfm_job(coord, photos=500)
    task = coord.lease(*big)
    for _ in range(2):
        clock.now += 50
        coord.heartbeat(task["task_id"], *big)
    for silent in (61, 11, 11):
        clock.now += silent
        assert coord.lease(*small) is None

    assert _sfm_task(coord)[0]["guided"] == "required"
    coord.heartbeat(task["task_id"], *big)  # the same attempt: not refused
