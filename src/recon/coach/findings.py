"""The findings. Each rule reads `Facts` and gives a finding or nothing.

Severity: `blocks` when part of what was photographed is absent from the model, `weakens` when the
result itself shows damage, `note` for a habit or a risk, and for what is only inferred."""

from __future__ import annotations

import collections
import itertools
import math
import re

import numpy as np

from recon import advice, photo_reason
from recon.coach import lens
from recon.coach import thresholds as limit
from recon.coach.facts import Facts, Key, block
from recon.project import library
from recon.ruler.gauges import in_picture

MAX_LISTED = 50
SEVERITIES = ("blocks", "weakens", "note")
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


def finding(
    fid: str,
    severity: str,
    title: str,
    because: str,
    facts_of: list[dict],
    actions: list[str],
    photographs: list[Key] = (),
    where: dict | None = None,
) -> dict:
    listed = [{"run_id": r, "photo_id": p} for r, p in photographs]
    found = {
        "id": fid,
        "title": title,
        "severity": severity,
        "evidence": facts_of,
        "photographs": listed[:MAX_LISTED],
        "more": max(0, len(listed) - MAX_LISTED),
        "because": because,
        "actions": actions,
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
        facts_of.append(
            evidence("consecutive stretch", f"{s[0][1]} to {s[-1][1]}", "capture order")
        )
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
        )
    ]


_BAD = {
    "blurred": ("blurred-photographs", "look soft or blurred", ["hold-still", "leave-out-bad"]),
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
        evidence("photographs under a veil, in stretches", len(keys), "coach.lens"),
        evidence("darkest twentieth, these (median)", there, "coach.lens", "grey of 255"),
        evidence("darkest twentieth, the whole set (median)", usual, "coach.lens", "grey of 255"),
    ]
    facts_of += [evidence("stretch", f"{s[0][1]} to {s[-1][1]}", "capture order") for s in runs[:5]]
    return [
        finding(
            "veiled-photographs",
            "weakens" if both or share >= limit.BAD_PHOTOS_SHARE else "note",
            f"A haze lies over {len(keys)} photographs: wipe the lens and mind the lamps.",
            "The darkest parts of these pictures are grey, several in a row. A smudged or fogged"
            " lens does that, and so does a bright lamp in or near the frame; the figure cannot"
            " tell which. A veil over only part of the frame is not found.",
            facts_of,
            ["wipe-lens"],
            keys,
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
    facts_of = [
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
            f"Something covers a corner of the lens in {len(keys)} photographs, likely a finger.",
            "A smooth, soft-edged, skin-coloured patch stays in one corner while the scene moves."
            " A skin-coloured thing close to the camera looks the same; a dark strap or glove is"
            " not found.",
            facts_of,
            ["clear-lens", "leave-out-bad"],
            keys,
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
    else:
        distance = _distance(f)
        if not distance:
            f.cannot("the heights of the cameras", "no distance to measure them against")
            return []
        if spread >= limit.ONE_HEIGHT_OF_DISTANCE * distance[0]:
            return []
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
        )
    ]


def viewpoint_jumps(f: Facts) -> list[dict]:
    position = {k: i for i, k in enumerate(f.given)}
    pairs = [
        (a, b)
        for a, b in zip(f.cameras, f.cameras[1:], strict=False)
        if a.run_id == b.run_id and position.get(b.key, -9) - position.get(a.key, 9) == 1
    ]
    if not pairs:
        return []
    jumps, shares = [], []
    if f.points is not None:
        seen = {c.key: in_picture(c, f.points) for c in f.cameras}
        for a, b in pairs:
            if not (seen[a.key].any() or seen[b.key].any()):
                continue
            share = float((seen[a.key] & seen[b.key]).sum() / max(seen[a.key].sum(), 1))
            if share < limit.SHARED_POINTS_MIN:
                jumps.append((a.key, b.key))
                shares.append(share)
        facts_of = [
            evidence(
                "pairs of neighbours that share under"
                f" {limit.SHARED_POINTS_MIN:.0%} of the sparse points in view",
                len(jumps),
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
        facts_of = [
            evidence(
                "steps between neighbours that are large in angle or distance",
                len(jumps),
                "camera poses in capture order",
                f"of {len(pairs)}",
            )
        ]
    if not jumps:
        return []
    for a, b in jumps[:5]:
        facts_of.append(evidence("jump", f"{a[1]} to {b[1]}", "capture order"))
    return [
        finding(
            "large-steps",
            "note",
            f"The view jumps between {_count(len(jumps), 'pair')} of neighbouring photographs.",
            "Where the next picture shares little with the one before, the two are tied only"
            " through other photographs, if any show the same things.",
            facts_of,
            ["smaller-steps"],
            _ordered(f, {k for pair in jumps for k in pair}),
        )
    ]


def looked_at(f: Facts) -> tuple[np.ndarray, float] | None:
    """The spot the camera axes pass closest to, and the share of cameras that look at it."""
    if len(f.cameras) < 8:
        return None
    forward = _forward(f)
    at = np.array([c.position for c in f.cameras])
    across = np.eye(3) - forward[:, :, None] * forward[:, None, :]
    system = across.sum(axis=0)
    if np.linalg.cond(system) > 1e6:
        return None
    spot = np.linalg.solve(system, np.einsum("nij,nj->i", across, at))
    towards = spot - at
    towards /= np.linalg.norm(towards, axis=1, keepdims=True) + 1e-12
    cosine = np.cos(np.radians(limit.INWARD_ANGLE_DEG))
    return spot, float(((towards * forward).sum(axis=1) > cosine).mean())


def around_a_subject(f: Facts) -> bool:
    found = looked_at(f)
    return bool(found and found[1] >= limit.INWARD_SHARE)


def open_ring(f: Facts) -> list[dict]:
    if not around_a_subject(f) or not _upright(f):
        return []
    spot, share = looked_at(f)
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
        )
    ]


def parallel_views(f: Facts) -> list[dict]:
    focal = block(f.sheet, "focal") or block(block(f.sheet, "sfm"), "focal")
    if focal.get("state") != "undetermined":
        return []
    _, _, do, why = advice._WORDS["tilt"]["camera"]  # the product's own words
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
            )
        )
    return out


