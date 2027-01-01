"""Surveyed points given to a project: which place the model, which check it, and the error at
them (PRD-0004, ADR-0048, ADR-0049).

The files are kept as they were given under the project's `references/check_points/`, with each
point's role and the marks made by hand (ADR-0050) beside them, so that a backup carries them. The
figures and the placement are computed here, on request, from a full pass's stored cameras by the
ruler's own computing; nothing of the pass is rewritten but its record."""

from __future__ import annotations

import hashlib
import json
import logging
import math
import threading
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import numpy as np
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from recon.capture_set import YUP_TO_ZUP
from recon.project import Project, measure, scale
from recon.project.store import atomic_write, now_iso
from recon.ruler import control_points, lengths, names
from recon.ruler.load import Reconstruction, Runs, cameras_of
from recon.safe import UnsafeNameError
from recon.service import hand_marks, pass_record, point_words, products
from recon.service.runtime import ProjectRuntime
from recon.similarity import spread

log = logging.getLogger("recon.service")

FOLDER = "references/check_points"
POINTS, OBSERVATIONS, GIVEN = "points.csv", "observations.csv", "given.json"
ROLES_FILE = "roles.json"
_PLACEMENT_FRAME = (
    "survey = origin + matrix x (x, y, z, 1) for a point of the OBJ, PLY or GLB file here (y up,"
    " in the file's own units). STL and 3MF files are prints, moved and sized for the bed: the"
    " matrix does not apply to them."
)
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
_UNKEPT = "the kept file could not be read"
_UNRECORDED = (
    "the errors are not shown: this project's folder cannot be written, and showing them could not"
    " be recorded"
)
_UNREAD_MARKS = (
    f"the errors are not shown: {hand_marks.FILE} cannot be read, and showing them could not be"
    " recorded"
)
# What of a photograph's record the computing reads.
_READ = ("source_name", "name", "width", "height", "pose", "intrinsics", "tracking_state")
# No agreement of sizes is said finer than this, whatever the points resolve.
_LEAST_PERCENT = 0.05
_UNJUDGED = "cannot be judged: the other points lie nearly on a line"
_NEAR_LINE_SAID = (
    "The points lie nearly on a line: the figure says nothing of the model away from that line."
)
_NO_SIZE = (
    "The model has no size. The comparison sized it for this check only; the model itself still"
    " has no size."
)
_UNIT_UNKNOWN = (
    "The unit of the points is not given, so the model's size is not compared with theirs:"
    " the fit sized the model for this check only."
)
# Kept with a result for the words made of it, and not served.
_PRIVATE = (
    "model_unit_in_points",
    "size_floor_percent",
    "sightings",
    "relative",
    "placement",
    "errors",
    "left_out_errors",
    "marked",
    "hand_sightings",
    "withheld",
)

# The products of the fused surface, and what a person calls each kind.
_FUSED = ("mesh", "mesh_ply", "mesh_textured")
_KINDS = {
    "mesh_dense": "dense mesh",
    "points": "point cloud",
    "splat": "splat",
    "mesh": "fused mesh",
    "mesh_textured": "textured mesh",
}
_MOST_CACHED = 64
_passes: dict[str, int] = {}  # the full passes of each project last recorded
_noting: dict[str, threading.Lock] = {}
_recording: list[threading.Thread] = []
_due: set[str] = set()  # projects whose records are asked for and not yet begun

_cache: OrderedDict[tuple, dict] = OrderedDict()
_cache_lock = threading.Lock()
_computing: dict[str, threading.Lock] = {}  # one computation at a time per project
_write_lock = threading.Lock()


def _file(project: Project, name: str, write: bool = False) -> Path:
    return project.layout.file(f"{FOLDER}/{name}", write=write)


def _parsed(points: str, observations: str) -> tuple[dict, list]:
    """The files, or ValueError with the sentence that says what is wrong. The observations may be
    empty: the points are then still to be marked."""
    for text, source in ((points, "points file"), (observations, "observations file")):
        if len(text.encode("utf-8", "replace")) > MOST_BYTES:
            raise ValueError(f"{source}: larger than {MOST_BYTES >> 20} MB")
    surveyed = control_points.parse_points(points, "points file")
    seen = control_points.parse_observations(observations, "observations file")
    if not surveyed:
        raise ValueError("points file: it holds no point")
    if len(surveyed) > MOST_POINTS:
        raise ValueError(f"points file: more than {MOST_POINTS} points")
    if len(seen) > MOST_OBSERVATIONS:
        raise ValueError(f"observations file: more than {MOST_OBSERVATIONS} observations")
    return surveyed, seen


def _read(project: Project, name: str) -> str:
    """A kept file's text. ValueError in fixed words: an exception's own can name a folder, and
    with it a person, and the sentence reaches a share."""
    try:
        path = _file(project, name)
        large = path.stat().st_size > MOST_BYTES
        text = "" if large else path.read_bytes().decode("utf-8-sig")
    except (OSError, UnicodeError, UnsafeNameError):
        raise ValueError(_UNKEPT) from None
    if large:
        raise ValueError(f"{name}: larger than {MOST_BYTES >> 20} MB")
    return text


def _present(project: Project) -> bool:
    try:
        return _file(project, POINTS).is_file()
    except (OSError, ValueError):  # a link out of the project: nothing of it is read
        return False


def _kept_roles(project: Project) -> tuple[dict | None, str | None]:
    """The kept roles, and why a kept file (one that came in with an archive) cannot be used."""
    try:
        if not _file(project, ROLES_FILE).is_file():
            return None, None
    except (OSError, ValueError):  # its words can name a folder
        return None, _UNKEPT
    try:
        return control_points.parse_roles(_read(project, ROLES_FILE), ROLES_FILE), None
    except ValueError as exc:  # fixed words, of the read and of the parse
        return None, str(exc)


@dataclass(frozen=True)
class Inputs:
    """What was given to the project: the two files and the marks made by hand."""

    points: str
    observations: str
    surveyed: dict
    seen: list  # the observations file's rows
    marks: list[dict]
    served: list[str]  # points whose error an answer has carried
    removed_late: list[str]  # of those, the ones a hand mark was then removed from
    marks_error: str | None


def _observations(project: Project) -> str:
    return _read(project, OBSERVATIONS) if _file(project, OBSERVATIONS).is_file() else ""


