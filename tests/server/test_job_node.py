"""A job that names a render node (ADR-0059): its tasks go there, and it waits rather than go
elsewhere."""

import hashlib

import pytest
from fastapi.testclient import TestClient

from recon.server import ServerConfig, create_app
from recon.server.coordinator import Coordinator, JobError
from recon.stages import STAGES

B = "/server/v1"
ALL = ("sfm/colmap", "mesh/openmvs", "datasheet/full")


def _sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


class Fleet:
    def __init__(self, database, clock):
        self.clock = clock
        self.coord = Coordinator(database, clock)
        self.ids, self.tokens, self.jobs = {}, {}, 0

    def node(self, name, stages=ALL, memory_gb=None, key=None, token=None, role="node"):
        sha = _sha(token or name)
        self.coord.add_token(sha, name, role=role)
        self.tokens[name] = sha
        self.ids[name] = self.coord.register_agent(
            name, ["cpu", "cuda", "metal"], memory_gb, list(stages),
            {"host": f"{name}-host", "node_id": key or f"id-{name}", "drops_members_files": True},
            sha, {s: STAGES[s].version for s in stages},
        )  # fmt: skip

    def job(self, node=None, products=("mesh_dense",), photos=20, member="owner", **params):
        self.jobs += 1
        spec = {"kind": "full_pass", "recipe": "e2e-1", "products": list(products),
                "counts": {"photos": photos, "depth_maps": 0}, "long_side": 1920,
                "params": params} | ({"node": node} if node else {})  # fmt: skip
        return self.coord.create_job(
            spec, {"image/0": _sha(f"job{self.jobs}")}, params, member_id=member
        )

    def lease(self, name):
        return self.coord.lease(self.ids[name], self.tokens[name])

    def complete(self, name, task):
        outputs = {out: _sha(f"{task['task_id']}{out}") for out in STAGES[task["stage"]].outputs}
        self.coord.complete(task["task_id"], outputs, self.ids[name], self.tokens[name])

    def fail(self, name, task, error, **kw):
        self.coord.fail(task["task_id"], error, self.ids[name], self.tokens[name], **kw)

    def stage(self, job_id, stage="sfm/colmap"):
        return next(s for s in self.coord.job(job_id)["stages"] if s["stage"] == stage)


@pytest.fixture
def fleet(tmp_path, clock):
    return Fleet(tmp_path / "s.sqlite", clock)


def test_every_step_goes_to_the_named_node_only(fleet):
    fleet.node("x3")
    fleet.node("mbp")
    job = fleet.job(node="id-mbp")

    for stage in ALL:
        assert fleet.lease("x3") is None
        task = fleet.lease("mbp")
        assert task["stage"] == stage
        assert fleet.stage(job, stage)["assigned_because"] == "chosen for this pass"
        fleet.complete("mbp", task)
    assert fleet.coord.job(job)["state"] == "done"


def test_a_step_the_named_node_cannot_make_goes_elsewhere_and_says_so(fleet):
    fleet.node("x3", stages=(*ALL, "splat/brush"))
    fleet.node("mbp")
    job = fleet.job(node="id-mbp", products=("mesh_dense", "splat"))
    fleet.complete("mbp", fleet.lease("mbp"))

    assert fleet.lease("x3")["stage"] == "splat/brush"
    assert "mbp cannot make" in fleet.stage(job, "splat/brush")["note"]
    assert fleet.lease("mbp")["stage"] == "mesh/openmvs"


def test_a_step_too_large_for_the_named_node_is_left_free(fleet):
    fleet.node("x3")
    fleet.node("mbp", memory_gb=0.5)
    fleet.job(node="id-mbp", photos=400)

    assert fleet.lease("x3")["stage"] == "sfm/colmap"


