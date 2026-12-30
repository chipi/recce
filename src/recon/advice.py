"""Advice for the next capture, from what the preview found (plan-products-and-nodes, step 2).

The gap list says where each spot needs another look; this says what to change about the whole
capture, ranked, in the terms of the capture's kind: a phone walk, a drone flight, a diver with a
camera in a housing, or a handheld camera. It reads only what the Studio already has: the preview
snapshot (each photograph's place, verdict and reason) and the gap document (gaps shown and the
counts left out). The same advice serves the Studio's card, the phone's end-of-run screen and,
machine-read, a robot's planner.
"""

from __future__ import annotations

import re
import statistics

KINDS = ("phone", "drone", "diver", "camera")

# A run of at least this many consecutive photographs that matched nothing is reported as one.
MIN_RUN = 3
# The middle half of the camera heights within this: the capture stayed at one height.
ONE_HEIGHT_IQR_M = 0.3

# The next capture of each kind, in a title: "3 things to do differently on your next dive".
_NEXT = {"phone": "walk", "drone": "flight", "diver": "dive", "camera": "shoot"}

# finding -> kind -> (short, title, do, why). `short` is the line for a narrow strip; `title` says
# what to do; `do` how; `why` what goes wrong in the result otherwise. A kind a finding says
# nothing to is left out of it.
_TILT_WHY = "Shot straight on only, heights and depths can come out badly wrong."

