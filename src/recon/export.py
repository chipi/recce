"""A full pass's model as files for other tools and for a 3D printer (plan: cameras, scale, print,
section 5).

Plain exports are OBJ with its material and texture, PLY with vertex colours, and GLB.

Units, one rule for every plain file of an archive, so that they overlay: with a scale of 1:N asked,
millimetres at 1:N; without, the model's units. STL and 3MF are prints, in millimetres always.

The dense point cloud (`products/points.ply`, z-up) goes out as PLY beside them, y-up like the
other PLY.

A print is prepared first. The model becomes a solid on a voxel grid: filled down to a flat base
for scans open underneath (a reef, a wreck, a seabed), or filled where enclosed for an object
scanned all round. Marching cubes makes its surface, closed by construction, coloured from the
texture. It is sized so its longest side has the asked length in millimetres, and split, when
larger than the printer's bed, into pieces cut and capped to stay closed. Prints are written as
STL (shape) and 3MF with a colour per triangle (lib3mf, the 3MF Consortium's library).

Up axes. This is the one place they are written down.
- A product GLB (mesh, mesh_textured, mesh_dense) is y-up, as glTF asks, whether its vertices are
  turned or a node transform turns them.
- Recce's own working frame, and its `products/mesh.ply` and `splat.ply`, are z-up.
- `products/points.ply` is z-up too.
- Exports: GLB, OBJ and PLY are y-up (glTF's rule; OBJ's and PLY's usual reading in the Studio's
  viewer's family of tools and in Sketchfab). STL and 3MF are z-up, as slicers expect.
Loading turns a model z-up; the plain writers turn it back.

Poisson reconstruction was tried first and does not close an open scan: it extends the open sheet
to the edge of its working volume.
"""

from __future__ import annotations

import io
import json
import zipfile
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np
import trimesh
from scipy import ndimage
from scipy.spatial import cKDTree
from skimage import measure

from recon import pointcloud
from recon.capture_set import YUP_TO_ZUP

PLAIN = ("obj", "ply", "glb")
PRINT = ("stl", "3mf")
# The finest grid a shell wall may ask for: beyond it the voxels do not fit a small machine.
MAX_SHELL_VOXELS = 500
# The smallest longest side a print is made at, and how much of it a shell wall may take: beyond
# that the voxels of the wall alone outgrow a machine's memory.
MIN_PRINT_MM = 10.0
MAX_WALL_SHARE = 0.25
# More pieces than a person glues together, and each costs a cut.
MAX_PIECES = 200


@dataclass
class PrintSpec:
    size_mm: float = 150.0  # the longest side
    base: bool = True  # cut flat at the floor and capped
    bed_mm: tuple[float, float, float] | None = None  # split into pieces that fit
    voxels: int = 320  # across the longest side, at least; a shell wall may refine it
    # "shell": the surface thickened to wall_mm on a base slab (rooms, structures, wrecks);
    # "down": each column solid to the base (a reef, a seabed); "enclosed": scanned all round.
    fill: str = "shell"
    wall_mm: float = 2.0
    # Millimetres of print to one model unit: the print is then the model's own size times this
    # (scale 1:N) and `size_mm` is not read.
    mm_per_unit: float | None = None
    scale_ratio: int | None = None  # the N of 1:N, for the report


def _turned(meshes: list[trimesh.Trimesh], rotation: np.ndarray) -> list[trimesh.Trimesh]:
    transform = np.eye(4)
    transform[:3, :3] = rotation
    out = [m.copy() for m in meshes]
    for m in out:
        m.apply_transform(transform)
    return out


