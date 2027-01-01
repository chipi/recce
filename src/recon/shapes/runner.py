"""One mesh, several shapes: as plain data in and out, so that the caller can run it in a child
with a memory limit (recon.stages.child, entry `recon.shapes.runner:make`).

A shape is {"kind": ..., ...}; points are [x, y, z] in the model's frame and units. Each may give
`sigma` (the picks' standard deviation in model units, one or one a point). An answer is the
result's fields, or {"refused": code}, in the order asked.

| kind | needs | may give |
| --- | --- | --- |
| path | points | |
| height | point, plane | up |
| height_above_spot | point, below | up, up_degrees |
| angle | plane | other (a second plane), or up, up_degrees |
| area | corners | up, seen_along, band |
| volume | corners | up, band |
| section | origin and normal, or ends | up, between (two points: length along) |
"""

from __future__ import annotations

import json
import math
from dataclasses import asdict
from pathlib import Path

import numpy as np

from recon.shapes import RefusedError, lines
from recon.shapes.area import area
from recon.shapes.figure import Size
from recon.shapes.mesh import Mesh, load_mesh
from recon.shapes.section import UP, along, plane_through, section
from recon.shapes.volume import volume

MOST_SHAPES = 200
_KEYS = {
    "path": ({"points"}, set()),
    "height": ({"point", "plane"}, {"up"}),
    "height_above_spot": ({"point", "below"}, {"up", "up_degrees"}),
    "angle": ({"plane"}, {"other", "up", "up_degrees"}),
    "area": ({"corners"}, {"up", "seen_along", "band"}),
    "volume": ({"corners"}, {"up", "band"}),
    "section": (set(), {"origin", "normal", "ends", "up", "between"}),
}


def measure(mesh: Mesh | Path, shapes: list, size: Size) -> list[dict]:
    """`mesh` may be the product's path, which is read once and only if a shape needs it.
    RefusedError: too_many_shapes, and load_mesh's."""
    if len(shapes) > MOST_SHAPES:
        raise RefusedError("too_many_shapes", f"at most {MOST_SHAPES}")
    loaded = mesh if isinstance(mesh, Mesh) else None

    def body() -> Mesh:
        nonlocal loaded
        if loaded is None:
            loaded = load_mesh(mesh)
        return loaded

    out = []
    for shape in shapes:
        kind = shape.get("kind") if isinstance(shape, dict) else None
        needed, optional = _KEYS.get(kind if isinstance(kind, str) else "", (None, None))
        given = set(shape) - {"kind", "sigma"} if needed is not None else set()
        if needed is None or not needed <= given <= needed | optional:
            out.append({"kind": kind if isinstance(kind, str) else None, "refused": "bad_shape"})
            continue
        if kind in ("area", "volume", "section"):
            body()  # a mesh that cannot be read refuses the whole call
        try:
            out.append({"kind": kind} | _one(body, dict(shape), size))
        except RefusedError as exc:
            out.append({"kind": kind, "refused": exc.code})
        except (ValueError, TypeError, IndexError, KeyError):
            out.append({"kind": kind, "refused": "bad_shape"})
    return json.loads(json.dumps(out, default=_plain, allow_nan=False))


# The shapes of spots alone: the tool, and the names of its first arguments.
_SPOTS = {
    "path": (lines.path, ("points",)),
    "height": (lines.height_above_plane, ("point", "plane")),
    "height_above_spot": (lines.height_above_spot, ("point", "below")),
}
_ON_MESH = {"area": area, "volume": volume}


def _one(body, shape: dict, size: Size) -> dict:
    kind = shape.pop("kind")
    if kind == "section":
        return _section(body(), shape, size)
    if kind in _ON_MESH:
        return asdict(_ON_MESH[kind](body(), shape.pop("corners"), size, **shape))
    if kind == "angle":
        plane = shape.pop("plane")
        if "other" in shape:
            return {"figure": asdict(lines.angle_between(plane, shape.pop("other"), **shape))}
        return {"figure": asdict(lines.angle_to_up(plane, **shape))}
    tool, names = _SPOTS[kind]
    first = [shape.pop(name) for name in names]
    return {"figure": asdict(tool(*first, size, **shape))}


def _section(mesh: Mesh, shape: dict, size: Size) -> dict:
    up = shape.pop("up", UP)
    between, sigma = shape.pop("between", None), shape.pop("sigma", None)
    if "ends" in shape:
        origin, normal = plane_through(*shape.pop("ends"), up=up)
    else:
        origin, normal = shape.pop("origin"), shape.pop("normal")
    if shape:
        raise RefusedError("bad_shape")
    cut = section(mesh, origin, normal, size, up)
    found = asdict(cut)
    if between is not None:
        try:
            found["along"] = asdict(along(cut, *between, size, sigma))
        except RefusedError as exc:
            found["along"] = {"refused": exc.code}
    return found


def _plain(value):
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, np.generic):
        return value.item()
    raise TypeError(type(value).__name__)


def make(inputs: dict[str, Path], params: dict, workdir: Path) -> dict[str, Path]:
    """The child's entry: `inputs["src"]` the mesh, `params` {"shapes": [...], "size": {...}}."""
    said = params.get("size") or {}
    factor, relative = said.get("metres_per_unit"), said.get("relative")
    for value, least in ((factor, 1e-12), (relative, 0.0)):
        if value is not None and not (math.isfinite(value) and value >= least):
            raise RefusedError("bad_size")
    out = workdir / "shapes.json"
    found = measure(Path(inputs["src"]), params["shapes"], Size(factor, relative))
    out.write_text(json.dumps(found))
    return {"out": out}