def read_marks(project: Project) -> tuple[list[dict], list[str], list[str], str | None]:
    """The marks made by hand, the points served, those unmarked since, and why the file cannot
    be used."""
    try:
        if not _file(project, hand_marks.FILE).is_file():
            return [], [], [], None
    except (OSError, ValueError):
        return [], [], [], _UNKEPT
    try:
        return *hand_marks.parse(_read(project, hand_marks.FILE)), None
    except ValueError as exc:  # fixed words, of the read and of the parse
        return [], [], [], str(exc)


def note_served(project: Project, labels: list[str]) -> str | None:
    """Records, before an answer goes, the points whose error against the survey it carries: a
    mark changed afterwards is not independent of it. None when it is recorded, else why it could
    not be: the errors are then not to be served."""
    if not labels:
        return None
    try:
        with _write_lock:
            marks, served, removed, error = read_marks(project)
            if error:
                return _UNREAD_MARKS
            if not set(labels) <= set(served):
                write_marks(project, marks, sorted(set(served) | set(labels)), removed)
    except Exception:  # a location that is away, read-only or full
        log.warning("what was served of the check points was not recorded", exc_info=True)
        return _UNRECORDED
    return None


def _errors_in(result: dict) -> list[str]:
    return [r["label"] for r in result["points"] if r["error"] is not None]


def _served(project: Project, result: dict) -> dict:
    """`result` as it may be served: without every figure against the survey where serving them
    could not be recorded."""
    why = note_served(project, _errors_in(result))
    if why is None:
        return result
    points = [
        r | {"error": None, "survey_at": None} | ({"far": False} if "far" in r else {})
        for r in result["points"]
    ]
    out = result | {
        "withheld": why,
        "state": "fit" if result["state"] == "figure" else result["state"],
        "why": why,
        "error": None,
        "misfit": None,
        "size_floor_percent": None,
        "points": points,
        "sightings": {
            n: [s | {"survey": None} for s in found] for n, found in result["sightings"].items()
        },
    }
    if "placement" in result:
        out |= {"relative": None, "errors": {}, "left_out_errors": {}}
        out["placement"] = result["placement"] | {"error": None, "checked": False, "far": []}
    return out


def _inputs(project: Project) -> Inputs:
    """Everything that says where the points are; ValueError where the points or the observations
    cannot be read. Marks that cannot be read are left out and said."""
    try:
        points, observations = _read(project, POINTS), _observations(project)
    except UnsafeNameError:
        raise ValueError(_UNKEPT) from None
    surveyed, seen = _parsed(points, observations)
    return Inputs(points, observations, surveyed, seen, *read_marks(project))


def write_marks(
    project: Project, marks: list[dict], served: list[str] = (), removed: list[str] = ()
) -> None:
    text = hand_marks.text_of(marks, served, removed)
    if len(text.encode()) > MOST_BYTES:
        raise ValueError(f"more marks than {hand_marks.FILE} holds")
    atomic_write(_file(project, hand_marks.FILE, write=True), text.encode())


def default_split(
    surveyed: dict, seen: list, kept: dict | None = None, hold: bool = True, every: bool = False
) -> dict:
    """Each point's role, never from what was marked by hand, so that the order of marking has no
    say. Of the points the file sees twice, as ADR-0049 says; with `every`, each other label is
    then given one too (ADR-0050)."""
    roles = control_points.default_roles(surveyed, seen, kept, hold)
    if every:
        roles = control_points.default_roles(surveyed, seen, roles, hold, every=True)
    return roles


def _every(project: Project, surveyed: dict, seen: list, kept: dict | None) -> bool:
    """Whether every label has a role: the points are to be marked by hand, having no file, or one
    the file does not see twice has a role already or a hand mark that fits."""
    once = set(surveyed) - set(control_points.candidates(surveyed, seen))
    if not seen or once & set(kept["roles"] if kept else ()):
        return True
    return bool(once & hand_marks.usable_labels(project, read_marks(project)[0], surveyed))


def keep_roles(project: Project, surveyed: dict, seen: list) -> None:
    """Once a hand mark has given every label a role, the roles are kept, so that they do not go
    with the mark; under the write lock."""
    kept, error = _kept_roles(project)
    if error or not _every(project, surveyed, seen, kept):
        return
    now = roles_in_force(project, surveyed, seen)
    if kept is None or set(now["roles"]) - set(kept["roles"]):
        _write_roles(project, now["placed"], now["chosen"], now["roles"], now["coords"],
                     surveyed, now["by_hand"])  # fmt: skip


def roles_in_force(project: Project, surveyed: dict, seen: list) -> dict:
    """Each point's role as it stands: the kept roles, with any point they do not name assigned.
    Where nothing was kept the model is not placed, and the roles are what placing would give."""
    kept, error = _kept_roles(project)
    every = _every(project, surveyed, seen, kept)
    default = default_split(surveyed, seen, every=every)
    if kept is None:
        roles, chosen, coords, by_hand = default, "default", {}, {}
    else:
        chosen, coords, by_hand = kept["chosen"], kept["coords"], kept["by_hand"]
        # A person who holds no point back has not asked for the new ones to be held.
        hold = not (chosen == "person" and "check" not in kept["roles"].values())
        roles = default_split(surveyed, seen, kept["roles"], hold, every)
    changed = [
        label
        for label, value in coords.items()
        if label in surveyed and value != control_points.coordinates_hash(surveyed[label])
    ]
    moved = {n: r for n, r in by_hand.items() if roles.get(n) == r and default.get(n) != r}
    return {
        "placed": bool(kept and kept["placed"]),
        "chosen": chosen,
        "roles": roles,
        "coords": coords,
        "by_hand": by_hand,
        "changed": sorted(changed),
        "moved": moved,
        "error": error,
    }


def _write_roles(
    project: Project,
    placed: bool,
    chosen: str,
    roles: dict,
    coords: dict,
    surveyed: dict,
    by_hand: dict | None = None,
) -> None:
    """`coords` are the hashes roles were given at; a point without one gets today's. `by_hand`
    is what the person changed, as their own record."""
    said = {
        "format": 1,
        "placed": placed,
        "chosen": chosen,
        "roles": roles,
        "coords": {n: coords.get(n) or control_points.coordinates_hash(surveyed[n]) for n in roles},
        "by_hand": by_hand or {},
    }
    atomic_write(_file(project, ROLES_FILE, write=True), json.dumps(said).encode())


