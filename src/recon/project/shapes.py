"""Shapes measured on a model, in a project's catalog (ADR-0054): the spots clicked, and what was
worked out of them in model units. The size is applied when a shape is read, never stored.

The table is made with the first shape and dropped with the last, and the project's schema number
says so: an older Studio refuses a project only while it holds a shape.
"""

from __future__ import annotations

import json
import math
import re
import threading
from typing import TYPE_CHECKING, Any

from recon.project import measure
from recon.safe import safe_name

if TYPE_CHECKING:
    import sqlite3

    from recon.project.store import Project

KINDS = ("path", "height", "angle", "area", "volume", "section")
# Those worked out from the mesh, in a child process.
HEAVY = ("area", "volume", "section")
# The products spots may be clicked on.
ON = ("mesh_dense", "mesh_textured", "mesh")
MOST_SHAPES = 200
MOST_NAME = 100
MOST_SHAPE_BYTES = 65_536
MOST_RESULT_BYTES = 1 << 20
MOST_SOURCE_BYTES = 4096

# kind -> role -> (fewest, most) spots; None: one spot and no list.
_ROLES: dict[str, dict[str, tuple[int, int] | None]] = {
    "path": {"spots": (2, 200)},
    "height": {"point": None, "plane": (3, 50), "below": None, "floor": (3, 50)},
    "angle": {"plane": (3, 50), "other": (3, 50), "floor": (3, 50)},
    "area": {"corners": (3, 200), "floor": (3, 50)},
    "volume": {"corners": (3, 200)},
    "section": {"ends": (2, 2), "between": (2, 2)},
}
_NEEDED = {
    "path": {"spots"},
    "height": {"point"},
    "angle": {"plane"},
    "area": {"corners"},
    "volume": {"corners"},
    "section": {"ends"},
}
_NOT_BOTH = {"height": [("plane", "below"), ("plane", "floor")], "angle": [("other", "floor")]}

COLUMNS = (
    "id",
    "reconstruction",
    "frame",
    "kind",
    "name",
    "visible",
    "shape",
    "result",
    "source",
    "created_at",
)
_SCHEMA = """
create table if not exists shapes (
  id text primary key, reconstruction text not null, frame text, kind text not null,
  name text not null, visible integer not null default 1, shape text not null, result text,
  source text not null, created_at text not null
)
"""
_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
_lock = threading.RLock()


class TooManyError(ValueError):
    pass


def _spot(value: object) -> dict:
    if not isinstance(value, dict) or not {"at"} <= set(value) <= {"at", "pixel", "detail"}:
        raise ValueError("a spot is its place, with what a pixel covered and the triangle's edge")
    out: dict[str, Any] = {"at": measure.point(value["at"], "a spot")}
    for key in ("pixel", "detail"):
        found = value.get(key)
        if found is None:
            continue
        if type(found) not in (int, float) or not 0 <= found <= measure.MOST_COORDINATE:
            raise ValueError(f"a spot's {key} is not a size")
        out[key] = float(found)
    return out


def check_shape(kind: object, shape: object) -> dict:
    """The shape as it is stored, or ValueError."""
    if kind not in KINDS or not isinstance(shape, dict):
        raise ValueError("not a shape of a known kind")
    roles = _ROLES[kind]
    if not _NEEDED[kind] <= set(shape) <= set(roles):
        raise ValueError(f"a {kind} is given by other spots")
    if kind == "height" and not ({"plane", "below"} & set(shape)):
        raise ValueError("a height is above a plane or above a spot")
    if any(a in shape and b in shape for a, b in _NOT_BOTH.get(kind, ())):
        raise ValueError(f"a {kind} is given by one of these, not both")
    out: dict[str, Any] = {}
    for role, value in shape.items():
        bounds = roles[role]
        if bounds is None:
            out[role] = _spot(value)
        elif not isinstance(value, list) or not bounds[0] <= len(value) <= bounds[1]:
            raise ValueError(f"{role} takes {bounds[0]} to {bounds[1]} spots")
        else:
            out[role] = [_spot(v) for v in value]
    if len(json.dumps(out)) > MOST_SHAPE_BYTES:
        raise ValueError("the shape is too large")
    return out


def _text(value: object, what: str, most: int) -> str:
    if not isinstance(value, str) or len(value) > most:
        raise ValueError(f"{what} is text of at most {most} characters")
    return value


def _object(value: object, what: str, most: int) -> dict:
    text = _text(value, what, most)
    found = json.loads(text)
    if not isinstance(found, dict):
        raise ValueError(f"{what} is not an object")
    _finite(found)
    return found


