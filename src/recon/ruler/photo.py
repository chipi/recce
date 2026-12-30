"""A photograph of a run as the model's pinhole camera would have taken it: turned as the model
saw it, and its lens distortion taken out."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import pycolmap
from PIL import Image, ImageOps

from recon import decode, develop, limits, sfm
from recon.ruler.load import Camera, Runs, used_photographs
from recon.safe import UnsafeNameError, safe_name

# With several lenses stated, how far a photograph's pinhole may be from the one a lens gives.
_FOCAL_TOLERANCE = 0.005

FROM_DATASHEET = "datasheet.sfm.cameras"
FROM_PHONE = "the photograph's own intrinsics in images.json, taken as a pinhole"


class PhotoError(ValueError):
    """This photograph cannot be compared; the message says why."""


def _lens(entry: dict) -> pycolmap.Camera:
    camera = pycolmap.Camera(model=entry["model"], params=entry["params"], width=1, height=1)
    # A pass without the size held the principal point in the middle.
    camera.width = entry.get("width") or round(2 * camera.principal_point_x)
    camera.height = entry.get("height") or round(2 * camera.principal_point_y)
    return camera


def lenses(sheet: dict) -> list[pycolmap.Camera]:
    said = (sheet.get("sfm") or {}).get("cameras")
    if not isinstance(said, list):
        return []
    return [_lens(e) for e in said if isinstance(e, dict) and "model" in e and "params" in e]


def lens_for(found: list[pycolmap.Camera], camera: Camera) -> pycolmap.Camera:
    """The datasheet does not say which photograph had which lens: with several, the one whose
    undistorted focal lengths are the photograph's."""
    if len(found) == 1:
        return found[0]
    options = sfm.undistortion(max(max(c.width, c.height) for c in found))

    def off(lens: pycolmap.Camera) -> float:
        made = pycolmap.undistort_camera(options, lens)
        return max(
            abs(made.focal_length_x / camera.fx - 1), abs(made.focal_length_y / camera.fy - 1)
        )

    best = min(found, key=off)
    if off(best) > _FOCAL_TOLERANCE:
        raise PhotoError("none of the datasheet's lenses gives this photograph's focal length")
    return best


def phone_lens(record: dict) -> pycolmap.Camera:
    k = record["intrinsics"]
    return pycolmap.Camera(
        model="PINHOLE",
        params=[k["fx"], k["fy"], k["cx"], k["cy"]],
        width=int(record["width"]),
        height=int(record["height"]),
    )


def read(path: Path, upright: bool = True) -> np.ndarray:
    """RGB; `upright`: turned as the file's orientation asks, as a working copy of a camera's
    photograph is. A phone's stays as stored."""
    if not path.is_file():
        raise PhotoError("the photograph is not in the runs folder")
    if develop.is_raw(path):
        raise PhotoError("a RAW photograph: the ruler does not develop RAW")
    try:
        if limits.is_heif(path):
            return np.asarray(decode.call(decode.heif_rgb, str(path), upright))
        with decode.open_still(path) as im:
            return np.asarray((ImageOps.exif_transpose(im) if upright else im).convert("RGB"))
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        raise PhotoError(f"the photograph cannot be read ({type(exc).__name__})") from exc


def source_file(runs: Runs, sheet: dict, key: tuple[str, str]) -> Path:
    """The file the model was made from: the photograph, or for a RAW or developed one the
    working copy the project cached under the recipe the datasheet names."""
    original = runs.original(key)
    recipe = ((used_photographs(sheet) or {}).get(key) or {}).get("recipe")
    if not recipe:
        if develop.is_raw(original):
            raise PhotoError("a RAW photograph, and the datasheet names no recipe for it")
        return original
    try:
        recipe = safe_name(recipe, what="recipe")
    except UnsafeNameError as exc:
        raise PhotoError("the datasheet's recipe is not a name") from exc
    working = ((sheet.get("provenance") or {}).get("working") or {}).get("long_side")
    renditions = runs.folder.parent / "recce" / "renditions"
    for name in (f"{recipe}-{working}", recipe):
        path = renditions / name / key[0] / f"{Path(key[1]).stem}.jpg"
        if path.is_file():
            return path
    raise PhotoError("its developed copy is not in the project's recce/renditions")


def undistorted(
    picture: np.ndarray, lens: pycolmap.Camera, camera: Camera
) -> tuple[np.ndarray, np.ndarray]:
    """The picture at `camera`'s size and pinhole, and which of its pixels the photograph has."""
    height, width = picture.shape[:2]
    sx, sy = width / lens.width, height / lens.height
    if abs(sx / sy - 1) > 0.01:
        raise PhotoError("the photograph's shape is not the lens's")
    # Reduced first, by area, to about the detail asked for, so that the remap does not alias.
    reduce = min(1.0, camera.fx / (lens.focal_length_x * sx))
    if reduce < 1:
        size = (max(1, round(width * reduce)), max(1, round(height * reduce)))
        picture = cv2.resize(picture, size, interpolation=cv2.INTER_AREA)
    sx, sy = picture.shape[1] / lens.width, picture.shape[0] / lens.height
    at = np.asarray(lens.img_from_cam(camera.rays().reshape(-1, 3)))
    x = (at[:, 0] * sx).reshape(camera.height, camera.width) - 0.5
    y = (at[:, 1] * sy).reshape(camera.height, camera.width) - 0.5
    inside = (x > -0.5) & (y > -0.5)
    inside &= (x < picture.shape[1] - 0.5) & (y < picture.shape[0] - 0.5)
    out = cv2.remap(
        picture,
        x.astype(np.float32),
        y.astype(np.float32),
        cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_REPLICATE,
    )
    return out, inside


class Photographs:
    """The photographs of one reconstruction's cameras."""

    def __init__(self, runs: Runs, sheet: dict) -> None:
        self.runs, self.sheet = runs, sheet
        self.lenses = lenses(sheet)
        self.used: set[str] = set()

    def lens(self, camera: Camera) -> tuple[pycolmap.Camera, str]:
        """The lens the pass solved for this photograph, and where it is stated."""
        if self.lenses:
            return lens_for(self.lenses, camera), FROM_DATASHEET
        record = self.runs.record(camera.key) or {}
        if self.runs.from_phone(camera.key) and record.get("intrinsics"):
            return phone_lens(record), FROM_PHONE
        raise PhotoError("the datasheet states no lens and this is no phone photograph")

    def taken(self, camera: Camera, size: Camera) -> tuple[np.ndarray, np.ndarray]:
        """The photograph as `size` (the camera at another size) sees it."""
        key = camera.key
        phone = self.runs.from_phone(key)
        lens, source = self.lens(camera)
        path = source_file(self.runs, self.sheet, key)
        self.used.add(source)
        return undistorted(read(path, upright=not phone), lens, size)
