"""The findings. Each rule reads `Facts` and gives a finding or nothing.

Severity: `blocks` when part of what was photographed is absent from the model, `weakens` when the
result itself shows damage, `limit` for a property of the result that bounds its use and is no
fault of the capture, `note` for a habit or a risk, and for what is only inferred.

A title states what was measured. A number that rests on a guessed limit goes into the evidence,
marked as an estimate."""

from __future__ import annotations

import collections
import itertools
import math

import numpy as np

from recon import advice, photo_reason
from recon.coach import lens
from recon.coach import thresholds as limit
from recon.coach.facts import Facts, Key, block
from recon.project import library
from recon.ruler.gauges import in_picture

MAX_LISTED = 50
SEVERITIES = ("blocks", "weakens", "limit", "note")
# A hypothesis is not raised beside a measured cause of the same evidence; the words say which.
# For the two of a lost stretch, only where the lost photographs form one.
SUPPRESSED_BY = {
    "blank-or-glossy-surfaces": {
        "too-few-photographs": "too few views of the surface",
        "large-steps": "large steps between photographs",
        "cameras-at-one-height": "cameras at one height",
        "photographs-not-placed": "a lost stretch",
        "photographs-not-confirmed": "a lost stretch",
    }
}
_LOST = ("photographs-not-placed", "photographs-not-confirmed")
_STRETCH_SAID = "consecutive stretch"
# The reason codes of the live preview (recon.preview), in words.
_HELD = {
    "too_few_tracks": "too few points shared with the others",
    "no_pairs_matched": "matched no other photograph",
    "disagrees_with_device": "disagrees with the phone's pose",
    "pose_not_solved": "no pose was solved",
}


def evidence(what: str, value: object, source: str, unit: str = "") -> dict:
    if isinstance(value, float):
        value = round(value, 4)
    return {"what": what, "value": value, "unit": unit, "source": source}


def estimate(what: str, value: object, basis: str, source: str, unit: str = "") -> dict:
    """A number that rests on a guess: kept apart from the measured ones."""
    return evidence(what, value, source, unit) | {"estimate": True, "basis": basis}


def finding(
    fid: str,
    severity: str,
    title: str,
    because: str,
    facts_of: list[dict],
    actions: list[str],
    photographs: list[Key] = (),
    where: dict | None = None,
    *,
    check: tuple[str, object, str, str],
    guesses: tuple[str, ...] = (),
    kind: str = "measured",
) -> dict:
    """`check` is (what, its value now, "fall", "rise" or "become ...", unit): the number that
    should change if the actions work. `guesses` names the guessed thresholds the finding rests
    on."""
    listed = [{"run_id": r, "photo_id": p} for r, p in photographs]
    what, now, should, unit = check
    if isinstance(now, float):
        now = round(now, 4)
    found = {
        "id": fid,
        "kind": kind,
        "title": title,
        "severity": severity,
        "check": {"what": what, "now": now, "should": should, "unit": unit},
        "evidence": facts_of,
        "photographs": listed[:MAX_LISTED],
        "more": max(0, len(listed) - MAX_LISTED),
        "because": because,
        "plan": actions,
        "rests_on_guess": sorted(g.lower() for g in guesses),
    }
    return found | ({"where": where} if where else {})


def _count(n: int, one: str, many: str | None = None) -> str:
    return f"{n} {one if n == 1 else many or one + 's'}"


def _ordered(f: Facts, keys) -> list[Key]:
    order = {k: i for i, k in enumerate(f.given)}
    return sorted(keys, key=lambda k: (order.get(k, len(order)), k))


def stretches(f: Facts, keys) -> list[list[Key]]:
    """Runs of consecutive photographs, in capture order, among these."""
    wanted, out, current = set(keys), [], []
    for key in f.given:
        if key in wanted and (not current or current[-1][0] == key[0]):
            current.append(key)
            continue
        out.append(current)
        current = [key] if key in wanted else []
    out.append(current)
    return [s for s in out if len(s) >= limit.STRETCH]


def missing_photographs(f: Facts) -> list[dict]:
    n, total = f.missing_count, f.given_count
    if not n or not total:
        return []
    share = n / total
    keys = _ordered(f, f.missing)
    said = collections.Counter(
        _HELD.get(r, r) if r else "no reason stated" for r in (f.missing[k] for k in keys)
    )
    runs = stretches(f, keys)
    source = "preview.held" if f.phone else "datasheet.sfm.unplaced"
    facts_of = [
        evidence("photographs", n, "datasheet.registration", f"of {total}"),
        evidence("share", share, "datasheet.registration"),
    ]
    facts_of += [evidence(f"photographs with: {why}", c, source) for why, c in said.most_common()]
    for s in runs[:5]:
        facts_of.append(evidence(_STRETCH_SAID, f"{s[0][1]} to {s[-1][1]}", "capture order"))
    if keys and not runs:
        facts_of.append(
            evidence("no stretch of consecutive photographs", "scattered", "capture order")
        )
    actions = (["retake-stretch"] if runs else ["smaller-steps"]) + [
        "thorough-features",
        "from-scratch",
    ]
    lost = "a stretch of the walk is affected" if runs else "they are scattered through the set"
    if f.phone:
        severity = "weakens" if share > limit.NOT_CONFIRMED_WEAKENS else "note"
        return [
            finding(
                "photographs-not-confirmed",
                severity,
                f"{n} of {total} photographs were not confirmed by the pictures.",
                "They stand where the phone's own tracking put them, and nothing in the pictures"
                f" checks that; {lost}.",
                facts_of,
                ["retake-stretch"] if runs else ["smaller-steps"],
                keys,
                check=("photographs not confirmed", n, "fall", "photographs"),
            )
        ]
    return [
        finding(
            "photographs-not-placed",
            "blocks" if share >= limit.NOT_PLACED_BLOCKS else "weakens",
            f"{n} of {total} photographs were not placed.",
            f"What only they show is absent from the model; {lost}.",
            facts_of,
            actions,
            keys,
            check=("photographs not placed", n, "fall", "photographs"),
            guesses=("NOT_PLACED_BLOCKS",),
        )
    ]