def load(glb: bytes | Path, up: str = "y") -> list[trimesh.Trimesh]:
    """The meshes of a GLB whose up axis is `up`, turned z-up, each with its own texture (a
    textured mesh is one mesh per texture page)."""
    if up not in ("y", "z"):
        raise ValueError(f"up is 'y' or 'z', not {up!r}")
    data = glb.read_bytes() if isinstance(glb, Path) else glb
    scene = trimesh.load(io.BytesIO(data), file_type="glb", force="scene")
    meshes = [g for g in scene.dump() if isinstance(g, trimesh.Trimesh) and len(g.faces)]
    if not meshes:
        raise ValueError("the model holds no mesh")
    return _turned(meshes, np.array(YUP_TO_ZUP)) if up == "y" else meshes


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
    """A closed, coloured solid from the z-up model on a voxel grid. `fill="down"` fills each
    column from the base up to the surface (a reef, a wreck, a seabed: scans open underneath;
    small holes are bridged from neighbouring columns); `fill="enclosed"` fills only what the
    surface encloses (an object scanned all round). Marching cubes makes the surface, closed by
    construction."""
    return _voxel_solid(meshes, spec)[0]


def _shell_grid(spec: PrintSpec) -> tuple[int, int]:
    """Voxels across the model and the dilation radius, chosen so the wall is a whole, odd number
    of voxels: the printed wall is then never thinner than asked, and as asked unless the grid
    would pass MAX_SHELL_VOXELS. Sizing counts the wall's own voxels, which widen the print."""
    size = spec.size_mm
    finest = max(spec.voxels, MAX_SHELL_VOXELS)
    wall = max(spec.wall_mm, size / finest)
    k = max(1, int(np.ceil((wall / (size / spec.voxels) - 1) / 2 - 1e-9)))
    across = int(size * (2 * k + 1) / wall) - (2 * k + 1)
    if across > finest:
        across = finest
        k = max(1, int(np.ceil((wall * across / max(size - wall, 1) - 1) / 2 - 1e-9)))
    return max(across, 16), k


def _voxel_solid(meshes: list[trimesh.Trimesh], spec: PrintSpec):
    """The solid's mesh, its voxels, their size in model units and the shell's radius."""
    mesh = _shape(meshes)
    across, k = _shell_grid(spec) if spec.fill == "shell" else (spec.voxels, 0)
    pitch = mesh.extents.max() / across
    count = int(min(3_000_000, max(100_000, 6 * mesh.area / pitch**2)))
    points, colours = _sample(meshes, count)
    pad = k + 3  # room for the wall and the closing on every side
    origin = mesh.bounds[0] - (pad + 0.5) * pitch  # a flat side lies mid-voxel, one layer thick
    idx = np.floor((points - origin) / pitch).astype(int)
    shape = idx.max(axis=0) + 1 + pad
    occ = np.zeros(shape, dtype=bool)
    occ[idx[:, 0], idx[:, 1], idx[:, 2]] = True
    if spec.fill == "enclosed":
        # A cube, not the default cross: a cross leaves a pinhole in a one-voxel surface open,
        # and one pinhole leaves the whole object hollow.
        closed = ndimage.binary_closing(occ, structure=np.ones((3, 3, 3), bool), iterations=2)
        solid = ndimage.binary_fill_holes(closed)
    elif spec.fill == "down":
        solid = _fill_down(occ, spec, mesh, origin, pitch)
    else:
        solid = _shell(occ, spec, mesh, origin, pitch, k)
    solid = _without_debris(solid)
    field = ndimage.gaussian_filter(np.pad(solid, 1).astype(np.float32), sigma=0.7)
    verts, tris, _, _ = measure.marching_cubes(field, level=0.5)
    # Padded index i is voxel i - 1, whose centre is half a voxel past its corner.
    verts = (verts - 0.5) * pitch + origin
    _, near = cKDTree(points).query(verts)
    out = trimesh.Trimesh(
        verts, tris[:, ::-1], vertex_colors=(colours[near] * 255).astype(np.uint8), process=True
    )
    if not out.is_winding_consistent or out.volume < 0:
        out.invert()
    return out, solid, pitch, k


def _ball(radius: int) -> np.ndarray:
    """A round neighbourhood reaching exactly `radius` voxels along each axis."""
    g = np.arange(-radius, radius + 1)
    x, y, z = np.meshgrid(g, g, g, indexing="ij")
    return x**2 + y**2 + z**2 <= radius * (radius + 1)


