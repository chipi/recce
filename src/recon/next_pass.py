"""What to do before the next pass: the things to do, the most useful first, in the words the
phone and the Studio show, and what changed since the pass before (PRD-0002).

It says only what a pass and the live preview measured. It computes nothing on a render node; the
service (recon.service.next_pass) reads what is stored and hands it in as `Seen`."""

from __future__ import annotations

import math
import statistics
from collections.abc import Iterable
from dataclasses import dataclass, field

Key = tuple[str, str]

TOP = 3
# A run of at least this many photographs side by side is a place to go back to.
STRETCH = 3
# This share of a set not placed leaves a part of the subject out (recon.coach.thresholds).
NOT_PLACED_MUCH = 0.2
# The pass keeps at most this many places of a kind: with that many, another may be left unnamed.
PLACES_KEPT = 5
# New photographs that must look at a place before it is called fixed.
LOOKED_AGAIN = 3
# Two places of two passes are one within this share of the distance they were photographed from.
SAME_PLACE = 0.25
# A place is marked on a photograph only well inside it: a wide lens bends the edges.
MARGIN = 0.12
# A place this many times farther from the cameras than the subject is lies behind it.
BEHIND = 3.0
# The circle drawn for a place a pass names as a point, against the distance it is seen from.
RADIUS = 0.15
SEEN_BY = 6
# A step to either side of a photograph that already looks at a place, around the place.
STEP_DEG = 15.0
# What a phone reads over a weak connection.
MAP_POINTS = 3000

NOTHING = "Nothing more is needed for this result, as far as this pass can tell."
NO_SURFACE = "Nothing to shoot again was found. Make a full pass to look for holes."

NO_HOLES = "This pass made no surface, so it cannot show holes or thin parts."
NEVER_SEEN = "A pass cannot tell what you never photographed."

SAME_FRAME = {"scale": 1.0, "rotation": [[1, 0, 0], [0, 1, 0], [0, 0, 1]], "translation": [0, 0, 0]}


@dataclass
class Seen:
    """What one finished full pass, and the preview beside it, say."""

    name: str
    # The photographs the pass was given, in the order they were taken, that the project still uses.
    given: list[Key]
    placed: int | None = None
    photos: int | None = None
    # Photographs not placed, with the sentence the pass says of each (recon.photo_reason).
    missing: dict[Key, str | None] = field(default_factory=dict)
    # The pass's cameras as `recon.service.pass_cameras` keeps them.
    cameras: list[dict] = field(default_factory=list)
    # Those whose pictures are stored in the sensor's frame, to be turned when shown.
    sensor_frame: set[Key] = field(default_factory=set)
    up: bool = True
    # Places in the pass's frame: seen by too few photographs, and located but not on the mesh.
    thin: list[list[float]] = field(default_factory=list)
    off: list[list[float]] = field(default_factory=list)
    tilt: bool = False
    pieces: int = 1
    left_out: int = 0
    lenses: bool = False
    # Whether the pass has a surface in which thin parts and holes can be looked for.
    surface: bool = False
    size: str | None = None  # "unknown", "not checked", or None where the model has its size
    added: int = 0
    # The live preview's open gaps and its advice (recon.advice), beside the pass.
    gaps: list[dict] = field(default_factory=list)
    advice: list[dict] = field(default_factory=list)
    # The way from the preview's frame into the pass's (recon.service.pass_cameras.from_preview);
    # None where there is none, and no place of the preview is then given.
    preview_fit: dict | None = None
    # The pass's sparse points as [x, y, z, r, g, b].
    points: list[list[float]] = field(default_factory=list)


def _count(n: int, one: str, many: str | None = None) -> str:
    return f"{n} {one if n == 1 else many or one + 's'}"


def _photographs(n: int) -> str:
    return _count(n, "photograph")


# What the pass says of a photograph -> (what they are, what to do differently).
_CAUSES = {
    "Looks blurred": ("they look blurred", "Hold still for each."),
    "Too dark": ("they are too dark", "Add light."),
    "Blown out": ("they are blown out", "Keep lamps and the sun out of the frame."),
    "Looks plain: little texture to match on": (
        "they show little detail",
        "Keep an edge or an object in every frame.",
    ),
}
_OTHER_CAUSE = ("they did not fit with the others", "Take each one small step from the last.")


