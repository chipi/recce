"""A full pass's model as files for other tools and for a 3D printer (plan: cameras, scale, print,
section 5).

Plain exports keep the model as made: OBJ with its material and texture, PLY with vertex
colours, GLB.

A print is prepared first. The model becomes a solid on a voxel grid: filled down to a flat base
for scans open underneath (a reef, a wreck, a seabed), or filled where enclosed for an object
scanned all round. Marching cubes makes its surface, closed by construction, coloured from the
texture. It is sized so its longest side has the asked length in millimetres, and split, when
larger than the printer's bed, into pieces cut and capped to stay closed. Prints are written as
STL (shape) and 3MF with a colour per triangle (lib3mf, the 3MF Consortium's library).

Poisson reconstruction was tried first and does not close an open scan: it extends the open sheet
to the edge of its working volume.
"""

from __future__ import annotations

import io
import json
import zipfile
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import trimesh
from scipy import ndimage
from scipy.spatial import cKDTree
from skimage import measure

PLAIN = ("obj", "ply", "glb")
PRINT = ("stl", "3mf")


@dataclass
class PrintSpec:
    size_mm: float = 150.0  # the longest side
    base: bool = True  # cut flat at the floor and capped
    bed_mm: tuple[float, float, float] | None = None  # split into pieces that fit
    voxels: int = 320  # across the longest side: 0.5 mm on a 150 mm print
    # "shell": the surface thickened to wall_mm on a base slab (rooms, structures, wrecks);
    # "down": each column solid to the base (a reef, a seabed); "enclosed": scanned all round.
    fill: str = "shell"
    wall_mm: float = 2.0


def load(glb: bytes | Path) -> list[trimesh.Trimesh]:
    """The meshes of a product GLB, each with its own texture (a textured mesh is one mesh per
    texture page)."""
    data = glb.read_bytes() if isinstance(glb, Path) else glb
    scene = trimesh.load(io.BytesIO(data), file_type="glb", force="scene")
    meshes = [g for g in scene.dump() if isinstance(g, trimesh.Trimesh) and len(g.faces)]
    if not meshes:
        raise ValueError("the model holds no mesh")
    return meshes


def _vertex_colours(mesh: trimesh.Trimesh) -> np.ndarray:
    visual = mesh.visual
    return (visual.to_color() if hasattr(visual, "to_color") else visual).vertex_colors


def _shape(meshes: list[trimesh.Trimesh]) -> trimesh.Trimesh:
    """All the meshes as one, geometry only: for bounds, area and the floor."""
    return trimesh.util.concatenate([trimesh.Trimesh(m.vertices, m.faces, process=False)
                                     for m in meshes])  # fmt: skip


def _sample(meshes: list[trimesh.Trimesh], count: int) -> tuple[np.ndarray, np.ndarray]:
    """Points on the surface, each mesh in proportion to its area, with their colours."""
    total = sum(m.area for m in meshes)
    points, colours = [], []
    for m in meshes:
        n = max(1, round(count * m.area / total))
        p, f = trimesh.sample.sample_surface(m, n)
        points.append(p)
        colours.append(_colours_at(m, p, f))
    return np.vstack(points), np.vstack(colours)


def _colours_at(mesh: trimesh.Trimesh, points: np.ndarray, faces: np.ndarray) -> np.ndarray:
    """RGB in 0..1 at points on the given faces: from the texture where there is one."""
    visual = mesh.visual
    if isinstance(visual, trimesh.visual.TextureVisuals) and visual.uv is not None:
        image = getattr(visual.material, "baseColorTexture", None) or getattr(
            visual.material, "image", None
        )
        if image is not None:
            bary = trimesh.triangles.points_to_barycentric(mesh.triangles[faces], points)
            uv = np.einsum("ij,ijk->ik", bary, visual.uv[mesh.faces[faces]])
            px = np.asarray(image.convert("RGB"))
            h, w = px.shape[:2]
            x = np.clip((uv[:, 0] % 1) * (w - 1), 0, w - 1).astype(int)
            y = np.clip((1 - uv[:, 1] % 1) * (h - 1), 0, h - 1).astype(int)
            return px[y, x] / 255.0
    return np.asarray(mesh.visual.face_colors)[faces][:, :3] / 255.0


