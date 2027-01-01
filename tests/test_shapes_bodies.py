"""Bodies with known answers for the tests of recon.shapes: z-up, model units."""

import numpy as np

from recon.shapes.mesh import Mesh, mesh_of


def grid(x0, x1, y0, y1, n, height=lambda x, y: 0.0 * x, m=None) -> Mesh:
    """A sheet z = height(x, y), n by m squares."""
    m = n if m is None else m
    x, y = np.meshgrid(np.linspace(x0, x1, n + 1), np.linspace(y0, y1, m + 1))
    v = np.column_stack([x.ravel(), y.ravel(), height(x, y).ravel()])
    i = np.arange(m * (n + 1)).reshape(m, n + 1)[:, :-1].ravel()
    f = np.vstack(
        [np.column_stack([i, i + 1, i + n + 2]), np.column_stack([i, i + n + 2, i + n + 1])]
    )
    return mesh_of(v, f)


def join(*meshes: Mesh) -> Mesh:
    at, faces = 0, []
    for mesh in meshes:
        faces.append(mesh.triangles + at)
        at += len(mesh.vertices)
    return mesh_of(np.vstack([m.vertices for m in meshes]), np.vstack(faces))


def sphere(radius=1.0, level=5) -> Mesh:
    import trimesh

    ball = trimesh.creation.icosphere(subdivisions=level, radius=radius)
    return mesh_of(ball.vertices, ball.faces)


def pyramid(half=1.0, height=1.0) -> Mesh:
    v = [[-half, -half, 0], [half, -half, 0], [half, half, 0], [-half, half, 0], [0, 0, height]]
    return mesh_of(v, [[0, 1, 4], [1, 2, 4], [2, 3, 4], [3, 0, 4]])


def cube(side=1.0) -> Mesh:
    import trimesh

    box = trimesh.creation.box(extents=(side, side, side))
    return mesh_of(box.vertices + side / 2, box.faces)


def block_on_floor(skip=None) -> Mesh:
    """A floor 0..4 square with a block 1..3 square, 1 high, in its middle; `skip(x, y)` cuts
    the top's squares out (a hole)."""

    def top(x, y):
        return np.where((x > 1) & (x < 3) & (y > 1) & (y < 3), 1.0, 0.0)

    # Doubled lines at the block's walls, so that they stand upright.
    at = np.unique(np.concatenate([np.linspace(0, 4, 81), [1 + 1e-9, 3 - 1e-9]]))
    x, y = np.meshgrid(at, at)
    v = np.column_stack([x.ravel(), y.ravel(), top(x, y).ravel()])
    n = len(at) - 1
    i = np.arange(n * (n + 1)).reshape(n, n + 1)[:, :-1].ravel()
    f = np.vstack(
        [np.column_stack([i, i + 1, i + n + 2]), np.column_stack([i, i + n + 2, i + n + 1])]
    )
    if skip is not None:
        centre = v[f].mean(axis=1)
        f = f[~skip(centre[:, 0], centre[:, 1])]
    return mesh_of(v, f)


def square(x0, x1, y0, y1, z=0.0) -> np.ndarray:
    return np.array([[x0, y0, z], [x1, y0, z], [x1, y1, z], [x0, y1, z]], float)
