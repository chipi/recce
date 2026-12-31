"""What to do before the next pass: the things to do, the most useful first, in the words the
phone and the Studio show, and what changed since the pass before (PRD-0002).

It says only what a pass measured: once a pass stands, the live preview says nothing here. It
computes nothing on a render node; the service (recon.service.next_pass) reads what is stored and
hands it in as `Seen`.

The task "the side you have not photographed" is one thing among `things`, at most one a pass. It
has every field of any other thing (`place` is None; `picture` is the photograph at the first edge)
and these:

    "id": "side",
    "kind": "side",
    "arc": {
        "centre": [x, y, z],  # what the photographs look at together, in the pass's frame
        "radius": r,          # how far from it the other photographs stand, seen from above
        "from_deg": a,        # the gap's first edge, 0 <= a < 360
        "to_deg": b,          # its other edge, a < b < a + 360
        "mid": m,             # its middle in degrees, (a + b) / 2
    },
    "stand": [{"position": [x, y, z], "toward": [x, y, z], "suggested": True}, ...],
    "between": [photo, photo],  # the photographs at `from_deg` and at `to_deg`, in that order

Angles are degrees counterclockwise from the frame's +x, seen from above (+z), as directions from
`centre`; the gap runs counterclockwise from `from_deg` to `to_deg`. `stand` is ordered the same
way, on the arc. A photo is {"run_id", "photo_id", "turn", "mark": None, "number"}, `number` its
place among the pass's photographs in the order of capture, from 1. Only a pass with a known up
has the task. Its `id` is "side:<run>/<photograph at the first edge>"."""

from __future__ import annotations

import itertools
import math
import statistics
from collections.abc import Iterable
from dataclasses import dataclass, field

from recon import unseen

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
# A part is high or low that stands this share of the subject's distance above or below the cameras.
ABOVE = 0.35
# Fewer photographs than this share of the set, and fewer than three, are no task.
HANDFUL_SCATTERED = 0.05
HANDFUL_SIDE_BY_SIDE = 0.01
# The circle drawn for a place a pass names as a point, against the distance it is seen from.
RADIUS = 0.15
SEEN_BY = 6
# A step to either side of a photograph that already looks at a place, around the place.
STEP_DEG = 15.0
# A side never photographed this wide ranks above the parts few photographs see.
WIDE_DEG = 90.0
# With this many photographs not placed, and this share of the set, that side may be theirs.
MAY_BE_THEIRS = (3, 0.05)
STAND_SPOTS = 12
# What a phone reads over a weak connection.
MAP_POINTS = 3000

NOTHING = "Nothing more is needed for this result, as far as this pass can tell."
NO_SURFACE = "Nothing to shoot again was found. Make a full pass to look for holes."

NO_HOLES = "This pass made no surface, so it cannot show holes or thin parts."
NEVER_SEEN = "A pass cannot tell what you never photographed."
NO_ROUGH = (
    "This pass kept no rough surface, so it cannot mark every part few photographs see. A full"
    " pass whose cameras are solved from the photographs makes one."
)
READING = "Nothing found so far. The pass is still being read."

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
    # The places of the pass's rough surface (recon.rough.places), each with `photo` as a Key;
    # None where the pass kept no rough surface, and `thin` is then used instead.
    rough: list[dict] | None = None
    # Places in the pass's frame: seen by too few photographs, and located but not on the mesh.
    thin: list[list[float]] = field(default_factory=list)
    off: list[list[float]] = field(default_factory=list)
    tilt: bool = False
    pieces: int = 1
    left_out: int = 0
    lenses: bool = False
    # Surface is missing and much of what came out is in too few photographs.
    too_few: bool = False
    # Whether the pass has a surface in which thin parts and holes can be looked for.
    surface: bool = False
    # The coach has not read the pass yet: what it finds is missing here, so far.
    unread: bool = False
    size: str | None = None  # "unknown", "not checked", or None where the model has its size
    added: int = 0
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
        "places": [],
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


def _here(thing: dict) -> dict:
    """The one place of a thing: where it is, a picture of it and where to stand."""
    return {k: thing[k] for k in ("place", "picture", "seen_by", "stand")}


