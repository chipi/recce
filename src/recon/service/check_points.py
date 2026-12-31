"""Surveyed check points given to a project, and the error at them (PRD-0004, ADR-0048).

The two files are kept as they were given under the project's `references/check_points/`, so that
a backup carries them. The error is computed here, on request, from a full pass's stored cameras by
the ruler's own computing; nothing of the pass is rewritten. The points only check the model: they
do not size, move or turn it."""

from __future__ import annotations

import hashlib
import json
import logging
import threading
from collections import OrderedDict
from collections.abc import Callable
from pathlib import Path
from typing import Literal

import numpy as np
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from recon.project import Project, scale
from recon.project.store import atomic_write, now_iso
from recon.ruler import control_points
from recon.ruler.load import Reconstruction, Runs, cameras_of
from recon.ruler.names import name_of
from recon.service import measure_api
from recon.service.runtime import ProjectRuntime

log = logging.getLogger("recon.service")

FOLDER = "references/check_points"
POINTS, OBSERVATIONS, GIVEN = "points.csv", "observations.csv", "given.json"
MOST_BYTES = 1 << 20  # of each file
MOST_POINTS = 200  # each needs a fit of its own: a few seconds at this many
MOST_OBSERVATIONS = 20_000
MOST_LISTED = 100
# An independent figure needs three points to fit and one to test.
LEAST_FOR_FIGURE = 4
_UNIT_WORDS = {"m": "m", "mm": "mm", "ft": "ft", "unknown": "in the units of the points"}
_NOT_FULL = "check points are judged on a full pass"
_UNREADABLE = "the pass's cameras or the photographs' records cannot be read"
_CACHED = 16

_cache: OrderedDict[tuple, dict] = OrderedDict()
_cache_lock = threading.Lock()
_write_lock = threading.Lock()


def _file(project: Project, name: str, write: bool = False) -> Path:
    return project.layout.file(f"{FOLDER}/{name}", write=write)


def _parsed(points: str, observations: str) -> tuple[dict, list]:
    """Both files, or ValueError with the sentence that says what is wrong."""
    for text, source in ((points, "points file"), (observations, "observations file")):
        if len(text.encode("utf-8", "replace")) > MOST_BYTES:
            raise ValueError(f"{source}: larger than {MOST_BYTES >> 20} MB")
    surveyed = control_points.parse_points(points, "points file")
    seen = control_points.parse_observations(observations, "observations file")
    if not surveyed:
        raise ValueError("points file: it holds no point")
    if not seen:
        raise ValueError("observations file: it holds no observation")
    if len(surveyed) > MOST_POINTS:
        raise ValueError(f"points file: more than {MOST_POINTS} points")
    if len(seen) > MOST_OBSERVATIONS:
        raise ValueError(f"observations file: more than {MOST_OBSERVATIONS} observations")
    return surveyed, seen


def _read(project: Project, name: str) -> str:
    path = _file(project, name)
    if path.stat().st_size > MOST_BYTES:
        raise ValueError(f"{name}: larger than {MOST_BYTES >> 20} MB")
    return path.read_bytes().decode("utf-8-sig")


def _present(project: Project) -> bool:
    try:
        return all(_file(project, name).is_file() for name in (POINTS, OBSERVATIONS))
    except (OSError, ValueError):  # a link out of the project: nothing of it is read
        return False


def given(project: Project) -> dict | None:
    """What was given to the project; None where nothing was. `error` says why a kept file (one
    that came in with an archive) cannot be used."""
    if not _present(project):
        return None
    try:
        said = json.loads(_read(project, GIVEN))
        said = said if isinstance(said, dict) else {}
    except (OSError, ValueError, RecursionError):
        said = {}
    unit = said.get("unit") if said.get("unit") in _UNIT_WORDS else "unknown"
    at = said.get("given_at")
    out = {"unit": unit, "given_at": at if isinstance(at, str) else None, "error": None}
    try:
        surveyed, seen = _parsed(_read(project, POINTS), _read(project, OBSERVATIONS))
    except (OSError, ValueError) as exc:
        return out | {"points": 0, "observations": 0, "error": str(exc)}
    return out | {"points": len(surveyed), "observations": len(seen)}


