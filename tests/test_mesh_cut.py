"""mesh/openmvs takes out of the mesh what no camera sees and, on request, what lies outside the
volume the cameras look at (ADR-0027). No Docker and no OpenMVS here: the programs are faked."""

import json
import tarfile

import numpy as np
import pytest
import trimesh
from PIL import Image

from recon import workflows as wf
from recon.service.app import _from_workflow
from recon.stages import STAGES, external, memory, mesh_cut, mesh_openmvs

W, H, F = 400, 300, 300.0


def look(position, target=(0.0, 0.0, 0.0)):
    """A camera at `position` looking at `target`, z up: what recon.sfm.model_cameras says."""
    at = np.array(position, float)
    z = np.array(target, float) - at
    z /= np.linalg.norm(z)
    x = np.cross(z, [0.0, 0.0, 1.0])
    x /= np.linalg.norm(x)
    rotation = np.column_stack([x, np.cross(z, x), z])
    return {
        "position": at.tolist(), "rotation": rotation.tolist(), "width": W, "height": H,
        "fx": F, "fy": F, "cx": W / 2, "cy": H / 2,
    }  # fmt: skip


def ring(n=8, radius=4.0, height=3.0):
    turns = np.arange(n) * 2 * np.pi / n
    return [look((radius * np.cos(t), radius * np.sin(t), height)) for t in turns]


def sheet(centre, side, n=8):
    """A square in the xy plane, its normal up."""
    at = np.linspace(-side / 2, side / 2, n + 1)
    x, y = np.meshgrid(at, at)
    v = np.column_stack([x.ravel(), y.ravel(), np.zeros(x.size)]) + centre
    i = np.arange((n + 1) * n)
    i = i[i % (n + 1) != n]
    f = np.concatenate([np.column_stack([i, i + 1, i + n + 2]),
                        np.column_stack([i, i + n + 2, i + n + 1])])  # fmt: skip
    return trimesh.Trimesh(v, f, process=False)


# The subject: a box with a sheet shut inside it. The background: a sheet far below.
BOX = trimesh.creation.box((1.0, 1.0, 1.0))
HIDDEN = sheet((0, 0, 0), 0.5)
FAR = sheet((0, 0, -0.51), 16.0, 32)
SCENE = trimesh.util.concatenate([BOX.subdivide().subdivide(), HIDDEN, FAR])


def ply(tmp_path, mesh=SCENE):
    path = tmp_path / "mesh.ply"
    mesh.export(path, encoding="binary")
    return path


def _inside(mesh):
    return np.abs(mesh.triangles_center).max(axis=1) < 0.4


def test_what_no_camera_sees_leaves_and_what_is_seen_stays(tmp_path):
    said = mesh_cut.cut(ply(tmp_path), tmp_path / "cut.ply", ring(), crop=False)
    left = trimesh.load(tmp_path / "cut.ply", process=False)

    assert not _inside(left).any()
    assert said["unseen"]["triangles"] >= len(HIDDEN.faces)
    # Every face of the box's top and sides stays.
    top = (np.abs(left.triangles_center[:, 2] - 0.5) < 1e-6).sum()
    assert top == (np.abs(SCENE.triangles_center[:, 2] - 0.5) < 1e-6).sum()
    assert len(left.faces) == len(SCENE.faces) - said["unseen"]["triangles"]
    # No vertex is left that no face uses.
    assert len(np.unique(left.faces)) == len(left.vertices)
    assert said["unseen"]["area_share"] < 0.02
    assert said["min_views"] == 1
    assert "crop" not in said


def test_the_back_of_a_face_and_a_grazing_look_count(tmp_path):
    flat = sheet((0, 0, 0), 2.0)
    below = mesh_cut.seen(flat.vertices, flat.faces, [look((0.1, 0.1, -4))])
    grazing = mesh_cut.seen(flat.vertices, flat.faces, [look((6, 0, 0.05))])
    assert below.all() and grazing.all()


