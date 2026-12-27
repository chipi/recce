"""What is read of one reconstruction, once, for every finding. Read only; nothing is written.

Where the product or the ruler already defines a thing (who was placed, why not, the gap list,
completeness, surface agreement), that definition is used."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import open3d as o3d

from recon import develop, limits, photo_reason
from recon.coach import lens
from recon.coach import thresholds as limit
from recon.project import library
from recon.ruler import RULER_VERSION, agreement, complete, photo, surface_views
from recon.ruler.gauges import gauges
from recon.ruler.load import Camera, Reconstruction, Runs, cameras_of, load_mesh, read_json
from recon.ruler.render import Scene

# Caps of work for large sets; what was sampled is stated in `inputs`.
MAX_MEASURED = 600
MAX_RENDERED = 300

Key = tuple[str, str]


@dataclass
class Facts:
    name: str
    sheet: dict
    phone: bool
    given: list[Key]  # in capture order
    given_count: int
    cameras: list[Camera] = field(default_factory=list)
    points: np.ndarray | None = None
    gauges: dict = field(default_factory=dict)
    # Not placed (photographs alone) or not confirmed by the pictures (a phone's poses), with what
    # is said of each.
    missing: dict[Key, str | None] = field(default_factory=dict)
    missing_count: int = 0
    measures: dict[Key, dict] = field(default_factory=dict)
    measures_source: str = ""
    covered: dict[Key, float] = field(default_factory=dict)
    covered_source: str = ""
    surface: dict | None = None
    surface_source: str = ""
    far_places: list[list[float]] = field(default_factory=list)
    gaps: dict | None = None
    gaps_folder: str | None = None
    depth_m: float | None = None
    cost: dict | None = None
    meshes: list = field(default_factory=list)
    lens: dict[Key, dict] = field(default_factory=dict)
    # Views per surface point: the ruler's figure, the places seen by too few, and where from.
    views: dict | None = None
    views_source: str = ""
    thin_places: list[list[float]] = field(default_factory=list)
    # Gap id -> whether the finished mesh has surface there, for those that could be checked.
    filled: dict[str, bool] = field(default_factory=dict)
    inputs: dict = field(default_factory=dict)
    not_assessed: list[dict] = field(default_factory=list)

    def cannot(self, what: str, why: str) -> None:
        self.not_assessed.append({"what": what, "why": why})


def block(sheet: dict, name: str) -> dict:
    value = sheet.get(name)
    return value if isinstance(value, dict) else {}


def evenly(items: list, most: int) -> list:
    if len(items) <= most:
        return items
    return [items[i] for i in np.linspace(0, len(items) - 1, most).round().astype(int)]


def _key(said: object) -> Key | None:
    if not isinstance(said, str):
        return None
    run, _, photo_id = said.partition("/")
    return (run, photo_id) if run and photo_id else None


def _given(sheet: dict, runs: Runs | None, cameras: list[Camera]) -> list[Key]:
    said = block(sheet, "inputs").get("photos")
    if said:
        keys = [(p["run_id"], p["photo_id"]) for p in said]
    elif runs and runs._records:
        keys = list(runs._records)
    else:
        keys = [c.key for c in cameras]

    def order(key: Key) -> tuple:
        record = (runs.record(key) if runs else None) or {}
        return (key[0], record.get("timestamp_ns") or 0, record.get("index") or 0, key[1])

    return sorted(set(keys), key=order)


def _preview(rec: Reconstruction, given: list[Key]) -> tuple[Path, dict] | None:
    """The live preview's folder beside this pass, the newest that saw these photographs: the gap
    list and the confirmation of a phone's poses are its, not the full pass's."""
    wanted = {run for run, _ in given}
    found = []
    for folder in [rec.folder, *sorted(rec.folder.resolve().parent.iterdir())]:
        if not (folder / "gaps.json").is_file():
            continue
        gaps = read_json(folder / "gaps.json")
        if not isinstance(gaps, dict) or (wanted and not wanted & set(gaps.get("runs") or [])):
            continue
        found.append((str(gaps.get("computed_at") or ""), folder.name, folder, gaps))
    if not found:
        return None
    *_, folder, gaps = max(found, key=lambda f: f[:2])
    return folder, gaps


def _read_preview(facts: Facts, rec: Reconstruction) -> None:
    found = _preview(rec, facts.given)
    if not found:
        facts.cannot(
            "the gap list",
            "no gaps.json beside the reconstruction: the product computes it only for a live"
            " preview, not for a full pass",
        )
        return
    folder, facts.gaps = found
    facts.gaps_folder = folder.name
    facts.inputs["gap_list"] = {
        "from": folder.name,
        "computed_at": facts.gaps.get("computed_at"),
        "of": "the live preview's surface, not this pass's mesh",
    }
    if not (folder / "preview.json").is_file():
        return
    snapshot = read_json(folder / "preview.json")
    depths = [c["depth_m"] for c in snapshot.get("cameras") or [] if c.get("depth_m")]
    facts.depth_m = float(np.median(depths)) if depths else None
    if facts.phone:
        for held in snapshot.get("held") or []:
            facts.missing[held.get("run_id"), held["photo_id"]] = held.get("reason")


def _placement(facts: Facts, rec: Reconstruction) -> None:
    registration, sfm = block(facts.sheet, "registration"), block(facts.sheet, "sfm")
    photos, placed = registration.get("photos"), registration.get("registered")
    stated = photos - placed if type(photos) is int and type(placed) is int else None
    if facts.phone:
        facts.missing_count = stated if stated is not None else len(facts.missing)
        if facts.missing_count != len(facts.missing):
            facts.cannot(
                "which photographs the pictures did not confirm",
                f"the datasheet counts {facts.missing_count}, the live preview names"
                f" {len(facts.missing)}",
            )
            if not facts.missing_count:
                facts.missing = {}
        return
    if not rec.cameras:
        facts.missing_count = stated or 0
        facts.cannot(
            "which photographs were not placed",
            "the reconstruction keeps no cameras.json: an older pass",
        )
        return
    placed_keys = {c.key for c in rec.cameras}
    unplaced = [k for k in facts.given if k not in placed_keys]
    measured = sfm.get("measures") if isinstance(sfm.get("measures"), dict) else {}
    median = photo_reason.medians(measured.values())
    said = {_key(u.get("photo")): u for u in sfm.get("unplaced") or [] if isinstance(u, dict)}
    for run, photo_id in unplaced:
        entry = said.get((run, photo_id), {})
        told = photo_reason.reason(
            measured.get(f"{run}/{photo_id}"),
            median,
            entry.get("why"),
            entry.get("best_inliers"),
        )
        facts.missing[run, photo_id] = told[1] if told else None
    facts.missing_count = len(facts.missing)


def _measure_file(path: Path) -> dict:
    if develop.is_raw(path):
        raise photo.PhotoError("a RAW photograph")
    if not limits.is_heif(path):
        return photo_reason.measure(path)
    import cv2

    return photo_reason.measure_grey(cv2.cvtColor(photo.read(path, False), cv2.COLOR_RGB2GRAY))


def _measures(facts: Facts, runs: Runs | None) -> None:
    said = block(facts.sheet, "sfm").get("measures")
    if isinstance(said, dict) and said:
        facts.measures = {k: v for name, v in said.items() if (k := _key(name))}
        facts.measures_source = "datasheet.sfm.measures"
    elif runs is None:
        facts.cannot("blur and exposure", "the datasheet states no measures and no --runs-dir")
        return
    else:
        unread = 0
        for key in evenly(facts.given, MAX_MEASURED):
            try:
                facts.measures[key] = _measure_file(photo.source_file(runs, facts.sheet, key))
            except (OSError, ValueError):
                unread += 1
        facts.measures_source = "the photographs, measured as recon.photo_reason does"
        if unread:
            facts.cannot("blur and exposure of some photographs", f"{unread} could not be read")
    facts.inputs["photograph_measures"] = {
        "from": facts.measures_source,
        "measured": len(facts.measures),
        "of": len(facts.given),
    }


def _windows(keys: list, most: int, length: int = 10) -> list:
    """All of them, or stretches of consecutive ones evenly through a set too large to read."""
    if len(keys) <= most:
        return keys
    starts = np.linspace(0, len(keys) - length, most // length).round().astype(int)
    return [keys[i] for i in sorted({int(s) + j for s in starts for j in range(length)})]


def _lens(facts: Facts, runs: Runs | None) -> None:
    what = "a covered or veiled lens, and movement blur"
    if runs is None:
        facts.cannot(what, "no --runs-dir: the photographs are needed")
        return
    unread = 0
    chosen = _windows(facts.given, MAX_MEASURED)
    for key in chosen:
        try:
            path = photo.source_file(runs, facts.sheet, key)
            if develop.is_raw(path):
                raise photo.PhotoError("a RAW photograph")
            facts.lens[key] = lens.measure(path)
        except (OSError, ValueError):
            unread += 1
    facts.inputs["lens_measures"] = {"measured": len(facts.lens), "of": len(facts.given)}
    if unread:
        facts.cannot(what, f"{unread} photographs could not be read")


def _views(facts: Facts, scene: Scene | None, card: dict | None, mesh: str) -> None:
    said = ((card or {}).get("views_per_surface") or {}).get((card or {}).get("main_mesh"))
    size = facts.gauges.get("scene_size")
    if scene and isinstance(size, float) and size > 0:
        found = surface_views.measure_points(scene, facts.cameras, size)
        facts.views = surface_views.described(found)
        facts.views_source = f"ruler.surface_views on {mesh}"
        few = found["points"][found["views"] < limit.FEW_VIEWS]
        facts.thin_places = _places(few, size / 10)
    if said and "not_measured" not in said:
        facts.views, facts.views_source = said, "scorecard.views_per_surface"
    if facts.views is None:
        facts.cannot("how many photographs see each part", "no mesh, or no cameras with a spread")


def _filled(facts: Facts, scene: Scene) -> None:
    """For each gap of the preview that has a place and names a photograph: does the finished mesh
    have surface over that place, seen from that photograph's camera?"""
    gaps = facts.gaps or {}
    if block(gaps, "frame").get("name") != block(facts.sheet, "frame").get("name"):
        return
    cameras = {c.key: c for c in facts.cameras}
    for gap in gaps.get("gaps") or []:
        region = gap.get("region") or {}
        said = re.search(r"from where (\S+) was taken", (gap.get("text") or {}).get("where") or "")
        found = [
            cameras[run, said[1]]
            for run in (gap.get("evidence") or {}).get("runs") or []
            if said and (run, said[1]) in cameras
        ]
        if not found or not region.get("centre") or not region.get("radius"):
            continue
        centre, radius = np.array(region["centre"], float), float(region["radius"])
        ahead = centre - found[0].position
        distance = float(np.linalg.norm(ahead))
        if distance <= radius:
            continue
        ahead /= distance
        side = np.cross(ahead, [0.0, 0.0, 1.0] if abs(ahead[2]) < 0.9 else [1.0, 0.0, 0.0])
        side /= np.linalg.norm(side)
        up = np.cross(side, ahead)
        steps = np.linspace(-radius, radius, 7)
        at = np.array(
            [centre + x * side + y * up for x in steps for y in steps if x**2 + y**2 <= radius**2]
        )
        towards = at - found[0].position
        length = np.linalg.norm(towards, axis=1)
        rays = np.concatenate(
            [np.broadcast_to(found[0].position, at.shape), towards / length[:, None]], axis=1
        ).astype(np.float32)
        met = scene.scene.cast_rays(o3d.core.Tensor(rays))["t_hit"].numpy()
        facts.filled[gap["id"]] = bool((np.abs(met - length) <= radius).mean() >= limit.GAP_FILLED)