def put(project: Project, points: str | None, observations: str | None, unit: str) -> None:
    """Keeps the files; one not sent stays as it was. ValueError, and nothing changed, when what
    would be kept cannot be read."""
    with _write_lock:
        texts = {}
        for name, sent in ((POINTS, points), (OBSERVATIONS, observations)):
            if sent is None:
                if not _file(project, name).is_file():
                    raise ValueError("give both files: the points and where each is seen")
                sent = _read(project, name)
            texts[name] = sent.removeprefix("\ufeff")
        surveyed, seen = _parsed(texts[POINTS], texts[OBSERVATIONS])
        for name, sent in ((POINTS, points), (OBSERVATIONS, observations)):
            if sent is not None:
                atomic_write(_file(project, name, write=True), texts[name].encode())
        said = {"unit": unit, "given_at": now_iso()}
        atomic_write(_file(project, GIVEN, write=True), json.dumps(said).encode())
    project.log(f"check points given: {len(surveyed)} points, {len(seen)} observations")


def remove(project: Project) -> bool:
    with _write_lock:
        found = [
            p for n in (POINTS, OBSERVATIONS, GIVEN) if (p := _file(project, n, True)).exists()
        ]
        for path in found:
            path.unlink(missing_ok=True)
        if found and not any(found[0].parent.iterdir()):
            found[0].parent.rmdir()
    if found:
        project.log("check points removed")
    return bool(found)


def _stamp(path: Path) -> tuple:
    try:
        found = path.stat()
    except OSError:
        return (str(path), None)
    return (str(path), found.st_mtime_ns, found.st_size)


def _unjudged(why: str, points: int) -> dict:
    return {
        "state": "none",
        "why": why,
        "points_given": points,
        "points_usable": None,
        "error": None,
        "points": [],
        "left_out": {"total": 0, "first": []},
        "ambiguous_names": [],
        "unknown_labels": [],
        "model_unit_in_points": None,
        "sightings": {},
    }


def _rounded(values: np.ndarray | None, places: int) -> list[float] | None:
    return None if values is None else [round(float(v), places) for v in values]


def _sighting(view, names: Runs, point: np.ndarray | None, back: np.ndarray | None) -> dict:
    """One photograph that sees a point: where the person gave it, and where the model and the
    survey put it, in pixels of the photograph at its full size."""
    in_front, model = (None, None) if point is None else view.projected(point)
    width, height = view.size
    inside = model is not None and bool(0 <= model[0] <= width and 0 <= model[1] <= height)
    off = None if model is None else float(np.linalg.norm(model - view.pixel))
    return {
        "run_id": view.camera.run_id,
        "photo_id": view.camera.photo_id,
        "name": name_of(view.camera.key, names),
        "width": width,
        "height": height,
        "given": _rounded(view.pixel, 2),
        "model": _rounded(model, 2),
        "survey": _rounded(None if back is None else view.projected(back)[1], 2),
        "offset_px": None if off is None else round(off, 2),
        "in_front": in_front,
        "inside": inside,
    }


