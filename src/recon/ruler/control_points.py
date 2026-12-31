"""Part 5, against check points: surveyed points that are seen in the photographs and that the
pass did not use. Each is
triangulated from the pass's cameras, the triangulated points are fitted to the surveyed ones,
and what is left over is stated."""

from __future__ import annotations

import csv
import io
import re
from pathlib import Path

import numpy as np
from scipy.optimize import least_squares

from recon.ruler import alignment, not_measured, photo
from recon.ruler.agreement import distances
from recon.ruler.alignment import Fit
from recon.ruler.load import Camera, Runs
from recon.ruler.names import given, matched
from recon.ruler.render import Scene
from recon.service.pass_cameras import MAX_RMS_SHARE
from recon.similarity import spans_a_plane, spread, umeyama

# Rays closer to one another than this do not fix a point's depth.
LEAST_ANGLE_DEG = 1.0


# A coordinate or a pixel beyond this is no measurement.
MOST_VALUE = 1e11  # map coordinates in millimetres reach 1e10
MOST_LABEL = 100
MOST_PHOTO_NAME = 255
# `float` also takes "1_0" and the digits of other scripts: a survey writes neither.
_NUMBER = re.compile(
    r"[+-]?((\d+(\.\d*)?|\.\d+)(e[+-]?\d+)?|nan|inf|infinity)", re.ASCII | re.IGNORECASE
)
# With fewer points than this the three of a triple are more than half of them: the robust fit's
# median is nought for every triple, and which three it keeps is chance. All are fitted instead.
ROBUST_LEAST = 6


def _number(value: str) -> float | None:
    return float(value) if _NUMBER.fullmatch(value) else None


def _rows(text: str, source: str, fields: int, numbers: slice) -> list[tuple[int, list[str]]]:
    """(line number, values) of each line that holds something; a first line in which no number
    field is a number is a line of names."""
    reader = csv.reader(io.StringIO(text.removeprefix("\ufeff"), newline=""))
    found: list[tuple[int, list[str]]] = []
    first = True
    try:
        for raw in reader:
            row = [v.strip() for v in raw]
            if not any(row):
                continue
            line, header, first = reader.line_num, first, False
            if len(row) != fields:
                _other_separator(row, source)
            values = [_number(v) for v in row[numbers]]
            if header and len(row) == fields and all(v is None for v in values):
                continue
            if len(row) != fields:
                raise ValueError(f"{source}: line {line} has not {fields} fields")
            if any(v is None for v in values):
                raise ValueError(f"{source}: line {line} holds no number")
            if not all(abs(v) <= MOST_VALUE for v in values):  # NaN fails too
                raise ValueError(f"{source}: line {line} holds a number that is out of range")
            found.append((line, row))
    except csv.Error:
        raise ValueError(f"{source}: line {reader.line_num} is not a line of values") from None
    return found


def _other_separator(row: list[str], source: str) -> None:
    for mark, called in ((";", "';'"), ("\t", "tabs")):
        if any(mark in value for value in row):
            raise ValueError(f"{source}: this file seems to use {called} between values; use ','")


def _named(value: str, most: int, what: str, source: str, line: int) -> str:
    if not value or len(value) > most or not value.isprintable():
        raise ValueError(f"{source}: line {line} holds no usable {what}")
    return value


def parse_points(text: str, source: str) -> dict[str, np.ndarray]:
    """`label,X,Y,Z` in the survey's units; ValueError names the line that is wrong."""
    found: dict[str, np.ndarray] = {}
    for line, row in _rows(text, source, 4, slice(1, 4)):
        label = _named(row[0], MOST_LABEL, "label", source, line)
        if label in found:
            raise ValueError(f"{source}: line {line} gives a point a second time")
        found[label] = np.array(row[1:], float)
    return found


