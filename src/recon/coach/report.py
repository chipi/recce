"""The analysis document and its short readable form."""

from __future__ import annotations

import json
import statistics
from pathlib import Path

from recon.coach import COACH_VERSION, findings, thresholds
from recon.coach.actions import ACTIONS
from recon.coach.facts import Facts, read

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
    if f.covered:
        out["covered_share_median"] = {
            "value": round(statistics.median(f.covered.values()), 4),
            "source": f.covered_source,
        }
    return out


def _headline(found: list[dict]) -> str:
    if not found:
        return "Nothing stands out. See what was not assessed."
    first = found[0]
    do = ACTIONS[first["actions"][0]]["do"] if first["actions"] else ""
    return f"{first['title']} {do}".strip()


def analyse(
    reconstruction: Path, runs_dir: Path | None = None, scorecard: Path | None = None
) -> dict:
    f = read(reconstruction, runs_dir, scorecard)
    found = findings.find(f)
    used = sorted({a for x in found for a in x["actions"]})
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
        # The first finding in one line: the order's choice, not a second judgement.
        "headline": _headline(found),
        "inputs": f.inputs,
        "state": _state(f),
        "findings": found,
        "actions": {a: ACTIONS[a] for a in used},
        "thresholds": thresholds.listed(),
        "not_assessed": unjudged,
    }


def encode(document: dict) -> str:
    return json.dumps(document, indent=2, allow_nan=False) + "\n"


def readable(document: dict) -> str:
    lines = [f"coach {document['coach_version']}: {document['reconstruction']}"]
    lines += [f"First: {document['headline']}", ""]
    lines += [f"  {name}: {s['value']}" for name, s in document["state"].items()]
    if not document["findings"]:
        lines.append("\nNo finding. See what was not assessed.")
    for x in document["findings"]:
        lines.append(f"\n[{x['severity']}] {x['title']}  ({x['id']})")
        lines.append(f"  why: {x['because']}")
        for e in x["evidence"]:
            lines.append(f"  - {e['what']}: {e['value']} {e['unit']}".rstrip())
        if x["photographs"]:
            named = ", ".join(p["photo_id"] for p in x["photographs"][:8])
            total = len(x["photographs"]) + x["more"]
            more = f" and {total - 8} more" if total > 8 else ""
            lines.append(f"  photographs: {named}{more}")
        for a in x["actions"]:
            action = document["actions"][a]
            can = "" if action["recce_can"] else " [Recce cannot do this today]"
            lines.append(f"  do: {action['do']}{can}")
    lines.append("\nNot assessed:")
    lines += [f"  - {n['what']}: {n['why']}" for n in document["not_assessed"]]
    return "\n".join(lines)
