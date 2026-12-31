"""mesh/openmvs fits its depth size to the node, says so, and its container's memory is measured (a
226-photograph set was killed three times at 22 GB, 2026-12-28). No Docker and no OpenMVS here."""

import json
import sys
import tarfile
import textwrap

import pytest
import trimesh
from PIL import Image

from recon.stages import STAGES, child, external, memory, mesh_openmvs


def _tar(tmp_path, photos, size=(2421, 1820)):
    und = tmp_path / "src" / "undistorted"
    (und / "images").mkdir(parents=True)
    (und / "sparse").mkdir()
    (und / "sparse_txt").mkdir()
    Image.new("RGB", size, (90, 120, 150)).save(und / "images" / "000000.jpg")
    data = (und / "images" / "000000.jpg").read_bytes()
    for i in range(1, photos):
        (und / "images" / f"{i:06d}.jpg").write_bytes(data)
    (und / "working.json").write_text(json.dumps({"mesh_dense": {"resolution_level": 1}}))
    tar = tmp_path / "sfm.tar"
    with tarfile.open(tar, "w") as t:
        t.add(und, arcname="undistorted")
    return tar


def _run(
    tmp_path, monkeypatch, allowed_gb, photos, points=0, killed=None, peaks=None, faces=0,
    params=None,
):  # fmt: skip
    """`points`: what densify writes in its cloud; `killed`: the step the system kills."""
    cmds: list = []

    def fake(cmd, cwd, container=None):
        cmds.append(cmd)
        if cmd[0] == killed:
            raise external.StageMemoryError("the system killed docker (exit 137)")
        if cmd[0] == "DensifyPointCloud" and points:
            (cwd / "scene_dense.ply").write_bytes(
                b"ply\nformat binary_little_endian 1.0\nelement vertex %d\nend_header\n" % points
            )
        if cmd[0] == "ReconstructMesh" and faces:
            (cwd / "scene_dense_mesh.ply").write_bytes(
                b"ply\nformat binary_little_endian 1.0\nelement vertex 3\nelement face %d\n" % faces
            )
        if cmd[0] == "TextureMesh":
            trimesh.creation.box().export(cwd / "scene_textured.glb")
        done = {"returncode": 0, "stdout": "", "stderr": ""}
        return type("Done", (), done | {"peak_bytes": (peaks or {}).get(cmd[0], 0)})()

    monkeypatch.setattr(external, "run", fake)
    monkeypatch.setattr(mesh_openmvs, "_runner", lambda model: ([], str(model)))
    monkeypatch.setattr(mesh_openmvs, "tool_path", lambda name: None)  # bare program names
    monkeypatch.setattr(mesh_openmvs, "_limit_bytes", lambda: allowed_gb * 1e9)
    work = tmp_path / "work"
    work.mkdir()
    made = mesh_openmvs.run({"sfm_tar": _tar(tmp_path, photos)}, params or {}, work)
    return made, cmds


def _flag(cmds, program, flag):
    found = [c[c.index(flag) + 1] if flag in c else None for c in cmds if c[0] == program]
    return found


def test_the_estimate_is_the_largest_of_the_steps():
    pixels = 226 * 1200 * 902
    points = 20_217_631
    # What was measured on that set.
    assert memory.densify_gb(pixels) == pytest.approx(10.9, abs=0.2)
    assert memory.reconstruct_gb(points, 2.5) == pytest.approx(8.43, abs=0.1)
    # At 1.5 px, the finest and what OpenMVS takes by itself: the share is another set's.
    assert memory.reconstruct_gb(points) == pytest.approx(memory.reconstruct_gb(points, 2.5) * 1.8)
    assert memory.reconstruct_gb(points, 4.0) == pytest.approx(5.02, abs=0.1)
    assert memory.reconstruct_gb(points, 6.0) == pytest.approx(4.03, abs=0.1)
    assert memory.openmvs_gb(pixels, distance=2.5) == pytest.approx(
        memory.densify_gb(pixels) / memory.USABLE
    )
    assert memory.openmvs_gb(pixels) == pytest.approx(
        memory.reconstruct_gb(0, 1.5, pixels) / memory.USABLE
    )
    pictures = 226 * 2421 * 1820
    assert memory.texture_gb(pictures, 7_768_394) == pytest.approx(21.77, abs=0.6)
    assert memory.texture_gb(pictures, 2_261_659) == pytest.approx(12.97, abs=0.6)
    # And the estimate takes it when it is the largest.
    assert memory.openmvs_gb(pixels, pictures) == pytest.approx(
        memory.texture_gb(pictures, pixels * 0.032) / memory.USABLE
    )


def test_the_lease_asks_for_the_least_the_stage_can_make_it_with():
    stage = STAGES["mesh/openmvs"]
    pictures = 226 * 2421 * 2421 * memory.ASPECT
    floor = 226 * 640 * 640 * memory.ASPECT
    assert stage.least_gb(226, 2421) == pytest.approx(
        memory.texture_gb(pictures, memory.TEXTURE_MIN_FACES) / memory.USABLE, abs=0.01
    )
    assert memory.densify_gb(floor) < stage.least_gb(226, 2421)
    # A 24 GB node can be given the set that was killed there, a roomier one is better.
    assert stage.least_gb(226, 2421) < 24 < stage.memory_gb(226, 2421)
    # A stage with one size asks for that.
    assert STAGES["splat/brush"].least_gb(226, 2421) == STAGES["splat/brush"].memory_gb(226, 2421)