def left_out(f: Facts) -> list[dict]:
    omitted = [
        o
        for o in block(f.sheet, "inputs").get("omitted") or []
        if o.get("reason") != library.REJECTED_REASON
    ]
    if not omitted:
        return []
    keys = [tuple(o["id"].split("/", 1)) for o in omitted if "/" in str(o.get("id"))]
    reasons = collections.Counter(str(o.get("reason")) for o in omitted)
    return [
        finding(
            "photographs-left-out",
            "weakens",
            f"{_count(len(omitted), 'photograph')} could not be prepared for the pass.",
            "They never reached the camera step.",
            [
                evidence(f"photographs with: {why}", c, "datasheet.inputs.omitted")
                for why, c in reasons.most_common()
            ],
            ["from-scratch"],
            keys,
            check=("photographs left out", len(omitted), "fall", "photographs"),
        )
    ]


def pieces(f: Facts) -> list[dict]:
    n = block(f.sheet, "registration").get("pieces")
    if type(n) is not int or n < 2:
        return []
    return [
        finding(
            "model-in-pieces",
            "blocks",
            f"The photographs fell into {n} pieces that do not connect.",
            "The model is the largest piece: no photograph links the others to it.",
            [evidence("pieces", n, "datasheet.registration.pieces")],
            ["retake-stretch", "thorough-features"],
            check=("pieces", n, "fall", "pieces"),
        )
    ]


def guarded(f: Facts) -> list[dict]:
    n = block(f.sheet, "registration").get("guarded")
    if not n:
        return []
    return [
        finding(
            "placement-refused",
            "weakens",
            f"The agreement check took out {_count(n, 'photograph')}.",
            "Their matches did not agree with where the camera step had put them, which repeated"
            " structure can cause.",
            [evidence("taken out", n, "datasheet.registration.guarded", "photographs")],
            ["smaller-steps", "add-texture"],
            check=("photographs the agreement check took out", n, "fall", "photographs"),
        )
    ]


def weak_matching(f: Facts) -> list[dict]:
    sfm = block(f.sheet, "sfm")
    track, points = sfm.get("mean_track_length"), sfm.get("points")
    error, images = sfm.get("reprojection_px"), sfm.get("images")
    if track is None or not points or not images or error is None:
        f.cannot("the strength of the matching", "the datasheet states no sfm figures")
        return []
    each = points / images
    short, few = track < limit.TRACK_LENGTH_MIN, each < limit.POINTS_PER_PHOTO_MIN
    loose = error > limit.REPROJECTION_MAX_PX
    if not ((short and few) or (loose and (short or few))):
        return []
    facts_of = [
        evidence("mean track length", track, "datasheet.sfm.mean_track_length", "photographs"),
        evidence("points per photograph", round(each), "datasheet.sfm.points / images", "points"),
        evidence("reprojection error", error, "datasheet.sfm.reprojection_px", "px"),
    ]
    matching = sfm.get("matching") if isinstance(sfm.get("matching"), dict) else {}
    if matching.get("strategy"):
        facts_of.append(
            evidence("matching strategy", matching["strategy"], "datasheet.sfm.matching.strategy")
        )
        facts_of.append(evidence("pairs matched", matching.get("pairs"), "datasheet.sfm.matching"))
    return [
        finding(
            "weak-matching",
            "weakens",
            "The photographs are only weakly tied to one another.",
            "Few points are seen by several photographs, so the cameras rest on little.",
            facts_of,
            ["smaller-steps", "add-texture", "thorough-features", "more-features"],
            check=("mean track length", track, "rise", "photographs"),
            guesses=("TRACK_LENGTH_MIN", "POINTS_PER_PHOTO_MIN", "REPROJECTION_MAX_PX"),
        )
    ]


_BAD = {
    "blurred": (
        "blurred-photographs",
        "look soft or blurred",
        ["hold-still", "wipe-lens", "leave-out-bad"],
    ),
    "dark": ("dark-photographs", "are mostly black", ["even-light", "leave-out-bad"]),
    "bright": ("blown-photographs", "are mostly blown out", ["even-light", "leave-out-bad"]),
}


