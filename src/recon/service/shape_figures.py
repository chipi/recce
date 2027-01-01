"""What a stored shape gives now (ADR-0054): which mesh it is measured on, what is level, and its
figures at the size in force, with every limit said.

Nothing is stored here but through recon.service.shape_jobs.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from recon.project import Project, measure, shapes
from recon.project.scale import SHOWN_SIGMAS
from recon.service import check_points, shape_stored, shape_words
from recon.shapes import RefusedError
from recon.shapes.figure import Size, figure, spot_sigma
from recon.shapes.outline import outline_of
from recon.shapes.plane import fit_plane
from recon.shapes.runner import measure as computed
from recon.shapes.section import plane_through
from recon.stages.datasheet import UP_NOT_CHECKED

# Beyond this, in degrees of one standard deviation, nothing is taken as level.
MOST_TILT_DEG = 2.0
NO_FIGURE_SHARE = 0.2
PARTIAL_SHARE = 0.01
# One hole wider than this share of the outline's own width: what is in it cannot be guessed.
MOST_HOLE_WIDTH = 1 / 3
# Kept with a stored figure: another number works it out again.
_RULES = 2
_SURFACELESS = ("points", "splat")
_FUSED_ON = ("mesh", "mesh_textured")
# Refusals of the child that are the shape's and not the machine's.
_UNREADABLE = (KeyError, TypeError, ValueError, IndexError, AttributeError, ArithmeticError)
_OF_THE_SHAPE = ("no_surface", "too_thin", "empty_mesh", "bad_mesh", "outline_crosses", "in_a_line")


class NoFigureError(Exception):
    def __init__(self, code: str, status: int = 422) -> None:
        super().__init__(code)
        self.code, self.status = code, status


@dataclass(frozen=True)
class Source:
    path: Path
    folder: Path
    on: str
    kind: str  # the datasheet's
    group: str  # "dense" or "fused": which frame, in a pass with two
    apart: bool
    sheet: dict

    def identity(self) -> dict:
        return {
            "on": self.on,
            "file": self.path.name,
            "bytes": self.path.stat().st_size,
            "sha256": self.entry().get("sha256"),
        }

    def entry(self) -> dict:
        listed = self.sheet.get("products")
        for found in listed if isinstance(listed, list) else []:
            if isinstance(found, dict) and found.get("kind") == self.kind:
                return found
        return {}


def _dict(value: object) -> dict:
    return value if isinstance(value, dict) else {}


def _sheet(folder: Path) -> dict:
    try:
        return _dict(json.loads((folder / "datasheet.json").read_text()))
    except (OSError, ValueError):
        return {}


def source_of(project: Project, rec: str, on: str) -> Source:
    """The full mesh behind what the person sees: the dense one, else the fused one, of the frame
    the spots were clicked in."""
    if on in _SURFACELESS:
        raise NoFigureError("points_or_splat")
    folder = None if on == "rough" or rec == measure.PREVIEW else project.reconstruction(rec)
    sheet = {} if folder is None else _sheet(folder)
    if sheet.get("kind") != "full":
        raise NoFigureError("rough_preview")
    apart = check_points._apart(folder) is not None
    has_fused = any(_dict(p).get("kind") == "mesh" for p in sheet.get("products") or [])
    candidates = [("mesh_dense.glb", "mesh_dense", "dense"), ("mesh.ply", "mesh_ply", "fused")]
    if has_fused:  # without one, mesh.glb is a copy of the dense mesh
        candidates.append(("mesh.glb", "mesh", "fused"))
    found = [c for c in candidates if (folder / "products" / c[0]).is_file()]
    if not found:
        raise NoFigureError("no_mesh")
    if apart:
        group = "fused" if on in _FUSED_ON else "dense"
        found = [c for c in found if c[2] == group]
        if not found:
            raise NoFigureError("other_frame")
    name, kind, group = found[0]
    return Source(folder / "products" / name, folder, on, kind, group, apart, sheet)


@dataclass(frozen=True)
class Level:
    """`rough`: which side is up is known; `degrees`: how sure level is, None where nothing says."""

    up: tuple[float, float, float] = (0.0, 0.0, 1.0)
    rough: bool = True
    why: str | None = None
    degrees: float | None = None

    @property
    def precise(self) -> bool:
        return self.rough and self.degrees is not None and self.degrees <= MOST_TILT_DEG


def level_of(project: Project, source: Source) -> Level:
    """Up of the mesh and how sure. Only surveyed points that place the model and are checked say
    how sure; GPS, the way the camera was held, the path flown and the phone's record give an up
    with no figure of its own in the pass (ADR-0054)."""
    limits = source.sheet.get("limits")
    if source.group == "dense" and isinstance(limits, list) and UP_NOT_CHECKED in limits:
        return Level(rough=False, why="up_not_checked")
    if not (source.apart and source.group == "fused"):  # a fused surface apart is gravity's
        upright = _dict(_dict(source.sheet.get("sfm")).get("upright")).get("determined")
        frame = source.sheet.get("frame")
        if upright is False or (isinstance(frame, dict) and not frame.get("up") and not upright):
            return Level(rough=False, why="up_unknown")
    if not source.apart:
        found = check_points.level_up(project, source.folder)
        if found is not None:
            up = tuple(float(v) for v in found[0])
            return Level(up=up, degrees=found[1])
    return Level()


def _at(spots: list[dict]) -> list[list[float]]:
    return [s["at"] for s in spots]


def _every(shape: dict) -> list[dict]:
    return [s for value in shape.values() for s in (value if isinstance(value, list) else [value])]


def _extent(shape: dict) -> float:
    return float(np.linalg.norm(np.ptp(np.array(_at(_every(shape))), axis=0)))


def _sigmas(spots: list[dict], extent: float) -> list[float] | None:
    if all(s.get("pixel") is None and s.get("detail") is None for s in spots):
        return None
    return [spot_sigma(extent, s.get("pixel"), s.get("detail")) for s in spots]


def _one_sigma(spots: list[dict], extent: float) -> float | None:
    found = _sigmas(spots, extent)
    return None if found is None else float(np.median(found))


def _floor(shape: dict, level: Level) -> tuple[list[float], float]:
    """Up and its degrees from three or more spots of floor."""
    spots = shape["floor"]
    plane = fit_plane(_at(spots), _sigmas(spots, _extent({"floor": spots})))
    if level.rough:
        plane = plane.upward(np.array(level.up))
    degrees = math.degrees(math.sqrt(plane.tilt_variance(np.zeros(3))))
    if degrees > MOST_TILT_DEG:
        raise NoFigureError("level_unknown")
    return plane.normal.tolist(), degrees


def _leveled(shape: dict, level: Level) -> tuple[list[float], float]:
    """Level, from the floor clicked or from the pass; refused where neither says how sure. Three
    spots of floor give it on any mesh: only which side of it is up may then be unknown."""
    if "floor" in shape:
        return _floor(shape, level)
    if level.why == "up_not_checked":
        raise NoFigureError("floor_needed")
    if not level.rough:
        raise NoFigureError(level.why)
    if not level.precise:
        raise NoFigureError("level_unknown")
    return list(level.up), level.degrees


@dataclass
class Plan:
    runner: dict
    notes: list[str] = field(default_factory=list)
    seen: bool = False  # an area seen from above is given
    absolute: bool = False  # which side is up is not known
    up: list[float] | None = None  # what a figure from the mesh was made with
    from_pass: bool = False  # its plus-or-minus rests on how sure the pass says level is


def _side(level: Level) -> list[str]:
    return [] if level.rough else ["side_unknown"]


def _path(shape: dict, level: Level, extent: float) -> Plan:
    spots = shape["spots"]
    return Plan({"kind": "path", "points": _at(spots), "sigma": _sigmas(spots, extent)})


def _height(shape: dict, level: Level, extent: float) -> Plan:
    if "plane" in shape:
        spots = [*shape["plane"], shape["point"]]
        runner = {"kind": "height", "point": shape["point"]["at"], "plane": _at(shape["plane"])}
        runner |= {"up": _rough_up(level), "sigma": _one_sigma(spots, extent)}
    else:
        up, degrees = _leveled(shape, level)
        spots = [shape["point"], shape["below"]]
        runner = {"kind": "height_above_spot", "point": spots[0]["at"], "below": spots[1]["at"]}
        runner |= {"up": up, "up_degrees": degrees, "sigma": _sigmas(spots, extent)}
    from_pass = "up_degrees" in runner and "floor" not in shape
    return Plan(runner, _side(level), absolute=not level.rough, from_pass=from_pass)


def _angle(shape: dict, level: Level, extent: float) -> Plan:
    runner = {"kind": "angle", "plane": _at(shape["plane"])}
    if "other" in shape:
        runner["other"] = _at(shape["other"])
        runner["sigma"] = _one_sigma([*shape["plane"], *shape["other"]], extent)
    else:
        up, degrees = _leveled(shape, level)
        runner |= {"up": up, "up_degrees": degrees}
        runner["sigma"] = _one_sigma(shape["plane"], extent)
    return Plan(runner, from_pass="up_degrees" in runner and "floor" not in shape)


def _area(shape: dict, level: Level, extent: float) -> Plan:
    notes, seen, up = [], False, _rough_up(level)
    try:
        up, _ = _leveled(shape, level)
        seen = True
    except NoFigureError as exc:
        notes.append("up_not_checked" if exc.code == "floor_needed" else "level_unknown")
    spots = shape["corners"]
    runner = {"kind": "area", "corners": _at(spots), "up": up, "sigma": _sigmas(spots, extent)}
    return Plan(runner, notes, seen=seen, up=up)


def _volume(shape: dict, level: Level, extent: float) -> Plan:
    if not level.rough:  # above and below are level's
        raise NoFigureError(level.why)
    spots, up = shape["corners"], _rough_up(level)
    runner = {"kind": "volume", "corners": _at(spots), "up": up, "sigma": _sigmas(spots, extent)}
    return Plan(runner, up=up)


def _section(shape: dict, level: Level, extent: float) -> Plan:
    if not level.rough:  # its width and height are level's
        raise NoFigureError(level.why)
    up = _rough_up(level)
    runner = {"kind": "section", "ends": _at(shape["ends"]), "up": up}
    if "between" in shape:
        runner["between"] = _at(shape["between"])
        runner["sigma"] = _sigmas(shape["between"], extent)
    return Plan(runner, [] if level.precise else ["up_estimated"], up=up)


def _rough_up(level: Level) -> list[float]:
    return list(level.up) if level.rough else [0.0, 0.0, 1.0]


_PLANS = {
    "path": _path,
    "height": _height,
    "angle": _angle,
    "area": _area,
    "volume": _volume,
    "section": _section,
}


def plan(kind: str, shape: dict, level: Level) -> Plan:
    """What is to be computed; NoFigureError or RefusedError where it cannot be."""
    return _PLANS[kind](shape, level, _extent(shape))


def precheck(made: Plan) -> None:
    """What of a shape worked out from the mesh can be refused before the mesh is read."""
    runner = made.runner
    if runner["kind"] == "section":
        plane_through(*runner["ends"], up=runner["up"])
    elif runner["kind"] in ("area", "volume"):
        outline_of(runner["corners"], runner["sigma"], runner["up"])


def computed_now(source: Source, made: Plan) -> dict:
    """A path, a height or an angle: from the spots alone."""
    (found,) = computed(source.path, [made.runner], Size(None))
    if "refused" in found:
        raise NoFigureError(found["refused"])
    return found


def key_of(source: Source, made: Plan) -> dict:
    identity = source.identity()
    del identity["on"]
    return identity | {"up": [round(v, 6) for v in made.up], "rules": _RULES}


def frame_of(project: Project, rec: str, on: str) -> str | None:
    """Which of a pass's two frames a shape's spots are in; None where the pass has one."""
    folder = None if rec == measure.PREVIEW else project.reconstruction(rec)
    if folder is None or check_points._apart(folder) is None:
        return None
    return "fused" if on in _FUSED_ON else "dense"


def size_of(found: dict, source: Source) -> tuple[Size, str, list[str]]:
    """(the size for this mesh, what it rests on, notes) from the size in force."""
    factor, relative = found["factor"], found["uncertainty"]
    mesh = _dict(source.sheet.get("mesh"))
    if (
        factor is not None
        and mesh.get("unit") == "m"
        and source.entry().get("unit") == "model units"
    ):
        return Size(None), shape_words.NO_SIZE, ["size_other_frame"]
    if factor is None:
        return Size(None), shape_words.NO_SIZE, ["no_size"]
    if found["gps"] and found["state"] == "metric-from-priors":
        return Size(factor, None), found["statement"], ["size_gps"]
    notes = ["size_not_checked"] if relative is None else []
    return Size(factor, relative), found["statement"], notes


def _figure(name: str, value, unit: str, plus=None, between=None, title: str | None = None) -> dict:
    return {
        "figure": name,
        "title": shape_words.TITLES[title or name],
        "value": value,
        "unit": unit,
        "plus_minus": plus or None,
        "range": between,
    }


def _sized(
    name: str, raw: dict, size: Size, dimension: int, *, partial=False, absolute=False, title=None
) -> dict:
    value = abs(raw["raw"]) if absolute else raw["raw"]
    found = figure(value, raw["raw_sigma"], size, dimension)
    plus = None if partial else found.uncertainty
    return _figure(name, found.value, found.unit, plus, title=title)


def _outward(value: float, up: bool) -> float:
    """Two figures, rounded away from the middle of a range."""
    if not value:
        return 0.0
    place = math.floor(math.log10(abs(value))) - 1
    step = 10.0**place
    whole = math.ceil(value / step - 1e-9) if up else math.floor(value / step + 1e-9)
    return round(whole * step, -place)


def _of_notes(of) -> list[str]:
    """The figures' own reasons that are said; holes and the size are said apart."""
    return [c for c in of if c in shape_words.NOTES and c not in ("holes", "no_size")]


