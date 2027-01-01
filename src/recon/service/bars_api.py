"""Scale bars given by their two marked ends (ADR-0051): the routes that give, edit and mark them.
All are the Studio owner's; a paired phone, a share and an agent learn of the bars from the scale
answer and the datasheet, in counts and words."""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field, StrictBool

from recon.project import Project, new_id
from recon.project.store import now_iso
from recon.service import bar_marks, bar_sizes, check_points, hand_marks, measure_api, photo_views
from recon.service.marking_views import Key, name_of, offered, quality
from recon.service.runtime import ProjectRuntime

_Unit = Literal["mm", "cm", "m", "in", "ft"]
_Sigma = Field(None, gt=0, le=1e9, allow_inf_nan=False)


class _Strict(BaseModel):
    model_config = {"extra": "forbid"}


class BarBody(_Strict):
    name: str | None = Field(None, max_length=bar_marks.MOST_NAME)
    length: str = Field(max_length=20)
    unit: _Unit
    # How good the person says the length is, in `unit`.
    sigma: float | None = _Sigma


class BarEdit(_Strict):
    name: str | None = Field(None, max_length=bar_marks.MOST_NAME)
    length: str | None = Field(None, max_length=20)
    unit: _Unit | None = None
    sigma: float | None = _Sigma  # given as null: as good as its last digit
    aside: bool | None = None


class EndBody(_Strict):
    run_id: str = Field(max_length=200)
    photo_id: str = Field(max_length=200)
    x: float
    y: float
    # The Studio's page says that the program found this place (ADR-0053).
    centred: StrictBool = False


def _name(text: str) -> str:
    name = "".join(c if c.isprintable() else " " for c in text).strip()
    if not name:
        raise HTTPException(422, "a bar's name is not empty")
    return name


def _checked(bar: dict) -> dict:
    """A bar as it is kept, its length in one form; 422 where the length is none."""
    bar = bar | {"length": bar["length"].strip().replace(",", ".")}
    try:
        bar_marks.measured(bar)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return bar


def _listing(found: bar_sizes.Bars, assessed: bar_sizes.Assessed) -> list[dict]:
    judged = assessed.judged
    rows = []
    for bar in found.bars:
        bar_id = bar["id"]
        sized, others = None, None
        if judged and bar_id in judged.estimates:
            estimate = judged.estimates[bar_id]
            sized = {
                "length_units": assessed.spans[bar_id].length,
                "factor": estimate.factor,
                "uncertainty": estimate.relative,
            }
            if rest := judged.others.get(bar_id):
                others = {
                    "length": float(f"{float(bar['length']) * (1 + rest.apart):.6g}"),
                    "unit": bar["unit"],
                    "apart_percent": round(rest.apart * 100, 3),
                }
        rows.append(
            {
                **{k: bar[k] for k in ("id", "name", "length", "unit", "sigma", "aside")},
                "ends": {
                    end: {
                        "marks": len(found.marks(bar, end)),
                        "usable": len(found.usable(bar, end)),
                    }
                    for end in bar_marks.ENDS
                },
                "sized": sized,
                "why": assessed.why.get(bar_id),
                "others": others,
                "disagrees": bool(judged and bar_id in judged.disagreeing),
            }
        )
    return rows


def end_view(found: bar_sizes.Bars, bar: dict, end: str, metres_per_unit: float | None) -> dict:
    """One end, in the shape of a surveyed point's view (`marks_api.point_view`)."""
    usable = [(name_of(m.key), m.pixel) for m in found.usable(bar, end)]
    said, residuals, flagged = quality(found, usable, metres_per_unit)
    marks = []
    for mark in sorted(found.marks(bar, end), key=lambda m: (m.name, m.key)):
        name = None if mark.unused else name_of(mark.key)
        marks.append(
            {
                "run_id": mark.key[0],
                "photo_id": mark.key[1],
                "name": mark.name,
                "x": mark.pixel[0],
                "y": mark.pixel[1],
                "by": "hand",
                "residual_px": round(residuals[name], 2) if name in residuals else None,
                "flagged": name in flagged,
                "unused": mark.unused,
                # Nothing of a survey is at stake: what was shown is not kept.
                "shown": None,
                "after_figure": False,
                "centred": mark.centred,
            }
        )
    return {
        "label": f"{bar['name']}, end {end.upper()}",
        "bar": bar["id"],
        "end": end,
        "reconstruction": found.folder.name if found.folder else None,
        "marks": marks,
        "quality": said,
        "photographs": offered(found, usable, {m.key for m in found.usable(bar, end)}),
        "error": found.error,
    }