def set_roles(project: Project, placed: bool, changes: dict[str, str] | None) -> None:
    """Whether the points place the model, and roles changed by hand; `changes` None restores the
    default. LookupError where no points were given, ValueError for what cannot be set."""
    with _write_lock:
        if not _present(project):
            raise LookupError("no check points were given")
        inputs = _inputs(project)
        surveyed, seen = inputs.surveyed, inputs.seen
        for label, role in (changes or {}).items():
            if label not in surveyed:
                raise ValueError(f"there is no point {label!r}")
            if role not in control_points.ROLES:
                raise ValueError("a role is control, check or aside")
        now = roles_in_force(project, surveyed, seen)
        every = _every(project, surveyed, seen, _kept_roles(project)[0])
        default = default_split(surveyed, seen, every=every)
        if changes is None:
            roles, chosen, coords, by_hand = default, "default", {}, {}
        else:
            roles = dict(sorted((now["roles"] | changes).items()))
            chosen, by_hand = now["chosen"], now["by_hand"]
            if changes:
                by_hand = {n: r for n, r in (by_hand | changes).items() if default.get(n) != r}
                chosen = "person" if by_hand else "default"
            coords = {n: v for n, v in now["coords"].items() if n not in changes}
        _write_roles(project, placed, chosen, roles, coords, surveyed, by_hand)
    project.log(f"check points: {'placing the model' if placed else 'not placing the model'}")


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
    unit = said.get("unit")
    unit = unit if isinstance(unit, str) and unit in _UNIT_WORDS else "unknown"
    at = said.get("given_at")
    out = {"unit": unit, "given_at": at if isinstance(at, str) else None, "error": None}
    try:
        inputs = _inputs(project)
    except (OSError, ValueError) as exc:
        return out | {"points": 0, "observations": 0, "error": str(exc)}
    return out | {"points": len(inputs.surveyed), "observations": len(inputs.seen)}


def put(project: Project, points: str | None, observations: str | None, unit: str) -> None:
    """Keeps the files; one not sent stays as it was. The observations may be empty or never
    given. ValueError, and nothing changed, when what would be kept cannot be read."""
    with _write_lock:
        first = not _present(project)
        if points is None and first:
            raise ValueError("give the points file")
        texts = {}
        for name, sent in ((POINTS, points), (OBSERVATIONS, observations)):
            if sent is None:
                sent = _read(project, name) if name == POINTS else _observations(project)
            texts[name] = sent.removeprefix("\ufeff")
        surveyed, seen = _parsed(texts[POINTS], texts[OBSERVATIONS])
        for name, sent in ((POINTS, points), (OBSERVATIONS, observations)):
            if sent is not None:
                atomic_write(_file(project, name, write=True), texts[name].encode())
        said = {"unit": unit, "given_at": now_iso()}
        atomic_write(_file(project, GIVEN, write=True), json.dumps(said).encode())
        # Files given from now on place the model at once. A project that already had points is
        # not placed until the person asks (ADR-0049).
        kept, _ = _kept_roles(project)
        if first:
            roles = default_split(surveyed, seen, every=not seen)
            _write_roles(project, True, "default", roles, {}, surveyed)
        elif kept is not None:
            roles = roles_in_force(project, surveyed, seen)["roles"]
            # Under the default choice, points added or gone give the default afresh: the check
            # points of the old set alone would all fall among the new ones.
            found = set(control_points.candidates(surveyed, seen))
            others = found - set(kept["roles"]) or set(kept["roles"]) - set(surveyed)
            if not seen:  # no file to take candidates from: every label is one
                others = set(kept["roles"]) != set(surveyed)
            if kept["chosen"] == "default" and others:
                every = _every(project, surveyed, seen, kept)
                roles = default_split(surveyed, seen, every=every)
            _write_roles(project, kept["placed"], kept["chosen"], roles, kept["coords"],
                         surveyed, kept["by_hand"])  # fmt: skip
    project.log(f"check points given: {len(surveyed)} points, {len(seen)} observations")


def remove(project: Project) -> bool:
    with _write_lock:
        found = [
            p
            for n in (POINTS, OBSERVATIONS, GIVEN, ROLES_FILE, hand_marks.FILE)
            if (p := _file(project, n, True)).exists()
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
        "size_floor_percent": None,
        "misfit": None,
        "near_line": False,
        "sightings": {},
        "marked": {},
        "hand_sightings": [],
    }


def _rounded(values: np.ndarray | None, places: int) -> list[float] | None:
    return None if values is None else [round(float(v), places) for v in values]


def _sighting(view, runs: Runs, point: np.ndarray | None, back: np.ndarray | None) -> dict:
    """One photograph that sees a point: where the person gave it, and where the model and the
    survey put it, in pixels of the photograph at its full size."""
    in_front, model = (None, None) if point is None else view.projected(point)
    width, height = view.size
    inside = model is not None and bool(0 <= model[0] <= width and 0 <= model[1] <= height)
    off = None if model is None else float(np.linalg.norm(model - view.pixel))
    return {
        "run_id": view.camera.run_id,
        "photo_id": view.camera.photo_id,
        "name": names.name_of(view.camera.key, runs),
        "width": width,
        "height": height,
        "given": _rounded(view.pixel, 2),
        "model": _rounded(model, 2),
        "survey": _rounded(None if back is None else view.projected(back)[1], 2),
        "offset_px": None if off is None else round(off, 2),
        "in_front": in_front,
        "inside": inside,
    }


def _basis(folder: Path, runs_dir: Path) -> str:
    """What of the runs' records a pass's figures rest on, as one hash: a photograph stored
    since, that the pass knows nothing of, changes nothing."""
    rec = Reconstruction(folder)
    runs = Runs(runs_dir)
    cameras, _why = cameras_of(rec, runs)
    keys = {c.key for c in cameras or []}
    if cameras:
        keys |= set(names.given(rec.sheet, runs, cameras))
    read = []
    for key in sorted(keys, key=str):
        record = runs.record(key)
        said = None if record is None else [record.get(f) for f in _READ] + ["depth" in record]
        read.append([key, said])
    return hashlib.sha256(json.dumps(read, sort_keys=True, default=str).encode()).hexdigest()


def _round_up(value: float) -> float:
    """To two figures, never downwards."""
    if not value > 0:
        return 0.0
    step = 10.0 ** (math.floor(math.log10(value)) - 1)
    return math.ceil(value / step - 1e-9) * step


def _marked_by(views: dict, by_hand: set) -> dict:
    """For each point, how many photographs hold a mark, and whose the marks are."""
    out = {}
    for label, found in views.items():
        hands = sum((v.camera.key, label) in by_hand for v in found)
        by = "hand" if hands == len(found) else "both" if hands else "file"
        out[label] = {"marks": len(found), "by": by}
    return out