def veiled(f: Facts) -> set[Key]:
    """Photographs whose dark end is lifted far over the set's own."""
    if not f.lens:
        return set()
    usual = float(np.median([m["dark_end"] for m in f.lens.values()]))
    return {
        k
        for k, m in f.lens.items()
        if m["dark_end"] > max(limit.VEIL_RATIO * usual, usual + limit.VEIL_LEVELS)
    }


def soft_causes(f: Facts, keys: list[Key]) -> list[dict]:
    """Which of movement, a veil or focus each soft photograph most likely is."""
    veil = veiled(f)
    said: dict[str, list[str]] = collections.defaultdict(list)
    for key in keys:
        ratio = (f.lens.get(key) or {}).get("edge_directions")
        if ratio is not None and ratio < limit.MOTION_RATIO:
            why = "movement: edges are smeared in one direction"
        elif key in veil:
            why = "a veil on the lens: the dark parts are lifted"
        else:
            why = "cannot tell focus, slight movement or a smudge apart"
        said[why].append(key[1])
    return [
        evidence(f"most likely {why}", ", ".join(names[:10]), "coach.lens")
        for why, names in said.items()
    ]


def veiled_photographs(f: Facts) -> list[dict]:
    runs = stretches(f, veiled(f))
    if not runs:
        return []
    keys = [k for s in runs for k in s]
    share = len(keys) / len(f.lens)
    both = sum(k in f.missing for k in keys)
    usual = float(np.median([m["dark_end"] for m in f.lens.values()]))
    there = float(np.median([f.lens[k]["dark_end"] for k in keys]))
    facts_of = [
        estimate(
            "photographs under a veil, in stretches",
            len(keys),
            "guessed limits of a lifted dark end",
            "coach.lens",
        ),
        evidence("darkest twentieth, these (median)", there, "coach.lens", "grey of 255"),
        evidence("darkest twentieth, the whole set (median)", usual, "coach.lens", "grey of 255"),
    ]
    facts_of += [evidence("stretch", f"{s[0][1]} to {s[-1][1]}", "capture order") for s in runs[:5]]
    return [
        finding(
            "veiled-photographs",
            "weakens" if both or share >= limit.BAD_PHOTOS_SHARE else "note",
            "A haze lies over a stretch of photographs: wipe the lens and mind the lamps.",
            "The darkest parts of these pictures are grey, several in a row. A smudged or fogged"
            " lens does that, and so does a bright lamp in or near the frame; the figure cannot"
            " tell which. A veil over only part of the frame is not found.",
            facts_of,
            ["wipe-lens"],
            keys,
            check=("photographs under a veil", len(keys), "fall", "photographs"),
            guesses=("VEIL_RATIO", "VEIL_LEVELS", "BAD_PHOTOS_SHARE"),
        )
    ]


def covered_lens(f: Facts) -> list[dict]:
    """A patch in the same corner of consecutive photographs while the scene moves."""
    order = [k for k in f.given if k in f.lens]
    position = {k: i for i, k in enumerate(f.given)}
    found, current = [], []
    for key in [*order, None]:
        corner = f.lens[key]["corner"] if key else None
        last = current[-1] if current else None
        if (
            last
            and corner == f.lens[last]["corner"]
            and position[key] - position[last] == 1
            and key[0] == last[0]
        ):
            current.append(key)
            continue
        if len(current) >= limit.STRETCH and any(
            lens.moved(f.lens[a], f.lens[b]) for a, b in itertools.pairwise(current)
        ):
            found.append(current)
        current = [key] if corner else []
    if not found:
        return []
    keys = [k for s in found for k in s]
    basis = "guessed limits of a smooth, soft-edged patch"
    facts_of = [estimate("photographs with a covered corner", len(keys), basis, "coach.lens")]
    facts_of += [
        evidence(
            f"{f.lens[s[0]]['corner']} corner of the sensor's frame",
            f"{s[0][1]} to {s[-1][1]}",
            "coach.lens",
        )
        for s in found[:5]
    ]
    return [
        finding(
            "lens-partly-covered",
            "weakens",
            "Something covers a corner of the lens, likely a finger.",
            "A smooth, soft-edged, skin-coloured patch stays in one corner while the scene moves."
            " A skin-coloured thing close to the camera looks the same; a dark strap or glove is"
            " not found.",
            facts_of,
            ["clear-lens", "leave-out-bad"],
            keys,
            check=("photographs with a covered corner", len(keys), "fall", "photographs"),
            guesses=("PATCH_SHARE", "PATCH_SMOOTH", "PATCH_EDGE", "SCENE_MOVED"),
        )
    ]


