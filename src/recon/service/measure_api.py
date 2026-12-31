"""Measurements, and the one answer to what size a model is (recon.project.scale).

The reconstruction's files and datasheet are never rewritten: a distance the person gave changes
what the Studio shows, and `GET /projects/{id}/scale` is where every surface reads it."""

from __future__ import annotations

import json
import logging
import math
from collections.abc import Callable
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from recon import gps as gps_words
from recon.project import Project, measure, new_id, scale
from recon.project.store import now_iso
from recon.ruler import lengths
from recon.safe import UnsafeNameError, resolve_within, safe_name
from recon.service import bar_marks, bar_sizes, check_points, pass_record
from recon.service.runtime import ProjectRuntime

log = logging.getLogger("recon.service")

MOST_NAME = 100
MOST_NOTE = 500
_Coordinate = Field(ge=-measure.MOST_COORDINATE, le=measure.MOST_COORDINATE, allow_inf_nan=False)
_Point = Field(min_length=3, max_length=3)


class _Strict(BaseModel):
    model_config = {"extra": "forbid"}


class _Ends(_Strict):
    reconstruction: str = Field(max_length=64)
    a: list[float] = _Point
    b: list[float] = _Point
    # What a screen pixel covered at the points, and the picked triangles' edge, in model units.
    pixel: float | None = Field(None, ge=0, le=measure.MOST_COORDINATE, allow_inf_nan=False)
    detail: float | None = Field(None, ge=0, le=measure.MOST_COORDINATE, allow_inf_nan=False)


class MeasurementBody(_Ends):
    name: str | None = Field(None, max_length=MOST_NAME)


class MeasurementEdit(_Strict):
    name: str | None = Field(None, max_length=MOST_NAME)
    visible: bool | None = None


class ReferenceBody(_Ends):
    # Either a number of metres, or what was typed and its unit.
    distance_m: float | None = Field(None, gt=0, le=1e6, allow_inf_nan=False)
    distance: str | None = Field(None, max_length=20)
    unit: Literal["mm", "cm", "m", "in", "ft"] | None = None
    # How good the person says the distance is, in `unit` (metres with `distance_m`).
    sigma: float | None = Field(None, gt=0, le=1e9, allow_inf_nan=False)
    note: str | None = Field(None, max_length=MOST_NOTE)


class TrustBody(_Strict):
    reconstruction: str = Field(max_length=64)
    trust: Literal["model", "reference"]


def _clean(text: str) -> str:
    return "".join(c if c.isprintable() else " " for c in text).strip()


def _ends(body: _Ends) -> tuple[list[float], list[float]]:
    for p in (body.a, body.b):
        if any(abs(v) > measure.MOST_COORDINATE or v != v for v in p):
            raise HTTPException(422, "a point is three coordinates")
    if not measure.length(body.a, body.b) > measure.LEAST_LENGTH:
        raise HTTPException(422, "the two points are the same")
    return body.a, body.b


def _json(path) -> dict:
    try:
        found = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def _sheet_scale(sheet: dict) -> tuple[str, float | None]:
    """A datasheet's scale state, and its own relative uncertainty where it states one."""
    found = sheet.get("scale") if isinstance(sheet.get("scale"), dict) else {}
    markers = found.get("markers") if isinstance(found.get("markers"), dict) else {}
    check = markers.get("check")
    gps = found.get("gps") if isinstance(found.get("gps"), dict) else {}
    if not markers and found.get("state") == "metric-from-priors":
        check = gps.get("uncertainty_rel")
    usable = isinstance(check, int | float) and 0 <= check < 1
    return str(found.get("state") or "arbitrary"), float(check) if usable else None


# The datasheet stage's limit for a model from photographs alone says the size is unknown; once a
# person has given it, that half of the sentence is no longer so.
_UNSIZED = "the size is unknown until a known distance or a marker sets it, and "


_UNCHECKED = "No accuracy check: no reference or check points were given."


def sized_limits(limits: object) -> list[str]:
    """The limits of a model sized by a person's distances: a reference has been given."""
    if not isinstance(limits, list):
        return []
    return [str(text).replace(_UNSIZED, "") for text in limits if text != _UNCHECKED]


