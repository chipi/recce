"""A pass is failed, partial or complete by the share of its photographs in the model it delivers.
The thresholds are first guesses: the tests take them from the module or set their own."""

import json

import numpy as np
import pytest
import survey_scene as ss
import trimesh
from PIL import Image

from recon import pass_outcome
from recon.stages import STAGES, datasheet, sfm_colmap

# Photographs over the ground that solve together, and the number of them used.
GRID = 9


def _noise(folder, count: int) -> list:
    """Photographs of nothing: they match no other."""
    rng = np.random.default_rng(5)
    paths = []
    for i in range(count):
        paths.append(folder / f"noise{i:02d}.jpg")
        Image.fromarray(rng.integers(0, 255, (ss.H, ss.W), np.uint8)).save(paths[-1])
    return paths


def _solve(tmp_path, noise: int) -> dict:
    """The stage run on GRID photographs that solve and `noise` that do not."""
    preview = tmp_path / "preview"
    preview.write_text(json.dumps({"working": {"depth": False}}))
    images = ss.grid(tmp_path, 1.2)[:GRID] + _noise(tmp_path, noise)
    inputs = {"preview": preview}
    inputs |= {f"image/run-1/{i + 1:06d}.jpg": path for i, path in enumerate(images)}
    (tmp_path / "work").mkdir()
    return STAGES["sfm/colmap"].fn(inputs, {"features": 2000}, tmp_path / "work")


def _sheet(tmp_path, stats: dict, photos: int, depth: bool = False) -> dict:
    mesh = tmp_path / ("mesh.ply" if depth else "dense.glb")
    mesh.write_bytes(trimesh.creation.box().export(file_type=mesh.suffix[1:]))
    path = tmp_path / "sfm.json"
    path.write_text(json.dumps(stats))
    inputs = {"sfm_stats": path, "mesh_ply" if depth else "mesh_dense_glb": mesh}
    if depth:
        inputs["mesh_glb"] = mesh
    out = datasheet.run(inputs, {"counts": {"photos": photos}}, tmp_path)
    return json.loads(out["datasheet"].read_text())


def test_the_first_guesses():
    assert (pass_outcome.POOR_BELOW, pass_outcome.COMPLETE_FROM) == (0.65, 0.95)


def test_the_share_a_split_and_a_caveat_decide_the_outcome(monkeypatch):
    monkeypatch.setattr(pass_outcome, "POOR_BELOW", 0.3)
    monkeypatch.setattr(pass_outcome, "COMPLETE_FROM", 0.8)

    assert pass_outcome.judge(80, 100) == {"state": "complete", "poor": False, "reasons": []}
    partial = pass_outcome.judge(79, 100)
    assert (partial["state"], partial["poor"]) == ("partial", False)
    assert partial["reasons"] == ["79 of 100 photographs placed; 21 are not in the model"]
    poor = pass_outcome.judge(29, 100)
    assert (poor["state"], poor["poor"]) == ("partial", True)
    assert pass_outcome.said(poor) == (
        "A poor result: 29 of 100 photographs placed (29%); 71 are not in the model."
    )
    split = pass_outcome.judge(99, 100, models=2)
    assert split["state"] == "partial" and "2 models" in split["reasons"][0]
    for focal, words in (("undetermined", "not determined"), ("from-prior", "camera's file")):
        caveat = pass_outcome.judge(100, 100, focal=focal)
        assert (caveat["state"], caveat["poor"]) == ("partial", False)
        assert words in caveat["reasons"][0]
    assert pass_outcome.judge(100, 100, focal="determined")["state"] == "complete"


def test_just_under_the_poor_line_is_not_rounded_up_to_it():
    found = pass_outcome.judge(24, 37)  # 64.9%

    assert found["poor"] and "(64%)" in found["reasons"][0]


@pytest.mark.parametrize(
    ("registered", "photos", "tiny"),
    [(3, 228, True), (20, 228, True), (23, 228, False), (3, 3, False), (3, 8, True)],
)
def test_a_handful(registered, photos, tiny):
    assert pass_outcome.tiny(registered, photos) is tiny


def test_a_handful_fails_the_pass_and_keeps_what_shows_which(tmp_path, monkeypatch):
    monkeypatch.setattr(pass_outcome, "tiny", lambda *a: True)  # a real solve, called a handful

    with pytest.raises(ValueError) as raised:
        _solve(tmp_path, 0)

    said = str(raised.value)
    kept = tmp_path / "work" / "diagnosis"
    shown = json.loads((kept / "cameras.json").read_text())
    assert said.startswith(f"only {len(shown['cameras'])} of {GRID} photographs were placed: ")
    assert len(said) <= 440 and "Counts:" in said
    assert shown["points"] and shown["cameras"][0]["run_id"] == "run-1"
    assert (kept / "database.db").is_file() and not (kept / "sparse").exists()
    assert not (tmp_path / "work" / "model" / "undistorted").exists()  # nothing to build on


