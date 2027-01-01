"""The routes of measured shapes, and the one table of everything measured (ADR-0054).

The Studio's owner adds and changes; a paired phone reads figures and sentences; a share and an
agent get nothing."""

from __future__ import annotations

import csv
import io
from collections.abc import Callable
from functools import partial
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from recon.project import Project, measure, new_id, shapes
from recon.project.store import now_iso
from recon.service import shape_figures, shape_words
from recon.service.measure_api import Scales, _clean
from recon.service.shape_jobs import Work
from recon.shapes import RefusedError
from recon.shapes.figure import rounded

COLUMNS = (
    "name",
    "kind",
    "value",
    "unit",
    "plus_minus",
    "range_low",
    "range_high",
    "size_rests_on",
    "notes",
)
_PHONE = ("id", "kind", "name", "visible", "created_at", "current", "state", "reason", "figures")
_PHONE += ("notes", "covers", "size_from")
_ROW_NAMES = {
    ("area", "surface"): "area",
    ("area", "seen_from_above"): "area seen from above",
    ("volume", "above"): "volume above",
    ("volume", "below"): "volume below",
    ("section", "width"): "section width",
    ("section", "height"): "section height",
    ("section", "along"): "section length along",
    ("section", "level"): "section level distance",
}


class _Strict(BaseModel):
    model_config = {"extra": "forbid"}


class ShapeBody(_Strict):
    reconstruction: str = Field(max_length=64)
    # The product the spots were clicked on.
    on: Literal["mesh_dense", "mesh_textured", "mesh", "points", "splat", "rough"]
    kind: Literal["path", "height", "angle", "area", "volume", "section"]
    name: str | None = Field(None, max_length=shapes.MOST_NAME)
    shape: dict


class ShapeEdit(_Strict):
    name: str | None = Field(None, max_length=shapes.MOST_NAME)
    visible: bool | None = None


def _refused(code: str, status: int = 422, text: str | None = None) -> HTTPException:
    detail = shape_words.reason(code)
    if text:
        detail["text"] = text
    return HTTPException(status, detail)


class Reader:
    """The shapes of one project as they are shown now."""

    def __init__(self, project: Project, scales: Scales, work: Work) -> None:
        self.project, self.scales, self.work = project, scales, work
        latest = project.latest_reconstruction("full", status="done")
        self.latest = latest.name if latest else None
        self._scales: dict[tuple[str, bool], dict] = {}
        self._looked: dict[tuple[str, str], tuple] = {}

    def scale(self, rec: str, serve: bool) -> dict:
        if (rec, serve) not in self._scales:
            self._scales[rec, serve] = self.scales.effective(rec, serve)
        return self._scales[rec, serve]

    def look(self, project: Project, rec: str, on: str) -> tuple:
        """The pass's mesh and level, read once however many shapes are on it."""
        if (rec, on) not in self._looked:
            try:
                self._looked[rec, on] = (shape_figures.looked(project, rec, on), None)
            except shape_figures.NoFigureError as exc:
                self._looked[rec, on] = (None, exc)
        found, refused = self._looked[rec, on]
        if refused:
            raise refused
        return found

    def shown(self, row: dict, start: bool, answering: bool = True) -> shape_figures.Shown:
        current = row["reconstruction"] == self.latest
        scale = partial(self.scale, row["reconstruction"])
        return shape_figures.shown(
            self.project, row, scale, self.work, current, start, self.look, answering
        )

    def out(self, row: dict, owner: bool) -> dict:
        said = self.shown(row, start=owner)
        out = {
            **{k: row[k] for k in ("id", "reconstruction", "kind", "name", "visible")},
            "frame": shape_figures.frame_of(
                self.project, row["reconstruction"], str(row["source"].get("on"))
            ),
            "created_at": row["created_at"],
            "current": row["reconstruction"] == self.latest,
            "on": row["source"].get("on"),
            "shape": row["shape"],
            "source": said.source,
            "state": said.state,
            "reason": said.reason,
            "figures": said.figures,
            "notes": said.notes,
            "covers": said.covers,
            "size_from": said.size_from,
        }
        return out if owner else {k: out[k] for k in _PHONE}