def _finite(value: object) -> None:
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("a number is not finite")
    for item in value.values() if isinstance(value, dict) else value if type(value) is list else ():
        _finite(item)


def check_row(row: dict) -> None:
    """A row of a catalog that came from elsewhere, or ValueError."""
    if set(row) != set(COLUMNS):
        raise ValueError("not the columns of a shape")
    if not isinstance(row["id"], str) or not _ID.fullmatch(row["id"]):
        raise ValueError("a shape's id is not one")
    safe_name(row["reconstruction"], what="a shape's reconstruction id")
    if row["frame"] is not None:
        _text(row["frame"], "a shape's frame", 64)
    _text(row["name"], "a shape's name", MOST_NAME)
    _text(row["created_at"], "a shape's time", 40)
    if row["visible"] not in (0, 1):
        raise ValueError("a shape is shown or not")
    check_shape(row["kind"], _object(row["shape"], "a shape", MOST_SHAPE_BYTES))
    _object(row["source"], "a shape's source", MOST_SOURCE_BYTES)
    if row["result"] is not None:
        _object(row["result"], "a shape's result", MOST_RESULT_BYTES)


def _has_table(conn: sqlite3.Connection) -> bool:
    sql = "select 1 from sqlite_master where type = 'table' and name = 'shapes'"
    return conn.execute(sql).fetchone() is not None


def held(project: Project) -> bool:
    with project.db() as conn:
        return _has_table(conn) and conn.execute("select 1 from shapes").fetchone() is not None


def _row(found: sqlite3.Row) -> dict:
    out = dict(found)
    for key in ("shape", "source", "result"):
        out[key] = None if out[key] is None else json.loads(out[key])
    out["visible"] = bool(out["visible"])
    return out


def listed(project: Project) -> list[dict]:
    with project.db() as conn:
        if not _has_table(conn):
            return []
        return [_row(r) for r in conn.execute("select * from shapes order by rowid")]


def get(project: Project, sid: str) -> dict | None:
    with project.db() as conn:
        if not _has_table(conn):
            return None
        found = conn.execute("select * from shapes where id = ?", (sid,)).fetchone()
    return None if found is None else _row(found)


def _stored(row: dict) -> dict:
    return row | {
        "visible": int(row["visible"]),
        "shape": json.dumps(row["shape"], allow_nan=False),
        "result": None if row["result"] is None else json.dumps(row["result"], allow_nan=False),
        "source": json.dumps(row["source"], allow_nan=False),
    }


def add(project: Project, row: dict) -> None:
    stored = _stored(row)
    check_row(stored)
    with _lock:
        if len(listed(project)) >= MOST_SHAPES:
            raise TooManyError("this project holds as many shapes as it can")
        # First, so that a Studio stopped in between never leaves shapes an older one can open.
        project.set_schema(holds_shapes=True)
        with project.db(durable_commit=True) as conn:
            conn.execute(_SCHEMA)
            conn.execute(
                f"insert into shapes ({', '.join(COLUMNS)})"  # noqa: S608 - names from here
                f" values ({', '.join('?' * len(COLUMNS))})",
                tuple(stored[c] for c in COLUMNS),
            )


def edit(project: Project, sid: str, name: str | None, visible: bool | None) -> None:
    with project.db() as conn:
        if _has_table(conn):
            conn.execute(
                "update shapes set name = coalesce(?, name), visible = coalesce(?, visible)"
                " where id = ?",
                (name, None if visible is None else int(visible), sid),
            )


def set_result(project: Project, sid: str, result: dict | None, source: dict | None = None) -> None:
    text = None if result is None else json.dumps(result, allow_nan=False)
    if text is not None and len(text) > MOST_RESULT_BYTES:
        raise ValueError("the result is too large")
    of = None if source is None else json.dumps(source, allow_nan=False)
    with project.db() as conn:
        if _has_table(conn):  # not made anew for a shape deleted meanwhile
            conn.execute(
                "update shapes set result = ?, source = coalesce(?, source) where id = ?",
                (text, of, sid),
            )


def delete(project: Project, sid: str) -> bool:
    with _lock:
        with project.db() as conn:
            if not _has_table(conn):
                return False
            if not conn.execute("delete from shapes where id = ?", (sid,)).rowcount:
                return False
            empty = conn.execute("select 1 from shapes").fetchone() is None
            if empty:
                conn.execute("drop table shapes")
        if empty:
            project.set_schema(holds_shapes=False)
    return True
