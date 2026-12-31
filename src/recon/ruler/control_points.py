"""Part 5, against surveyed points: points that are seen in the photographs and that the pass did
not use. Each is triangulated from the pass's cameras, the triangulated points are fitted to the
surveyed ones, and what is left over is stated. Given roles (ADR-0049), the control points place
the model and the error is stated at the check points, which did not."""

from __future__ import annotations

import csv
import hashlib
import io
import json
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

ROLES = ("control", "check", "aside")
CHOSEN = ("default", "person")
# Up to this many candidates all of them place the model; from one more, a third is held back.
ALL_CONTROL = 10
LEAST_TO_PLACE = 3
# Leaving one control point out of this many still leaves a fit of three.
LEAST_LEFT_OUT = 4
# The second axis of the points' spread as a share of the first, under which they are nearly a line.
NEAR_LINE = 0.05
# A mirror image of the model fits instead of the model when it leaves under half as much, and
# the model itself leaves over this share of the points' spread: noise on flat ground does not.
_MIRROR = np.array([1.0, 1.0, -1.0])
_MIRROR_BETTER = 0.5
_MIRROR_LEAST = 0.01
# A point is named when its error is more than this many times the typical one of its role.
FAR_OUT = 3.0
_FAR_FLOOR = 1e-6
# Farthest-point distances closer than this share are a tie, which the label settles.
_TIE = 1e-9
MOST_LABELS = 10_000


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
    try:
        # Rays along one line, the cameras facing each other, leave nothing to solve for.
        start = np.linalg.solve(across.sum(axis=0), np.einsum("nij,nj->i", across, centres))
    except np.linalg.LinAlgError:
        return "its rays are nearly parallel"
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


def _unfit(
    camera: Camera | None, key: tuple, size: tuple, photographs: photo.Photographs
) -> str | None:
    """Why the pass cannot take a mark already resolved to a photograph."""
    if camera is None:
        return "not placed in this pass"
    if (record := photographs.runs.record(key)) is None:
        return "the photograph is no longer among the project's"
    try:
        lens, _ = photographs.lens(camera)
    except photo.PhotoError as exc:
        return str(exc)
    if full_size(record, lens) != tuple(size):
        return "the photograph's size has changed since it was marked"
    return None


def _views(
    observations: list,
    pairs: dict,
    cameras: list[Camera],
    photographs: photo.Photographs,
    keyed: list | tuple = (),
) -> tuple[dict, list]:
    """By label, the observations in placed photographs; and what had to be left out. `keyed` are
    marks already resolved to a photograph, `(key, label, pixel, size, name)`: each stands in for
    a row of the observations for the same point and photograph."""
    placed = {c.key: c for c in cameras}
    found: dict[str, list[View]] = {}
    left_out = []
    taken = set()
    by_hand = set()
    for key, label, pixel, size, name in keyed:
        camera = placed.get(key)
        if why := _unfit(camera, key, size, photographs):
            left_out.append({"photo": name, "label": label, "why": why})
            continue
        by_hand.add((key, label))
        lens, _ = photographs.lens(camera)
        found.setdefault(label, []).append(View(camera, lens, tuple(size), pixel))
    for name, label, pixel in observations:
        camera = placed.get(pairs.get(name))
        if camera is not None and (camera.key, label) in by_hand:
            left_out.append({"photo": name, "label": label, "why": "replaced by a hand mark"})
            continue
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
    return _plain_fit(mine, theirs)


def _plain_fit(mine: np.ndarray, theirs: np.ndarray) -> tuple[Fit, dict] | None:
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
    """For each point the least-squares fit of all the others, so that only that point is left
    out; none below four points, or where the others give no fit or lie nearly on a line."""
    found: dict[str, Fit] = {}
    on_a_line = unjudged(labels, theirs)
    for i, label in enumerate(labels):
        rest = np.arange(len(labels)) != i
        if len(labels) < LEAST_LEFT_OUT or label in on_a_line:
            continue
        if fit := _plain_fit(mine[rest], theirs[rest]):
            found[label] = fit[0]
    return found


def unjudged(labels: list[str], theirs: np.ndarray) -> list[str]:
    """The points that cannot be judged left out: without one, the surveyed others lie nearly on
    a line, and a fit to them says nothing of a place off it."""
    if len(labels) < LEAST_LEFT_OUT:
        return []
    every = np.arange(len(labels))
    return [label for i, label in enumerate(labels) if _on_a_line(theirs[every != i])]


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