def test_the_frame_has_a_margin_and_behind_is_not_seen():
    camera = look((0.001, 0, 5))
    half = 5 * (W / 2) / F
    for offset, expected in ((half * 1.02, True), (half * 1.2, False)):
        small = sheet((offset, 0, 0), 0.01, 1)
        turned = camera | {"rotation": [[1, 0, 0], [0, -1, 0], [0, 0, -1]], "position": [0, 0, 5]}
        assert mesh_cut.seen(small.vertices, small.faces, [turned]).all() == expected
    behind = sheet((0, 0, 8), 1.0, 1)
    assert not mesh_cut.seen(behind.vertices, behind.faces, [camera]).any()


def test_the_crop_keeps_the_subject_and_drops_the_background(tmp_path):
    said = mesh_cut.cut(ply(tmp_path), tmp_path / "cut.ply", ring(), crop=True)
    left = trimesh.load(tmp_path / "cut.ply", process=False)
    crop = said["crop"]

    assert np.allclose(crop["centre"], 0, atol=1e-3) and crop["radius"] == pytest.approx(5.0)
    assert np.linalg.norm(left.triangles_center, axis=1).max() <= crop["radius"] + 1e-6
    assert (np.abs(left.triangles_center[:, 2] - 0.5) < 1e-6).any()
    assert 0.5 < crop["area_share"] < 1


def _down_grid():
    return [look((x, y, 20), (x + 0.01, y, 0)) for x in (-4, 0, 4) for y in (-4, 0, 4)]


def _corridor():
    return [look((float(x), 0, 1.5), (x + 10.0, 0, 1.5)) for x in range(8)]


def _outward():
    turns = np.arange(8) * np.pi / 4
    return [look((0.3 * np.cos(t), 0.3 * np.sin(t), 0),
                 (5 * np.cos(t), 5 * np.sin(t), 0)) for t in turns]  # fmt: skip


_NO_PLACE = {
    "grid looking down": _down_grid(),
    "corridor": _corridor(),
    "looking outward": _outward(),
    "two": ring(2),
}


@pytest.mark.parametrize("cameras", _NO_PLACE.values(), ids=_NO_PLACE)
def test_cameras_that_look_at_no_one_place_have_no_subject(cameras):
    assert mesh_cut.subject(cameras) is None


def test_a_crop_without_a_subject_takes_nothing_and_says_so(tmp_path):
    said = mesh_cut.cut(ply(tmp_path, FAR), tmp_path / "cut.ply", _down_grid(), crop=True)
    assert said["crop"] == {"no_subject": True}
    assert len(trimesh.load(tmp_path / "cut.ply", process=False).faces) == len(FAR.faces)


def test_a_cut_that_leaves_nothing_is_a_failure(tmp_path):
    away = [look((0, 0, 5), (0, 0.01, 9))]
    with pytest.raises(ValueError, match="no camera sees"):
        mesh_cut.cut(ply(tmp_path), tmp_path / "cut.ply", away, crop=False)


def test_a_mesh_pinched_to_a_point_by_the_cut_is_written_whole(tmp_path):
    # Two triangles that share one vertex only.
    v = [[0, 0, 0], [1, 0, 0], [0, 1, 0], [-1, 0, 0], [0, -1, 0]]
    bowtie = trimesh.Trimesh(v, [[0, 1, 2], [0, 3, 4]], process=False)
    mesh_cut.cut(ply(tmp_path, bowtie), tmp_path / "cut.ply", [look((0.1, 0.1, 5))], crop=False)
    left = trimesh.load(tmp_path / "cut.ply", process=False)
    assert (len(left.faces), len(left.vertices)) == (2, 5)


def test_the_cut_is_in_the_plan():
    assert memory.cut_gb(14_000_000) == pytest.approx(6.92)
    assert memory.openmvs_gb(1000, faces=14_000_000) == pytest.approx(6.92 / memory.USABLE)