@pytest.mark.parametrize(
    ("state", "said"),
    [("paused", "paused"), ("resting", "on battery"), ("offline", "offline"),
     ("removed", "removed")],
)  # fmt: skip
def test_the_job_waits_for_the_named_node_and_says_why(fleet, clock, state, said):
    fleet.node("x3")
    fleet.node("mbp")
    job = fleet.job(node="id-mbp")
    if state == "paused":
        fleet.coord.set_paused(fleet.tokens["mbp"][:12], True)
    elif state == "resting":
        fleet.coord.note_resting(fleet.ids["mbp"], fleet.tokens["mbp"], "on battery")
    elif state == "offline":
        clock.now += Coordinator.LIVE_S + 1
    else:
        fleet.coord.unpair(fleet.tokens["mbp"][:12])
    if state == "offline":
        fleet.coord.lease(fleet.ids["x3"], fleet.tokens["x3"])

    assert fleet.lease("x3") is None
    stage = fleet.stage(job)
    assert stage["state"] == "waiting for a node"
    assert "waiting for mbp" in stage["reason"] and said in stage["reason"]
    assert fleet.coord.job(job)["node"]["name"] == "mbp"
    assert said in fleet.coord.job(job)["node"]["waiting"]


def test_a_busy_named_node_is_waited_for_in_words(fleet):
    fleet.node("x3")
    fleet.node("mbp")
    fleet.job(node="id-mbp")
    second = fleet.job(node="id-mbp")
    fleet.lease("mbp")

    assert fleet.lease("x3") is None
    assert "waiting for mbp: it is busy" in fleet.stage(second)["reason"]


def test_continuing_on_automatic_frees_the_job_and_no_other(fleet):
    fleet.node("x3")
    fleet.node("mbp")
    job = fleet.job(node="id-mbp")
    other = fleet.job(node="id-mbp")
    fleet.coord.set_paused(fleet.tokens["mbp"][:12], True)
    assert fleet.lease("x3") is None

    assert fleet.coord.run_anywhere(job)

    assert fleet.lease("x3")["stage"] == "sfm/colmap"
    assert "node" not in fleet.coord.job(job)
    assert fleet.coord.job(other)["node"]["name"] == "mbp"


def test_a_node_that_is_paired_again_is_still_the_one_named(fleet):
    fleet.node("x3")
    fleet.node("mbp", key="the-laptop")
    fleet.job(node="the-laptop")
    fleet.coord.unpair(fleet.tokens["mbp"][:12])
    fleet.node("mbp-new", key="the-laptop", token="again")  # noqa: S106

    assert fleet.lease("x3") is None
    assert fleet.lease("mbp-new")["stage"] == "sfm/colmap"


def test_a_name_no_node_has_is_refused(fleet):
    fleet.node("x3")
    with pytest.raises(JobError, match="no node"):
        fleet.job(node="gone")


def test_a_paused_named_node_does_not_lower_the_matching(fleet):
    fleet.node("x3")
    fleet.node("mbp")
    fleet.coord.set_paused(fleet.tokens["mbp"][:12], True)
    fleet.job(node="id-mbp")
    fleet.clock.now += fleet.coord.guided_wait_s + 60
    fleet.coord.lease(fleet.ids["x3"], fleet.tokens["x3"])
    fleet.coord.set_paused(fleet.tokens["mbp"][:12], False)

    assert fleet.lease("mbp")["params"]["guided"] == "required"


def test_a_failure_that_is_the_nodes_doing_lets_the_step_go_elsewhere(fleet):
    fleet.node("x3")
    fleet.node("mbp")
    job = fleet.job(node="id-mbp")
    task = fleet.lease("mbp")

    fleet.fail("mbp", task, "ModuleNotFoundError: No module named 'pycolmap'")

    assert fleet.lease("x3")["stage"] == "sfm/colmap"
    assert "mbp" in fleet.stage(job)["note"]


