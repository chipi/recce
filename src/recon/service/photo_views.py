"""A region of one photograph as a JPEG, cut from the picture the pass was made from: the
photograph itself, or for a RAW or developed one the project's developed working copy.

A region is asked for in pixels of the photograph at its full size, the origin at the top left
corner of its top left pixel, the frame of check points' observations. It is never enlarged."""

from __future__ import annotations

import contextlib
import io
import math
import threading
from collections.abc import Callable
from concurrent.futures import Future
from pathlib import Path

import numpy as np
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import JSONResponse, Response
from PIL import Image, ImageOps

from recon import decode, develop, limits
from recon.project import Project
from recon.project.layout import LocationError
from recon.ruler import target
from recon.ruler.load import Reconstruction, used_photographs
from recon.safe import UnsafeNameError, safe_name
from recon.service import renditions

# The longest side of what is served; the smallest and largest side of a region asked for.
MOST_PX = 2048
LEAST_PX = 16
MOST_SIDE = 100_000
# Each cut decodes a whole photograph.
_slots = threading.Semaphore(3)
# The last photographs a centre was looked for in, in grey: marking clicks one several times.
_KEPT = 5
_greys: dict[tuple, Future] = {}
_greys_lock = threading.Lock()
# A mark said to be centred is one the program finds this near itself, in pixels of the full size.
CENTRE_PX = 0.5


class NoPictureError(ValueError):
    """There is no picture to cut; the message says why."""


def picture_of(project: Project, sheet: dict, run_id: str, photo_id: str) -> Path:
    """The file a photograph's pixels are read from, as the pass with `sheet` read them.
    UnsafeNameError for a name that leads out of the project."""
    said = (used_photographs(sheet) or {}).get((run_id, photo_id)) or {}
    if recipe := said.get("recipe"):
        recipe = safe_name(recipe, what="recipe")
        run = safe_name(run_id, what="run id")
        stem = safe_name(Path(photo_id).stem, what="photograph id")
        working = ((sheet.get("provenance") or {}).get("working") or {}).get("long_side")
        for name in (f"{recipe}-{working}", recipe):
            path = project.layout.where(f"recce/renditions/{name}/{run}/{stem}.jpg")
            if path.is_file():
                return path
        raise NoPictureError("its developed working copy is no longer in the project")
    path = renditions.original_path(project, run_id, photo_id)
    if develop.is_raw(path):
        raise NoPictureError("a RAW photograph, and no developed copy of it is named by a pass")
    if not path.is_file():
        raise NoPictureError("the photograph is not in the project")
    return path


def cut(
    source: str, region: tuple, full: tuple, size: int, upright: bool
) -> tuple[bytes, float] | None:
    """`region` (x, y, width, height) of the picture, and how many pixels of the full size one
    pixel of that file is. None when the region is not inside the photograph. A HEIC file is cut
    in the decode worker."""
    if limits.is_heif(Path(source)):
        limits.register_heif()
    x, y, w, h = region
    with Image.open(source) as im:
        whole = max(im.size)
        # A JPEG is decoded no larger than the answer needs.
        wanted = math.ceil(whole * min(1.0, size / max(w, h) * max(full) / whole))
        im.draft("RGB", (wanted, wanted))
        drawn = max(im.size) / whole
        picture = ImageOps.exif_transpose(im) if upright else im
        width, height = full
        if (width > height) != (picture.width > picture.height):
            width, height = height, width
        sx, sy = width / picture.width, height / picture.height
        if abs(sx / sy - 1) > 0.02:
            raise ValueError("the picture's shape is not the photograph's")
        if x < 0 or y < 0 or x + w > width or y + h > height:
            return None
        box = (x / sx, y / sy, (x + w) / sx, (y + h) / sy)
        long = max(1, min(size, round(max(w / sx, h / sy))))
        out = (max(1, round(w * long / max(w, h))), max(1, round(h * long / max(w, h))))
        made = picture.convert("RGB").resize(out, Image.Resampling.BICUBIC, box=box)
    buf = io.BytesIO()
    made.save(buf, "JPEG", quality=90)
    return buf.getvalue(), sx * drawn


def grey_of(source: str, upright: bool) -> np.ndarray:
    """A picture's luminance, turned as `cut` turns it; a HEIC file in the decode worker."""
    if limits.is_heif(Path(source)):
        limits.register_heif()
    with Image.open(source) as im:
        im.draft("L", im.size)  # a JPEG's luminance alone
        picture = ImageOps.exif_transpose(im) if upright else im
        return np.asarray(picture.convert("L"))


def _grey(source: str, upright: bool) -> np.ndarray:
    """One decode a photograph however many ask at once, and none waits for another's."""
    stat = Path(source).stat()
    key = (source, stat.st_mtime_ns, stat.st_size, upright)
    with _greys_lock:
        found = _greys.pop(key, None)
        mine = found is None
        if mine:
            found = Future()
        _greys[key] = found
        while len(_greys) > _KEPT:
            del _greys[next(iter(_greys))]
    if mine:
        try:
            args = (source, upright)
            with _slots:
                heif = limits.is_heif(Path(source))
                found.set_result(decode.call(grey_of, *args) if heif else grey_of(*args))
        except BaseException as exc:
            with _greys_lock:
                if _greys.get(key) is found:
                    del _greys[key]
            found.set_exception(exc)
    return found.result()


