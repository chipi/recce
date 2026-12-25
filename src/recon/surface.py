"""A TSDF surface grown one depth map at a time, and what each part of it was seen from.

The full pass (`mesh/tsdf`) fuses every depth map at once; the preview fuses each photograph's as
it lands (ADR-0001). Both go through `Surface`, so the preview's surface is the full pass's made
earlier. Open3D's tensor VoxelBlockGrid does the fusion: in Open3D 0.20 the legacy
ScalableTSDFVolume returned an empty mesh for every synthetic scene tried (RC-P10).

`coverage` says, per surface sample, how many depth maps saw it, from how far and how obliquely:
a sample counts as seen by a view when it projects inside the view's depth map and the depth there
is within `SEEN_TOLERANCE_M` of the sample's own depth.

`classify_edges` says why the surface stops at each boundary edge, from a probe `EDGE_PROBE_M`
past it: no view looked there, or looked only from farther than `NO_DEPTH_NEAR_M` and got nothing
back (`FRONTIER`: go there, or closer); views looked from nearer and the sensor returned nothing
(`NO_DEPTH`: glass, mirrors, dark or glossy surfaces); or views saw through to something farther
(`OPEN`: the object's own edge); or saw surface there, which fusion did not keep because too few
views saw it (`SURFACE`).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import open3d as o3d
import open3d.core as o3c

from recon.stages import TRUNC_M, VOXEL_M

DEPTH_MAX_M = 5.0  # LiDAR depth is unreliable beyond a few metres
MIN_CONFIDENCE = 2  # RC-P10 kept ARKit's confidence 2 only
# Open3D keeps a voxel only when its weight exceeds this; 1 drops what a single view saw, and its
# own default of 3 drops most of a sparse photo set.
MIN_WEIGHT = 1.0
BLOCK_RESOLUTION = 16
INITIAL_BLOCKS = 10000  # the grid grows past this on its own
SEEN_TOLERANCE_M = 0.05
EDGE_PROBE_M = 0.10
OPEN_MARGIN_M = 0.10
# Proposed: ARKit's confidence falls with range, so nothing back from far is distance, not material.
NO_DEPTH_NEAR_M = 2.0
FRONTIER, NO_DEPTH, OPEN, SURFACE = 0, 1, 2, 3


def k_matrix(intr: dict, w: int, h: int) -> np.ndarray:
    """The 3x3 intrinsics for a depth map of `w` x `h`; ARKit depth is smaller than the image."""
    sx, sy = w / intr["width"], h / intr["height"]
    return np.array(
        [[intr["fx"] * sx, 0, intr["cx"] * sx], [0, intr["fy"] * sy, intr["cy"] * sy], [0, 0, 1]]
    )


# ARKit's depth is interpolated from a sparse LiDAR: at a silhouette it spans the gap between the
# near and the far surface ("flying pixels"), which the fusion turns into webbing. A pixel whose
# 4-neighbours differ from it by more than this is dropped, at every confidence.
FLYING_PIXEL_MM = 50
# Medium-confidence depth (1) is kept only this near: its error grows with range.
MEDIUM_CONFIDENCE_MAX_MM = 3000


def drop_flying_pixels(depth_mm: np.ndarray, step_mm: int = FLYING_PIXEL_MM) -> np.ndarray:
    """Zero the pixels on a depth edge: a 4-neighbour more than `step_mm` nearer or farther. A
    neighbour with no depth is no edge."""
    d = depth_mm.astype(np.int32)
    edge = np.zeros(d.shape, bool)
    down = (np.abs(d[1:, :] - d[:-1, :]) > step_mm) & (d[1:, :] > 0) & (d[:-1, :] > 0)
    right = (np.abs(d[:, 1:] - d[:, :-1]) > step_mm) & (d[:, 1:] > 0) & (d[:, :-1] > 0)
    edge[1:, :] |= down
    edge[:-1, :] |= down
    edge[:, 1:] |= right
    edge[:, :-1] |= right
    return np.where(edge, 0, depth_mm).astype(np.uint16)


def masked_depth(depth_mm: np.ndarray, confidence: np.ndarray | None, min_conf: int) -> np.ndarray:
    """Depth in millimetres without flying pixels (`drop_flying_pixels`, at every confidence) and
    with low-confidence pixels zeroed; confidence is resized to fit.

    With `min_conf` 1, medium-confidence pixels count only within `MEDIUM_CONFIDENCE_MAX_MM`."""
    if depth_mm.dtype != np.uint16:
        raise ValueError("depth must be 16-bit, in millimetres")
    # Edges are found before the confidence mask, whose holes would hide them.
    depth_mm = drop_flying_pixels(depth_mm)
    if confidence is None or min_conf <= 0:
        return depth_mm
    if confidence.shape != depth_mm.shape:
        rows = np.linspace(0, confidence.shape[0] - 1, depth_mm.shape[0]).round().astype(int)
        cols = np.linspace(0, confidence.shape[1] - 1, depth_mm.shape[1]).round().astype(int)
        confidence = confidence[np.ix_(rows, cols)]
    keep = confidence >= min_conf
    if min_conf <= 1:
        keep &= (confidence >= 2) | (depth_mm <= MEDIUM_CONFIDENCE_MAX_MM)
    return np.where(keep, depth_mm, 0).astype(np.uint16)


@dataclass
class View:
    """One fused depth map: world-to-camera, intrinsics at depth size, depth in metres."""

    key: str
    world_to_cam: np.ndarray
    k: np.ndarray
    depth_m: np.ndarray


class Surface:
    def __init__(
        self,
        voxel: float = VOXEL_M,
        trunc: float = TRUNC_M,
        depth_max: float = DEPTH_MAX_M,
        coloured: bool = True,
    ) -> None:
        self.voxel, self.trunc, self.depth_max, self.coloured = voxel, trunc, depth_max, coloured
        self.grid = o3d.t.geometry.VoxelBlockGrid(
            attr_names=("tsdf", "weight", "color") if coloured else ("tsdf", "weight"),
            attr_dtypes=(o3c.float32,) * (3 if coloured else 2),
            attr_channels=(1, 1, 3) if coloured else (1, 1),
            voxel_size=voxel,
            block_resolution=BLOCK_RESOLUTION,
            block_count=INITIAL_BLOCKS,
            device=o3c.Device("CPU:0"),
        )
        self.views: list[View] = []

    def integrate(
        self,
        key: str,
        depth_mm: np.ndarray,
        intr: dict,
        world_to_cam: np.ndarray,
        rgb: np.ndarray | None = None,
    ) -> bool:
        """Fuse one depth map; False when it has no usable depth. `rgb` is resized to fit."""
        if not np.any((depth_mm > 0) & (depth_mm < self.depth_max * 1000)):
            return False
        h, w = depth_mm.shape
        k_np = k_matrix(intr, w, h)
        k = o3c.Tensor(k_np, o3c.float64)
        ext = o3c.Tensor(world_to_cam, o3c.float64)
        d_img = o3d.t.geometry.Image(o3c.Tensor(np.ascontiguousarray(depth_mm)))
        mult = self.trunc / self.voxel
        blocks = self.grid.compute_unique_block_coordinates(
            d_img, k, ext, 1000.0, self.depth_max, mult
        )
        if self.coloured:
            if rgb is None:
                colour = np.full((h, w, 3), 128, np.uint8)  # a view without an image still fuses
            else:
                colour = _resize_rgb(rgb, w, h)
            c_img = o3d.t.geometry.Image(o3c.Tensor(np.ascontiguousarray(colour)))
            self.grid.integrate(blocks, d_img, c_img, k, k, ext, 1000.0, self.depth_max, mult)
        else:
            self.grid.integrate(blocks, d_img, k, ext, 1000.0, self.depth_max, mult)
        self.views.append(View(key, world_to_cam, k_np, depth_mm.astype(np.float32) / 1000.0))
        return True

    def extract(self, min_weight: float = MIN_WEIGHT) -> o3d.geometry.TriangleMesh:
        """The surface now, with vertex normals and, when coloured, colours in 0..1."""
        if not self.views:
            return o3d.geometry.TriangleMesh()
        mesh = self.grid.extract_triangle_mesh(weight_threshold=min_weight).to_legacy()
        if len(mesh.triangles) == 0:
            return mesh
        mesh.compute_vertex_normals()
        if self.coloured and mesh.has_vertex_colors():
            # Open3D averages uint8 colours into 0..1 with rounding (white reads 1.0000001); a
            # test of "max above 1 means 0..255" turned the ARKitScenes surface black.
            colours = np.clip(np.asarray(mesh.vertex_colors), 0.0, 1.0)
            mesh.vertex_colors = o3d.utility.Vector3dVector(colours)
        return mesh


def _resize_rgb(rgb: np.ndarray, w: int, h: int) -> np.ndarray:
    if rgb.shape[:2] == (h, w):
        return rgb
    rows = np.linspace(0, rgb.shape[0] - 1, h).round().astype(int)
    cols = np.linspace(0, rgb.shape[1] - 1, w).round().astype(int)
    return rgb[np.ix_(rows, cols)]


@dataclass
class Coverage:
    """Per sample: position, normal, views that saw it, nearest range, most head-on angle."""

    xyz: np.ndarray
    normal: np.ndarray
    n_views: np.ndarray
    min_range_m: np.ndarray
    best_angle_deg: np.ndarray
    seen: np.ndarray  # (samples, views) bool
    keys: list[str]

    def seen_by(self, mask: np.ndarray) -> list[str]:
        """Keys of the views that saw any of the masked samples."""
        hit = self.seen[mask].any(axis=0) if mask.any() else np.zeros(len(self.keys), bool)
        return [k for k, h in zip(self.keys, hit, strict=True) if h]


def _check(xyz: np.ndarray, nrm: np.ndarray, view: View):
    """Which samples `view` saw, and from how far and how obliquely (for those it saw)."""
    n = len(xyz)
    cam = xyz @ view.world_to_cam[:3, :3].T + view.world_to_cam[:3, 3]
    z = cam[:, 2]
    front = z > 1e-3
    u = np.full(n, -1)
    v = np.full(n, -1)
    u[front] = np.round(view.k[0, 0] * cam[front, 0] / z[front] + view.k[0, 2]).astype(int)
    v[front] = np.round(view.k[1, 1] * cam[front, 1] / z[front] + view.k[1, 2]).astype(int)
    h, w = view.depth_m.shape
    inside = front & (u >= 0) & (u < w) & (v >= 0) & (v < h)
    d = np.zeros(n)
    d[inside] = view.depth_m[v[inside], u[inside]]
    seen = inside & (d > 0) & (np.abs(d - z) < SEEN_TOLERANCE_M)
    if not seen.any():
        return seen, None, None
    centre = -view.world_to_cam[:3, :3].T @ view.world_to_cam[:3, 3]
    ray = xyz[seen] - centre
    rng = np.linalg.norm(ray, axis=1)
    cos = np.abs(np.einsum("ij,ij->i", ray / rng[:, None], nrm[seen]))
    return seen, rng, np.degrees(np.arccos(np.clip(cos, 0.0, 1.0)))


def _cell_keys(cells: np.ndarray) -> np.ndarray:
    c = cells + (1 << 20)
    return (c[:, 0] << 42) | (c[:, 1] << 21) | c[:, 2]


class CoverageTracker:
    """`coverage` kept up to date: a sample cell checked once against each view stays checked.

    Samples are keyed by their `sample_m` cell, so between extractions only new cells meet every
    view and old cells meet only the views fused since; a cell the surface no longer has is
    dropped. A sample keeps the current mesh's position and normal.
    """

    def __init__(self, sample_m: float) -> None:
        self.sample_m = sample_m
        self._keys = np.zeros(0, np.int64)
        self._range = np.zeros(0)
        self._angle = np.zeros(0)
        self._seen = np.zeros((0, 0), bool)
        self._views = 0

    def update(self, mesh: o3d.geometry.TriangleMesh, views: list[View]) -> Coverage:
        verts = np.asarray(mesh.vertices)
        normals = np.asarray(mesh.vertex_normals)
        if len(verts) == 0:
            empty = np.zeros(0)
            none = np.zeros((0, len(views)), bool)
            keys = [v.key for v in views]
            return Coverage(np.zeros((0, 3)), np.zeros((0, 3)), empty, empty, empty, none, keys)
        cells = np.floor(verts / self.sample_m).astype(np.int64)
        keys, first = np.unique(_cell_keys(cells), return_index=True)
        xyz, nrm = verts[first], normals[first]
        n, total = len(keys), len(views)
        rng = np.full(n, np.inf)
        ang = np.full(n, 90.0)
        seen = np.zeros((n, total), bool)
        old = np.searchsorted(self._keys, keys)
        known = np.zeros(n, bool)
        if len(self._keys):
            known = (old < len(self._keys)) & (
                self._keys[np.minimum(old, len(self._keys) - 1)] == keys
            )
        rng[known] = self._range[old[known]]
        ang[known] = self._angle[old[known]]
        seen[known, : self._views] = self._seen[old[known]]
        for j, view in enumerate(views):
            rows = np.flatnonzero(~known) if j < self._views else np.arange(n)
            if not len(rows):
                continue
            hit, r, a = _check(xyz[rows], nrm[rows], view)
            if r is None:
                continue
            idx = rows[hit]
            seen[idx, j] = True
            rng[idx] = np.minimum(rng[idx], r)
            ang[idx] = np.minimum(ang[idx], a)
        self._keys, self._range, self._angle, self._seen = keys, rng, ang, seen
        self._views = total
        return Coverage(
            xyz, nrm, seen.sum(axis=1), rng.copy(), ang.copy(), seen.copy(), [v.key for v in views]
        )


def coverage(mesh: o3d.geometry.TriangleMesh, views: list[View], sample_m: float) -> Coverage:
    """Samples the surface on a `sample_m` grid and checks each sample against every view."""
    return CoverageTracker(sample_m).update(mesh, views)


def floor_height(
    cov: Coverage, bin_m: float = 0.05, share: float = 0.1, window_bins: int = 3
) -> float | None:
    """The height of the lowest level holding `share` of the upward-facing surface, or None.

    Tables and shelves face up too, so the floor is the lowest well-populated level, not the
    most populated one. A level is `window_bins` bins deep, so a noisy floor spread over a few
    bins still counts as one.
    """
    up = cov.normal[:, 2] > 0.9
    if up.sum() < 20:
        return None
    z = cov.xyz[up, 2]
    bins = np.floor((z - z.min()) / bin_m).astype(int)
    counts = np.bincount(bins)
    window = np.convolve(counts, np.ones(window_bins, int))[window_bins - 1 :]
    for b, n in enumerate(window):
        if n >= share * len(z):
            level = (bins >= b) & (bins < b + window_bins)
            return round(float(np.median(z[level])), 3)
    return None


def boundary_edges(mesh: o3d.geometry.TriangleMesh) -> tuple[np.ndarray, np.ndarray]:
    """Midpoints of the edges used by one triangle only, and the unit direction leading off the
    surface across each, in its triangle's plane."""
    tris = np.asarray(mesh.triangles).astype(np.int64)
    if len(tris) == 0:
        return np.zeros((0, 3)), np.zeros((0, 3))
    verts = np.asarray(mesh.vertices)
    pairs = np.concatenate([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]])
    third = np.concatenate([tris[:, 2], tris[:, 0], tris[:, 1]])
    lo, hi = pairs.min(axis=1), pairs.max(axis=1)
    key = lo * len(verts) + hi
    _, inverse, counts = np.unique(key, return_inverse=True, return_counts=True)
    lone = counts[inverse] == 1
    a, b, c = verts[pairs[lone, 0]], verts[pairs[lone, 1]], verts[third[lone]]
    mid = (a + b) / 2
    along = (b - a) / np.maximum(np.linalg.norm(b - a, axis=1, keepdims=True), 1e-9)
    away = mid - c
    away -= np.einsum("ij,ij->i", away, along)[:, None] * along
    away /= np.maximum(np.linalg.norm(away, axis=1, keepdims=True), 1e-9)
    return mid, away


