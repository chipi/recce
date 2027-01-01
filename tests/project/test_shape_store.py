"""Measured shapes in a project's catalog (ADR-0054): bounds, the schema and an older Studio."""

import json
import math

import pytest

from recon.project import shapes
from recon.project import store as st
from recon.project.store import DamagedProjectError, ProjectError, ProjectStore


def spot(x, y, z=0.0, **more):
    return {"at": [x, y, z]} | more


PATH = {"spots": [spot(0, 0), spot(1, 0), spot(1, 1)]}


def row(n=1, kind="path", shape=PATH, **more):
    return {
        "id": f"shp-{n:06d}",
        "reconstruction": "rec-abc",
        "frame": "model",
        "kind": kind,
        "name": f"Path {n}",
        "visible": True,
        "shape": shape,
        "result": None,
        "source": {"on": "mesh_dense", "file": "mesh_dense.glb", "bytes": 10, "sha256": "0" * 64},
        "created_at": "2027-01-01T00:00:00Z",
    } | more


@pytest.mark.parametrize(
    "kind,shape",
    [
        ("path", PATH),
        ("height", {"point": spot(0, 0, 1), "plane": [spot(0, 0), spot(1, 0), spot(0, 1)]}),
        ("height", {"point": spot(0, 0, 1), "below": spot(0, 0)}),
        ("angle", {"plane": [spot(0, 0), spot(1, 0), spot(0, 1)]}),
        ("area", {"corners": [spot(0, 0, pixel=0.01, detail=None), spot(1, 0), spot(0, 1)]}),
        ("volume", {"corners": [spot(0, 0), spot(1, 0), spot(0, 1)]}),
        ("section", {"ends": [spot(0, 0), spot(1, 0)]}),
        ("section", {"ends": [spot(0, 0), spot(1, 0)], "between": [spot(0, 0), spot(1, 0)]}),
    ],
)
def test_the_shapes_of_each_kind_are_taken(kind, shape):
    found = shapes.check_shape(kind, shape)
    json.dumps(found, allow_nan=False)
    assert set(found) == set(shape)


@pytest.mark.parametrize(
    "kind,shape",
    [
        ("spline", PATH),
        ("path", {}),
        ("path", {"spots": [spot(0, 0)]}),
        ("path", {"spots": [spot(0, 0)] * 201}),
        ("path", {"spots": [spot(0, 0), spot(math.nan, 0)]}),
        ("path", {"spots": [spot(0, 0), spot(math.inf, 0)]}),
        ("path", {"spots": [spot(0, 0), spot(1e8, 0)]}),
        ("path", {"spots": [spot(0, 0), {"at": [1, 0]}]}),
        ("path", {"spots": [spot(0, 0), spot(1, 0, pixel=-1)]}),
        ("path", {"spots": [spot(0, 0), spot(1, 0, colour="red")]}),
        ("path", {"spots": [spot(0, 0), spot(1, 0)], "extra": 1}),
        ("height", {"point": spot(0, 0)}),
        ("height", {"point": spot(0, 0), "below": spot(0, 0), "plane": [spot(0, 0)] * 3}),
        ("angle", {"plane": [spot(0, 0)] * 51}),
        (
            "angle",
            {"plane": [spot(0, 0)] * 3, "other": [spot(0, 0)] * 3, "floor": [spot(0, 0)] * 3},
        ),
        ("area", {"corners": [spot(0, 0)] * 2}),
        ("section", {"ends": [spot(0, 0)]}),
        ("path", "nonsense"),
    ],
)
def test_a_shape_outside_its_bounds_is_refused(kind, shape):
    with pytest.raises(ValueError):
        shapes.check_shape(kind, shape)


def meta_of(project):
    return json.loads((project.recce_dir / "project.json").read_text())


def tables(project):
    with project.db() as conn:
        return {r[0] for r in conn.execute("select name from sqlite_master where type='table'")}