def _cause(said: Iterable[str | None]) -> tuple[str, str]:
    known = [_CAUSES[s] for s in said if s in _CAUSES]
    return max(known, key=known.count) if known else _OTHER_CAUSE


def _project(camera: dict, point: list[float]) -> tuple[float, float, float] | None:
    """(x, y, distance) of a point on a camera's picture, each of x and y from 0 to 1."""
    away = [point[i] - camera["position"][i] for i in range(3)]
    turn = camera["rotation"]
    x, y, z = (sum(turn[row][col] * away[row] for row in range(3)) for col in range(3))
    if z <= 0:
        return None
    u = (camera["fx"] * x / z + camera["cx"]) / camera["width"]
    v = (camera["fy"] * y / z + camera["cy"]) / camera["height"]
    if not (MARGIN <= u <= 1 - MARGIN and MARGIN <= v <= 1 - MARGIN):
        return None
    return u, v, math.dist(camera["position"], point)


def _looking(seen: Seen, point: list[float]) -> list[tuple[dict, tuple[float, float, float]]]:
    return [(c, at) for c in seen.cameras if (at := _project(c, point))]


def _turn(seen: Seen, camera: dict) -> int:
    """Degrees clockwise that stand a sensor's picture upright; 0 where up is not known."""
    if (camera["run_id"], camera["photo_id"]) not in seen.sensor_frame or not seen.up:
        return 0
    right, down = camera["rotation"][2][0], camera["rotation"][2][1]
    if abs(down) >= abs(right):
        return 0 if down <= 0 else 180
    return 90 if right < 0 else 270


def _turned(x: float, y: float, turn: int) -> tuple[float, float]:
    return {90: (1 - y, x), 180: (1 - x, 1 - y), 270: (y, 1 - x)}.get(turn, (x, y))


def _picture(seen: Seen, key: Key, at: tuple[float, float] | None = None) -> dict:
    camera = next((c for c in seen.cameras if (c["run_id"], c["photo_id"]) == key), None)
    turn = _turn(seen, camera) if camera else 0
    mark = None
    if at:
        x, y = _turned(*at, turn)
        mark = {"x": round(x, 3), "y": round(y, 3)}
    return {"run_id": key[0], "photo_id": key[1], "turn": turn, "mark": mark}


def _thing(
    key: str, do: str, why: str, where: str = "", picture: dict | None = None, **more
) -> dict:
    """`why` is what was measured, `do` what is suggested for it."""
    return {
        "id": key,
        "number": 0,
        "state": "new",
        "source": "pass",
        "do": do,
        "why": why,
        "where": where,
        "picture": picture,
        "place": None,
        "seen_by": [],
        "stand": [],
        "gap_id": None,
    } | more


def _named(camera: dict) -> dict:
    return {"run_id": camera["run_id"], "photo_id": camera["photo_id"]}


def _rounded(point: Iterable[float]) -> list[float]:
    return [round(float(v), 3) for v in point]