def _computed(
    folder: Path,
    runs_dir: Path,
    surveyed: dict,
    seen: list,
    plan: dict | None = None,
    hand: list | tuple = (),
) -> dict:
    """The figures of one pass; `plan` is each point's role where the points place the model."""
    rec = Reconstruction(folder)
    runs = Runs(runs_dir)
    cameras, _why = cameras_of(rec, runs)  # its reasons are the accuracy tool's words
    if not cameras:
        return _unjudged("the pass kept no cameras", len(surveyed))
    said, fit, _, views, positions = control_points.judged(
        surveyed, seen, rec.sheet, cameras, runs, keyed=hand
    )
    labels = list(positions)
    mine = np.array([positions[n] for n in labels]).reshape(-1, 3)
    theirs = np.array([surveyed[n] for n in labels]).reshape(-1, 3)
    placement = None
    if plan is not None:
        up = control_points.cameras_up(cameras)
        placement = control_points.placed(surveyed, positions, plan, up)
        fits = placement["fits"]
    else:
        # Where the fit that left a point out has the survey's position, in the model.
        fits = control_points.left_out_fits(labels, mine, theirs) if fit else {}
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
                "pixels": found.get("triangulation_reprojection_px"),
            }
        )
    if placement is None:
        _say_unjudged(rows, control_points.unjudged(labels, theirs))
    error = _figure(left)
    by_hand = {(key, label) for key, label, *_ in hand}
    marked = _marked_by(views, by_hand)
    sighted_by_hand = sorted(
        (v.camera.run_id, v.camera.photo_id, label)
        for label, found in views.items()
        for v in found
        if (v.camera.key, label) in by_hand
    )
    near_line, floor = False, None
    if fit:
        used = np.array([surveyed[label] for label, f in said["per_point"].items()
                         if "not_measured" not in f])  # fmt: skip
        axes = np.linalg.svd(used - used.mean(axis=0), compute_uv=False)
        near_line = bool(axes[1] < control_points.NEAR_LINE * axes[0])
        # The size is known no finer than a left-out point is, across the points' spread.
        if error and (wide := spread(used)) > 0:
            floor = _round_up(max(_LEAST_PERCENT, 100 * error["median"] / wide))
    state = "figure" if error else "fit" if fit else "none"
    why = None
    if not fit:
        why = said["not_measured"]
    elif not error:
        why = said["leave_one_out"]["not_measured"]
    out = said["observations_left_out"]
    found = {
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
        "size_floor_percent": floor,
        "misfit": said.get("misfit"),
        "near_line": near_line,
        "marked": marked,
        "hand_sightings": sighted_by_hand,
    }
    return found if placement is None else _as_placed(found, placement, surveyed, positions, plan)


def _figure(left: dict[str, float]) -> dict | None:
    if not left:
        return None
    values = np.array(list(left.values()))
    return {"median": float(np.median(values)), "max": float(values.max()), "points": len(values)}


def _say_unjudged(rows: list[dict], labels: list[str]) -> None:
    for row in rows:
        if row["usable"] and row["label"] in labels:
            row["why"] = _UNJUDGED


def _as_placed(found: dict, placement: dict, surveyed: dict, positions: dict, plan: dict) -> dict:
    """The result of a model placed on its control points: the figures are the check points',
    and no error of a control point stands beside them unless it stands out."""
    held = bool(placement["given"]["check"])
    for row in found["points"]:
        label = row["label"]
        error = placement["errors"].get(label, placement["aside_errors"].get(label))
        if error is None and (not held or label in placement["far"]):
            error = placement["left_out"].get(label)
        row |= {"role": plan.get(label), "error": error, "far": label in placement["far"]}
        if error is None:
            row["survey_at"] = None
        if not row["usable"]:
            continue
        row["why"] = None
    _say_unjudged(found["points"], placement["unjudged"])
    fit, relative, origin = placement["fit"], None, None
    control = [surveyed[n] for n in placement["used"]["control"]]
    if fit is not None:
        origin = np.floor(np.mean(control, axis=0))
    if placement["checked"]:
        wide = spread(np.array([surveyed[n] for n in positions]))
        relative = placement["error"]["median"] / wide if wide > 0 else None
    error = placement["error"]
    why = placement["why"]
    return found | {
        "state": "figure" if error else "fit" if fit else "none",
        "why": why,
        "error": error,
        "model_unit_in_points": fit.scale if fit else None,
        "misfit": placement["misfit"],
        "near_line": False,
        "size_floor_percent": None,
        "relative": relative,
        "placement": {
            "state": placement["state"],
            "why": why,
            "checked": placement["checked"],
            "controls": _counted(placement, "control"),
            "checks": _counted(placement, "check"),
            "aside": placement["given"]["aside"],
            "up": _rounded(placement["up"], 9),
            "fit": _transform(placement["state"], fit, origin),
            "origin": None if placement["state"] != "placed" else origin.tolist(),
            "far": placement["far"],
            "flipped": placement["flipped"],
            "error": error,
        },
        "errors": placement["errors"],
        "left_out_errors": placement["left_out"],
    }


def _transform(state: str, fit, origin) -> dict | None:
    """The similarity as it is served and recorded; where the points only size the model, the
    turn and the place of a fit on a line are arbitrary and are not said."""
    if fit is None:
        return None
    placed = state == "placed"
    return {
        "scale": fit.scale,
        "rotation": fit.turn.tolist() if placed else None,
        "translation": (fit.shift - origin).tolist() if placed else None,
    }


def _counted(placement: dict, role: str) -> dict:
    return {"given": len(placement["given"][role]), "used": len(placement["used"][role])}


def waiting_words(points: int) -> str:
    what = "point waits" if points == 1 else "points wait"
    return f"{points} {what} to be marked in the photographs"


def _marked_rows(project: Project, inputs: Inputs, folder: Path, runs_dir: Path) -> list:
    """The hand marks of `inputs` as they stand, for the pass in `folder`."""
    if not inputs.marks:
        return []
    runs = Runs(runs_dir)
    return hand_marks.merged(project, inputs.surveyed, [], inputs.marks, runs, [])


