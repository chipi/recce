"""Renditions: cached JPEGs made from an original and a recipe (plan: workflows and develop).

Each light group (for now: one run) has a `matching` recipe, which geometry reads, and an optional
`look` recipe, kept in `<project>/recce/develop.json`. A rendition lives under
`recce/renditions/<recipe key>[-<long side>]/<run>/`, so a changed recipe never meets an old file.
A photograph that is not RAW and whose matching recipe is neutral has no rendition: the original
is read as it is.
"""

from __future__ import annotations

import json
import shutil
import threading
from pathlib import Path

from PIL import Image

from recon import decode, develop, limits
from recon.develop import Recipe
from recon.project import Project
from recon.project.store import atomic_write
from recon.safe import safe_name

KINDS = ("matching", "look")
_ORIENTATION = 0x0112
_state = threading.RLock()
_locks: dict[object, threading.Lock] = {}
# A full-size RAW takes hundreds of megabytes to demosaic: a page of thumbnails must not do
# forty at once.
_slots = threading.Semaphore(3)


def lock_for(key: object) -> threading.Lock:
    with _state:
        return _locks.setdefault(key, threading.Lock())


def upright_size(path: Path) -> tuple[int, int]:
    """A RAW file's width and height as developed."""
    sizes = decode.call(decode.raw_sizes, path)
    width, height = sizes["width"], sizes["height"]
    return (height, width) if sizes["flip"] in (5, 6) else (width, height)


# The clockwise turn EXIF orientation asks for. The mirrored ones are no camera's.
_TURNS = {3: 180, 6: 90, 8: 270}


def exif_turn(path: Path) -> int:
    """How far a stored file's pixels are turned, clockwise, to stand as they were taken."""
    if not limits.read_here(path):
        try:
            return _TURNS.get(decode.call(decode.heif_orientation, path), 0)
        except (decode.DecodeError, decode.DecodeUnavailableError, OSError):
            return 0
    try:
        with Image.open(path, formats=limits.IN_PROCESS_FORMATS) as im:
            return _TURNS.get(im.getexif().get(_ORIENTATION), 0)
    except (OSError, Image.DecompressionBombError):
        return 0


def from_phone(photo: dict) -> bool:
    """Whether a catalog photograph is the phone's capture: its intrinsics, pose and depth are in
    the sensor's pixels, which stay as stored. Any other stands upright wherever it is used."""
    record = photo["record"]
    return bool(record.get("pose") or "tracking_state" in record or photo.get("depth_file"))


def _state_path(project: Project) -> Path:
    return project.recce_dir / "develop.json"


def load_groups(project: Project) -> dict[str, dict]:
    try:
        groups = json.loads(_state_path(project).read_text())["groups"]
    except FileNotFoundError:
        return {}
    return {run_id: develop.migrate_entry(entry) for run_id, entry in groups.items()}


def save_group(project: Project, run_id: str, entry: dict | None) -> None:
    """Keep a group's entry, or with None drop it."""
    with _state:
        groups = load_groups(project)
        if entry is None:
            if groups.pop(run_id, None) is None:
                return
        else:
            groups[run_id] = entry
        atomic_write(_state_path(project), json.dumps({"groups": groups}, indent=2).encode())


def group(project: Project, run_id: str) -> tuple[str, Recipe, Recipe | None]:
    """A group's preset, matching recipe and look; neutral until something sets them."""
    entry = load_groups(project).get(run_id)
    if entry is None:
        return "neutral", Recipe(), None
    look = entry.get("look")
    return (
        entry["preset"],
        Recipe.from_dict(entry["matching"]),
        None if look is None else Recipe.from_dict(look),
    )


def original_path(project: Project, run_id: str, photo_id: str) -> Path:
    """A photograph's file; UnsafeNameError when it is not inside its run's folder."""
    name = safe_name(photo_id, what="photograph id")
    return project.run_file(run_id, f"images/{name}")


def _is_developed(photo_id: str, matching: Recipe) -> bool:
    return develop.is_raw(Path(photo_id)) or matching != Recipe()


def developed_path(
    project: Project, run_id: str, photo_id: str, long_side: int | None = None
) -> Path | None:
    """The matching rendition that stands in for a photograph's pixels, or None when the
    original is what to read."""
    if not _is_developed(photo_id, group(project, run_id)[1]):
        return None
    return rendition_path(project, run_id, photo_id, long_side=long_side)