def _shell(occ, spec, mesh, origin, pitch, k):
    """The surface thickened to the wall, on a slab as thick under the footprint when there is a
    base."""
    solid = ndimage.binary_dilation(occ, structure=_ball(k))
    if spec.base:
        has = occ.any(axis=2)
        footprint = ndimage.binary_fill_holes(ndimage.binary_closing(has, iterations=3))
        floor = int((np.quantile(mesh.vertices[:, 2], 0.02) - origin[2]) / pitch)
        z = np.arange(occ.shape[2])[None, None, :]
        # As wide as the walls above it, or its ragged edge is thinner than they are.
        footprint = ndimage.binary_dilation(footprint, structure=_ball(k)[:, :, k])
        slab = footprint[:, :, None] & (z >= max(0, floor - 2 * k)) & (z <= floor)
        solid |= slab
    return solid


def _thinner_than(solid: np.ndarray, voxels: int) -> bool | None:
    """Whether a patch of the solid is thinner than `voxels`: what erosion removes and growing
    back does not restore. None where the grid is too coarse to tell (under 3 voxels)."""
    r = (voxels - 1) // 2
    if r < 1:
        return None
    ball = _ball(r)
    core = ndimage.binary_erosion(solid, structure=ball)
    reach = ndimage.binary_dilation(core, structure=ball)
    # One voxel more: erosion rounds off sharp edges, which are not thin parts.
    reach = ndimage.binary_dilation(reach, structure=np.ones((3, 3, 3), bool))
    return bool((solid & ~reach).sum() > voxels**2)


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


# Points of a print closer than this, in millimetres, are one point: a tenth of a micron, far
# under what a printer resolves and over what a file's 32-bit coordinates tell apart at 1 m.
WELD_MM = 1e-4


def as_written(mesh: trimesh.Trimesh) -> trimesh.Trimesh:
    """The mesh as a print file holds it: points that a file cannot tell apart made one, and what
    collapses with them removed.

    A cut leaves clusters of points on its plane closer than a file's 32-bit coordinates tell
    apart. Written as they are, triangles lose their area and their neighbours' edges are used
    four times: closed in memory, not closed for a slicer. Two forms were captured under load
    (2026-12-24): a triangle with two corners become one, and a flap, two triangles on the same
    three points facing opposite ways. Points are welded on a grid of `WELD_MM`, collapsed
    triangles go, and flaps cancel. A print is judged, and written, in this form."""
    if not len(mesh.faces):
        return mesh
    grid = np.round(np.asarray(mesh.vertices, dtype=np.float64) / WELD_MM).astype(np.int64)
    _, first, inverse = np.unique(grid, axis=0, return_index=True, return_inverse=True)
    faces = inverse.reshape(-1)[np.asarray(mesh.faces)]
    faces = faces[
        (faces[:, 0] != faces[:, 1]) & (faces[:, 1] != faces[:, 2]) & (faces[:, 0] != faces[:, 2])
    ]
    # Faces on the same three points: an even number is a flap and cancels; an odd one leaves one.
    _, where, count = np.unique(
        np.sort(faces, axis=1), axis=0, return_index=True, return_counts=True
    )
    faces = faces[np.sort(where[count % 2 == 1])]
    vertices = (grid[first] * WELD_MM).astype(np.float32).astype(np.float64)
    out = trimesh.Trimesh(vertices, faces, process=False)
    if mesh.visual.kind == "vertex":
        out.visual.vertex_colors = np.asarray(mesh.visual.vertex_colors)[first]
    out.remove_unreferenced_vertices()
    return out


def sized(mesh: trimesh.Trimesh, size_mm: float) -> trimesh.Trimesh:
    """In millimetres, its longest side `size_mm`, resting on z = 0 at the origin."""
    out = mesh.copy()
    out.apply_translation(-out.bounds[0])
    out.apply_scale(size_mm / out.extents.max())
    return out