def bad_photographs(f: Facts) -> list[dict]:
    if not f.measures:
        return []
    median = photo_reason.medians(f.measures.values())
    causes: dict[str, list[Key]] = collections.defaultdict(list)
    for key, measured in f.measures.items():
        told = photo_reason.reason(measured, median, None, None)
        if told:
            causes[told[0]].append(key)
    out = []
    for cause, (fid, words, actions) in _BAD.items():
        keys = _ordered(f, causes.get(cause, []))
        if not keys:
            continue
        both = sum(k in f.missing for k in keys)
        share = len(keys) / len(f.measures)
        called = "not confirmed" if f.phone else "not placed"
        facts_of = [
            evidence("photographs", len(keys), f.measures_source, f"of {len(f.measures)}"),
            evidence(f"of these, {called}", both, "datasheet.registration"),
        ]
        if cause == "blurred":
            facts_of.append(
                evidence("median sharpness of the set", median["sharpness"], f.measures_source)
            )
            facts_of.append(
                evidence(
                    "sharpness of the softest",
                    min(f.measures[k]["sharpness"] for k in keys),
                    f.measures_source,
                )
            )
        if cause == "blurred":
            facts_of += soft_causes(f, keys)
        out.append(
            finding(
                fid,
                "weakens" if both or share >= limit.BAD_PHOTOS_SHARE else "note",
                f"{len(keys)} {'photograph' if len(keys) == 1 else 'photographs'} {words}.",
                "They hold less to match on and blur the texture where they are used."
                if cause == "blurred"
                else "A clipped part of a picture holds nothing to match or to paint with.",
                facts_of,
                actions,
                keys,
                check=(f"photographs that {words}", len(keys), "fall", "photographs"),
                guesses=("BAD_PHOTOS_SHARE",)
                + (("MOTION_RATIO", "VEIL_RATIO") if cause == "blurred" else ()),
            )
        )
    return out


def _forward(f: Facts) -> np.ndarray:
    return np.array([c.rotation[:, 2] for c in f.cameras])


def _upright(f: Facts) -> bool:
    frame = block(f.sheet, "frame")
    upright = block(block(f.sheet, "sfm"), "upright").get("determined") is True
    return f.phone or frame.get("up") == "+z" or upright


def _distance(f: Facts) -> tuple[float, str] | None:
    working = f.gauges.get("working_distance")
    if isinstance(working, float):
        return working, "ruler.gauges.working_distance"
    if f.depth_m:
        return f.depth_m, "preview.cameras.depth_m (median)"
    return None


def one_height(f: Facts) -> list[dict]:
    if len(f.cameras) < 8:
        return []
    if not _upright(f):
        f.cannot("the heights of the cameras", "which way is up was not determined")
        return []
    z = np.array([c.position[2] for c in f.cameras])
    spread = float(np.subtract(*np.percentile(z, [75, 25])))
    if block(f.sheet, "scale").get("state") != "arbitrary" and f.phone:
        if spread >= limit.ONE_HEIGHT_M:
            return []
        facts_of = [evidence("middle half of the camera heights", spread, "cameras, z", "m")]
        check = ("spread of the camera heights (middle half)", spread, "rise", "m")
        guessed = ()
    else:
        distance = _distance(f)
        if not distance:
            f.cannot("the heights of the cameras", "no distance to measure them against")
            return []
        if spread >= limit.ONE_HEIGHT_OF_DISTANCE * distance[0]:
            return []
        check = (
            "spread of the camera heights against the distance to the subject",
            spread / distance[0],
            "rise",
            "",
        )
        guessed = ("ONE_HEIGHT_OF_DISTANCE",)
        facts_of = [
            evidence(
                "middle half of the camera heights, against the distance to what was photographed",
                spread / distance[0],
                f"cameras, z; {distance[1]}",
            )
        ]
    return [
        finding(
            "cameras-at-one-height",
            "note",
            "Almost every photograph was taken from the same height.",
            "Tops and undersides are seen at a slant or not at all, so they can come out holed or"
            " blurred.",
            facts_of,
            ["two-heights"],
            [c.key for c in f.cameras],
            check=check,
            guesses=guessed,
        )
    ]


def _jumps(f: Facts, pairs: list) -> tuple[list, list[dict], tuple[str, ...]]:
    """The pairs of neighbours that share too little, the evidence and the guessed limits."""
    jumps = []
    if f.points is not None:
        seen = {c.key: in_picture(c, f.points) for c in f.cameras}
        for a, b in pairs:
            if not (seen[a.key].any() or seen[b.key].any()):
                continue
            share = float((seen[a.key] & seen[b.key]).sum() / max(seen[a.key].sum(), 1))
            if share < limit.SHARED_POINTS_MIN:
                jumps.append((a.key, b.key))
        guessed = ("SHARED_POINTS_MIN",)
        facts_of = [
            estimate(
                "pairs of neighbours that share under"
                f" {limit.SHARED_POINTS_MIN:.0%} of the sparse points in view",
                len(jumps),
                "a guessed least share of shared points",
                "cameras.json, poses and points",
                f"of {len(pairs)}",
            )
        ]
    else:
        distance = _distance(f)
        for a, b in pairs:
            turn = np.degrees(np.arccos(np.clip(a.rotation[:, 2] @ b.rotation[:, 2], -1, 1)))
            step = float(np.linalg.norm(a.position - b.position))
            if turn > limit.STEP_TURN_DEG or (
                distance and step > limit.STEP_OF_DISTANCE * distance[0]
            ):
                jumps.append((a.key, b.key))
        guessed = ("STEP_TURN_DEG", "STEP_OF_DISTANCE")
        facts_of = [
            estimate(
                "steps between neighbours that are large in angle or distance",
                len(jumps),
                "guessed limits of a step's turn and length",
                "camera poses in capture order",
                f"of {len(pairs)}",
            )
        ]
    return jumps, facts_of, guessed


