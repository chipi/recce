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
from scipy.stats import spearmanr

from recon import advice, photo_reason
from recon.coach import exposure, lens
from recon.coach import thresholds as limit
from recon.coach.facts import Facts, Key, block
from recon.project import library
from recon.ruler.gauges import in_picture

MAX_LISTED = 50
SEVERITIES = limit.SEVERITIES
# A hypothesis is not raised beside a measured cause of the same evidence; the words say which.
# For the two of a lost stretch, only where the lost photographs form one.
SUPPRESSED_BY = {
    # Dim light lifts dark areas of itself; only a smudge's own evidence stands beside it.
    "grey-dark-parts": {"shot-in-dim-light": "dim light"},
    "blank-or-glossy-surfaces": {
        "too-few-photographs": "too few views of the surface",
        "large-steps": "large steps between photographs",
        "cameras-at-one-height": "cameras at one height",
        "photographs-not-placed": "a lost stretch",
        "photographs-not-confirmed": "a lost stretch",
    },
}
_LOST = ("photographs-not-placed", "photographs-not-confirmed")
# What a capture-wide cause plausibly explains. A judgement written into the coach, not measured
# on a pass: a re-shoot in better light, three runs against three, would test it. In the order
# the causes' actions lead the plan.
EXPLAINS = {
    "shot-in-dim-light": (
        "blurred-photographs",
        "photographs-not-placed",
        "photographs-not-confirmed",
        "grey-dark-parts",
        "thin-coverage",
        "mesh-misses-points",
    ),
    "shutter-too-slow": (
        "blurred-photographs",
        "photographs-not-placed",
        "photographs-not-confirmed",
        "thin-coverage",
        "mesh-misses-points",
    ),
}
# Explained only on a set held by hand: elsewhere thin surface has other causes first.
_HAND_HELD_ONLY = ("thin-coverage", "mesh-misses-points")
# Words of a reason that a smeared or dim photograph gives.
_SOFT_REASONS = ("match", "blur", "track")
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
    share: float,
    said: dict[str, str] | None = None,
) -> dict:
    """`check` is (what, its value now, "fall", "rise" or "become ...", unit): the number that
    should change if the actions work. `guesses` names the guessed thresholds the finding rests
    on. `share` is the part of the photographs, or of the surface, it concerns, for the plan's
    order; `said` words an action with this set's numbers."""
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
        "share": round(min(max(float(share), 0.0), 1.0), 4),
    } | ({"said": said} if said else {})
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
                share=share,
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
            share=share,
            guesses=("NOT_PLACED_BLOCKS",),
        )
    ]


def left_out(f: Facts) -> list[dict]:
    omitted = [
        o
        for o in block(f.sheet, "inputs").get("omitted") or []
        if o.get("reason") not in library.CHOSEN_REASONS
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
            share=len(omitted) / max(f.given_count, 1),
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
            share=1.0,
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
            share=n / max(f.given_count, 1),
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
    side = sfm.get("image_long_side")
    size = f" in pictures {side} px on the long side" if side else ""
    facts_of = [
        evidence("mean track length", track, "datasheet.sfm.mean_track_length", "photographs"),
        evidence("points per photograph", round(each), "datasheet.sfm.points / images", "points"),
        evidence(f"reprojection error{size}", error, "datasheet.sfm.reprojection_px", "px"),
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
            share=1.0,
            guesses=("TRACK_LENGTH_MIN", "POINTS_PER_PHOTO_MIN", "REPROJECTION_MAX_PX"),
        )
    ]


_BAD = {
    "blurred": (
        "blurred-photographs",
        "look soft or blurred",
        ["move-slower", "leave-out-bad"],
    ),
    "dark": ("dark-photographs", "are mostly black", ["even-light", "leave-out-bad"]),
    "bright": ("blown-photographs", "are mostly blown out", ["even-light", "leave-out-bad"]),
}