# What a full pass's datasheet says about photographs to take, which "Before the next pass" says
# (recon.next_pass): sentence as stored -> what stays of it.
_TAKING = {
    " These photographs all look the same way: add photographs tilted 20 to 30 degrees.": (
        " These photographs all look the same way."
    ),
    " Add photographs tilted 20 to 30 degrees.": "",
    " Add photographs that look at the subject from other angles.": "",
}


def told_once(limits: object) -> list[str]:
    """A full pass's limits without their advice on what to photograph."""
    if not isinstance(limits, list):
        return []
    out = []
    for text in map(str, limits):
        for said, kept in _TAKING.items():
            text = text.replace(said, kept)
        out.append(text)
    return out


def presented(sheet: dict, found: dict) -> dict:
    """A datasheet as the Studio shows it: the scale in force over the file's `scale`, the file's
    own kept as `scale.model`. `found` is `Scales.effective` of the sheet's reconstruction."""
    own = sheet.get("scale") if isinstance(sheet.get("scale"), dict) else {}
    by_reference = found["state"] == "from-reference"
    by_points = found["state"] == "from-points"
    by_bars = found["state"] == "from-bars"
    scale_block = {
        **own,
        "source": "points"
        if by_points
        else "bars"
        if by_bars
        else "reference"
        if by_reference
        else "model",
        "factor": found["factor"],
        "uncertainty": found["uncertainty"],
        "model": own,
    }
    if found["references"] or found["bars"] or by_points:
        scale_block["statement"] = found["statement"]
    out = {**sheet, "scale": scale_block}
    if by_reference or by_bars or by_points:
        scale_block["state"] = found["state"]
        out["limits"] = sized_limits(sheet.get("limits"))
    if sheet.get("kind") == "full" and "limits" in out:
        out["limits"] = told_once(out["limits"])
    return out


