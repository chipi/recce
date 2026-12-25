"""The print is prepared in the frame the product was written in, and says what it achieved."""

import io
import zipfile

import numpy as np
import open3d as o3d
import pytest
import trimesh

from recon import export, surface


def _slab_and_box() -> trimesh.Trimesh:
    """Z-up: a 4 x 3 m floor slab with a 1 m box standing off centre on it."""
    slab = trimesh.creation.box(extents=(4, 3, 0.02))
    box = trimesh.creation.box(extents=(1, 1, 1))
    box.apply_translation((1.0, 0.5, 0.51))
    return trimesh.util.concatenate([slab, box])


def _product_glb(mesh: trimesh.Trimesh) -> bytes:
    """As mesh/tsdf writes it."""
    o = o3d.geometry.TriangleMesh(
        o3d.utility.Vector3dVector(mesh.vertices), o3d.utility.Vector3iVector(mesh.faces)
    )
    o.paint_uniform_color((0.5, 0.4, 0.3))
    return surface.to_glb(o)


def _node_glb(mesh: trimesh.Trimesh) -> bytes:
    """As mesh/textured writes it: z-up vertices under a node transform."""
    scene = trimesh.Scene(mesh.copy())
    scene.apply_transform(surface.ZUP_TO_YUP)
    return scene.export(file_type="glb")


def _files(data: bytes) -> zipfile.ZipFile:
    return zipfile.ZipFile(io.BytesIO(data))


def _stl(data: bytes, name: str = "print/m.stl") -> trimesh.Trimesh:
    return trimesh.load(io.BytesIO(_files(data).read(name)), file_type="stl")


@pytest.mark.parametrize("write", [_product_glb, _node_glb])
def test_a_served_glb_prints_standing_on_its_floor(write):
    spec = export.PrintSpec(size_mm=120, voxels=100, fill="down")
    data, report = export.export(write(_slab_and_box()), "m", ["stl"], spec)
    part = _stl(data)
    x, y, z = part.extents
    assert z < y < x, report["print"]["size_mm"]
    assert x / y == pytest.approx(4 / 3, rel=0.05)
    top = part.vertices[part.vertices[:, 2] > part.bounds[1][2] - 2]
    assert np.ptp(top[:, 0]) < 0.3 * x and np.ptp(top[:, 1]) < 0.4 * y  # only the box's top
    low = part.vertices[part.vertices[:, 2] < 1]
    assert np.ptp(low[:, 0]) > 0.95 * x and np.ptp(low[:, 1]) > 0.95 * y  # the floor under all


def test_y_up_and_z_up_files_of_one_scene_give_the_same_print():
    spec = export.PrintSpec(size_mm=120, voxels=100, fill="down")
    scene = _slab_and_box()
    a = export.export(_product_glb(scene), "m", ["stl"], spec)[1]["print"]
    z_up = scene.export(file_type="glb")
    b = export.export(z_up, "m", ["stl"], spec, up="z")[1]["print"]
    assert b["size_mm"] == pytest.approx(a["size_mm"], abs=1.3)
    assert b["volume_cm3"] == pytest.approx(a["volume_cm3"], rel=0.03)


@pytest.mark.parametrize("up", ["y", "z"])
def test_glb_obj_and_ply_leave_y_up(up):
    scene = _slab_and_box()
    data = _product_glb(scene) if up == "y" else scene.export(file_type="glb")
    out, _ = export.export(data, "m", ["glb", "obj", "ply"], up=up)
    for kind in ("glb", "obj", "ply"):
        raw = io.BytesIO(_files(out).read(f"m.{kind}"))
        back = trimesh.load(raw, file_type=kind, force="scene").to_geometry()
        assert back.extents == pytest.approx([4, 1.02, 3], abs=1e-3), kind


def _sheet() -> bytes:
    """An open flat sheet, so the print's height is the shell's thickness."""
    v = np.array([[0, 0, 0], [2, 0, 0], [2, 1, 0], [0, 1, 0]], float)
    return trimesh.Trimesh(v, [[0, 1, 2], [0, 2, 3]], process=False).export(file_type="glb")


@pytest.mark.parametrize("wall", [2.0, 0.8, 5.0])
def test_the_shell_wall_is_as_asked_and_reported_as_made(wall):
    spec = export.PrintSpec(size_mm=150, wall_mm=wall, base=False)
    data, report = export.export(_sheet(), "m", ["stl"], spec, up="z")
    made = _stl(data).extents[2]
    got = report["print"]
    assert made >= wall - 0.02 and made <= wall + 150 / spec.voxels, made
    assert got["wall_mm"] == wall and got["wall_mm_actual"] == pytest.approx(made, abs=0.1)
    assert got["thinner_than_wall"] is False and got["connected_parts"] == 1