def judged(project: Project, folder: Path | None) -> dict | None:
    """The result for one full pass, kept per pass and files; None when no points are given."""
    if not _present(project):
        return None
    try:
        inputs = _inputs(project)
    except (OSError, ValueError) as exc:
        return _unjudged(str(exc), 0)
    surveyed, seen = inputs.surveyed, inputs.seen
    if folder is None:
        return _unjudged(_NOT_FULL, len(surveyed))
    now = roles_in_force(project, surveyed, seen)
    plan = now["roles"] if now["placed"] else None
    runs_dir = project.runs_dir
    with _cache_lock:
        computing = _computing.setdefault(str(project.path), threading.Lock())
    # The datasheet and the report ask at once: the second waits and takes the first's answer.
    with computing:
        try:
            rows = _marked_rows(project, inputs, folder, runs_dir)
            hand = hand_marks.keyed(rows)
            if not seen and not hand:
                return _unjudged(waiting_words(len(surveyed)), len(surveyed))
            said = [inputs.points, inputs.observations, plan, inputs.marks]
            # What the catalog says of a marked photograph can change under the same files.
            said.append(sorted([r.key, r.label, r.unused or ""] for r in rows))
            key = (
                hashlib.sha256(json.dumps(said).encode()).hexdigest(),
                _stamp(folder / "datasheet.json"),
                _stamp(folder / "cameras.json"),
                _basis(folder, runs_dir),
            )
            with _cache_lock:
                if key in _cache:
                    _cache.move_to_end(key)
                    return _cache[key]
            found = _computed(folder, runs_dir, surveyed, seen, plan, hand)
        except Exception:  # a pass that came in with an archive, or one a library refuses
            log.warning("%s: its check points are not judged", folder, exc_info=True)
            return _unjudged(_UNREADABLE, len(surveyed))
        with _cache_lock:
            # One entry a pass, and room for every pass of a project.
            for old in [k for k in _cache if k[1][0] == key[1][0]]:
                del _cache[old]
            _cache[key] = found
            room = min(_MOST_CACHED, max([_CACHED, *_passes.values()]))
            while len(_cache) > room:
                _cache.popitem(last=False)
    return found


def _apart(folder: Path) -> tuple[str, ...] | None:
    """The kinds of a pass's products, where the cameras, and so a placement, do not share a
    frame with its fused surface: the solve has a frame of its own, or could not be put in the
    device's. None where the pass has one frame."""
    sheet = products.document(folder / "datasheet.json")
    listed = sheet.get("products")
    entries = {
        p["kind"]: p
        for p in (listed if isinstance(listed, list) else [])
        if isinstance(p, dict) and isinstance(p.get("kind"), str)
    }
    if "mesh" not in entries:  # no fused surface: all of it is the cameras'
        return None
    sfm = sheet.get("sfm") if isinstance(sheet.get("sfm"), dict) else {}
    mesh = sheet.get("mesh") if isinstance(sheet.get("mesh"), dict) else {}
    fused = entries["mesh"].get("frame")
    apart = "scale" in sfm or "upright" in sfm or sfm.get("frame_from") == "none"
    for kind, entry in entries.items():
        if kind not in _FUSED:
            apart |= entry.get("frame") not in (None, fused)
            apart |= entry.get("unit") == "model units" and mesh.get("unit") == "m"
    return tuple(entries) if apart else None


def _covers(kinds: tuple[str, ...]) -> str:
    """Which products a placement of a pass with two frames covers, and which not."""
    inside = [f"the {name}" for k, name in _KINDS.items() if k in kinds and k not in _FUSED]
    outside = [f"the {name}" for k, name in _KINDS.items() if k in kinds and k in _FUSED]
    why = f"{'it was' if len(outside) == 1 else 'they were'} built in another frame."
    others = outside[0] if len(outside) == 1 else f"{', '.join(outside[:-1])} or {outside[-1]}"
    if not inside:
        return f"The placement covers no product of this pass, not {others}: {why}"
    return f"The placement covers {point_words.listed(inside)}, not {others}: {why}"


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


def size_words(size: dict, floor: float | None) -> str:
    """What the report and the one line say of the model's size; `floor` is the finest agreement
    in percent that the points can resolve, None without a figure."""
    if size["state"] == "no-size":
        return _NO_SIZE
    if size["state"] == "unit-unknown":
        return _UNIT_UNKNOWN
    if size["state"] != "compared":
        return ""
    percent = size["percent"]
    if floor is None and abs(percent) < _LEAST_PERCENT:
        return "These points cannot say how closely the model's size and theirs agree."
    if floor is not None and abs(percent) < floor:
        return f"The model's size and the points' agree within {_length(floor)}%."
    direction = "larger" if percent > 0 else "smaller"
    return f"The model is {_length(abs(percent))}% {direction} than the points say."


def misfit_words(misfit: dict, unit: str) -> str:
    apart = f"{_length(misfit['rms'])} {_UNIT_WORDS[unit]}"
    if unit == "unknown":
        apart = f"{_length(misfit['rms'])} units of the points"
    return (
        f"The model does not fit these points: fitted to them as closely as it can be, they stay"
        f" {apart} apart (root mean square), {_length(100 * misfit['share'])}% of their spread."
        " Check the unit, the labels and where each point is seen."
    )


def _checked(result: dict, unit: str) -> str:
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
    if result["misfit"]:
        return misfit_words(result["misfit"], unit)
    usable = result["points_usable"]
    if usable is not None and (
        usable < 3 or (usable < LEAST_FOR_FIGURE and result["state"] == "fit")
    ):
        return (
            f"No accuracy check: {usable} of {result['points_given']} surveyed points could be"
            f" used, and a figure independent of the fit needs {LEAST_FOR_FIGURE}."
        )
    return f"No accuracy check: {result['why']}."


def _size_of(
    project: Project, folder: Path | None, result: dict, unit: str, live: Callable | None = None
) -> dict:
    """How the model's own size, without the points and without a typed distance, compares."""
    from recon.service import measure_api  # it asks this module for the points' size

    if folder is not None and _apart(folder):  # the two sizes are of two frames
        return {"state": "no-fit", "percent": None, "words": ""}
    factor = None
    if folder is not None:
        factor = measure_api.Scales(project, live).pass_scale(folder.name)
    size = size_said(result, unit, factor)
    return size | {"words": size_words(size, result["size_floor_percent"])}


def _off_placement(result: dict, now: dict) -> dict:
    """What placing would use, where the model is not placed."""
    usable = {r["label"] for r in result["points"] if r["usable"]}
    roles = {
        role: [n for n, r in now["roles"].items() if r == role] for role in control_points.ROLES
    }
    counts = {
        role: {"given": len(found), "used": len(usable & set(found))}
        for role, found in roles.items()
    }
    return {
        "state": "off",
        "why": now["error"],
        "checked": False,
        "controls": counts["control"],
        "checks": counts["check"],
        "aside": roles["aside"],
        "up": None,
        "fit": None,
        "origin": None,
        "chosen": now["chosen"],
        "moved": {},
        "changed": now["changed"],
        "line": None,
        "notes": [now["error"]] if now["error"] else [],
    }