def _covered(f: Facts) -> tuple[float, list[Key]] | None:
    if not f.covered:
        return None
    median = float(np.median(list(f.covered.values())))
    return median, _ordered(f, [k for k, v in f.covered.items() if v < limit.COVERED_FAIR])


def too_few_photographs(f: Facts) -> list[dict]:
    v = f.views
    if not v:
        return []
    under = v["share_seen_by_fewer_than"]
    share = under[str(limit.FEW_VIEWS)]
    if share <= limit.FEW_VIEWS_SHARE:
        return []
    median = v["median_views"]
    source = f.views_source
    facts_of = [
        evidence("photographs given", f.given_count, "datasheet.registration.photos"),
        evidence("cameras that see a point of the surface, median", median, source),
    ]
    facts_of += [
        evidence(f"surface seen by fewer than {n}", part, source, "share")
        for n, part in under.items()
    ]
    angles = v.get("largest_angle_deg") or {}
    if "median" in angles:
        said = angles["median"]
        facts_of.append(evidence("widest angle between two views, median", said, source, "deg"))
    more = 0
    if 0 < median < limit.TARGET_VIEWS:
        more = math.ceil(f.given_count * (limit.TARGET_VIEWS / median - 1))
        facts_of.append(
            evidence(
                "photographs to add, at least (estimate)",
                more,
                f"given x ({limit.TARGET_VIEWS} / median views - 1); thresholds.target_views",
            )
        )
    inward = around_a_subject(f)
    count = f": about {more} more at least" if more else ""
    because = (
        f"{share:.0%} of the surface that did come out is seen by fewer than {limit.FEW_VIEWS}"
        " photographs, too few to place it surely. Where the mesh has a hole nothing is counted,"
        " so the real shortage is larger. The number assumes that views grow with the number of"
        " photographs taken the same way."
    )
    title = f"Too few photographs for the size of the place{count}."
    if inward:
        title = f"Parts of what is in view are in too few photographs{count}."
        because += " The cameras circle one spot, so some of this can be background."
    return [
        finding(
            "too-few-photographs",
            "note" if inward else "weakens",
            title,
            because,
            facts_of,
            ["more-photographs", "two-heights"],
            f.given,
            {"frame": "model", "positions": f.thin_places} if f.thin_places else None,
        )
    ]


def coverage(f: Facts) -> list[dict]:
    found = _covered(f)
    if not found or found[0] >= limit.COVERED_FAIR:
        return []
    median, thin = found
    inward = around_a_subject(f)
    least = min(f.covered, key=lambda k: (f.covered[k], k))
    track = block(f.sheet, "sfm").get("mean_track_length")
    facts_of = [
        evidence("share of the picture with surface, median", median, f.covered_source),
        evidence("lowest share", f.covered[least], f.covered_source, f"({least[1]})"),
        evidence(
            f"photographs under {limit.COVERED_FAIR:.0%}",
            len(thin),
            f.covered_source,
            f"of {len(f.covered)}",
        ),
        evidence("photographs given", f.given_count, "datasheet.registration.photos"),
    ]
    if track is not None:
        said = "datasheet.sfm.mean_track_length"
        facts_of.append(evidence("photographs that saw a sparse point, mean", track, said))
    actions = ["smaller-steps", "two-heights", "add-texture", "dense-full-size"]
    if f.phone:
        actions = ["shoot-at-gaps", "add-dense", "dense-full-size"]
    if inward:
        title = "Much of what the photographs show has no surface, the background included."
        because = (
            "The cameras circle one spot, so much of each picture is background that may not be"
            " the subject; the figure does not tell the two apart."
        )
    else:
        title = "Large parts of what the photographs show have no surface in the model."
        because = (
            f"The mesh leaves about {1 - median:.0%} of the typical picture empty. A dense mesh"
            " fails where few photographs see a spot from places apart, and on blank, glossy or"
            " dark surfaces; sky and far background also count."
        )
    severity = "note" if inward else "weakens"
    return [finding("thin-coverage", severity, title, because, facts_of, actions, thin)]