def _cell(text: str) -> str:
    """Text a spreadsheet does not take for a formula."""
    return f"'{text}" if text.lstrip()[:1] in ("=", "+", "-", "@") or text[:1] in "\t\r" else text


def _distance_rows(reader: Reader, rec: str | None) -> list[dict]:
    effective: dict[str, dict] = {}
    out = []
    for stored in measure.measurements(reader.project):
        if rec is not None and stored["reconstruction"] != rec:
            continue
        row = reader.scales.measurement_row(stored, effective)
        if row["length_m"] is None:
            value, _ = rounded(row["length_units"], None)
            unit, plus, rests = "u", None, shape_words.NO_SIZE
        else:
            sigma = row["uncertainty_m"]
            value, plus = rounded(row["length_m"], None if sigma is None else 2 * sigma)
            unit, rests = "m", effective[stored["reconstruction"]]["statement"]
        notes = [] if stored["reconstruction"] == reader.latest else [shape_words.EARLIER]
        out.append(
            {"name": stored["name"], "kind": "distance", "value": value, "unit": unit}
            | {"plus_minus": plus, "size_rests_on": rests, "notes": " ".join(notes)}
        )
    return out


def _shape_rows(reader: Reader, rec: str | None) -> list[dict]:
    out = []
    for stored in shapes.listed(reader.project):
        if rec is not None and stored["reconstruction"] != rec:
            continue
        said = reader.shown(stored, start=False)
        notes = [n["text"] for n in said.notes]
        notes += [said.reason["text"]] if said.reason else []
        notes += [said.covers] if said.covers else []
        notes += [] if stored["reconstruction"] == reader.latest else [shape_words.EARLIER]
        common = {"name": stored["name"], "size_rests_on": said.size_from, "notes": " ".join(notes)}
        if not said.figures:
            out.append(common | {"kind": stored["kind"]})
        for f in said.figures:
            low, high = f["range"] or (None, None)
            out.append(
                common
                | {"kind": _ROW_NAMES.get((stored["kind"], f["figure"]), stored["kind"])}
                | {"value": f["value"], "unit": f["unit"], "plus_minus": f["plus_minus"]}
                | {"range_low": low, "range_high": high}
            )
    return out


def table(reader: Reader, rec: str | None = None) -> str:
    """Every distance and shape, or those of one pass, as CSV."""
    out = io.StringIO()
    writer = csv.DictWriter(out, COLUMNS, lineterminator="\n")
    writer.writeheader()
    for row in _distance_rows(reader, rec) + _shape_rows(reader, rec):
        writer.writerow({k: _cell(v) if isinstance(v, str) else v for k, v in row.items()})
    return out.getvalue()