def candidates(surveyed: dict, seen: list) -> list[str]:
    """The points that can have a position: seen in two or more photographs by the observations
    file. By label."""
    photographs: dict[str, set[str]] = {}
    for name, label, _pixel in seen:
        photographs.setdefault(label, set()).add(name.casefold())
    return sorted(label for label in surveyed if len(photographs.get(label, ())) >= 2)


def marking_order(surveyed: dict) -> list[str]:
    """The points in the order to mark them, each far from those before it. The coordinates only
    order the points: nothing is placed in a photograph by them."""
    return _farthest_first(surveyed, sorted(surveyed))


def _farthest_first(surveyed: dict, labels: list[str]) -> list[str]:
    """`labels` (sorted) by farthest-point sampling, starting farthest from the points' middle."""
    if not labels:
        return []
    at = np.array([surveyed[n] for n in labels])
    at = at - at.mean(axis=0)
    away = np.linalg.norm(at, axis=1)
    order: list[int] = []
    left = np.ones(len(labels), bool)
    nearest = np.full(len(labels), np.inf)
    for _ in labels:
        wanted = np.where(left, away if not order else nearest, -np.inf)
        most = wanted.max()
        chosen = int(np.argmax(wanted >= most - _TIE * abs(most)))  # the first of the ties
        order.append(chosen)
        left[chosen] = False
        nearest = np.minimum(nearest, np.linalg.norm(at - at[chosen], axis=1))
    return [labels[i] for i in order]