def parse_observations(text: str, source: str) -> list[tuple[str, str, np.ndarray]]:
    """`photo,label,x,y`: pixels of the photograph at its full size, the origin at the top left
    corner of the top left pixel."""
    found, seen = [], set()
    for line, row in _rows(text, source, 4, slice(2, 4)):
        name = _named(row[0], MOST_PHOTO_NAME, "photograph name", source, line)
        label = _named(row[1], MOST_LABEL, "label", source, line)
        if (name.casefold(), label) in seen:
            raise ValueError(f"{source}: line {line} gives a point in a photograph a second time")
        seen.add((name.casefold(), label))
        found.append((name, label, np.array(row[2:], float)))
    return found


def _text(path: Path) -> str:
    return path.read_bytes().decode("utf-8-sig")


def read_points(path: Path) -> dict[str, np.ndarray]:
    return parse_points(_text(path), path.name)


def read_observations(path: Path) -> list[tuple[str, str, np.ndarray]]:
    return parse_observations(_text(path), path.name)


class View:
    """One observation: the camera, its lens, and the pixel at the photograph's full size."""

    def __init__(self, camera: Camera, lens, size: tuple[int, int], pixel: np.ndarray) -> None:
        self.camera, self.lens, self.pixel, self.size = camera, lens, pixel, size
        # The lens is solved at the working size.
        self.to_working = np.array([lens.width / size[0], lens.height / size[1]])

    def ray(self) -> np.ndarray:
        at = np.asarray(self.lens.cam_from_img((self.pixel * self.to_working).reshape(1, 2)))[0]
        direction = self.camera.rotation @ np.array([at[0], at[1], 1.0])
        return direction / np.linalg.norm(direction)

    def off(self, point: np.ndarray) -> np.ndarray:
        """Projected minus observed, in pixels of the full size."""
        local = (point - self.camera.position) @ self.camera.rotation
        return self._seen(np.array([local[0], local[1], max(local[2], 1e-9)])) - self.pixel

    def _seen(self, local: np.ndarray) -> np.ndarray:
        """A point in the camera's axes, in pixels of the full size: the inverse of `ray`."""
        at = np.asarray(self.lens.img_from_cam(local.reshape(1, 3)))[0]
        return at / self.to_working

    def projected(self, point: np.ndarray) -> tuple[bool, np.ndarray | None]:
        """Whether the point is in front of the camera, and its pixel of the full size. None
        behind the camera, and so far off the axis that the lens's distortion folds it back
        into the picture."""
        local = (point - self.camera.position) @ self.camera.rotation
        if not local[2] > 0:
            return False, None
        pixel = self._seen(local)
        back = np.asarray(self.lens.cam_from_img((pixel * self.to_working).reshape(1, 2)))[0]
        at = local[:2] / local[2]
        same = np.linalg.norm(back[:2] - at) <= 1e-3 * (1 + np.linalg.norm(at))
        return True, pixel if same else None


def triangulate(views: list[View]) -> tuple[np.ndarray, float] | str:
    """The point, and the rms of its reprojection in pixels; or why there is none."""
    if len(views) < 2:
        return "seen in fewer than two placed photographs"
    rays = np.array([v.ray() for v in views])
    if np.degrees(np.arccos(np.clip((rays @ rays.T).min(), -1, 1))) < LEAST_ANGLE_DEG:
        return "its rays are nearly parallel"
    across = np.eye(3)[None] - rays[:, :, None] * rays[:, None, :]
    centres = np.array([v.camera.position for v in views])
    start = np.linalg.solve(across.sum(axis=0), np.einsum("nij,nj->i", across, centres))
    try:
        solved = least_squares(lambda p: np.concatenate([v.off(p) for v in views]), start)
    except (ValueError, ArithmeticError):  # positions no lens gives
        return "no position fits its observations"
    point = solved.x
    if any((point - v.camera.position) @ v.camera.rotation[:, 2] <= 0 for v in views):
        return "it falls behind a camera"
    left = np.array([v.off(point) for v in views])
    return point, float(np.sqrt((left**2).sum(axis=1).mean()))


def _summed(values: list[float]) -> dict:
    found = np.array(values)
    return {
        "rms": float(np.sqrt((found**2).mean())),
        "median": float(np.median(found)),
        "max": float(found.max()),
    }


def full_size(record: dict, lens) -> tuple[int, int]:
    """The photograph's size, turned the way the lens was solved."""
    width, height = int(record["width"]), int(record["height"])
    if (width > height) != (lens.width > lens.height):
        width, height = height, width
    return width, height


