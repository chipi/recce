"""One plan from the findings: each action once, with what it answers and, for each of those, the
number that should change if it works.

The design system asks this of the coach (RC-05 §7.6): "**A plan** made only of actions from the
engine's own menu" and "**How you will know it worked**: the number that should change." """

from __future__ import annotations

from recon.coach.actions import ACTIONS
from recon.coach.thresholds import SEVERITIES

# At equal rank, what the person shoots before what Recce computes.
_KINDS = ("capture", "processing", "reference")


def harm(found: list[dict]) -> dict[str, float]:
    """For each severity class, the sum of the shares of the photographs, or of the surface, that
    these findings of the class concern."""
    return {c: round(sum(x["share"] for x in found if x["severity"] == c), 4) for c in SEVERITIES}


def plan(found: list[dict]) -> list[dict]:
    """Each action once, the most harm first. A class of severity outweighs any share of the ones
    under it (`blocks`, `weakens`, `limit`, `note`); within a class the larger sum of shares comes
    first. At equal harm what the person shoots comes before what Recce computes, then the one
    whose first finding comes first."""
    answering: dict[str, list[int]] = {}
    for i, x in enumerate(found):
        for action in x["plan"]:
            answering.setdefault(action, []).append(i)
    total = {a: harm([found[i] for i in which]) for a, which in answering.items()}

    def rank(action: str) -> tuple:
        return (
            *(-total[action][c] for c in SEVERITIES),
            _KINDS.index(ACTIONS[action]["kind"]),
            answering[action][0],
            action,
        )

    out = []
    for action in sorted(answering, key=rank):
        which = answering[action]
        said = [found[i]["said"][action] for i in which if action in found[i].get("said", {})]
        out.append(
            {"id": action}
            | ACTIONS[action]
            | ({"do": said[0]} if said else {})
            | {
                "harm": {c: v for c, v in total[action].items() if v},
                "answers": [
                    {
                        "finding": found[i]["id"],
                        "share": found[i]["share"],
                        "severity": found[i]["severity"],
                        "check": found[i]["check"],
                    }
                    for i in which
                ],
            }
        )
    return out