_WORDS = {
    # A full pass could not tell the focal length: the photographs all look the same way.
    "tilt": {
        kind: (short, title, do, _TILT_WHY)
        for kind, short, title, do in (
            (
                "phone",
                "Tilt the camera, add a round",
                "Tilt the camera: add a round at 20 to 30 degrees",
                "Go round once more with the camera tilted 20 to 30 degrees from before.",
            ),
            (
                "drone",
                "Fly a pass with the camera tilted",
                "Fly an oblique pass: camera tilted 20 to 30 degrees",
                "Fly the area once more with the camera tilted 20 to 30 degrees.",
            ),
            (
                "diver",
                "Add a pass with the camera tilted",
                "Add a pass with the camera tilted 20 to 30 degrees",
                "Swim the subject once more with the camera tilted 20 to 30 degrees from before.",
            ),
            (
                "camera",
                "Tilt the camera, add a round",
                "Tilt the camera: add a round at 20 to 30 degrees",
                "Go round once more with the camera tilted 20 to 30 degrees from before.",
            ),
        )
    },
    "unmatched": {
        "phone": (
            "Walk that stretch again, slowly",
            "Retake {photos}: they fit nowhere",
            "Walk that stretch again slowly, with an edge, an object or a picture in view. Add"
            " light if it was dark.",
            "Blank, dark or blurred shots may add nothing to the model.",
        ),
        "drone": (
            "Fly that stretch again, lower",
            "Retake {photos}: they fit nowhere",
            "Fly that stretch again, slower or lower, so each frame overlaps the next more.",
            "Frames with nothing to tell them apart may add nothing to the model.",
        ),
        "diver": (
            "Swim that stretch again, closer",
            "Retake {photos}: they fit nowhere",
            "Swim that stretch again, slower and closer, strobes on, with detail in every frame.",
            "Open water, darkness and blur may add nothing to the model.",
        ),
        "camera": (
            "Shoot that stretch again, slowly",
            "Retake {photos}: they fit nowhere",
            "Shoot that stretch again in smaller steps, with detail in frame and a faster shutter"
            " against blur.",
            "Blank, dark or blurred shots may add nothing to the model.",
        ),
    },
    "overlap": {
        kind: (
            short,
            "Overlap more: {photos} fit poorly",
            do,
            "Parts that only these photos show can come out wrong.",
        )
        for kind, short, do in (
            (
                "phone",
                "Turn and walk more slowly",
                "Turn and walk slowly, so each photo shows about two thirds of the one before.",
            ),
            (
                "drone",
                "Fly with more overlap",
                "Overlap frames by about 80% along the flight line and 70% between lines.",
            ),
            (
                "diver",
                "Slow your fin kicks",
                "Slow the kicks, so each frame shows about two thirds of the one before.",
            ),
            (
                "camera",
                "Take smaller steps",
                "Take smaller steps, so each photo shows about two thirds of the one before.",
            ),
        )
    },
    "height": {
        kind: (short, title, do, "Tops and undersides will have holes or look blurred.")
        for kind, short, title, do in (
            (
                "phone",
                "Shoot again, lower and higher",
                "Go round again, lower and higher",
                "Walk it again at knee height, and again with the phone above your head, tilted"
                " down.",
            ),
            (
                "drone",
                "Fly again at another height",
                "Fly a second pass at another height",
                "Fly a second pass higher or lower, or ring tall objects with the camera angled.",
            ),
            (
                "diver",
                "Swim again at another depth",
                "Swim a second pass at another depth",
                "Swim a second pass higher or lower along the subject, or circle it.",
            ),
            (
                "camera",
                "Shoot again from another height",
                "Shoot a second round higher or lower",
                "Go round the subject once more, from higher or lower than the first time.",
            ),
        )
    },
    "edges": {
        kind: (short, title, do, "What is hidden there will be a hole in the model.")
        for kind, short, title, do in (
            (
                "phone",
                "Shoot behind things, up close",
                "Look behind things: {places} with a hidden side",
                "Go round to the far side of each and shoot it from within 2 m.",
            ),
            (
                "drone",
                "Fly past the edges of the area",
                "Fly wider: {places} with a hidden side",
                "Fly a line or two past the edges of the area.",
            ),
            (
                "diver",
                "Swim past the subject's edges",
                "Swim round: {places} with a hidden side",
                "Carry each pass past the edges of the subject and round its far side.",
            ),
            (
                "camera",
                "Shoot behind things, up close",
                "Look behind things: {places} with a hidden side",
                "Go round to the far side of each and shoot it from close up.",
            ),
        )
    },
    "far": {
        "phone": (
            "Get closer: within 2 m",
            "Get closer: {places} shot from too far",
            "Move within 2 m of them and take 2 photos of each.",
            "These will look blurred and rough.",
        ),
        "drone": (
            "Fly lower",
            "Fly lower: {places} shot from too high",
            "Fly a second, lower pass over them.",
            "These will look blurred and rough.",
        ),
        "diver": (
            "Get closer to the subject",
            "Swim closer: {places} shot from too far",
            "Swim closer and take 2 frames of each.",
            "Further off, water takes the colour and the detail.",
        ),
        "camera": (
            "Move closer",
            "Get closer: {places} shot from too far",
            "Move closer and take 2 photos of each.",
            "These will look blurred and rough.",
        ),
    },
    "few": {
        kind: (short, title, do, "With one photo only, these can come out wrong.")
        for kind, short, title, do in (
            (
                "phone",
                "Shoot twice, a step apart",
                "Shoot twice: {places} in one photo only",
                "Take a second photo of each, from a step to either side.",
            ),
            (
                "drone",
                "Add a crossing flight line",
                "Fly across: {places} in one photo only",
                "Fly a line across the first ones.",
            ),
            (
                "diver",
                "Make a second pass from the side",
                "Pass again: {places} in one photo only",
                "Pass each a second time, a fin kick to either side.",
            ),
            (
                "camera",
                "Shoot twice, a step apart",
                "Shoot twice: {places} in one photo only",
                "Take a second photo of each, from a step to either side.",
            ),
        )
    },
    # Only a phone and a drone record where each photograph was taken.
    "tracking": {
        "phone": (
            "Hold steady, keep the lens clear",
            "Move steadily: {photos} may be misplaced",
            "Walk that stretch again slowly, with your fingers off the lens.",
            "Edges there can come out doubled or blurred.",
        ),
        "drone": (
            "Wait for GPS lock first",
            "Check GPS lock: {photos} may be misplaced",
            "Check the GPS and IMU lock before the next flight, then fly that stretch again.",
            "Edges there can come out doubled or blurred.",
        ),
    },
}