def piece_counts(extents, bed_mm: tuple[float, float, float]) -> list[int]:
    """How many pieces a side of the print is cut into, for the bed (x, y, z)."""
    return [max(1, int(np.ceil(e / b))) for e, b in zip(extents, bed_mm, strict=True)]


def pieces(mesh: trimesh.Trimesh, bed_mm: tuple[float, float, float] | None):
    """The print split on a grid so each piece fits the bed (x, y, z in mm); each rests at 0."""
    if bed_mm is None or all(e <= b for e, b in zip(mesh.extents, bed_mm, strict=True)):
        return [mesh]
    counts = piece_counts(mesh.extents, bed_mm)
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


def _print(meshes: list[trimesh.Trimesh], spec: PrintSpec) -> tuple[dict, list]:
    """The print's account and its pieces; `error` in the account says why none may be written."""
    true_size = None
    if spec.mm_per_unit is not None:
        true_size = _shape(meshes).extents * spec.mm_per_unit
        spec = replace(spec, size_mm=float(true_size.max()))
    ratio = f"at 1:{spec.scale_ratio} " if spec.scale_ratio else ""
    if not spec.size_mm >= MIN_PRINT_MM:
        raise ValueError(
            f"{ratio}the print would be {spec.size_mm:.1f} mm long: at least {MIN_PRINT_MM:.0f} mm"
        )
    if spec.fill == "shell" and not spec.wall_mm <= spec.size_mm * MAX_WALL_SHARE:
        raise ValueError(
            f"a wall of {spec.wall_mm:g} mm is too thick for a print {spec.size_mm:.0f} mm long"
        )
    model, voxels, pitch, k = _voxel_solid(meshes, spec)
    if spec.mm_per_unit is None:
        solid = sized(model, spec.size_mm)
        scale = spec.size_mm / model.extents.max()
    else:
        solid = model.copy()
        solid.apply_translation(-solid.bounds[0])
        solid.apply_scale(spec.mm_per_unit)
        scale = spec.mm_per_unit
    voxel_mm = pitch * scale
    count = 1 if spec.bed_mm is None else int(np.prod(piece_counts(solid.extents, spec.bed_mm)))
    cut = count <= MAX_PIECES
    parts = [as_written(p) for p in pieces(solid, spec.bed_mm)] if cut else []
    leaky = sum(not p.is_watertight for p in parts)
    shell = spec.fill == "shell"
    account = {
        "size_mm": [round(float(e), 1) for e in solid.extents],
        "pieces": len(parts) if cut else count,
        "watertight": cut and leaky == 0,
        "volume_cm3": round(float(sum(p.volume for p in parts)) / 1000, 1),
        "base": spec.base,
        "fill": spec.fill,
        "wall_mm": spec.wall_mm if shell else None,
        "wall_mm_actual": round(float((2 * k + 1) * voxel_mm), 2) if shell else None,
        "connected_parts": int(ndimage.label(voxels)[1]),
        "thinner_than_wall": _thinner_than(voxels, int(np.ceil(spec.wall_mm / voxel_mm - 0.01))),
    }
    if true_size is not None:
        account["true_size_mm"] = [round(float(e), 1) for e in true_size]
    if spec.scale_ratio:
        account["scale_ratio"] = spec.scale_ratio
    if not cut:
        account["error"] = (
            f"this bed would cut the print into {count} pieces, more than {MAX_PIECES}, "
            "so no STL or 3MF was written"
        )
    elif leaky:
        account["error"] = (
            f"the print is not watertight ({leaky} of {len(parts)} pieces are open), "
            "so no STL or 3MF was written"
        )
    return account, parts


def _plain(meshes: list[trimesh.Trimesh], mm_per_unit: float | None) -> list[trimesh.Trimesh]:
    """The z-up meshes as the plain formats write them: y-up, and in millimetres at scale 1:N."""
    upright = _turned(meshes, np.array(YUP_TO_ZUP).T)
    for mesh in upright:
        mesh.apply_scale(mm_per_unit or 1.0)
    return upright