def test_a_wall_finer_than_the_grid_can_hold_is_thicker_and_says_so():
    spec = export.PrintSpec(size_mm=150, wall_mm=0.4, base=False)
    data, report = export.export(_sheet(), "m", ["stl"], spec, up="z")
    made = _stl(data).extents[2]
    assert 0.4 <= made < 1.0
    assert report["print"]["wall_mm_actual"] == pytest.approx(made, abs=0.1)


def test_thin_features_and_loose_parts_are_reported():
    block = trimesh.creation.box(extents=(1, 1, 1))
    fin = trimesh.creation.box(extents=(0.02, 1, 1))
    fin.apply_translation((1.0, 0, 0))  # a second, separate part
    mesh = trimesh.util.concatenate([block, fin])
    spec = export.PrintSpec(size_mm=150, voxels=150, fill="enclosed", wall_mm=6)
    _, report = export.export(mesh.export(file_type="glb"), "m", ["stl"], spec, up="z")
    assert report["print"]["connected_parts"] == 2
    assert report["print"]["thinner_than_wall"] is True
    _, solid = export.export(block.export(file_type="glb"), "m", ["stl"], spec, up="z")
    assert solid["print"]["thinner_than_wall"] is False


def test_a_print_that_is_not_closed_is_an_error_not_a_file(monkeypatch):
    def open_piece(mesh, bed_mm):
        holed = mesh.copy()
        holed.update_faces(np.arange(len(holed.faces)) > 0)
        return [holed]

    monkeypatch.setattr(export, "pieces", open_piece)
    spec = export.PrintSpec(size_mm=60, voxels=60)
    data, report = export.export(_sheet(), "m", ["stl", "3mf", "obj"], spec, up="z")
    assert "not watertight" in report["print"]["error"]
    names = _files(data).namelist()
    assert "m.obj" in names and not any(n.startswith("print/") for n in names)


def test_an_object_scanned_all_round_prints_solid():
    box = trimesh.creation.box(extents=(1, 1, 1)).export(file_type="glb")
    spec = export.PrintSpec(size_mm=150, voxels=150, fill="enclosed")
    _, report = export.export(box, "m", ["stl"], spec)
    assert report["print"]["volume_cm3"] == pytest.approx(150**3 / 1000, rel=0.05)


def test_a_shell_on_its_base_has_no_part_thinner_than_the_wall():
    """A narrow spur of floor: the slab under it must be as wide as the wall above it."""
    floor = np.array([[0, 0, 0], [2, 0, 0], [2, 1, 0], [0, 1, 0]], float)
    spur = np.array([[2, 0.5, 0], [3, 0.5, 0], [3, 0.502, 0], [2, 0.502, 0]], float)
    quads = [[0, 1, 2], [0, 2, 3], [4, 5, 6], [4, 6, 7]]
    mesh = trimesh.Trimesh(np.vstack([floor, spur]), quads, process=False)
    spec = export.PrintSpec(size_mm=150, wall_mm=3)
    _, report = export.export(mesh.export(file_type="glb"), "m", ["stl"], spec, up="z")
    assert report["print"]["thinner_than_wall"] is False


def _closed_with_a_pair_the_file_merges() -> trimesh.Trimesh:
    """A closed box, 300 mm long, where one edge is split by two points 1e-7 apart: distinct in
    memory, one point in an STL's 32-bit coordinates. A cut leaves such pairs on its plane."""
    box = trimesh.creation.box(extents=(300, 60, 60))
    box.apply_translation(-box.bounds[0])
    a, b = box.faces[0][0], box.faces[0][1]
    pa, pb = box.vertices[a], box.vertices[b]
    m1 = pa + 0.5 * (pb - pa)
    m2 = m1 + 1e-7 * (pb - pa) / np.linalg.norm(pb - pa)
    verts = np.vstack([box.vertices, m1, m2])
    i1, i2 = len(box.vertices), len(box.vertices) + 1
    faces = []
    for f in box.faces:
        f = list(f)
        hit = [k for k in range(3) if {f[k], f[(k + 1) % 3]} == {a, b}]
        if not hit:
            faces.append(f)
            continue
        k = hit[0]
        p, q, r = f[k], f[(k + 1) % 3], f[(k + 2) % 3]
        near, far = (i1, i2) if p == a else (i2, i1)
        faces += [[p, near, r], [near, far, r], [far, q, r]]
    return trimesh.Trimesh(verts, faces, process=False)


