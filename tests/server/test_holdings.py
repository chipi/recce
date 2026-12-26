"""What a server holds and how it is removed: each member its own, the owner anyone's."""

# ruff: noqa: F811 -- the fixtures of test_members, imported and then taken by name

import os
import time

import pytest
import scene
from test_members import (
    B,
    Node,
    _files,
    _join,
    _pair,
    _post_job,
    _share,
    app,  # noqa: F401
    owner,  # noqa: F401
    tls,  # noqa: F401
)


def _held(client, **params):
    r = client.get(f"{B}/holdings", params=params)
    assert r.status_code == 200, r.text
    return r.json()


def _remove(client, **body):
    return client.post(f"{B}/holdings/delete", json=body)


def _stored(app, sha):
    return app.state.store.has(sha)


def _done(app, client, n=4):
    body = scene.upload_scene(client, n=n)
    job = _post_job(client, body)
    Node(app, name=f"n-{job}").run()
    return job, body


def test_what_is_held_is_listed_with_sizes_and_the_project(app, owner):
    alice = _join(app, owner, "alice")
    body = scene.upload_scene(alice)
    body["project"] = {"id": "p1", "name": "Desk\x07"}
    job = _post_job(alice, body)
    Node(app).run()
    _, share = _share(alice)
    scene.put(alice, b"sent and never named by a job")

    said = _held(alice)

    (found,) = said["jobs"]
    assert found["job_id"] == job and found["state"] == "done" and found["ended_at"]
    assert found["input_bytes"] > 0 and found["output_bytes"] > 0
    assert found["project"]["name"] == "Desk "  # printable
    (linked,) = said["shares"]
    assert linked["share_id"] == share and linked["bytes"] > 0 and linked["views"] == 0
    assert said["uploads"]["count"] >= 1 and said["uploads"]["oldest_s"] >= 0
    assert said["bytes"] > 0 and said["disk_free_bytes"] > 0
    assert "members" not in said


def test_a_blob_two_jobs_name_goes_with_the_last_of_them(app, owner):
    first, body = _done(app, owner)
    second = _post_job(owner, body)
    photo = body["inputs"]["depth"][0]["sha256"]
    together = _held(owner)["jobs"]
    assert {j["job_id"] for j in together} == {first, second}

    dry = _remove(owner, jobs=[first], dry_run=True).json()
    assert _stored(app, photo) and len(_held(owner)["jobs"]) == 2
    said = _remove(owner, jobs=[first]).json()

    assert said["jobs"] == 1 and said["freed_bytes"] == dry["freed_bytes"]
    assert _stored(app, photo)
    assert _remove(owner, jobs=[second]).json()["freed_bytes"] > 0
    assert not _stored(app, photo)  # at once, not after the collector's hour


def test_two_members_who_hold_one_blob(app, owner):
    alice, bob = _join(app, owner, "alice"), _join(app, owner, "bob")
    body = scene.upload_scene(alice)
    mine = _post_job(alice, body)
    theirs = _post_job(bob, scene.upload_scene(bob))  # the same bytes
    photo = body["inputs"]["depth"][0]["sha256"]

    assert _remove(alice, jobs=[mine]).json()["freed_bytes"] > 0

    assert _stored(app, photo)
    assert bob.get(f"{B}/blobs/{photo}").status_code == 200
    assert alice.get(f"{B}/blobs/{photo}").status_code == 404
    _remove(bob, jobs=[theirs])
    assert not _stored(app, photo)


def test_a_member_never_sees_or_removes_anothers(app, owner):
    alice, bob = _join(app, owner, "alice"), _join(app, owner, "bob")
    body = scene.upload_scene(alice)
    body["project"] = {"id": "p1", "name": "Alice's loft"}
    job = _post_job(alice, body)
    _, share = _share(alice)
    alice_id = _held(alice)["member_id"]

    said = _held(bob)

    assert said["jobs"] == [] and said["shares"] == [] and "members" not in said
    assert "Alice" not in bob.get(f"{B}/holdings").text and job not in str(said)
    assert bob.get(f"{B}/holdings", params={"member_id": alice_id}).status_code == 403
    assert _remove(bob, member_id=alice_id, everything=True, dry_run=True).status_code == 403
    assert _remove(bob, jobs=[job]).status_code == 404
    assert _remove(bob, shares=[share]).status_code == 404
    assert len(_held(alice)["jobs"]) == 1 and len(_held(alice)["shares"]) == 1


def test_the_owner_removes_a_members_data_without_names_and_links(app, owner):
    alice = _join(app, owner, "alice")
    body = scene.upload_scene(alice)
    body["project"] = {"id": "p1", "name": "Alice's loft"}
    job = _post_job(alice, body)
    _, share = _share(alice)
    alice_id = _held(alice)["member_id"]

    totals = {m["name"]: m for m in _held(owner)["members"]}
    theirs = _held(owner, member_id=alice_id)

    assert totals["alice"]["jobs"] == 1 and totals["alice"]["shares"] == 1
    assert "loft" not in str(theirs) and share not in str(theirs)
    assert "project" not in theirs["jobs"][0]
    handle = theirs["shares"][0]["handle"]
    said = _remove(owner, member_id=alice_id, jobs=[job], shares=[handle]).json()
    assert (said["jobs"], said["shares"]) == (1, 1) and said["freed_bytes"] > 0
    assert _held(alice)["jobs"] == [] and _held(alice)["shares"] == []
    assert alice.get(f"{B}/members/me").status_code == 200  # still a member
    log = _held(owner)["deletions"]
    assert {(d["by"], d["of"], d["what"], d["count"]) for d in log[:2]} >= {
        (log[0]["by"], "alice", "jobs", 1),
        (log[0]["by"], "alice", "shares", 1),
    }
    assert [d["of"] for d in _held(alice)["deletions"]] == ["alice", "alice"]


