"""What marking a point by hand takes from a project and a pass, whatever the point is: a
surveyed point (ADR-0050) or a scale bar's end (ADR-0051). The photographs, the pass's cameras
where it has them, what a mark's photograph and camera refuse, what the marks fix and how well,
and the photographs to mark next.

Nothing here takes a surveyed position: a guide comes from the point's own marks and the cameras
alone (`recon.ruler.marking`)."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from recon import develop
from recon.project import Project
from recon.ruler import control_points, marking, names, photo
from recon.ruler.load import Reconstruction, Runs, cameras_of
from recon.safe import UnsafeNameError
from recon.service import hand_marks, renditions

UNPLACED = "the photographs are not yet placed by a pass"
NOT_PLACED = "not placed in this pass"

Key = tuple[str, str]


def name_of(key: Key) -> str:
    """A photograph as `recon.ruler.marking` is told it."""
    return f"{key[0]}/{key[1]}"


def _px(values) -> list[float]:
    return [round(float(v), 2) for v in values]


class Photographed:
    """A project's photographs and, where a full pass has placed them, their cameras."""

    def __init__(self, project: Project, folder: Path | None) -> None:
        self.project, self.folder = project, folder
        self.runs = Runs(project.runs_dir)
        self.catalog = hand_marks.photographs(project)
        self.cameras: list = []
        self.shots: dict[str, marking.Shot] = {}

    def placed(self, only: set[Key] | None = None) -> tuple[list, dict[str, marking.Shot]]:
        """The pass's cameras, and a shot of each placed photograph, or of `only` these."""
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
            if only is not None and camera.key not in only:
                continue
            record = self.runs.record(camera.key)
            if record is None or camera.key not in self.catalog:
                continue
            try:
                lens, _ = photographs.lens(camera)
                size = control_points.full_size(record, lens)
            except (photo.PhotoError, KeyError, TypeError, ValueError):
                continue
            shots[name_of(camera.key)] = marking.Shot(camera, lens, size)
        return cameras or [], shots

    def unfit(self, key: Key, pixel: tuple[float, float], size: tuple | None) -> str | None:
        """Why the pass's camera cannot take a mark."""
        if not self.shots:
            return None
        shot = self.shots.get(name_of(key))
        if shot is None:
            return NOT_PLACED
        if size is not None and size != shot.size:
            return "the photograph's size has changed since it was marked"
        if not all(0 <= v <= side for v, side in zip(pixel, shot.size, strict=True)):
            return "outside the photograph"
        view = control_points.View(shot.camera, shot.lens, shot.size, np.array(pixel))
        if not np.isfinite(view.ray()).all():
            return "the lens gives no ray for this mark"
        return None

    def upright_size(self, key: Key) -> tuple[int, int] | None:
        """The frame of `observations.csv`: the photograph at its full size, turned as it is seen.
        A phone's stays as stored."""
        if shot := self.shots.get(name_of(key)):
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


def quality(found: Photographed, marks: list, metres_per_unit: float | None) -> tuple:
    """What the marks fix and how well, each mark's residual, and the marks that disagree."""
    said = {
        "photographs": len(marks),
        "angle_deg": None,
        "spread_units": None,
        "spread_m": None,
        "why": UNPLACED,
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


def offered(found: Photographed, marks: list, marked: set[Key]) -> list[dict]:
    """The photographs still to mark, those that should see the point first: by the point's own
    marks and the cameras, else by run and name."""
    keys = [
        key
        for key in sorted(found.catalog)
        if key not in marked
        and found.catalog[key]["flag"] != "rejected"
        and (not found.shots or name_of(key) in found.shots)
    ]
    guides: dict[Key, dict | None] = {}
    if found.shots and marks:
        ranked = [o.photograph for o in marking.offers(marks, found.shots)]
        rank = {name: i for i, name in enumerate(ranked)}
        # With a position, a photograph that does not hold the point has no ring.
        asked = {name_of(k): k for k in keys if not rank or name_of(k) in rank}
        for name, guide in marking.guides(marks, found.shots, list(asked)).items():
            guides[asked[name]] = _guide(guide)
        keys.sort(key=lambda k: (rank.get(name_of(k), len(rank)), guides.get(k) is None, k))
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