def watertight(meshes: list[trimesh.Trimesh], spec: PrintSpec) -> trimesh.Trimesh:
    """A closed, coloured solid from the model on a voxel grid. `fill="down"` fills each column
    from the base up to the surface (a reef, a wreck, a seabed: scans open underneath; small holes
    are bridged from neighbouring columns); `fill="enclosed"` fills only what the surface encloses
    (an object scanned all round). Marching cubes makes the surface, closed by construction."""
    mesh = _shape(meshes)
    pitch = mesh.extents.max() / spec.voxels
    count = int(min(3_000_000, max(100_000, 6 * mesh.area / pitch**2)))
    points, colours = _sample(meshes, count)
    origin = mesh.bounds[0] - 2 * pitch
    idx = np.floor((points - origin) / pitch).astype(int)
    shape = idx.max(axis=0) + 3
    occ = np.zeros(shape, dtype=bool)
    occ[idx[:, 0], idx[:, 1], idx[:, 2]] = True
    if spec.fill == "enclosed":
        solid = ndimage.binary_fill_holes(ndimage.binary_closing(occ, iterations=2))
    elif spec.fill == "down":
        solid = _fill_down(occ, spec, mesh, origin, pitch)
    else:
        solid = _shell(occ, spec, mesh, origin, pitch)
    solid = _without_debris(solid)
    field = ndimage.gaussian_filter(np.pad(solid, 1).astype(np.float32), sigma=0.7)
    verts, tris, _, _ = measure.marching_cubes(field, level=0.5)
    verts = (verts - 1) * pitch + origin
    _, near = cKDTree(points).query(verts)
    out = trimesh.Trimesh(
        verts, tris[:, ::-1], vertex_colors=(colours[near] * 255).astype(np.uint8), process=True
    )
    if not out.is_winding_consistent or out.volume < 0:
        out.invert()
    return out


def _shell(occ, spec, mesh, origin, pitch):
    """The surface thickened to the wall (in the print's millimetres), on a slab as thick under
    the footprint when there is a base."""
    voxel_mm = spec.size_mm / spec.voxels
    k = max(1, int(np.ceil(spec.wall_mm / voxel_mm / 2)))
    ball = ndimage.generate_binary_structure(3, 1)
    solid = ndimage.binary_dilation(occ, structure=ball, iterations=k)
    if spec.base:
        has = occ.any(axis=2)
        footprint = ndimage.binary_fill_holes(ndimage.binary_closing(has, iterations=3))
        floor = int((np.quantile(mesh.vertices[:, 2], 0.02) - origin[2]) / pitch)
        z = np.arange(occ.shape[2])[None, None, :]
        slab = footprint[:, :, None] & (z >= max(0, floor - 2 * k)) & (z <= floor)
        solid |= slab
    return solid


def _without_debris(solid: np.ndarray, keep: float = 0.01) -> np.ndarray:
    """Floating pieces under `keep` of the volume would print as loose crumbs: dropped."""
    labels, n = ndimage.label(solid)
    if n <= 1:
        return solid
    sizes = np.bincount(labels.ravel())[1:]
    big = np.flatnonzero(sizes >= keep * sizes.max()) + 1
    return np.isin(labels, big)


def _fill_down(occ, spec, mesh, origin, pitch):
    """Each column solid from the base (the model's floor, or each column's own lowest voxel
    without a base) up to its highest surface voxel; empty columns inside the footprint take
    their nearest neighbour's height."""
    has = occ.any(axis=2)
    top = np.where(has, occ.shape[2] - 1 - np.argmax(occ[:, :, ::-1], axis=2), -1)
    low = np.where(has, np.argmax(occ, axis=2), occ.shape[2])
    footprint = ndimage.binary_fill_holes(ndimage.binary_closing(has, iterations=3))
    _, (ii, jj) = ndimage.distance_transform_edt(~has, return_indices=True)
    top = np.where(footprint & ~has, top[ii, jj], top)
    low = np.where(footprint & ~has, low[ii, jj], low)
    if spec.base:
        floor = np.quantile(mesh.vertices[:, 2], 0.02)
        low = np.full_like(low, max(0, int((floor - origin[2]) / pitch)))
    z = np.arange(occ.shape[2])[None, None, :]
    return footprint[:, :, None] & (z >= low[:, :, None]) & (z <= top[:, :, None])


def _cut(mesh: trimesh.Trimesh, origin: np.ndarray, normal: np.ndarray) -> trimesh.Trimesh:
    """Keep the side `normal` points to, capped so it stays closed; colours carried over."""
    cut = trimesh.intersections.slice_mesh_plane(mesh, normal, origin, cap=True)
    if len(cut.vertices) and mesh.visual.kind == "vertex":
        _, idx = mesh.kdtree.query(cut.vertices)
        cut.visual.vertex_colors = mesh.visual.vertex_colors[idx]
    return cut


def sized(mesh: trimesh.Trimesh, size_mm: float) -> trimesh.Trimesh:
    """In millimetres, its longest side `size_mm`, resting on z = 0 at the origin."""
    out = mesh.copy()
    out.apply_translation(-out.bounds[0])
    out.apply_scale(size_mm / out.extents.max())
    return out


