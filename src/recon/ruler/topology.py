"""Where a mesh is open and in how many pieces it is."""

from __future__ import annotations

import numpy as np
from scipy import sparse
from scipy.sparse import csgraph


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


def topology(meshes: list, diagonal: float) -> dict:
    vertices, faces = welded(meshes)
    border, loop, crowded = boundary(faces, len(vertices))
    lengths = np.linalg.norm(vertices[border[:, 0]] - vertices[border[:, 1]], axis=1)
    loops = np.bincount(loop, weights=lengths) if len(border) else np.zeros(0)
    parts = np.bincount(_components(_edges(faces), len(vertices))[faces[:, 0]])
    parts = parts[parts > 0]
    return {
        "triangles": len(faces),
        "boundary_loops": len(loops),
        "longest_loop_of_diagonal": float(loops.max() / diagonal) if len(loops) else 0.0,
        "boundary_length_of_diagonal": float(loops.sum() / diagonal),
        "edges_of_more_than_two_triangles": crowded,
        "connected_components": len(parts),
        "largest_component_share": float(parts.max() / len(faces)),
        "diagonal": diagonal,
    }