def recipe_key(project: Project, run_id: str, photo_id: str) -> str | None:
    """The key of the recipe a photograph is read through; None when it is read as it is."""
    matching = group(project, run_id)[1]
    return matching.key() if _is_developed(photo_id, matching) else None


def rendition_path(
    project: Project,
    run_id: str,
    photo_id: str,
    kind: str = "matching",
    long_side: int | None = None,
) -> Path:
    """The cached rendition of a photograph, developed on first use."""
    if kind not in KINDS:
        raise ValueError(f"a rendition is one of {KINDS}")
    _, matching, look = group(project, run_id)
    recipe = matching if kind == "matching" else look
    if recipe is None:
        raise ValueError(f"the group {run_id} has no look")
    original = original_path(project, run_id, photo_id)
    name = recipe.key() + (f"-{long_side}" if long_side else "")
    out = project.layout.where(f"recce/renditions/{name}/{run_id}/{Path(photo_id).stem}.jpg")
    project.layout.require("caches")
    if out.is_file():
        return out
    project.layout.require("caches", write=True)
    with lock_for(out):
        if not out.is_file():
            with _slots:
                _render(original, recipe, long_side, out)
    return out


def _render(source: Path, recipe: Recipe, long_side: int | None, out: Path) -> None:
    limits.check_pixels(source, what="the photograph")
    raw = develop.is_raw(source)
    full = upright_size(source) if raw and long_side else None
    half = full is not None and max(full) >= 2 * long_side
    # A JPEG's rendition keeps the stored orientation and its tag, so that everything reading it
    # treats it as it treats the original: intrinsics and depth are in those pixels.
    image = Image.fromarray(develop.render(source, recipe, half, upright=False))
    if long_side:
        full = full or image.size
        scale = min(1.0, long_side / max(full))
        size = (round(full[0] * scale), round(full[1] * scale))
        if image.size != size:
            image = image.resize(size, Image.Resampling.LANCZOS)
    exif = Image.Exif()
    if not raw:
        if limits.is_heif(source):
            orientation = decode.exif_of(source).get(_ORIENTATION)
        else:
            with Image.open(source, formats=limits.IN_PROCESS_FORMATS) as im:
                orientation = im.getexif().get(_ORIENTATION)
        if orientation:
            exif[_ORIENTATION] = orientation
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(f".{out.name}.{threading.get_ident()}.tmp")
    image.save(tmp, "JPEG", quality=95, exif=exif)
    tmp.replace(out)


def stats(project: Project, run_id: str, recipe: Recipe) -> dict:
    """What a group's matching renditions take on disk."""
    key = recipe.key()
    folder = project.layout.where("recce/renditions")
    files = [*folder.glob(f"{key}/{run_id}/*.jpg"), *folder.glob(f"{key}-*/{run_id}/*.jpg")]
    return {
        "matching_mb": round(sum(f.stat().st_size for f in files) / 1e6, 3),
        "count": len(files),
    }


def prune(project: Project) -> None:
    """Delete the renditions, and thumbnails of them, that no recipe refers to any more."""
    used = {Recipe().key()}
    for run_id in load_groups(project):
        _, matching, look = group(project, run_id)
        used |= {r.key() for r in (matching, look) if r is not None}
    if not project.layout.available("caches", write=True):
        return  # pruned at a change made when the disk is there
    folder = project.layout.where("recce/renditions")
    for made in folder.iterdir() if folder.is_dir() else ():
        if made.name.split("-")[0] not in used:
            shutil.rmtree(made, ignore_errors=True)
    for thumb in project.layout.where("recce/thumbs").glob("*/*-*.jpg"):
        if thumb.stem.rsplit("-", 1)[1] not in used:
            thumb.unlink(missing_ok=True)


def used_recipes(project: Project) -> dict[str, dict]:
    """The groups whose photographs are read through a rendition, with the recipe of each: what
    a job records, for the datasheet to say what made it."""
    ids: dict[str, list[str]] = {}
    for p in project.photos():
        ids.setdefault(p["run"], []).append(p["id"])
    out = {}
    for run_id, photos in ids.items():
        matching = group(project, run_id)[1]
        if any(_is_developed(p, matching) for p in photos):
            out[run_id] = {"key": matching.key(), "recipe": matching.to_dict()}
    return out


def record_provenance(project: Project, rec_id: str, used: dict) -> None:
    path = project.layout.file(f"recce/reconstructions/{rec_id}/datasheet.json", write=True)
    sheet = json.loads(path.read_text())
    sheet.setdefault("provenance", {})["develop"] = used
    atomic_write(path, json.dumps(sheet).encode())