@dataclass
class _Made:
    figures: list[dict]
    codes: list[str]
    notes: list[dict] = field(default_factory=list)
    share: float | None = None


def _path_figures(made: Plan, found: dict, size: Size) -> _Made:
    raw = found["figure"]
    name = "length" if found["kind"] == "path" else "height"
    return _Made([_sized(name, raw, size, 1, absolute=made.absolute)], _of_notes(raw["reasons"]))


def _angle_figures(made: Plan, found: dict, size: Size) -> _Made:
    raw = found["figure"]
    title = "angle_planes" if "other" in made.runner else "angle_level"
    figure_ = _figure("angle", raw["value"], "deg", raw["uncertainty"], title=title)
    return _Made([figure_], _of_notes(raw["reasons"]))


_SHARE_OF_REASON = {"not_joined": "unjoined_share", "lies_twice": "twice_share"}


def _empty_key(found: dict) -> str:
    return "no_surface_share" if "no_surface_share" in found else "empty_share"


def _share_of(found: dict) -> float:
    """The share of the outline with nothing counted; NoFigureError where too much of it is."""
    share = found[_empty_key(found)]
    if share > NO_FIGURE_SHARE:
        unjoined = found["unjoined_share"] > share / 2
        raise NoFigureError("not_joined" if unjoined else "mostly_holes")
    if found["twice_share"] > NO_FIGURE_SHARE:
        raise NoFigureError("lies_twice")
    return share