def _scorecard(facts: Facts, path: Path, rec: Reconstruction) -> dict | None:
    card = read_json(path)
    of = card.get("measured") or {} if isinstance(card, dict) else {}
    if of.get("reconstruction") != rec.sheet.get("reconstruction") or (
        card.get("ruler_version") != RULER_VERSION
    ):
        facts.cannot(
            "the scorecard's figures",
            f"it is of another reconstruction or of a ruler other than {RULER_VERSION}",
        )
        return None
    facts.inputs["scorecard"] = {"ruler_version": card["ruler_version"]}
    return card


def _cover(facts: Facts, scene: Scene, mesh: str) -> list[dict]:
    chosen = evenly(facts.cameras, MAX_RENDERED)
    facts.covered_source = f"ruler.complete.covered on {mesh}"
    facts.inputs["coverage"] = {"mesh": mesh, "cameras": len(chosen), "of": len(facts.cameras)}
    return complete.covered(scene, chosen)["per_camera"]


def _agree(facts: Facts, scene: Scene, mesh: str) -> None:
    chosen = evenly(facts.cameras, MAX_RENDERED)
    found = agreement.surface_agreement(scene, chosen, facts.points, facts.gauges)
    if "not_measured" in found:
        facts.cannot("surface agreement", found["not_measured"])
    else:
        facts.surface = found
        facts.surface_source = f"ruler.agreement.surface_agreement on {mesh}"


