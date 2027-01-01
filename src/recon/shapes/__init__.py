"""Measuring on the model: pure geometry in the model's own frame and units (PRD-0004, piece 6).

A size (metres per unit and how sure) is applied to a figure separately (`figure`). Nothing here
stores, serves or draws anything.
"""


class RefusedError(ValueError):
    """A shape that gives no figure; `code` says why."""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code