def blank_surfaces(f: Facts) -> list[dict]:
    """A hypothesis, never a measurement: holes that blur, exposure and placement do not explain."""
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
    share_missing = f.missing_count / max(f.given_count, 1)
    off = ""
    if f.surface:
        far = 1 - f.surface["within_of_scene_size"][f"{limit.FAR_OF_SCENE:g}"]
        if far > limit.FAR_SHARE_MAX:
            off = (
                f" It does not explain all of it: {far:.0%} of the sparse points, which lie on"
                " textured spots, are off the mesh too."
            )
    if share_spoilt >= limit.BAD_PHOTOS_SHARE or share_missing >= limit.BAD_PHOTOS_SHARE:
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
        )
    ]


def _nearest(f: Facts, gaps: list[dict]) -> set[Key]:
    """The photograph each gap's own words say to start from; the list keeps it nowhere else."""
    found = set()
    for g in gaps:
        said = re.search(r"from where (\S+) was taken", (g.get("text") or {}).get("where") or "")
        runs = (g.get("evidence") or {}).get("runs") or []
        if said:
            found |= {(run, said[1]) for run in runs} & set(f.given)
    return found


def gap_places(f: Facts) -> list[dict]:
    """One finding for the live preview's open places, less those the finished mesh fills; its
    counts are the advice's."""
    if not f.gaps:
        return []
    counts = {
        k: n
        for k, n in advice.gap_counts(f.gaps).items()
        if k in advice._PLACES and k != "pose_disagreement" and n
    }
    if not counts:
        return []
    listed = [
        g
        for g in f.gaps.get("gaps") or []
        if (g.get("status") or {}).get("state") != "closed"
        and g.get("scope") != "reconstruction"
        and g["kind"] in counts
    ]
    closed = [g for g in listed if f.filled.get(g["id"])]
    checked = sum(g["id"] in f.filled for g in listed)
    before = sum(counts.values())
    for g in closed:
        counts[g["kind"]] -= 1
    after = sum(counts.values())
    if not after:
        return []
    mine = [g for g in listed if not f.filled.get(g["id"])]
    facts_of = [
        evidence("open places in the preview", before, "gaps.gaps and gaps.left_out"),
        evidence("of the listed ones, checked against the finished mesh", checked, "mesh"),
        evidence("closed by the full pass", len(closed), "mesh"),
        evidence("still open or not checked", after, "gaps"),
    ]
    facts_of += [
        evidence(f"places {advice._PLACES[kind]}", n, "gaps") for kind, n in counts.items() if n
    ]
    for g in mine[:5]:
        text = g.get("text") or {}
        said = f"{text.get('where', '')}: {text.get('instruction', '')}".strip(": ")
        facts_of.append(evidence("place", said, f"gaps.{g['id']}.text"))
    major = any((g.get("severity") or {}).get("level") == "major" for g in mine)
    same_frame = block(f.gaps, "frame").get("name") == block(f.sheet, "frame").get("name")
    centres = [g["region"]["centre"] for g in mine if g.get("region")]
    where = (
        {"frame": block(f.gaps, "frame").get("name"), "positions": centres}
        if same_frame and centres
        else None
    )
    return [
        finding(
            "preview-gaps",
            "weakens" if major else "note",
            f"The live preview, not this pass, marked {_count(before, 'place')} to shoot again;"
            f" the finished mesh was checked at {checked} and has surface at {len(closed)}.",
            "These were judged on the preview's rough surface. Only the places the preview kept"
            f" a position for could be checked against the finished mesh ({checked} of {before});"
            " the others may well be filled too.",
            facts_of,
            ["shoot-at-gaps"],
            _ordered(f, _nearest(f, mine)),
            where,
        )
    ]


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
    if state == "arbitrary":
        return [
            finding(
                "size-unknown",
                "weakens",
                "The model has no size: nothing in it can be measured.",
                "Photographs alone give shape up to an unknown factor.",
                facts_of,
                ["set-distance", "print-markers"],
            )
        ]
    if state == "metric-from-priors":
        return [
            finding(
                "size-not-checked",
                "note",
                "The size comes from the phone's own tracking and nothing has checked it.",
                "Tracking can drift, and no known distance is in the model to show by how much.",
                facts_of,
                ["set-distance"],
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
    gap_places,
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
    if not f.gaps:
        done.add("shoot-at-gaps")
    return done


def find(f: Facts) -> list[dict]:
    """Every finding, the worst first, then by how many photographs it concerns."""
    found = [x for rule in RULES for x in rule(f)]
    done = _possible(f)
    for x in found:
        x["actions"] = [a for a in x["actions"] if a not in done]
    return sorted(
        found,
        key=lambda x: (
            SEVERITIES.index(x["severity"]),
            -(len(x["photographs"]) + x["more"]),
            x["id"],
        ),
    )
