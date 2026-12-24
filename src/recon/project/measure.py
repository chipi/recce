"""Measurements and scale references in a project's catalog.

Points are in the frame of the reconstruction they were picked on, so each row names it. A full
pass is named by its reconstruction folder. A preview at the phone's poses is named `preview`:
its frame is the phone's, whichever session folder the preview happens to be in.
"""

from __future__ import annotations

import json
import math
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from recon.project.store import Project

PREVIEW = "preview"
MOST_MEASUREMENTS = 2000
MOST_REFERENCES = 100
MOST_COORDINATE = 1e7
# Ends closer than this are one point, and nothing is measured.
LEAST_LENGTH = 1e-9
TRUSTS = ("model", "reference")

SCHEMA = """
create table if not exists measurements (
  id text primary key, reconstruction text not null, frame text, a text not null, b text not null,
  name text not null, visible integer not null default 1, pixel real, detail real,
  created_at text not null
);
create table if not exists scale_references (
  id text primary key, reconstruction text not null, frame text, a text not null, b text not null,
  distance_m real not null, sigma_m real not null, typed text, note text, pixel real,
  detail real, created_at text not null
);
create table if not exists scale_trust (
  reconstruction text primary key, trust text not null
);
"""


def point(value: object, what: str = "a point") -> list[float]:
    """Three finite coordinates within bounds, or ValueError."""
    if (
        not isinstance(value, list)
        or len(value) != 3
        or any(type(v) not in (int, float) for v in value)
        or any(not math.isfinite(v) or abs(v) > MOST_COORDINATE for v in value)
    ):
        raise ValueError(f"{what} is three coordinates")
    return [float(v) for v in value]


def length(a: list[float], b: list[float]) -> float:
    return math.dist(a, b)


def _row(row: Any) -> dict:
    out = dict(row)
    out["a"], out["b"] = json.loads(out["a"]), json.loads(out["b"])
    if "visible" in out:
        out["visible"] = bool(out["visible"])
    return out


def _rows(project: Project, table: str, rec: str | None = None) -> list[dict]:
    where, args = ("", ()) if rec is None else (" where reconstruction = ?", (rec,))
    with project.db() as conn:
        sql = f"select * from {table}{where} order by rowid"  # noqa: S608 - a name from here
        return [_row(r) for r in conn.execute(sql, args)]


def measurements(project: Project) -> list[dict]:
    return _rows(project, "measurements")


def measurement(project: Project, mid: str) -> dict | None:
    with project.db() as conn:
        row = conn.execute("select * from measurements where id = ?", (mid,)).fetchone()
    return None if row is None else _row(row)


def references(project: Project, rec: str | None = None) -> list[dict]:
    return _rows(project, "scale_references", rec)


def _insert(project: Project, table: str, row: dict) -> None:
    columns = ", ".join(row)
    marks = ", ".join("?" * len(row))
    with project.db() as conn:
        conn.execute(
            f"insert into {table} ({columns}) values ({marks})",  # noqa: S608 - names from here
            tuple(row.values()),
        )


def add_measurement(project: Project, row: dict) -> None:
    _insert(project, "measurements", row | {"a": json.dumps(row["a"]), "b": json.dumps(row["b"])})


def next_name(project: Project) -> str:
    names = {m["name"] for m in measurements(project)}
    n = 1
    while f"Measurement {n}" in names:
        n += 1
    return f"Measurement {n}"


def edit_measurement(project: Project, mid: str, name: str | None, visible: bool | None) -> None:
    with project.db() as conn:
        conn.execute(
            "update measurements set name = coalesce(?, name), visible = coalesce(?, visible)"
            " where id = ?",
            (name, None if visible is None else int(visible), mid),
        )


def delete_measurement(project: Project, mid: str) -> bool:
    with project.db() as conn:
        return conn.execute("delete from measurements where id = ?", (mid,)).rowcount > 0


def set_reference(project: Project, row: dict) -> str:
    """Adds a reference; the same two points again correct what was typed for them."""
    a, b = json.dumps(row["a"]), json.dumps(row["b"])
    with project.db() as conn:
        found = conn.execute(
            "select id from scale_references where reconstruction = ?"
            " and ((a = ? and b = ?) or (a = ? and b = ?))",
            (row["reconstruction"], a, b, b, a),
        ).fetchone()
        if found:
            conn.execute("delete from scale_references where id = ?", (found["id"],))
    rid = found["id"] if found else row["id"]
    _insert(project, "scale_references", row | {"id": rid, "a": a, "b": b})
    return rid


def delete_reference(project: Project, rid: str) -> bool:
    with project.db() as conn:
        return conn.execute("delete from scale_references where id = ?", (rid,)).rowcount > 0


def trust(project: Project, rec: str) -> str:
    with project.db() as conn:
        row = conn.execute(
            "select trust from scale_trust where reconstruction = ?", (rec,)
        ).fetchone()
    return row["trust"] if row else "model"


def set_trust(project: Project, rec: str, choice: str) -> None:
    with project.db() as conn:
        conn.execute(
            "insert into scale_trust (reconstruction, trust) values (?, ?)"
            " on conflict (reconstruction) do update set trust = excluded.trust",
            (rec, choice),
        )