def soft_causes(f: Facts, keys: list[Key]) -> list[dict]:
    """What each soft photograph most likely is, as far as the figures tell."""
    said: dict[str, list[str]] = collections.defaultdict(list)
    for key in keys:
        ratio = (f.lens.get(key) or {}).get("edge_directions")
        blurred = f.smear.get(key)
        if ratio is not None and ratio < limit.MOTION_RATIO:
            why = "movement: edges are smeared in one direction"
        elif blurred and blurred["working"] > limit.SMEAR_PX:
            why = "movement: the poses and the shutter time give a smear (an estimate)"
        elif key in f.lifted:
            why = "lifted dark parts: dim light, glare, a smudge or a pale scene"
        else:
            why = "cannot tell focus, slight movement or a smudge apart"
        said[why].append(key[1])
    return [
        evidence(f"most likely {why}", ", ".join(names[:10]), "coach.lens and coach.exposure")
        | {"guessed_cause": True}
        for why, names in said.items()
    ]


def _smudged(f: Facts, runs: list[list[Key]]) -> list[str]:
    """Stretches in which the same part of the frame is lifted in every photograph while the
    camera turns to look at something else: what stays with the frame is the lens's."""
    usual = np.median([m["cells"] for m in f.lens.values()], axis=0)
    cameras = {c.key: c for c in f.cameras}
    found = []
    for s in runs:
        lifted = np.array([np.array(f.lens[k]["cells"]) - usual > limit.VEIL_LEVELS for k in s])
        views = [cameras[k].rotation[:, 2] for k in s if k in cameras]
        if len(views) < 2 or not lifted.all(axis=0).any():
            continue
        turned = np.degrees(np.arccos(np.clip(np.min(np.array(views) @ np.array(views).T), -1, 1)))
        if turned > limit.SMUDGE_TURN_DEG:
            found.append(f"{s[0][1]} to {s[-1][1]}")
    return found


def _lamp(f: Facts, keys: list[Key]) -> list[str]:
    cameras = {c.key: c for c in f.cameras}
    found = []
    for k in keys:
        clipped = (f.measures.get(k) or {}).get("clipped_bright") or 0
        camera = cameras.get(k)
        if clipped < limit.LAMP_CLIPPED:
            continue
        if camera is not None and _upright(f):
            pitch = np.degrees(np.arcsin(np.clip(camera.rotation[2, 2], -1, 1)))
            if pitch < limit.LAMP_PITCH_DEG:
                continue
        found.append(k[1])
    return found


def _candidate(name: str, favoured: bool | None, why: str, source: str) -> dict:
    said = "cannot be tested" if favoured is None else "favoured" if favoured else "not favoured"
    return evidence(f"cause: {name}", f"{said}: {why}", source)


def _causes(f: Facts, keys: list[Key], runs: list[list[Key]]) -> tuple[list[dict], bool, bool]:
    """Each possible cause with what favours it; whether a smudge and a lamp are favoured."""
    seen = [k for k in keys if k in f.rendered_dark]
    pale = sum(
        photograph - mesh <= limit.PALE_WITHIN
        for photograph, mesh in (f.rendered_dark[k] for k in seen)
    )
    testable = len(seen) >= len(keys) / 2
    light = _set_ev(f)
    lamp = _lamp(f, keys)
    # A surface that is itself light would look so from every direction.
    smudged = [] if testable and pale > len(seen) / 2 else _smudged(f, runs)
    facts_of = [
        _candidate(
            "a pale scene with nothing dark in it",
            pale > len(seen) / 2 if testable else None,
            f"on the same pixels the mesh's own colours are as light from {pale} of {len(seen)}"
            " of these places"
            if testable
            else f"the mesh shows enough surface from only {len(seen)} of these places",
            "coach: mesh colours against the photograph",
        ),
        _candidate(
            "dim light and a high ISO",
            None if light is None else light < limit.DIM_EV,
            "no ISO or aperture in the files"
            if light is None
            else f"exposure value {light:.1f} at ISO 100",
            "coach.exposure",
        ),
        _candidate(
            "a lamp or window in or near the frame",
            bool(lamp),
            f"{len(lamp)} of them hold a clipped bright part, looking level or up",
            "datasheet.sfm.measures and camera pitch",
        ),
        _candidate(
            "a smudged lens",
            bool(smudged),
            "the same part of the frame stays lifted while the camera turns elsewhere: "
            + (", ".join(smudged) if smudged else "not seen"),
            "coach.lens",
        ),
        _candidate(
            "haze in the air or the water between camera and subject",
            None,
            "nothing kept here tells it from the others",
            "not measured",
        ),
    ]
    return facts_of, bool(smudged), bool(lamp)


