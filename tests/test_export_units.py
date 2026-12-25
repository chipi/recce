"""One export archive, one unit: the meshes and the cloud overlay, at true size or not."""

import io
import zipfile

import numpy as np
import pytest
import trimesh

from recon import export, pointcloud


@pytest.mark.parametrize("mm_per_unit", [None, 100.0], ids=["model units", "1:10"])
def test_the_meshes_and_the_cloud_of_one_archive_overlay(tmp_path, mm_per_unit):
    box = trimesh.creation.box((2.0, 1.0, 0.5))  # z-up, as the cloud is stored
    glb = trimesh.Scene(box.copy().apply_transform(_y_up())).export(file_type="glb")
    rows = np.zeros(len(box.vertices), pointcloud.layout(False, False))
    for i, axis in enumerate("xyz"):
        rows[axis] = box.vertices[:, i]
    cloud = tmp_path / "points.ply"
    cloud.write_bytes(pointcloud.header_bytes(len(rows), rows.dtype) + rows.tobytes())

    spec = export.PrintSpec(mm_per_unit=mm_per_unit, scale_ratio=mm_per_unit and 10)
    data, report = export.export(glb, "m", ["obj", "ply", "glb"], spec)
    archive = tmp_path / "out.zip"
    archive.write_bytes(data)
    export.add_cloud(archive, cloud, "m", mm_per_unit)

    with zipfile.ZipFile(archive) as z:
        read = {
            name: trimesh.load(io.BytesIO(z.read(name)), file_type=name.rsplit(".", 1)[1])
            for name in ("m.obj", "m.ply", "m.glb", "m-points.ply")
        }
    points = read.pop("m-points.ply").vertices
    factor = mm_per_unit or 1.0
    assert np.ptp(points[:, 0]) == pytest.approx(2.0 * factor, rel=1e-4)
    for name, mesh in read.items():
        if isinstance(mesh, trimesh.Scene):
            mesh = mesh.to_geometry()
        gaps = np.linalg.norm(mesh.vertices[:, None] - points[None], axis=2).min(axis=1)
        assert gaps.max() < 1e-3 * factor, name
    assert report["units"] == ("millimetres at 1:10" if mm_per_unit else "model units")


def _y_up() -> np.ndarray:
    turn = np.eye(4)
    turn[:3, :3] = [[1, 0, 0], [0, 0, 1], [0, -1, 0]]
    return turn
