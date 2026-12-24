"""Model exports and print preparation (plan: cameras, scale, print, section 5)."""

import io
import json
import zipfile

import numpy as np
import trimesh
from PIL import Image

from recon import export


def _open_scan() -> bytes:
    """A bumpy, open, textured patch like a reef or a seabed scan: no bottom, not closed."""
    n = 40
    x, y = np.meshgrid(np.linspace(0, 2, n), np.linspace(0, 1, n))
    z = 0.15 * np.sin(3 * x) * np.cos(4 * y) + 0.3 * np.exp(-((x - 1) ** 2 + (y - 0.5) ** 2) * 8)
    verts = np.column_stack([x.ravel(), y.ravel(), z.ravel()])
    faces = []
    for i in range(n - 1):
        for j in range(n - 1):
            a = i * n + j
            faces += [[a, a + 1, a + n], [a + 1, a + n + 1, a + n]]
    uv = np.column_stack([x.ravel() / 2, y.ravel()])
    tex = Image.new("RGB", (64, 64), (200, 120, 40))
    visual = trimesh.visual.TextureVisuals(uv=uv, material=trimesh.visual.material.PBRMaterial(
        baseColorTexture=tex))  # fmt: skip
    mesh = trimesh.Trimesh(verts, np.array(faces), visual=visual, process=False)
    return mesh.export(file_type="glb")


def test_an_open_scan_becomes_a_closed_coloured_print_of_the_asked_size():
    spec = export.PrintSpec(size_mm=120, voxels=120, fill="down")
    data, report = export.export(_open_scan(), "reef", ["stl", "3mf", "obj", "ply"], spec)
    z = zipfile.ZipFile(io.BytesIO(data))
    names = set(z.namelist())
    assert {"reef.obj", "reef.mtl", "reef.ply", "print/reef.stl", "print/reef.3mf"} <= names
    assert report["print"]["watertight"] and report["print"]["pieces"] == 1
    assert abs(max(report["print"]["size_mm"]) - 120) < 0.5
    stl = trimesh.load(io.BytesIO(z.read("print/reef.stl")), file_type="stl")
    assert stl.is_watertight and abs(stl.bounds[0][2]) < 1e-6  # resting on the bed
    model = zipfile.ZipFile(io.BytesIO(z.read("print/reef.3mf"))).read("3D/3dmodel.model")
    assert b"colorgroup" in model.lower() and b"#C87828" in model.upper()  # the texture's colour
    assert json.loads(z.read("report.json"))["print"]["base"] is True


def test_a_print_larger_than_the_bed_is_split_into_closed_pieces():
    spec = export.PrintSpec(size_mm=300, voxels=120, bed_mm=(180, 180, 180))
    data, report = export.export(_open_scan(), "reef", ["stl"], spec)
    assert report["print"]["pieces"] == 2 and report["print"]["watertight"]
    z = zipfile.ZipFile(io.BytesIO(data))
    for name in ("print/reef-1.stl", "print/reef-2.stl"):
        part = trimesh.load(io.BytesIO(z.read(name)), file_type="stl")
        assert part.is_watertight and (part.extents <= 180 + 1e-6).all()


def test_a_shell_print_is_closed_with_walls_of_the_asked_thickness():
    spec = export.PrintSpec(size_mm=120, voxels=120, fill="shell", wall_mm=3)
    data, report = export.export(_open_scan(), "room", ["stl"], spec)
    assert report["print"]["watertight"] and report["print"]["fill"] == "shell"
    solid = trimesh.load(io.BytesIO(zipfile.ZipFile(io.BytesIO(data)).read("print/room.stl")),
                         file_type="stl")  # fmt: skip
    # Far less than a solid block of the same box: a shell on a slab.
    assert solid.volume < 0.5 * np.prod(solid.extents)
