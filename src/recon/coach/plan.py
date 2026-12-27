"""One plan from the findings: each action once, with what it answers and, for each of those, the
number that should change if it works.

The design system asks this of the coach (RC-05 §7.6): "**A plan** made only of actions from the
engine's own menu" and "**How you will know it worked**: the number that should change." """

from __future__ import annotations

from recon.coach.actions import ACTIONS

# At equal rank, what the person shoots before what Recce computes.
_KINDS = ("capture", "processing", "reference")


def plan(found: list[dict]) -> list[dict]:
    """`found` is in the findings' order. An action that answers a `blocks` finding comes first,
    then the one that answers the most findings, then capture before processing; at last the one
    whose first finding comes first."""
    answering: dict[str, list[int]] = {}
    for i, x in enumerate(found):
        for action in x["plan"]:
            answering.setdefault(action, []).append(i)

    def rank(action: str) -> tuple:
        which = answering[action]
        return (
            not any(found[i]["severity"] == "blocks" for i in which),
            -len(which),
            _KINDS.index(ACTIONS[action]["kind"]),
            which[0],
            action,
        )

    return [
        {"id": action}
        | ACTIONS[action]
        | {
            "answers": [
                {"finding": found[i]["id"], "check": found[i]["check"]} for i in answering[action]
            ]
        }
        for action in sorted(answering, key=rank)
    ]
