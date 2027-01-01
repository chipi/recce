import json
import struct

import numpy as np
import open3d as o3d
import pytest
import trimesh

from recon import surface
from recon.shapes import RefusedError
from recon.shapes.mesh import load_mesh, mesh_of
from test_shapes_bodies import cube, grid

# One triangle in the model's z-up frame that tells every turn apart.
CORNERS = np.array([[1.0, 2.0, 3.0], [4.0, 2.0, 3.0], [1.0, 7.0, 5.0]])


def _sorted(v):
    return v[np.lexsort(v.T)]


def test_the_fused_ply_is_in_the_models_frame(tmp_path):
    made = o3d.geometry.TriangleMesh(
        o3d.utility.Vector3dVector(CORNERS), o3d.utility.Vector3iVector([[0, 1, 2]])
    )
    o3d.io.write_triangle_mesh(str(tmp_path / "mesh.ply"), made)
    got = load_mesh(tmp_path / "mesh.ply")
    assert _sorted(got.vertices) == pytest.approx(_sorted(CORNERS))
    assert len(got.triangles) == 1


def test_mesh_textured_is_turned_back_from_y_up(tmp_path):
    # As recon.stages.mesh_textured writes it: the vertices turned by surface.ZUP_TO_YUP.
    scene = trimesh.Scene(trimesh.Trimesh(CORNERS, [[0, 1, 2]], process=False))
    scene.apply_transform(surface.ZUP_TO_YUP)
    scene.export(tmp_path / "mesh_textured.glb")
    got = load_mesh(tmp_path / "mesh_textured.glb")
    assert _sorted(got.vertices) == pytest.approx(_sorted(CORNERS))


def test_mesh_dense_with_a_turn_on_its_node_is_the_same(tmp_path):
    # OpenMVS's GLB may be turned by a matrix on its node, with the vertices left as they are.
    scene = trimesh.Scene()
    scene.add_geometry(
        trimesh.Trimesh(CORNERS, [[0, 1, 2]], process=False), transform=surface.ZUP_TO_YUP
    )
    scene.export(tmp_path / "mesh_dense.glb")
    got = load_mesh(tmp_path / "mesh_dense.glb")
    assert _sorted(got.vertices) == pytest.approx(_sorted(CORNERS))


def test_the_turn_is_the_one_the_export_reads_with(tmp_path):
    from recon import export

    (tmp_path / "mesh_dense.glb").write_bytes(
        trimesh.Scene(trimesh.Trimesh(CORNERS, [[0, 1, 2]], process=False)).export(file_type="glb")
    )
    theirs = export.load(tmp_path / "mesh_dense.glb")[0].vertices
    got = load_mesh(tmp_path / "mesh_dense.glb")
    assert _sorted(got.vertices) == pytest.approx(_sorted(np.asarray(theirs)))


def test_vertices_split_at_seams_are_welded_and_textures_left_out(tmp_path):
    box = cube()
    split = box.vertices[box.triangles].reshape(-1, 3)
    uv = np.random.default_rng(0).random((len(split), 2))
    from PIL import Image

    textured = trimesh.Trimesh(split, np.arange(len(split)).reshape(-1, 3), process=False)
    textured.visual = trimesh.visual.TextureVisuals(uv=uv, image=Image.new("RGB", (8, 8)))
    trimesh.Scene(textured).export(tmp_path / "mesh_textured.glb")
    got = load_mesh(tmp_path / "mesh_textured.glb")
    assert (len(got.vertices), len(got.triangles)) == (8, 12)


def test_bad_triangles_and_points_are_dropped():
    v = [[0, 0, 0], [1, 0, 0], [0, 1, 0], [np.nan, 0, 0], [1, 0, 0]]
    got = mesh_of(v, [[0, 1, 2], [0, 1, 3], [0, 1, 4], [2, 2, 0]])
    assert len(got.triangles) == 1  # the NaN one, and the two that weld to a line, are gone
    assert np.isfinite(got.vertices).all()


@pytest.mark.parametrize(
    ("vertices", "faces", "code"),
    [
        ([], [], "empty_mesh"),
        ([[0, 0, 0]], [], "empty_mesh"),
        ([[np.inf, 0, 0]] * 3, [[0, 1, 2]], "empty_mesh"),
        ([[0, 0, 0], [1, 0, 0]], [[0, 1, 2]], "bad_mesh"),
        ([[0, 0, 0], [1, 0, 0]], [[0, 1, -1]], "bad_mesh"),
    ],
)
def test_hostile_meshes_are_refused(vertices, faces, code):
    with pytest.raises(RefusedError) as refused:
        mesh_of(vertices, faces)
    assert refused.value.code == code


def test_broken_files_are_refused(tmp_path):
    for name, data in (
        ("mesh_dense.glb", b"not a mesh at all, and longer than a header"),
        ("mesh_textured.glb", struct.pack("<4sIIII", b"glTF", 2, 20, 2, 0x4E4F534A) + b"{}"),
        ("mesh.ply", b"ply\nformat ascii 1.0\nelement vertex 3\n"),
        ("mesh.xyz", b""),
    ):
        (tmp_path / name).write_bytes(data)
        with pytest.raises(RefusedError):
            load_mesh(tmp_path / name)
    doc = json.dumps({"scenes": [{"nodes": [9]}], "nodes": []}).encode()
    (tmp_path / "bad.glb").write_bytes(
        struct.pack("<4sIIII", b"glTF", 2, 20 + len(doc), len(doc), 0x4E4F534A) + doc
    )
    with pytest.raises(RefusedError):
        load_mesh(tmp_path / "bad.glb")


def test_an_ascii_ply_and_a_big_grid_load(tmp_path):
    sheet = grid(0, 1, 0, 1, 300)
    made = o3d.geometry.TriangleMesh(
        o3d.utility.Vector3dVector(sheet.vertices), o3d.utility.Vector3iVector(sheet.triangles)
    )
    for ascii_, name in ((True, "a.ply"), (False, "b.ply")):
        o3d.io.write_triangle_mesh(str(tmp_path / name), made, write_ascii=ascii_)
        got = load_mesh(tmp_path / name)
        assert (len(got.vertices), len(got.triangles)) == (301 * 301, 180000)
