"""A product mesh as positions and triangles, in the model's own z-up frame.

Which turn applies, as the writers have it (recon.export, "Up axes"):
- `mesh.ply` (mesh/tsdf) is z-up already: no turn.
- `mesh_textured.glb` has its vertices turned y-up (surface.ZUP_TO_YUP) and `mesh_dense.glb` is
  made y-up by mesh/openmvs, by vertices or by a matrix on its node: both are turned back with
  YUP_TO_ZUP after the nodes' own transforms, as the Studio's viewer does (scene.ts, parseGlb).
A dense mesh of a pass without a point cloud was not checked for its way up
(mesh_openmvs, `up_checked`); nothing here can tell.

Textures, colours and normals are never read: loading the dense mesh with its textures takes many
gigabytes (recon.stages.mesh_size).
"""

from __future__ import annotations

import json
import os
import struct
from dataclasses import dataclass
from itertools import islice
from pathlib import Path
from typing import BinaryIO

import numpy as np

from recon.capture_set import YUP_TO_ZUP
from recon.shapes import RefusedError
from recon.stages import mesh_size

_INDEX_TYPES = {5121: "u1", 5123: "<u2", 5125: "<u4"}
_TRIANGLES, _STRIP = 4, 5


@dataclass(frozen=True)
class Mesh:
    """`vertices` (n, 3) float64, each position once; `triangles` (m, 3) int32, none degenerate."""

    vertices: np.ndarray
    triangles: np.ndarray


def mesh_of(vertices, triangles) -> Mesh:
    """A Mesh of raw arrays: equal positions welded (a GLB splits a vertex at every texture seam,
    which would break the surface into pieces), triangles with a non-finite corner or two equal
    ones dropped."""
    v = np.asarray(vertices, np.float64)
    f = np.asarray(triangles, np.int64)
    if not v.size or not f.size:
        raise RefusedError("empty_mesh")
    if v.ndim != 2 or v.shape[1] != 3 or f.ndim != 2 or f.shape[1] != 3:
        raise RefusedError("bad_mesh", "positions and triangles are three to a row")
    if f.min() < 0 or f.max() >= len(v):
        raise RefusedError("bad_mesh", "a triangle names a vertex that is not there")
    finite = np.isfinite(v).all(axis=1)
    v = np.where(finite[:, None], v, 0.0) + 0.0  # -0.0 welds with 0.0
    order = np.lexsort((v[:, 2], v[:, 1], v[:, 0], finite))
    v = v[order]
    new = np.ones(len(v), bool)
    new[1:] = (v[1:] != v[:-1]).any(axis=1) | (finite[order][1:] != finite[order][:-1])
    ids = np.empty(len(v), np.int32)
    ids[order] = np.cumsum(new, dtype=np.int32) - 1
    v = v[new]
    f, whole = ids[f], finite[f].all(axis=1)
    whole &= (f[:, 0] != f[:, 1]) & (f[:, 1] != f[:, 2]) & (f[:, 2] != f[:, 0])
    if not whole.any():
        raise RefusedError("empty_mesh")
    return Mesh(v, f[whole])


def load_mesh(path: Path) -> Mesh:
    """`mesh.ply` or a product GLB, welded and z-up; refused when the file is no such mesh."""
    path = Path(path)
    readers = {".ply": _ply, ".glb": _glb}
    if path.suffix.lower() not in readers:
        raise RefusedError("bad_mesh", "a PLY or a GLB")
    try:
        with path.open("rb") as fh:
            v, f = readers[path.suffix.lower()](fh, os.fstat(fh.fileno()).st_size)
    except RefusedError:
        raise
    except (ValueError, KeyError, IndexError, TypeError, AttributeError, struct.error) as exc:
        raise RefusedError("bad_mesh", str(exc)[:200]) from exc
    return mesh_of(v, f)