def grey_dark_parts(f: Facts) -> list[dict]:
    """A measured lift of the dark end; what causes it is a hypothesis."""
    runs = stretches(f, f.lifted)
    if not runs:
        return []
    keys = [k for s in runs for k in s]
    usual = float(np.median([m["dark_end"] for m in f.lens.values()]))
    there = float(np.median([f.lens[k]["dark_end"] for k in keys]))
    facts_of = [
        estimate(
            "photographs with lifted dark parts, in stretches",
            len(keys),
            "guessed limits of a lifted dark end",
            "coach.lens",
        ),
        evidence("darkest twentieth, these (median)", there, "coach.lens", "grey of 255"),
        evidence("darkest twentieth, the whole set (median)", usual, "coach.lens", "grey of 255"),
    ]
    facts_of += [evidence("stretch", f"{s[0][1]} to {s[-1][1]}", "capture order") for s in runs[:5]]
    causes, smudged, lamp = _causes(f, keys, runs)
    share = len(keys) / max(f.given_count, 1)
    return [
        finding(
            "grey-dark-parts",
            "note",
            "The dark parts of these photographs are grey.",
            "A hypothesis about the cause: several things lift the dark end of a picture, and"
            " each is weighed below. A veil over only part of the frame is not found.",
            facts_of + causes,
            (["wipe-lens"] if smudged else []) + (["even-light"] if lamp else []),
            keys,
            check=("photographs with lifted dark parts", len(keys), "fall", "photographs"),
            guesses=(
                "VEIL_RATIO",
                "VEIL_LEVELS",
                "SMUDGE_TURN_DEG",
                "PALE_WITHIN",
                "LAMP_CLIPPED",
                "LAMP_PITCH_DEG",
            ),
            kind="hypothesis",
            share=share,
        )
    ]


def _set_ev(f: Facts) -> float | None:
    values = [v for t in f.taken.values() if (v := exposure.ev100(t)) is not None]
    return float(np.median(values)) if values else None


def _of(f: Facts, name: str) -> list[float]:
    return [t[name] for t in f.taken.values() if t.get(name)]


def _shutter(seconds: float) -> str:
    return f"{seconds:g} s" if seconds >= 1 else f"1/{round(1 / seconds)} s"


def _camera_facts(f: Facts) -> list[dict]:
    out = []
    if times := _of(f, "seconds"):
        source = "images.json or EXIF"
        out.append(evidence("shutter time, median", _shutter(float(np.median(times))), source))
        out.append(
            evidence(
                "shutter time, range", f"{_shutter(min(times))} to {_shutter(max(times))}", source
            )
        )
    if isos := _of(f, "iso"):
        out.append(evidence("ISO, median", float(np.median(isos)), "EXIF"))
        out.append(evidence("ISO, range", f"{min(isos):g} to {max(isos):g}", "EXIF"))
    return out


def _handheld(f: Facts) -> tuple[list[Key], int]:
    """Photographs open longer than 1 / (35 mm focal length), and how many could be judged."""
    judged = {k: t for k, t in f.taken.items() if t.get("seconds") and t.get("f35")}
    slow = [k for k, t in judged.items() if t["seconds"] * t["f35"] > limit.HANDHELD_SLACK]
    return _ordered(f, slow), len(judged)


def _rank_correlation(a: list[float], b: list[float]) -> float | None:
    if len(a) < limit.SMEAR_LEAST or len(set(a)) < 2 or len(set(b)) < 2:
        return None
    return round(float(spearmanr(a, b).statistic), 3)