def _computed(folder: Path, runs_dir: Path, surveyed: dict, seen: list) -> dict:
    rec = Reconstruction(folder)
    runs = Runs(runs_dir)
    cameras, _why = cameras_of(rec, runs)  # its reasons are the accuracy tool's words
    if not cameras:
        return _unjudged("the pass kept no cameras", len(surveyed))
    said, fit, _, views, positions = control_points.judged(surveyed, seen, rec.sheet, cameras, runs)
    labels = list(positions)
    mine = np.array([positions[n] for n in labels]).reshape(-1, 3)
    theirs = np.array([surveyed[n] for n in labels]).reshape(-1, 3)
    # Where the fit that left a point out has the survey's position, in the model.
    fits = control_points.left_out_fits(labels, mine, theirs)
    survey_at = {label: f.back(surveyed[label]) for label, f in fits.items()}
    sightings = {
        label: [
            _sighting(v, runs, positions.get(label), survey_at.get(label))
            for v in sorted(views.get(label, []), key=lambda v: v.camera.key)
        ]
        for label in surveyed
    }
    left = (said.get("leave_one_out") or {}).get("per_point") or {}
    rows = []
    for label, found in said["per_point"].items():
        why = found.get("not_measured")
        if not why and label not in left and said["usable_points"] >= LEAST_FOR_FIGURE:
            why = "no fit without it"
        rows.append(
            {
                "label": label,
                "photographs": found.get("photographs"),
                "error": left.get(label),
                "why": why,
                "usable": "not_measured" not in found,
                "at": _rounded(positions.get(label), 6),
                "survey_at": _rounded(survey_at.get(label), 6),
            }
        )
    error = None
    if left:
        values = np.array(list(left.values()))
        error = {
            "median": float(np.median(values)),
            "max": float(values.max()),
            "points": len(values),
        }
    state = "figure" if error else "fit" if fit else "none"
    why = None
    if not fit:
        why = said["not_measured"]
    elif not error:
        why = said["leave_one_out"]["not_measured"]
    out = said["observations_left_out"]
    return {
        "state": state,
        "why": why,
        "points_given": len(surveyed),
        "points_usable": said["usable_points"],
        "error": error,
        "points": rows,
        "left_out": {"total": len(out), "first": out[:MOST_LISTED]},
        "ambiguous_names": said["ambiguous_names"][:MOST_LISTED],
        "unknown_labels": sorted({label for _, label, _ in seen} - set(surveyed))[:MOST_LISTED],
        # Units of the points for one unit of the model, by the fit.
        "model_unit_in_points": fit.scale if fit else None,
        "sightings": sightings,
    }


def judged(project: Project, folder: Path | None) -> dict | None:
    """The result for one full pass, kept per pass and files; None when no points are given."""
    if not _present(project):
        return None
    try:
        points, observations = _read(project, POINTS), _read(project, OBSERVATIONS)
        surveyed, seen = _parsed(points, observations)
    except (OSError, ValueError) as exc:
        return _unjudged(str(exc), 0)
    if folder is None:
        return _unjudged(_NOT_FULL, len(surveyed))
    runs_dir = project.runs_dir
    key = (
        hashlib.sha256(json.dumps([points, observations]).encode()).hexdigest(),
        _stamp(folder / "datasheet.json"),
        _stamp(folder / "cameras.json"),
        *(_stamp(p) for p in sorted(runs_dir.glob("*/images.json"))),
    )
    with _cache_lock:
        if key in _cache:
            _cache.move_to_end(key)
            return _cache[key]
    try:
        found = _computed(folder, runs_dir, surveyed, seen)
    except Exception:  # a pass that came in with an archive, or one a library refuses
        log.warning("%s: its check points are not judged", folder, exc_info=True)
        return _unjudged(_UNREADABLE, len(surveyed))
    with _cache_lock:
        _cache[key] = found
        while len(_cache) > _CACHED:
            _cache.popitem(last=False)
    return found


def size_said(result: dict, unit: str, factor: float | None) -> dict:
    """How the model's own size compares with the points'; `factor` is the metres a unit of the
    model is shown as, None where it has no size."""
    fitted = result["model_unit_in_points"]
    if fitted is None:
        return {"state": "no-fit", "percent": None}
    if factor is None:
        return {"state": "no-size", "percent": None}
    if unit == "unknown":
        return {"state": "unit-unknown", "percent": None}
    points_m = fitted * scale.UNITS[unit]
    return {"state": "compared", "percent": (factor / points_m - 1) * 100}


def _length(value: float) -> str:
    """Two figures, never in powers of ten."""
    return np.format_float_positional(float(f"{value:.2g}"), trim="-")