def _at(
    seen: Seen,
    kind: str,
    point: list[float],
    do: str,
    why: str,
    where: str = "",
    prefer: Key | None = None,
    radius: float | None = None,
    family: tuple[str, str, str] | None = None,
) -> dict:
    """A thing to do at a place, shown on `prefer` where it holds the place, else on the nearest
    photograph that does. It is named by the first photograph that looks at it, which later passes
    keep. `family` is `do`, `why` and `where` for several places of one kind."""
    looking = sorted(_looking(seen, point), key=lambda found: found[1][2])
    order = {key: index for index, key in enumerate(seen.given)}

    def key_of(camera: dict) -> Key:
        return camera["run_id"], camera["photo_id"]

    if not looking:
        near = next((c for c in seen.cameras if key_of(c) == prefer), None)
        thing = _thing(
            f"{kind}:{'/'.join(map(str, _rounded(point)))}",
            do.replace("the circled part", "the part that is thin"),
            why,
            " ".join(
                filter(
                    None,
                    (
                        "The part is just outside this picture."
                        if near
                        else "The place cannot be shown.",
                        where,
                    ),
                )
            ),
            _picture(seen, prefer) if near else None,
            seen_by=[_named(near)] if near else [],
            place={"centre": _rounded(point), "radius": round(radius, 3)} if radius else None,
        )
    else:
        camera, (u, v, away) = next((f for f in looking if key_of(f[0]) == prefer), looking[0])
        first = min((c for c, _ in looking), key=lambda c: order.get(key_of(c), len(order)))
        size = radius if radius is not None else RADIUS * away
        thing = _thing(
            f"{kind}:{first['run_id']}/{first['photo_id']}",
            do,
            why,
            " ".join(filter(None, ("The circle marks the part.", where))),
            _picture(seen, key_of(camera), (u, v)),
            place={"centre": _rounded(point), "radius": round(size, 3)},
            seen_by=[_named(c) for c, _ in looking[:SEEN_BY]],
            stand=_stand(seen, camera, point),
        )
    thing["places"] = [_here(thing)]
    if family:
        thing["family"] = family
    return thing


def _height(seen: Seen, point: list[float], typical: float | None) -> str | None:
    """ "high" or "low" for a part well above or below where the photographs were taken."""
    if not seen.up or typical is None or not seen.cameras:
        return None
    over = point[2] - statistics.median(c["position"][2] for c in seen.cameras)
    if abs(over) <= ABOVE * typical:
        return None
    return "high" if over > 0 else "low"


_HIGH = "It is high up, above where you photographed from."
_LOW = "It is low down, below where you photographed from."
_CIRCLES = "The circles mark the parts."
_AROUND = (
    "Take 6 to 8 photographs of the circled part, from two heights.",
    "Take 6 to 8 photographs of each circled part, from two heights.",
)
_UP = (
    "Tilt up or step back so the circled part is well inside the picture, and take 6 to 8"
    " photographs of it.",
    "Tilt up or step back so each circled part is well inside the picture, and take 6 to 8"
    " photographs of it.",
)
_SIDES = (
    "Photograph the circled part again from several steps to each side, more the farther it is,"
    " 4 to 6 photographs.",
    "Photograph each circled part again from several steps to each side, more the farther it is,"
    " 4 to 6 photographs.",
)


