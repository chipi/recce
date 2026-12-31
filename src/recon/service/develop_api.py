"""The develop step in the Studio: presets, light groups and the panel's routes (plan: workflows
and develop). The renditions themselves are recon.service.renditions.

A preset is a look: a group's matching recipe holds its white balance and one exposure, and
everything else goes to the look."""

from __future__ import annotations

import io
import json
import logging
import math
import re
import threading
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from PIL import Image, ImageOps
from pydantic import BaseModel, Field

from recon import decode, develop, develop_import, limits
from recon import workflows as wf
from recon.develop import Recipe
from recon.project import Project, new_id
from recon.project.layout import LocationError
from recon.project.store import atomic_write
from recon.safe import UnsafeNameError
from recon.service import importing, photo_info, renditions

log = logging.getLogger("recon.service")

SYSTEM_NAMES = {
    "neutral": "Neutral",
    "daylight": "Daylight",
    "underwater-blue": "Underwater, ambient blue",
    "underwater-green": "Underwater, ambient green",
    "underwater-lights": "Underwater, with lights",
}
_ID = re.compile(r"[a-z0-9][A-Za-z0-9-]{0,63}")
_SCALARS = ("exposure", "temperature", "tint", "contrast", "saturation", "red", "dehaze")
# Far beyond any slider, and short of what overflows the arithmetic.
_REACH = 10.0
_WB_REACH = 32.0
LINEAR_CACHE = 8
SAMPLES_MEASURED = 120


def recipe_from(data: dict) -> Recipe:
    """A recipe from a request; 422 when it is not one."""

    def numbers(values: object) -> bool:
        return isinstance(values, list | tuple) and all(
            type(v) in (int, float) and math.isfinite(v) for v in values
        )

    try:
        if not numbers([data[k] for k in _SCALARS if k in data]):
            raise ValueError("every setting is a number")
        if not numbers(data.get("grade", ())):
            raise ValueError("grade is a list of numbers")
        wb = data.get("wb")
        if wb is not None and not (
            numbers(wb) and len(wb) == 3 and all(0 < v <= _WB_REACH for v in wb)
        ):
            raise ValueError("wb is null or three multipliers above zero")
        recipe = Recipe.from_dict(data)
        scalars = {k: float(getattr(recipe, k)) for k in _SCALARS}
        if any(abs(v) > _REACH for v in (*scalars.values(), *recipe.grade)):
            raise ValueError(f"a setting reaches at most {_REACH:g}")
    except (TypeError, ValueError) as exc:
        raise HTTPException(422, f"recipe: {exc}") from exc
    return replace(recipe, **scalars)


class PresetStore:
    """The system presets, and a person's under `develop-presets/` in the Studio's home."""

    def __init__(self, home: Path) -> None:
        self.folder = home / "develop-presets"

    def _own(self) -> list[dict]:
        out = []
        for path in self.folder.glob("*.json"):
            try:
                doc = json.loads(path.read_text())
                # A file from before a field existed gives it at its neutral value.
                doc["recipe"] = Recipe.from_dict(doc["recipe"]).to_dict()
                out.append({k: doc[k] for k in ("id", "name", "recipe")} | {"kind": "look"})
            except (OSError, ValueError, KeyError, TypeError):
                continue  # a damaged file hides one preset, it does not fail the listing
        return sorted(out, key=lambda p: (p["name"].lower(), p["id"]))

    def own_ids(self) -> list[str]:
        return [p["id"] for p in self._own()]

    def all(self) -> list[dict]:
        system = [
            {
                "id": pid,
                "name": SYSTEM_NAMES[pid],
                "system": True,
                "kind": "look",
                "recipe": recipe.to_dict(),
            }
            for pid, recipe in develop.PRESETS.items()
        ]
        return system + [{**p, "system": False} for p in self._own()]

    def get(self, pid: str) -> Recipe | None:
        found = next((p for p in self.all() if p["id"] == pid), None)
        return Recipe.from_dict(found["recipe"]) if found else None

    def create(self, name: str, recipe: Recipe) -> dict:
        recipe = replace(recipe, wb=None)
        slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40].strip("-")
        doc = {
            "id": new_id(slug or "preset"),
            "name": name,
            "kind": "look",
            "recipe": recipe.to_dict(),
        }
        atomic_write(self.folder / f"{doc['id']}.json", json.dumps(doc, indent=2).encode())
        return {**doc, "system": False}

    def restore(self, doc: object) -> bool:
        """A preset of a backup, with its id; False when there is one, or it is not a preset."""
        try:
            pid, name = str(doc["id"]), str(doc["name"])[:200]
            recipe = recipe_from(doc["recipe"])
        except (HTTPException, KeyError, TypeError, ValueError, AttributeError):
            return False
        path = self.folder / f"{pid}.json"
        if not _ID.fullmatch(pid) or pid in develop.PRESETS or path.exists():
            return False
        said = {"id": pid, "name": name, "kind": "look", "recipe": recipe.to_dict()}
        atomic_write(path, json.dumps(said, indent=2).encode())
        return True

    def delete(self, pid: str) -> None:
        if pid in develop.PRESETS:
            raise HTTPException(403, "a system preset cannot be deleted")
        path = self.folder / f"{pid}.json"
        if not _ID.fullmatch(pid) or not path.is_file():
            raise HTTPException(404, f"no preset {pid}")
        path.unlink()