def _validation(f: Facts) -> tuple[float | None, list[dict]]:
    """Does the estimate follow what is measured in the photographs? The rank correlation with
    softness, and who is in the tenth with the largest smear."""
    facts_of = []
    main = None
    for name, source, of in (
        ("edge width (soft edges)", "coach.lens.edge_sharpness", "edge_sharpness"),
        ("sharpness of the whole picture", f.measures_source, "sharpness"),
        ("one direction of edges softer", "coach.lens.edge_directions", "edge_directions"),
    ):
        values = f.measures if of == "sharpness" else f.lens
        keys = [k for k in f.smear if (values.get(k) or {}).get(of) is not None]
        rho = _rank_correlation(
            [f.smear[k]["working"] for k in keys], [-values[k][of] for k in keys]
        )
        if rho is None:
            continue
        main = rho if of == "edge_sharpness" else main
        facts_of.append(evidence(f"rank correlation of expected smear with {name}", rho, source))
    ordered = sorted(f.smear, key=lambda k: (-f.smear[k]["working"], k))
    top = ordered[: max(1, round(len(ordered) / 10))]
    median = photo_reason.medians(f.measures.values()) if f.measures else {}
    soft = [
        k
        for k in f.measures
        if (told := photo_reason.reason(f.measures[k], median, None, None)) and told[0] == "blurred"
    ]
    facts_of.append(
        evidence(
            "photographs called blurred, among the tenth with the largest smear",
            f"{sum(k in top for k in soft)} of {len(soft)}",
            "recon.photo_reason",
        )
    )
    facts_of.append(
        evidence(
            f"photographs {'not confirmed' if f.phone else 'not placed'}, among that tenth",
            f"{sum(k in top for k in f.missing)} of {f.missing_count}"
            + ("" if f.phone else " (one with no pose has no estimate)"),
            "datasheet.registration",
        )
    )
    if f.moved_between_runs:
        facts_of.append(
            evidence(
                "photographs that moved between runs, among that tenth",
                f"{sum(k[1] in f.moved_between_runs for k in top)} of {len(f.moved_between_runs)}",
                "scorecard.repeatability",
            )
        )
    return main, facts_of


def _capture_actions(f: Facts) -> list[str]:
    if f.phone:
        return ["move-slower", "more-light"]
    return ["faster-shutter", "more-light", "move-slower", "wider-lens"]


def _said(f: Facts) -> dict[str, str]:
    """The actions in this set's numbers."""
    out = {}
    times, isos = _of(f, "seconds"), _of(f, "iso")
    if not times:
        return out
    seconds = float(np.median(times))
    if f.smear:
        focal = float(np.median([m["focal_working_px"] for m in f.smear.values()]))
        degrees = np.degrees(limit.SMEAR_PX / (focal * seconds))
        out["move-slower"] = (
            f"Stop for each photograph; or at {_shutter(seconds)} turn no faster than about"
            f" {degrees:.0f} degrees per second (estimate, for under {limit.SMEAR_PX:g} px of"
            " smear)."
        )
    if isos and seconds > limit.FAST_SHUTTER_S:
        needed = float(np.median(isos)) * seconds / limit.FAST_SHUTTER_S
        out["faster-shutter"] = (
            "Where the camera allows it, use shutter priority at"
            f" {_shutter(limit.FAST_SHUTTER_S)} or faster; in this light that needs about ISO"
            f" {round(needed, -2):.0f} (estimate)."
        )
    return out


