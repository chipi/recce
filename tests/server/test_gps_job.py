"""The `positions` document of a job: how it reaches sfm/colmap and what it does to the cache."""

import json

import numpy as np
import scene
from test_from_scratch import ALL, B, _run, agent  # noqa: F401 -- the fixture

from recon.stages import STAGES


def _job(server, clock, positions: dict | None):
    clock.now += 60
    body = scene.upload_scene(server)
    image = scene.put(server, scene.png(128, np.uint8))
    for name in ("depth", "confidence", "preview", "poses"):
        body["inputs"].pop(name, None)
    body["inputs"]["working_images"] = [
        {"photo_id": pid, "sha256": image} for pid in scene.photo_ids(4)
    ]
    if positions is not None:
        body["inputs"]["positions"] = scene.put(server, json.dumps(positions).encode())
    body["params"] = {"products": ["mesh_dense"]}
    made = server.post(f"{B}/jobs", json=body)
    assert made.status_code == 200, made.text
    return made


def test_positions_reach_the_camera_model_and_change_its_key(server, clock, agent):  # noqa: F811
    features = server.get(f"{B}/health").json()["features"]
    assert {"positions", "precise_positions"} <= set(features)
    _job(server, clock, None)
    first = _run(server, agent, "one")
    assert "positions" not in first["sfm/colmap"]["inputs"]

    _job(server, clock, {"photos": []})
    second = _run(server, agent, "two")

    assert "positions" in second["sfm/colmap"]["inputs"]


def test_a_result_of_the_stage_before_positions_is_not_taken():
    stage = STAGES["sfm/colmap"]
    assert stage.version == "29" and STAGES["datasheet/full"].version == "31"
    inputs, params = {"image/r/1.jpg": "a" * 64}, {}
    assert stage.cache_key(inputs, params) != stage.cache_key(inputs | {"positions": "b" * 64}, {})
