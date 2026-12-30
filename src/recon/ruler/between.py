"""`recon ruler compare`: the range of every summary figure over the runs of a set, and two such
ranges against each other."""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path

import numpy as np

from recon.ruler import RULER_VERSION
from recon.ruler.summary import OF_PAIRS, shown

# A group whose values are this close to one another has no spread: its runs are one sample.
FLAT_WITHIN = 0.001
ONE_SAMPLE = (
    "no spread (the runs of this group are within 0.1% of one another: one sample): no range rule;"
    " the differences are given, and what is large enough to matter is the reader's to say"
)
RULE = (
    "Ranges that do not overlap are what a change looks like. With three runs against three they"
    " also occur in 10% of comparisons of an unchanged system (2 x 3! 3! / 6!): a screen, not a"
    " proof. One run against a range of three falls outside it half the time and decides nothing."
)
NOT_INDEPENDENT = (
    "one figure of the set, made from pairs of its runs, and not one of each run: no range, and"
    " the rule below does not apply"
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


def figures(card: dict) -> tuple[dict[str, float], dict[str, str], dict[str, int]]:
    """The summary as flat figures, `name` or `name[mesh or stage]`, the notes on them, and for
    a figure of a set's pairs how many they are."""
    values, notes, pairs = {}, {}, {}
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
                if "pairs" in figure:
                    pairs[key] = figure["pairs"]
    return values, notes, pairs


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
    """Whether two ranges overlap, and the gap between them over the wider of the two, which has
    a width: a group with none is not held to this rule."""
    gap = max(after["min"] - before["max"], before["min"] - after["max"])
    if gap <= 0:
        return {"overlap": True, "effect": 0.0}
    wider = max(before["max"] - before["min"], after["max"] - after["min"])
    return {"overlap": False, "effect": gap / wider}


def _group(cards: list[dict]) -> dict[str, dict]:
    values: dict[str, list[float]] = {}
    notes: dict[str, set[str]] = {}
    pairs: dict[str, int] = {}
    for card in cards:
        found, said, of = figures(card)
        for name, value in found.items():
            values.setdefault(name, []).append(value)
        for name, note in said.items():
            notes.setdefault(name, set()).add(note)
        for name, count in of.items():
            pairs[name] = max(count, pairs.get(name, 0))
    return {
        name: {"values": v, "notes": sorted(notes.get(name, ())), "pairs": pairs.get(name)}
        for name, v in values.items()
    }


def flat(values: list[float]) -> bool:
    return max(values) - min(values) <= FLAT_WITHIN * max(abs(min(values)), abs(max(values)))


def of_set(group: dict) -> dict:
    """A figure of a set's pairs: the distinct values its scorecards state (one, where they
    repeat the same runs), never a range."""
    return {"values": sorted(set(group.get("values", []))), "pairs": group.get("pairs")}


def apart(before: list[float], after: list[float]) -> dict:
    """What is said of two groups when one has no spread: the difference of the medians."""
    was, now = float(np.median(before)), float(np.median(after))
    return {
        "one_sample": "against one sample" if flat(before) and flat(after) else "against a range",
        "difference": now - was,
        "relative": (now - was) / abs(was) if was else None,
    }


def _row(name: str, groups: list[dict]) -> dict:
    found = [g.get(name, {"values": [], "notes": [], "pairs": None}) for g in groups]
    notes = sorted({note for f in found for note in f["notes"]})
    if len({n for n in notes if n.startswith("node ")}) > 1:
        notes.append("run on different nodes: times do not compare")
    if len({n for n in notes if n.startswith("reference: ")}) > 1:
        notes.append("measured against different references: the figures do not compare")
    row = {"figure": name, "notes": notes}
    labels = ["runs"] if len(groups) == 1 else ["before", "after"]
    if name.startswith(OF_PAIRS):
        row["notes"] = [*notes, NOT_INDEPENDENT]
        return row | {k: of_set(f) for k, f in zip(labels, found, strict=True)}
    values = [f["values"] for f in found]
    row |= {k: spread(v) for k, v in zip(labels, values, strict=True)}
    row["no_spread"] = [k for k, v in zip(labels, values, strict=True) if v and flat(v)]
    if len(groups) == 2 and all(values):
        row |= apart(*values) if row["no_spread"] else against(row["before"], row["after"])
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


def chance(rows: list[dict]) -> str:
    """What an unchanged system shows by chance in a table of this many verdicts."""
    verdicts = sum("overlap" in r for r in rows)
    return (
        f"{verdicts} rows are held to the range rule; at 10% each an unchanged system shows about"
        f" {verdicts / 10:.0f} of them apart by chance. Rows that are one number per group, and"
        " rows of a group with no spread, are not held to it."
    )


def _ranged(at: dict) -> str:
    if "pairs" in at:
        if not at["values"]:
            return "not measured"
        said = ", ".join(f"{v:.4g}" for v in at["values"])
        count = len(at["values"])
        return f"{said} ({count} value{'s' if count > 1 else ''} from {at['pairs']} pairs)"
    if not at["n"]:
        return "not measured"
    return f"{at['min']:.4g} / {at['median']:.4g} / {at['max']:.4g} (n {at['n']})"


def _verdict(row: dict) -> str:
    if "overlap" in row:
        effect = row["effect"]
        said = effect if isinstance(effect, str) else f"{effect:.3g}"
        return f" | {'overlap' if row['overlap'] else 'apart'}, {said}"
    if "one_sample" in row:
        relative = row["relative"]
        of = "" if relative is None else f" ({relative:+.2%})"
        return f" | one sample {row['one_sample']}: difference {row['difference']:+.4g}{of}"
    return ""


def table(found: dict) -> str:
    rows = found["figures"]
    wide = max((len(shown(r["figure"])) for r in rows), default=10)
    two = "before" in (rows or [{}])[0]
    head = "min / median / max" + (": before | after | verdict, effect" if two else "")
    lines = [f"ruler {found['ruler_version']}  {head}"]
    for row in rows:
        if two:
            text = f"{_ranged(row['before'])} | {_ranged(row['after'])}{_verdict(row)}"
        else:
            text = _ranged(row["runs"])
            if row.get("no_spread"):
                text += "  no spread: one sample"
        marks = " *" if row["notes"] else ""
        lines.append(f"  {shown(row['figure']):<{wide}}  {text}{marks}")
    notes = sorted({n for r in rows for n in r["notes"] if not n.startswith("node ")})
    lines += [f"  * {note}" for note in notes]
    if any(r.get("no_spread") for r in rows):
        lines.append(f"  {ONE_SAMPLE}")
    if two:
        lines.append(chance(rows))
    return "\n".join([*lines, found["rule"]])