def _rough(seen: Seen, place: dict, typical: float | None) -> dict:
    point = place["centre"]
    height = _height(seen, point, typical)
    where = {"high": _HIGH, "low": _LOW}.get(height, "")
    if place["why"] == "few":
        do, many = _UP if height == "high" else _AROUND
        seen_by = _count(place["views"], "photograph sees", "photographs see")
        why, whys = f"Only {seen_by} it.", "Few photographs see them."
    else:
        do, many = _SIDES
        why = (
            "All its photographs were taken from almost the same direction, so its depth can come"
            " out wrong."
        )
        whys = (
            "The photographs of each were taken from almost the same direction, so their depth can"
            " come out wrong."
        )
    return _at(
        seen,
        "thin",
        point,
        do,
        why,
        where,
        prefer=place.get("photo"),
        radius=place["radius"],
        family=(many, whys, " ".join(filter(None, (_CIRCLES, where)))),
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
    thing = _thing(
        f"missed:{keys[0][0]}/{keys[0][1]}",
        f"Shoot here again in small steps, {many} photographs. {how}",
        f"{_photographs(len(keys))} here were not placed: {said}.",
        where,
        _picture(seen, near),
        seen_by=[{"run_id": near[0], "photo_id": near[1]}],
        keys=keys,
    )
    thing["places"] = [_here(thing)]
    thing["family"] = (thing["do"], f"Photographs here were not placed: {said}.", "")
    return thing


def _whole_set(seen: Seen) -> list[dict]:
    """What concerns every photograph and spoils the whole result."""
    out = []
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
    return out


def _kinds(seen: Seen) -> list[tuple]:
    """(kind, points, do, why, do of several, why of several) of the coach's places; its thin
    ones only where the pass kept no rough surface to say it better."""
    thin = (
        "thin",
        seen.thin,
        _AROUND[0],
        "Too few photographs see it.",
        _AROUND[1],
        "Too few photographs see them.",
    )
    off = (
        "off",
        seen.off,
        "Take 4 to 6 photographs of the circled part, close up.",
        "It shows in the photographs and may be a hole in the model.",
        "Take 4 to 6 photographs of each circled part, close up.",
        "They show in the photographs and may be holes in the model.",
    )
    return [off] if seen.rough is not None else [thin, off]


def _parts(seen: Seen) -> list[dict]:
    """The places to photograph again, the rough surface's first."""
    typical = _subject_distance(seen)
    # A part few photographs see may be missing; one seen from one direction is only poor.
    ordered = sorted(seen.rough or [], key=lambda place: place["why"] != "few")
    found = [_rough(seen, place, typical) for place in ordered]
    for kind, points, do, why, many, whys in _kinds(seen):
        for point in points:
            if seen.cameras and _behind(seen, point, typical):
                continue
            if any(math.dist(p["centre"], point) <= p["radius"] for p in seen.rough or []):
                continue
            found.append(_at(seen, kind, point, do, why, family=(many, whys, _CIRCLES)))
    named: dict[str, int] = {}
    for thing in found:
        named[thing["id"]] = again = named.get(thing["id"], 0) + 1
        if again > 1:
            thing["id"] = f"{thing['id']}:{again}"
    return found


def _too_few(seen: Seen, parts: list[dict]) -> list[dict]:
    """Where too few photographs see much of the subject and no place says which part."""
    if not seen.too_few or any(p["id"].startswith("thin") for p in parts):
        return []
    return [
        _thing(
            "too-few",
            "Go round twice more, once lower and once higher.",
            "Too few photographs see much of it.",
            "Which parts is not known.",
        )
    ]


def _scattered(seen: Seen, keys: list[Key]) -> list[dict]:
    """The photographs not placed that stand alone: a task only where they are more than a
    handful."""
    if len(keys) < max(STRETCH, HANDFUL_SCATTERED * len(seen.given)):
        return []
    said, how = _cause(seen.missing[k] for k in keys)
    return [
        _thing(
            "scattered",
            f"Shoot again what did not fit. {how}",
            f"{_photographs(len(keys))} did not fit: {said}.",
            "The picture is one of them.",
            _picture(seen, keys[0]),
            keys=keys,
        )
    ]


def _rest(seen: Seen) -> list[dict]:
    """What is worth least: files that were not read, and a mix of lenses."""
    out = []
    if seen.left_out >= max(1, HANDFUL_SCATTERED * len(seen.given)):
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
    return out


def _around(centre: list[float], point: list[float]) -> float:
    """The direction of `point` from `centre` seen from above, 0 to 360."""
    return math.degrees(math.atan2(point[1] - centre[1], point[0] - centre[0])) % 360


def _on_arc(centre: Iterable[float], radius: float, deg: float, z: float) -> list[float]:
    x, y, _ = centre
    a = math.radians(deg)
    return [x + radius * math.cos(a), y + radius * math.sin(a), z]


def _side(seen: Seen) -> tuple[dict, bool] | None:
    """The side never photographed, and whether it ranks above the parts (recon.unseen)."""
    least, share = MAY_BE_THEIRS
    lost = len(seen.missing) >= max(least, share * len(seen.given))
    if not seen.up or seen.pieces > 1 or lost:
        return None
    order = {key: index for index, key in enumerate(seen.given)}
    cameras = sorted(
        (c for c in seen.cameras if (c["run_id"], c["photo_id"]) in order),
        key=lambda c: order[c["run_id"], c["photo_id"]],
    )
    found = unseen.ring(cameras, seen.points)
    gap = unseen.side(found)
    if gap is None:
        return None
    width, *edges = gap
    start = float(found.azimuths[found.members.index(edges[0])])
    blocked = unseen.standing(found, seen.points, start, width)
    step = min(max(found.step, unseen.STEP_DEG[0]), unseen.STEP_DEG[1])
    count = max(3, math.ceil(width / step - 0.01) - 1)
    spots = min(count, STAND_SPOTS)
    keys = [(cameras[i]["run_id"], cameras[i]["photo_id"]) for i in edges]
    between = [_picture(seen, k) | {"number": order[k] + 1} for k in keys]
    centre = _rounded(found.centre)
    stand = [
        {
            "position": _rounded(
                _on_arc(found.centre, found.radius, start + width * n / (spots + 1), found.level)
            ),
            "toward": centre,
            "suggested": True,
        }
        for n in range(1, spots + 1)
    ]
    there = "Something seems to stand there. If you can still" if blocked else "If you can"
    a, b = (photo["number"] for photo in between)
    from_deg = round(start, 1) % 360
    thing = _thing(
        f"side:{keys[0][0]}/{keys[0][1]}",
        f"You have not photographed it from this side. {there} get there, take {count} to"
        f" {count + 2} photographs in small steps.",
        f"No photograph was taken from about {round(width / 10) * 10} degrees of the circle"
        " round it.",
        f"The side is between photograph {a} and photograph {b}. The picture is photograph {a}.",
        _picture(seen, keys[0]),
        seen_by=[{"run_id": k[0], "photo_id": k[1]} for k in keys],
        stand=stand,
        kind="side",
        arc={
            "centre": centre,
            "radius": round(found.radius, 3),
            "from_deg": from_deg,
            "to_deg": round(from_deg + width, 1),
            "mid": round(from_deg + width / 2, 1),
        },
        between=between,
    )
    thing["places"] = [_here(thing)]
    return thing, width >= WIDE_DEG and not blocked


def things(seen: Seen) -> list[dict]:
    """Every thing to do, the most useful first: what spoils the whole result, a large part of
    the set not placed, a wide side never photographed, the places, what else did not fit."""
    long, alone = _stretches(seen)
    given = max(len(seen.given), 1)
    lost = [_stretch(seen, keys) for keys in long if len(keys) >= HANDFUL_SIDE_BY_SIDE * given]
    much = len(seen.missing) >= NOT_PLACED_MUCH * given
    first, then = (lost, []) if much else ([], lost)
    side, wide = _side(seen) or (None, False)
    parts = _parts(seen)
    return [
        *_whole_set(seen),
        *first,
        *([side] if side and wide else []),
        *parts,
        *_too_few(seen, parts),
        *([side] if side and not wide else []),
        *then,
        *_scattered(seen, alone),
        *_rest(seen),
    ]


def _families(found: list[dict]) -> list[list[dict]]:
    """Things that say one sentence, as one task each, in the order of the first of them."""
    grouped: dict[str, list[dict]] = {}
    for thing in found:
        grouped.setdefault(thing["do"] if "family" in thing else thing["id"], []).append(thing)
    return list(grouped.values())


def _one(members: list[dict]) -> dict:
    """The task of `members`: the first, with the places of all of them."""
    head = dict(members[0])
    family = head.pop("family", None)
    if len(members) > 1:
        many, whys, where = family
        head["do"] = many
        if len({m["why"] for m in members}) > 1 or many != members[0]["do"]:
            head["why"] = whys
        head["where"] = where or head["where"]
        head["places"] = [p for m in members for p in m["places"]]
        if opened := [m for m in members if m["state"] == "open"]:
            head["state"] = "open"
            head["number"] = min(m["number"] for m in opened)
    head.pop("keys", None)
    return head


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
    thin = old["id"].startswith("thin")
    judged = (seen.surface and not seen.unread) or (thin and seen.rough is not None)
    if fit is None or not judged:
        return "unknown"
    point = _moved(old["place"]["centre"], fit)
    reach = max(_near(seen, point), fit["scale"] * old["place"]["radius"])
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
    kept = seen.off if not thin else seen.thin if seen.rough is None else seen.rough
    full = len(kept) >= PLACES_KEPT
    return True if looked >= LOOKED_AGAIN and not full else "unknown"


def _side_after(
    old: dict, now: list[dict], seen: Seen, before: Seen, fit: dict | None
) -> bool | str:
    """Whether a side never photographed now is; "unknown" where it cannot be told."""
    if fit is None or not seen.up:
        return "unknown"
    arc = old["arc"]
    centre = _moved(arc["centre"], fit)
    a, b = (
        _around(centre, _moved(_on_arc(arc["centre"], arc["radius"], d, arc["centre"][2]), fit))
        for d in (arc["from_deg"], arc["to_deg"])
    )
    width = (b - a) % 360
    for thing in now:
        if thing.get("kind") != "side":
            continue
        new = thing["arc"]
        apart = abs((new["mid"] - a - width / 2 + 180) % 360 - 180)
        if apart < max(width, new["to_deg"] - new["from_deg"]) / 2:
            _carry(thing, old)
            return False
    added = set(seen.given) - set(before.given)
    inside = [
        (turned, (c["run_id"], c["photo_id"]) in added)
        for c, _ in _looking(seen, centre)
        if (turned := (_around(centre, c["position"]) - a) % 360) < width
    ]
    marks = [0.0, *sorted(turned for turned, _ in inside), width]
    closed = max(q - p for p, q in itertools.pairwise(marks)) < unseen.GAP_DEG
    return True if closed and sum(new for _, new in inside) >= LOOKED_AGAIN else "unknown"


def _carry_whole(now: list[dict], earlier: list[dict]) -> None:
    """What concerns the whole set and was already to do."""
    whole = {"pieces", "tilt", "too-few", "lenses", "left-out"}
    said = {old["id"]: old for old in earlier if old["id"] in whole}
    for thing in now:
        if thing["id"] in said:
            _carry(thing, said[thing["id"]])


def _after(
    members: list[dict], now: list[dict], seen: Seen, before: Seen, fit: dict | None
) -> list[bool | str | None]:
    """What became of each place of an earlier task; nothing for one about the whole set."""
    results = []
    for old in members:
        if "keys" in old:
            results.append(_stretch_after(old, now, seen))
        elif "arc" in old:
            results.append(_side_after(old, now, seen, before, fit))
        elif old["place"]:
            results.append(_place_after(old, now, seen, before, fit))
    return results


def _fixed_places(members: list[dict], fit: dict | None) -> list[dict]:
    """Where the places of a fixed task lie in this pass's frame, for the plan to mark them."""
    if fit is None:
        return []
    return [
        {
            "place": {
                "centre": _rounded(_moved(old["place"]["centre"], fit)),
                "radius": round(fit["scale"] * old["place"]["radius"], 3),
            }
        }
        for old in members
        if old["place"]
    ]


def _compare(now: list[dict], seen: Seen, before: Seen, fit: dict | None) -> tuple[str, list[dict]]:
    """The line against the pass before, and what was to do then and is fixed; marks in `now`
    what is still open."""
    cannot = "This pass cannot be compared with the one before."
    if not set(seen.given) & set(before.given):
        return cannot, []
    earlier = things(before)
    tasks = _families(earlier)
    for number, members in enumerate(tasks, 1):
        for old in members:
            old["number"] = number
    _carry_whole(now, earlier)
    found, fixed = [], []
    for members in tasks:
        results = _after(members, now, seen, before, fit)
        found += results
        if results and all(r is True for r in results):
            task = _one(members)
            fixed.append(
                {k: task[k] for k in ("id", "number", "do", "why")}
                | {"state": "fixed", "places": _fixed_places(members, fit)}
            )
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


def block(
    seen: Seen | None,
    before: Seen | None = None,
    fit: dict | None = None,
) -> dict | None:
    """The block "Before the next pass"; None where there is no finished full pass. `before` is
    the pass it is compared with, and `fit` the way from that one's frame into this one's."""
    if seen is None:
        return None
    members = things(seen)
    change, fixed = _compare(members, seen, before, fit) if before else (None, [])
    found = [_one(task) for task in _families(members)]
    _number(found, fixed)
    surfaces = seen.surface or seen.rough is not None
    cannot = [] if surfaces or seen.unread else [NO_HOLES]
    if seen.rough is None:
        cannot.append(NO_ROUGH)
    headline = None
    # Of photographs added since, this pass can say nothing: not that none is needed.
    if not found and not seen.added:
        headline = READING if seen.unread else NOTHING if surfaces else NO_SURFACE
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
        "cannot_tell": cannot
        if any(t.get("kind") == "side" for t in found)
        else [*cannot, NEVER_SEEN],
    }