def test_everything_needs_its_confirmation_and_leaves_nothing(app, owner):
    alice = _join(app, owner, "alice")
    before = _files(app)
    _done(app, alice)
    _post_job(alice, scene.upload_scene(alice, n=5))
    _share(alice)
    scene.put(alice, b"never named")

    assert _remove(alice, everything=True).status_code == 409
    assert _remove(alice, everything=True, confirm="yes").status_code == 409
    dry = _remove(alice, everything=True, dry_run=True).json()
    said = _remove(alice, everything=True, confirm="everything").json()

    assert (said["jobs"], said["shares"], said["cancelled"]) == (2, 1, 1) and dry["cancelled"] == 1
    assert said["uploads"] > 0 and said["freed_bytes"] > 0
    held = _held(alice)
    assert (held["jobs"], held["shares"], held["uploads"]["count"], held["bytes"]) == ([], [], 0, 0)
    assert _files(app) == before


def test_finished_jobs_older_than_so_many_days(app, owner, clock):
    old, _ = _done(app, owner)
    clock.now += 10 * 86400
    fresh, _ = _done(app, owner, n=5)
    waiting = _post_job(owner, scene.upload_scene(owner, n=6))

    assert _remove(owner, older_than_days=7).json()["jobs"] == 1

    assert {j["job_id"] for j in _held(owner)["jobs"]} == {fresh, waiting}
    assert old not in str(_held(owner)["jobs"])


def test_unused_uploads_go_at_once(app, owner):
    _, body = _done(app, owner)
    stray = scene.put(owner, b"sent a moment ago and never named")

    said = _remove(owner, uploads=True).json()

    assert said["uploads"] >= 1 and said["jobs"] == 0
    assert not _stored(app, stray) and _stored(app, body["inputs"]["depth"][0]["sha256"])


def test_a_deleted_running_job_stops_its_node_and_takes_no_result(app, owner):
    node = Node(app)
    job = _post_job(owner)
    task = node.lease()
    outputs = node.upload(task)

    assert _remove(owner, jobs=[job]).json()["cancelled"] == 1

    url = f"{B}/tasks/{task['task_id']}"
    who = {"agent_id": node.agent}
    assert node.client.post(f"{url}/heartbeat", json=who).status_code == 409
    assert node.client.post(f"{url}/claim", json=who).status_code == 410
    assert node.complete(task, outputs).status_code == 409
    assert not any(_stored(app, sha) for sha in outputs.values())


def test_a_job_is_not_made_of_an_input_removed_while_it_was_being_read(app, owner, monkeypatch):
    body = scene.upload_scene(owner)
    coord = app.state.coordinator
    make = coord.create_job_of_stored

    def removed_first(*args):
        assert _remove(owner, uploads=True).status_code == 200
        return make(*args)

    monkeypatch.setattr(coord, "create_job_of_stored", removed_first)

    refused = owner.post(f"{B}/jobs", json=body)

    assert refused.status_code == 409 and "removed from the server meanwhile" in refused.text
    assert _held(owner)["jobs"] == []


def test_hostile_ids_name_nothing(app, owner, tmp_path):
    keep = tmp_path / "b" / "keep"
    keep.mkdir(parents=True)
    (tmp_path / "precious").write_text("x")
    for bad in ("../precious", "..", "a" * 32 + "/../keep"):
        assert _remove(owner, jobs=[bad]).status_code == 404
        assert _remove(owner, shares=[bad]).status_code == 404
        assert owner.get(f"{B}/holdings", params={"member_id": bad}).status_code == 404
    assert keep.is_dir() and (tmp_path / "precious").exists()


def test_a_removal_stopped_before_the_files_leaves_only_what_the_collector_takes(
    app, owner, monkeypatch
):
    job, body = _done(app, owner)
    photo = body["inputs"]["depth"][0]["sha256"]
    coord = app.state.coordinator

    def stopped(shas):
        raise KeyboardInterrupt

    monkeypatch.setattr(coord, "_discard", stopped)
    try:
        coord.delete_job(job)
    except KeyboardInterrupt:
        pass
    monkeypatch.undo()

    assert _held(owner)["jobs"] == [] and _stored(app, photo)
    assert photo not in coord.granted(_held(owner)["member_id"], [photo])
    os.utime(app.state.store.path(photo), (time.time() - 7200, time.time() - 7200))
    coord.collect_garbage()
    assert not _stored(app, photo)


def test_a_nodes_housekeeping_is_the_owners_alone(app, owner):
    alice = _join(app, owner, "alice")
    Node(app)
    node_id = owner.get(f"{B}/nodes").json()["nodes"][0]["id"]

    said = alice.post(f"{B}/nodes/{node_id}/commands", json={"kind": "reset"})

    assert said.status_code == 403
    (seen,) = alice.get(f"{B}/nodes").json()["nodes"]
    assert not {"holds", "commands", "takes_commands", "keep_note"} & set(seen)
    assert alice.get(f"{B}/settings/late-results").status_code == 403
    other = _pair(app, "studio")
    assert other.get(f"{B}/holdings").status_code == 200


@pytest.mark.parametrize("label", [{"id": "prj-abc123", "name": ""}, {"id": "prj-abc123"}])
def test_a_job_sent_without_a_name_is_taken_and_stores_none(app, owner, label):
    body = scene.upload_scene(owner)
    body["project"] = label
    _post_job(owner, body)

    (job,) = _held(owner)["jobs"]

    assert job["project"] == {"id": "prj-abc123"} and job["photos"] == 4
