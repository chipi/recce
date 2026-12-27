"""The ruler: one fixed, versioned procedure that measures a finished reconstruction, so that two
sets, or one set before and after a change, are compared by the same stick
(docs/wip/v2-plan-2026-12-26.md, "The ruler comes first").

Every figure is descriptive: there are no thresholds and no verdicts. A change to how any figure
is made changes `RULER_VERSION`."""

RULER_VERSION = "0.2"


def not_measured(reason: str) -> dict:
    """What stands where a figure cannot be had: never a default in its place."""
    return {"not_measured": reason}