def _glb(fh: BinaryIO, size: int) -> tuple[np.ndarray, np.ndarray]:
    magic, _, _, length, kind = struct.unpack("<4sIIII", mesh_size._exactly(fh, 20))
    if magic != b"glTF" or kind != 0x4E4F534A or length > size:
        raise ValueError("not a binary glTF file")
    doc = json.loads(mesh_size._exactly(fh, length))
    start = 20 + length + 8
    turn = np.asarray(YUP_TO_ZUP, float)[:3, :3]
    vertices, triangles, at_vertex = [], [], 0
    for mesh, at in mesh_size._placed(doc):
        for primitive in doc["meshes"][mesh]["primitives"]:
            mode = primitive.get("mode", _TRIANGLES)
            if mode not in (_TRIANGLES, _STRIP):
                continue
            position = doc["accessors"][primitive["attributes"]["POSITION"]]
            if position["count"] * 12 > size:
                raise ValueError("more vertices than the file can hold")
            points = np.concatenate(list(mesh_size._positions(fh, start, doc, position)))
            vertices.append((points @ at[:3, :3].T + at[:3, 3]) @ turn.T)
            if "indices" in primitive:
                index = _indices(fh, start, size, doc, doc["accessors"][primitive["indices"]])
            else:
                index = np.arange(len(points))
            if index.size and index.max() >= len(points):
                raise ValueError("an index beyond its vertices")
            if mode == _STRIP:
                faces = np.lib.stride_tricks.sliding_window_view(index, 3).copy()
                faces[1::2, :2] = faces[1::2, 1::-1]
            else:
                faces = index[: len(index) // 3 * 3].reshape(-1, 3)
            triangles.append(faces.astype(np.int64) + at_vertex)
            at_vertex += len(points)
    if not triangles:
        raise RefusedError("empty_mesh")
    return np.concatenate(vertices), np.concatenate(triangles)


def _indices(fh: BinaryIO, start: int, size: int, doc: dict, accessor: dict) -> np.ndarray:
    dtype = np.dtype(_INDEX_TYPES[accessor["componentType"]])
    view = doc["bufferViews"][accessor["bufferView"]]
    count = accessor["count"]
    if count < 0 or count * dtype.itemsize > size:
        raise ValueError("more indices than the file can hold")
    fh.seek(start + view.get("byteOffset", 0) + accessor.get("byteOffset", 0))
    return np.frombuffer(mesh_size._exactly(fh, count * dtype.itemsize), dtype=dtype)


def _ply(fh: BinaryIO, size: int) -> tuple[np.ndarray, np.ndarray]:
    form, elements = mesh_size._ply_header(fh)
    if len(elements) < 2 or elements[0][0] != "vertex" or elements[1][0] != "face":
        raise RefusedError("empty_mesh", "no faces after the vertices")
    (_, n, properties), (_, m, face) = elements[0], elements[1]
    if not 0 <= n <= size or not 0 <= m <= size:
        raise ValueError("more elements than the file can hold")
    names = [p[-1] for p in properties]
    if face[0][0] != "list":
        raise ValueError("the PLY's faces do not begin with their corners")
    if form == "ascii":
        columns = [names.index(axis) for axis in "xyz"]
        rows = [line.split() for line in islice(fh, n)]
        v = np.array([[float(r[c]) for c in columns] for r in rows])
        faces = [line.split()[:4] for line in islice(fh, m)]
        if len(rows) != n or len(faces) != m or any(f[0] != b"3" for f in faces):
            raise ValueError("the PLY's faces are not all triangles, or it ends early")
        return v, np.array(faces, np.int64)[:, 1:]
    order = {"binary_little_endian": "<", "binary_big_endian": ">"}[form]
    types = mesh_size._PLY_TYPES
    dtype = np.dtype([(p[-1], order + types[p[0]]) for p in properties])
    v = np.empty((n, 3))
    done = 0
    for rows in mesh_size._records(fh, dtype, n):
        for i, axis in enumerate("xyz"):
            v[done : done + len(rows), i] = rows[axis]
        done += len(rows)
    fields = [("corners", order + types[face[0][1]]), ("index", order + types[face[0][2]], (3,))]
    fields += [(f"p{i}", order + types[p[0]]) for i, p in enumerate(face[1:])]
    f = np.empty((m, 3), np.int64)
    done = 0
    for rows in mesh_size._records(fh, np.dtype(fields), m):
        if np.any(rows["corners"] != 3):
            raise ValueError("the PLY's faces are not all triangles")
        f[done : done + len(rows)] = rows["index"]
        done += len(rows)
    return v, f
