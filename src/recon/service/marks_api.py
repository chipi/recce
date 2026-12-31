"""Marking a surveyed point by hand (ADR-0050): the routes a page marks with. All are the Studio
owner's.

Independence: nothing here places, draws or orders anything in a photograph by a surveyed position.
A guide comes from the point's own marks and the pass's cameras alone (`recon.ruler.marking`);
the surveyed coordinates say which points there are and in which order to mark them."""

from __future__ import annotations

import csv
import io
import json
import math
from collections.abc import Callable
from functools import cached_property
from pathlib import Path

import numpy as np
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from recon import develop
from recon.project import Project
from recon.project.store import now_iso
from recon.ruler import control_points, marking, names, photo
from recon.ruler.load import Reconstruction, Runs, cameras_of
from recon.safe import UnsafeNameError
from recon.service import check_points, hand_marks, measure_api, renditions
from recon.service.runtime import ProjectRuntime

_UNPLACED = "the photographs are not yet placed by a pass"
_NOT_PLACED = "not placed in this pass"
_NAME = "observations.csv"

Key = tuple[str, str]


def _name(key: Key) -> str:
    """A photograph as `recon.ruler.marking` is told it."""
    return f"{key[0]}/{key[1]}"


def _px(values) -> list[float]:
    return [round(float(v), 2) for v in values]


class Marking:
    """The points, the marks and, where a full pass has placed them, the cameras."""

    def __init__(self, project: Project, folder: Path | None) -> None:
        if not check_points._present(project):
            raise HTTPException(404, "no check points were given")
        try:
            self.inputs = check_points._inputs(project)
        except (OSError, ValueError) as exc:
            raise HTTPException(409, str(exc)) from exc
        self.project, self.folder = project, folder
        self.runs = Runs(project.runs_dir)
        self.catalog = hand_marks.photographs(project)
        self.roles = check_points.roles_in_force(project, self.inputs.surveyed, self.inputs.seen)
        self.cameras, self.shots = self._placed()

    def _placed(self) -> tuple[list, dict[str, marking.Shot]]:
        if self.folder is None:
            return [], {}
        try:
            rec = Reconstruction(self.folder)
            cameras, _why = cameras_of(rec, self.runs)
            photographs = photo.Photographs(self.runs, rec.sheet)
            self._sheet = rec.sheet
        except Exception:  # a pass that came in with an archive
            return [], {}
        shots = {}
        for camera in cameras or []:
            record = self.runs.record(camera.key)
            if record is None or camera.key not in self.catalog:
                continue
            try:
                lens, _ = photographs.lens(camera)
                size = control_points.full_size(record, lens)
            except (photo.PhotoError, KeyError, TypeError, ValueError):
                continue
            shots[_name(camera.key)] = marking.Shot(camera, lens, size)
        return cameras or [], shots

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
            why = row.unused or self._unfit(row)
            if not why and (row.key, row.label) in taken:
                why = "the point is given twice in this photograph"
            if not why:
                taken.add((row.key, row.label))
            found.setdefault(row.label, []).append(
                row if why == row.unused else hand_marks.Row(**(vars(row) | {"unused": why}))
            )
        return found

    def _unfit(self, row: hand_marks.Row) -> str | None:
        """Why the pass's camera cannot take a mark."""
        if not self.shots:
            return None
        shot = self.shots.get(_name(row.key))
        if shot is None:
            return _NOT_PLACED
        if row.size is not None and row.size != shot.size:
            return "the photograph's size has changed since it was marked"
        if not all(0 <= v <= side for v, side in zip(row.pixel, shot.size, strict=True)):
            return "outside the photograph"
        if not np.isfinite(self._view(row).ray()).all():
            return "the lens gives no ray for this mark"
        return None

    def _view(self, row: hand_marks.Row) -> control_points.View:
        shot = self.shots[_name(row.key)]
        return control_points.View(shot.camera, shot.lens, shot.size, np.array(row.pixel))

    def usable(self, label: str) -> list[hand_marks.Row]:
        return [r for r in self.rows.get(label, []) if not r.unused]

    def marks(self, label: str, without: Key | None = None) -> list[marking.Mark]:
        return [(_name(r.key), r.pixel) for r in self.usable(label) if r.key != without]

    def is_check(self, label: str) -> bool:
        """Where the points only check the model, every point is a check point (ADR-0048)."""
        return not self.roles["placed"] or self.roles["roles"].get(label) == "check"

    def error_available(self, label: str) -> bool:
        """Whether the report states an error against the survey at `label` as the marks stand.
        Only the control points and this one are triangulated."""
        if not self.shots:
            return False
        surveyed, roles = self.inputs.surveyed, self.roles["roles"]
        wanted = set(surveyed)
        if self.roles["placed"]:
            wanted = {n for n in surveyed if roles.get(n) == "control"} | {label}
        positions = {}
        for name in sorted(wanted):
            found = control_points.triangulate([self._view(r) for r in self.usable(name)])
            if not isinstance(found, str):
                positions[name] = found[0]
        if label not in positions:
            return False
        if self.roles["placed"]:
            up = control_points.cameras_up(self.cameras)
            return label in control_points.placed(surveyed, positions, roles, up)["errors"]
        if len(positions) < check_points.LEAST_FOR_FIGURE:
            return False
        labels = sorted(positions)
        mine = np.array([positions[n] for n in labels])
        theirs = np.array([surveyed[n] for n in labels])
        return label in control_points.left_out_fits(labels, mine, theirs)

    def shown(self, label: str, key: Key) -> str:
        """What a page shows in `key` before it is marked: "none", "line" or "ring"."""
        others = self.marks(label, without=key)
        if not others or _name(key) not in self.shots:
            return "none"
        guide = marking.guide(others, self.shots, _name(key))
        return "line" if guide.line else "ring" if guide.centre else "none"

    def upright_size(self, key: Key) -> tuple[int, int] | None:
        """The frame of `observations.csv`: the photograph at its full size, turned as it is seen.
        A phone's stays as stored."""
        if shot := self.shots.get(_name(key)):
            return shot.size
        row = self.catalog[key]
        width, height = row["width"], row["height"]
        if not all(type(v) is int and v > 0 for v in (width, height)):
            return None
        held = {"record": json.loads(row["record"]), "depth_file": row["depth_file"]}
        # A RAW photograph's recorded size is the developed one.
        if renditions.from_phone(held) or develop.is_raw(Path(key[1])):
            return width, height
        try:
            path = renditions.original_path(self.project, *key)
        except UnsafeNameError:
            return None
        if not path.is_file():
            return None
        return (height, width) if renditions.exif_turn(path) in (90, 270) else (width, height)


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