def slow_shutter(f: Facts) -> list[dict]:
    """The expected smear where poses and times give one; else the handheld rule alone."""
    slow, judged = _handheld(f)
    if len(f.smear) < limit.SMEAR_LEAST:
        if not judged or len(slow) / judged < limit.SMEAR_SHARE:
            return []
        return [
            finding(
                "slower-than-handheld",
                "note",
                "The shutter was slower than the handheld rule for this lens.",
                "A camera held by hand is rarely still enough for longer than one over its 35 mm"
                " focal length. A tripod or stabilisation makes the rule too strict, and nothing"
                " here says whether either was used.",
                [
                    evidence(
                        "photographs over the rule", len(slow), "coach.exposure", f"of {judged}"
                    ),
                    *_camera_facts(f),
                ],
                _capture_actions(f),
                slow,
                check=("photographs over the handheld rule", len(slow), "fall", "photographs"),
                guesses=("HANDHELD_SLACK", "SMEAR_SHARE", "SMEAR_LEAST"),
                share=len(slow) / max(f.given_count, 1),
                said=_said(f),
            )
        ]
    working = {k: m["working"] for k, m in f.smear.items()}
    lower = _lower_smear(f)
    over = _ordered(f, [k for k, v in lower.items() if v > limit.SMEAR_PX])
    share = len(over) / len(lower)
    if share < limit.SMEAR_SHARE:
        return []
    heavy = sum(v > limit.SMEAR_HEAVY_PX for v in lower.values())
    rho, checks = _validation(f)
    tracks = rho is not None and rho >= limit.TRACKS_SOFTNESS
    severity = _smear_severity(f, share, heavy / len(lower), tracks)
    facts_of = [*_distribution(f, working, lower), *_camera_facts(f)]
    if judged:
        facts_of.append(
            evidence(
                "photographs over the handheld rule", len(slow), "coach.exposure", f"of {judged}"
            )
        )
    facts_of += checks
    facts_of += [
        evidence("consecutive stretch over the limit", f"{s[0][1]} to {s[-1][1]}", "capture order")
        for s in sorted(stretches(f, over), key=lambda s: -len(s))[:5]
    ]
    if not block(block(f.sheet, "provenance"), "working").get("long_side"):
        stated = "the pass states none: the full size is used"
        facts_of.append(evidence("working size", stated, "datasheet.provenance.working"))
    seconds = float(np.median(_of(f, "seconds")))
    return [
        finding(
            "shutter-too-slow",
            severity,
            "The shutter was too slow for how the camera was moving.",
            _smear_because(rho, tracks, severity),
            facts_of,
            _capture_actions(f),
            over,
            check=(
                f"median shutter time; photographs over {limit.SMEAR_HEAVY_PX:g} px of expected"
                " smear (lower estimate)",
                f"{_shutter(seconds)}; {heavy} of {len(lower)}",
                "become shorter; fall",
                "",
            ),
            guesses=(
                "SMEAR_PX",
                "SMEAR_SHARE",
                "SMEAR_HEAVY_PX",
                "SMEAR_MANY",
                "SMEAR_BLOCKS_SHARE",
                "RATE_GAP_S",
                "TRACKS_SOFTNESS",
            ),
            kind="estimate",
            share=share,
            said=_said(f),
        )
    ]


def _lower_smear(f: Facts) -> dict[Key, float]:
    """The smaller of the two estimates of each photograph: every count that bears on severity
    uses it. The sum of turning and travel is the bound."""
    return {
        k: m["working"] if m["followed"] is None else min(m["working"], m["followed"])
        for k, m in f.smear.items()
    }


def _smear_severity(f: Facts, share: float, heavy: float, tracks: bool) -> str:
    """The shutter times and poses are measured, so many photographs over the limit weaken the
    result whether or not the product's blur measure follows: it misses much smear."""
    light = _set_ev(f)
    if light is not None and light < limit.DIM_EV and heavy > limit.SMEAR_BLOCKS_SHARE:
        return "blocks"
    return "weakens" if share > limit.SMEAR_MANY or tracks else "note"


def _distribution(f: Facts, working: dict, lower: dict) -> list[dict]:
    basis = "poses and capture times of the neighbouring photographs and the shutter time"
    low = f"{basis}; the lower of the two figures"
    px, heavy = limit.SMEAR_PX, limit.SMEAR_HEAVY_PX
    of = f"of {len(lower)} with an estimate"
    worst = max(lower, key=lambda k: (lower[k], k))
    bound = max(working, key=lambda k: (working[k], k))
    counts = (
        (f"photographs under {px:g} px of expected smear", sum(v <= px for v in lower.values())),
        (f"photographs from {px:g} to {heavy:g} px", sum(px < v <= heavy for v in lower.values())),
        (f"photographs over {heavy:g} px", sum(v > heavy for v in lower.values())),
    )
    out = [estimate(what, n, low, "coach.exposure", of) for what, n in counts]
    sizes = (
        ("expected smear at the working size, median", np.median(list(lower.values())), low, ""),
        ("expected smear at the working size, worst", lower[worst], low, f" ({worst[1]})"),
        ("upper bound (turn and travel added), median", np.median(list(working.values())), basis,
         ""),
        ("upper bound, worst", working[bound], basis, f" ({bound[1]})"),
        ("expected smear at full size, upper bound, median",
         np.median([m["full"] for m in f.smear.values()]), basis, ""),
    )  # fmt: skip
    out += [
        estimate(what, float(value), how, "coach.exposure", f"px{named}")
        for what, value, how, named in sizes
    ]
    turn = float(np.median([m["turn_deg_s"] for m in f.smear.values()]))
    return [*out, estimate("turning rate, median", turn, basis, "coach.exposure", "deg/s")]