def viewpoint_jumps(f: Facts) -> list[dict]:
    """Only where the photographs were matched by their order: with every pair tried, a step
    between neighbours says nothing of what was matched."""
    f.cannot(
        "which photographs are weakly tied into the model",
        "the pass does not keep which photographs see the same points",
    )
    matching = block(block(f.sheet, "sfm"), "matching")
    if matching.get("strategy") not in limit.ORDERED_MATCHING:
        return []
    position = {k: i for i, k in enumerate(f.given)}
    pairs = [
        (a, b)
        for a, b in zip(f.cameras, f.cameras[1:], strict=False)
        if a.run_id == b.run_id and position.get(b.key, -9) - position.get(a.key, 9) == 1
    ]
    if not pairs:
        return []
    jumps, facts_of, guessed = _jumps(f, pairs)
    if not jumps:
        return []
    for a, b in jumps[:5]:
        facts_of.append(evidence("jump", f"{a[1]} to {b[1]}", "capture order"))
    return [
        finding(
            "large-steps",
            "note",
            "The view jumps between some neighbouring photographs.",
            "The photographs were matched by their order, so where the next picture shares little"
            " with the one before, the two may not have been tried against anything alike.",
            facts_of,
            ["smaller-steps"],
            _ordered(f, {k for pair in jumps for k in pair}),
            check=("large steps between neighbours", len(jumps), "fall", "pairs"),
            guesses=guessed,
        )
    ]


def around_a_subject(f: Facts) -> bool:
    return bool(f.looked and f.looked[1] >= limit.INWARD_SHARE)


def open_ring(f: Facts) -> list[dict]:
    if not around_a_subject(f) or not _upright(f):
        return []
    spot, share = f.looked
    angle = np.array(
        [np.arctan2(*(c.position - spot)[1::-1]) for c in f.cameras]
    )  # fmt: skip
    ordered = np.sort(np.degrees(angle))
    gap = float(np.max(np.diff(np.append(ordered, ordered[0] + 360))))
    if not limit.RING_GAP_DEG < gap <= 180:
        return []
    return [
        finding(
            "walk-around-not-closed",
            "note",
            f"The walk around the subject leaves about {round(gap)} degrees of the circle out.",
            "The side no camera stood on is seen at a slant or not at all.",
            [
                evidence("largest arc without a camera", round(gap), "camera poses", "degrees"),
                evidence("cameras that look at one spot", share, "camera poses", "share"),
            ],
            ["close-loop"],
            check=("largest arc without a camera", round(gap), "fall", "degrees"),
            guesses=("INWARD_SHARE", "INWARD_ANGLE_DEG", "RING_GAP_DEG"),
        )
    ]


def forward_walk(f: Facts) -> list[dict]:
    if len(f.cameras) < 8:
        return []
    forward = _forward(f)
    steps = np.diff(np.array([c.position for c in f.cameras]), axis=0)
    length = np.linalg.norm(steps, axis=1)
    moved = length > 0
    if moved.sum() < 4:
        return []
    along = np.abs((steps[moved] * forward[:-1][moved]).sum(axis=1) / length[moved])
    turn = np.degrees(np.arccos(np.clip((forward[1:] * forward[:-1]).sum(axis=1), -1, 1)))
    if np.median(along) <= limit.FORWARD_COSINE or np.median(turn) >= limit.FORWARD_TURN_DEG:
        return []
    return [
        finding(
            "forward-walk",
            "note",
            "The camera mostly moved straight ahead, looking where it went.",
            "Things ahead move little in the picture from one step to the next, so their depth is"
            " poorly told.",
            [
                evidence("cosine of step against view, median", float(np.median(along)), "cameras"),
                evidence(
                    "turn between neighbours, median", float(np.median(turn)), "cameras", "deg"
                ),
            ],
            ["step-sideways"],
            [c.key for c in f.cameras],
            check=("cosine of step against view, median", float(np.median(along)), "fall", ""),
            guesses=("FORWARD_COSINE", "FORWARD_TURN_DEG"),
        )
    ]


def parallel_views(f: Facts) -> list[dict]:
    focal = block(f.sheet, "focal") or block(block(f.sheet, "sfm"), "focal")
    if focal.get("state") != "undetermined":
        return []
    _, _, do, why = advice.words("tilt")
    return [
        finding(
            "focal-length-undetermined",
            "weakens",
            "The photographs could not tell the lens's focal length.",
            why,
            [
                evidence("focal state", focal["state"], "datasheet.focal.state"),
                evidence("views parallel", focal.get("parallel_views"), "datasheet.focal"),
                evidence("the product's advice", do, "recon.advice"),
            ],
            ["tilt-round"],
            check=("focal state", focal["state"], "become determined", ""),
        )
    ]