def default_roles(
    surveyed: dict,
    seen: list,
    kept: dict[str, str] | None = None,
    hold: bool = True,
    every: bool = False,
) -> dict[str, str]:
    """Each candidate's role, from the surveyed coordinates and the labels only: no model and no
    error has a say. A role in `kept` stays; only labels without one are assigned, so that about a
    third of the candidates are check points once there are more than `ALL_CONTROL`. `hold` false
    assigns no check point. `every` makes every surveyed point a candidate, whatever `seen` holds:
    the roles of points that are still to be marked (ADR-0050)."""
    found = sorted(surveyed) if every else candidates(surveyed, seen)
    roles = {label: role for label, role in (kept or {}).items() if label in surveyed}
    new = [label for label in found if label not in roles]
    if new:
        order = _farthest_first(surveyed, found)
        # From nothing the four farthest apart are control points; the held ones are taken from
        # the rest at even steps.
        pool = [n for n in order if n in new] if roles else order[4:]
        held = sum(1 for label in found if roles.get(label) == "check")
        wanted = round(len(found) / 3) if hold and len(found) > ALL_CONTROL else 0
        take = max(0, min(wanted - held, len(pool)))
        checks = {pool[(2 * i + 1) * len(pool) // (2 * take)] for i in range(take)}
        roles |= {label: "check" if label in checks else "control" for label in new}
    return dict(sorted(roles.items()))


def coordinates_hash(point: np.ndarray) -> str:
    return hashlib.sha256(json.dumps([float(v) for v in point]).encode()).hexdigest()[:16]


def parse_roles(text: str, source: str) -> dict:
    """A kept `roles.json`, read as data from someone else; ValueError when it is not one."""
    wrong = ValueError(f"{source}: not a file of point roles")
    try:
        said = json.loads(text)
    except (ValueError, RecursionError):
        raise wrong from None
    known = {"format", "placed", "chosen", "roles", "coords", "by_hand"}
    if not isinstance(said, dict) or set(said) - known:
        raise wrong
    roles, coords = said.get("roles"), said.get("coords", {})
    by_hand = said.get("by_hand", {})
    if (
        type(said.get("format")) is not int
        or said["format"] != 1
        or type(said.get("placed")) is not bool
        or said.get("chosen", "default") not in CHOSEN
        or not isinstance(roles, dict)
        or not isinstance(coords, dict)
        or not isinstance(by_hand, dict)
        or max(len(roles), len(coords), len(by_hand)) > MOST_LABELS
    ):
        raise wrong
    for label, role in [*roles.items(), *by_hand.items()]:
        if not 0 < len(label) <= MOST_LABEL or role not in ROLES:
            raise wrong
    for label, value in coords.items():
        if not 0 < len(label) <= MOST_LABEL or not isinstance(value, str) or len(value) > 64:
            raise wrong
    return {
        "placed": said["placed"],
        "chosen": said.get("chosen", "default"),
        "roles": dict(roles),
        "coords": dict(coords),
        "by_hand": dict(by_hand),
    }


def cameras_up(cameras: list[Camera]) -> np.ndarray | None:
    """Up as the cameras say it: the mean of each picture's own up and of the way back along its
    view. The first is up for a level photograph, the second for one straight down."""
    if not cameras:
        return None
    total = sum(-(c.rotation[:, 1] + c.rotation[:, 2]) for c in cameras)
    length = float(np.linalg.norm(total))
    return total / length if length > 0 else None


def _on_a_line(points: np.ndarray) -> bool:
    axes = np.linalg.svd(points - points.mean(axis=0), compute_uv=False)
    return bool(axes[1] < NEAR_LINE * axes[0])


def _far(errors: dict[str, float]) -> list[str]:
    if not errors:
        return []
    limit = max(FAR_OUT * float(np.median(list(errors.values()))), _FAR_FLOOR)
    return [label for label, value in errors.items() if value > limit]


def _over(fit: Fit, labels: list[str], positions: dict, surveyed: dict) -> dict[str, float]:
    return {n: float(np.linalg.norm(fit(positions[n]) - surveyed[n])) for n in labels}


def placed(
    surveyed: dict[str, np.ndarray],
    positions: dict[str, np.ndarray],
    roles: dict[str, str],
    up: np.ndarray | None = None,
) -> dict:
    """The model placed on its control points, and the error at its check points (ADR-0049).

    `positions` are the triangulated points, `up` the cameras' own up in the model. The fit is the
    least-squares similarity onto every usable control point; none is dropped. `state` is
    `placed`, `size-only` (the control points lie nearly on a line, or fit only as a mirror
    image, which keeps the size) or `not-placed`, with `why`."""
    given_ = {role: sorted(n for n in surveyed if roles.get(n) == role) for role in ROLES}
    used = {role: [n for n in given_[role] if n in positions] for role in ROLES}
    out = {
        "state": "not-placed",
        "why": None,
        "given": given_,
        "used": used,
        "fit": None,
        "up": None,
        "flipped": False,
        "checked": False,
        "errors": {},
        "aside_errors": {},
        "left_out": {},
        "error": None,
        "far": [],
        "unjudged": [],
        "fits": {},
        "misfit": None,
    }
    control = used["control"]
    if len(control) < LEAST_TO_PLACE:
        return out | {"why": "few"}
    mine = np.array([positions[n] for n in control])
    theirs = np.array([surveyed[n] for n in control])
    if not spread(theirs) > 0 or not spread(mine) > 0:
        return out | {"why": "one-place"}
    middle = theirs.mean(axis=0)
    scale, turn, shift = umeyama(mine, theirs - middle)
    if not (np.isfinite(scale) and scale > 0):
        return out | {"why": "one-place"}
    fit = Fit(scale, turn, shift + middle)
    rms = float(np.sqrt(((fit(mine) - theirs) ** 2).sum(axis=1).mean()))
    # The same fit to the model's mirror image: what a survey with its columns in another order
    # or a sign turned fits.
    other_scale, other_turn, other_shift = umeyama(mine * _MIRROR, theirs - middle)
    other = Fit(other_scale, other_turn, other_shift + middle)
    other_rms = float(np.sqrt(((other(mine * _MIRROR) - theirs) ** 2).sum(axis=1).mean()))
    if (share := _share(min(rms, other_rms), theirs)) > MAX_RMS_SHARE:
        return out | {"why": "misfit", "misfit": {"rms": min(rms, other_rms), "share": share}}
    out["fit"] = fit
    if _on_a_line(theirs):
        return out | {"state": "size-only", "why": "line"}
    survey_up = turn.T @ np.array([0.0, 0.0, 1.0])
    out["flipped"] = up is not None and bool(survey_up @ up < 0)
    mirrored = other_rms < _MIRROR_BETTER * rms and _share(rms, theirs) > _MIRROR_LEAST
    if out["flipped"] or mirrored:
        # The size is the same under a mirror; the turn and the place are not to be had.
        if other_rms < rms:
            out["fit"] = Fit(other_scale, turn, fit.shift)
        return out | {"state": "size-only", "why": "mirror"}
    out["up"] = survey_up
    errors = _over(fit, used["check"], positions, surveyed)
    fits = left_out_fits(control, mine, theirs)
    left = {
        n: float(np.linalg.norm(f(positions[n]) - surveyed[n])) for n, f in fits.items()
    }  # fmt: skip
    shown = errors if given_["check"] else left
    error = None
    if shown:
        values = list(shown.values())
        error = {
            "median": float(np.median(values)),
            "max": float(max(values)),
            "points": len(values),
        }
    return out | {
        "state": "placed",
        "checked": bool(errors),
        "errors": errors,
        "aside_errors": _over(fit, used["aside"], positions, surveyed),
        "left_out": left,
        "unjudged": unjudged(control, theirs),
        "error": error,
        "far": sorted(_far(left) + _far(errors)),
        "fits": dict.fromkeys(used["check"] + used["aside"], fit) | fits,
    }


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
    roles: dict[str, str] | None = None,
    keyed: list | tuple = (),
) -> tuple[dict, Fit | None, dict[str, np.ndarray], dict[str, list[View]], dict[str, np.ndarray]]:
    """What the pass's cameras say of the surveyed points: the figures, the fit of the
    triangulated points onto the surveyed ones, each surveyed point moved into the model by it,
    the observations used, and the triangulated points. The ruler and the Studio both read this.

    With `roles`, what is said is the model placed on its control points, under `placement`: no
    figure of a fit to every point stands beside it, and the fit and the moved points returned are
    the placement's, none where it does not place."""
    names = sorted({name for name, _, _ in seen})
    pairs, twice = matched(names, given(sheet, runs, cameras), runs)
    views, left_out = _views(seen, pairs, cameras, photo.Photographs(runs, sheet), keyed)
    by_hand = {(key, label) for key, label, *_ in keyed}
    observed: dict[str, int] = {}
    for name, label, _pixel in seen:
        if (pairs.get(name), label) not in by_hand:
            observed[label] = observed.get(label, 0) + 1
    for _, label, *_ in keyed:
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
        "observations": len(seen) + len(keyed),
        "usable_points": len(solved),
        "observations_left_out": left_out,
        "ambiguous_names": twice,
    }
    if roles is not None:
        chosen = placed(surveyed, positions, roles, cameras_up(cameras))
        head |= {"placement": _stated(chosen), "per_point": per_point}
        fit = chosen["fit"] if chosen["state"] == "placed" else None
        if fit is None:
            return head, None, {}, views, positions
        head |= {"fit": fit.stated(), "reference_units_per_model_unit": fit.scale}
        return head, fit, {n: fit.back(surveyed[n]) for n in positions}, views, positions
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


