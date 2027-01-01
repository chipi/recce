"""The outcome of a pass, from what its stats already hold: `partial` or `complete`, `poor` or
not, with the facts that make it so. `failed` is the third value and is never recorded: the solve
raises, for no model or a handful of the photographs, and the job fails.

The thresholds are first guesses. Nothing else depends on their values."""

from __future__ import annotations

# Pix4D's quality report bands the share of calibrated images so (above 95% green, 65% to 95%
# orange, under 65% red; older reports used 60%), and flags and still delivers: what a reader in
# the field takes as normal.
POOR_BELOW = 0.65
COMPLETE_FROM = 0.95
# A handful fails the pass: under TINY_SHARE of the photographs, or at most HANDFUL that are under
# half of them.
TINY_SHARE = 0.1
HANDFUL = 5
# Two lens types whose largest models differ by no more than this share of the photographs are
# told apart by their reprojection error (ADR-0056).
NEAR_TIE_SHARE = 0.02

PARTIAL, COMPLETE = "partial", "complete"
PARTIAL_LEAD, POOR_LEAD = "A partial result: ", "A poor result: "
# The solve's own caveats (`focal.state`): with one, a pass is not complete.
_CAVEATS = {
    "undetermined": "the focal length is not determined by these photographs",
    "from-prior": (
        "the focal length is taken from the camera's file; the photographs cannot check it"
    ),
}
# The same two where the test itself gave no result, which says nothing of the photographs.
_UNTESTED = {
    "undetermined": "the test of the focal length could not be completed",
    "from-prior": (
        "the focal length is taken from the camera's file; the photographs' test of it could not"
        " be completed"
    ),
}


def untested_focal(outcome: dict) -> dict:
    """`outcome` with the focal caveat of a test that could not be completed."""
    reworded = {_CAVEATS[state]: _UNTESTED[state] for state in _CAVEATS}
    return outcome | {"reasons": [reworded.get(r, r) for r in outcome["reasons"]]}


def tiny(registered: int, photos: int) -> bool:
    share = registered / photos
    return share < TINY_SHARE or (registered <= HANDFUL and share < 0.5)


def judge(registered: int, photos: int, models: int = 1, focal: str | None = None) -> dict:
    """`state`, `poor` and `reasons` of a pass that goes on: `models` is how many the photographs
    fell into, of which the pass delivers the largest; `focal` the solve's focal state."""
    poor = registered < POOR_BELOW * photos
    reasons = []
    if registered < COMPLETE_FROM * photos:
        left = photos - registered
        # Rounded down: a share under the line is never shown as the line.
        share = f" ({100 * registered // photos}%)" if poor else ""
        reasons.append(
            f"{registered} of {photos} photographs placed{share}; {left}"
            f" {'is' if left == 1 else 'are'} not in the model"
        )
    # A count of placed photographs alone can hide disconnected parts.
    if models > 1:
        reasons.append(
            f"the photographs fell into {models} models that could not be joined; this is the"
            " largest"
        )
    if focal in _CAVEATS:
        reasons.append(_CAVEATS[focal])
    return {"state": PARTIAL if reasons else COMPLETE, "poor": poor, "reasons": reasons}


def said(outcome: dict) -> str:
    """A partial outcome as one sentence for a person."""
    lead = POOR_LEAD if outcome.get("poor") else PARTIAL_LEAD
    return f"{lead}{'; '.join(outcome['reasons'])}."