def _probe(probe: np.ndarray, view: View):
    """What `view` says about each probe: surface there, free space past it, nothing back."""
    n = len(probe)
    cam = probe @ view.world_to_cam[:3, :3].T + view.world_to_cam[:3, 3]
    z = cam[:, 2]
    front = (z > 1e-3) & (z <= DEPTH_MAX_M)
    u = np.full(n, -1)
    v = np.full(n, -1)
    u[front] = np.round(view.k[0, 0] * cam[front, 0] / z[front] + view.k[0, 2]).astype(int)
    v[front] = np.round(view.k[1, 1] * cam[front, 1] / z[front] + view.k[1, 2]).astype(int)
    h, w = view.depth_m.shape
    inside = front & (u >= 0) & (u < w) & (v >= 0) & (v < h)
    d = np.zeros(n)
    d[inside] = view.depth_m[v[inside], u[inside]]
    surface = inside & (d > 0) & (np.abs(d - z) < SEEN_TOLERANCE_M)
    beyond = inside & (d > z + OPEN_MARGIN_M) & (d <= DEPTH_MAX_M)
    nothing = inside & (d == 0)
    return surface, beyond, nothing, z


class EdgeTracker:
    """`classify_edges` kept up to date, like `CoverageTracker`: probes are keyed by their
    `VOXEL_M` cell, and a cell meets each view once."""

    def __init__(self) -> None:
        self._keys = np.zeros(0, np.int64)
        self._found = np.zeros(0, int)
        self._nothing_z = np.zeros(0)
        self._views = 0

    def update(self, mid: np.ndarray, away: np.ndarray, views: list[View]) -> np.ndarray:
        n = len(mid)
        if n == 0:
            return np.zeros(0, int)
        probe = mid + EDGE_PROBE_M * away
        cells = _cell_keys(np.floor(probe / VOXEL_M).astype(np.int64))
        keys, first, back = np.unique(cells, return_index=True, return_inverse=True)
        pts = probe[first]
        m = len(keys)
        found = np.full(m, FRONTIER)
        nothing_z = np.full(m, np.inf)
        known = np.zeros(m, bool)
        if len(self._keys):
            old = np.searchsorted(self._keys, keys)
            idx = np.minimum(old, len(self._keys) - 1)
            known = (old < len(self._keys)) & (self._keys[idx] == keys)
            found[known] = self._found[idx[known]]
            nothing_z[known] = self._nothing_z[idx[known]]
        for j, view in enumerate(views):
            rows = np.flatnonzero(~known) if j < self._views else np.arange(m)
            if not len(rows):
                continue
            surface, beyond, nothing, z = _probe(pts[rows], view)
            f = found[rows]
            f = np.where(surface, SURFACE, f)
            f = np.where(beyond & (f != SURFACE), OPEN, f)
            f = np.where(nothing & (f == FRONTIER), NO_DEPTH, f)
            found[rows] = f
            nothing_z[rows] = np.where(nothing, np.minimum(nothing_z[rows], z), nothing_z[rows])
        self._keys, self._found, self._nothing_z, self._views = keys, found, nothing_z, len(views)
        out = np.where((found == NO_DEPTH) & (nothing_z > NO_DEPTH_NEAR_M), FRONTIER, found)
        return out[back.reshape(-1)]


