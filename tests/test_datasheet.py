"""The full pass's datasheet stage."""

import json

import pytest
import trimesh

from recon.stages import datasheet


def test_a_photo_only_pass_counts_what_colmap_registered(tmp_path):
    """Without depth the preview places nothing; COLMAP's model says how many photographs it
    placed (the no-LiDAR desk showed 0 of 89 when COLMAP registered 88, 2026-12-24)."""
    glb = tmp_path / "dense.glb"
    glb.write_bytes(trimesh.creation.box().export(file_type="glb"))
    stats = tmp_path / "sfm.json"
    stats.write_text(json.dumps({"images": 88, "photos": 89, "points": 1000, "scale": "arbitrary"}))
    out = datasheet.run(
        {"mesh_dense_glb": glb, "sfm_stats": stats}, {"counts": {"photos": 89}}, tmp_path
    )
    sheet = json.loads(next(iter(out.values())).read_text())
    assert sheet["registration"] == {"photos": 89, "registered": 88}


def test_a_photo_only_pass_sized_by_markers_says_so(tmp_path):
    glb = tmp_path / "dense.glb"
    glb.write_bytes(trimesh.creation.box().export(file_type="glb"))
    stats = tmp_path / "sfm.json"
    stats.write_text(json.dumps({"images": 40, "scale": "scaled-by-markers", "markers": {
        "metres_per_unit": 0.4, "spread": None, "from": "bars", "bars": 1, "markers": 2,
        "check": 0.004}}))  # fmt: skip
    out = datasheet.run({"mesh_dense_glb": glb, "sfm_stats": stats}, {}, tmp_path)
    sheet = json.loads(next(iter(out.values())).read_text())
    assert sheet["scale"]["state"] == "scaled-by-markers"
    assert sheet["scale"]["markers"]["metres_per_unit"] == 0.4
    assert sheet["mesh"]["unit"] == "m"
    assert any("agree with it within 0.4%" in line for line in sheet["limits"])


@pytest.mark.parametrize("workflow", [{"id": "drone", "version": 2}, None])
def test_the_datasheet_says_which_workflow_made_it(tmp_path, workflow):
    glb = tmp_path / "dense.glb"
    glb.write_bytes(trimesh.creation.box().export(file_type="glb"))
    params = {"workflow": workflow} if workflow else {}
    out = datasheet.run({"mesh_dense_glb": glb}, params, tmp_path)
    sheet = json.loads(out["datasheet"].read_text())
    assert sheet.get("provenance") == ({"workflow": workflow} if workflow else None)


def test_a_dense_only_pass_from_phone_poses_keeps_the_phones_scale(tmp_path):
    """A LiDAR capture whose workflow makes only the dense mesh is still in the phone's metres
    (the desk came out 'size unknown', 2026-12-24): the model is built at the phone's poses."""
    glb = tmp_path / "dense.glb"
    glb.write_bytes(trimesh.creation.box().export(file_type="glb"))
    stats = tmp_path / "sfm.json"
    stats.write_text(
        json.dumps({"images": 83, "points": 1000})
    )  # built at given poses: no scale key
    preview = tmp_path / "preview.json"
    preview.write_text(json.dumps({"scale_state": "metric-from-priors", "cameras": []}))
    out = datasheet.run(
        {"mesh_dense_glb": glb, "sfm_stats": stats, "preview": preview}, {}, tmp_path
    )
    sheet = json.loads(next(iter(out.values())).read_text())
    assert sheet["scale"]["state"] == "metric-from-priors" and sheet["mesh"]["unit"] == "m"


def _sheet_of(tmp_path, stats: dict, photos: int) -> dict:
    glb = tmp_path / "dense.glb"
    glb.write_bytes(trimesh.creation.box().export(file_type="glb"))
    path = tmp_path / "sfm.json"
    path.write_text(json.dumps(stats))
    out = datasheet.run(
        {"mesh_dense_glb": glb, "sfm_stats": path}, {"counts": {"photos": photos}}, tmp_path
    )
    return json.loads(out["datasheet"].read_text())


def test_a_pass_that_places_few_of_its_photographs_says_so_first(tmp_path):
    models = [{"images": 31}, {"images": 40}, {"images": 12}]
    sheet = _sheet_of(tmp_path, {"images": 31, "models": models}, 155)
    assert sheet["limits"][0] == (
        "Only 31 of 155 photographs could be placed: the others did not connect to them. The "
        "model covers what those 31 saw. They fall into 3 separate pieces."
    )
    assert sheet["registration"] == {"photos": 155, "registered": 31, "share": 0.2, "pieces": 3}


def test_a_pass_that_places_most_of_its_photographs_only_states_the_share(tmp_path):
    sheet = _sheet_of(tmp_path, {"images": 140, "models": [{"images": 140}]}, 149)
    assert not any("could be placed" in line for line in sheet["limits"])
    assert sheet["registration"]["share"] == 0.94 and sheet["registration"]["pieces"] == 1