def _number(photo_id: str) -> int | None:
    m = re.search(r"(\d+)", photo_id)
    return int(m.group(1)) if m else None


def _runs(numbers: list[int]) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    for n in sorted(numbers):
        if out and n == out[-1][1] + 1:
            out[-1] = (out[-1][0], n)
        else:
            out.append((n, n))
    return [r for r in out if r[1] - r[0] + 1 >= MIN_RUN]


def guess_kind(snapshot: dict) -> str:
    """A phone when the photographs carry depth and device poses, else a handheld camera."""
    cams = snapshot.get("cameras") or []
    if any(c.get("placed_by") == "device" and c.get("depth_m") for c in cams):
        return "phone"
    return "camera"


# Each finding: (id, priority, what its title names, evidence), before the kind's words are added.
Finding = tuple[str, int, dict[str, str], dict]


def _count(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def _from_photographs(cams: list[dict], held: list[dict]) -> list[Finding]:
    out: list[Finding] = []
    total = max(len(cams), 1)
    unmatched = [h for h in held if h.get("reason") == "no_pairs_matched"]
    runs = _runs([n for h in unmatched if (n := _number(h["photo_id"])) is not None])
    if runs:
        spans = ", ".join(f"{a} to {b}" for a, b in runs[:5])
        evidence = {"runs": [list(r) for r in runs], "photos": len(unmatched)}
        out.append(("unmatched", 1, {"photos": f"photos {spans}"}, evidence))
    few = sum(1 for h in held if h.get("reason") == "too_few_tracks")
    if few / total > 0.15:
        named = {"photos": f"{few} of {total} photos"}
        out.append(("overlap", 2, named, {"photos": few, "share": round(few / total, 2)}))
    heights = [c["position"]["z"] for c in cams if c.get("position")]
    if len(heights) >= 8:
        q = statistics.quantiles(heights, n=4)
        if q[2] - q[0] < ONE_HEIGHT_IQR_M:
            out.append(("height", 2, {}, {"middle_half_m": round(q[2] - q[0], 2)}))
    return out


def _too_few(gap: dict) -> bool:
    """The gap that says nothing can be judged yet: no place of its own."""
    return gap["kind"] == "few_photos" and gap.get("scope") == "reconstruction"


def gap_counts(gaps: dict) -> dict[str, int]:
    """Open gaps per kind: those shown and those the list left out."""
    counts = {k: int(v) for k, v in (gaps.get("left_out") or {}).items()}
    for g in gaps.get("gaps") or []:
        if (g.get("status") or {}).get("state") != "closed" and not _too_few(g):
            counts[g["kind"]] = counts.get(g["kind"], 0) + 1
    return counts


# Gap kind -> (advice id, priority, at least this many to report)
_GAP_RULES = {
    "not_seen": ("edges", 2, 10),
    "far": ("far", 3, 5),
    "few_photos": ("few", 3, 5),
}


def _from_gaps(counts: dict[str, int], cams: list[dict], held: list[dict]) -> list[Finding]:
    out: list[Finding] = []
    for kind_, (key, priority, least) in _GAP_RULES.items():
        n = counts.get(kind_, 0)
        if n >= least:
            out.append((key, priority, {"places": _count(n, "place", "places")}, {"gaps": n}))
    disagree = sum(1 for h in held if h.get("reason") == "disagrees_with_device")
    if disagree / max(len(cams), 1) > 0.03 or counts.get("pose_disagreement", 0) >= 3:
        named = {"photos": _count(disagree, "photo", "photos")}
        out.append(("tracking", 2, named, {"photos": disagree}))
    return out


# A kind of open place, as it is counted in a sentence; ties are named in this order.
_PLACES = {
    "not_seen": "with a hidden side",
    "few_photos": "in too few photos",
    "far": "shot from too far",
    "grazing": "seen only from the side",
    "no_depth": "shiny or dark",
    "thin_angle": "seen from one side only",
    "pose_disagreement": "where photos may be misplaced",
}
_NAMED = 3


def words(finding: str, kind: str = "camera") -> tuple[str, str, str, str]:
    """(short, title, do, why) as this advice says a finding to a capture of this kind."""
    return _WORDS[finding][kind]


def place_words() -> dict[str, str]:
    """Each kind of open place as it is counted in a sentence, in the order ties are named."""
    return dict(_PLACES)


def _places(counts: dict[str, int]) -> str:
    """How many places remain and of which kinds, the largest first; empty when none does."""
    found = [(counts[k], words) for k, words in _PLACES.items() if counts.get(k)]
    if not found:
        return ""
    total = sum(n for n, _ in found)
    named = [f"{n} {words}" for n, words in sorted(found, key=lambda f: -f[0])[:_NAMED]]
    listed = named[0] if len(named) == 1 else f"{', '.join(named[:-1])} and {named[-1]}"
    still = "place still needs" if total == 1 else "places still need"
    return f"{total} {still} photos: {listed}."


def _placed(cams: list[dict], held: list[dict]) -> str:
    """What the photographs alone say: how many of them the preview placed. It names the preview:
    a full pass solves the cameras again, and its count is shown beside this one."""

    def name(p: dict) -> tuple:
        return p.get("run_id"), p["photo_id"]

    placed = {name(c) for c in cams if c.get("position") or c.get("registered")}
    every = placed | {name(c) for c in cams} | {name(h) for h in held}
    return f"The preview placed {len(placed)} of {len(every)} photos." if every else ""


def _summary(
    items: list[dict],
    kind: str,
    snapshot: dict,
    gaps: dict,
    cams: list[dict],
    held: list[dict],
    passed: bool,
) -> str:
    """What is left to do, and "covered" only for a surface that was measured and has no open
    place, and only while no full pass stands: that one says what is left (recon.next_pass)."""
    counts = gap_counts(gaps)
    measured = bool(snapshot.get("surface"))
    said = []
    if not measured:
        said += ["Coverage was not measured for this capture.", _placed(cams, held)]
    said.append(_places(counts))
    if out := counts.get("photo_not_joined", 0):
        said.append("1 photo is left out." if out == 1 else f"{out} photos are left out.")
    if any(_too_few(g) for g in gaps.get("gaps") or []):
        said.append("Too few photos to say what is missing.")
    if items:
        things = _count(len(items), "thing", "things")
        said.append(f"{things} to do differently on your next {_NEXT[kind]}. Start with the first.")
    nothing = (
        "The preview has no open place."
        if passed
        else "Nothing to change: what you photographed is covered."
    )
    return " ".join(filter(None, said)) or nothing


def _parallel(datasheet: dict | None) -> list[Finding]:
    focal = (datasheet or {}).get("focal")
    if isinstance(focal, dict) and focal.get("state") == "undetermined":
        return [("tilt", 0, {}, {})]
    return []


def advise(
    snapshot: dict,
    gaps: dict,
    kind: str | None = None,
    mode: str | None = None,
    datasheet: dict | None = None,
) -> dict:
    """`kind` is what the person chose, `mode` what the workflow says; without either, a guess
    from the photographs. `datasheet` is the latest full pass's."""
    kind = next((k for k in (kind, mode) if k in KINDS), None) or guess_kind(snapshot)
    cams = [c for c in snapshot.get("cameras") or [] if c.get("photo_id")]
    held = snapshot.get("held") or []
    findings = (
        _parallel(datasheet)
        + _from_photographs(cams, held)
        + _from_gaps(gap_counts(gaps), cams, held)
    )
    items = []
    for key, prio, named, evidence in findings:
        if kind not in _WORDS[key]:
            continue
        short, title, do, why = _WORDS[key][kind]
        items.append(
            {
                "id": key,
                "priority": prio,
                "short": short,
                "title": title.format(**named),
                "do": do,
                "why": why,
                "evidence": evidence,
            }
        )
    items.sort(key=lambda i: i["priority"])
    summary = _summary(items, kind, snapshot, gaps, cams, held, datasheet is not None)
    return {"kind": kind, "summary": summary, "items": items, "photos": len(cams)}