def _far(facts: Facts, scene: Scene) -> None:
    size = facts.gauges.get("scene_size")
    if isinstance(size, float) and size > 0:
        away = agreement.distances(scene, facts.points)
        facts.far_places = _places(facts.points[away > agreement.LEVELS[-1] * size], size / 10)


def _shape(facts: Facts, rec: Reconstruction, card: dict | None) -> None:
    """Completeness and surface agreement: the scorecard's, else the ruler's own functions on the
    ruler's main mesh."""
    mesh = (card or {}).get("main_mesh")
    covered = ((card or {}).get("completeness") or {}).get(mesh, {}).get("covered") or {}
    surface = ((card or {}).get("surface_agreement") or {}).get(mesh)
    per = covered.get("per_camera") or []
    if per:
        facts.covered_source = f"scorecard.completeness.{mesh}.covered"
    if surface and "not_measured" not in surface:
        facts.surface, facts.surface_source = surface, f"scorecard.surface_agreement.{mesh}"
    meshes = facts.meshes = rec.meshes
    scene = None
    if meshes and facts.cameras:
        scene = Scene(load_mesh(meshes[0].path))
        per = per or _cover(facts, scene, meshes[0].name)
        if facts.points is not None:
            if facts.surface is None:
                _agree(facts, scene, meshes[0].name)
            _far(facts, scene)
        _filled(facts, scene)
    _views(facts, scene, card, meshes[0].name if meshes else "")
    facts.covered = {(s["run_id"], s["photo_id"]): s["covered_share"] for s in per}
    if not per:
        facts.cannot("coverage", "no cameras" if meshes else "no mesh in products")
    if facts.surface is None:
        why = (
            "the reconstruction keeps no sparse points (a phone-pose pass)"
            if facts.points is None
            else "no mesh or no cameras"
        )
        facts.cannot("surface agreement", why)


