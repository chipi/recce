"""Lengths that test a model's size (ADR-0052): between surveyed points its placement did not use,
and between the lengths a person gave, each as the others size it.

Lengths between a few points share their points: they are not independent tests, so no share or
probability is made of them."""

from __future__ import annotations

import itertools
import math
from collections.abc import Mapping, Sequence

import numpy as np

from recon.project import scale
from recon.ruler import bars, control_points

MOST_ROWS = 100  # listed, the longest; the count and the worst are of all


def _between(
    surveyed: Mapping, positions: Mapping, labels: Sequence[str], factor: float
) -> list[dict]:
    """Every pair of `labels`, the longest surveyed first. `factor` is the points' units in one
    unit of the model; `difference` is the model's length less the surveyed one."""
    rows = []
    for a, b in itertools.combinations(sorted(labels), 2):
        survey = float(np.linalg.norm(surveyed[a] - surveyed[b]))
        model = float(factor * np.linalg.norm(positions[a] - positions[b]))
        rows.append(
            {
                "from": a,
                "to": b,
                "model": model,
                "survey": survey,
                "difference": model - survey,
                "a": [float(v) for v in positions[a]],
                "b": [float(v) for v in positions[b]],
            }
        )
    return sorted(rows, key=lambda r: -r["survey"])


def _worst(rows: list[dict]) -> float | None:
    return max((abs(r["difference"]) for r in rows), default=None)


def tested(
    surveyed: Mapping[str, np.ndarray],
    positions: Mapping[str, np.ndarray],
    roles: Mapping[str, str],
    factor: float,
    far: Sequence[str],
) -> dict:
    """The lengths between every two check points with a position: none is left out but by the
    role a person gave it. `without` says, for each point of `far`, what would be left with that
    point set aside, the model placed anew."""
    checks = [n for n, role in roles.items() if role == "check" and n in positions]
    rows = _between(surveyed, positions, checks, factor)
    listed = rows[:MOST_ROWS]
    if rows[MOST_ROWS:]:
        worst = max(rows, key=lambda r: abs(r["difference"]))
        listed += [worst] if worst not in listed else []
    without = {}
    for label in far:
        if roles.get(label) == "check":
            # The placement never used it: only its own lengths go.
            left = [r for r in rows if label not in (r["from"], r["to"])]
            without[label] = {"count": len(left), "worst": _worst(left)}
            continue
        placed = control_points.placed(surveyed, positions, {**roles, label: "aside"})
        if placed["state"] != "placed":
            continue
        rest = [n for n in checks if n != label]
        left = _between(surveyed, positions, rest, placed["fit"].scale)
        without[label] = {"count": len(left), "worst": _worst(left)}
    return {"count": len(rows), "worst": _worst(rows), "rows": listed, "without": without}


def by_the_others(given: Sequence[tuple[float, float, float]]) -> list[dict]:
    """For each length given, as (metres, model units, relative uncertainty): what the others
    make of it, in metres, and whether it disagrees with them, by the bars' rule."""
    estimates = [scale.Estimate(metres / units, relative) for metres, units, relative in given]
    if len(estimates) < 2:
        return [{"others": None, "disagrees": False} for _ in estimates]
    two_disagree = len(estimates) == 2 and not scale.combine(estimates).agree
    out = []
    for i, (own, (_, units, _)) in enumerate(zip(estimates, given, strict=True)):
        rest = scale.combine(estimates[:i] + estimates[i + 1 :])
        sigmas = abs(math.log(rest.factor / own.factor)) / math.hypot(own.relative, rest.relative)
        apart = abs(rest.factor / own.factor - 1)
        out_of_line = (
            len(estimates) > 2 and sigmas > bars._APART_SIGMAS and apart > bars._APART_LEAST
        )
        out.append({"others": rest.factor * units, "disagrees": two_disagree or out_of_line})
    return out