def limit_line(result: dict, unit: str) -> str:
    """The datasheet's line about an accuracy check, for what reads limits as sentences (the
    phone, a share, an agent). The Studio's report says the same in full."""
    words = _UNIT_WORDS[unit]
    if result["state"] == "figure":
        error = result["error"]
        many = f"{error['points']} of {result['points_given']}"
        median, largest = _length(error["median"]), _length(error["max"])
        figures = (
            f"{median} typical (median), {largest} largest, {words}"
            if unit == "unknown"
            else f"{median} {words} typical (median), {largest} {words} largest"
        )
        return f"Checked at {many} surveyed points, each by a fit that left it out: {figures}."
    if result["points_usable"] is None:
        return f"No accuracy check: {result['why']}."
    return (
        f"No accuracy check: {result['points_usable']} of {result['points_given']} surveyed points"
        f" could be used, and a figure independent of the fit needs {LEAST_FOR_FIGURE}."
        if result["points_usable"] < LEAST_FOR_FIGURE
        else f"No accuracy check: {result['why']}."
    )


def in_sheet(project: Project, folder: Path | None, sheet: dict) -> dict:
    """A datasheet as served: where points are given, the "No accuracy check" line of its limits
    says what they say."""
    limits = sheet.get("limits")
    result = judged(project, folder) if isinstance(limits, list) else None
    if result is None:
        return sheet
    line = limit_line(result, (given(project) or {}).get("unit", "unknown"))
    unchecked = measure_api._UNCHECKED  # the one sentence, kept there
    said = [line if text == unchecked else text for text in limits]
    return {**sheet, "limits": said if unchecked in limits else [line, *said]}


class GivenBody(BaseModel):
    model_config = {"extra": "forbid"}

    points: str | None = Field(None, max_length=MOST_BYTES)
    observations: str | None = Field(None, max_length=MOST_BYTES)
    unit: Literal["m", "mm", "ft", "unknown"]


def _add_photographs_route(
    router: APIRouter,
    project_of: Callable[[str], Project],
    named_pass: Callable[[Request, Project, str | None], Path | None],
) -> None:
    @router.get("/projects/{project_id}/check-points/photographs")
    def check_points_photographs(
        request: Request, project_id: str, point: str, reconstruction: str | None = None
    ) -> dict:
        project = project_of(project_id)
        folder = named_pass(request, project, reconstruction)
        if folder is not None:
            project.layout.require("results")
        folder = folder or project.latest_reconstruction("full", status="done")
        result = judged(project, folder)
        if result is None or all(row["label"] != point for row in result["points"]):
            why = result["why"] if result and not result["points"] else "no such check point"
            raise HTTPException(404, why)
        return {
            "label": point,
            "reconstruction": folder.name,
            "photographs": result["sightings"][point],
        }


def add_routes(
    router: APIRouter,
    project_of: Callable[[str], Project],
    runtime: Callable[[Project], ProjectRuntime],
    owner: list,
    named_pass: Callable[[Request, Project, str | None], Path | None],
) -> None:
    def answer(project: Project, folder: Path | None) -> dict:
        kept = given(project)
        out = {"given": kept, "reconstruction": folder.name if folder else None}
        result = judged(project, folder)
        if kept is None or result is None:
            return out | {"result": None, "limit": None}
        factor = None
        if folder is not None:
            scales = measure_api.Scales(project, runtime(project).snapshot)
            factor = scales.effective(folder.name)["factor"]
        size = size_said(result, kept["unit"], factor)
        kept_back = ("model_unit_in_points", "sightings")
        shown = {k: v for k, v in result.items() if k not in kept_back}
        return out | {
            "result": shown | {"size": size},
            "limit": limit_line(result, kept["unit"]),
        }

    @router.get("/projects/{project_id}/check-points")
    def check_points(request: Request, project_id: str, reconstruction: str | None = None) -> dict:
        project = project_of(project_id)
        folder = named_pass(request, project, reconstruction)
        if folder is not None:
            project.layout.require("results")
        return answer(project, folder)

    @router.put("/projects/{project_id}/check-points", dependencies=owner)
    def check_points_give(request: Request, project_id: str, body: GivenBody) -> dict:
        project = project_of(project_id)
        try:
            put(project, body.points, body.observations, body.unit)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        return answer(project, named_pass(request, project, None))

    @router.delete("/projects/{project_id}/check-points", dependencies=owner)
    def check_points_remove(project_id: str) -> dict:
        if not remove(project_of(project_id)):
            raise HTTPException(404, "no check points were given")
        return {"deleted": True}

    _add_photographs_route(router, project_of, named_pass)
