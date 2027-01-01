"""Marking a surveyed point by hand (ADR-0050): the routes a page marks with. All are the Studio
owner's.

Independence: nothing here places, draws or orders anything in a photograph by a surveyed position.
A guide comes from the point's own marks and the pass's cameras alone (`recon.ruler.marking`);
the surveyed coordinates say which points there are and in which order to mark them."""

from __future__ import annotations

import csv
import io
import math
from collections.abc import Callable
from functools import cached_property
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field, StrictBool

from recon.project import Project
from recon.project.store import now_iso
from recon.ruler import control_points, marking, names
from recon.service import check_points, hand_marks, measure_api, photo_views
from recon.service.marking_views import Key, Photographed, name_of, offered, quality
from recon.service.runtime import ProjectRuntime

_NAME = "observations.csv"


class Marking(Photographed):
    """The points, the marks and, where a full pass has placed them, the cameras."""

    def __init__(self, project: Project, folder: Path | None) -> None:
        if not check_points._present(project):
            raise HTTPException(404, "no check points were given")
        try:
            self.inputs = check_points._inputs(project)
        except (OSError, ValueError) as exc:
            raise HTTPException(409, str(exc)) from exc
        super().__init__(project, folder)
        self.roles = check_points.roles_in_force(project, self.inputs.surveyed, self.inputs.seen)
        self.cameras, self.shots = self.placed()

    @cached_property
    def rows(self) -> dict[str, list[hand_marks.Row]]:
        """Every mark by label, each with why it takes no part. Hand marks first, so that a point
        given twice in a photograph keeps the hand's, as the figures do."""
        if self.shots:
            keys = names.given(self._sheet, self.runs, self.cameras)
        else:
            keys = sorted(self.catalog)
        inputs = self.inputs
        merged = hand_marks.merged(
            self.project, inputs.surveyed, inputs.seen, inputs.marks, self.runs, keys
        )
        found: dict[str, list[hand_marks.Row]] = {}
        taken = set()
        for row in sorted(merged, key=lambda r: r.by != "hand"):
            why = row.unused or self.unfit(row.key, row.pixel, row.size)
            if not why and (row.key, row.label) in taken:
                why = "the point is given twice in this photograph"
            if not why:
                taken.add((row.key, row.label))
            found.setdefault(row.label, []).append(
                row if why == row.unused else hand_marks.Row(**(vars(row) | {"unused": why}))
            )
        return found

    def usable(self, label: str) -> list[hand_marks.Row]:
        return [r for r in self.rows.get(label, []) if not r.unused]

    def marks(self, label: str, without: Key | None = None) -> list[marking.Mark]:
        return [(name_of(r.key), r.pixel) for r in self.usable(label) if r.key != without]

    def shown(self, label: str, key: Key) -> str:
        """What a page shows in `key` before it is marked: "none", "line" or "ring"."""
        others = self.marks(label, without=key)
        if not others or name_of(key) not in self.shots:
            return "none"
        guide = marking.guide(others, self.shots, name_of(key))
        return "line" if guide.line else "ring" if guide.centre else "none"


def overview(found: Marking) -> dict:
    points = []
    for label in control_points.marking_order(found.inputs.surveyed):
        rows = found.rows.get(label, [])
        usable = found.marks(label)
        if found.shots:
            fixed = marking.position(usable, found.shots).point is not None
        else:
            fixed = len(usable) >= 2
        points.append(
            {
                "label": label,
                "role": found.roles["roles"].get(label),
                "hand": sum(r.by == "hand" for r in rows),
                "file": sum(r.by == "file" and r.unused != "replaced by a hand mark" for r in rows),
                "usable": fixed,
            }
        )
    unused = [
        {"label": r.label, "run_id": r.key[0], "photo_id": r.key[1], "why": r.unused}
        for label in sorted(found.rows)
        for r in found.rows[label]
        if r.by == "hand" and r.unused
    ]
    return {
        "reconstruction": found.folder.name if found.folder else None,
        "points": points,
        "unused": unused,
        "error": found.inputs.marks_error,
    }


def _offered(found: Marking, label: str) -> list[dict]:
    return offered(found, found.marks(label), {r.key for r in found.usable(label)})