def _smear_because(rho: float | None, tracks: bool, severity: str) -> str:
    because = (
        "Expected smear is the focal length in pixels times the movement while the shutter was"
        " open, taken as steady between one photograph and the next: a camera held still for the"
        " shot smears less. Turning and travel partly cancel when circling a subject, so the"
        " counts use the figure with the turn following the subject, and their sum is the bound."
    )
    if tracks:
        return because
    if rho is None:
        return because + " Nothing measured in the photographs was there to check it against."
    because += " On this set it follows the softness measured in the photographs only weakly"
    if severity == "note":
        return because + ", so treat it as a lead and not as evidence."
    return because + ", which does not lower it: that measure misses much smear."


def light_line(f: Facts) -> dict | None:
    """For a set held by hand in dim light: the shutter it had and the one it needed."""
    light, times = _set_ev(f), _of(f, "seconds")
    if not (f.phone and f.smear and times and light is not None and light < limit.DIM_EV):
        return None
    median = float(np.median(list(_lower_smear(f).values())))
    if median <= limit.SMEAR_PX:
        return None
    seconds = float(np.median(times))
    return {
        "text": f"At this light your camera used {_shutter(seconds)}; to keep the smear under"
        f" {limit.SMEAR_PX:g} px at the way you moved, it needed"
        f" {_shutter(seconds * limit.SMEAR_PX / median)}.",
        "estimate": True,
        "basis": "the median of the lower smear estimate, which grows with the shutter time",
    }


def dim_light(f: Facts) -> list[dict]:
    values = {k: v for k, t in f.taken.items() if (v := exposure.ev100(t)) is not None}
    if not values:
        if f.taken:
            f.cannot("how much light there was", "no ISO or aperture in the files")
        return []
    median = float(np.median(list(values.values())))
    if median >= limit.DIM_EV:
        return []
    dim = _ordered(f, [k for k, v in values.items() if v < limit.DIM_EV])
    share = len(dim) / len(values)
    facts_of = [
        evidence("exposure value at ISO 100, median", median, "EXIF: aperture, shutter, ISO", "EV"),
        evidence(
            "exposure value, range",
            f"{min(values.values()):.1f} to {max(values.values()):.1f}",
            "EXIF",
            "EV",
        ),
        *_camera_facts(f),
    ]
    return [
        finding(
            "shot-in-dim-light",
            "limit" if share >= limit.DIM_SHARE else "note",
            "Shot in dim light.",
            "The camera answers little light with a slow shutter and a high ISO: movement smears,"
            " and noise smoothing softens detail and lifts dark areas.",
            facts_of,
            ["more-light"] if f.phone else ["more-light", "faster-shutter"],
            dim,
            check=("median exposure value at ISO 100", median, "rise", "EV"),
            guesses=("DIM_EV", "DIM_SHARE"),
            share=share,
            said=_said(f),
        )
    ]


