import json
import math

import open3d as o3d
import pytest

from recon.shapes import RefusedError
from recon.shapes.figure import Size
from recon.shapes.runner import make, measure
from recon.stages import child
from test_shapes_bodies import block_on_floor, square

AROUND = square(0.5, 3.5, 0.5, 3.5).tolist()
SHAPES = [
    {"kind": "area", "corners": AROUND},
    {"kind": "volume", "corners": AROUND},
    {"kind": "section", "ends": [[0, 2, 0], [4, 2, 0]], "between": [[0.5, 2, 0], [3.5, 2, 0]]},
    {"kind": "path", "points": [[0, 0, 0], [3, 4, 0]]},
    {"kind": "height", "point": [2, 2, 1], "plane": AROUND},
    {"kind": "height_above_spot", "point": [2, 2, 1], "below": [0, 0, 0], "up_degrees": 1.0},
    {"kind": "angle", "plane": AROUND, "up_degrees": 0.5},
    {"kind": "angle", "plane": AROUND, "other": AROUND},
    {"kind": "volume", "corners": [[9, 9, 0], [10, 9, 0], [10, 10, 0]]},
    {"kind": "volume", "corners": AROUND, "colour": "red"},
    {"kind": "spline"},
    "nonsense",
    {"kind": "path"},
]


def _ply(path):
    body = block_on_floor()
    made = o3d.geometry.TriangleMesh(
        o3d.utility.Vector3dVector(body.vertices), o3d.utility.Vector3iVector(body.triangles)
    )
    o3d.io.write_triangle_mesh(str(path), made)
    return path


def _check(found):
    json.dumps(found, allow_nan=False)
    assert [f.get("refused") for f in found] == [None] * 8 + ["no_surface"] + ["bad_shape"] * 4
    assert found[0]["surface"]["raw"] > 9
    assert found[1]["above"]["raw"] == pytest.approx(4.0 * 2**3, rel=0.01)
    assert found[2]["along"]["along"]["raw"] == pytest.approx(2 * 5.0, rel=0.01)
    assert found[3]["figure"]["raw"] == pytest.approx(10.0)
    assert found[4]["figure"]["raw"] == pytest.approx(2.0)


def test_a_mesh_answers_several_shapes():
    _check(measure(block_on_floor(), SHAPES, Size(2.0, 0.01)))


def test_shapes_that_need_no_mesh_read_none(tmp_path):
    found = measure(tmp_path / "not_there.ply", SHAPES[3:4], Size(None))
    assert found[0]["figure"]["unit"] == "u"


def test_a_child_with_a_memory_limit_answers(tmp_path):
    made = child.run(
        "shapes",
        {"src": _ply(tmp_path / "mesh.ply")},
        {"shapes": SHAPES, "size": {"metres_per_unit": 2.0, "relative": 0.01}},
        tmp_path,
        memory_gb=4.0,
        time_s=120,
        entry="recon.shapes.runner:make",
    )
    _check(json.loads(made["out"].read_text()))


def test_a_mesh_that_cannot_be_read_and_too_many_shapes(tmp_path):
    (tmp_path / "mesh.ply").write_bytes(b"nothing")
    with pytest.raises(RefusedError) as refused:
        measure(tmp_path / "mesh.ply", SHAPES[:1], Size(None))
    assert refused.value.code == "bad_mesh"
    with pytest.raises(RefusedError) as refused:
        measure(block_on_floor(), SHAPES[3:4] * 1000, Size(None))
    assert refused.value.code == "too_many_shapes"
    with pytest.raises(RefusedError) as refused:
        make(
            {"src": tmp_path / "mesh.ply"},
            {"shapes": [], "size": {"metres_per_unit": math.inf}},
            tmp_path,
        )
    assert refused.value.code == "bad_size"