class Scales:
    """The reconstructions of one project, their frames and their own scale."""

    def __init__(self, project: Project, snapshot: Callable[[], dict] | None = None) -> None:
        """`snapshot` is the live preview's; without it the last one kept on disk is read."""
        self.project = project
        self._take = snapshot or self._kept
        self._snapshot: dict | None = None
        self._base: dict[str, tuple[str, float | None, str | None]] = {}
        self._gps: set[str] = set()  # those of `_base` whose own size is the files' GPS
        self._said: dict[str, str] = {}  # what the datasheet of one of `_base` says of its size

    def _preview(self) -> dict:
        if self._snapshot is None:
            self._snapshot = self._take()
        return self._snapshot

    def _kept(self) -> dict:
        folder = self.project.latest_reconstruction("preview")
        return {} if folder is None else _json(folder / "preview.json")

    def current(self) -> dict:
        full = self.project.latest_reconstruction("full", status="done")
        if str(self._preview().get("scale_state", "")).startswith("metric"):
            preview = measure.PREVIEW
        else:
            folder = self.project.latest_reconstruction("preview")
            preview = folder.name if folder else None
        return {"full": full.name if full else None, "preview": preview}

    def shown(self) -> str:
        """The reconstruction a surface means when it names none."""
        found = self.current()
        return found["full"] or found["preview"] or measure.PREVIEW

    def known(self, rec: str) -> bool:
        if rec == measure.PREVIEW:
            return True
        with self.project.db() as conn:
            sql = "select 1 from reconstructions where id = ?"
            return conn.execute(sql, (rec,)).fetchone() is not None

    def base(self, rec: str) -> tuple[str, float | None, str | None]:
        """(scale state, its relative uncertainty, frame name) of a reconstruction by itself."""
        if rec not in self._base:
            self._base[rec] = self._read_base(rec)
        return self._base[rec]

    def _read_base(self, rec: str) -> tuple[str, float | None, str | None]:
        if rec == measure.PREVIEW:
            snap = self._preview()
            frame = (snap.get("frame") or {}).get("name")
            return str(snap.get("scale_state") or "arbitrary"), None, frame
        try:
            name = safe_name(rec, what="a reconstruction id")
            folder = resolve_within(self.project.layout.where("recce/reconstructions"), name)
        except UnsafeNameError:
            return "arbitrary", None, None
        sheet = _json(folder / "datasheet.json")
        state, relative = _sheet_scale(sheet)
        said = sheet.get("scale")
        if (
            isinstance(said, dict)
            and isinstance(said.get("gps"), dict)
            and said["gps"].get("usable")
        ):
            self._gps.add(rec)
            if words := gps_words.statement(said["gps"]):
                self._said[rec] = words
        elif state == "scaled-by-markers" and isinstance(said, dict) and said.get("statement"):
            self._said[rec] = str(said["statement"])
        frame = sheet.get("frame")
        if not isinstance(sheet.get("scale"), dict):
            snap = _json(folder / "preview.json")
            state = str(snap.get("scale_state") or "arbitrary")
            frame = frame or snap.get("frame")
        name = frame.get("name") if isinstance(frame, dict) else None
        return state, relative, str(name) if name else None

    def estimates(self, references: list[dict]) -> list[scale.Estimate]:
        return [
            scale.estimate(
                measure.length(r["a"], r["b"]),
                r["distance_m"],
                r["sigma_m"],
                r["pixel"],
                r["detail"],
            )
            for r in references
        ]

    def pass_scale(self, rec: str) -> float | None:
        """Metres a unit of the model by the pass alone, without control points and without a
        person's distances: what the points' size is compared with. None where it has none."""
        return 1.0 if scale.has_size(self.base(rec)[0]) else None

    def effective(self, rec: str, serve: bool = True) -> dict:
        """`serve` false where the answer's uncertainty goes to nobody."""
        state, relative, _ = self.base(rec)
        found = self.estimates(measure.references(self.project, rec))
        trust = measure.trust(self.project, rec)
        answer = scale.effective(
            state,
            relative,
            found,
            trust,
            gps=rec in self._gps,
            said=self._said.get(rec),
            points=check_points.points_scale(self.project, rec, serve),
            bars=bar_sizes.said_of(self.project, rec),
        )
        return {"reconstruction": rec, **answer}

    def answer(self, rec: str | None = None) -> dict:
        current = self.current()
        rec = rec or current["full"] or current["preview"] or measure.PREVIEW
        out = self.effective(rec) | {"current": current}
        # A distance given on a model that is no longer shown: the person is offered it again.
        earlier = [
            r
            for r in measure.references(self.project)
            if r["reconstruction"] not in (rec, *current.values())
        ]
        out["earlier"] = None
        if not out["references"] and earlier:
            last = earlier[-1]
            out["earlier"] = {
                "distance_m": last["distance_m"],
                "typed": last["typed"],
                "note": last["note"],
            }
        return out

    def known_lengths(self, rec: str) -> list[dict]:
        """Each length a person gave that takes part in `rec`, a bar's or a typed one, with what
        the size in force and what the others make of it (ADR-0052); those that disagree first.
        None where surveyed points size the model."""
        in_force = self.effective(rec, serve=False)
        if in_force["state"] == "from-points":
            return []
        found: list[tuple[dict, float, float, float]] = []  # said, metres, units, relative
        rows = measure.references(self.project, rec)
        for row, estimate in zip(rows, self.estimates(rows), strict=True):
            typed = row["typed"] or f"{row['distance_m']} m"
            said = {"kind": "length", "name": None, "said": typed}
            units = measure.length(row["a"], row["b"])
            said |= {"a": row["a"], "b": row["b"]}
            found.append((said, row["distance_m"], units, estimate.relative))
        found += self._bar_lengths(rec)
        others = lengths.by_the_others([item[1:] for item in found])
        factor = in_force["factor"]
        out = [
            said
            | {"given_m": metres, "model_m": None if factor is None else units * factor}
            | {"others_m": rest["others"], "disagrees": rest["disagrees"]}
            for (said, metres, units, _), rest in zip(found, others, strict=True)
        ]

        def apart(length: dict) -> float:
            rest = length["others_m"]
            return 0.0 if rest is None else abs(rest / length["given_m"] - 1)

        return sorted(out, key=lambda x: (not x["disagrees"], -apart(x) * x["disagrees"]))

    def _bar_lengths(self, rec: str) -> list[tuple[dict, float, float, float]]:
        folder = None if rec == measure.PREVIEW else bar_sizes._full_pass(self.project, rec)
        if folder is None:
            return []
        bars, assessed = bar_sizes.of_pass(self.project, folder)
        if assessed.judged is None:
            return []
        out = []
        for bar in bars.bars:
            if (estimate := assessed.judged.estimates.get(bar["id"])) is None:
                continue
            span = assessed.spans[bar["id"]]
            said = {"kind": "bar", "name": bar["name"], "said": f"{bar['length']} {bar['unit']}"}
            said |= {"a": list(span.at[0]), "b": list(span.at[1])}
            out.append((said, bar_marks.measured(bar)[0], span.length, estimate.relative))
        return out

    def measurement_row(self, row: dict, effective: dict[str, dict]) -> dict:
        rec = row["reconstruction"]
        if rec not in effective:
            effective[rec] = self.effective(rec)
        found = effective[rec]
        units = measure.length(row["a"], row["b"])
        factor, relative = found["factor"], found["uncertainty"]
        if found["gps"] and found["state"] == "metric-from-priors":
            relative = None  # how far positions and model disagree, not the error of the size
        metres = None if factor is None else units * factor
        # One standard deviation of what is known: the two picks and the size. The model's own
        # shape is not in it.
        picks = scale.ends_relative(units, row["pixel"], row["detail"])
        sigma = None if metres is None or relative is None else metres * math.hypot(relative, picks)
        return {
            **{k: row[k] for k in ("id", "reconstruction", "frame", "a", "b", "name")},
            "visible": row["visible"],
            "created_at": row["created_at"],
            "pixel": row["pixel"],
            "detail": row["detail"],
            "current": rec in self.current().values(),
            "length_units": units,
            "length_m": metres,
            "uncertainty_m": sigma,
        }

    def reference_row(self, row: dict) -> dict:
        (found,) = self.estimates([row])
        return {
            **{k: row[k] for k in ("id", "reconstruction", "frame", "a", "b")},
            **{k: row[k] for k in ("distance_m", "sigma_m", "typed", "note", "created_at")},
            "current": row["reconstruction"] in self.current().values(),
            "length_units": measure.length(row["a"], row["b"]),
            "factor": found.factor,
            "uncertainty": found.relative,
        }