def test_a_set_that_fits_is_made_as_asked(tmp_path, monkeypatch):
    made, cmds = _run(
        tmp_path, monkeypatch, 56, photos=226, points=20_217_631, faces=7_768_394
    )  # fmt: skip
    assert _flag(cmds, "DensifyPointCloud", "--max-resolution") == [None]
    assert _flag(cmds, "ReconstructMesh", "--min-point-distance") == ["1.5"]
    assert _flag(cmds, "TextureMesh", "--decimate") == [None]
    said = json.loads(made["mesh_dense_stats"].read_text())
    # Nothing given up, nothing to warn of; the stand-ins leave no cloud to check "up" by.
    assert set(said) == {"plan", "steps", "point_distance", "up_checked"}


def test_a_mesh_too_large_to_texture_is_reduced_and_says_so(tmp_path, monkeypatch):
    # The node that killed it three times: 24 GB allowed, 23.6 for the container.
    made, cmds = _run(
        tmp_path, monkeypatch, 23.6, photos=226, points=20_217_631, faces=7_768_394
    )  # fmt: skip
    factor = float(_flag(cmds, "TextureMesh", "--decimate")[0])
    assert 0 < factor < 1
    pictures = 226 * 2421 * 1820
    assert memory.texture_gb(pictures, 7_768_394 * factor) <= memory.USABLE * 23.6
    said = json.loads(made["mesh_dense_stats"].read_text())
    assert said["asked_faces"] == 7_768_394 and said["faces"] == int(7_768_394 * factor)
    assert said["warning"] == (
        "The dense mesh was reduced from 7.8 to 6.4 million triangles to fit this node's memory."
    )


def test_another_face_lever_can_be_plugged_in(tmp_path, monkeypatch):
    def again(step, mvs, faces, most):
        step("ReconstructMesh", f"{mvs}/scene_dense.mvs", "--min-point-distance", "4")
        return [], most

    monkeypatch.setattr(mesh_openmvs, "_FACE_LEVER", again)
    _, cmds = _run(tmp_path, monkeypatch, 23.6, photos=226, faces=7_768_394)
    assert _flag(cmds, "ReconstructMesh", "--min-point-distance") == ["1.5", "4"]
    assert _flag(cmds, "TextureMesh", "--decimate") == [None]


def test_pictures_too_large_to_texture_fail_before_openmvs_starts(tmp_path, monkeypatch):
    with pytest.raises(
        memory.StageMemoryError,
        match=r"OpenMVS TextureMesh: .* needs \d+\.\d GB .* may use 10\.0 GB",
    ):
        _run(tmp_path, monkeypatch, 10, photos=226)
    assert not (tmp_path / "work" / "undistorted" / "mvs" / "scene_textured.glb").exists()


def test_depth_maps_too_large_to_densify_are_made_smaller(tmp_path, monkeypatch):
    made, cmds = _run(
        tmp_path, monkeypatch, 22, photos=226, params={"resolution_level": 0}
    )  # fmt: skip
    side = int(_flag(cmds, "DensifyPointCloud", "--max-resolution")[0])
    assert 1210 < side < 2421
    assert memory.densify_gb(226 * side * side * 1820 / 2421) <= memory.USABLE * 22
    said = json.loads(made["mesh_dense_stats"].read_text())
    assert said["depth_side"] == side and said["asked_depth_side"] == 2421
    # Depth maps that only just fit leave no room for the mesh at 1.5 px: the first step down.
    assert said["min_point_distance"] == 2.5
    assert said["warning"] == (
        f"The dense mesh was made at a reduced size ({side:,} px in place of 2,421) and from fewer"
        " points to fit this node's memory."
    )


def test_a_cloud_too_large_is_meshed_from_points_further_apart(tmp_path, monkeypatch):
    made, cmds = _run(tmp_path, monkeypatch, 10, photos=20, points=30_000_000)
    assert _flag(cmds, "ReconstructMesh", "--min-point-distance") == ["4"]
    said = json.loads(made["mesh_dense_stats"].read_text())
    assert said["warning"] == "The dense mesh was made from fewer points to fit this node's memory."


def test_points_no_distance_holds_fail_before_the_mesh(tmp_path, monkeypatch):
    with pytest.raises(memory.StageMemoryError, match=r"OpenMVS ReconstructMesh: .* dense points"):
        _run(tmp_path, monkeypatch, 10, photos=20, points=90_000_000)


@pytest.mark.parametrize("step", ["DensifyPointCloud", "ReconstructMesh", "TextureMesh"])
def test_a_killed_step_is_named(tmp_path, monkeypatch, step):
    with pytest.raises(memory.StageMemoryError, match=f"OpenMVS {step}: the system killed"):
        _run(tmp_path, monkeypatch, 22, photos=3, killed=step)