def _unsure(found: dict) -> bool:
    """The surface counted may not be the one meant."""
    return found["twice_share"] > PARTIAL_SHARE or not found["told"]


def _hole_codes(found: dict, share: float) -> list[str]:
    """`holes` where something is missing that `not_joined` does not already say."""
    return ["holes"] if share - found["unjoined_share"] > PARTIAL_SHARE else []


def _said_of(f: dict) -> str:
    units = {"m2": "m\u00b2", "u2": "square units"}
    return f"{f['value']:.10g} {units[f['unit']]}"


def _area_figures(made: Plan, found: dict, size: Size) -> _Made:
    share = _share_of(found)
    partial = share > PARTIAL_SHARE or found["unjoined_share"] > PARTIAL_SHARE or _unsure(found)
    codes = [c for c in _of_notes(found["reasons"]) if c != "rough_surface"]
    rough = "rough_surface" in found["reasons"] and found["coarse"]["raw"] > 0
    base = found["coarse" if rough else "surface"]
    out = [_sized("surface", base, size, 2, partial=partial)]
    notes = []
    if rough:
        own = _sized("surface", found["surface"], size, 2, partial=partial)
        said = {"own": _said_of(own), "smooth": _said_of(out[0])}
        notes.append(shape_words.note("rough_surface", **said))
    if made.seen and found["seen"]["raw"] > 0:
        out.append(_sized("seen_from_above", found["seen"], size, 2, partial=partial))
    elif made.seen:
        codes += _of_notes(found["seen"]["reasons"])
    return _Made(out, codes + _hole_codes(found, share), notes, share=share)


