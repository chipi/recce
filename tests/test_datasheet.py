"""The full pass's datasheet stage."""

import json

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
