"""A mesh file's vertex and triangle counts and its box, read in pieces and never as a mesh.

The datasheet states no more than these, and loading the dense mesh as one mesh packs all its
textures into an atlas: 13 GB for a 16 MB file with four of 8192 px (a 3 GB node was OOM-killed
in datasheet/full, 2026-12-25).
"""

from __future__ import annotations

import json
import struct
from collections.abc import Iterator
from dataclasses import dataclass
from itertools import islice
from pathlib import Path
from typing import BinaryIO

import numpy as np

_CHUNK = 1 << 16  # vertices or faces held at once
_PLY_TYPES = {
    "char": "i1", "int8": "i1", "uchar": "u1", "uint8": "u1",
    "short": "i2", "int16": "i2", "ushort": "u2", "uint16": "u2",
    "int": "i4", "int32": "i4", "uint": "u4", "uint32": "u4",
    "float": "f4", "float32": "f4", "double": "f8", "float64": "f8",
}  # fmt: skip
_GLB_TRIANGLES, _GLB_STRIP = 4, 5


@dataclass
class Size:
    """What the datasheet states of a mesh."""

    vertices: int = 0
    triangles: int = 0
    low: np.ndarray | None = None
    high: np.ndarray | None = None

    def take(self, points: np.ndarray) -> None:
        if not len(points):
            return
        low, high = points.min(axis=0), points.max(axis=0)
        self.low = low if self.low is None else np.minimum(self.low, low)
        self.high = high if self.high is None else np.maximum(self.high, high)


def _exactly(fh: BinaryIO, size: int) -> bytes:
    data = fh.read(size)
    if len(data) != size:
        raise ValueError("the mesh file ends before its data does")
    return data


def _records(fh: BinaryIO, dtype: np.dtype, count: int) -> Iterator[np.ndarray]:
    while count:
        take = min(count, _CHUNK)
        yield np.frombuffer(_exactly(fh, take * dtype.itemsize), dtype=dtype)
        count -= take


# GLB ------------------------------------------------------------------------------------------


def _local(node: dict) -> np.ndarray:
    """A glTF node's own transform."""
    if "matrix" in node:
        return np.array(node["matrix"], dtype=float).reshape(4, 4).T
    x, y, z, w = node.get("rotation", (0.0, 0.0, 0.0, 1.0))
    norm = x * x + y * y + z * z + w * w
    s = 2.0 / norm if norm else 0.0
    out = np.eye(4)
    out[:3, :3] = [
        [1 - s * (y * y + z * z), s * (x * y - z * w), s * (x * z + y * w)],
        [s * (x * y + z * w), 1 - s * (x * x + z * z), s * (y * z - x * w)],
        [s * (x * z - y * w), s * (y * z + x * w), 1 - s * (x * x + y * y)],
    ]
    out[:3, :3] *= node.get("scale", (1.0, 1.0, 1.0))
    out[:3, 3] = node.get("translation", (0.0, 0.0, 0.0))
    return out


def _placed(doc: dict) -> Iterator[tuple[int, np.ndarray]]:
    """Each mesh of the shown scene with where it is put."""
    if not doc.get("scenes"):
        return
    nodes = doc.get("nodes", [])
    todo = [(i, np.eye(4)) for i in doc["scenes"][doc.get("scene", 0)].get("nodes", [])]
    seen: set[int] = set()
    while todo:
        index, parent = todo.pop()
        if index in seen:  # a node has one parent; anything else is not glTF
            continue
        seen.add(index)
        node = nodes[index]
        at = parent @ _local(node)
        if "mesh" in node:
            yield node["mesh"], at
        todo += [(child, at) for child in node.get("children", [])]


def _positions(fh: BinaryIO, start: int, doc: dict, accessor: dict) -> Iterator[np.ndarray]:
    plain = accessor.get("componentType") == 5126 and accessor.get("type") == "VEC3"
    if not plain or "sparse" in accessor or "bufferView" not in accessor:
        raise ValueError("the mesh's positions are not stored as plain floats")
    view = doc["bufferViews"][accessor["bufferView"]]
    stride = view.get("byteStride") or 12
    offset = start + view.get("byteOffset", 0) + accessor.get("byteOffset", 0)
    done, count = 0, accessor["count"]
    while done < count:
        take = min(count - done, _CHUNK)
        fh.seek(offset + done * stride)
        raw = _exactly(fh, (take - 1) * stride + 12)
        rows = np.ndarray((take, 3), dtype="<f4", buffer=raw, strides=(stride, 4))
        yield rows.astype(float)
        done += take