def find_centre(
    source: str, full: tuple[int, int], upright: bool, x: float, y: float
) -> tuple[float, float] | None:
    """The centre of the quartered target by (x, y), in pixels of the full size as `cut` takes
    them; None where there is none to be sure of. ValueError outside the photograph."""
    gray = _grey(source, upright)
    height, width = gray.shape
    if (full[0] > full[1]) != (width > height):
        full = full[1], full[0]
    sx, sy = full[0] / width, full[1] / height
    if abs(sx / sy - 1) > 0.02:
        raise NoPictureError("the picture's shape is not the photograph's")
    if not (0 <= x <= full[0] and 0 <= y <= full[1]):
        raise ValueError("outside the photograph")
    found = target.centre(gray, x / sx, y / sy)
    return None if found is None else (found.x * sx, found.y * sy)


def _full_size(photo: dict) -> tuple[int, int]:
    width, height = photo["record"].get("width"), photo["record"].get("height")
    if not all(type(v) is int and v > 0 for v in (width, height)):
        raise NoPictureError("the photograph's size is not known")
    return width, height


def is_centred(
    project: Project, folder: Path | None, key: tuple[str, str], pixel: tuple[float, float]
) -> bool:
    """Whether the program finds a printed target's centre at `pixel` itself (ADR-0053): that a
    page says it did is not taken for it. False where the photograph cannot be read."""
    run_id, photo_id = key
    try:
        if not project.has_photo(run_id, photo_id):
            return False
        photo = project.photo(run_id, photo_id)
        sheet = Reconstruction(folder).sheet if folder else {}
        source = picture_of(project, sheet, run_id, photo_id)
        limits.check_pixels(source, what="the photograph")
        upright = not renditions.from_phone(photo)
        found = find_centre(str(source), _full_size(photo), upright, *pixel)
    except Exception:  # a damaged file, or one a decoder refuses
        return False
    return found is not None and math.dist(found, pixel) <= CENTRE_PX


def add_routes(  # noqa: C901 - a route table in one closure
    router: APIRouter,
    project_of: Callable[[str], Project],
    named_pass: Callable[[Request, Project, str | None], Path | None],
    owner: list,
) -> None:
    def source_of(
        request: Request, project_id: str, run_id: str, photo_id: str, reconstruction: str | None
    ) -> tuple[Path, dict]:
        """The file to read a photograph's pixels from, and its catalog row."""
        project = project_of(project_id)
        folder = named_pass(request, project, reconstruction)
        folder = folder or project.latest_reconstruction("full", status="done")
        # Only names the catalog holds: never a path built from the request.
        if not project.has_photo(run_id, photo_id):
            raise HTTPException(404, "no such photograph")
        photo = project.photo(run_id, photo_id)
        sheet = Reconstruction(folder).sheet if folder else {}
        source = picture_of(project, sheet, run_id, photo_id)
        limits.check_pixels(source, what="the photograph")
        return source, photo

    @contextlib.contextmanager
    def readable():
        """404 in fixed words for a photograph that cannot be read."""
        try:
            yield
        except (HTTPException, LocationError):
            raise
        except (NoPictureError, UnsafeNameError) as exc:
            raise HTTPException(404, str(exc)) from exc
        except Exception as exc:  # a damaged file, or one a decoder refuses
            raise HTTPException(404, "the photograph cannot be read") from exc

    @router.get("/projects/{project_id}/photos/{run_id}/{photo_id}/region")
    def region(
        request: Request,
        project_id: str,
        run_id: str,
        photo_id: str,
        x: int,
        y: int,
        w: int,
        h: int,
        size: int = MOST_PX,
        reconstruction: str | None = None,
    ) -> Response:
        if not (LEAST_PX <= w <= MOST_SIDE and LEAST_PX <= h <= MOST_SIDE):
            raise HTTPException(422, f"a region is {LEAST_PX} to {MOST_SIDE} pixels on each side")
        if not LEAST_PX <= size <= MOST_PX:
            raise HTTPException(422, f"a picture of a region is {LEAST_PX} to {MOST_PX} px")
        with readable():
            source, photo = source_of(request, project_id, run_id, photo_id, reconstruction)
            upright = not renditions.from_phone(photo)
            args = (str(source), (x, y, w, h), _full_size(photo), size, upright)
            with _slots:
                made = decode.call(cut, *args) if limits.is_heif(source) else cut(*args)
        if made is None:
            raise HTTPException(422, "the region is not inside the photograph")
        data, copy_px = made
        headers = {
            "Cache-Control": "private, no-cache",
            "X-Recce-Copy": "developed"
            if source.parent.parent.parent.name == "renditions"
            else "photograph",
            "X-Recce-Copy-Px": f"{copy_px:.4g}",
        }
        return Response(data, media_type="image/jpeg", headers=headers)

    # From the photograph alone (ADR-0053): it takes no label, and answers with nothing of the
    # survey, of other marks or of the cameras.
    @router.get(
        "/projects/{project_id}/photos/{run_id}/{photo_id}/target-centre", dependencies=owner
    )
    def target_centre(
        request: Request,
        project_id: str,
        run_id: str,
        photo_id: str,
        x: float = Query(allow_inf_nan=False),
        y: float = Query(allow_inf_nan=False),
        reconstruction: str | None = None,
    ) -> Response:
        with readable():
            source, photo = source_of(request, project_id, run_id, photo_id, reconstruction)
            upright = not renditions.from_phone(photo)
            try:
                at = find_centre(str(source), _full_size(photo), upright, x, y)
            except NoPictureError:
                raise
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
        found = None if at is None else {"x": round(at[0], 2), "y": round(at[1], 2)}
        return JSONResponse({"found": found}, headers={"Cache-Control": "private, no-cache"})