def _volume_figures(made: Plan, found: dict, size: Size) -> _Made:
    share = _share_of(found)
    codes = _of_notes(found["reasons"])
    if _unsure(found):
        out = [_sized(name, found[name], size, 3, partial=True) for name in ("above", "below")]
        return _Made(out, codes + _hole_codes(found, share), share=share)
    if share <= PARTIAL_SHARE:
        out = [_sized(name, found[name], size, 3) for name in ("above", "below")]
        return _Made(out, codes + (["holes"] if "holes" in found["reasons"] else []), share=share)
    if found["widest_hole"] > MOST_HOLE_WIDTH:
        raise NoFigureError("big_hole")
    factor = (size.metres_per_unit or 1.0) ** 3
    unit = "m3" if size.metres_per_unit else "u3"
    out = []
    for name in ("above", "below"):
        # The holes alone would claim more than is known: each end goes further out by how sure the
        # size and the clicks are.
        clicks = found[name]["raw_sigma"] or 0.0
        low, high = (
            factor
            * (end + way * SHOWN_SIGMAS * math.hypot(3 * (size.relative or 0.0) * end, clicks))
            for end, way in zip(found[f"{name}_range"], (-1, 1), strict=True)
        )
        between = [_outward(max(0.0, low), False), _outward(high, True)]
        out.append(_figure(name, None, unit, between=between))
    return _Made(out, [*codes, "holes_range"], share=share)