def add_routes(  # noqa: C901 - a route table in one closure
    router: APIRouter,
    project_of: Callable[[str], Project],
    runtime: Callable[[Project], object],
    owner: list,
    phone_of: Callable[[Request], str | None],
    work: Work,
) -> Callable[[Project], Reader]:
    def reader(project_id: str) -> Reader:
        return of(project_of(project_id))

    def of(project: Project) -> Reader:
        project.layout.require("results")
        return Reader(project, Scales(project, runtime(project).snapshot), work)

    def row_of(found: Reader, sid: str) -> dict:
        row = shapes.get(found.project, sid)
        if row is None:
            raise HTTPException(404, "no such shape")
        return row

    @router.get("/projects/{project_id}/shapes")
    def shape_list(request: Request, project_id: str) -> dict:
        found = reader(project_id)
        mine = phone_of(request) is None
        return {
            "shapes": [found.out(r, mine) for r in shapes.listed(found.project)],
            "current": found.latest,
        }

    @router.post("/projects/{project_id}/shapes", status_code=201, dependencies=owner)
    def shape_add(project_id: str, body: ShapeBody) -> dict:
        found = reader(project_id)
        project = found.project
        rec = body.reconstruction
        if not found.scales.known(rec):
            raise HTTPException(404, "no such reconstruction")
        try:
            source = shape_figures.source_of(project, rec, body.on)
            if rec != found.latest:
                raise shape_figures.NoFigureError("earlier_pass", 409)
            try:
                shape = shapes.check_shape(body.kind, body.shape)
            except ValueError as exc:
                raise shape_figures.NoFigureError("bad_shape") from exc
            made = shape_figures.plan(body.kind, shape, shape_figures.level_of(project, source))
            if body.kind in shapes.HEAVY:
                shape_figures.precheck(made)
            else:
                shape_figures.computed_now(source, made)
        except shape_figures.NoFigureError as exc:
            raise _refused(exc.code, exc.status) from exc
        except RefusedError as exc:
            raise _refused(exc.code) from exc
        names = {s["name"] for s in shapes.listed(project)}
        n = 1
        while f"{body.kind.capitalize()} {n}" in names:
            n += 1
        row = {
            "id": new_id("shp"),
            "reconstruction": rec,
            "frame": found.scales.base(rec)[2],
            "kind": body.kind,
            "name": _clean(body.name or "") or f"{body.kind.capitalize()} {n}",
            "visible": True,
            "shape": shape,
            "result": None,
            "source": source.identity(),
            "created_at": now_iso(),
        }
        try:
            shapes.add(project, row)
        except shapes.TooManyError as exc:
            raise _refused("too_many", 409) from exc
        project.log(f"measured a {body.kind}: {row['name']}")
        return found.out(row_of(found, row["id"]), True)

    @router.patch("/projects/{project_id}/shapes/{sid}", dependencies=owner)
    def shape_edit(project_id: str, sid: str, body: ShapeEdit) -> dict:
        found = reader(project_id)
        row_of(found, sid)
        name = None if body.name is None else _clean(body.name)
        if name == "":
            raise HTTPException(422, "a shape's name is not empty")
        shapes.edit(found.project, sid, name, body.visible)
        return found.out(row_of(found, sid), True)

    @router.delete("/projects/{project_id}/shapes/{sid}", dependencies=owner)
    def shape_delete(project_id: str, sid: str) -> dict:
        project = project_of(project_id)
        work.cancel(project, sid)
        if not shapes.delete(project, sid):
            raise HTTPException(404, "no such shape")
        return {"deleted": sid}

    @router.post("/projects/{project_id}/shapes/{sid}/cancel", dependencies=owner)
    def shape_cancel(project_id: str, sid: str) -> dict:
        found = reader(project_id)
        row_of(found, sid)
        work.cancel(found.project, sid)
        return found.out(row_of(found, sid), True)

    @router.post("/projects/{project_id}/shapes/{sid}/retry", dependencies=owner)
    def shape_retry(project_id: str, sid: str) -> dict:
        found = reader(project_id)
        row = row_of(found, sid)
        if row["reconstruction"] != found.latest:
            raise _refused("earlier_pass", 409)
        if row["kind"] in shapes.HEAVY and not work.working(found.project, sid):
            shapes.set_result(found.project, sid, None)
        return found.out(row_of(found, sid), True)

    @router.get("/projects/{project_id}/shapes/{sid}/outline", dependencies=owner)
    def shape_outline(project_id: str, sid: str) -> dict:
        """What is drawn of a shape worked out from the mesh."""
        found = reader(project_id)
        row = row_of(found, sid)
        said = found.shown(row, start=True, answering=False)
        out = {"id": sid, "kind": row["kind"], "state": said.state}
        out |= {"polylines": None, "surface": None, "capped": False}
        if said.state == "done" and row["kind"] == "section":
            lines, closed = said.found["polylines"], said.found["closed"]
            out["polylines"] = [
                {"points": p, "closed": c} for p, c in zip(lines, closed, strict=True)
            ]
            out["capped"] = bool(said.found.get("capped"))
        elif said.state == "done" and row["kind"] in ("area", "volume"):
            out["surface"] = said.found["drawn"]
        return out

    @router.get("/projects/{project_id}/measurements.csv", dependencies=owner)
    def measurement_table(project_id: str) -> Response:
        found = reader(project_id)
        headers = {"Content-Disposition": 'attachment; filename="measurements.csv"'}
        return Response(table(found), media_type="text/csv; charset=utf-8", headers=headers)

    return of