def focal_lengths(f: Facts) -> list[dict]:
    out = []
    focal = block(f.sheet, "focal") or block(block(f.sheet, "sfm"), "focal")
    solved, prior = focal.get("pixels"), focal.get("prior_pixels")
    if focal.get("state") == "determined" and solved and prior:
        off = solved / prior - 1
        if abs(off) > limit.FOCAL_OFF_PRIOR:
            out.append(
                finding(
                    "focal-length-off-prior",
                    "note",
                    "The solved focal length is far from the one the files state.",
                    "A wrong lens setting, a crop or a housing port can cause it, and so can a"
                    " capture that told the focal length badly.",
                    [
                        evidence("solved", solved, "datasheet.focal.pixels", "px"),
                        evidence("stated", prior, "datasheet.focal.prior_pixels", "px"),
                    ],
                    ["tilt-round"],
                    check=("solved focal length against the stated, difference", off, "fall", ""),
                    guesses=("FOCAL_OFF_PRIOR",),
                )
            )
    cameras = block(f.sheet, "sfm").get("cameras") or []
    if len(cameras) > 1:
        out.append(
            finding(
                "several-lenses",
                "note",
                f"The capture holds {len(cameras)} camera or lens settings.",
                "Each lens is solved from its own photographs; one with few of them is solved"
                " poorly.",
                [
                    evidence(
                        str(c.get("camera") or "unnamed camera"),
                        c.get("images"),
                        "datasheet.sfm.cameras",
                        f"photographs at {c.get('focal_mm')} mm",
                    )
                    for c in cameras
                ],
                ["smaller-steps"],
                check=(
                    "photographs of the least used lens",
                    min((c.get("images") or 0 for c in cameras), default=0),
                    "rise",
                    "photographs",
                ),
            )
        )
    return out


def _covered(f: Facts) -> tuple[float, list[Key]] | None:
    if not f.covered:
        return None
    median = float(np.median(list(f.covered.values())))
    return median, _ordered(f, [k for k, v in f.covered.items() if v < limit.COVERED_FAIR])


def _missing_surface(f: Facts) -> tuple[float, str] | None:
    """The covered share that says whether surface is missing: of the whole picture, or round a
    subject of the subject alone."""
    if around_a_subject(f):
        if f.subject_covered is None:
            return None
        return f.subject_covered, "coach.subject_covered: inside the hull of the central rays' hits"
    found = _covered(f)
    return (found[0], f.covered_source) if found else None


def _openness(f: Facts) -> list[dict]:
    if not f.openness:
        return []
    o, source = f.openness, f.openness_source
    return [
        evidence("open boundaries", o["boundary_loops"], source, "loops"),
        evidence(
            "length of all open boundaries", o["boundary_length_of_diagonal"], source, "diagonals"
        ),
        evidence("area in large pieces", o["area_share_in_large_pieces"], source, "share"),
    ]


def too_few_photographs(f: Facts) -> list[dict]:
    """Both halves: surface is missing, and the surface there is, is thinly seen. Either alone
    has other causes."""
    v, missing = f.views, _missing_surface(f)
    if not v or not missing:
        return []
    under = v["share_seen_by_fewer_than"]
    share = under[str(limit.FEW_VIEWS)]
    covered, covered_source = missing
    if share <= limit.FEW_VIEWS_SHARE or covered >= limit.COVERED_FAIR:
        return []
    median, source = v["median_views"], f.views_source
    facts_of = [
        evidence("photographs given", f.given_count, "datasheet.registration.photos"),
        evidence("share with surface, median", covered, covered_source),
        *_openness(f),
        evidence("cameras that see a point of the surface, median", median, source),
    ]
    facts_of += [
        evidence(f"thinly seen: surface seen by fewer than {n}", part, source, "share")
        for n, part in under.items()
    ]
    if 0 < median < limit.TARGET_VIEWS:
        facts_of.append(
            estimate(
                "photographs to add, at least",
                math.ceil(f.given_count * (limit.TARGET_VIEWS / median - 1)),
                f"a guessed target of {limit.TARGET_VIEWS} views per point",
                "photographs given and median views",
            )
        )
    inward = around_a_subject(f)
    title = "Too few photographs for the size of the place."
    if inward:
        title = "Parts of the subject are in too few photographs."
    return [
        finding(
            "too-few-photographs",
            "weakens",
            title,
            "Surface is missing, and much of the surface that did come out is in too few"
            " photographs to be placed surely. Where the mesh has a hole nothing is counted, so"
            " the real shortage is larger.",
            facts_of,
            ["smaller-steps", "two-heights"],
            f.given,
            {"frame": "model", "positions": f.thin_places} if f.thin_places else None,
            check=(f"share of the surface seen by fewer than {limit.FEW_VIEWS}", share, "fall", ""),
            guesses=("FEW_VIEWS_SHARE", "COVERED_FAIR"),
        )
    ]


