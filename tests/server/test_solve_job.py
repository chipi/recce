"""The `solve` document of a job: sfm/colmap reads it as its `preview`, so that the preview's
snapshot is not in its cache key; the datasheet still reads the snapshot (ADR-0021)."""

import json

import numpy as np
import scene
from test_from_scratch import B, _run, agent  # noqa: F401 -- the fixture


def _job(server, clock, latency: float, depth: bool, solve: bool = True) -> dict:
    """A job whose snapshot alone differs with `latency`; the hashes it named."""
    clock.now += 60
    body = scene.upload_scene(server)
    snapshot = scene.put(server, json.dumps({"latency": latency}).encode())
    small = scene.put(server, json.dumps({"working": {}}).encode())
    body["inputs"]["preview"] = snapshot
    if solve:
        body["inputs"]["solve"] = small
    image = scene.put(server, scene.png(128, np.uint8))
    body["inputs"]["working_images"] = [
        {"photo_id": pid, "sha256": image} for pid in scene.photo_ids(4)
    ]
    if not depth:
        for name in ("depth", "confidence", "poses"):
            body["inputs"].pop(name)
    body["params"] = {"products": ["mesh_textured", "mesh_dense"] if depth else ["mesh_dense"]}
    made = server.post(f"{B}/jobs", json=body)
    assert made.status_code == 200, made.text
    return {"snapshot": snapshot, "small": small}


def test_the_camera_solve_reads_the_small_document(server, clock, agent):  # noqa: F811
    named = _job(server, clock, 0.1, depth=False)
    first = _run(server, agent, "one")

    assert first["sfm/colmap"]["inputs"]["preview"] == named["small"]
    assert first["datasheet/full"]["inputs"]["preview"] == named["snapshot"]

    _job(server, clock, 9.0, depth=False)
    second = _run(server, agent, "two")

    # Only the datasheet is made again: the solve's key did not change with the snapshot.
    assert set(second) == {"datasheet/full"}


def test_a_capture_with_depth_gives_the_solve_the_small_document_too(server, clock, agent):  # noqa: F811
    named = _job(server, clock, 0.1, depth=True)
    # The fusion comes first; until the solve is queued only the job holds its document.
    assert named["small"] in server.app.state.coordinator._named()

    ran = _run(server, agent, "one")

    assert ran["sfm/colmap"]["inputs"]["preview"] == named["small"]
    for stage in ("mesh/tsdf", "mesh/textured", "datasheet/full"):
        assert ran[stage]["inputs"]["preview"] == named["snapshot"], stage
        assert "solve" not in ran[stage]["inputs"]


def test_a_studio_that_sends_no_small_document_is_taken_as_before(server, clock, agent):  # noqa: F811
    named = _job(server, clock, 0.1, depth=False, solve=False)

    ran = _run(server, agent, "one")

    assert ran["sfm/colmap"]["inputs"]["preview"] == named["snapshot"]