def _quality(found: Marking, marks: list, metres_per_unit: float | None) -> tuple[dict, dict, set]:
    """What the marks fix and how well, each mark's residual, and the marks that disagree."""
    said = {
        "photographs": len(marks),
        "angle_deg": None,
        "spread_units": None,
        "spread_m": None,
        "why": _UNPLACED,
        "warning": None,
    }
    if not found.shots:
        return said, {}, set()
    position = marking.position(marks, found.shots)
    left = marking.left_out(marks, found.shots)
    said["why"] = position.why
    if position.angle_deg is not None:
        said["angle_deg"] = round(position.angle_deg, 2)
    if position.spread is not None:
        said["spread_units"] = float(f"{position.spread:.3g}")
        if metres_per_unit is not None:
            said["spread_m"] = float(f"{position.spread * metres_per_unit:.3g}")
        said["warning"] = left.why
    return said, position.residuals, set(left.flagged)


def _guide(guide: marking.Guide) -> dict | None:
    if guide.line:
        return {"kind": "line", "points": [_px(p) for p in guide.line]}
    if guide.centre:
        radius = round(guide.radius_px, 2)
        return {"kind": "ring", "centre": _px(guide.centre), "radius": radius}
    return None


def _offered(found: Marking, label: str) -> list[dict]:
    """The photographs still to mark, those that should see the point first: by the point's own
    marks and the cameras, else by run and name."""
    marked = {r.key for r in found.usable(label)}
    marks = found.marks(label)
    keys = [
        key
        for key in sorted(found.catalog)
        if key not in marked
        and found.catalog[key]["flag"] != "rejected"
        and (not found.shots or _name(key) in found.shots)
    ]
    guides: dict[Key, dict | None] = {}
    if found.shots and marks:
        ranked = [o.photograph for o in marking.offers(marks, found.shots)]
        rank = {name: i for i, name in enumerate(ranked)}
        # With a position, a photograph that does not hold the point has no ring.
        asked = {_name(k): k for k in keys if not rank or _name(k) in rank}
        for name, guide in marking.guides(marks, found.shots, list(asked)).items():
            guides[asked[name]] = _guide(guide)
        keys.sort(key=lambda k: (rank.get(_name(k), len(rank)), guides.get(k) is None, k))
    out = []
    for key in keys:
        if not (size := found.upright_size(key)):
            continue
        out.append(
            {
                "run_id": key[0],
                "photo_id": key[1],
                "name": names.name_of(key, found.runs),
                "width": size[0],
                "height": size[1],
                "guide": guides.get(key),
            }
        )
    return out


def point_view(found: Marking, label: str, metres_per_unit: float | None) -> dict:
    if label not in found.inputs.surveyed:
        raise HTTPException(404, "no such point")
    quality, residuals, flagged = _quality(found, found.marks(label), metres_per_unit)
    marks = []
    for row in sorted(found.rows.get(label, []), key=lambda r: (r.name, r.key or (), r.by)):
        name = None if row.unused or row.key is None else _name(row.key)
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
            }
        )
    return {
        "label": label,
        "reconstruction": found.folder.name if found.folder else None,
        "marks": marks,
        "quality": quality,
        "photographs": _offered(found, label),
        "error": found.inputs.marks_error,
    }


def _stronger(one: str, other: str) -> str:
    return max(one, other, key=hand_marks.SHOWN.index)


def change(found: Marking, label: str, key: Key, pixel: tuple[float, float] | None) -> None:
    """Sets the hand mark of `label` in `key`, or with no pixel removes it; under the write lock.
    What was shown and whether the error could be seen are read from the state before."""
    inputs = found.inputs
    if inputs.marks_error:
        raise HTTPException(409, inputs.marks_error)
    of = (label, *key)
    old = next((m for m in inputs.marks if (m["label"], m["run_id"], m["photo_id"]) == of), None)
    if pixel is None and old is None:
        raise HTTPException(404, "no such mark made by hand")
    late = set(inputs.marked_late)
    seen_late = found.is_check(label) and (label in late or found.error_available(label))
    if seen_late:
        late.add(label)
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
            }
        )
    try:
        check_points.write_marks(found.project, marks, sorted(late))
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
    ) -> dict:
        with check_points._write_lock:
            found = opened(request, project_id, rec)
            if label not in found.inputs.surveyed:
                raise HTTPException(404, "no such point")
            if pixel is not None and key not in found.catalog:
                raise HTTPException(404, "no such photograph")
            change(found, label, key, pixel)
        done = "made" if pixel is not None else "removed"
        found.project.log(f"a mark of a surveyed point {done} by hand")
        check_points.record_after(found.project)
        return view(opened(request, project_id, rec), label)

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
        return changed(request, project_id, reconstruction, body.label, key, pixel)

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