def test_under_the_poor_line_the_pass_still_builds_and_says_it_first(tmp_path):
    out = _solve(tmp_path, 12)  # 8 or 9 of 21

    stats = json.loads(out["sfm_stats"].read_text())
    assert out["sfm_tar"].is_file() and not (tmp_path / "work" / "diagnosis").exists()
    assert stats["outcome"]["state"] == "partial" and stats["outcome"]["poor"] is True
    assert stats["warning"].startswith(f"A poor result: {stats['registered']} of 21 ")
    sheet = _sheet(tmp_path, stats, 21)
    assert sheet["outcome"] == stats["outcome"]
    assert sheet["limits"][0] == pass_outcome.said(stats["outcome"])
    assert not any(line.startswith("A partial result") for line in sheet["limits"])


def test_a_share_between_the_lines_is_partial_and_still_builds(tmp_path, monkeypatch):
    monkeypatch.setattr(pass_outcome, "POOR_BELOW", 0.5)

    out = _solve(tmp_path, 6)  # 9 of 15: 60%

    stats = json.loads(out["sfm_stats"].read_text())
    assert out["sfm_tar"].is_file() and stats["registered"] < 0.7 * stats["photos"]
    assert stats["outcome"]["state"] == "partial"
    assert f"{stats['registered']} of 15 photographs placed" in stats["outcome"]["reasons"][0]
    assert stats["warning"]
    sheet = _sheet(tmp_path, stats, 15)
    assert sheet["outcome"] == stats["outcome"]
    assert sheet["limits"][0].startswith("A partial result: ")


def test_a_share_at_the_complete_line_is_complete(tmp_path, monkeypatch):
    monkeypatch.setattr(pass_outcome, "COMPLETE_FROM", 0.75)

    out = _solve(tmp_path, 1)  # 8 or 9 of 10

    stats = json.loads(out["sfm_stats"].read_text())
    assert stats["outcome"] == {"state": "complete", "poor": False, "reasons": []}
    assert "warning" not in stats
    sheet = _sheet(tmp_path, stats, 10)
    assert sheet["outcome"]["state"] == "complete"
    assert not sheet["limits"][0].startswith("A partial result")


def test_a_capture_with_depth_is_not_failed_for_few_placed_by_the_images(tmp_path, monkeypatch):
    """The phone's poses place the model; photographs without them that do not join are left
    out, as before."""
    preview = tmp_path / "preview"
    preview.write_text(json.dumps({"working": {"depth": True}}))
    inputs = {"preview": preview}
    for i in range(20):
        Image.new("RGB", (64, 48)).save(tmp_path / f"{i}.jpg")
        inputs[f"image/run-1/{i + 1:06d}.jpg"] = tmp_path / f"{i}.jpg"
    posed = [type("Shot", (), {"image": tmp_path / f"{i}.jpg"}) for i in range(3)]

    def build(shots, out, **kw):
        (out / "undistorted" / "images").mkdir(parents=True)
        return {"images": 3, "photos": 20, "registered": 3, "unregistered": 17}

    monkeypatch.setattr(sfm_colmap, "shots", lambda *a: posed)
    monkeypatch.setattr(sfm_colmap.sfm, "build", build)
    monkeypatch.setattr(sfm_colmap, "_cameras_document", lambda *a: {})
    monkeypatch.setattr(sfm_colmap, "_measures", lambda *a: {})
    (tmp_path / "work").mkdir()

    out = STAGES["sfm/colmap"].fn(inputs, {}, tmp_path / "work")

    stats = json.loads(out["sfm_stats"].read_text())
    assert stats["outcome"]["state"] == "partial"
    sheet = _sheet(tmp_path, stats, 20, depth=True)
    assert sheet["outcome"]["state"] == "partial"
    assert sheet["limits"][0].startswith("A poor result: 3 of 20")


def test_a_pass_without_a_solve_states_the_outcome_from_its_counts(tmp_path):
    mesh = tmp_path / "mesh.ply"
    mesh.write_bytes(trimesh.creation.box().export(file_type="ply"))
    preview = tmp_path / "preview.json"
    preview.write_text(json.dumps({"inputs": {"posed": 10}, "cameras": []}))

    out = datasheet.run(
        {"mesh_ply": mesh, "mesh_glb": mesh, "preview": preview},
        {"counts": {"photos": 10}},
        tmp_path,
    )

    assert json.loads(out["datasheet"].read_text())["outcome"]["state"] == "complete"


def test_the_results_of_the_stages_before_the_outcome_are_not_taken():
    assert int(STAGES["sfm/colmap"].version) >= 14
    assert int(STAGES["datasheet/full"].version) >= 19
