"""A retry of mesh/openmvs runs only the steps that are not already done by the same command line
(ADR-0023). No Docker and no OpenMVS here: `external.run` is faked."""

import json
import shutil
import tarfile
from pathlib import Path

import pytest
import trimesh

from recon.stages import STAGES, external, mesh_openmvs
from test_dense_memory import _tar

STEPS = ["InterfaceCOLMAP", "DensifyPointCloud", "ReconstructMesh", "TextureMesh"]
ASKED = {"photos": 226, "points": 20_217_631, "faces": 7_768_394}


def _ply(element, count):
    return b"ply\nformat binary_little_endian 1.0\nelement %s %d\nend_header\n" % (element, count)


class Programs:
    """The four programs, writing what the real ones leave. `killed`: the step that dies, after
    it has written part of its output."""

    def __init__(self, points, faces, killed=None):
        self.points, self.faces, self.killed, self.ran, self.found = points, faces, killed, [], {}

    def __call__(self, cmd, cwd, container=None):
        program = cmd[0]
        self.ran.append(program)
        self.found[program] = sorted(p.name for p in cwd.iterdir())
        if program == self.killed:
            (cwd / f"half-{program}").write_bytes(b"half")
            raise external.StageMemoryError("the system killed it", oom_confirmed=True)
        if program == "InterfaceCOLMAP":
            (cwd / "scene.mvs").write_bytes(b"scene")
        if program == "DensifyPointCloud":
            (cwd / "scene_dense.mvs").write_bytes(b"dense")
            (cwd / "scene_dense.ply").write_bytes(_ply(b"vertex", self.points))
            (cwd / "depth0000.dmap").write_bytes(b"depths")
            (cwd / "DensifyPointCloud-1.log").write_bytes(b"said")
        if program == "ReconstructMesh":
            (cwd / "scene_dense_mesh.ply").write_bytes(_ply(b"face", self.faces))
        if program == "TextureMesh":
            trimesh.creation.box().export(cwd / "scene_textured.glb")
        done = {"returncode": 0, "stdout": "", "stderr": "", "peak_bytes": 0}
        return type("Done", (), done)()


def _run(
    tmp_path, monkeypatch, name, *, kept=None, killed=None, allowed_gb=23.6, params=None,
    photos=226, points=ASKED["points"], faces=ASKED["faces"],
):  # fmt: skip
    """One attempt in a task folder of its own, given what `kept` left."""
    programs = Programs(points, faces, killed)
    monkeypatch.setattr(external, "run", programs)
    monkeypatch.setattr(mesh_openmvs, "_runner", lambda model: ([], str(model)))
    monkeypatch.setattr(mesh_openmvs, "tool_path", lambda name: None)  # bare program names
    monkeypatch.setattr(mesh_openmvs, "_limit_bytes", lambda: allowed_gb * 1e9)
    work = tmp_path / name
    work.mkdir()
    if kept is not None:
        shutil.copytree(kept / STAGES["mesh/openmvs"].keeps, work / external.RESUME_DIR)
    tar = tmp_path / "sfm.tar"
    if not tar.is_file():
        tar = _tar(tmp_path, photos)
    error = made = None
    try:
        made = mesh_openmvs.run({"sfm_tar": tar}, params or {}, work)
    except Exception as exc:
        error = exc
    return programs, work, made, error


def _records(work):
    return {s["step"]: s for s in external.read_steps(work)}


def test_a_retry_runs_only_what_was_not_done(tmp_path, monkeypatch):
    _, first, _, error = _run(tmp_path, monkeypatch, "a", killed="TextureMesh")
    assert error is not None
    programs, work, made, error = _run(tmp_path, monkeypatch, "b", kept=first)
    assert error is None and programs.ran == ["TextureMesh"]
    said = _records(work)
    assert [(n, said[n]["reused"], said[n]["ended"]) for n in STEPS] == [
        ("InterfaceCOLMAP", True, "ok"),
        ("DensifyPointCloud", True, "ok"),
        ("ReconstructMesh", True, "ok"),
        ("TextureMesh", False, "ok"),
    ]
    stats = json.loads(made["mesh_dense_stats"].read_text())
    assert [s["reused"] for s in stats["steps"]] == [True, True, True, False]
    # The half-written output of the killed step is gone before it runs again.
    assert "half-TextureMesh" not in programs.found["TextureMesh"]