def add_routes(  # noqa: C901 - a route table in one closure
    router: APIRouter,
    project_of: Callable[[str], Project],
    runtime: Callable[[Project], ProjectRuntime],
    owner: list,
    named_pass: Callable[[Request, Project, str | None], Path | None],
) -> None:
    def pass_of(request: Request, project: Project, rec: str | None) -> Path | None:
        folder = named_pass(request, project, rec)
        if folder is not None:
            project.layout.require("results")
        return folder or project.latest_reconstruction("full", status="done")

    def listed(request: Request, project: Project, rec: str | None) -> dict:
        folder = pass_of(request, project, rec)
        if folder is None:
            found = bar_sizes.Bars(project, None, marked=True)
            assessed = bar_sizes.assess(found)
        else:
            found, assessed = bar_sizes.of_pass(project, folder)
        return {
            "reconstruction": folder.name if folder else None,
            "bars": _listing(found, assessed),
            "state": assessed.said.block(),
            "error": found.error,
        }

    def view(project: Project, folder: Path | None, bar_id: str, end: str) -> dict:
        found = bar_sizes.Bars(project, folder)
        bar = found.bar(bar_id)
        if bar is None or end not in bar_marks.ENDS:
            raise HTTPException(404, "no such bar or end")
        metres = None
        # The model's own size, as for a surveyed point.
        if folder is not None and not check_points._apart(folder):
            metres = measure_api.Scales(project, runtime(project).snapshot).pass_scale(folder.name)
        return end_view(found, bar, end, metres)

    def kept(project: Project) -> list[dict]:
        """The bars to change; under the write lock. A file that cannot be read is not written
        over."""
        bars, error = bar_sizes.read(project)
        if error:
            raise HTTPException(409, error)
        return bars

    def index_of(bars: list[dict], bar_id: str) -> int:
        for i, bar in enumerate(bars):
            if bar["id"] == bar_id:
                return i
        raise HTTPException(404, "no such bar")

    def save(project: Project, bars: list[dict]) -> None:
        try:
            bar_sizes.write(project, bars)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    def changed(project: Project, what: str) -> None:
        project.log(what)
        bar_sizes.record_after(project)

    base = "/projects/{project_id}/bars"
    end_of = f"{base}/{{bar_id}}/ends/{{end}}"

    @router.get(base, dependencies=owner)
    def bar_list(request: Request, project_id: str, reconstruction: str | None = None) -> dict:
        return listed(request, project_of(project_id), reconstruction)

    @router.post(base, status_code=201, dependencies=owner)
    def bar_add(request: Request, project_id: str, body: BarBody) -> dict:
        project = project_of(project_id)
        with bar_sizes.write_lock:
            bars = kept(project)
            if len(bars) >= bar_marks.MOST_BARS:
                raise HTTPException(422, f"a project holds at most {bar_marks.MOST_BARS} bars")
            names = {b["name"] for b in bars}
            n = 1
            while f"Bar {n}" in names:
                n += 1
            bar = {
                "id": new_id("bar"),
                "name": f"Bar {n}" if body.name is None else _name(body.name),
                "length": body.length,
                "unit": body.unit,
                "sigma": body.sigma,
                "aside": False,
                "marks": [],
            }
            save(project, [*bars, _checked(bar)])
        changed(project, "a scale bar was added")
        return listed(request, project, None)

    @router.patch(f"{base}/{{bar_id}}", dependencies=owner)
    def bar_edit(request: Request, project_id: str, bar_id: str, body: BarEdit) -> dict:
        project = project_of(project_id)
        said = {k: getattr(body, k) for k in body.model_fields_set}
        with bar_sizes.write_lock:
            bars = kept(project)
            i = index_of(bars, bar_id)
            change = {k: v for k, v in said.items() if v is not None or k == "sigma"}
            if "name" in change:
                change["name"] = _name(change["name"])
            bars[i] = _checked(bars[i] | change)
            save(project, bars)
        changed(project, "a scale bar was changed")
        return listed(request, project, None)

    @router.delete(f"{base}/{{bar_id}}", dependencies=owner)
    def bar_delete(request: Request, project_id: str, bar_id: str) -> dict:
        project = project_of(project_id)
        with bar_sizes.write_lock:
            bars = kept(project)
            del bars[index_of(bars, bar_id)]
            save(project, bars)
        changed(project, "a scale bar was removed")
        return listed(request, project, None)

    def change_mark(
        request: Request,
        project_id: str,
        rec: str | None,
        bar_id: str,
        end: str,
        key: Key,
        pixel: tuple[float, float] | None,
        centred: bool = False,
    ) -> dict:
        project = project_of(project_id)
        folder = pass_of(request, project, rec)
        if end not in bar_marks.ENDS:
            raise HTTPException(404, "no such end: a or b")
        if centred and pixel is not None:
            centred = photo_views.is_centred(project, folder, key, pixel)
        with bar_sizes.write_lock:
            bars = kept(project)
            i = index_of(bars, bar_id)
            of = (end, *key)
            marks = [m for m in bars[i]["marks"] if (m["end"], m["run_id"], m["photo_id"]) != of]
            if pixel is None:
                if len(marks) == len(bars[i]["marks"]):
                    raise HTTPException(404, "no such mark")
            else:
                found = bar_sizes.Bars(project, folder, only={key})
                size = found.upright_size(key) if key in found.catalog else None
                if size is None:
                    raise HTTPException(404, "no such photograph")
                if not all(
                    math.isfinite(v) and 0 <= v <= side for v, side in zip(pixel, size, strict=True)
                ):
                    size_said = f"{size[0]} x {size[1]} px"
                    raise HTTPException(422, f"a mark is inside the photograph, {size_said}")
                others = sum(len(b["marks"]) for b in bars) - len(bars[i]["marks"])
                if others + len(marks) >= bar_marks.MOST_MARKS:
                    most = bar_marks.MOST_MARKS
                    raise HTTPException(422, f"a project holds at most {most} marks of bars")
                marks.append(
                    {
                        "end": end,
                        "run_id": key[0],
                        "photo_id": key[1],
                        "sha256": found.catalog[key]["sha256"],
                        "x": pixel[0],
                        "y": pixel[1],
                        "width": size[0],
                        "height": size[1],
                        "at": now_iso(),
                        **({hand_marks.CENTRED: True} if centred else {}),
                    }
                )
            bars[i] = bars[i] | {"marks": marks}
            save(project, bars)
        done = "made" if pixel is not None else "removed"
        changed(project, f"a mark of a scale bar's end was {done}")
        return view(project, folder, bar_id, end)

    @router.get(end_of, dependencies=owner)
    def end_get(
        request: Request,
        project_id: str,
        bar_id: str,
        end: str,
        reconstruction: str | None = None,
    ) -> dict:
        project = project_of(project_id)
        return view(project, pass_of(request, project, reconstruction), bar_id, end)

    @router.put(end_of, dependencies=owner)
    def end_mark(
        request: Request,
        project_id: str,
        bar_id: str,
        end: str,
        body: EndBody,
        reconstruction: str | None = None,
    ) -> dict:
        key, pixel = (body.run_id, body.photo_id), (body.x, body.y)
        return change_mark(
            request, project_id, reconstruction, bar_id, end, key, pixel, body.centred
        )

    @router.delete(end_of, dependencies=owner)
    def end_unmark(
        request: Request,
        project_id: str,
        bar_id: str,
        end: str,
        run_id: str,
        photo_id: str,
        reconstruction: str | None = None,
    ) -> dict:
        key = (run_id, photo_id)
        return change_mark(request, project_id, reconstruction, bar_id, end, key, None)