def _section_figures(made: Plan, found: dict, size: Size) -> _Made:
    codes = _of_notes(found["reasons"])
    out = [
        _sized("width", found["width"], size, 1),
        _sized("height", found["height"], size, 1, title="cut_height"),
    ]
    ends = found.get("along")
    if ends is None:
        return _Made(out, codes)
    if "refused" in ends:
        return _Made(out, codes, [shape_words.reason(ends["refused"])])
    if ends["along"]:
        out.append(_sized("along", ends["along"], size, 1))
    out.append(_sized("level", ends["level"], size, 1))
    return _Made(out, codes + _of_notes(ends["reasons"]))


_FIGURES = {
    "path": _path_figures,
    "height": _path_figures,
    "angle": _angle_figures,
    "area": _area_figures,
    "volume": _volume_figures,
    "section": _section_figures,
}


def figures_of(kind: str, made: Plan, found: dict, size: Size) -> tuple[list[dict], list[dict]]:
    """(figures, notes) of what was computed in model units; NoFigureError where too much is
    missing."""
    found = {"kind": kind} | found
    of = _FIGURES[kind](made, found, size)
    said = {} if of.share is None else {"share": shape_words.percent(of.share)}
    codes = dict.fromkeys([*made.notes, *of.codes])
    return of.figures, [*of.notes, *(shape_words.note(c, **said) for c in codes)]