def _readable(path: Path) -> bool:
    try:
        # Asked of the decode worker: an import measures files it has not stored yet.
        said = importing.describe(path)
        limits.refuse_over((said and said["pixels"]) or 0, "the photograph")
    except (decode.DecodeError, decode.DecodeUnavailableError, OSError) as exc:
        log.warning("%s is not measured: %s", path, exc)
        return False
    except limits.LimitError as exc:
        log.warning("%s is not measured: %s", path, exc)
        return False
    if not develop.is_raw(path):
        return True
    try:
        renditions.upright_size(path)
    except Exception:  # LibRaw's errors have no common base with OSError
        return False
    return True


NO_LEVEL = {"wb": None, "exposure": 0.0}


def measure(paths: list[Path]) -> dict:
    """A group's level: the white balance and the one exposure its matching rendition takes,
    under any look. RAW is measured; other photographs stay as they are."""
    paths = [p for p in paths if _readable(p)]
    if not any(develop.is_raw(p) for p in paths):
        return dict(NO_LEVEL)
    try:
        found = develop.group_recipe(paths)
    except Exception:  # a photograph that cannot be measured leaves the group as it is
        log.exception("measuring a light group failed")
        return dict(NO_LEVEL)
    wb = None if found.wb is None else list(found.wb)
    return {"wb": wb, "exposure": found.exposure}


def _resolved(recipe: Recipe, matrix: np.ndarray | None) -> Recipe:
    """A recipe's absolute white balance as this camera's multipliers. Without a camera matrix
    (no sensor data) it cannot apply, and goes."""
    if recipe.light is None:
        return recipe
    if matrix is None:
        return replace(recipe, light=None)
    wb = develop.kelvin_to_wb(matrix, *recipe.light)
    return replace(recipe, wb=tuple(round(v, 4) for v in wb), light=None)


def matched(level: dict) -> Recipe:
    wb = None if level["wb"] is None else tuple(level["wb"])
    return Recipe(wb=wb, exposure=level["exposure"])


def look_of(preset: Recipe, matching: Recipe, matrix: np.ndarray | None) -> Recipe | None:
    """A preset on a group, as its look: the preset's exposure is on top of the group's, its
    white balance the group's unless it states one. None for a preset that changes nothing."""
    if preset == Recipe():
        return None
    exposure = round(preset.exposure + matching.exposure, 3)
    return _resolved(replace(preset, wb=matching.wb, exposure=exposure), matrix)


def _matrix(path: Path) -> np.ndarray | None:
    try:
        return develop.camera_color(path)[0]
    except Exception:  # LibRaw's errors have no common base with OSError
        log.warning("no colour matrix of %s", path)
        return None