def point_view(found: Marking, label: str, metres_per_unit: float | None) -> dict:
    if label not in found.inputs.surveyed:
        raise HTTPException(404, "no such point")
    said, residuals, flagged = quality(found, found.marks(label), metres_per_unit)
    marks = []
    for row in sorted(found.rows.get(label, []), key=lambda r: (r.name, r.key or (), r.by)):
        name = None if row.unused or row.key is None else name_of(row.key)
        mark = row.mark or {}
        marks.append(
            {
                "run_id": row.key[0] if row.key else None,
                "photo_id": row.key[1] if row.key else None,
                "name": row.name,
                "x": row.pixel[0],
                "y": row.pixel[1],
                "by": row.by,
                "residual_px": round(residuals[name], 2) if name in residuals else None,
                "flagged": name in flagged,
                "unused": row.unused,
                "shown": mark.get("shown"),
                "after_figure": mark.get("after_figure", False),
                "centred": mark.get(hand_marks.CENTRED, False),
            }
        )
    return {
        "label": label,
        "reconstruction": found.folder.name if found.folder else None,
        "marks": marks,
        "quality": said,
        "photographs": _offered(found, label),
        "error": found.inputs.marks_error,
    }


def _stronger(one: str, other: str) -> str:
    return max(one, other, key=hand_marks.SHOWN.index)


def change(
    found: Marking,
    label: str,
    key: Key,
    pixel: tuple[float, float] | None,
    centred: bool = False,
) -> None:
    """Sets the hand mark of `label` in `key`, or with no pixel removes it; under the write lock.
    What was shown and whether the error could be seen are read from the state before."""
    inputs = found.inputs
    if inputs.marks_error:
        raise HTTPException(409, inputs.marks_error)
    of = (label, *key)
    old = next((m for m in inputs.marks if (m["label"], m["run_id"], m["photo_id"]) == of), None)
    if pixel is None and old is None:
        raise HTTPException(404, "no such mark made by hand")
    # Recorded without regard to roles, which can be changed and changed back: the report reads
    # them as they stand. A first marking, of a point with no position yet, is not a change.
    photographs = {r.key or r.name for r in found.rows.get(label, [])}
    seen_late = (
        label in inputs.served
        or label in inputs.removed_late
        or (bool(inputs.served) and len(photographs) >= 2)
    )
    removed = set(inputs.removed_late)
    if seen_late and pixel is None:
        removed.add(label)
    marks = [m for m in inputs.marks if m is not old]
    if pixel is not None:
        size = found.upright_size(key)
        if size is None:
            raise HTTPException(404, "the photograph is not in the project")
        if not all(
            math.isfinite(v) and 0 <= v <= side for v, side in zip(pixel, size, strict=True)
        ):
            raise HTTPException(422, f"a mark is inside the photograph, {size[0]} x {size[1]} px")
        if len(marks) >= hand_marks.MOST_MARKS:
            raise HTTPException(422, f"a project holds at most {hand_marks.MOST_MARKS} hand marks")
        shown = found.shown(label, key)
        marks.append(
            {
                "label": label,
                "run_id": key[0],
                "photo_id": key[1],
                "sha256": found.catalog[key]["sha256"],
                "x": pixel[0],
                "y": pixel[1],
                "width": size[0],
                "height": size[1],
                "at": now_iso(),
                "shown": _stronger(shown, old["shown"]) if old else shown,
                "after_figure": seen_late or bool(old and old["after_figure"]),
                **({hand_marks.CENTRED: True} if centred else {}),
            }
        )
    try:
        check_points.write_marks(found.project, marks, inputs.served, sorted(removed))
        if pixel is not None:
            check_points.keep_roles(found.project, inputs.surveyed, inputs.seen)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


def observations(found: Marking) -> tuple[str, int]:
    """File and hand marks as one observations file, by the photographs' source names; and how
    many hand marks could not go in: unused ones, and those whose name two photographs share."""
    inputs, runs = found.inputs, found.runs
    keys = sorted(found.catalog)
    rows = hand_marks.merged(found.project, inputs.surveyed, inputs.seen, inputs.marks, runs, keys)
    held: dict[str, int] = {}
    for key in keys:
        name = names.name_of(key, runs).casefold()
        held[name] = held.get(name, 0) + 1
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(["photo", "label", "x", "y"])
    left_out = 0
    for row in rows:
        if row.by == "file" and row.unused == "replaced by a hand mark":
            continue
        if row.by == "hand" and (row.unused or held.get(row.name.casefold()) != 1):
            left_out += 1
            continue
        writer.writerow([row.name, row.label, repr(row.pixel[0]), repr(row.pixel[1])])
    return out.getvalue(), left_out