def test_a_killed_step_runs_again(tmp_path, monkeypatch):
    _, first, _, _ = _run(tmp_path, monkeypatch, "a", killed="ReconstructMesh")
    programs, _, _, error = _run(tmp_path, monkeypatch, "b", kept=first)
    assert error is None and programs.ran == ["ReconstructMesh", "TextureMesh"]
    assert "half-ReconstructMesh" not in programs.found["ReconstructMesh"]


def test_a_tighter_plan_keeps_densify_and_textures_fewer_faces(tmp_path, monkeypatch):
    _, first, _, _ = _run(tmp_path, monkeypatch, "a", killed="TextureMesh")
    programs, _, _, error = _run(
        tmp_path, monkeypatch, "b", kept=first, params={"tighter_plan": True}
    )  # fmt: skip
    # Filling less, the tighter plan has no room for the mesh at 1.5 px: the first step down.
    assert error is None and programs.ran == ["ReconstructMesh", "TextureMesh"]


def test_a_step_with_other_arguments_runs_again_with_every_later_one(tmp_path, monkeypatch):
    large = {"points": 30_000_000, "photos": 20}
    _, first, _, _ = _run(
        tmp_path, monkeypatch, "a", killed="TextureMesh", allowed_gb=56, **large
    )  # fmt: skip
    programs, _, _, error = _run(
        tmp_path, monkeypatch, "b", kept=first, allowed_gb=10, **large
    )  # fmt: skip
    assert error is None and programs.ran == ["ReconstructMesh", "TextureMesh"]


@pytest.mark.parametrize("change", ["gone", "shorter"])
def test_a_step_whose_output_is_not_as_it_was_runs_again(tmp_path, monkeypatch, change):
    _, first, _, _ = _run(tmp_path, monkeypatch, "a", killed="TextureMesh")
    cloud = first / STAGES["mesh/openmvs"].keeps / "scene_dense.ply"
    cloud.unlink() if change == "gone" else cloud.write_bytes(b"cut")
    programs, _, _, _ = _run(tmp_path, monkeypatch, "b", kept=first)
    assert programs.ran == ["DensifyPointCloud", "ReconstructMesh", "TextureMesh"]


def test_a_model_that_brings_its_own_marks_is_not_believed(tmp_path, monkeypatch):
    _, first, _, _ = _run(tmp_path, monkeypatch, "a")
    keeps = STAGES["mesh/openmvs"].keeps
    shutil.copytree(first / keeps, tmp_path / "src" / Path(keeps))
    (tmp_path / "sfm.tar").unlink()

    with tarfile.open(tmp_path / "sfm.tar", "w") as t:
        t.add(tmp_path / "src" / "undistorted", arcname="undistorted")
    programs, _, _, _ = _run(tmp_path, monkeypatch, "b")
    assert programs.ran == STEPS


@pytest.mark.parametrize("prefix", ["", "undistorted/../"], ids=["top level", "climbing"])
def test_a_model_cannot_bring_the_runners_own_marks(tmp_path, monkeypatch, prefix):
    """The runner puts kept steps and their note beside the model; a tar must not."""
    _, first, _, _ = _run(tmp_path, monkeypatch, "a")
    kept = first / STAGES["mesh/openmvs"].keeps
    note = tmp_path / "note.json"
    note.write_text("{}")
    with tarfile.open(tmp_path / "sfm.tar", "a") as t:
        t.add(kept, arcname=f"{prefix}{external.RESUME_DIR}")
        t.add(note, arcname=f"{prefix}recce-resume.json")

    programs, work, _, _ = _run(tmp_path, monkeypatch, "b")

    assert programs.ran == STEPS
    assert not (work / "recce-resume.json").exists()


def test_a_link_in_a_model_is_not_followed(tmp_path, monkeypatch):
    _run(tmp_path, monkeypatch, "a")
    link = tarfile.TarInfo("undistorted/aside")
    link.type, link.linkname = tarfile.SYMTYPE, ".."
    mark = tarfile.TarInfo("undistorted/aside/recce-resume.json")
    with tarfile.open(tmp_path / "sfm.tar", "a") as t:
        t.addfile(link)
        t.addfile(mark)

    _, work, _, _ = _run(tmp_path, monkeypatch, "b")

    assert not (work / "recce-resume.json").exists()