def _migrate(project: Project, run_id: str) -> None:
    """Keep a group stored before matching was neutral in its current form."""
    entry = renditions.load_groups(project).get(run_id)
    if entry is not None and (moved := develop.migrate_entry(entry)) is not entry:
        renditions.save_group(project, run_id, moved)


def _level(project: Project, run_id: str) -> dict:
    return renditions.load_groups(project).get(run_id, {}).get("level") or dict(NO_LEVEL)


def _workflow_presets(
    workflows: wf.WorkflowStore, project: Project, run_id: str
) -> tuple[str, str | None]:
    """The preset and look the run's workflow asks for: the import's own, else the project's."""
    ref = project.run(run_id)["header"].get("workflow") or project.workflow
    try:
        step = wf.resolve(workflows.get(ref["id"], ref["version"]))["develop"]
    except wf.WorkflowError:
        return "neutral", None
    if not step["on"]:
        return "neutral", None
    return "neutral", step["settings"]["look"]


def _entry(preset: str, matching: Recipe, look: Recipe | None, level: dict) -> dict:
    return {
        "preset": preset,
        "level": level,
        "matching": matching.to_dict(),
        "look": None if look is None else look.to_dict(),
    }


def import_group(
    project: Project,
    run_id: str,
    files: list[Path],
    workflows: wf.WorkflowStore,
    presets: PresetStore,
) -> None:
    """Set an imported run's recipes from its workflow, before its photographs are read."""
    try:
        preset, look = _workflow_presets(workflows, project, run_id)
        chosen = look or preset
        base = presets.get(chosen)
        if base is None:
            project.log(f"develop: there is no preset {chosen}; {run_id} has no look")
            chosen, base = "neutral", Recipe()
        level = measure(files)
        raws = [p for p in files if develop.is_raw(p)]
        matrix = _matrix(raws[len(raws) // 2]) if raws and base.light else None
        matching = matched(level)
        entry = _entry(chosen, matching, look_of(base, matching, matrix), level)
        renditions.save_group(project, run_id, entry)
    except Exception:  # recipes are not the import: without them the run is neutral
        log.exception("setting the develop recipes of %s failed", run_id)


def _luminances(project: Project, photos: list[dict]) -> dict[str, float]:
    """Each sampled photograph's median luminance, measured once."""
    path = project.recce_dir / "develop-luminance.json"
    with renditions.lock_for(path):
        try:
            known = json.loads(path.read_text())
        except (FileNotFoundError, ValueError):
            known = {}
        out, new = {}, False
        for p in photos[:: max(1, math.ceil(len(photos) / SAMPLES_MEASURED))]:
            if p["sha256"] not in known:
                try:
                    source = renditions.original_path(project, p["run"], p["id"])
                    limits.check_pixels(source, what="the photograph")
                    known[p["sha256"]] = develop.small_luminance(source)
                except LocationError:  # a disk that is away is no unreadable photograph
                    raise
                except Exception:  # an unreadable photograph is no sample
                    log.warning("no luminance of %s/%s", p["run"], p["id"])
                    continue
                new = True
            out[p["id"]] = known[p["sha256"]]
        if new:
            atomic_write(path, json.dumps(known).encode())
    return out


def _samples(project: Project, photos: list[dict]) -> list[dict]:
    measured = _luminances(project, photos)
    ranked = sorted(measured, key=lambda pid: (measured[pid], pid))
    picks = []
    if ranked:
        picks = [
            (ranked[len(ranked) // 2], "Median"),
            (ranked[0], "Darkest"),
            (ranked[-1], "Brightest"),
        ]
    picks += [(photos[0]["id"], "First"), (photos[-1]["id"], "Last")]
    seen: dict[str, str] = {}
    for pid, label in picks:
        seen.setdefault(pid, label)
    return [{"photo_id": pid, "label": label} for pid, label in seen.items()]


def _name(run: dict, photos: int) -> str:
    if run["device"] != "import":
        return run["device"] or "Capture"
    stamp = run["header"].get("captured", {}).get("from") or run["started_at"]
    day = datetime.fromisoformat(stamp.removesuffix("Z"))
    return f"Import, {day.day} {day:%b}, {photos} photograph{'' if photos == 1 else 's'}"


def _reference(photos: list[dict], samples: list[dict]) -> str | None:
    """The RAW photograph whose camera matrix speaks for a group: the median sample, else the
    first; None for a group without RAW."""
    raws = [p["id"] for p in photos if develop.is_raw(Path(p["id"]))]
    median = next((s["photo_id"] for s in samples if s["label"] == "Median"), None)
    return median if median in raws else next(iter(raws), None)


def _color(project: Project, run_id: str, photo_id: str) -> tuple | None:
    """A photograph's colour matrix and as-shot multipliers, or None when there is no reading it."""
    try:
        return develop.camera_color(renditions.original_path(project, run_id, photo_id))
    except LocationError:
        raise
    except Exception:  # LibRaw's errors have no common base with OSError
        log.warning("no colour matrix of %s/%s", run_id, photo_id)
        return None


def _kelvin(matrix: np.ndarray, wb: tuple | list) -> dict:
    """Multipliers as Kelvin and tint. Beyond what those say, `out_of_range` and the
    multipliers themselves, the numbers being only the nearest they reach."""
    kelvin, tint = develop.wb_to_kelvin(matrix, tuple(wb))
    out = {"kelvin": round(kelvin), "tint": round(tint, 1)}
    if not develop.representable(matrix, tuple(wb)):
        out |= {"out_of_range": True, "wb": [round(v, 4) for v in wb]}
    return out


def _white_balance(
    project: Project,
    run_id: str,
    reference: str | None,
    matching: Recipe,
    look: Recipe | None,
    level: dict,
) -> dict | None:
    """The Kelvin and tint of the group's matching recipe; as `as_shot` those of its level, and as
    `look` those of a look that has a white balance of its own."""
    color = None if reference is None else _color(project, run_id, reference)
    if color is None:
        return None
    matrix, camera = color
    return _kelvin(matrix, matching.wb or camera) | {
        "as_shot": _kelvin(matrix, level["wb"] or camera),
        "look": None if look is None or look.wb is None else _kelvin(matrix, look.wb),
    }


def group_out(project: Project, run_id: str, photos: list[dict]) -> dict:
    _migrate(project, run_id)
    preset, matching, look = renditions.group(project, run_id)
    raw = any(develop.is_raw(Path(p["id"])) for p in photos)
    level = _level(project, run_id)
    samples = _samples(project, photos)
    reference = _reference(photos, samples)
    return {
        "id": run_id,
        "name": _name(project.run(run_id), len(photos)),
        "photos": len(photos),
        "raw": raw,
        "reduced": not raw,
        "preset": preset,
        "matching": matching.to_dict(),
        "look": None if look is None else look.to_dict(),
        "level": level,
        "white_balance": _white_balance(project, run_id, reference, matching, look, level),
        "samples": samples,
        "renditions": renditions.stats(project, run_id, matching),
    }


class _Linears:
    """The linear arrays behind the last few previews, so that a slider only applies the recipe."""

    def __init__(self) -> None:
        self._held: OrderedDict[tuple, np.ndarray] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key: tuple, make: Callable[[], np.ndarray]) -> np.ndarray:
        with renditions.lock_for(key):
            with self._lock:
                if key in self._held:
                    self._held.move_to_end(key)
                    return self._held[key]
            made = make()
            with self._lock:
                self._held[key] = made
                while len(self._held) > LINEAR_CACHE:
                    self._held.popitem(last=False)
            return made


def _linear_at(source: Path, wb: tuple | None, long_side: int, red: float) -> np.ndarray:
    half = develop.is_raw(source) and max(renditions.upright_size(source)) >= 2 * long_side
    lin = develop.linear(source, wb, half, **({"red": red} if red else {}))
    scale = long_side / max(lin.shape[:2])
    if scale >= 1:
        return lin
    size = (round(lin.shape[1] * scale), round(lin.shape[0] * scale))
    return cv2.resize(lin, size, interpolation=cv2.INTER_AREA)


# How a photograph that may carry its settings starts: JPEG, TIFF and DNG, PNG, Fuji RAW.
_PHOTOGRAPHS = (b"\xff\xd8\xff", b"II*\x00", b"MM\x00*", b"\x89PNG\r\n\x1a\n", b"FUJIFILM")


async def _preset_bytes(file: UploadFile) -> bytes:
    """A preset file, no more read than its kind may be: a sidecar is small, a developed
    photograph that carries its settings is as large as a photograph."""
    head = await file.read(16)
    photograph = head.startswith(_PHOTOGRAPHS) or head[4:8] == b"ftyp"
    most = limits.PHOTOGRAPH_BYTES if photograph else limits.SIDECAR_BYTES
    data = head
    if file.size is None or file.size <= most:
        data += await file.read(max(most + 1 - len(head), 0))
    if len(data) > most or (file.size or 0) > most:
        raise HTTPException(413, f"a preset file of this kind is at most {most >> 20} MB")
    return data


class PresetBody(BaseModel):
    name: str
    kind: str
    recipe: dict


class GroupBody(BaseModel):
    preset: str | None = None
    matching: dict | None = None
    look: dict | None = None


class BalanceBody(BaseModel):
    kelvin: float
    tint: float


class PickBody(BaseModel):
    photo_id: str
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)


_NEEDS_RAW = "white balance in Kelvin and the neutral picker need RAW photographs"


def _usable(wb: tuple[float, float, float]) -> list[float]:
    """Multipliers as a recipe takes them; 422 when they are beyond one."""
    if not all(0 < v <= _WB_REACH for v in wb):
        raise HTTPException(422, "this camera cannot be balanced that far")
    return [round(v, 4) for v in wb]


class PreviewBody(BaseModel):
    photo_id: str
    recipe: dict | None = None
    long_side: int = Field(1400, ge=64, le=2400)


def add_routes(  # noqa: C901 - a route table in one closure
    router: APIRouter,
    project_of: Callable[[str], Project],
    workflows: wf.WorkflowStore,
    presets: PresetStore,
    owner: list | None = None,
) -> None:
    """`owner` guards every route that writes: a paired phone reads and previews only."""
    linears = _Linears()

    def members(project: Project, group_id: str) -> list[dict]:
        photos = project.photos(group_id)
        if not photos:
            raise HTTPException(404, f"no group {group_id}")
        return photos

    def not_during_a_pass(project: Project) -> None:
        if project.running_job():
            raise HTTPException(409, "a full pass is running: its recipes stay until it ends")

    def group_matrix(project: Project, group_id: str, photos: list[dict]) -> np.ndarray | None:
        reference = _reference(photos, _samples(project, photos))
        color = None if reference is None else _color(project, group_id, reference)
        return None if color is None else color[0]

    def originals(project: Project, photos: list[dict]) -> list[Path]:
        found = []
        for p in photos:
            try:
                found.append(renditions.original_path(project, p["run"], p["id"]))
            except UnsafeNameError as exc:
                log.warning("a photograph is taken for missing: %s", exc)
        return found

    @router.get("/develop/presets")
    def preset_list() -> dict:
        return {"presets": presets.all()}

    @router.post("/develop/presets", dependencies=owner)
    def preset_create(body: PresetBody) -> dict:
        name = body.name.strip()
        if not name or len(name) > wf.MAX_NAME_CHARS:
            raise HTTPException(422, f"name must be 1 to {wf.MAX_NAME_CHARS} characters")
        if body.kind not in renditions.KINDS:
            raise HTTPException(422, f"kind must be one of {list(renditions.KINDS)}")
        return presets.create(name, recipe_from(body.recipe))

    @router.post("/develop/presets/import", dependencies=owner)
    async def preset_import(file: UploadFile = File(...), kind: str = "look") -> dict:  # noqa: B008
        """A preset from a Lightroom sidecar or a developed photograph that carries its settings."""
        if kind not in renditions.KINDS:
            raise HTTPException(422, f"kind must be one of {list(renditions.KINDS)}")
        data = await _preset_bytes(file)
        try:
            # On a thread: parsing on the event loop stops every other request.
            recipe, report = await run_in_threadpool(develop_import.recipe_from, data)
        except develop_import.NoSettingsError as exc:
            raise HTTPException(422, str(exc)) from exc
        name = develop_import.name_for(file.filename or "")
        return {"preset": presets.create(name, recipe), "report": report}

    @router.delete("/develop/presets/{preset_id}", dependencies=owner)
    def preset_delete(preset_id: str) -> dict:
        presets.delete(preset_id)
        return {"deleted": preset_id}

    @router.get("/projects/{project_id}/develop")
    def group_list(project_id: str) -> dict:
        project = project_of(project_id)
        by_run: dict[str, list[dict]] = {}
        for p in project.photos():
            by_run.setdefault(p["run"], []).append(p)
        files = (f for photos in by_run.values() for f in originals(project, photos))
        total = sum(f.stat().st_size for f in files if f.is_file())
        ordered = [r["run_id"] for r in project.detail()["runs"] if r["run_id"] in by_run]
        return {
            "groups": [group_out(project, run_id, by_run[run_id]) for run_id in ordered],
            "originals_mb": round(total / 1e6, 3),
        }

    @router.put("/projects/{project_id}/develop/{group_id}", dependencies=owner)
    def group_put(project_id: str, group_id: str, body: GroupBody) -> dict:
        project = project_of(project_id)
        photos = members(project, group_id)
        not_during_a_pass(project)
        given = body.model_fields_set
        if "matching" in given and body.matching is None:
            raise HTTPException(422, "matching cannot be null")
        matching = None if body.matching is None else recipe_from(body.matching)
        look = None if body.look is None else recipe_from(body.look)
        reduced = not any(develop.is_raw(Path(p["id"])) for p in photos)
        if matching is not None and matching != matching.neutral_part(reduced):
            raise HTTPException(
                422,
                "matching takes white balance and exposure only: anything else would change "
                "what geometry reads and belongs in look",
            )
        _migrate(project, group_id)
        preset, held, held_look = renditions.group(project, group_id)
        matching = matching or held
        base = None
        if body.preset is not None:
            base = presets.get(body.preset)
            if base is None:
                raise HTTPException(422, f"there is no preset {body.preset}")
            preset = body.preset
        wanted = look if "look" in given else held_look if base is None else base
        matrix = None
        if wanted is not None and wanted.light is not None:
            matrix = group_matrix(project, group_id, photos)
        if "look" in given:
            look = None if look is None else _resolved(look, matrix)
        else:
            look = held_look if base is None else look_of(base, matching, matrix)
        entry = _entry(preset, matching, look, _level(project, group_id))
        renditions.save_group(project, group_id, entry)
        renditions.prune(project)
        project.log(f"develop: {group_id} changed, preset {preset}")
        return group_out(project, group_id, photos)

    @router.post("/projects/{project_id}/develop/{group_id}/reset", dependencies=owner)
    def group_reset(project_id: str, group_id: str) -> dict:
        project = project_of(project_id)
        photos = members(project, group_id)
        not_during_a_pass(project)
        if group_id in renditions.load_groups(project):
            preset = renditions.group(project, group_id)[0]
            base = presets.get(preset)
            if base is None:
                preset, base = "neutral", Recipe()
            suggested = _workflow_presets(workflows, project, group_id)[1]
            if base == Recipe() and suggested and presets.get(suggested):
                preset, base = suggested, presets.get(suggested)
            level = _level(project, group_id)
            matching = matched(level)
            matrix = group_matrix(project, group_id, photos) if base.light else None
            entry = _entry(preset, matching, look_of(base, matching, matrix), level)
            renditions.save_group(project, group_id, entry)
            renditions.prune(project)
            project.log(f"develop: {group_id} reset to the preset {preset}")
        return group_out(project, group_id, photos)

    @router.post("/projects/{project_id}/develop/{group_id}/white-balance")
    def white_balance(project_id: str, group_id: str, body: BalanceBody) -> dict:
        """The multipliers for a Kelvin and tint; nothing is saved."""
        project = project_of(project_id)
        photos = members(project, group_id)
        for name, value, (low, high) in (
            ("kelvin", body.kelvin, develop.KELVIN_RANGE),
            ("tint", body.tint, develop.TINT_RANGE),
        ):
            if not low <= value <= high:
                raise HTTPException(422, f"{name} is a number in {low:g}..{high:g}")
        reference = _reference(photos, _samples(project, photos))
        if reference is None:
            raise HTTPException(422, _NEEDS_RAW)
        color = _color(project, group_id, reference)
        if color is None:
            raise HTTPException(422, "the camera's colour matrix cannot be read")
        wb = develop.kelvin_to_wb(color[0], body.kelvin, body.tint)
        return {"wb": _usable(wb), "kelvin": body.kelvin, "tint": body.tint}

    @router.get("/projects/{project_id}/develop/{group_id}/photos/{photo_id}/info")
    def photo_information(project_id: str, group_id: str, photo_id: str) -> dict:
        project = project_of(project_id)
        if not any(p["id"] == photo_id for p in members(project, group_id)):
            raise HTTPException(404, "no such photograph in this group")
        return photo_info.photo_info(renditions.original_path(project, group_id, photo_id))

    @router.post("/projects/{project_id}/develop/{group_id}/pick-neutral")
    def pick_neutral(project_id: str, group_id: str, body: PickBody) -> dict:
        """The multipliers that make a picked point neutral; nothing is saved."""
        project = project_of(project_id)
        photo = next((p for p in members(project, group_id) if p["id"] == body.photo_id), None)
        if photo is None:
            raise HTTPException(404, "no such photograph in this group")
        source = renditions.original_path(project, group_id, photo["id"])
        if not develop.is_raw(source):
            raise HTTPException(422, _NEEDS_RAW)
        try:
            limits.check_pixels(source, what="the photograph")
            camera = linears.get(
                (photo["sha256"], "camera"), lambda: develop.camera_linear(source, half=True)
            )
        except Exception as exc:  # LibRaw's errors have no common base with OSError
            log.warning("no neutral from %s: %r", source, exc)
            raise HTTPException(422, "the photograph cannot be read") from exc
        height, width = camera.shape[:2]
        x = min(int(body.x * width), width - 1)
        y = min(int(body.y * height), height - 1)
        radius = max(2, round(max(width, height) / 300))
        try:
            found = develop.neutral_wb(camera, x, y, radius)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        wb = _usable(found)
        color = _color(project, group_id, photo["id"])
        light = {"kelvin": None, "tint": None} if color is None else _kelvin(color[0], wb)
        return {"wb": wb, **light}

    @router.post("/projects/{project_id}/develop/{group_id}/preview")
    def preview(project_id: str, group_id: str, body: PreviewBody) -> Response:
        project = project_of(project_id)
        photo = next((p for p in members(project, group_id) if p["id"] == body.photo_id), None)
        if photo is None:
            raise HTTPException(404, "no such photograph in this group")
        recipe = None if body.recipe is None else recipe_from(body.recipe)
        source = renditions.original_path(project, group_id, photo["id"])
        side = body.long_side
        try:
            limits.check_pixels(source, what="the photograph")
            if recipe is None and not develop.is_raw(source):
                if limits.is_heif(source):
                    image = Image.fromarray(decode.call(decode.heif_rgb, source, True))
                else:
                    with Image.open(source, formats=limits.IN_PROCESS_FORMATS) as im:
                        image = ImageOps.exif_transpose(im).convert("RGB")
                image.thumbnail((side, side), Image.Resampling.LANCZOS)
            else:
                recipe = recipe or Recipe()
                red = recipe.red if develop.is_raw(source) else 0.0
                lin = linears.get(
                    (photo["sha256"], recipe.wb, red, side),
                    lambda: _linear_at(source, recipe.wb, side, red),
                )
                image = Image.fromarray(develop.apply(lin, recipe, red_in_linear=bool(red)))
        except Exception as exc:  # LibRaw's errors have no common base with OSError
            log.warning("no preview of %s: %r", source, exc)
            raise HTTPException(422, "the photograph cannot be read") from exc
        buf = io.BytesIO()
        image.save(buf, "JPEG", quality=88)
        return Response(buf.getvalue(), media_type="image/jpeg")
