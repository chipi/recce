"""The dense point cloud as a PLY: read in constant memory, rewritten in one layout, thinned for
the browser.

The layout: binary little endian, `x y z` floats, `nx ny nz` floats where there are normals,
`red green blue` bytes where there are colours, z up and in the model's units, as `splat.ply`."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import numpy as np

# What a browser draws smoothly and downloads in seconds: 45 MB with colours.
VIEW_POINTS = 3_000_000
_CHUNK = 500_000
_MAX_HEADER = 64 * 1024
_TYPES = {
    "char": "i1", "int8": "i1", "uchar": "u1", "uint8": "u1", "short": "i2", "int16": "i2",
    "ushort": "u2", "uint16": "u2", "int": "i4", "int32": "i4", "uint": "u4", "uint32": "u4",
    "float": "f4", "float32": "f4", "double": "f8", "float64": "f8",
}  # fmt: skip
_XYZ = ("x", "y", "z")
_NORMALS = ("nx", "ny", "nz")
_RGB = ("red", "green", "blue")


class PointCloudError(ValueError):
    """Not a point cloud this can read."""


@dataclass(frozen=True)
class Header:
    count: int
    offset: int
    dtype: np.dtype | None  # None: ASCII, or a vertex with a list, which have no fixed size

    @property
    def colours(self) -> bool:
        return self.dtype is not None and set(_RGB) <= set(self.dtype.names)

    @property
    def normals(self) -> bool:
        return self.dtype is not None and set(_NORMALS) <= set(self.dtype.names)


def _vertex(lines: list[list[str]]) -> tuple[int, list[tuple[str, str]] | None]:
    """The vertex count, and its fields; None for them when one has no fixed size."""
    elements = [line for line in lines if line[0] == "element"]
    if not elements or elements[0][1] != "vertex" or not elements[0][2].isdigit():
        raise PointCloudError("the vertices are not the first element")
    fields: list[tuple[str, str]] = []
    fixed, inside = True, False
    for line in lines:
        if line[0] == "element":
            inside = line[1] == "vertex"
        elif line[0] == "property" and inside:
            fixed = fixed and line[1] in _TYPES
            if line[1] in _TYPES:
                fields.append((line[2], "<" + _TYPES[line[1]]))
    return int(elements[0][2]), fields if fixed else None


def header(path: Path) -> Header:
    with path.open("rb") as fh:
        head = fh.read(_MAX_HEADER)
    end = head.find(b"end_header")
    newline = head.find(b"\n", end)
    if not head.startswith(b"ply") or end < 0 or newline < 0:
        raise PointCloudError("not a PLY")
    lines = [
        w for line in head[:end].decode("ascii", "replace").splitlines() if (w := line.split())
    ]
    count, fields = _vertex(lines)
    if fields is None or ["format", "binary_little_endian", "1.0"] not in lines:
        return Header(count, newline + 1, None)
    try:
        dtype = np.dtype(fields)
    except ValueError as exc:
        raise PointCloudError("a property is named twice") from exc
    if not set(_XYZ) <= set(dtype.names):
        raise PointCloudError("a vertex has no position")
    if path.stat().st_size < newline + 1 + count * dtype.itemsize:
        raise PointCloudError("the file is shorter than its header says")
    return Header(count, newline + 1, dtype)


def chunks(path: Path, head: Header | None = None) -> Iterator[np.ndarray]:
    """The vertices in pieces, of a fixed-size binary PLY."""
    head = head or header(path)
    if head.dtype is None:
        raise PointCloudError("not a fixed-size binary PLY")
    with path.open("rb") as fh:
        fh.seek(head.offset)
        for start in range(0, head.count, _CHUNK):
            yield np.fromfile(fh, head.dtype, min(_CHUNK, head.count - start))


def layout(colours: bool, normals: bool) -> np.dtype:
    fields = [(n, "<f4") for n in _XYZ + (_NORMALS if normals else ())]
    return np.dtype(fields + ([(n, "u1") for n in _RGB] if colours else []))


def header_bytes(count: int, dtype: np.dtype) -> bytes:
    said = "".join(
        f"property {'uchar' if dtype[n] == np.uint8 else 'float'} {n}\n" for n in dtype.names
    )
    return (
        f"ply\nformat binary_little_endian 1.0\nelement vertex {count}\n{said}end_header\n"
    ).encode()


def _shaped(rows: np.ndarray, dtype: np.dtype) -> np.ndarray:
    out = np.empty(len(rows), dtype)
    for name in dtype.names:
        out[name] = rows[name]
    return out


def _by_open3d(src: Path) -> tuple[np.ndarray, np.dtype]:
    import open3d as o3d

    cloud = o3d.io.read_point_cloud(str(src), format="ply")
    xyz = np.asarray(cloud.points)
    dtype = layout(cloud.has_colors(), cloud.has_normals())
    rows = np.empty(len(xyz), dtype)
    for i, name in enumerate(_XYZ):
        rows[name] = xyz[:, i]
    if cloud.has_normals():
        for i, name in enumerate(_NORMALS):
            rows[name] = np.asarray(cloud.normals)[:, i]
    if cloud.has_colors():
        rgb = np.round(np.asarray(cloud.colors) * 255)
        for i, name in enumerate(_RGB):
            rows[name] = rgb[:, i]
    return rows, dtype


def canonical(src: Path, dst: Path) -> int:
    """`src` rewritten in the one layout; returns the number of points."""
    head = header(src)
    if head.dtype is None:
        rows, dtype = _by_open3d(src)
        count, pieces = len(rows), [rows]
    else:
        dtype = layout(head.colours, head.normals)
        count, pieces = head.count, chunks(src, head)
    if count == 0:
        raise PointCloudError("the point cloud is empty")
    with dst.open("wb") as out:
        out.write(header_bytes(count, dtype))
        for piece in pieces:
            _shaped(piece, dtype).tofile(out)
    return count


def describe(path: Path) -> dict:
    head = header(path)
    if head.dtype is None:
        raise PointCloudError("not a fixed-size binary PLY")
    return {
        "count": head.count,
        "bytes": path.stat().st_size,
        "colours": head.colours,
        "normals": head.normals,
    }


def view_copy(src: Path, dst: Path, cap: int | None = None) -> bool:
    """Every n-th point, without normals, at most `cap` of them. False when `src` is within the
    cap and is itself the copy to show."""
    head = header(src)
    cap = cap or VIEW_POINTS
    if head.count <= cap:
        return False
    step = -(-head.count // cap)
    dtype = layout(head.colours, False)
    with dst.open("wb") as out:
        out.write(header_bytes(len(range(0, head.count, step)), dtype))
        seen = 0
        for piece in chunks(src, head):
            _shaped(piece[-seen % step :: step], dtype).tofile(out)
            seen += len(piece)
    return True
