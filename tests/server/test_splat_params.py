"""The splat's size and steps are the job's to choose, apart from the working size (Brush took
25 minutes for 14 photographs at 3200 px, 2026-12-24)."""

import dataclasses
import io
import json
import tarfile

import numpy as np
import pytest
import scene
import trimesh
from PIL import Image

from recon.stages import STAGES, external, splat_brush

B = "/server/v1"
DENSE = ["sfm/colmap", "mesh/openmvs", "splat/brush", "datasheet/full"]


def _brush(tmp_path, monkeypatch, params, size):
    model = tmp_path / "src" / "undistorted"
    (model / "images").mkdir(parents=True)
    Image.new("RGB", size).save(model / "images" / "000000.jpg")
    with tarfile.open(tmp_path / "sfm.tar", "w") as t:
        t.add(model, arcname="undistorted")
    seen: list = []

    def run(cmd, cwd, container=None):
        seen.extend(cmd)
        (cwd / "export").mkdir()
        (cwd / "export" / "splat.ply").write_bytes(b"ply")
        return type("Done", (), {"returncode": 0, "stdout": "", "stderr": ""})()

    monkeypatch.setattr(external, "run", run)
    monkeypatch.setattr(splat_brush, "tool_path", lambda name: "brush")
    (tmp_path / "work").mkdir()
    splat_brush.run({"sfm_tar": tmp_path / "sfm.tar"}, params, tmp_path / "work")
    flag = {k: seen[seen.index(k) + 1] for k in ("--max-resolution", "--total-steps")}
    return int(flag["--max-resolution"]), int(flag["--total-steps"])


@pytest.mark.parametrize(
    ("params", "size", "want"),
    [
        ({}, (3200, 2400), (1920, 15_000)),
        ({"splat_resolution": 1280, "splat_steps": 4000}, (3200, 2400), (1280, 4000)),
        ({"splat_resolution": 4096}, (2000, 1500), (2000, 15_000)),  # never above the photographs
    ],
)
def test_brush_is_given_the_splats_own_size_and_steps(tmp_path, monkeypatch, params, size, want):
    assert _brush(tmp_path, monkeypatch, params, size) == want


@pytest.mark.parametrize(
    "params",
    [{"splat_resolution": 320}, {"splat_resolution": 8000}, {"splat_steps": 10}, {"steps": 100}],
)
def test_splat_settings_outside_their_range_are_refused(server, params):
    body = scene.upload_scene(server) | {"params": params}
    assert server.post(f"{B}/jobs", json=body).status_code == 422


def test_each_dense_task_gets_its_own_parameters_and_the_sheet_says_them(server, monkeypatch):
    glb = io.BytesIO()
    trimesh.creation.box().export(glb, file_type="glb")
    stats = json.dumps(
        {
            "image_long_side": 3200,
            "features": 8000,
            "dense": {"mesh_dense": {"resolution_level": 1}},
        }
    ).encode()

    def fake(produced):
        def fn(inputs, params, workdir):
            for name, data in produced.items():
                (workdir / name).write_bytes(data)
            return {name: workdir / name for name in produced}

        return fn

    for name, produced in {
        "sfm/colmap": {"sfm_tar": b"tar", "sfm_stats": stats, "sfm_cameras": b"{}"},
        "mesh/openmvs": {"mesh_dense_glb": glb.getvalue()},
        "splat/brush": {"splat_ply": b"ply"},
    }.items():
        monkeypatch.setitem(STAGES, name, dataclasses.replace(STAGES[name], fn=fake(produced)))
    agent = server.post(
        f"{B}/agents/register",
        json={
            "name": "all",
            "stages": DENSE,
            "versions": {s: STAGES[s].version for s in DENSE},
            "backends": ["cpu", "mps"],
        },
    ).json()["agent_id"]
    image = scene.put(server, scene.png(128, np.uint8))
    photos = [{"photo_id": f"{i:06d}.jpg", "sha256": image} for i in range(4)]
    params = {
        "products": ["mesh_dense", "splat"],
        "splat_steps": 5000,
        "resolution_level": 2,
        "max_resolution": 2400,
    }
    body = {"kind": "full_pass", "recipe": "e2e-1", "inputs": {"working_images": photos}}
    made = server.post(f"{B}/jobs", json=body | {"params": params}).json()
    assert not [w for w in made.get("warnings", []) if "params." in w]

    given = {}
    while (r := server.post(f"{B}/tasks/lease", json={"agent_id": agent})).status_code == 200:
        task = r.json()
        given[task["stage"]] = task["params"]
        outputs = {}
        for name, data in {
            "sfm/colmap": {"sfm_tar": b"tar", "sfm_stats": stats, "sfm_cameras": b"{}"},
            "mesh/openmvs": {"mesh_dense_glb": glb.getvalue()},
            "splat/brush": {"splat_ply": b"ply"},
            "datasheet/full": {"datasheet": b"{}"},
        }[task["stage"]].items():
            outputs[name] = scene.put(server, data)
        done = {"agent_id": agent, "outputs": outputs}
        assert server.post(f"{B}/tasks/{task['task_id']}/complete", json=done).status_code == 200

    assert given["mesh/openmvs"] == {"resolution_level": 2, "max_resolution": 2400}
    assert given["splat/brush"] == {"splat_steps": 5000}
    assert given["datasheet/full"]["dense_params"] == {
        "mesh_dense": given["mesh/openmvs"],
        "splat": given["splat/brush"],
    }


def test_the_datasheet_records_what_the_splat_and_dense_mesh_used(tmp_path):
    preview = tmp_path / "preview"
    preview.write_text(json.dumps({"working": {"long_side": 3200}}))
    stats = tmp_path / "sfm.json"
    stats.write_text(
        json.dumps(
            {
                "image_long_side": 3200,
                "features": 8000,
                "dense": {"mesh_dense": {"resolution_level": 1, "max_resolution": 3200}},
            }
        )
    )
    splat = tmp_path / "splat.ply"
    splat.write_bytes(b"ply")
    dense = tmp_path / "dense.glb"
    trimesh.creation.box().export(dense, file_type="glb")
    (tmp_path / "out").mkdir()
    sheet = STAGES["datasheet/full"].fn(
        {"preview": preview, "sfm_stats": stats, "splat_ply": splat, "mesh_dense_glb": dense},
        {
            "job_id": "job-x",
            "dense_params": {"splat": {"splat_steps": 5000}, "mesh_dense": {"resolution_level": 2}},
        },
        tmp_path / "out",
    )
    working = json.loads(sheet["datasheet"].read_text())["provenance"]["working"]
    assert working["splat"] == {"max_resolution": 1920, "steps": 5000}
    assert working["mesh_dense"] == {"resolution_level": 2, "max_resolution": 3200}