def _hand_notes(project: Project, result: dict) -> list[str]:
    """What the report says of marks made by hand: counts and words, no label."""
    try:
        inputs = _inputs(project)
    except (OSError, ValueError):
        return []
    if inputs.marks_error:
        return [f"The marks made by hand are not used: {inputs.marks_error}."]
    if not inputs.marks and inputs.seen:
        return []
    marked = result["marked"]
    if not marked and not inputs.marks:
        return []
    now = roles_in_force(project, inputs.surveyed, inputs.seen)

    def held(role: str) -> set[str]:
        return {n for n, r in now["roles"].items() if r == role}

    # Where the points place nothing, every point is a check point.
    checks = held("check") if now["placed"] else set(inputs.surveyed)
    controls = held("control") if now["placed"] else set()
    # The points a figure is stated at: the check points, else every point with a position.
    rows = [r for r in result["points"] if r["usable"]]
    of_checks = now["placed"] and bool(checks)
    if of_checks:
        rows = [r for r in rows if r["label"] in checks]
    by = [marked[r["label"]]["by"] for r in rows if r["label"] in marked]
    # The record of a late change names no role: the roles as they stand say what it was.
    late = {m["label"] for m in inputs.marks if m["after_figure"]} | set(inputs.removed_late)
    served = set(inputs.served)
    again = len(late & checks & served)
    steered = len(late & controls) if checks & served else 0
    used = {tuple(x) for x in result["hand_sightings"]}
    ringed = sum(
        m["shown"] == "ring" and (m["run_id"], m["photo_id"], m["label"]) in used
        for m in inputs.marks
    )
    centred = sum(
        m.get(hand_marks.CENTRED, False) and (m["run_id"], m["photo_id"], m["label"]) in used
        for m in inputs.marks
    )
    waiting = sum(marked.get(n, {}).get("marks", 0) < 2 for n in inputs.surveyed)
    # Where nothing is marked at all, the first line already says it.
    what = "check point" if of_checks else "point"
    waiting = waiting if marked else 0
    return point_words.hand_notes(by, what, again, steered, ringed, waiting, centred)


def _said(
    project: Project, folder: Path | None, result: dict, unit: str, live: Callable | None = None
) -> tuple[dict, dict | None]:
    """(what is said of the size, the placement) of a result; the placement is None where no roles
    can be read, which is where the files cannot."""
    try:
        inputs = _inputs(project)
    except (OSError, ValueError):
        return _size_of(project, folder, result, unit, live), None
    now = roles_in_force(project, inputs.surveyed, inputs.seen)
    if not now["placed"]:
        off = _off_placement(result, now)
        if why := result.get("withheld"):
            off["notes"].append(f"{why[0].upper()}{why[1:]}.")
        off["notes"] += _hand_notes(project, result)
        return _size_of(project, folder, result, unit, live), off
    placement = result.get("placement")
    if placement is None:  # no full pass, or one whose cameras cannot be read
        placement = _off_placement(result, now) | {
            "state": "not-placed",
            "why": result["why"],
            "error": None,
            "far": [],
            "flipped": False,
        }
    placement = placement | {k: now[k] for k in ("chosen", "moved", "changed")}
    words = point_words.line(
        placement, unit, placement["why"], result["misfit"] and misfit_words(result["misfit"], unit)
    )
    placement["line"] = words
    placement["notes"] = point_words.notes(
        placement, unit, result.get("errors", {}), result.get("left_out_errors", {})
    ) + _hand_notes(project, result)
    size = {"state": "no-fit", "percent": None, "words": ""}
    kinds = None if folder is None else _apart(folder)
    if kinds and placement["state"] in ("placed", "size-only"):
        # The view shows the fused surface, which the survey's up is not of.
        placement |= {"up": None, "covers": _covers(kinds)}
        placement["notes"] = [placement["covers"], *placement["notes"]]
    if why := result.get("withheld"):
        # No sentence made of the errors, and no size said from the fit.
        placement["line"] = f"{why[0].upper()}{why[1:]}."
        covers = [placement["covers"]] if "covers" in placement else []
        placement["notes"] = covers + _hand_notes(project, result)
        return size, placement
    if not kinds and folder is not None and result["model_unit_in_points"] is not None:
        from recon.service import measure_api

        scales = measure_api.Scales(project, live)
        size = size_said(result, unit, scales.pass_scale(folder.name)) | {"words": ""}
        if unit != "unknown":
            size["words"] = scales.effective(folder.name, serve=False)["statement"]
    return size, placement


def limit_line(result: dict, unit: str, size: dict, placement: dict | None = None) -> str:
    """The datasheet's line about an accuracy check, for what reads limits as sentences (the
    phone, a share, an agent). The Studio's report says the same in full."""
    if placement and placement["state"] != "off":
        return point_words.limit(placement["line"], placement, size["words"])
    near = _NEAR_LINE_SAID if result["near_line"] else ""
    return " ".join(s for s in (_checked(result, unit), near, size["words"]) if s)


def in_sheet(project: Project, folder: Path | None, sheet: dict) -> dict:
    """A datasheet as served: where points are given, the "No accuracy check" line of its limits
    says what they say."""
    from recon.service import measure_api

    limits = sheet.get("limits")
    result = judged(project, folder) if isinstance(limits, list) else None
    if result is None:
        return sheet
    result = _served(project, result)
    unit = (given(project) or {}).get("unit", "unknown")
    size, placement = _said(project, folder, result, unit)
    line = " ".join([limit_line(result, unit, size, placement), *_hand_notes(project, result)])
    unchecked = measure_api._UNCHECKED  # the one sentence, kept there
    said = [line if text == unchecked else text for text in limits]
    return {**sheet, "limits": said if unchecked in limits else [line, *said]}


def _unit(project: Project) -> str:
    return (given(project) or {}).get("unit", "unknown")


def _placement_of(project: Project, folder: Path) -> tuple[dict, dict] | None:
    """(result, placement) of a full pass the points place; None where they do not, or cannot."""
    kept, _ = _kept_roles(project)
    if not (kept and kept["placed"]):
        return None
    result = judged(project, folder)
    placement = result.get("placement") if result else None
    if placement is None or placement["state"] not in ("placed", "size-only"):
        return None
    return result, placement


