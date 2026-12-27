"""`recon ruler compare`: the range of every summary figure over the runs of a set, and two such
ranges against each other."""

from __future__ import annotations

import json
import math
from collections.abc import Sequence
from pathlib import Path

import numpy as np

from recon.ruler import RULER_VERSION
from recon.ruler.summary import OF_PAIRS

RULE = (
    "Ranges that do not overlap are what a change looks like. With three runs against three they"
    " also occur in 10% of comparisons of an unchanged system (2 x 3! 3! / 6!): a screen, not a"
    " proof. One run against a range of three falls outside it half the time and decides nothing."
)
NOT_INDEPENDENT = (
    "made from pairs of runs: the values of one group share pairs, so the ranges are not to be"
    " held against each other"
)


def read(path: Path) -> dict:
    if path.is_dir():
        path = path / "scorecard.json"
    card = json.loads(path.read_bytes())
    version = card.get("ruler_version") if isinstance(card, dict) else None
    if version != RULER_VERSION:
        raise ValueError(
            f"{path.parent.name}/{path.name} is of ruler version {version}, and this ruler"
            f" ({RULER_VERSION}) compares only its own: measure that reconstruction again"
        )
    return card


def figures(card: dict) -> tuple[dict[str, float], dict[str, str]]:
    """The summary as flat figures, `name` or `name[mesh or stage]`, and the notes on them."""
    values, notes = {}, {}
    for name, figure in card["summary"].items():
        if "per_mesh" in figure:
            parts = {f"{name}[{k}]": v for k, v in figure["per_mesh"].items()}
        elif "per_stage" in figure:
            parts = {f"{name}[{k}]": v["seconds"] for k, v in figure["per_stage"].items()}
            for stage, at in figure["per_stage"].items():
                notes[f"{name}[{stage}]"] = f"node {at['node']}"
        else:
            parts = {name: figure.get("value")}
        for key, value in parts.items():
            if isinstance(value, int | float):
                values[key] = float(value)
                if "note" in figure:
                    notes[key] = figure["note"]
    return values, notes


def spread(values: list[float]) -> dict:
    if not values:
        return {"n": 0}
    return {
        "min": min(values),
        "median": float(np.median(values)),
        "max": max(values),
        "n": len(values),
    }


def against(before: dict, after: dict) -> dict:
    """Whether two ranges overlap, and the gap between them over the wider of the two."""
    gap = max(after["min"] - before["max"], before["min"] - after["max"])
    if gap <= 0:
        return {"overlap": True, "effect": 0.0}
    wider = max(before["max"] - before["min"], after["max"] - after["min"])
    return {"overlap": False, "effect": gap / wider if wider > 0 else math.inf}


def _group(cards: list[dict]) -> dict[str, dict]:
    values: dict[str, list[float]] = {}
    notes: dict[str, set[str]] = {}
    for card in cards:
        found, said = figures(card)
        for name, value in found.items():
            values.setdefault(name, []).append(value)
        for name, note in said.items():
            notes.setdefault(name, set()).add(note)
    return {
        name: {"range": spread(v), "notes": sorted(notes.get(name, ()))}
        for name, v in values.items()
    }


def _row(name: str, groups: list[dict]) -> dict:
    found = [g.get(name, {"range": {"n": 0}, "notes": []}) for g in groups]
    notes = sorted({note for f in found for note in f["notes"]})
    if len({n for n in notes if n.startswith("node ")}) > 1:
        notes.append("run on different nodes: times do not compare")
    row = {"figure": name, "notes": notes}
    if len(groups) == 1:
        return row | {"runs": found[0]["range"]}
    before, after = found[0]["range"], found[1]["range"]
    row |= {"before": before, "after": after}
    if name.startswith(OF_PAIRS):
        row["notes"] = [*notes, NOT_INDEPENDENT]
    elif before["n"] and after["n"]:
        verdict = against(before, after)
        row |= verdict
        if math.isinf(verdict["effect"]):
            row["effect"] = "inf"
    return row


def between(*groups: Sequence[Path]) -> dict:
    """One group of scorecards: its range table. Two, before and after: both against each
    other."""
    read_groups = [_group([read(p) for p in group]) for group in groups]
    names = list(dict.fromkeys(n for g in read_groups for n in g))
    return {
        "ruler_version": RULER_VERSION,
        "rule": RULE,
        "scorecards": [len(g) for g in groups],
        "figures": [_row(name, read_groups) for name in names],
    }


def _ranged(at: dict) -> str:
    if not at["n"]:
        return "not measured"
    return f"{at['min']:.4g} / {at['median']:.4g} / {at['max']:.4g} (n {at['n']})"


def table(found: dict) -> str:
    rows = found["figures"]
    wide = max((len(r["figure"]) for r in rows), default=10)
    head = "min / median / max" + (
        ": before | after | overlap, effect" if "before" in (rows or [{}])[0] else ""
    )
    lines = [f"ruler {found['ruler_version']}  {head}"]
    for row in rows:
        if "runs" in row:
            text = _ranged(row["runs"])
        else:
            text = f"{_ranged(row['before'])} | {_ranged(row['after'])}"
            if "overlap" in row:
                effect = row["effect"]
                said = effect if isinstance(effect, str) else f"{effect:.3g}"
                text += f" | {'overlap' if row['overlap'] else 'apart'}, {said}"
        marks = "".join(" *" for _ in row["notes"][:1])
        lines.append(f"  {row['figure']:<{wide}}  {text}{marks}")
    notes = sorted({n for r in rows for n in r["notes"] if not n.startswith("node ")})
    lines += [f"  * {note}" for note in notes]
    return "\n".join([*lines, found["rule"]])