def test_each_steps_peak_is_recorded(tmp_path, monkeypatch):
    made, _ = _run(tmp_path, monkeypatch, 22, photos=3, peaks={"TextureMesh": 21_800_000_000})
    said = json.loads(made["mesh_dense_stats"].read_text())
    assert said["step_peak_bytes"] == {"TextureMesh": 21_800_000_000}
    assert set(said) == {"plan", "steps", "step_peak_bytes", "point_distance", "up_checked"}


def test_a_killed_container_says_what_it_held(tmp_path, monkeypatch):
    monkeypatch.setattr(external, "_FIRST_SAMPLE_S", 0.01)
    monkeypatch.setattr(external, "_container_bytes", lambda name: 21_800_000_000)
    monkeypatch.setattr(external, "_docker", _docker({"inspect": "true 137\n"}))
    with pytest.raises(memory.StageMemoryError, match=r"seen holding 21\.8 GB"):
        external.run(
            [sys.executable, "-c", "import time, sys; time.sleep(0.3); sys.exit(137)"],
            tmp_path, "recce-openmvs-1",
        )  # fmt: skip


def test_the_datasheet_says_the_dense_mesh_was_reduced(tmp_path):
    trimesh.creation.box().export(tmp_path / "mesh_dense.glb")
    (tmp_path / "stats").write_text(json.dumps({"depth_side": 981, "asked_depth_side": 1210}))
    assert memory.dense_reduced(None, None, True).count("fewer points") == 1
    (tmp_path / "sfm").write_text(
        json.dumps({"dense": {"mesh_dense": {"resolution_level": 1}}, "images": 3})
    )
    (tmp_path / "preview").write_text(json.dumps({"working": {"long_side": 2421}}))
    made = STAGES["datasheet/full"].fn(
        {
            "mesh_dense_glb": tmp_path / "mesh_dense.glb",
            "mesh_dense_stats": tmp_path / "stats",
            "sfm_stats": tmp_path / "sfm",
            "preview": tmp_path / "preview",
        },
        {"job_id": "job-x"},
        tmp_path,
    )
    sheet = json.loads(made["datasheet"].read_text())
    assert (
        "The dense mesh was made at a reduced size (981 px in place of 1,210) to fit this"
        " node's memory." in sheet["limits"]
    )
    assert sheet["provenance"]["working"]["mesh_dense"]["max_resolution"] == 981


ID = "a" * 64


def _docker(answers):
    def run(args):
        return answers.get(args[0], "")

    return run


def test_the_containers_peak_is_read_from_its_cgroup(tmp_path, monkeypatch):
    peak = tmp_path / "system.slice" / f"docker-{ID}.scope" / "memory.peak"
    peak.parent.mkdir(parents=True)
    peak.write_text("21800000000\n")
    monkeypatch.setattr(external, "_CGROUPS", tmp_path)
    monkeypatch.setattr(external, "_docker", _docker({"inspect": ID + "\n"}))
    assert external._container_bytes("recce-openmvs-1") == 21_800_000_000


def test_without_a_cgroup_docker_stats_is_asked(tmp_path, monkeypatch):
    monkeypatch.setattr(external, "_CGROUPS", tmp_path)
    monkeypatch.setattr(external, "_docker", _docker({"stats": "1.5GiB / 22GiB\n"}))
    assert external._container_bytes("recce-openmvs-1") == int(1.5 * 1024**3)


def test_a_container_that_cannot_be_measured_is_not(tmp_path, monkeypatch):
    def broken(args):
        raise OSError("no docker")

    monkeypatch.setattr(external, "_CGROUPS", tmp_path)
    monkeypatch.setattr(external, "_docker", broken)
    monkeypatch.setenv(external.NOTED_PEAK, str(tmp_path / "peak"))
    monkeypatch.setattr(external, "_FIRST_SAMPLE_S", 0.01)
    done = external.run(
        [sys.executable, "-c", "import time; time.sleep(0.2)"], tmp_path, "recce-openmvs-1"
    )
    assert done.returncode == 0 and not (tmp_path / "peak").exists()


STAGE_MODULE = """
    import sys

    from recon.stages import external

    def stand_in(inputs, params, workdir):
        external._FIRST_SAMPLE_S = 0.01
        external._docker = lambda args: "3GiB / 22GiB" if args[0] == "stats" else ""
        external.run([sys.executable, "-c", "import time; time.sleep(1)"], workdir, "recce-x-1")
        raise external.StageMemoryError("killed")
"""


def test_the_containers_peak_is_in_what_the_task_reports(tmp_path, monkeypatch):
    (tmp_path / "fake_container.py").write_text(textwrap.dedent(STAGE_MODULE))
    monkeypatch.setenv("PYTHONPATH", str(tmp_path))
    seen: list[int] = []
    with pytest.raises(child.StageMemoryError):
        child.run(
            "mesh/openmvs", {}, {}, tmp_path,
            memory_gb=None, time_s=60, entry="fake_container:stand_in", measured=seen.append,
        )  # fmt: skip
    assert max(seen) > 3 * 1024**3