def _subject_distance(seen: Seen) -> float | None:
    """How far the cameras typically stand from what they photographed: the median over the
    sparse points of the nearest camera."""
    if not seen.points or not seen.cameras:
        return None
    step = max(1, len(seen.points) // 500)
    return statistics.median(
        min(math.dist(c["position"], p[:3]) for c in seen.cameras) for p in seen.points[::step]
    )


def _behind(seen: Seen, point: list[float], typical: float | None) -> bool:
    if typical is None:
        return False
    return min(math.dist(c["position"], point) for c in seen.cameras) > BEHIND * typical


def _stand(seen: Seen, camera: dict, point: list[float]) -> list[dict]:
    """A step to either side of `camera`, at its distance from the place; only where up is known."""
    if not seen.up:
        return []
    x, y = (camera["position"][i] - point[i] for i in (0, 1))
    out = []
    for turn in (-math.radians(STEP_DEG), math.radians(STEP_DEG)):
        at = (
            point[0] + x * math.cos(turn) - y * math.sin(turn),
            point[1] + x * math.sin(turn) + y * math.cos(turn),
            camera["position"][2],
        )
        out.append({"position": _rounded(at), "toward": _rounded(point), "suggested": True})
    return out


def _place(seen: Seen, kind: str, point: list[float], do: str, why: str) -> dict:
    """A thing to do at a place, shown on the nearest photograph that looks at it. It is named by
    the first photograph that looks at it, which later passes keep."""
    looking = sorted(_looking(seen, point), key=lambda found: found[1][2])
    if not looking:
        return _thing(
            f"{kind}:{'/'.join(map(str, _rounded(point)))}",
            do.replace("the circled part", "the part that is thin"),
            why,
            "The place cannot be shown.",
        )
    camera, (u, v, away) = looking[0]
    order = {key: index for index, key in enumerate(seen.given)}
    first = min(
        (c for c, _ in looking), key=lambda c: order.get((c["run_id"], c["photo_id"]), len(order))
    )
    return _thing(
        f"{kind}:{first['run_id']}/{first['photo_id']}",
        do,
        why,
        "The circle marks the part.",
        _picture(seen, (camera["run_id"], camera["photo_id"]), (u, v)),
        place={"centre": _rounded(point), "radius": round(RADIUS * away, 3)},
        seen_by=[_named(c) for c, _ in looking[:SEEN_BY]],
        stand=_stand(seen, camera, point),
    )


def _stretches(seen: Seen) -> tuple[list[list[Key]], list[Key]]:
    """Runs of photographs side by side that were not placed, the longest first; and the rest."""
    runs: list[list[Key]] = []
    last = None
    for index, key in enumerate(seen.given):
        if key not in seen.missing:
            continue
        if last == index - 1 and runs and runs[-1][-1][0] == key[0]:
            runs[-1].append(key)
        else:
            runs.append([key])
        last = index
    long = sorted((r for r in runs if len(r) >= STRETCH), key=len, reverse=True)
    return long, [key for r in runs if len(r) < STRETCH for key in r]


def _stretch(seen: Seen, keys: list[Key]) -> dict:
    said, how = _cause(seen.missing[k] for k in keys)
    start, end = seen.given.index(keys[0]), seen.given.index(keys[-1])
    near, where = keys[0], "The picture is one of them."
    for index, line in ((start - 1, "before"), (end + 1, "after")):
        if 0 <= index < len(seen.given) and seen.given[index] not in seen.missing:
            if seen.given[index][0] == keys[0][0]:
                near, where = seen.given[index], f"The picture was taken just {line} them."
                break
    many = "8 to 10" if len(keys) <= 8 else f"about {len(keys) + 2}"
    return _thing(
        f"missed:{keys[0][0]}/{keys[0][1]}",
        f"Shoot here again in small steps, {many} photographs. {how}",
        f"{_photographs(len(keys))} here were not placed: {said}.",
        where,
        _picture(seen, near),
        seen_by=[{"run_id": near[0], "photo_id": near[1]}],
        keys=keys,
    )


def _preview(seen: Seen, typical: float | None) -> list[dict]:
    out = []
    where = "From the live preview, not the full pass."
    fit = seen.preview_fit
    for gap in sorted(seen.gaps, key=lambda g: -float(g.get("score") or 0)):
        text = gap.get("text") or {}
        if (gap.get("status") or {}).get("state") == "closed" or not text.get("title"):
            continue
        region = gap.get("region") or {}
        place, stand = None, []
        if fit and region.get("centre") and region.get("radius"):
            centre = _moved(region["centre"], fit)
            if seen.cameras and _behind(seen, centre, typical):
                continue
            radius = round(fit["scale"] * region["radius"], 3)
            place = {"centre": _rounded(centre), "radius": radius}
            stand = [
                {
                    "position": _rounded(_moved(v["position"], fit)),
                    "toward": place["centre"],
                    "suggested": True,
                }
                for v in gap.get("viewpoints") or []
                if v.get("position")
            ]
        near = (gap.get("place") or {}).get("from") or {}
        picture, seen_by = None, []
        if near.get("run_id") and near.get("photo_id"):
            picture = _picture(seen, (near["run_id"], near["photo_id"]))
            seen_by = [_named(near)]
        do = " ".join(filter(None, (f"{text['title']}.", text.get("instruction"))))
        out.append(
            _thing(f"preview:{gap['id']}", do, text.get("why") or "", where, picture,
                   source="preview", gap_id=gap["id"], place=place, seen_by=seen_by, stand=stand)
        )  # fmt: skip
    # What the pass already says, and what the gaps say one by one.
    said = {"tilt", "unmatched"} | ({"edges", "far", "few"} if out else set())
    out += [
        _thing(f"preview:{item['id']}", item["do"], item["why"], where, source="preview")
        for item in seen.advice
        if item["id"] not in said
    ]
    return out


def things(seen: Seen) -> list[dict]:
    """Every thing to do, the most useful first."""
    out: list[dict] = []
    if seen.pieces > 1:
        out.append(
            _thing(
                "pieces",
                "Join the parts: walk from one to the other, a photograph at every step.",
                f"The photographs fell into {seen.pieces} parts that do not connect.",
                "Which parts are apart is not known.",
            )
        )
    if seen.tilt:
        out.append(
            _thing(
                "tilt",
                "Go round once more with the camera tilted 20 to 30 degrees.",
                "Shot straight on only, heights and depths can come out badly wrong.",
                "This is about the whole set.",
            )
        )
    long, scattered = _stretches(seen)
    lost = [_stretch(seen, keys) for keys in long]
    much = len(seen.missing) >= NOT_PLACED_MUCH * max(len(seen.given), 1)
    out += lost if much else []
    typical = _subject_distance(seen)
    named: dict[str, int] = {}
    for kind, points, do, why in (
        (
            "thin",
            seen.thin,
            "Take 6 to 8 photographs of the circled part, from two heights.",
            "Too few photographs see it.",
        ),
        (
            "off",
            seen.off,
            "Take 4 to 6 photographs of the circled part, close up.",
            "It shows in the photographs and may be a hole in the model.",
        ),
    ):
        for point in points:
            if seen.cameras and _behind(seen, point, typical):
                continue
            thing = _place(seen, kind, point, do, why)
            named[thing["id"]] = again = named.get(thing["id"], 0) + 1
            if again > 1:
                thing["id"] = f"{thing['id']}:{again}"
            out.append(thing)
    out += [] if much else lost
    if scattered:
        said, how = _cause(seen.missing[k] for k in scattered)
        out.append(
            _thing(
                "scattered",
                f"Shoot again what did not fit. {how}",
                f"{_photographs(len(scattered))} did not fit: {said}.",
                "The picture is one of them.",
                _picture(seen, scattered[0]),
                keys=scattered,
            )
        )
    if seen.left_out:
        out.append(
            _thing(
                "left-out",
                f"Take {_photographs(seen.left_out)} again.",
                "The pass could not read them.",
            )
        )
    if seen.lenses:
        out.append(
            _thing(
                "lenses",
                "Use one lens and one zoom setting for every photograph.",
                "The set has several lenses.",
                "This is about the whole set.",
            )
        )
    return out + _preview(seen, typical)


def _moved(point: list[float], fit: dict) -> list[float]:
    turn, shift, scale = fit["rotation"], fit["translation"], fit["scale"]
    return [scale * sum(turn[r][c] * point[c] for c in range(3)) + shift[r] for r in range(3)]


def _near(seen: Seen, point: list[float]) -> float:
    looking = [at[2] for _, at in _looking(seen, point)]
    looking = looking or [math.dist(c["position"], point) for c in seen.cameras]
    return SAME_PLACE * statistics.median(looking) if looking else 0.0


def _placed_line(seen: Seen, before: Seen) -> str | None:
    if seen.placed is None or before.placed is None:
        return None
    more = seen.placed - before.placed
    if more > 0:
        return f"+{more} placed"
    return f"{-more} fewer placed" if more else "as many placed as before"


def _carry(thing: dict, old: dict) -> None:
    """A thing of this pass that was already to do: the same name and number."""
    thing["state"], thing["id"], thing["number"] = "open", old["id"], old["number"]


def _stretch_after(old: dict, now: list[dict], seen: Seen) -> bool | None:
    """Whether photographs that were not placed now are; None where some were taken out."""
    keys = old["keys"]
    if not set(keys) <= set(seen.given):
        return None
    left = {k for k in keys if k in seen.missing}
    for thing in now:
        if left & set(thing.get("keys") or ()):
            _carry(thing, old)
    return not left


def _place_after(
    old: dict, now: list[dict], seen: Seen, before: Seen, fit: dict | None
) -> bool | str:
    """Whether a thin place or one off the mesh is fixed; "unknown" where it cannot be told."""
    if fit is None or not seen.surface:
        return "unknown"
    point = _moved(old["place"]["centre"], fit)
    reach = _near(seen, point)
    same = [
        t
        for t in now
        if t["source"] == "pass" and t["place"] and math.dist(t["place"]["centre"], point) <= reach
    ]
    if same:
        _carry(same[0], old)
        return False
    new = set(seen.given) - set(before.given)
    looked = sum((c["run_id"], c["photo_id"]) in new for c, _ in _looking(seen, point))
    full = len(seen.thin if old["id"].startswith("thin") else seen.off) >= PLACES_KEPT
    return True if looked >= LOOKED_AGAIN and not full else "unknown"


def _carry_whole(now: list[dict], earlier: list[dict]) -> None:
    """What concerns the whole set and was already to do."""
    whole = {"pieces", "tilt", "lenses", "left-out"}
    said = {old["id"]: old for old in earlier if old["id"] in whole}
    for thing in now:
        if thing["id"] in said:
            _carry(thing, said[thing["id"]])


def _compare(now: list[dict], seen: Seen, before: Seen, fit: dict | None) -> tuple[str, list[dict]]:
    """The line against the pass before, and what was to do then and is fixed; marks in `now`
    what is still open."""
    cannot = "This pass cannot be compared with the one before."
    if not set(seen.given) & set(before.given):
        return cannot, []
    earlier = [t for t in things(before) if t["source"] == "pass"]
    for number, old in enumerate(earlier, 1):
        old["number"] = number
    _carry_whole(now, earlier)
    found, fixed = [], []
    for old in earlier:
        if "keys" in old:
            result = _stretch_after(old, now, seen)
        elif old["place"]:
            result = _place_after(old, now, seen, before, fit)
        else:
            continue
        found.append(result)
        if result is True:
            fixed.append({k: old[k] for k in ("id", "number", "do", "why")} | {"state": "fixed"})
    judged = [f for f in found if isinstance(f, bool)]
    said = [_placed_line(seen, before)]
    if judged:
        said.append(f"{sum(judged)} of {_count(len(judged), 'place')} fixed")
    if unknown := found.count("unknown"):
        said.append(f"{_count(unknown, 'place')} cannot be compared")
    said = [s for s in said if s]
    return (f"Since the pass before: {', '.join(said)}." if said else cannot), fixed


def _number(found: list[dict], fixed: list[dict]) -> None:
    """A thing carried over keeps its number; the others take the lowest free ones."""
    taken = {t["number"] for t in [*found, *fixed] if t["number"]}
    free = (n for n in range(1, len(found) + len(taken) + 1) if n not in taken)
    for thing in found:
        thing["number"] = thing["number"] or next(free)


def plan_map(seen: Seen) -> dict | None:
    """The cameras and a thinned set of the points in the pass's frame, seen from above where up
    is known; None without cameras or without an up."""
    if not seen.up or not seen.cameras:
        return None
    step = max(1, math.ceil(len(seen.points) / MAP_POINTS))
    return {
        "cameras": [_rounded(c["position"][:2]) for c in seen.cameras],
        "points": [[*_rounded(p[:2]), *(int(v) for v in p[3:6])] for p in seen.points[::step]],
    }


_SIZE = {
    "unknown": "it gives the model its size",
    "not checked": "it checks the model's size",
}


def block(seen: Seen | None, before: Seen | None = None, fit: dict | None = None) -> dict | None:
    """The block "Before the next pass"; None where there is no finished full pass. `before` is
    the pass it is compared with, and `fit` the way from that one's frame into this one's."""
    if seen is None:
        return None
    found = things(seen)
    change, fixed = _compare(found, seen, before, fit) if before else (None, [])
    _number(found, fixed)
    for thing in found:
        thing.pop("keys", None)
    cannot = [] if seen.surface else [NO_HOLES]
    headline = None
    if not found:
        headline = NOTHING if seen.surface else NO_SURFACE
    added = None
    if seen.added:
        added = f"{_photographs(seen.added)} added since this pass. A full pass will count them."
    note = None
    if seen.size in _SIZE:
        note = f"While you are there, measure one distance with a tape: {_SIZE[seen.size]}."
    return {
        "reconstruction": seen.name,
        "title": "Before the next pass",
        "change": change,
        "added": added,
        "headline": headline,
        "things": found,
        "fixed": fixed,
        "top": TOP,
        "note": note,
        "cannot_tell": [*cannot, NEVER_SEEN],
    }