def test_a_project_without_a_shape_is_as_an_older_studio_left_it(tmp_path):
    project = ProjectStore(tmp_path).create("Old")
    assert shapes.listed(project) == [] and "shapes" not in tables(project)
    assert meta_of(project)["project"] == st.BASE_SCHEMA == 5


def test_an_older_studio_refuses_a_project_only_while_it_holds_a_shape(tmp_path, monkeypatch):
    made = ProjectStore(tmp_path).create("Box")

    def open_with_old_code():
        monkeypatch.setattr(st, "PROJECT_SCHEMA", st.BASE_SCHEMA)
        st._migrated.clear()
        try:
            return ProjectStore(tmp_path).get(made.id)
        finally:
            monkeypatch.setattr(st, "PROJECT_SCHEMA", 6)

    open_with_old_code()
    shapes.add(made, row())
    assert meta_of(made)["project"] == st.PROJECT_SCHEMA == 6
    with pytest.raises(DamagedProjectError, match="newer Recce"):
        open_with_old_code()
    st._migrated.clear()
    assert shapes.listed(ProjectStore(tmp_path).get(made.id))[0]["shape"] == PATH
    assert shapes.delete(made, "shp-000001") is True
    assert meta_of(made)["project"] == 5 and "shapes" not in tables(made)
    open_with_old_code()
    assert shapes.delete(made, "shp-000001") is False


def test_rename_hide_and_results(tmp_path):
    project = ProjectStore(tmp_path).create("Box")
    shapes.add(project, row())
    shapes.edit(project, "shp-000001", "Wall", False)
    shapes.set_result(project, "shp-000001", {"state": "done", "key": "k", "found": {}})
    got = shapes.get(project, "shp-000001")
    assert got["name"] == "Wall" and got["visible"] is False and got["result"]["key"] == "k"
    assert shapes.get(project, "shp-nope") is None


def test_a_project_holds_so_many_and_no_result_beyond_its_size(tmp_path, monkeypatch):
    project = ProjectStore(tmp_path).create("Box")
    monkeypatch.setattr(shapes, "MOST_SHAPES", 2)
    shapes.add(project, row(1))
    shapes.add(project, row(2))
    with pytest.raises(shapes.TooManyError):
        shapes.add(project, row(3))
    with pytest.raises(ValueError):
        shapes.set_result(project, "shp-000001", {"found": "x" * (2 << 20)})


def export_of(tmp_path, project, spoil=None):
    if spoil:
        with project.db() as conn:
            spoil(conn)
    out = tmp_path / f"{project.id}.zip"
    ProjectStore(tmp_path / "a").export(project.id, out)
    return out


def test_a_shape_goes_through_export_and_import(tmp_path):
    project = ProjectStore(tmp_path / "a").create("Box")
    shapes.add(project, row())
    friend = ProjectStore(tmp_path / "b")
    got = friend.import_archive(export_of(tmp_path, project))
    assert shapes.listed(got)[0]["shape"] == PATH
    assert meta_of(got)["project"] == 6


@pytest.mark.parametrize(
    "spoil",
    [
        "update shapes set kind = 'spline'",
        "update shapes set name = printf('%.200c', 'x')",
        'update shapes set shape = \'{"spots": [{"at": [0, 0, 1e999]}]}\'',
        "update shapes set shape = 'no json'",
        "update shapes set shape = printf('%.70000c', ' ')",
        "update shapes set result = printf('%.2000000c', ' ')",
        "update shapes set result = '[1]'",
        "update shapes set source = '[1]'",
        "update shapes set id = '../x'",
        "update shapes set reconstruction = '..'",
        "update shapes set visible = 'yes'",
        "alter table shapes add column extra text",
    ],
)
def test_an_archive_with_a_shape_that_is_none_is_refused(tmp_path, spoil):
    project = ProjectStore(tmp_path / "a").create("Box")
    shapes.add(project, row())
    out = export_of(tmp_path, project, lambda conn: conn.execute(spoil))
    with pytest.raises(ProjectError, match="the archive is refused"):
        ProjectStore(tmp_path / "b").import_archive(out)
