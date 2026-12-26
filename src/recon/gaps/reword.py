"""A stored gap list in today's words.

`gaps.json` keeps the words it was written with, and a list from before `text.short` existed is
worded again when it is read, from its kind and its numbers. The file is left as it is. A gap whose
kind or numbers cannot be read keeps its stored text.
"""

import re

from recon import gaps as rules
from recon.gaps import words as wording

_HEIGHT = re.compile(r"(\d+(?:\.\d+)?) m above the floor")
_FROM = re.compile(r"(\d+(?:\.\d+)?) m from where (.+?) was taken")


def _place(gap: dict, run_id: str | None) -> dict:
    """The measured facts of an old gap, read back from its evidence and its `where` line."""
    out: dict = {}
    if "extent_m" in gap["evidence"]:
        out["length_m"] = float(gap["evidence"]["extent_m"])
    where = gap["text"].get("where") or ""
    height = _HEIGHT.search(where)
    if height:
        out["height_m"] = float(height[1])
    elif "at floor level" in where:
        out["height_m"] = 0.0
    anchor = _FROM.search(where)
    if anchor:
        out["from"] = {"photo_id": anchor[2], "distance_m": float(anchor[1])}
        if run_id:
            out["from"]["run_id"] = run_id
    if where and not (height or anchor or "height_m" in out):
        raise ValueError(where)
    return out


def _run_of(gap: dict, run_id: str | None) -> str | None:
    """The run of the photograph the old `where` names: the only one of the list, else the only
    one of the gap's own views when that photograph is among them."""
    if run_id:
        return run_id
    evidence = gap.get("evidence") or {}
    anchor = _FROM.search((gap.get("text") or {}).get("where") or "")
    runs = evidence.get("runs") or []
    if anchor and len(runs) == 1 and anchor[2] in (evidence.get("photos") or []):
        return runs[0]
    return None


def _words(gap: dict, run_id: str | None, mode: str) -> tuple[dict, dict]:
    """The new `text` of a gap, and its `place` (empty for a gap without measures)."""
    kind, evidence = gap["kind"], gap["evidence"]
    if kind == "photo_not_joined":
        solver = evidence.get("solver") or {}
        return wording.words(
            "not_used",
            photo_id=evidence["photo"]["id"],
            reason=solver.get("reason_code"),
            mode=mode,
        ), {}
    if kind == "pose_disagreement":
        photos = sorted(evidence["photos"])
        if not photos:
            raise ValueError(kind)
        where = wording.photo_list(photos)
        return wording.words("misplaced", count=len(photos), where=where, mode=mode), {}
    if kind == "thin_angle":
        return wording.words("one_side", mode=mode), {}
    if kind == "few_photos":
        if gap.get("scope") == "reconstruction":
            return wording.words("too_few_in_all", photos=rules.MIN_PHOTOS, mode=mode), {}
        if "observations_per_point" in evidence:
            return wording.words("seen_by_two", mode=mode), {}
        variant = "seen_by_one"
    elif kind == "not_seen":
        verdicts = evidence["edge_verdicts"]
        once = verdicts.get("seen_once", 0) * 2 > sum(verdicts.values())
        variant = "seen_once" if once else "hidden"
    elif kind in ("no_depth", "grazing", "far"):
        variant = kind
    else:
        raise ValueError(kind)
    place = _place(gap, run_id)
    return wording.words(variant, place=place, mode=mode), place


def reworded(doc: dict, mode: str = "phone") -> dict:
    """`doc` with every gap that lacks `text.short` in today's words, for that capture mode."""
    listed = doc.get("gaps") or []
    runs = set(doc.get("runs") or [])
    for gap in listed:
        evidence = gap.get("evidence") or {}
        runs.update(evidence.get("runs") or [])
    # An old `where` names a photograph and not its run: known only when there is one run.
    run_id = next(iter(runs)) if len(runs) == 1 else None
    out = []
    for gap in listed:
        if not (gap.get("text") or {}).get("short"):
            try:
                text, place = _words(gap, _run_of(gap, run_id), mode)
                gap = {**gap, "text": text, **({"place": place} if place else {})}
            except (KeyError, TypeError, ValueError, AttributeError):
                pass
        out.append(gap)
    return {**doc, "gaps": out}