def test_a_named_node_out_of_memory_lets_the_step_go_elsewhere(fleet):
    fleet.node("x3", memory_gb=64)
    fleet.node("mbp", memory_gb=32)
    job = fleet.job(node="id-mbp", products=("mesh_dense",))
    fleet.complete("mbp", fleet.lease("mbp"))
    task = fleet.lease("mbp")
    assert task["stage"] == "mesh/openmvs"
    memory = {"kill": True, "limit_bytes": 30_000_000_000}

    fleet.fail("mbp", task, "StageMemoryError: out of memory", memory=memory)

    assert fleet.lease("mbp") is None
    assert fleet.lease("x3")["stage"] == "mesh/openmvs"
    assert "mbp ran out of memory" in fleet.stage(job, "mesh/openmvs")["note"]


# Over HTTP: who may name which node.


@pytest.fixture
def api(tmp_path, clock):
    app = create_app(
        ServerConfig(root=tmp_path / "server", bundles_dir=tmp_path / "bundles"), clock
    )
    coord = app.state.coordinator
    client = TestClient(app, base_url="http://testserver")
    coord.add_token(_sha("owner-studio"), "owner", role="studio")
    return client, coord


def _register(coord, name, role="node", drops=True):
    sha = _sha(name)
    coord.add_token(sha, name, role=role)
    coord.register_agent(
        name, ["cpu"], None, ["sfm/colmap", "datasheet/full"],
        {"node_id": f"id-{name}", "drops_members_files": drops}, sha,
        {s: STAGES[s].version for s in ("sfm/colmap", "datasheet/full")},
    )  # fmt: skip


def test_the_server_says_it_takes_a_named_node(api):
    client, _ = api
    assert "job_node" in client.get(f"{B}/health").json()["features"]


def test_the_nodes_list_says_what_to_name_each_by(api):
    client, coord = api
    _register(coord, "x3")
    client.headers["Authorization"] = "Bearer owner-studio"

    (node,) = client.get(f"{B}/nodes").json()["nodes"]

    assert (node["key"], node["nameable"]) == ("id-x3", True)


def test_a_member_may_name_only_a_node_that_takes_members_work(fleet):
    fleet.node("x3")
    fleet.node("old", token="old")  # noqa: S106
    with fleet.coord._db:
        fleet.coord._db.execute(
            "UPDATE agents SET machine=? WHERE name='old'", ('{"node_id": "id-old"}',)
        )
        fleet.coord._db.execute(
            "INSERT INTO members (member_id, name, role, created_at) VALUES"
            " ('mem', 'Ada', 'member', 0)"
        )

    fleet.job(node="id-x3", member="mem")
    with pytest.raises(JobError, match="old does not take your work"):
        fleet.job(node="id-old", member="mem")
    listed = {n["name"]: n["nameable"] for n in fleet.coord.nodes("mem")}
    assert listed == {"x3": True, "old": False}


def test_a_posted_job_keeps_its_node_until_it_is_told_not_to(api):
    client, coord = api
    _register(coord, "x3")
    client.headers["Authorization"] = "Bearer owner-studio"
    photo = b"\xff\xd8\xffa photograph"
    sha = hashlib.sha256(photo).hexdigest()
    assert client.put(f"{B}/blobs/{sha}", content=photo).status_code == 201
    body = {"kind": "full_pass", "recipe": "e2e-1",
            "inputs": {"working_images": [{"run_id": "r", "photo_id": "1", "sha256": sha}]},
            "params": {"products": [], "node": "id-x3"}}  # fmt: skip

    made = client.post(f"{B}/jobs", json=body)

    assert made.status_code == 200, made.text
    assert "warnings" not in made.json() or "node" not in str(made.json()["warnings"])
    job = f"{B}/jobs/{made.json()['job_id']}"
    assert client.get(job).json()["node"]["name"] == "x3"
    assert client.post(f"{job}/automatic").status_code == 200
    assert "node" not in client.get(job).json()
    assert client.post(f"{job}/automatic").status_code == 409