def coverage(f: Facts) -> list[dict]:
    found = _covered(f)
    if not found:
        return []
    inward = around_a_subject(f)
    if inward and f.subject_covered is None:
        f.cannot(
            "coverage of the subject",
            "the cameras circle one spot and the subject could not be told from the background",
        )
        return []
    median, source = _missing_surface(f)
    if median >= limit.COVERED_FAIR:
        return []
    thin = found[1]
    facts_of = [evidence("share with surface, median", median, source)]
    if not inward:
        least = min(f.covered, key=lambda k: (f.covered[k], k))
        facts_of += [
            evidence("lowest share", f.covered[least], source, f"({least[1]})"),
            estimate(
                "photographs with much of the picture empty",
                len(thin),
                f"a guessed least share of {limit.COVERED_FAIR:.0%}",
                source,
                f"of {len(f.covered)}",
            ),
        ]
    facts_of += _openness(f)
    track = block(f.sheet, "sfm").get("mean_track_length")
    if track is not None:
        said = "datasheet.sfm.mean_track_length"
        facts_of.append(evidence("photographs that saw a sparse point, mean", track, said))
    actions = ["smaller-steps", "two-heights", "dense-full-size"]
    if f.phone:
        actions = ["smaller-steps", "add-dense", "dense-full-size"]
    title = "Large parts of what the photographs show have no surface in the model."
    because = (
        "A dense mesh fails where few photographs see a spot from places apart, and on blank,"
        " glossy or dark surfaces; sky and far background also count."
    )
    guesses = ("COVERED_FAIR",)
    if inward:
        title = "The subject itself has holes."
        guesses += ("SUBJECT_HITS_KEPT", "INWARD_SHARE")
    return [
        finding(
            "thin-coverage",
            "weakens",
            title,
            because,
            facts_of,
            actions,
            thin,
            check=("share with surface, median", median, "rise", ""),
            guesses=guesses,
        )
    ]


def blank_surfaces(f: Facts) -> list[dict]:
    """A hypothesis, never a measurement: holes that blur and exposure do not explain. A measured
    capture cause suppresses it (`SUPPRESSED_BY`)."""
    found = _covered(f)
    if not found or found[0] >= limit.COVERED_FAIR or around_a_subject(f) or not f.measures:
        return []
    median = photo_reason.medians(f.measures.values())
    spoilt = sum(
        1
        for m in f.measures.values()
        if (told := photo_reason.reason(m, median, None, None)) and told[0] in _BAD
    )
    share_spoilt = spoilt / len(f.measures)
    off = ""
    if f.surface:
        far = 1 - f.surface["within_of_scene_size"][f"{limit.FAR_OF_SCENE:g}"]
        if far > limit.FAR_SHARE_MAX:
            off = (
                f" It does not explain all of it: {far:.0%} of the sparse points, which lie on"
                " textured spots, are off the mesh too."
            )
    if share_spoilt >= limit.BAD_PHOTOS_SHARE:
        return []
    return [
        finding(
            "blank-or-glossy-surfaces",
            "note",
            "Blank or glossy surfaces are a likely cause of holes (a hypothesis, not measured).",
            "Inferred: the mesh leaves much uncovered while the photographs are mostly sharp, well"
            " exposed and placed. To confirm, lay a picture of the mesh beside its photograph and"
            " see whether the holes fall on plain walls, screens or polished surfaces." + off,
            [
                evidence("share with surface, median", found[0], f.covered_source),
                evidence("textured share, median", median.get("textured_share"), f.measures_source),
                evidence("blurred or clipped photographs", spoilt, f.measures_source),
            ],
            ["add-texture", "even-light"],
            check=("share with surface, median", found[0], "rise", ""),
            guesses=("COVERED_FAIR", "BAD_PHOTOS_SHARE", "FAR_SHARE_MAX"),
            kind="hypothesis",
        )
    ]


def preview_gaps(f: Facts) -> list[dict]:
    """No finding: the gap list is the live preview's, and what it marked is not this pass's. Its
    counts are stated, with what could be checked against this pass's mesh."""
    if not f.gaps:
        return []
    words = advice.place_words()
    counts = {
        k: n
        for k, n in advice.gap_counts(f.gaps).items()
        if k in words and k != "pose_disagreement"
    }
    marked = sum(counts.values())
    if not marked:
        return []
    listed = [
        g
        for g in f.gaps.get("gaps") or []
        if (g.get("status") or {}).get("state") != "closed" and g["kind"] in counts
    ]
    checked = [g for g in listed if g["id"] in f.filled]
    filled = sum(f.filled[g["id"]] for g in checked)
    f.cannot(
        "the places the live preview marked to shoot again",
        f"the live preview marked {_count(marked, 'place')}; {len(checked)} could be checked"
        f" against this pass's mesh and {filled} {'has' if filled == 1 else 'have'} surface now."
        " A full pass keeps no gap list of its own.",
    )
    return []


def surface_disagreement(f: Facts) -> list[dict]:
    s = f.surface
    if not s:
        return []
    within = s["within_of_scene_size"][f"{limit.FAR_OF_SCENE:g}"]
    hidden = (s.get("hidden") or {}).get("share")
    far = 1 - within
    if far <= limit.FAR_SHARE_MAX and (hidden is None or hidden <= limit.HIDDEN_SHARE_MAX):
        return []
    facts_of = [
        evidence(
            f"sparse points over {limit.FAR_OF_SCENE:.0%} of the scene's size from the mesh",
            far,
            f"{f.surface_source}.within_of_scene_size",
            "share",
        )
    ]
    if hidden is not None:
        facts_of.append(
            evidence("points the mesh hides", hidden, f"{f.surface_source}.hidden.share", "share")
        )
    return [
        finding(
            "mesh-misses-points",
            "weakens",
            "Part of what the photographs located is not on the mesh.",
            "A sparse point far from the mesh is either a hole in the mesh or a wrong point of the"
            " camera step; this figure does not tell which.",
            facts_of,
            ["smaller-steps", "dense-full-size"],
            where={"frame": "model", "positions": f.far_places} if f.far_places else None,
            check=(
                (
                    f"share of sparse points over {limit.FAR_OF_SCENE:.0%} off the mesh",
                    far,
                    "fall",
                    "",
                )
                if far > limit.FAR_SHARE_MAX
                else ("share of sparse points the mesh hides", hidden, "fall", "")
            ),
            guesses=("FAR_SHARE_MAX", "HIDDEN_SHARE_MAX"),
        )
    ]


