"""Part 5, against check points: surveyed points that are seen in the photographs and that the
pass did not use. Each is
triangulated from the pass's cameras, the triangulated points are fitted to the surveyed ones,
and what is left over is stated."""

from __future__ import annotations

import csv
from pathlib import Path

import numpy as np
from scipy.optimize import least_squares

from recon.ruler import alignment, not_measured, photo
from recon.ruler.agreement import distances
from recon.ruler.alignment import Fit
from recon.ruler.load import Camera, Runs
from recon.ruler.names import given, matched
from recon.ruler.render import Scene

# Rays closer to one another than this do not fix a point's depth.
LEAST_ANGLE_DEG = 1.0


def _rows(path: Path, fields: int, numbers: slice) -> list[list[str]]:
    with path.open(newline="", encoding="utf-8-sig") as fh:
        rows = [[v.strip() for v in row] for row in csv.reader(fh) if any(v.strip() for v in row)]
    found = []
    for i, row in enumerate(rows):
        try:
            [float(v) for v in row[numbers]]
        except ValueError:
            if i == 0:  # a line of names
                continue
            raise ValueError(f"{path.name}: line {i + 1} holds no number") from None
        if len(row) != fields:
            raise ValueError(f"{path.name}: line {i + 1} has not {fields} fields")
        found.append(row)
    return found


def read_points(path: Path) -> dict[str, np.ndarray]:
    """`label,X,Y,Z` in the survey's units."""
    return {r[0]: np.array(r[1:], float) for r in _rows(path, 4, slice(1, 4))}


def read_observations(path: Path) -> list[tuple[str, str, np.ndarray]]:
    """`photo,label,x,y`: pixels of the photograph at its full size, the origin at the top left
    corner of the top left pixel."""
    return [(r[0], r[1], np.array(r[2:], float)) for r in _rows(path, 4, slice(2, 4))]


class _View:
    """One observation: the camera, its lens, and the pixel at the photograph's full size."""

    def __init__(self, camera: Camera, lens, size: tuple[int, int], pixel: np.ndarray) -> None:
        self.camera, self.lens, self.pixel = camera, lens, pixel
        # The lens is solved at the working size.
        self.to_working = np.array([lens.width / size[0], lens.height / size[1]])

    def ray(self) -> np.ndarray:
        at = np.asarray(self.lens.cam_from_img((self.pixel * self.to_working).reshape(1, 2)))[0]
        direction = self.camera.rotation @ np.array([at[0], at[1], 1.0])
        return direction / np.linalg.norm(direction)

    def off(self, point: np.ndarray) -> np.ndarray:
        """Projected minus observed, in pixels of the full size."""
        local = (point - self.camera.position) @ self.camera.rotation
        local = np.array([local[0], local[1], max(local[2], 1e-9)])
        at = np.asarray(self.lens.img_from_cam(local.reshape(1, 3)))[0]
        return at / self.to_working - self.pixel


def triangulate(views: list[_View]) -> tuple[np.ndarray, float] | str:
    """The point, and the rms of its reprojection in pixels; or why there is none."""
    if len(views) < 2:
        return "seen in fewer than two placed photographs"
    rays = np.array([v.ray() for v in views])
    if np.degrees(np.arccos(np.clip((rays @ rays.T).min(), -1, 1))) < LEAST_ANGLE_DEG:
        return "its rays are nearly parallel"
    across = np.eye(3)[None] - rays[:, :, None] * rays[:, None, :]
    centres = np.array([v.camera.position for v in views])
    start = np.linalg.solve(across.sum(axis=0), np.einsum("nij,nj->i", across, centres))
    solved = least_squares(lambda p: np.concatenate([v.off(p) for v in views]), start)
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


def _full_size(record: dict, lens) -> tuple[int, int]:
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
    found: dict[str, list[_View]] = {}
    left_out = []
    for name, label, pixel in observations:
        camera = placed.get(pairs.get(name))
        if camera is None:
            left_out.append({"photo": name, "label": label, "why": "no placed photograph of it"})
            continue
        try:
            lens, _ = photographs.lens(camera)
        except photo.PhotoError as exc:
            left_out.append({"photo": name, "label": label, "why": str(exc)})
            continue
        size = _full_size(photographs.runs.record(camera.key), lens)
        found.setdefault(label, []).append(_View(camera, lens, size, pixel))
    return found, left_out


def _left_one_out(labels: list[str], mine: np.ndarray, theirs: np.ndarray) -> dict:
    if len(labels) < 4:
        return not_measured("needs four usable points: three to fit and one to test")
    errors = {}
    for i, label in enumerate(labels):
        rest = np.arange(len(labels)) != i
        found = alignment.robust(mine[rest], theirs[rest])
        if found:
            errors[label] = float(np.linalg.norm(found[0](mine[i]) - theirs[i]))
    if not errors:
        return not_measured("no fit without one point")
    return _summed(list(errors.values())) | {"per_point": errors}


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
        names = sorted({name for name, _, _ in seen})
        pairs, twice = matched(names, given(sheet, runs, cameras), runs)
        views, left_out = _views(seen, pairs, cameras, photo.Photographs(runs, sheet))
        solved, per_point = {}, {}
        for label in sorted(surveyed):
            found = triangulate(views.get(label, []))
            if isinstance(found, str):
                per_point[label] = not_measured(found)
            else:
                solved[label] = found
                per_point[label] = {
                    "photographs": len(views[label]),
                    "triangulation_reprojection_px": found[1],
                }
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
        found = alignment.robust(mine, theirs)
        if found is None:
            return (
                head
                | {"per_point": per_point}
                | not_measured(
                    "fewer than three usable points, on a line, or too unlike the surveyed ones"
                )
            )
        self.fit, fitted = found
        residual = np.linalg.norm(self.fit(mine) - theirs, axis=1)
        reprojection = []
        for label, value, target in zip(labels, residual, theirs, strict=True):
            self.in_model[label] = self.fit.back(target)
            off = [float(np.linalg.norm(v.off(self.in_model[label]))) for v in views[label]]
            reprojection += off
            per_point[label] |= {
                "residual": float(value),
                "surveyed_reprojection_px": _summed(off),
            }
        return head | {
            "fit": self.fit.stated() | fitted,
            "reference_units_per_model_unit": self.fit.scale,
            "residual": _summed(list(residual)),
            "surveyed_reprojection_px": _summed(reprojection),
            "leave_one_out": _left_one_out(labels, mine, theirs),
            "per_point": per_point,
        }

    def to_mesh(self, scene: Scene) -> dict:
        """Each surveyed point, moved into the model by the fit, to the mesh."""
        if not self.fit:
            return not_measured("no fit of the check points")
        labels = list(self.in_model)
        away = distances(scene, np.array([self.in_model[n] for n in labels])) * self.fit.scale
        return _summed(list(away)) | {"per_point": dict(zip(labels, map(float, away), strict=True))}
