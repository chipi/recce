"""What a Studio uploaded for a job it never asked for does not stay on the server's disk."""

import json
import os
import threading
import time

import scene

from recon.server.cleanup import UNNAMED_GRANT_GRACE_S

B = "/server/v1"


def _age(server, shas, seconds=UNNAMED_GRANT_GRACE_S + 60):
    store = server.app.state.store
    then = time.time() - seconds
    for sha in shas:
        os.utime(store.path(sha), (then, then))


def _upload(server, data):
    assert server.put(f"{B}/blobs/{scene.sha(data)}", content=data).status_code == 201
    return scene.sha(data)


def test_an_upload_no_job_came_for_is_removed_after_a_day(server):
    coord, store = server.app.state.coordinator, server.app.state.store
    lost = _upload(server, b"a photograph whose job was never sent")
    young = _upload(server, b"another, still on its way")
    _age(server, [lost])
    _age(server, [young], UNNAMED_GRANT_GRACE_S - 3600)
    before = coord.stored_bytes("owner")

    coord.collect_garbage()

    assert not store.has(lost) and store.has(young)
    assert coord.granted("owner", [lost, young]) == {young}
    assert before - coord.stored_bytes("owner") == len(b"a photograph whose job was never sent")


def test_what_a_job_names_is_kept_however_old(server):
    body = scene.upload_scene(server)
    # An input the job declares, which its first stage does not read.
    spare = _upload(server, b"declared by the job")
    body["inputs"]["depth"][0]["sha256"] = spare
    assert server.post(f"{B}/jobs", json=body).status_code == 200
    coord, store = server.app.state.coordinator, server.app.state.store
    held = set(store.hashes())
    _age(server, held)

    coord.collect_garbage()

    assert set(store.hashes()) == held


def test_asking_whether_the_server_has_a_blob_keeps_it(server):
    """The Studio asks, then does not send what is there: the job comes after."""
    store = server.app.state.store
    sha = _upload(server, b"asked about again")
    _age(server, [sha])

    assert server.head(f"{B}/blobs/{sha}").status_code == 200
    server.app.state.coordinator.collect_garbage()

    assert store.has(sha)


def test_a_job_keeps_what_it_declared_and_no_stage_reads(server):
    coord, store = server.app.state.coordinator, server.app.state.store
    data = b"declared, read by no task"
    sha = _upload(server, data)
    body = scene.upload_scene(server)
    assert server.post(f"{B}/jobs", json=body).status_code == 200
    with coord._db:
        coord._db.execute(
            "UPDATE jobs SET inventory=?", (json.dumps({"items": [{"key": "k", "sha256": sha}]}),)
        )
    _age(server, [sha])

    coord.collect_garbage()

    assert store.has(sha)


def test_a_head_never_says_yes_to_a_blob_the_cleanup_takes_meanwhile(server, monkeypatch):
    coord, store = server.app.state.coordinator, server.app.state.store
    sha = _upload(server, b"asked about as the cleanup runs")
    _age(server, [sha])
    size, collectors = store.size, []

    def size_as_a_collection_starts(name):
        found = size(name)
        if name == sha and not collectors:
            collectors.append(threading.Thread(target=coord.collect_garbage))
            collectors[0].start()
            collectors[0].join(1)  # held up by the lock, when there is one
        return found

    monkeypatch.setattr(store, "size", size_as_a_collection_starts)
    monkeypatch.setattr(coord, "_blob_size", size_as_a_collection_starts)

    said = server.head(f"{B}/blobs/{sha}")
    collectors[0].join(30)

    assert said.status_code != 200 or store.has(sha)


def test_an_upload_that_goes_on_for_days_keeps_its_first_blobs(server):
    """The job is sent when the last file is: the first ones are a day old by then."""
    coord, store = server.app.state.coordinator, server.app.state.store
    first = _upload(server, b"sent the day before yesterday")
    _age(server, [first], 2 * UNNAMED_GRANT_GRACE_S)
    latest = _upload(server, b"sent a moment ago")

    coord.collect_garbage()

    assert store.has(first) and store.has(latest)


def test_what_was_collected_is_sent_again_and_the_job_is_taken(server):
    coord = server.app.state.coordinator
    body = scene.upload_scene(server)
    held = list(server.app.state.store.hashes())
    data = {sha: server.app.state.store.get(sha) for sha in held}
    _age(server, held)
    coord.collect_garbage()

    refused = server.post(f"{B}/jobs", json=body)
    assert refused.status_code == 400 and "not uploaded" in refused.text
    for sha, content in data.items():  # as the Studio does: ask, and send what is not there
        assert server.head(f"{B}/blobs/{sha}").status_code == 404
        assert server.put(f"{B}/blobs/{sha}", content=content).status_code == 201

    assert server.post(f"{B}/jobs", json=body).status_code == 200