def pieces(mesh: trimesh.Trimesh, bed_mm: tuple[float, float, float] | None):
    """The print split on a grid so each piece fits the bed (x, y, z in mm); each rests at 0."""
    if bed_mm is None or all(e <= b for e, b in zip(mesh.extents, bed_mm, strict=True)):
        return [mesh]
    counts = [max(1, int(np.ceil(e / b))) for e, b in zip(mesh.extents, bed_mm, strict=True)]
    lo, size = mesh.bounds[0], mesh.extents
    out = []
    for i in range(counts[0]):
        for j in range(counts[1]):
            for k in range(counts[2]):
                part = mesh
                for axis, n, idx in ((0, counts[0], i), (1, counts[1], j), (2, counts[2], k)):
                    a = lo[axis] + size[axis] * idx / n
                    b = lo[axis] + size[axis] * (idx + 1) / n
                    unit = np.eye(3)[axis]
                    if idx > 0:
                        part = _cut(part, a * unit, unit)
                    if idx < n - 1:
                        part = _cut(part, b * unit, -unit)
                if len(part.faces):
                    part = part.copy()
                    part.apply_translation(-part.bounds[0])
                    out.append(part)
    return out


def write_3mf(parts: list[trimesh.Trimesh], name: str) -> bytes:
    """A 3MF with one object per piece and a colour per triangle (the mean of its corners)."""
    import lib3mf  # the Studio's export only; no build for every node's platform

    wrapper = lib3mf.get_wrapper()
    model = wrapper.CreateModel()
    model.SetUnit(lib3mf.ModelUnit.MilliMeter)
    for n, part in enumerate(parts):
        obj = model.AddMeshObject()
        obj.SetName(f"{name} {n + 1}" if len(parts) > 1 else name)
        verts = [lib3mf.Position((float(x), float(y), float(z))) for x, y, z in part.vertices]
        tris = [lib3mf.Triangle((int(a), int(b), int(c))) for a, b, c in part.faces]
        obj.SetGeometry(verts, tris)
        if part.visual.kind == "vertex":
            group = model.AddColorGroup()
            rgb = part.visual.vertex_colors[part.faces][:, :, :3].mean(axis=1).astype(int)
            ids = [
                group.AddColor(wrapper.RGBAToColor(int(r), int(g), int(b), 255)) for r, g, b in rgb
            ]
            gid = group.GetResourceID()
            for t, cid in enumerate(ids):
                obj.SetTriangleProperties(t, lib3mf.TriangleProperties(gid, (cid, cid, cid)))
            obj.SetObjectLevelProperty(gid, ids[0])
        model.AddBuildItem(obj, wrapper.GetIdentityTransform())
    writer = model.QueryWriter("3mf")
    buf = writer.WriteToBuffer()
    return bytes(buf)


def export(
    glb: bytes | Path, name: str, formats: list[str], spec: PrintSpec | None = None
) -> tuple[bytes, dict]:
    """A zip of the asked formats, and a report: sizes, pieces, whether each print is closed."""
    data = glb.read_bytes() if isinstance(glb, Path) else glb
    meshes = load(data)
    files: dict[str, bytes] = {}
    report: dict = {"formats": formats}
    if "glb" in formats:
        files[f"{name}.glb"] = data
    if "obj" in formats:
        files.update(_obj(meshes, name))
    if "ply" in formats:
        coloured = [trimesh.Trimesh(m.vertices, m.faces, process=False,
                                    vertex_colors=_vertex_colours(m))
                    for m in meshes]  # fmt: skip
        files[f"{name}.ply"] = trimesh.util.concatenate(coloured).export(file_type="ply")
    if any(f in PRINT for f in formats):
        spec = spec or PrintSpec()
        solid = sized(watertight(meshes, spec), spec.size_mm)
        parts = pieces(solid, spec.bed_mm)
        report["print"] = {
            "size_mm": [round(float(e), 1) for e in solid.extents],
            "pieces": len(parts),
            "watertight": all(p.is_watertight for p in parts),
            "volume_cm3": round(float(sum(p.volume for p in parts)) / 1000, 1),
            "base": spec.base,
            "fill": spec.fill,
            "wall_mm": spec.wall_mm if spec.fill == "shell" else None,
        }
        if "stl" in formats:
            for n, p in enumerate(parts):
                suffix = f"-{n + 1}" if len(parts) > 1 else ""
                files[f"print/{name}{suffix}.stl"] = p.export(file_type="stl")
        if "3mf" in formats:
            files[f"print/{name}.3mf"] = write_3mf(parts, name)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as z:
        for path, data in files.items():
            z.writestr(path, data)
        z.writestr("report.json", json.dumps(report, indent=1))
    return buf.getvalue(), report


def _obj(meshes: list[trimesh.Trimesh], name: str) -> dict[str, bytes]:
    """OBJ with one material and texture per mesh, as trimesh writes a scene."""
    out = trimesh.exchange.obj.export_obj(
        trimesh.Scene(meshes), include_texture=True, return_texture=True, mtl_name=f"{name}.mtl"
    )
    text, textures = out if isinstance(out, tuple) else (out, {})
    files = {f"{name}.obj": text.encode() if isinstance(text, str) else text}
    files.update(textures)
    return files