def points_scale(project: Project, rec: str, serve: bool = True) -> dict | None:
    """The size the control points give a full pass, in metres a unit of the model; None where
    they give none. Its uncertainty is made of the check errors: with `serve`, the figure goes
    into an answer and is recorded as served."""
    if rec == measure.PREVIEW:
        return None
    folder = project.reconstruction(rec)
    found = None if folder is None else _placement_of(project, folder)
    if found is None or (unit := _unit(project)) == "unknown" or _apart(folder):
        return None
    result, placement = found
    if serve and result["relative"] is not None:
        result = _served(project, result)
    return {
        "factor": result["model_unit_in_points"] * scale.UNITS[unit],
        "relative": result["relative"],
        "controls": placement["controls"]["used"],
    }


def level_up(project: Project, folder: Path) -> tuple[list[float], float | None] | None:
    """Up of a pass the points place, in the model's frame, and how sure in degrees: the typical
    error at the check points over the narrower spread of the control points. None where the
    points do not turn it; no degrees where no check point says how far off they are. Made from
    the size's own uncertainty, which `points_scale` records as served (ADR-0050)."""
    found = _placement_of(project, folder)
    if found is None or found[1]["state"] != "placed" or found[1]["up"] is None:
        return None
    result, placement = found
    size = points_scale(project, folder.name)
    if size is None or size["relative"] is None:
        return placement["up"], None
    try:
        inputs = _inputs(project)
    except (OSError, ValueError):
        return placement["up"], None
    roles = roles_in_force(project, inputs.surveyed, inputs.seen)["roles"]
    usable = [r["label"] for r in result["points"] if r["usable"] and r["label"] in inputs.surveyed]
    control = np.array([inputs.surveyed[n] for n in usable if roles.get(n) == "control"])
    if len(control) < 3:
        return placement["up"], None
    wide = spread(np.array([inputs.surveyed[n] for n in usable]))
    narrow = np.linalg.svd(control - control.mean(axis=0), compute_uv=False)[1]
    narrow /= np.sqrt(len(control))
    if not narrow > 0:
        return placement["up"], None
    off = size["relative"] * wide
    return placement["up"], float(np.degrees(np.arctan2(off, narrow)))


def export_placement(
    project: Project, rec: str, mm_per_unit: float | None, source: str
) -> dict | None:
    """What goes beside an exported model of a placed pass: the way from the files to the survey.
    `source` is the kind of product exported: none for one that is not in the cameras' frame, nor
    for a true size taken from another frame's."""
    folder = project.reconstruction(rec)
    found = None if folder is None else _placement_of(project, folder)
    if found is None or found[1]["state"] != "placed":
        return None
    if _apart(folder) and (source in _FUSED or mm_per_unit is not None):
        return None
    placement = found[1]
    fit = placement["fit"]
    matrix = np.eye(4)
    turn = np.array(fit["rotation"]) @ np.array(YUP_TO_ZUP)
    matrix[:3, :3] = fit["scale"] * turn / (mm_per_unit or 1.0)
    matrix[:3, 3] = fit["translation"]
    return {
        "matrix": matrix.tolist(),
        "origin": placement["origin"],
        "unit": _unit(project),
        "frame": _PLACEMENT_FRAME,
    }


def _record_block(project: Project, folder: Path) -> dict | None:
    """What a pass's record says of the points that place it."""
    found = _placement_of(project, folder)
    if found is None:
        return None
    result, placement = found
    try:
        inputs = _inputs(project)
    except (OSError, ValueError):
        return None
    now = roles_in_force(project, inputs.surveyed, inputs.seen)
    kinds = _apart(folder)
    return {
        "roles": now["roles"],
        "chosen": now["chosen"],
        **({"covers": _covers(kinds)} if kinds else {}),
        "files": {
            name: hashlib.sha256(text.encode()).hexdigest()
            for name, text in (
                ("points", inputs.points),
                ("observations", inputs.observations),
                # The marks alone: what has been served changes nothing of the figures.
                ("marks", hand_marks.text_of(inputs.marks) if inputs.marks else ""),
            )
            if text or name != "marks"
        },
        "unit": _unit(project),
        "state": placement["state"],
        "similarity": placement["fit"],
        "origin": placement["origin"],
        "figures": {
            "checked": placement["checked"],
            "error": placement["error"],
            "controls": placement["controls"],
            "checks": placement["checks"],
            "aside": placement["aside"],
            "points_given": result["points_given"],
        },
    }


def record_points(project: Project, rec: str) -> None:
    """The record of a pass says what places it now (ADR-0042); nothing where it keeps none."""
    try:
        folder = project.reconstruction(rec)
        if folder is None:
            return
        with _cache_lock:
            noting = _noting.setdefault(str(folder), threading.Lock())
        # Whoever writes last has read the points last.
        with noting:
            if pass_record.read(folder) is not None:
                pass_record.note_points(project, rec, _record_block(project, folder))
    except Exception:  # the roles are kept; the record is behind
        log.warning("the record of %s was not updated", rec, exc_info=True)


def _full_passes(project: Project) -> tuple[list[str], str | None]:
    """The project's finished full passes, and the one that is shown."""
    with project.db() as conn:
        sql = "select id from reconstructions where kind = 'full' and status = 'done'"
        found = [row["id"] for row in conn.execute(sql)]
    with _cache_lock:
        _passes[str(project.path)] = len(found)
    latest = project.latest_reconstruction("full", status="done")
    return found, None if latest is None else latest.name


def _later(write: Callable[[], None]) -> None:
    thread = threading.Thread(target=write, daemon=True)
    with _cache_lock:
        thread.start()
        _recording[:] = [t for t in _recording if t.is_alive()] + [thread]


def record_all(project: Project) -> None:
    """The records of every full pass: the shown one's now, the others' after the answer, as each
    takes a computation of its own."""
    found, shown = _full_passes(project)
    if shown is not None:
        record_points(project, shown)
    if others := [rec for rec in found if rec != shown]:
        _later(lambda: [record_points(project, rec) for rec in others])


def record_after(project: Project) -> None:
    """The records, all of them after the answer: a mark's answer must not wait for the figures.
    Marks made while the records are written are taken by one more round."""
    name = str(project.path)
    with _cache_lock:
        if name in _due:
            return
        _due.add(name)

    def write() -> None:
        with _cache_lock:
            _due.discard(name)
        found, shown = _full_passes(project)
        for rec in sorted(found, key=lambda rec: rec != shown):
            record_points(project, rec)

    _later(write)


def wait_for_records() -> None:
    """Until every record asked for is written."""
    with _cache_lock:
        asked = list(_recording)
    for thread in asked:
        thread.join()