def add_routes(  # noqa: C901 - a route table in one closure
    router: APIRouter,
    project_of: Callable[[str], Project],
    runtime: Callable[[Project], ProjectRuntime],
    owner: list,
    named_pass: Callable[[Request, Project, str | None], Path | None],
) -> None:
    """`named_pass` answers for a reading route that names a pass, and refuses a phone."""

    def scales(project_id: str) -> Scales:
        project = project_of(project_id)
        project.layout.require("results")
        return Scales(project, runtime(project).snapshot)

    def known(found: Scales, rec: str) -> str:
        if not found.known(rec):
            raise HTTPException(404, "no such reconstruction")
        return rec

    def row_of(found: Scales, mid: str) -> dict:
        row = measure.measurement(found.project, mid)
        if row is None:
            raise HTTPException(404, "no such measurement")
        return found.measurement_row(row, {})

    @router.get("/projects/{project_id}/measurements")
    def measurement_list(project_id: str) -> dict:
        found = scales(project_id)
        effective: dict[str, dict] = {}
        rows = measure.measurements(found.project)
        return {
            "measurements": [found.measurement_row(r, effective) for r in rows],
            "current": found.current(),
        }

    @router.post("/projects/{project_id}/measurements", status_code=201, dependencies=owner)
    def measurement_add(project_id: str, body: MeasurementBody) -> dict:
        found = scales(project_id)
        rec = known(found, body.reconstruction)
        a, b = _ends(body)
        if len(measure.measurements(found.project)) >= measure.MOST_MEASUREMENTS:
            raise HTTPException(409, "this project holds as many measurements as it can")
        mid = new_id("msr")
        measure.add_measurement(
            found.project,
            {
                "id": mid,
                "reconstruction": rec,
                "frame": found.base(rec)[2],
                "a": a,
                "b": b,
                "name": _clean(body.name or "") or measure.next_name(found.project),
                "pixel": body.pixel,
                "detail": body.detail,
                "created_at": now_iso(),
            },
        )
        return row_of(found, mid)

    @router.patch("/projects/{project_id}/measurements/{mid}", dependencies=owner)
    def measurement_edit(project_id: str, mid: str, body: MeasurementEdit) -> dict:
        found = scales(project_id)
        row_of(found, mid)
        name = None if body.name is None else _clean(body.name)
        if name == "":
            raise HTTPException(422, "a measurement's name is not empty")
        measure.edit_measurement(found.project, mid, name, body.visible)
        return row_of(found, mid)

    @router.delete("/projects/{project_id}/measurements/{mid}", dependencies=owner)
    def measurement_delete(project_id: str, mid: str) -> dict:
        if not measure.delete_measurement(project_of(project_id), mid):
            raise HTTPException(404, "no such measurement")
        return {"deleted": mid}

    @router.get("/projects/{project_id}/scale")
    def scale_get(request: Request, project_id: str, reconstruction: str | None = None) -> dict:
        found = scales(project_id)
        if reconstruction is not None:
            named_pass(request, found.project, reconstruction)
        return found.answer(reconstruction)

    @router.get("/projects/{project_id}/known-lengths", dependencies=owner)
    def known_lengths(request: Request, project_id: str, reconstruction: str | None = None) -> dict:
        found = scales(project_id)
        if reconstruction is not None:
            named_pass(request, found.project, reconstruction)
        rec = reconstruction or found.shown()
        return {"reconstruction": rec, "lengths": found.known_lengths(rec)}

    @router.put("/projects/{project_id}/scale", dependencies=owner)
    def scale_trust(project_id: str, body: TrustBody) -> dict:
        found = scales(project_id)
        rec = known(found, body.reconstruction)
        measure.set_trust(found.project, rec, body.trust)
        pass_record.note_scale(found.project, rec)
        said = "the model's own scale" if body.trust == "model" else "the lengths given"
        found.project.log(f"scale of {rec}: {said}")
        return found.answer(rec)

    @router.put("/projects/{project_id}/scale-reference", dependencies=owner)
    def reference_set(project_id: str, body: ReferenceBody) -> dict:
        found = scales(project_id)
        rec = known(found, body.reconstruction)
        a, b = _ends(body)
        metres, sigma, said = _distance(body)
        if len(measure.references(found.project)) >= measure.MOST_REFERENCES:
            raise HTTPException(409, "this project holds as many references as it can")
        rid = measure.set_reference(
            found.project,
            {
                "id": new_id("ref"),
                "reconstruction": rec,
                "frame": found.base(rec)[2],
                "a": a,
                "b": b,
                "distance_m": metres,
                "sigma_m": sigma,
                "typed": said,
                "note": _clean(body.note or "") or None,
                "pixel": body.pixel,
                "detail": body.detail,
                "created_at": now_iso(),
            },
        )
        found.project.log(f"scale reference on {rec}: {said}")
        pass_record.note_scale(found.project, rec)
        return {"id": rid, "scale": found.answer(rec)}

    @router.get("/projects/{project_id}/scale-references")
    def reference_list(project_id: str) -> dict:
        found = scales(project_id)
        rows = measure.references(found.project)
        return {"references": [found.reference_row(r) for r in rows]}

    @router.delete("/projects/{project_id}/scale-references/{rid}", dependencies=owner)
    def reference_delete(project_id: str, rid: str) -> dict:
        project = project_of(project_id)
        of = {r["reconstruction"] for r in measure.references(project) if r["id"] == rid}
        if not measure.delete_reference(project, rid):
            raise HTTPException(404, "no such reference")
        for rec in of:
            pass_record.note_scale(project, rec)
        project.log(f"removed scale reference {rid}")
        return {"deleted": rid}


def _distance(body: ReferenceBody) -> tuple[float, float, str]:
    """(metres, sigma in metres, the distance as given) from either form of the body."""
    typed_form = body.distance is not None or body.unit is not None
    if typed_form == (body.distance_m is not None):
        raise HTTPException(422, "give distance_m, or distance with its unit")
    if body.distance_m is not None:
        metres = body.distance_m
        sigma = body.sigma or scale.of_metres(metres)
        return metres, sigma, f"{metres:g} m"
    if body.distance is None or body.unit is None:
        raise HTTPException(422, "give the distance with its unit")
    try:
        metres, sigma = scale.typed(body.distance, body.unit)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    if not metres <= 1e6:
        raise HTTPException(422, "the distance is too long")
    if body.sigma is not None:
        sigma = body.sigma * scale.UNITS[body.unit]
    return metres, sigma, f"{body.distance.strip()} {body.unit}"
