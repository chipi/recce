"""Where a mesh is open and in how many pieces it is."""

from __future__ import annotations

import numpy as np
import open3d as o3d
from scipy import sparse
from scipy.sparse import csgraph

from recon.ruler import not_measured


def welded(meshes: list) -> tuple[np.ndarray, np.ndarray]:
    """One mesh with vertices at the same place made one: a textured mesh is cut along the seams
    of its texture, which are no holes."""
    offsets = np.cumsum([0, *(len(m.vertices) for m in meshes)])
    vertices = np.concatenate([np.asarray(m.vertices, np.float32) for m in meshes])
    faces = np.concatenate([np.asarray(m.faces) + o for m, o in zip(meshes, offsets, strict=False)])
    unique, index = np.unique(vertices, axis=0, return_inverse=True)
    faces = index.reshape(-1)[faces]
    proper = (
        (faces[:, 0] != faces[:, 1]) & (faces[:, 1] != faces[:, 2]) & (faces[:, 0] != faces[:, 2])
    )
    return unique.astype(float), faces[proper]


def _edges(faces: np.ndarray) -> np.ndarray:
    return np.sort(faces[:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2), axis=1)


def _components(edges: np.ndarray, count: int) -> np.ndarray:
    ones = np.ones(len(edges), np.int8)
    graph = sparse.coo_matrix((ones, (edges[:, 0], edges[:, 1])), shape=(count, count))
    return csgraph.connected_components(graph, directed=False)[1]


def boundary(faces: np.ndarray, count: int) -> tuple[np.ndarray, np.ndarray, int]:
    """The edges with one triangle, the loop each belongs to (from 0), and how many edges have
    more than two triangles. A loop is a connected set of boundary edges."""
    edges = _edges(faces)
    keys, uses = np.unique(edges[:, 0] * count + edges[:, 1], return_counts=True)
    open_keys = keys[uses == 1]
    border = np.column_stack([open_keys // count, open_keys % count])
    label = _components(border, count)[border[:, 0]] if len(border) else np.zeros(0, int)
    return border, np.unique(label, return_inverse=True)[1].reshape(-1), int((uses > 2).sum())


def caps(vertices: np.ndarray, faces: np.ndarray) -> tuple[np.ndarray, np.ndarray] | None:
    """Surfaces that span the mesh's openings, a fan from each loop's middle to its edges: a ray
    that meets one passes through an open boundary."""
    border, loop, _ = boundary(faces, len(vertices))
    if not len(border):
        return None
    middles = np.zeros((loop.max() + 1, 3))
    np.add.at(middles, loop, (vertices[border[:, 0]] + vertices[border[:, 1]]) / 2)
    middles /= np.bincount(loop)[:, None]
    fan = np.column_stack([border, len(vertices) + loop])
    return np.concatenate([vertices, middles]), fan


# A piece that holds this share of the mesh's area or more is a large one.
LARGE_PIECE = 0.01
MOST_OF_IT = 0.9
# A piece whose nearest vertex is farther than this share of the scene's size from the largest
# piece floats apart from it.
DETACHED_BEYOND = 0.05


def _pieces_of(vertices: np.ndarray, faces: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Each triangle's piece (from 0) and each piece's area."""
    labels = _components(_edges(faces), len(vertices))[faces[:, 0]]
    piece = np.unique(labels, return_inverse=True)[1].reshape(-1)
    corner = vertices[faces]
    area = np.linalg.norm(
        np.cross(corner[:, 1] - corner[:, 0], corner[:, 2] - corner[:, 0]), axis=1
    )
    return piece, np.bincount(piece, weights=area / 2)


def detached(vertices: np.ndarray, faces: np.ndarray, size: float) -> dict:
    """The pieces that float apart from the largest one, by area: no other figure counts a
    cluster of fragments off by itself."""
    piece, area = _pieces_of(vertices, faces)
    main = int(area.argmax())
    others = faces[piece != main]
    if not len(others):
        return {"area_share": 0.0, "pieces": 0}
    largest = o3d.t.geometry.RaycastingScene()
    largest.add_triangles(vertices.astype(np.float32), faces[piece == main].astype(np.uint32))
    used = np.unique(others)
    away = largest.compute_distance(o3d.core.Tensor(vertices[used].astype(np.float32))).numpy()
    nearest = np.full(len(vertices), np.inf)
    nearest[used] = away
    by_piece = np.full(len(area), np.inf)
    np.minimum.at(by_piece, piece, nearest[faces].min(axis=1))
    far = np.flatnonzero((by_piece > DETACHED_BEYOND * size) & (np.arange(len(area)) != main))
    return {"area_share": float(area[far].sum() / area.sum()), "pieces": len(far)}


def pieces(vertices: np.ndarray, faces: np.ndarray) -> dict:
    """The pieces by area: a count of triangles is set by how finely a piece is cut, and the
    share of the largest one by whether a single triangle bridges two halves."""
    _, each = _pieces_of(vertices, faces)
    total = float(each.sum())
    ordered = np.sort(each)[::-1]
    return {
        "connected_components": len(each),
        "area_share_in_large_pieces": float(each[each >= LARGE_PIECE * total].sum() / total),
        "area_share_in_largest_piece": float(ordered[0] / total),
        "pieces_for_90_percent_area": int(np.searchsorted(np.cumsum(ordered), MOST_OF_IT * total))
        + 1,
    }


def topology(meshes: list, diagonal: float, size: float | None = None) -> dict:
    """`size`: the scene's, for the detached pieces; without it they are not measured."""
    vertices, faces = welded(meshes)
    border, loop, crowded = boundary(faces, len(vertices))
    lengths = np.linalg.norm(vertices[border[:, 0]] - vertices[border[:, 1]], axis=1)
    loops = np.bincount(loop, weights=lengths) if len(border) else np.zeros(0)
    return {
        "triangles": len(faces),
        "boundary_loops": len(loops),
        "longest_loop_of_diagonal": float(loops.max() / diagonal) if len(loops) else 0.0,
        "boundary_length_of_diagonal": float(loops.sum() / diagonal),
        "edges_of_more_than_two_triangles": crowded,
        "diagonal": diagonal,
        "detached": detached(vertices, faces, size)
        if size
        else not_measured("no cameras give the scene a size"),
    } | pieces(vertices, faces)