def size(f: Facts) -> list[dict]:
    said = block(f.sheet, "scale")
    state = said.get("state")
    if not state:
        f.cannot("the model's size", "the datasheet states no scale")
        return []
    facts_of = [
        evidence("scale state", state, "datasheet.scale.state"),
        evidence("statement", said.get("statement"), "datasheet.scale.statement"),
    ]
    check = ("scale state", state, "become metric, checked by a known distance", "")
    if state == "arbitrary":
        return [
            finding(
                "size-unknown",
                "limit",
                "The model has no size: nothing in it can be measured.",
                "Photographs alone give shape up to an unknown factor.",
                facts_of,
                ["set-distance", "print-markers"],
                check=check,
            )
        ]
    if state == "metric-from-priors":
        return [
            finding(
                "size-not-checked",
                "limit",
                "The size comes from the phone's own tracking and nothing has checked it.",
                "Tracking can drift, and no known distance is in the model to show by how much.",
                facts_of,
                ["set-distance"],
                check=check,
            )
        ]
    return []


def cost(f: Facts) -> list[dict]:
    stages = (f.cost or {}).get("stages")
    total = (f.cost or {}).get("total_seconds")
    if not stages or not total:
        f.cannot("cost", "no scorecard with cost figures: the Studio's files hold no times")
        return []
    f.cannot("peak memory against the node's allowance", "the allowance is in no file read here")
    longest = max(stages, key=lambda s: s.get("seconds") or 0)
    share = (longest.get("seconds") or 0) / total
    if share < limit.DOMINANT_STEP:
        return []
    return [
        finding(
            "one-step-dominates-time",
            "note",
            f"One step, {longest['stage']}, took most of the pass's time.",
            "A change that shortens another step saves little.",
            [
                evidence("seconds", longest["seconds"], "scorecard.cost.stages", "s"),
                evidence("share of all steps", share, "scorecard.cost"),
                evidence("peak memory", longest.get("peak_memory_gb"), "scorecard.cost", "GB"),
            ],
            ["fewer-products"],
            check=("seconds of the longest step", longest["seconds"], "fall", "s"),
            guesses=("DOMINANT_STEP",),
        )
    ]


RULES = (
    missing_photographs,
    left_out,
    pieces,
    guarded,
    weak_matching,
    covered_lens,
    veiled_photographs,
    bad_photographs,
    too_few_photographs,
    one_height,
    viewpoint_jumps,
    open_ring,
    forward_walk,
    parallel_views,
    focal_lengths,
    coverage,
    blank_surfaces,
    preview_gaps,
    surface_disagreement,
    size,
    cost,
)


def _possible(f: Facts) -> set[str]:
    """The actions that have nothing left to change in this pass."""
    done = set()
    if any(m.name == "mesh_dense.glb" for m in f.meshes):
        done.add("add-dense")
    dense = block(block(block(f.sheet, "provenance"), "working"), "mesh_dense")
    if dense.get("resolution_level") == 0:
        done.add("dense-full-size")
    if block(f.sheet, "sfm").get("sift") == "thorough":
        done.add("thorough-features")
    return done


def _explains(cause: dict) -> bool:
    if cause["kind"] != "measured":
        return False
    return cause["id"] not in _LOST or any(e["what"] == _STRETCH_SAID for e in cause["evidence"])


def _unsuppressed(f: Facts, found: list[dict]) -> list[dict]:
    """Without the hypotheses a measured finding already explains."""
    present = {x["id"]: x for x in found}
    kept = []
    for x in found:
        table = SUPPRESSED_BY.get(x["id"], {}) if x["kind"] == "hypothesis" else {}
        causes = [
            said for cause, said in table.items() if cause in present and _explains(present[cause])
        ]
        if causes:
            f.cannot(
                "blank or glossy surfaces as a cause of holes",
                f"not separable from {' and '.join(causes)} on this pass",
            )
        else:
            kept.append(x)
    return kept


def find(f: Facts) -> list[dict]:
    """Every finding, the worst first, then by how many photographs it concerns."""
    found = _unsuppressed(f, [x for rule in RULES for x in rule(f)])
    done = _possible(f)
    for x in found:
        x["plan"] = [a for a in x["plan"] if a not in done]
    return sorted(
        found,
        key=lambda x: (
            SEVERITIES.index(x["severity"]),
            -(len(x["photographs"]) + x["more"]),
            x["id"],
        ),
    )