# The stage, with the programs faked.


def _tar(tmp_path):
    und = tmp_path / "src" / "undistorted"
    for name in ("images", "sparse", "sparse_txt"):
        (und / name).mkdir(parents=True)
    Image.new("RGB", (W, H), (90, 120, 150)).save(und / "images" / "000000.jpg")
    # A text model as COLMAP writes it: the world to each camera.
    (und / "sparse_txt" / "cameras.txt").write_text(f"1 PINHOLE {W} {H} {F} {F} {W / 2} {H / 2}\n")
    lines = []
    for i, camera in enumerate(ring(), 1):
        rotation = np.array(camera["rotation"]).T
        four = np.eye(4)
        four[:3, :3] = rotation
        q = trimesh.transformations.quaternion_from_matrix(four)
        t = -rotation @ camera["position"]
        said = " ".join(str(float(v)) for v in (*q, *t))
        lines.append(f"{i} {said} 1 {i:06d}.jpg\n\n")
    (und / "sparse_txt" / "images.txt").write_text("".join(lines))
    (und / "sparse_txt" / "points3D.txt").write_text("")
    (und / "working.json").write_text(json.dumps({"mesh_dense": {"resolution_level": 1}}))
    tar = tmp_path / "sfm.tar"
    with tarfile.open(tar, "w") as t:
        t.add(und, arcname="undistorted")
    return tar


def _textured(path, mesh):
    uv = (mesh.vertices[:, :2] + 8) / 16
    image = Image.new("RGB", (16, 16), (200, 40, 40))
    visual = trimesh.visual.TextureVisuals(uv=uv, image=image)
    trimesh.Trimesh(mesh.vertices, mesh.faces, visual=visual, process=False).export(path)


def _run(tmp_path, monkeypatch, name, params=None, kept=None, fail=False):
    ran, cmds = [], []

    def fake(cmd, cwd, container=None):
        ran.append(cmd[0])
        cmds.append(cmd)
        if cmd[0] == "ReconstructMesh":
            SCENE.export(cwd / "scene_dense_mesh.ply", encoding="binary")
        if cmd[0] == "InterfaceCOLMAP":
            (cwd / "scene.mvs").write_bytes(b"scene")
        if cmd[0] == "DensifyPointCloud":
            (cwd / "scene_dense.mvs").write_bytes(b"dense")
        if cmd[0] == "TextureMesh":
            mesh = trimesh.load(cwd / cmd[cmd.index("-m") + 1].rsplit("/", 1)[1], process=False)
            _textured(cwd / "scene_textured.glb", mesh)
        done = {"returncode": 0, "stdout": "", "stderr": "", "peak_bytes": 0}
        return type("Done", (), done)()

    monkeypatch.setattr(external, "run", fake)
    monkeypatch.setattr(mesh_openmvs, "_runner", lambda model: ([], str(model)))
    monkeypatch.setattr(mesh_openmvs, "_limit_bytes", lambda: 24e9)
    real = mesh_cut.cut

    def broken(*args):
        raise MemoryError

    monkeypatch.setattr(mesh_cut, "cut", broken if fail else real)
    work = tmp_path / name
    work.mkdir()
    if kept is not None:
        import shutil

        shutil.copytree(kept / STAGES["mesh/openmvs"].keeps, work / external.RESUME_DIR)
    tar = tmp_path / "sfm.tar"
    if not tar.is_file():
        _tar(tmp_path)
    made = error = None
    try:
        made = mesh_openmvs.run({"sfm_tar": tar}, params or {}, work)
    except Exception as exc:
        error = exc
    monkeypatch.setattr(mesh_cut, "cut", real)
    return made, work, ran, cmds, error