class MarkBody(BaseModel):
    model_config = {"extra": "forbid"}

    label: str = Field(max_length=control_points.MOST_LABEL)
    run_id: str = Field(max_length=200)
    photo_id: str = Field(max_length=200)
    x: float
    y: float
    # The Studio's page says that the program found this place (ADR-0053).
    centred: StrictBool = False


def add_routes(  # noqa: C901 - a route table in one closure
    router: APIRouter,
    project_of: Callable[[str], Project],
    runtime: Callable[[Project], ProjectRuntime],
    owner: list,
    named_pass: Callable[[Request, Project, str | None], Path | None],
) -> None:
    def opened(request: Request, project_id: str, rec: str | None) -> Marking:
        project = project_of(project_id)
        folder = named_pass(request, project, rec)
        if folder is not None:
            project.layout.require("results")
        return Marking(project, folder or project.latest_reconstruction("full", status="done"))

    def view(found: Marking, label: str) -> dict:
        metres = None
        # The model's own size, never the points': theirs comes from the survey.
        if found.folder is not None and not check_points._apart(found.folder):
            scales = measure_api.Scales(found.project, runtime(found.project).snapshot)
            metres = scales.pass_scale(found.folder.name)
        return point_view(found, label, metres)

    def changed(
        request: Request,
        project_id: str,
        rec: str | None,
        label: str,
        key: Key,
        pixel: tuple[float, float] | None,
        centred: bool = False,
    ) -> dict:
        if centred and pixel is not None:
            project = project_of(project_id)
            folder = named_pass(request, project, rec)
            folder = folder or project.latest_reconstruction("full", status="done")
            centred = photo_views.is_centred(project, folder, key, pixel)
        with check_points._write_lock:
            found = opened(request, project_id, rec)
            # A mark of a label gone from the points file can still be removed.
            gone = label not in found.inputs.surveyed
            if gone and pixel is not None:
                raise HTTPException(404, "no such point")
            if pixel is not None and key not in found.catalog:
                raise HTTPException(404, "no such photograph")
            change(found, label, key, pixel, centred)
        done = "made" if pixel is not None else "removed"
        found.project.log(f"a mark of a surveyed point {done} by hand")
        check_points.record_after(found.project)
        after = opened(request, project_id, rec)
        return overview(after) if gone else view(after, label)

    base = "/projects/{project_id}/check-points"

    @router.get(f"{base}/marks", dependencies=owner)
    def marks_overview(
        request: Request, project_id: str, reconstruction: str | None = None
    ) -> dict:
        return overview(opened(request, project_id, reconstruction))

    @router.get(f"{base}/marks/point", dependencies=owner)
    def marks_point(
        request: Request, project_id: str, label: str, reconstruction: str | None = None
    ) -> dict:
        return view(opened(request, project_id, reconstruction), label)

    @router.put(f"{base}/marks", dependencies=owner)
    def mark(
        request: Request, project_id: str, body: MarkBody, reconstruction: str | None = None
    ) -> dict:
        key = (body.run_id, body.photo_id)
        pixel = (body.x, body.y)
        return changed(request, project_id, reconstruction, body.label, key, pixel, body.centred)

    @router.delete(f"{base}/marks", dependencies=owner)
    def unmark(
        request: Request,
        project_id: str,
        label: str,
        run_id: str,
        photo_id: str,
        reconstruction: str | None = None,
    ) -> dict:
        key = (run_id, photo_id)
        return changed(request, project_id, reconstruction, label, key, None)

    @router.get(f"{base}/{_NAME}", dependencies=owner)
    def merged_observations(project_id: str) -> Response:
        text, left_out = observations(Marking(project_of(project_id), None))
        headers = {
            "Content-Disposition": f'attachment; filename="{_NAME}"',
            "X-Recce-Marks-Left-Out": str(left_out),
            "Cache-Control": "private, no-cache",
        }
        return Response(text, media_type="text/csv; charset=utf-8", headers=headers)
