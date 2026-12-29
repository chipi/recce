import io
import tarfile

import numpy as np
import open3d as o3d
import pytest
import trimesh

from recon import pointcloud, workflows
from recon.export import add_cloud
from recon.stages import STAGES, mesh_openmvs
from recon.surface import ZUP_TO_YUP

XYZ = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 2.0], [0.0, 3.0, 4.0]])


def cloud(path, xyz=XYZ, normals=True):
    pc = o3d.geometry.PointCloud(o3d.utility.Vector3dVector(xyz))
    pc.colors = o3d.utility.Vector3dVector(np.tile([1.0, 0.5, 0.0], (len(xyz), 1)))
    if normals:
        pc.normals = o3d.utility.Vector3dVector(np.tile([0.0, 0.0, 1.0], (len(xyz), 1)))
    o3d.io.write_point_cloud(str(path), pc)
    return path


def read(path):
    return np.concatenate(list(pointcloud.chunks(path)))


def positions(rows):
    return np.column_stack([rows[n] for n in "xyz"])


def test_canonical_keeps_positions_colours_and_normals(tmp_path):
    src = cloud(tmp_path / "in.ply")
    assert pointcloud.canonical(src, tmp_path / "out.ply") == 3
    said = pointcloud.describe(tmp_path / "out.ply")
    assert said["count"] == 3 and said["colours"] and said["normals"]
    rows = read(tmp_path / "out.ply")
    assert np.allclose(positions(rows), XYZ)
    assert rows["red"][0] == 255 and rows["blue"][0] == 0


def test_canonical_reads_a_cloud_with_a_list_per_vertex(tmp_path):
    (tmp_path / "in.ply").write_text(
        "ply\nformat ascii 1.0\nelement vertex 1\nproperty float x\nproperty float y\n"
        "property float z\nproperty list uchar uint view_indices\nend_header\n1 2 3 2 0 1\n"
    )
    assert pointcloud.canonical(tmp_path / "in.ply", tmp_path / "out.ply") == 1
    assert np.allclose(positions(read(tmp_path / "out.ply")), [[1, 2, 3]])


@pytest.mark.parametrize("data", [b"not a ply", b"ply\nformat binary_little_endian 1.0\n"])
def test_a_file_that_is_not_a_cloud_is_refused(tmp_path, data):
    (tmp_path / "in.ply").write_bytes(data)
    with pytest.raises(pointcloud.PointCloudError):
        pointcloud.canonical(tmp_path / "in.ply", tmp_path / "out.ply")


def test_the_view_copy_is_capped_and_evenly_taken(tmp_path, monkeypatch):
    monkeypatch.setattr(pointcloud, "_CHUNK", 7)
    xyz = np.column_stack([np.arange(100.0), np.zeros(100), np.zeros(100)])
    pointcloud.canonical(cloud(tmp_path / "in.ply", xyz), tmp_path / "full.ply")
    assert pointcloud.view_copy(tmp_path / "full.ply", tmp_path / "view.ply", 30)
    rows = read(tmp_path / "view.ply")
    assert len(rows) == 25 and list(rows["x"][:3]) == [0, 4, 8] and rows["x"][-1] == 96
    assert "nx" not in rows.dtype.names and rows["red"][0] == 255
    assert not pointcloud.view_copy(tmp_path / "full.ply", tmp_path / "no.ply", 100)
    assert not (tmp_path / "no.ply").exists()


def test_the_exported_cloud_is_y_up_and_sized_when_asked(tmp_path):
    pointcloud.canonical(cloud(tmp_path / "in.ply"), tmp_path / "points.ply")
    for factor in (None, 100.0):
        archive = tmp_path / "out.zip"
        archive.unlink(missing_ok=True)
        add_cloud(archive, tmp_path / "points.ply", "room", factor)
        import zipfile

        with zipfile.ZipFile(archive) as z:
            out = trimesh.load(io.BytesIO(z.read("room-points.ply")), file_type="ply")
        want = trimesh.transform_points(XYZ, ZUP_TO_YUP) * (factor or 1)
        assert np.allclose(out.vertices, want)


def test_openmvs_returns_its_dense_cloud_in_the_mesh_s_frame(tmp_path, monkeypatch):
    assert STAGES["mesh/openmvs"].version == "7"
    assert STAGES["mesh/openmvs"].output_problems({"mesh_dense_glb"}) is None
    assert STAGES["mesh/openmvs"].output_problems({"mesh_dense_glb", "points_ply"}) is None

    tar = tmp_path / "sfm.tar"
    with tarfile.open(tar, "w") as t:
        for name in ("sparse", "sparse_txt"):
            info = tarfile.TarInfo(f"undistorted/{name}/cameras.txt")
            t.addfile(info, io.BytesIO(b""))

    def openmvs(cmd, cwd, container):
        if "DensifyPointCloud" in cmd[0]:
            cloud(cwd / "scene_dense.ply")
        if "TextureMesh" in cmd[0]:
            # OpenMVS writes the GLB y up, from the z-up model it was given.
            mesh = trimesh.Trimesh(XYZ, [[0, 1, 2]], process=False)
            mesh.apply_transform(ZUP_TO_YUP)
            mesh.export(cwd / "scene_textured.glb")
        return type("Done", (), {"returncode": 0})()

    monkeypatch.setattr(mesh_openmvs.shutil, "which", lambda exe: exe)
    monkeypatch.setattr(mesh_openmvs.external, "run", openmvs)
    (tmp_path / "work").mkdir()
    made = mesh_openmvs.run({"sfm_tar": tar}, {}, tmp_path / "work")
    assert set(made) == {"mesh_dense_glb", "points_ply", "mesh_dense_stats"}
    mesh = trimesh.load(made["mesh_dense_glb"], force="mesh")
    turned = trimesh.transform_points(positions(read(made["points_ply"])), ZUP_TO_YUP)
    assert np.allclose(sorted(map(tuple, turned)), sorted(map(tuple, mesh.vertices)))


def test_the_dense_step_says_it_yields_a_point_cloud():
    steps = {s["id"]: s for s in workflows.catalogue()["steps"]}
    assert steps["dense"]["sub"].startswith("Mesh and point cloud")