def test_the_stage_textures_the_cut_mesh_and_says_what_left(tmp_path, monkeypatch):
    made, _, _, cmds, error = _run(tmp_path, monkeypatch, "a")
    assert error is None, error
    textured = cmds[-1]
    assert textured[textured.index("-m") + 1].endswith("/scene_dense_mesh_cut.ply")
    stats = json.loads(made["mesh_dense_stats"].read_text())
    assert stats["cut"]["unseen"]["triangles"] >= len(HIDDEN.faces)
    assert "crop" not in stats["cut"] and "warning" not in stats
    assert [s["step"] for s in stats["steps"]] == [
        "InterfaceCOLMAP", "DensifyPointCloud", "ReconstructMesh", "CutMesh", "TextureMesh",
    ]  # fmt: skip
    assert stats["steps"][3]["ended"] == "ok" and stats["steps"][3]["peak_bytes"]
    (geometry,) = trimesh.load(made["mesh_dense_glb"], force="scene").geometry.values()
    assert geometry.visual.kind == "texture" and len(geometry.visual.uv) == len(geometry.vertices)
    assert geometry.visual.material.baseColorTexture.getpixel((3, 3))[:3] == (200, 40, 40)


def test_the_stage_crops_on_request(tmp_path, monkeypatch):
    made, *_, error = _run(tmp_path, monkeypatch, "a", {"crop_to_subject": "on"})
    assert error is None, error
    assert json.loads(made["mesh_dense_stats"].read_text())["cut"]["crop"]["area_share"] > 0.5


def test_a_retry_runs_the_cut_that_failed_and_what_follows(tmp_path, monkeypatch):
    _, first, _, _, error = _run(tmp_path, monkeypatch, "a", fail=True)
    assert isinstance(error, memory.StageMemoryError) and error.step == "CutMesh"
    assert external.read_steps(first)[-1]["ended"] == "oom"
    _, second, ran, _, error = _run(tmp_path, monkeypatch, "b", kept=first)
    assert error is None and ran == ["TextureMesh"]
    said = {s["step"]: s["reused"] for s in external.read_steps(second)}
    assert said["ReconstructMesh"] and not said["CutMesh"]

    # A finished cut is kept, with what it said; another rule cuts again.
    again, _, ran, _, _ = _run(tmp_path, monkeypatch, "c", kept=second)
    assert ran == [] and json.loads(again["mesh_dense_stats"].read_text())["cut"]["unseen"]
    _, third, ran, _, _ = _run(tmp_path, monkeypatch, "d", {"crop_to_subject": "on"}, second)
    assert ran == ["TextureMesh"]
    assert {s["step"]: s["reused"] for s in external.read_steps(third)}["CutMesh"] is False


# The workflow's setting.


def test_crop_to_the_subject_is_a_setting_that_ships_off(tmp_path):
    cat = {s["id"]: s for s in wf.catalogue()["steps"]}
    (setting,) = [x for x in cat["dense"]["settings"] if x["key"] == "crop_to_subject"]
    assert (setting["choices"], setting["default"]) == (["off", "on"], "off")
    for workflow in wf.SYSTEM_WORKFLOWS:
        assert workflow["version"] == 1
        assert wf.resolve(workflow)["dense"]["settings"]["crop_to_subject"] == "off"
    for value in ("yes", True, None):
        with pytest.raises(wf.WorkflowError, match=r"dense\.crop_to_subject"):
            wf.resolve({"steps": {"dense": {"settings": {"crop_to_subject": value}}}})


def test_only_on_reaches_the_stage(tmp_path):
    store = wf.WorkflowStore(tmp_path / "home")
    made = store.create("Object", {"id": "camera"})
    ref = {"id": made["id"], "version": made["version"]}
    assert "crop_to_subject" not in _from_workflow(store, ref)[1]
    steps = made["steps"]
    steps["dense"]["settings"] = {"crop_to_subject": "on"}
    ref["version"] = store.save(made["id"], steps)["version"]
    params = _from_workflow(store, ref)[1]
    assert params["crop_to_subject"] == "on"
    STAGES["mesh/openmvs"].check_params({"crop_to_subject": params["crop_to_subject"]})
