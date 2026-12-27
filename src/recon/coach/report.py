"""The analysis document and its short readable form."""

from __future__ import annotations

import json
import statistics
from pathlib import Path

from recon.coach import COACH_VERSION, findings, thresholds
from recon.coach.facts import Facts, read
from recon.coach.plan import plan
from recon.ruler.load import Runs

# A dozen headline facts, each where the datasheet states it.
_STATE = (
    ("photographs_given", "registration.photos"),
    ("photographs_placed", "registration.registered"),
    ("pieces", "registration.pieces"),
    ("reprojection_px", "sfm.reprojection_px"),
    ("sparse_points", "sfm.points"),
    ("mean_track_length", "sfm.mean_track_length"),
    ("matching_strategy", "sfm.matching.strategy"),
    ("working_long_side", "provenance.working.long_side"),
    ("workflow", "provenance.workflow.id"),
    ("triangles", "mesh.triangles"),
    ("scale_state", "scale.state"),
)


def _state(f: Facts) -> dict:
    out = {}
    for name, path in _STATE:
        value = f.sheet
        for part in path.split("."):
            value = value.get(part) if isinstance(value, dict) else None
        if value is not None:
            # At a phone's poses every photograph stands; the count is what the pictures confirmed.
            if f.phone and name == "photographs_placed":
                name = "photographs_confirmed_by_the_pictures"
            out[name] = {"value": value, "source": f"datasheet.{path}"}
    out["capture"] = {
        "value": "a phone's poses and depth" if f.phone else "photographs alone",
        "source": "datasheet.mesh",
    }
    if f.subject_covered is not None:
        out["subject_covered_share_median"] = {
            "value": round(f.subject_covered, 4),
            "source": "coach.subject_covered",
        }
    if f.covered:
        out["covered_share_median"] = {
            "value": round(statistics.median(f.covered.values()), 4),
            "source": f.covered_source,
        }
    return out


def analyse(
    reconstruction: Path,
    runs_dir: Path | None = None,
    scorecard: Path | None = None,
    runs: Runs | None = None,
) -> dict:
    f = read(reconstruction, runs_dir, scorecard, runs)
    found = findings.find(f)
    seen, unjudged = set(), []
    for entry in f.not_assessed:
        if entry["what"] not in seen:
            seen.add(entry["what"])
            unjudged.append(entry)
    return {
        "coach_version": COACH_VERSION,
        "reconstruction": f.name,
        # The reconstruction's time, not the clock's: the same input gives the same bytes.
        "made_at": f.sheet.get("made_at"),
        "inputs": f.inputs,
        "state": _state(f),
        "plan": plan(found, tuple(findings.EXPLAINS)),
        "findings": found,
        "thresholds": thresholds.listed(),
        "not_assessed": unjudged,
    } | _causes(f, found)


def _causes(f: Facts, found: list[dict]) -> dict:
    out: dict = {}
    if any(x.get("explains") for x in found):
        out["explains_note"] = (
            '"Likely consequence" is a judgement written into the coach, not something measured on'
            " this pass. To test it, shoot again in better light and compare three runs against"
            " three."
        )
    if line := findings.light_line(f):
        out["light_line"] = line
    return out


def encode(document: dict) -> str:
    return json.dumps(document, indent=2, allow_nan=False) + "\n"


# The lines of the plan a person reads first.
LEADING = 3


def _now(check: dict) -> str:
    return (
        f"{check['what']}: {check['now']} {check['unit']}".rstrip() + f", should {check['should']}"
    )


def _told(document: dict) -> list[str]:
    lines: list[str] = []
    if note := document.get("explains_note"):
        lines.append(note)
    under: list[str] = []
    for x in document["findings"]:
        causes = x.get("likely_consequence_of", [])
        if causes and causes != under:
            lines.append(f"\nLikely consequences of {' and '.join(causes)}:")
        under = causes
        guess = ", first guess" if x["rests_on_guess"] else ""
        lines.append(f"\n[{x['severity']}{guess}] {x['title']}  ({x['id']})")
        lines.append(f"  why: {x['because']}")
        for e in x["evidence"]:
            said = f"{e['what']}: {e['value']} {e['unit']}".rstrip()
            if e.get("estimate"):
                lines.append(f"  - estimate: {said} (from {e['basis']})")
            else:
                lines.append(f"  - {said}")
        if x["photographs"]:
            named = ", ".join(p["photo_id"] for p in x["photographs"][:8])
            total = len(x["photographs"]) + x["more"]
            more = f" and {total - 8} more" if total > 8 else ""
            lines.append(f"  photographs: {named}{more}")
        lines.append(f"  plan: {', '.join(x['plan']) or 'nothing to do on this evidence'}")
    return lines


def readable(document: dict) -> str:
    lines = [f"coach {document['coach_version']}: {document['reconstruction']}", ""]
    lines.append(
        "Plan (most harm first: the worst severity answered, then the share of photographs or"
        " surface concerned)"
    )
    for n, action in enumerate(document["plan"][:LEADING], start=1):
        can = "" if action["recce_can"] else " [Recce cannot do this today]"
        harm = ", ".join(f"{c} {v:.2f}" for c, v in action["harm"].items())
        lines.append(f"  {n}. {action['do']}{can} [{harm}]")
        lines.append(f"     check: {_now(action['answers'][0]['check'])}")
    if not document["plan"]:
        lines.append(
            "  Nothing to do differently that the figures show. See what was not assessed."
        )
    elif rest := document["plan"][LEADING:]:
        lines.append(f"  Also: {', '.join(a['id'] for a in rest)}")
    if line := document.get("light_line"):
        lines.append(f"  estimate: {line['text']}")
    lines.append("")
    lines += [f"  {name}: {s['value']}" for name, s in document["state"].items()]
    lines.append("\nWhy (the findings):")
    if not document["findings"]:
        lines.append("\nNo finding. See what was not assessed.")
    lines += _told(document)
    lines.append("\nNot assessed:")
    lines += [f"  - {n['what']}: {n['why']}" for n in document["not_assessed"]]
    return "\n".join(lines)