def of_glb(path: Path, turn: np.ndarray) -> Size:
    """`turn` (3x3) is applied to the placed vertices before the box is taken."""
    size = Size()
    with path.open("rb") as fh:
        magic, _, _, length, kind = struct.unpack("<4sIIII", _exactly(fh, 20))
        if magic != b"glTF" or kind != 0x4E4F534A:
            raise ValueError("not a binary glTF file")
        doc = json.loads(_exactly(fh, length))
        start = 20 + length + 8  # the binary chunk's header
        accessors = doc.get("accessors", [])
        for mesh, at in _placed(doc):
            for primitive in doc["meshes"][mesh]["primitives"]:
                mode = primitive.get("mode", _GLB_TRIANGLES)
                if mode not in (_GLB_TRIANGLES, _GLB_STRIP):
                    continue
                position = accessors[primitive["attributes"]["POSITION"]]
                corners = (accessors[primitive["indices"]] if "indices" in primitive else position)[
                    "count"
                ]
                size.vertices += position["count"]
                size.triangles += corners // 3 if mode == _GLB_TRIANGLES else max(corners - 2, 0)
                for points in _positions(fh, start, doc, position):
                    size.take((points @ at[:3, :3].T + at[:3, 3]) @ turn.T)
    return size


# PLY ------------------------------------------------------------------------------------------


def _ply_header(fh: BinaryIO) -> tuple[str, list[tuple[str, int, list[list[str]]]]]:
    if fh.readline().strip() != b"ply":
        raise ValueError("not a PLY file")
    form, elements = "", []
    while True:
        line = fh.readline()
        if not line:
            raise ValueError("the PLY header has no end")
        words = line.decode("ascii", "replace").split()
        if words == ["end_header"]:
            return form, elements
        if words[:1] == ["format"]:
            form = words[1]
        elif words[:1] == ["element"]:
            elements.append((words[1], int(words[2]), []))
        elif words[:1] == ["property"]:
            elements[-1][2].append(words[1:])


def _ply_faces(fh: BinaryIO, order: str, count: int, properties: list[list[str]]) -> int:
    """The triangles of `count` binary faces, all with as many corners as the first."""
    if not count:
        return 0
    if properties[0][0] != "list":
        raise ValueError("the PLY's faces do not begin with their corners")
    _, length, index, _ = properties[0]
    start = fh.tell()
    length_type = np.dtype(order + _PLY_TYPES[length])
    corners = int(np.frombuffer(_exactly(fh, length_type.itemsize), dtype=length_type)[0])
    fh.seek(start)
    fields = [("corners", length_type), ("indices", order + _PLY_TYPES[index], (corners,))]
    fields += [(f"p{i}", order + _PLY_TYPES[p[0]]) for i, p in enumerate(properties[1:])]
    for faces in _records(fh, np.dtype(fields), count):
        if np.any(faces["corners"] != corners):
            raise ValueError("the PLY mixes faces of different sizes")
    return count * max(corners - 2, 0)


def of_ply(path: Path) -> Size:
    size = Size()
    with path.open("rb") as fh:
        form, elements = _ply_header(fh)
        if not elements or elements[0][0] != "vertex":
            raise ValueError("the PLY does not begin with its vertices")
        _, size.vertices, properties = elements[0]
        names = [p[-1] for p in properties]
        faces = elements[1] if len(elements) > 1 and elements[1][0] == "face" else None
        if form == "ascii":
            columns = [names.index(axis) for axis in "xyz"]
            left = size.vertices
            while left:
                lines = list(islice(fh, min(left, _CHUNK)))
                if not lines:
                    raise ValueError("the mesh file ends before its data does")
                left -= len(lines)
                rows = [line.split() for line in lines]
                size.take(np.array([[float(r[c]) for c in columns] for r in rows]))
            if faces:
                size.triangles = sum(
                    max(int(line.split()[0]) - 2, 0) for line in islice(fh, faces[1])
                )
            return size
        order = {"binary_little_endian": "<", "binary_big_endian": ">"}[form]
        dtype = np.dtype([(p[-1], order + _PLY_TYPES[p[0]]) for p in properties])
        for rows in _records(fh, dtype, size.vertices):
            size.take(np.stack([rows[axis].astype(float) for axis in "xyz"], axis=1))
        if faces:
            size.triangles = _ply_faces(fh, order, faces[1], faces[2])
    return size