def reason_of(code: str, found: dict | None = None) -> dict:
    if code != "mostly_holes" and code not in _SHARE_OF_REASON:
        return shape_words.reason(code)
    if found is None:
        return shape_words.reason("failed")
    share = found[_SHARE_OF_REASON.get(code) or _empty_key(found)]
    return shape_words.reason(code, share=shape_words.percent(share)) | {"share": share}


@dataclass
class Shown:
    state: str  # done, working, refused, failed
    reason: dict | None = None
    figures: list[dict] = field(default_factory=list)
    notes: list[dict] = field(default_factory=list)
    covers: str | None = None
    size_from: str = ""
    source: dict | None = None
    found: dict | None = None


def looked(project: Project, rec: str, on: str) -> tuple[Source, Level]:
    source = source_of(project, rec, on)
    return source, level_of(project, source)


def shown(
    project: Project,
    row: dict,
    scale,
    work,
    current: bool,
    start: bool,
    look=looked,
    answering: bool = True,
) -> Shown:
    """What the shape gives now. `start` lets a figure from the mesh be worked out where none is
    kept for this mesh and this up. `scale(serve)` is the size in force; it is asked with `serve`,
    and the surveyed points' errors are recorded as served, only when a figure that rests on them
    goes out, which `answering` says it does (ADR-0050)."""
    kind = row["kind"]
    found = None
    try:
        source, level = look(project, row["reconstruction"], str(row["source"].get("on")))
        made = plan(kind, row["shape"], level)
        identity = source.identity()
        if kind in shapes.HEAVY:
            key = key_of(source, made)
            state, code, found = _kept(project, row, key, source, made, work, current, start)
            if state != "done":
                said = None if code is None else reason_of(code)
                size_from = size_of(scale(False), source)[1]
                return Shown(state, said, size_from=size_from, source=identity)
        else:
            found = computed_now(source, made)
        force = scale(False)
        size, size_from, size_notes = size_of(force, source)
        try:
            figures, notes = figures_of(kind, made, found, size)
            uncertain = any(f["plus_minus"] or f["range"] for f in figures)
            if answering and uncertain:
                # What cannot be recorded is not served.
                if made.from_pass and not check_points.serve_errors(project, source.folder):
                    figures = [f | {"plus_minus": None} for f in figures]
                if (served := scale(True)) != force:
                    size, size_from, size_notes = size_of(served, source)
                    figures, notes = figures_of(kind, made, found, size)
        except _UNREADABLE:  # a kept result that came in broken: a retry works it out again
            return Shown("failed", reason_of("failed"), size_from=size_from, source=identity)
    except (NoFigureError, RefusedError) as exc:
        return Shown("refused", reason_of(exc.code, found), source=row["source"])
    codes = {n["code"] for n in notes}
    notes += [shape_words.note(c) for c in size_notes if c not in codes and kind != "angle"]
    covers = None
    if any(f["plus_minus"] for f in figures):
        sized = size.metres_per_unit is not None and size.relative is not None
        floor = "up_degrees" in made.runner
        covers = shape_words.covers(kind, sized, codes, floor)
    said = "" if kind == "angle" else size_from
    return Shown("done", None, figures, notes, covers, said, identity, found)


def _kept(project, row, key, source, made, work, current, start):
    """(state, code, found) of a figure from the mesh, starting it where it is due."""
    sid = row["id"]
    stored = row["result"]
    if not stored or stored.get("key") != key or stored.get("state") == "working":
        if work.working(project, sid):
            return "working", None, None
        # Read again: a job keeps its result before it is let go of.
        stored = (shapes.get(project, sid) or row)["result"]
    if stored and stored.get("key") == key:
        if stored.get("state") == "done":
            try:
                return "done", None, shape_stored.checked(row["kind"], stored.get("found"))
            except ValueError:
                return "failed", "failed", None
        if stored.get("state") == "working":
            return "failed", "interrupted", None
        code = str(stored.get("code"))
        return ("refused" if code in _OF_THE_SHAPE else "failed"), code, None
    if not current:
        return "refused", "earlier_pass", None
    if not start:
        return "failed", "not_worked_out", None
    work.start(project, sid, key, source.path, made.runner)
    return "working", None, None