def _stated(found: dict) -> dict:
    """`placed` as a scorecard holds it."""
    fit, up = found["fit"], found["up"]
    keys = ("state", "why", "flipped", "checked", "errors", "aside_errors", "left_out", "error",
            "far", "unjudged", "misfit")  # fmt: skip
    return {k: found[k] for k in keys} | {
        "given": {role: len(n) for role, n in found["given"].items()},
        "used": {role: len(n) for role, n in found["used"].items()},
        "roles": {n: role for role, labels in found["given"].items() for n in labels},
        "fit": None if fit is None else fit.stated(),
        "up": None if up is None else up.tolist(),
    }


class ControlPoints:
    def __init__(
        self,
        points: Path,
        observations: Path,
        sheet: dict,
        cameras: list[Camera] | None,
        why: str,
        runs: Runs | None,
        roles: Path | None = None,
    ) -> None:
        """`roles` is a kept `roles.json`, or the path `default` for the default split."""
        self.fit: Fit | None = None
        self.in_model: dict[str, np.ndarray] = {}
        self.roles = roles
        self.said = self._measure(points, observations, sheet, cameras, why, runs)

    def _measure(self, points, observations, sheet, cameras, why, runs) -> dict:
        surveyed, seen = read_points(points), read_observations(observations)
        if not cameras:
            return not_measured(why)
        if runs is None:
            return not_measured("no --runs-dir: the photographs' names and sizes are there")
        roles = None
        if self.roles is not None:
            kept = None
            if str(self.roles) != "default":
                kept = parse_roles(_text(self.roles), self.roles.name)["roles"]
            roles = default_roles(surveyed, seen, kept)
        said, self.fit, self.in_model, _, _ = judged(surveyed, seen, sheet, cameras, runs, roles)
        return said

    def to_mesh(self, scene: Scene) -> dict:
        """Each surveyed point, moved into the model by the fit, to the mesh."""
        if not self.fit:
            return not_measured("no fit of the check points")
        labels = list(self.in_model)
        away = distances(scene, np.array([self.in_model[n] for n in labels])) * self.fit.scale
        return _summed(list(away)) | {"per_point": dict(zip(labels, map(float, away), strict=True))}
