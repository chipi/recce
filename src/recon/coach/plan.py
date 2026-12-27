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


def plan(found: list[dict], causes: tuple[str, ...] = ()) -> list[dict]:
    """Each action once. The actions of a capture-wide cause (`root`) come first, the causes in
    the order of `causes`. Then the most harm first: a class of severity outweighs any share of
    the ones under it (`blocks`, `weakens`, `limit`, `note`); within a class the larger sum of
    shares comes first. At equal harm what the person shoots comes before what Recce computes,
    then the one whose first finding comes first."""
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

    leading: list[str] = []
    for root in sorted((x for x in found if x.get("root")), key=lambda x: causes.index(x["id"])):
        leading += [a for a in root["plan"] if a not in leading]
    out = []
    for action in [*leading, *(a for a in sorted(answering, key=rank) if a not in leading)]:
        which = answering[action]
        said = [found[i]["said"][action] for i in which if action in found[i].get("said", {})]
        out.append(
            {"id": action}
            | ACTIONS[action]
            | ({"do": said[0]} if said else {})
            | ({"root_cause": True} if action in leading else {})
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