def _views(
    observations: list, pairs: dict, cameras: list[Camera], photographs: photo.Photographs
) -> tuple[dict, list]:
    """By label, the observations in placed photographs; and what had to be left out."""
    placed = {c.key: c for c in cameras}
    found: dict[str, list[View]] = {}
    left_out = []
    taken = set()
    for name, label, pixel in observations:
        camera = placed.get(pairs.get(name))
        if camera is None:
            left_out.append({"photo": name, "label": label, "why": "no placed photograph of it"})
            continue
        if photographs.runs.record(camera.key) is None:
            why = "the photograph is no longer among the project's"
            left_out.append({"photo": name, "label": label, "why": why})
            continue
        if (camera.key, label) in taken:
            why = "the point is given twice in this photograph"
            left_out.append({"photo": name, "label": label, "why": why})
            continue
        taken.add((camera.key, label))
        try:
            lens, _ = photographs.lens(camera)
        except photo.PhotoError as exc:
            left_out.append({"photo": name, "label": label, "why": str(exc)})
            continue
        size = full_size(photographs.runs.record(camera.key), lens)
        found.setdefault(label, []).append(View(camera, lens, size, pixel))
    return found, left_out


def _plain(mine: np.ndarray, theirs: np.ndarray) -> tuple[Fit, float] | None:
    """The least-squares similarity onto all of `theirs`, and the rms of what is left over."""
    if len(mine) < 3 or not (spans_a_plane(mine) and spans_a_plane(theirs)):
        return None
    middle = theirs.mean(axis=0)
    scale, turn, shift = umeyama(mine, theirs - middle)
    if not scale > 0:
        return None
    fit = Fit(scale, turn, shift + middle)
    return fit, float(np.sqrt(((fit(mine) - theirs) ** 2).sum(axis=1).mean()))


def _share(rms: float, theirs: np.ndarray) -> float:
    wide = spread(theirs)
    return rms / wide if wide > 0 else (np.inf if rms > 0 else 0.0)


def _fit(mine: np.ndarray, theirs: np.ndarray) -> tuple[Fit, dict] | None:
    if len(mine) >= ROBUST_LEAST:
        return alignment.robust(mine, theirs)
    found = _plain(mine, theirs)
    if found is None or _share(found[1], theirs) > MAX_RMS_SHARE:
        return None
    return found[0], {"inliers": len(mine), "rms": found[1]}


def _unfitted(mine: np.ndarray, theirs: np.ndarray) -> dict:
    """Why there is no fit: a model that does not fit the survey is not missing data."""
    found = _plain(mine, theirs)
    share = _share(found[1], theirs) if found else 0.0
    if found is None or not MAX_RMS_SHARE < share < np.inf:
        return not_measured("fewer than three usable points, or they lie on a line")
    return not_measured(
        f"the model does not fit these points: they stay {found[1]:.3g} apart, {share:.0%} of"
        " their spread"
    ) | {"misfit": {"rms": found[1], "share": share}}


def left_out_fits(labels: list[str], mine: np.ndarray, theirs: np.ndarray) -> dict[str, Fit]:
    """For each point the fit of all the others; none below four points, or where the others
    give no fit."""
    found: dict[str, Fit] = {}
    for i, label in enumerate(labels):
        rest = np.arange(len(labels)) != i
        if len(labels) >= 4 and (fit := _fit(mine[rest], theirs[rest])):
            found[label] = fit[0]
    return found


def _left_one_out(labels: list[str], mine: np.ndarray, theirs: np.ndarray) -> dict:
    if len(labels) < 4:
        return not_measured("needs four usable points: three to fit and one to test")
    fits = left_out_fits(labels, mine, theirs)
    errors = {
        label: float(np.linalg.norm(fits[label](mine[i]) - theirs[i]))
        for i, label in enumerate(labels)
        if label in fits
    }
    if not errors:
        return not_measured("no fit without one point")
    return _summed(list(errors.values())) | {"per_point": errors}


