"""A fresh look for the printed scale sheet (recon.markers) in a pass's photographs, for a
person to see.

The pass keeps the size the markers gave and the markers' centres, not where each photograph
showed their corners. This looks again, in the pictures the pass was made from and with its
cameras; it changes nothing of the pass, and its figures are of this look, not the pass's."""

from __future__ import annotations

import logging
import threading
from collections import OrderedDict
from collections.abc import Callable
from pathlib import Path

import cv2
import numpy as np
from fastapi import APIRouter, HTTPException, Request

from recon import markers
from recon.project import Project
from recon.project.layout import LocationError
from recon.ruler import control_points, photo
from recon.ruler.load import Camera, Reconstruction, Runs, cameras_of
from recon.ruler.names import name_of
from recon.service import photo_views

log = logging.getLogger(__name__)

# Each photograph looked at is decoded whole.
MOST_LOOKED = 40
_CACHED = 4

_cache: OrderedDict[tuple, dict] = OrderedDict()
# One look at a time: it holds whole photographs in memory.
_looking = threading.Lock()


def said_by(sheet: dict) -> dict | None:
    """What the pass says of the sheet: the markers that sized it, or why they did not."""
    for part, key in (("scale", "markers"), ("sfm", "marker_check")):
        found = (sheet.get(part) or {}).get(key)
        if isinstance(found, dict):
            return found
    return None


def _centres(said: dict) -> np.ndarray:
    points = said.get("reference_points")
    if not isinstance(points, dict):
        return np.zeros((0, 3))
    return np.array([p for p in points.values()], float).reshape(-1, 3)


def _evenly(items: list, most: int) -> list:
    if len(items) <= most:
        return items
    return [items[i] for i in np.linspace(0, len(items) - 1, most).round().astype(int)]


def _candidates(
    cameras: list[Camera], photographs: photo.Photographs, centres: np.ndarray
) -> list[tuple]:
    """(camera, lens, full size) of the photographs a marker can be in: those whose picture a
    marker's centre falls in, and where the pass kept no centre, all."""
    found = []
    for camera in cameras:
        record = photographs.runs.record(camera.key)
        if record is None:
            continue
        try:
            lens, _ = photographs.lens(camera)
        except photo.PhotoError:
            continue
        size = control_points.full_size(record, lens)
        if len(centres):
            view = control_points.View(camera, lens, size, np.zeros(2))
            seen = [view.projected(c)[1] for c in centres]
            if not any(
                p is not None and 0 <= p[0] <= size[0] and 0 <= p[1] <= size[1] for p in seen
            ):
                continue
        found.append((camera, lens, size))
    return found


def _detected(path: Path, upright: bool, size: tuple[int, int]) -> dict[int, np.ndarray]:
    """Marker corners in one photograph, in pixels of the full size."""
    gray = cv2.cvtColor(photo.read(path, upright), cv2.COLOR_RGB2GRAY)
    height, width = gray.shape
    scale = np.array([size[0] / width, size[1] / height])
    # OpenCV has a pixel's centre at a whole number; here its top left corner is.
    return {mid: (corners + 0.5) * scale for mid, corners in markers.detect(gray).items()}


def _marker(mid: int, seen: list[tuple], names: Runs) -> tuple[dict, np.ndarray | None]:
    """One marker's photographs, and its corners in the model where two or more fix them."""
    views = [
        [control_points.View(camera, lens, size, px[k]) for k in range(4)]
        for camera, lens, size, px in seen
    ]
    corners, why = [], None
    for k in range(4):
        found = control_points.triangulate([v[k] for v in views])
        if isinstance(found, str):
            why = found
            break
        corners.append(found[0])
    listed = []
    for (camera, _, size, px), four in zip(seen, views, strict=True):
        off = None
        if why is None:
            off = max(float(np.linalg.norm(v.off(c))) for v, c in zip(four, corners, strict=True))
        listed.append(
            {
                "run_id": camera.run_id,
                "photo_id": camera.photo_id,
                "name": name_of(camera.key, names),
                "width": size[0],
                "height": size[1],
                "corners": [[round(float(v), 2) for v in p] for p in px],
                "off_px": None if off is None else round(off, 2),
            }
        )
    said = {"id": mid, "why": why, "photographs": listed}
    return said, None if why else np.array(corners)


def _lengths(found: markers.Found) -> list[dict]:
    """Each length of the sheet, as long as it is in the model."""
    bars, sides = markers.references(found, markers.SIDE_MM, markers.BAR_MM)
    return [
        {"what": name, "sheet_mm": mm, "model_units": float(mm / 1000 / metres_per_unit)}
        for refs, mm in ((bars, markers.BAR_MM), (sides, markers.SIDE_MM))
        for name, metres_per_unit in refs
    ]


def look(project: Project, folder: Path) -> dict:
    rec = Reconstruction(folder)
    said = said_by(rec.sheet)
    if said is None:
        return {"state": "none", "why": "this pass found no printed scale sheet"}
    runs = Runs(project.runs_dir)
    cameras, _why = cameras_of(rec, runs)
    if not cameras:
        return {"state": "none", "why": "the pass kept no cameras"}
    candidates = _candidates(cameras, photo.Photographs(runs, rec.sheet), _centres(said))
    seen: dict[int, list[tuple]] = {}
    looked = unreadable = 0
    for camera, lens, size in _evenly(candidates, MOST_LOOKED):
        try:
            path = photo_views.picture_of(project, rec.sheet, *camera.key)
            corners = _detected(path, not runs.from_phone(camera.key), size)
        except LocationError:
            raise
        except ValueError:
            unreadable += 1
            continue
        looked += 1
        for mid, px in corners.items():
            seen.setdefault(mid, []).append((camera, lens, size, px))
    listed, found = [], markers.Found()
    for mid in sorted(seen):
        marker, corners = _marker(mid, seen[mid], runs)
        listed.append(marker)
        if corners is not None:
            found.corners[mid] = corners
    sized = (rec.sheet.get("scale") or {}).get("state") == "scaled-by-markers"
    return {
        "state": "looked",
        "why": None,
        "looked_in": looked,
        "could_look_in": len(candidates),
        "unreadable": unreadable,
        # The model's units are metres where the markers sized it.
        "sized_by_markers": sized,
        "markers": listed,
        "lengths": _lengths(found),
    }


def add_routes(
    router: APIRouter,
    project_of: Callable[[str], Project],
    named_pass: Callable[[Request, Project, str | None], Path | None],
    owner: list,
) -> None:
    @router.get("/projects/{project_id}/marker-sheet", dependencies=owner)
    def marker_sheet(request: Request, project_id: str, reconstruction: str | None = None) -> dict:
        project = project_of(project_id)
        folder = named_pass(request, project, reconstruction)
        folder = folder or project.latest_reconstruction("full", status="done")
        if folder is None:
            raise HTTPException(404, "no full pass yet")
        project.layout.require("results")
        try:
            files = [folder / "datasheet.json", folder / "cameras.json"]
            files += sorted(project.runs_dir.glob("*/images.json"))
            key = (str(folder), *(p.stat().st_mtime_ns for p in files if p.is_file()))
            with _looking:
                if key not in _cache:
                    _cache[key] = look(project, folder)
                    while len(_cache) > _CACHED:
                        _cache.popitem(last=False)
                return _cache[key]
        except LocationError:
            raise
        except Exception as exc:  # a pass that came in with an archive, or one a library refuses
            log.warning("%s: its scale sheet cannot be looked for", folder, exc_info=True)
            raise HTTPException(404, "the pass's cameras or records cannot be read") from exc