class RolesBody(BaseModel):
    model_config = {"extra": "forbid"}

    placed: bool
    # Left out: the roles stay. null: the default choice again.
    roles: dict[str, str] | None = Field(default_factory=dict, max_length=MOST_POINTS)


class GivenBody(BaseModel):
    model_config = {"extra": "forbid"}

    points: str | None = Field(None, max_length=MOST_BYTES)
    observations: str | None = Field(None, max_length=MOST_BYTES)
    unit: Literal["m", "mm", "ft", "unknown"]


def _without_hand(project: Project, result: dict) -> dict:
    """A report's result for who is not the Studio's owner: no position made of hand marks and no
    photograph one was made on."""
    marked = {m["label"] for m in read_marks(project)[0]}
    if not marked:
        return result
    points = [
        r | {"survey_at": None} | ({"at": None} if r["label"] in marked else {})
        for r in result["points"]
    ]
    left = result["left_out"]
    first = [o for o in left["first"] if o["label"] not in marked]
    return result | {"points": points, "left_out": left | {"first": first}}


def _tested(
    project: Project, folder: Path | None, result: dict, state: str | None, studio: bool
) -> dict | None:
    """The lengths between the check points of a placed pass (ADR-0052); `result` as it may be
    served. None where there is none to show, `withheld` where showing them cannot be recorded."""
    if state != "placed" or folder is None or _apart(folder):
        return None
    rows = result["points"]
    positions = {r["label"]: np.array(r["at"]) for r in rows if r["usable"]}
    roles = {r["label"]: r["role"] for r in rows}
    checks = [n for n in positions if roles[n] == "check"]
    if len(checks) < 2:
        return None
    # A length is an error against the survey: recorded as served before it goes (ADR-0050).
    if why := result.get("withheld") or note_served(project, checks):
        return {"withheld": why}
    try:
        surveyed = _inputs(project).surveyed
    except (OSError, ValueError):
        return None
    far = [r["label"] for r in rows if r["far"]]
    factor = result["placement"]["fit"]["scale"]
    found = lengths.tested(surveyed, positions, roles, factor, far)
    if studio:
        return found
    # A phone gets the count, the worst and the one length it is shown: no end made of a hand mark.
    hand = {m["label"] for m in read_marks(project)[0]}
    first = [
        r | ({"a": None, "b": None} if hand & {r["from"], r["to"]} else {})
        for r in found["rows"][:1]
    ]
    return found | {"rows": first, "without": {}}


def _add_photographs_route(
    router: APIRouter,
    project_of: Callable[[str], Project],
    named_pass: Callable[[Request, Project, str | None], Path | None],
    is_studio: Callable[[Request], bool],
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
        sightings = result["sightings"][point]
        if not is_studio(request):  # marks made by hand stay with the Studio's owner
            hand = {tuple(x) for x in result["hand_sightings"]}
            sightings = [s for s in sightings if (s["run_id"], s["photo_id"], point) not in hand]
            if any(marked == point for _, _, marked in hand):
                # What the model puts there comes from the hand marks too.
                nothing = {"model": None, "survey": None, "offset_px": None}
                sightings = [s | nothing for s in sightings]
        if any(s["survey"] is not None for s in sightings) and note_served(project, [point]):
            sightings = [s | {"survey": None} for s in sightings]
        return {"label": point, "reconstruction": folder.name, "photographs": sightings}


def add_routes(  # noqa: C901 - a route table in one closure
    router: APIRouter,
    project_of: Callable[[str], Project],
    runtime: Callable[[Project], ProjectRuntime],
    owner: list,
    named_pass: Callable[[Request, Project, str | None], Path | None],
    is_studio: Callable[[Request], bool],
) -> None:
    def answer(project: Project, folder: Path | None, studio: bool) -> dict:
        kept = given(project)
        out = {"given": kept, "reconstruction": folder.name if folder else None}
        result = judged(project, folder)
        if kept is None or result is None:
            return out | {"result": None, "limit": None, "roles": {}, "placement": None}
        result = _served(project, result)
        unit = kept["unit"]
        size, placement = _said(project, folder, result, unit, runtime(project).snapshot)
        roles = {}
        if not kept["error"]:
            inputs = _inputs(project)
            roles = roles_in_force(project, inputs.surveyed, inputs.seen)["roles"]
        limit = limit_line(result, unit, size, placement)
        limit = " ".join([limit, *_hand_notes(project, result)])
        state = placement["state"] if placement else None
        tested = _tested(project, folder, result, state, studio)
        if placement:
            placement = {k: v for k, v in placement.items() if k not in ("far", "flipped", "error")}
            if not studio:  # where the survey is stays with the Studio's owner
                placement |= {"fit": None, "origin": None}
        if not studio:
            result = _without_hand(project, result)
        shown = {k: v for k, v in result.items() if k not in _PRIVATE}
        misfit = result["misfit"]
        shown |= {
            "size": size,
            "misfit": misfit and misfit | {"words": misfit_words(misfit, unit)},
            "near_line": _NEAR_LINE_SAID if result["near_line"] else None,
        }
        said = {"result": shown, "limit": limit, "roles": roles, "placement": placement}
        return out | said | {"lengths": tested}

    @router.get("/projects/{project_id}/check-points")
    def check_points(request: Request, project_id: str, reconstruction: str | None = None) -> dict:
        project = project_of(project_id)
        folder = named_pass(request, project, reconstruction)
        if folder is not None:
            project.layout.require("results")
        return answer(project, folder, is_studio(request))

    @router.put("/projects/{project_id}/check-points", dependencies=owner)
    def check_points_give(request: Request, project_id: str, body: GivenBody) -> dict:
        project = project_of(project_id)
        try:
            put(project, body.points, body.observations, body.unit)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        record_all(project)
        return answer(project, named_pass(request, project, None), True)

    @router.put("/projects/{project_id}/check-points/roles", dependencies=owner)
    def check_points_roles(request: Request, project_id: str, body: RolesBody) -> dict:
        project = project_of(project_id)
        try:
            set_roles(project, body.placed, body.roles)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        record_all(project)
        return answer(project, named_pass(request, project, None), True)

    @router.delete("/projects/{project_id}/check-points", dependencies=owner)
    def check_points_remove(project_id: str) -> dict:
        project = project_of(project_id)
        if not remove(project):
            raise HTTPException(404, "no check points were given")
        record_all(project)
        return {"deleted": True}

    _add_photographs_route(router, project_of, named_pass, is_studio)