def test_a_piece_is_closed_as_it_is_written_not_only_in_memory():
    """Seen in CI and reproduced under load (2026-12-24): a piece closed in memory came back from
    its STL with two triangles collapsed and two edges used four times."""
    piece = _closed_with_a_pair_the_file_merges()
    assert piece.is_watertight
    # The hazard itself: written as it is, the file is not a closed surface.
    back = trimesh.load(io.BytesIO(piece.export(file_type="stl")), file_type="stl")
    assert not back.is_watertight

    written = export.as_written(piece)
    assert written.is_watertight
    again = trimesh.load(io.BytesIO(written.export(file_type="stl")), file_type="stl")
    assert again.is_watertight and len(again.faces) == len(written.faces)
    assert np.allclose(again.extents, piece.extents)


def test_a_flap_left_by_points_a_file_merges_is_removed():
    """Captured under load (2026-12-24): after merging at the file's precision a piece kept two
    triangles on the same three points, facing opposite ways. Each of their edges is doubled,
    and the edge they share with the surface is used four times."""
    box = trimesh.creation.box(extents=(300, 60, 60))
    box.apply_translation(-box.bounds[0])
    a, b = box.faces[0][0], box.faces[0][1]
    pa, pb = box.vertices[a], box.vertices[b]
    # Copies of a and b that 32 bits merge with them, and a third point 0.01 mm off the edge.
    near_a, near_b = pa + 1e-7, pb + 1e-7
    third = pa + 0.5 * (pb - pa) + np.array([0.0, 0.0, 0.01])
    n = len(box.vertices)
    verts = np.vstack([box.vertices, near_a, near_b, third])
    flap = [[n, n + 1, n + 2], [n, n + 2, n + 1]]
    piece = trimesh.Trimesh(verts, np.vstack([box.faces, flap]), process=False)
    assert piece.is_watertight  # in memory the flap is its own closed scrap

    written = export.as_written(piece)
    assert written.is_watertight
    assert len(written.faces) == len(box.faces) and len(written.vertices) == len(box.vertices)
    again = trimesh.load(io.BytesIO(written.export(file_type="stl")), file_type="stl")
    assert again.is_watertight


def test_points_closer_than_a_printer_resolves_are_welded():
    box = trimesh.creation.box(extents=(100, 40, 40))
    doubled = np.vstack([box.vertices, box.vertices[:1] + 2e-5])
    faces = box.faces.copy()
    first = np.argwhere(faces == 0)[0]
    faces[first[0], first[1]] = len(box.vertices)
    piece = trimesh.Trimesh(doubled, faces, process=False)
    assert not piece.is_watertight  # the two points are one corner, 0.02 microns apart
    assert export.as_written(piece).is_watertight


def _box_glb(extents) -> bytes:
    return _node_glb(trimesh.creation.box(extents=extents))


def test_a_print_at_true_size_takes_the_models_own_size_times_the_scale():
    """A box 3 x 2 x 1 model units at 40 mm a unit is 120 x 80 x 40 mm, whatever `size_mm` says."""
    spec = export.PrintSpec(size_mm=999, mm_per_unit=40, voxels=120, fill="enclosed")
    data, report = export.export(_box_glb((3, 2, 1)), "m", ["stl"], spec)
    voxel_mm = 120 / 120
    assert _stl(data).extents == pytest.approx([120, 80, 40], abs=1.5 * voxel_mm)
    assert report["print"]["true_size_mm"] == pytest.approx([120, 80, 40], abs=0.1)
    assert report["print"]["size_mm"] == pytest.approx([120, 80, 40], abs=1.5 * voxel_mm)


def test_a_true_size_print_larger_than_the_bed_is_cut_into_pieces_that_fit():
    spec = export.PrintSpec(mm_per_unit=100, voxels=120, fill="enclosed", bed_mm=(160, 160, 160))
    data, report = export.export(_box_glb((3, 1, 1)), "m", ["stl"], spec)
    assert report["print"]["pieces"] == 2
    assert np.all(_stl(data, "print/m-1.stl").extents <= 160)


def test_a_bed_that_would_cut_a_print_into_hundreds_of_pieces_writes_none():
    spec = export.PrintSpec(mm_per_unit=1000, voxels=64, fill="enclosed", bed_mm=(100, 100, 100))
    data, report = export.export(_box_glb((3, 1, 1)), "m", ["stl"], spec)
    assert "pieces" in report["print"]["error"]
    assert not [n for n in _files(data).namelist() if n.endswith(".stl")]