def exposure_jumps(f: Facts) -> list[dict]:
    order = [(k, exposure.ev100(f.taken.get(k) or {})) for k in f.given]
    pairs = [
        (a, b, abs(x - y))
        for (a, x), (b, y) in itertools.pairwise(order)
        if x is not None and y is not None and a[0] == b[0]
    ]
    jumps = [(a, b, d) for a, b, d in pairs if d > limit.EXPOSURE_JUMP_EV]
    large = any(round(d, 2) >= limit.EXPOSURE_JUMP_LARGE_EV for *_, d in jumps)
    if not jumps or (len(jumps) < limit.EXPOSURE_JUMP_SHARE * len(pairs) and not large):
        return []
    keys = _ordered(f, {k for a, b, _ in jumps for k in (a, b)})
    facts_of = [
        estimate(
            "neighbouring pairs whose exposure differs by more than a guessed limit",
            len(jumps),
            f"a guessed limit of {limit.EXPOSURE_JUMP_EV:g} stop",
            "EXIF: aperture, shutter, ISO",
            f"of {len(pairs)}",
        ),
        evidence("largest difference", max(d for *_, d in jumps), "EXIF", "stops"),
    ]
    return [
        finding(
            "exposure-changes",
            "note",
            "Exposure changes between neighbouring photographs.",
            "The same surface comes out lighter in one than in the next, which can hurt matching"
            " and shows as patches in the texture. White balance is not compared: the files state"
            " no value for it.",
            facts_of,
            ["lock-exposure"],
            keys,
            check=("neighbouring pairs with a jump in exposure", len(jumps), "fall", "pairs"),
            guesses=("EXPOSURE_JUMP_EV", "EXPOSURE_JUMP_SHARE", "EXPOSURE_JUMP_LARGE_EV"),
            share=len(keys) / max(f.given_count, 1),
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
            share=len(keys) / max(f.given_count, 1),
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
                + (("MOTION_RATIO", "SMEAR_PX") if cause == "blurred" else ()),
                share=len(keys) / max(f.given_count, 1),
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
    # Fired on 3 of the 4 real sets checked on 2026-12-29, each time truly and on a normal way to
    # shoot, so it is not among the findings the Studio shows by default.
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
            share=1.0,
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
            share=len({k for pair in jumps for k in pair}) / max(f.given_count, 1),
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
            share=gap / 360,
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
            share=1.0,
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
            share=1.0,
        )
    ]


_NAMES = ("camera", "lens", "focal_mm", "body")
# Two solved focal lengths this close are one lens at one setting.
_SAME_FOCAL = 0.03


def _pixel_size(camera: dict) -> tuple[int, ...] | None:
    """The two sides of a solved camera's photographs, the shorter first. A pass that does not
    record them held the principal point in the middle."""
    if camera.get("width") and camera.get("height"):
        return tuple(sorted((camera["width"], camera["height"])))
    model, params = str(camera.get("model")), camera.get("params") or []
    at = 1 if model.startswith(("SIMPLE_", "RADIAL")) else 2
    if len(params) < at + 2:
        return None
    return tuple(sorted(round(2 * c) for c in params[at : at + 2]))


def _same_lens_unnamed(camera: dict, named: dict) -> bool:
    """Whether photographs whose files name nothing solved as `named` did: the same size and
    nearly the same focal length in pixels."""
    if any(camera.get(k) for k in _NAMES) or not any(named.get(k) for k in _NAMES):
        return False
    size = _pixel_size(camera)
    one, other = ((c.get("params") or [None])[0] for c in (camera, named))
    if not size or size != _pixel_size(named) or not one or not other:
        return False
    return abs(one / other - 1) <= _SAME_FOCAL


def _lenses(cameras: list[dict]) -> list[dict]:
    """`datasheet.sfm.cameras` with a camera turned on end counted once: the camera step groups
    photographs by their size once upright, also those of a camera the files do not name."""
    found: dict = {}
    for i, c in enumerate(cameras):
        size = _pixel_size(c)
        same = tuple(c.get(k) for k in _NAMES)
        key = (*same, size) if size else i
        if key in found:
            images = (found[key].get("images") or 0) + (c.get("images") or 0)
            found[key] = found[key] | {"images": images}
        else:
            found[key] = dict(c)
    kept = list(found.values())
    for one in list(kept):
        for other in kept:
            if other is not one and _same_lens_unnamed(one, other):
                other["images"] = (other.get("images") or 0) + (one.get("images") or 0)
                kept.remove(one)
                break
    return kept