def _why_none(given: int, placed: int, found: str) -> str:
    """Why a point has no position, told apart by what was given and what the pass placed."""
    if given >= 2 and placed < 2:
        return f"its photographs are not in this pass: {placed} of {given} are placed"
    return found


def judged(
    surveyed: dict[str, np.ndarray],
    seen: list[tuple[str, str, np.ndarray]],
    sheet: dict,
    cameras: list[Camera],
    runs: Runs,
) -> tuple[dict, Fit | None, dict[str, np.ndarray], dict[str, list[View]], dict[str, np.ndarray]]:
    """What the pass's cameras say of the surveyed points: the figures, the fit of the
    triangulated points onto the surveyed ones, each surveyed point moved into the model by it,
    the observations used, and the triangulated points. The ruler and the Studio both read this."""
    names = sorted({name for name, _, _ in seen})
    pairs, twice = matched(names, given(sheet, runs, cameras), runs)
    views, left_out = _views(seen, pairs, cameras, photo.Photographs(runs, sheet))
    observed: dict[str, int] = {}
    for _, label, _pixel in seen:
        observed[label] = observed.get(label, 0) + 1
    solved, per_point = {}, {}
    for label in sorted(surveyed):
        mine = views.get(label, [])
        found = triangulate(mine)
        if isinstance(found, str):
            per_point[label] = not_measured(_why_none(observed.get(label, 0), len(mine), found))
        else:
            solved[label] = found
            per_point[label] = {
                "photographs": len(mine),
                "triangulation_reprojection_px": found[1],
            }
    positions = {label: found[0] for label, found in solved.items()}
    head = {
        "surveyed_points": len(surveyed),
        "observations": len(seen),
        "usable_points": len(solved),
        "observations_left_out": left_out,
        "ambiguous_names": twice,
    }
    labels = list(solved)
    mine = np.array([solved[n][0] for n in labels]).reshape(-1, 3)
    theirs = np.array([surveyed[n] for n in labels]).reshape(-1, 3)
    found = _fit(mine, theirs)
    if found is None:
        return head | {"per_point": per_point} | _unfitted(mine, theirs), None, {}, views, positions
    fit, fitted = found
    residual = np.linalg.norm(fit(mine) - theirs, axis=1)
    reprojection, in_model = [], {}
    for label, value, target in zip(labels, residual, theirs, strict=True):
        in_model[label] = fit.back(target)
        off = [float(np.linalg.norm(v.off(in_model[label]))) for v in views[label]]
        reprojection += off
        per_point[label] |= {
            "residual": float(value),
            "surveyed_reprojection_px": _summed(off),
        }
    said = head | {
        "fit": fit.stated() | fitted,
        "reference_units_per_model_unit": fit.scale,
        "residual": _summed(list(residual)),
        "surveyed_reprojection_px": _summed(reprojection),
        "leave_one_out": _left_one_out(labels, mine, theirs),
        "per_point": per_point,
    }
    return said, fit, in_model, views, positions


class ControlPoints:
    def __init__(
        self,
        points: Path,
        observations: Path,
        sheet: dict,
        cameras: list[Camera] | None,
        why: str,
        runs: Runs | None,
    ) -> None:
        self.fit: Fit | None = None
        self.in_model: dict[str, np.ndarray] = {}
        self.said = self._measure(points, observations, sheet, cameras, why, runs)

    def _measure(self, points, observations, sheet, cameras, why, runs) -> dict:
        surveyed, seen = read_points(points), read_observations(observations)
        if not cameras:
            return not_measured(why)
        if runs is None:
            return not_measured("no --runs-dir: the photographs' names and sizes are there")
        said, self.fit, self.in_model, _, _ = judged(surveyed, seen, sheet, cameras, runs)
        return said

    def to_mesh(self, scene: Scene) -> dict:
        """Each surveyed point, moved into the model by the fit, to the mesh."""
        if not self.fit:
            return not_measured("no fit of the check points")
        labels = list(self.in_model)
        away = distances(scene, np.array([self.in_model[n] for n in labels])) * self.fit.scale
        return _summed(list(away)) | {"per_point": dict(zip(labels, map(float, away), strict=True))}