def classify_edges(mid: np.ndarray, away: np.ndarray, views: list[View]) -> np.ndarray:
    """Per boundary edge, `FRONTIER`, `NO_DEPTH`, `OPEN` or `SURFACE` (module docstring).

    A view counts only where the probe is in front of it, inside its depth map and within
    `DEPTH_MAX_M`; a view whose depth there is nearer than the probe saw something in front of it
    and says nothing. The strongest evidence wins, in the order SURFACE, OPEN, NO_DEPTH.
    """
    return EdgeTracker().update(mid, away, views)


# World is z up; glTF is y up, so the browser copy is rotated -90 degrees about x.
ZUP_TO_YUP = np.array([[1, 0, 0, 0], [0, 0, 1, 0], [0, -1, 0, 0], [0, 0, 0, 1]], dtype=float)


def to_glb(mesh: o3d.geometry.TriangleMesh, simplify_m: float | None = None) -> bytes:
    """The mesh as y-up glTF binary; `simplify_m` merges vertices on that grid first."""
    import trimesh

    if simplify_m:
        mesh = mesh.simplify_vertex_clustering(voxel_size=simplify_m)
    colours = None
    if mesh.has_vertex_colors():
        colours = (np.asarray(mesh.vertex_colors) * 255).astype(np.uint8)
    tm = trimesh.Trimesh(
        np.asarray(mesh.vertices), np.asarray(mesh.triangles), vertex_colors=colours, process=False
    )
    tm.apply_transform(ZUP_TO_YUP)
    return tm.export(file_type="glb")