def _a_part_of_the_set(cameras: list[dict]) -> bool:
    """Whether the photographs not taken with the most used lens are more than strays."""
    counts = [c.get("images") or 0 for c in cameras]
    others = sum(counts) - max(counts, default=0)
    return others >= limit.LENS_LEAST and others >= limit.LENS_SHARE * sum(counts)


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
                    share=1.0,
                    guesses=("FOCAL_OFF_PRIOR",),
                )
            )
    cameras = _lenses(block(f.sheet, "sfm").get("cameras") or [])
    if _a_part_of_the_set(cameras):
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
                        f"photographs at {c['focal_mm']} mm"
                        if c.get("focal_mm")
                        else "photographs, focal length not stated",
                    )
                    for c in cameras
                ],
                ["smaller-steps"],
                share=min((c.get("images") or 0 for c in cameras), default=0)
                / max(f.given_count, 1),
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
            share=1 - covered,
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
            share=1 - median,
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
            share=1 - found[0],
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
            share=max(far, hidden or 0),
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
                share=1.0,
            )
        ]
    if state == "metric-from-priors":
        title = "The size comes from the phone's own tracking and nothing has checked it."
        because = "Tracking can drift, and no known distance is in the model to show by how much."
        if said.get("gps"):
            title = "The size comes from the GPS in the files and nothing has checked it."
            precise = isinstance(said["gps"], dict) and said["gps"].get("precise")
            good = "The drone's GPS says it is precise" if precise else "GPS is good to metres"
            because = (
                f"{good}, and no known distance is in the model to show how far off the size is."
            )
        return [
            finding(
                "size-not-checked",
                "limit",
                title,
                because,
                facts_of,
                ["set-distance"],
                check=check,
                share=1.0,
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
            share=share,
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
    slow_shutter,
    dim_light,
    exposure_jumps,
    grey_dark_parts,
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
        if "wipe-lens" in x["plan"]:  # the smudge has evidence of its own
            table = {}
        causes = [
            said for cause, said in table.items() if cause in present and _explains(present[cause])
        ]
        if causes:
            f.cannot(
                "why the dark parts of some photographs are grey"
                if x["id"] == "grey-dark-parts"
                else "blank or glossy surfaces as a cause of holes",
                f"not separable from {' and '.join(causes)} on this pass",
            )
        else:
            kept.append(x)
    return kept


def _is_root(f: Facts, x: dict, present: dict) -> bool:
    """Whether a finding is a cause of the whole capture: it concerns much of the set and rests
    on exposure read from the files."""
    if x["id"] == "shutter-too-slow":
        return x["severity"] in ("blocks", "weakens") and x["share"] > limit.SMEAR_MANY
    if x["id"] != "shot-in-dim-light" or x["share"] < limit.ROOT_SHARE:
        return False
    # Dim light that did not smear (a tripod) explains nothing; without an estimate it stands.
    smear = present.get("shutter-too-slow")
    if len(f.smear) < limit.SMEAR_LEAST:
        return True
    return bool(smear and smear["severity"] in ("blocks", "weakens"))


def _explained(f: Facts, x: dict) -> bool:
    if x["id"] in _HAND_HELD_ONLY:
        return f.phone
    if x["id"] in _LOST:
        soft = sum(
            any(word in str(reason).lower() for word in _SOFT_REASONS)
            for reason in f.missing.values()
        )
        return soft > len(f.missing) / 2
    return True


def _causes_first(f: Facts, found: list[dict]) -> list[dict]:
    """The causes, then what they explain, then the rest, each group in the order it had."""
    present = {x["id"]: x for x in found}
    roots = [x for x in found if _is_root(f, x, present)]
    for root in roots:
        root["root"] = True
        root["explains"] = [
            x["id"] for x in found if x["id"] in EXPLAINS[root["id"]] and _explained(f, x)
        ]
        for fid in root["explains"]:
            present[fid].setdefault("likely_consequence_of", []).append(root["id"])
    return sorted(
        found, key=lambda x: (not x.get("root"), "likely_consequence_of" not in x)
    )  # the sort is stable


def find(f: Facts) -> list[dict]:
    """Every finding, the worst first, then by how many photographs it concerns."""
    found = _unsuppressed(f, [x for rule in RULES for x in rule(f)])
    done = _possible(f)
    for x in found:
        x["plan"] = [a for a in x["plan"] if a not in done]
    ordered = sorted(
        found,
        key=lambda x: (
            SEVERITIES.index(x["severity"]),
            -(len(x["photographs"]) + x["more"]),
            x["id"],
        ),
    )
    return _causes_first(f, ordered)
