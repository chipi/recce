"""A stray picture among a project's photographs: a map, an overview or a logo lying in the folder,
which a full pass would place as one more camera. It has no camera data (no focal length, make or
model), is no video's frame, and is not the size of any photograph that has camera data.

An import marks what it brings (recon.project.library.LEFT_OUT); photographs a project already held
are only suggested. A set in which no photograph has camera data has no strays, nor has one where
they are many."""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path

from recon.project import Project, library
from recon.project.layout import LocationError
from recon.stages import camera_meta

log = logging.getLogger("recon.service")

# A first guess: strays are at most one for every this many photographs with camera data.
ONE_FOR_EVERY = 10

_CAMERA = ("make", "model", "focal_mm", "f35")


@lru_cache(maxsize=4096)
def _names_a_camera(path: Path, sha256: str) -> bool:
    said = camera_meta.read(path)
    return any(said.get(k) for k in _CAMERA)


def _says_camera(project: Project, photo: dict) -> bool:
    """Whether its file names a camera or a focal length; one that cannot be looked at counts as
    saying so, and is left alone."""
    try:
        path = project.stored(photo["run"], photo["record"]["file"])
        if path is None or not path.is_file():
            return True
        return _names_a_camera(path, photo["sha256"])
    except (LocationError, OSError, ValueError, KeyError):
        log.warning("%s/%s cannot be read", photo["run"], photo["id"], exc_info=True)
        return True


def _size(photo: dict) -> tuple:
    """The same upright or on its side."""
    return tuple(sorted((photo["width"] or 0, photo["height"] or 0)))


def among(photos: list[dict], says_camera: Callable[[dict], bool]) -> list[dict]:
    """Those of `photos` the rule takes for strays. `says_camera` is asked of a photograph that
    has no intrinsics."""
    stills = [p for p in photos if "video" not in p["record"]]
    known = [p for p in stills if "intrinsics" in p["record"]]
    rest = [p for p in stills if "intrinsics" not in p["record"]]
    sizes = {_size(p) for p in known}
    # No file is opened where no photograph could be one: each has the size of one with camera
    # data, or they are all one size among themselves and none has intrinsics to stand against.
    if all(_size(p) in sizes for p in rest) or (not known and len({_size(p) for p in rest}) < 2):
        return []
    # A camera's file that states a focal length and no 35 mm equivalent gets no intrinsics at
    # import (a drone's 77 photographs, 2026-12-28): what the file names counts as camera data.
    without = []
    for p in rest:
        (known if says_camera(p) else without).append(p)
    if not known:
        return []
    sizes = {_size(p) for p in known}
    strays = [p for p in without if _size(p) not in sizes]
    return strays if len(strays) * ONE_FOR_EVERY <= len(known) else []


def _among_project(project: Project, photos: list[dict]) -> list[dict]:
    kept = [p for p in photos if p["flag"] != library.REJECTED]
    return among(kept, lambda p: _says_camera(project, p))


def mark(project: Project, run_ids: list[str], only: set[str] | None = None) -> int:
    """Marks the strays among the photographs just put into `run_ids` (with `only`, those of them),
    judged against all the project's; returns how many."""
    found = [
        p
        for p in _among_project(project, project.photos())
        if p["run"] in run_ids and library.LEFT_OUT not in p["record"]
        if only is None or p["id"] in only
    ]
    for p in found:
        project.set_left_out(p["run"], p["id"], library.NO_CAMERA_DATA)
    if found:
        project.log(f"left {len(found)} photographs out of full passes: {library.STRAY_REASON}")
    return len(found)


def _said(photo: dict, rest: tuple) -> dict:
    name = photo["name"] or photo["id"]
    said = {"run_id": photo["run"], "photo_id": photo["id"], "name": name}
    return said | {"width": photo["width"], "height": photo["height"], "rest": list(rest)}


def standing(project: Project) -> dict | None:
    """The photographs left out as strays, and those only suggested; None when there are neither.
    Each with the size most of the others have, as `rest`."""
    photos = project.photos()
    left = [
        p
        for p in photos
        if p["flag"] != library.REJECTED
        and p["record"].get(library.LEFT_OUT) == library.NO_CAMERA_DATA
    ]
    suggested = [p for p in _among_project(project, photos) if library.LEFT_OUT not in p["record"]]
    if not left and not suggested:
        return None
    sizes = Counter((p["width"], p["height"]) for p in photos if "intrinsics" in p["record"])
    rest = sizes.most_common(1)[0][0] if sizes else (0, 0)
    return {
        "left_out": [_said(p, rest) for p in left],
        "suggested": [_said(p, rest) for p in suggested],
    }