def _places(points: np.ndarray, cell: float, most: int = 5) -> list[list[float]]:
    """The centres of the cells that hold the most of these points."""
    if not len(points):
        return []
    _, inverse, counts = np.unique(
        np.floor(points / cell).astype(int), axis=0, return_inverse=True, return_counts=True
    )
    order = np.argsort(-counts, kind="stable")[:most]
    return [[round(float(v), 3) for v in points[inverse.ravel() == i].mean(axis=0)] for i in order]


def read(reconstruction: Path, runs_dir: Path | None, scorecard: Path | None) -> Facts:
    rec = Reconstruction(reconstruction)
    sheet = rec.sheet
    if runs_dir is not None and not runs_dir.is_dir():
        raise ValueError("--runs-dir is no folder")
    runs = Runs(runs_dir) if runs_dir else None
    mesh = block(sheet, "mesh")
    phone = mesh.get("poses") in ("prior", "preview") or bool(mesh.get("depth_maps"))
    cameras, source = cameras_of(rec, runs)
    cameras = cameras or []
    given = _given(sheet, runs, cameras)
    photos = block(sheet, "registration").get("photos")
    facts = Facts(
        rec.name, sheet, phone, given, photos if type(photos) is int else len(given), cameras
    )
    facts.points = rec.sparse_points
    facts.inputs = {
        "datasheet": "datasheet.json",
        "cameras": source,
        "runs": runs is not None,
        "sparse_points": 0 if facts.points is None else len(facts.points),
    }
    if not cameras:
        facts.cannot("where the cameras stood", source)
    facts.gauges = gauges(cameras or None, facts.points, source)
    order = {k: i for i, k in enumerate(given)}
    facts.cameras.sort(key=lambda c: order.get(c.key, len(order)))
    _read_preview(facts, rec)
    _placement(facts, rec)
    _measures(facts, runs)
    _lens(facts, runs)
    card = _scorecard(facts, scorecard, rec) if scorecard else None
    facts.cost = (card or {}).get("cost")
    if card and card.get("repeatability"):
        facts.inputs["repeatability"] = "in the scorecard; no finding reads it in this version"
    else:
        facts.cannot("repeatability", "needs other runs of the same photographs")
    _shape(facts, rec, card)
    omitted = block(sheet, "inputs").get("omitted") or []
    facts.inputs["omitted"] = sum(o.get("reason") != library.REJECTED_REASON for o in omitted)
    return facts
