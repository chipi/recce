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

_PHRASES = {
    "unmatched": {
        "phone": "Walk that stretch again slowly, keeping something with texture in view (an edge,"
        " an object, a picture); add light if it was dark.",
        "drone": "Fly that stretch again slower or lower, with more overlap between frames.",
        "diver": "Swim that stretch again slower and closer to the subject, strobes on, so each"
        " frame holds texture.",
        "camera": "Shoot that stretch again with smaller steps, keeping texture in frame, and a"
        " faster shutter against blur.",
    },
    "overlap": {
        "phone": "Turn and walk more slowly: each frame should share about two thirds with the"
        " one before.",
        "drone": "Raise the overlap: about 80% along the flight line and 70% between lines.",
        "diver": "Slow the kicks: each frame should share about two thirds with the one before.",
        "camera": "Take smaller steps between shots: about two thirds overlap.",
    },
    "height": {
        "phone": "Walk it again at a second height: once at knee height, once with the phone"
        " above your head, tilted down.",
        "drone": "Fly a second pass at another altitude, or an oblique ring around tall objects.",
        "diver": "Add a pass at another depth along the subject, or a ring around it.",
        "camera": "Shoot a second round from another height.",
    },
    "edges": {
        "phone": "Point the phone past the open edges from within 2 m, so the surface continues.",
        "drone": "Extend the flight past the edges of the area, by a line or two.",
        "diver": "Extend the passes past the edges of the subject.",
        "camera": "Shoot past the open edges, from close enough to see what lies beyond.",
    },
    "far": {
        "phone": "Move closer to parts seen only from afar: within 2 m.",
        "drone": "Fly lower over parts seen only from high up.",
        "diver": "Get closer: water swallows colour and detail within a few metres.",
        "camera": "Move closer to parts seen only from afar.",
    },
    "few": {
        "phone": "Give parts seen once a second look, a step to either side.",
        "drone": "Add a crossing line over parts seen in one line only.",
        "diver": "Pass parts seen once a second time, from the side.",
        "camera": "Shoot parts seen once again, a step to either side.",
    },
    "tracking": {
        "phone": "Move steadily and keep the camera uncovered: the phone's tracking slipped on"
        " some frames.",
        "drone": "Check the GPS and IMU lock before the flight: some positions disagree with the"
        " images.",
        "diver": "",
        "camera": "",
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


# Each finding: (id, priority, title, why, evidence), before the kind's own wording is added.
Finding = tuple[str, int, str, str, dict]


def _from_photographs(cams: list[dict], held: list[dict]) -> list[Finding]:
    out: list[Finding] = []
    total = max(len(cams), 1)
    unmatched = [h for h in held if h.get("reason") == "no_pairs_matched"]
    runs = _runs([n for h in unmatched if (n := _number(h["photo_id"])) is not None])
    if runs:
        spans = ", ".join(f"{a} to {b}" for a, b in runs[:5])
        out.append(("unmatched", 1, f"Photographs {spans} matched nothing",
                    "Blank surfaces, darkness and blur give the matcher nothing to hold; those"
                    " frames add nothing to the model.",
                    {"runs": [list(r) for r in runs], "photos": len(unmatched)}))  # fmt: skip
    few = sum(1 for h in held if h.get("reason") == "too_few_tracks")
    if few / total > 0.15:
        out.append(("overlap", 2, f"{few} of {total} photographs share too little with the others",
                    "A photograph needs several points in common with its neighbours to be"
                    " placed and checked.",
                    {"photos": few, "share": round(few / total, 2)}))  # fmt: skip
    heights = [c["position"]["z"] for c in cams if c.get("position")]
    if len(heights) >= 8:
        q = statistics.quantiles(heights, n=4)
        if q[2] - q[0] < ONE_HEIGHT_IQR_M:
            out.append(("height", 2, "The capture stayed at about one height",
                        "Seen from one height, tops and undersides are missing, and a splat is"
                        " sharp only near where the camera stood.",
                        {"middle_half_m": round(q[2] - q[0], 2)}))  # fmt: skip
    return out


def gap_counts(gaps: dict) -> dict[str, int]:
    """Gaps per kind: those shown and those the list left out."""
    counts = {k: int(v) for k, v in (gaps.get("left_out") or {}).items()}
    for g in gaps.get("gaps") or []:
        counts[g["kind"]] = counts.get(g["kind"], 0) + 1
    return counts


# Gap kind -> (advice id, priority, at least this many to report, title, why)
_GAP_RULES = {
    "not_seen": ("edges", 2, 10, "{n} places where the surface stops",
                 "Nothing looked past those edges from near enough."),
    "far": ("far", 3, 5, "{n} parts seen only from far away",
            "Depth and detail fall off with distance."),
    "few_photos": ("few", 3, 5, "{n} parts seen by one photograph only",
                   "A part seen once cannot be checked."),
}  # fmt: skip


def _from_gaps(counts: dict[str, int], cams: list[dict], held: list[dict]) -> list[Finding]:
    out: list[Finding] = []
    for kind_, (key, priority, least, title, why) in _GAP_RULES.items():
        n = counts.get(kind_, 0)
        if n >= least:
            out.append((key, priority, title.format(n=n), why, {"gaps": n}))
    disagree = sum(1 for h in held if h.get("reason") == "disagrees_with_device")
    if disagree / max(len(cams), 1) > 0.03 or counts.get("pose_disagreement", 0) >= 3:
        out.append(("tracking", 2, f"{disagree} photographs disagree with the device's position",
                    "The device's position and the images do not agree there; those frames are"
                    " held.", {"photos": disagree}))  # fmt: skip
    return out


def advise(snapshot: dict, gaps: dict, kind: str | None = None) -> dict:
    kind = kind if kind in KINDS else guess_kind(snapshot)
    cams = [c for c in snapshot.get("cameras") or [] if c.get("photo_id")]
    held = snapshot.get("held") or []
    counts = gap_counts(gaps)
    findings = _from_photographs(cams, held) + _from_gaps(counts, cams, held)
    items = [
        {"id": key, "priority": prio, "title": title, "do": _PHRASES[key][kind], "why": why,
         "evidence": evidence}
        for key, prio, title, why, evidence in findings
        if _PHRASES[key][kind]
    ]  # fmt: skip
    items.sort(key=lambda i: i["priority"])
    summary = (
        f"{len(items)} things to change in the next {kind} capture; the first matters most."
        if items
        else "Nothing to change: the capture covers what was in view."
    )
    return {"kind": kind, "summary": summary, "items": items, "photos": len(cams)}