def export(
    glb: bytes | Path,
    name: str,
    formats: list[str],
    spec: PrintSpec | None = None,
    up: str = "y",
    also: dict | None = None,
    placement: dict | None = None,
    table: str | None = None,
) -> tuple[bytes, dict]:
    """A zip of the asked formats from a GLB whose up axis is `up`, and a report. A print that
    does not close is left out, with the reason in the report's `print.error`. `placement` goes
    in as `placement.json`: the way from the files' own frame to a survey's (ADR-0049); `table`
    as `measurements.csv`: what was measured on the model (ADR-0054)."""
    data = glb.read_bytes() if isinstance(glb, Path) else glb
    meshes = load(data, up)
    factor = spec.mm_per_unit if spec else None
    upright = _plain(meshes, factor)
    files: dict[str, bytes] = {}
    units = "model units" if factor is None else f"millimetres at 1:{spec.scale_ratio}"
    report: dict = {"formats": formats, "units": units} | (also or {})
    if "glb" in formats:
        as_made = up == "y" and factor is None
        files[f"{name}.glb"] = data if as_made else trimesh.Scene(upright).export(file_type="glb")
    if "obj" in formats:
        files.update(_obj(upright, name))
    if "ply" in formats:
        coloured = [trimesh.Trimesh(m.vertices, m.faces, process=False,
                                    vertex_colors=_vertex_colours(m))
                    for m in upright]  # fmt: skip
        files[f"{name}.ply"] = trimesh.util.concatenate(coloured).export(file_type="ply")
    if any(f in PRINT for f in formats):
        report["print"], parts = _print(meshes, spec or PrintSpec())
        if "error" not in report["print"]:
            if "stl" in formats:
                for n, p in enumerate(parts):
                    suffix = f"-{n + 1}" if len(parts) > 1 else ""
                    files[f"print/{name}{suffix}.stl"] = p.export(file_type="stl")
            if "3mf" in formats:
                files[f"print/{name}.3mf"] = write_3mf(parts, name)
    if table is not None:
        files["measurements.csv"] = table.encode()
    return _zipped(files, report, placement), report


def _zipped(files: dict[str, bytes], report: dict, placement: dict | None) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as z:
        for path, data in files.items():
            z.writestr(path, data)
        z.writestr("report.json", json.dumps(report, indent=1))
        if placement:
            z.writestr("placement.json", json.dumps(placement, indent=1))
    return buf.getvalue()


def add_cloud(archive: Path, src: Path, name: str, mm_per_unit: float | None = None) -> None:
    """The z-up point cloud `src` added to the zip `archive` as a y-up PLY, piece by piece."""
    turn = np.array(YUP_TO_ZUP).T
    head = pointcloud.header(src)
    dtype = pointcloud.layout(head.colours, head.normals)
    with (
        zipfile.ZipFile(archive, "a", compression=zipfile.ZIP_DEFLATED) as z,
        z.open(f"{name}-points.ply", "w", force_zip64=True) as out,
    ):
        out.write(pointcloud.header_bytes(head.count, dtype))
        for piece in pointcloud.chunks(src, head):
            turned = np.empty(len(piece), dtype)
            for names, factor in (("x y z", mm_per_unit or 1.0), ("nx ny nz", 1.0)):
                if names.split()[0] not in dtype.names:
                    continue
                xyz = np.column_stack([piece[n] for n in names.split()]) @ turn.T * factor
                for i, n in enumerate(names.split()):
                    turned[n] = xyz[:, i]
            for n in ("red", "green", "blue"):
                if n in dtype.names:
                    turned[n] = piece[n]
            out.write(turned.tobytes())


def _obj(meshes: list[trimesh.Trimesh], name: str) -> dict[str, bytes]:
    """OBJ with one material and texture per mesh, as trimesh writes a scene."""
    out = trimesh.exchange.obj.export_obj(
        trimesh.Scene(meshes), include_texture=True, return_texture=True, mtl_name=f"{name}.mtl"
    )
    text, textures = out if isinstance(out, tuple) else (out, {})
    files = {f"{name}.obj": text.encode() if isinstance(text, str) else text}
    files.update(textures)
    return files
