"""What the report and the datasheet's line say of a model placed on control points (ADR-0049).

An agreement is never called accuracy: the first figure is the error at the check points, and a
model no point checks is said to be "placed, not checked". The datasheet's line reaches a phone,
a share and an agent: it names no point."""

from __future__ import annotations

import re

import numpy as np

from recon.project import scale
from recon.ruler import control_points


def number(value: float) -> str:
    """Two figures, never in powers of ten."""
    return np.format_float_positional(float(f"{value:.2g}"), trim="-")


def length(value: float, unit: str) -> str:
    """A length of the survey as a person reads it: metres become mm, cm or m."""
    if unit == "unknown":
        return f"{number(value)} units of the points"
    if unit == "ft":
        return f"{number(value)} ft"
    metres = value * scale.UNITS[unit]
    if metres < 0.1:
        return f"{number(metres * 1000)} mm"
    return f"{number(metres * 100)} cm" if metres < 1 else f"{number(metres)} m"


def _many(n: int, what: str) -> str:
    return f"{n} {what}{'' if n == 1 else 's'}"


def listed(labels: list[str]) -> str:
    return labels[0] if len(labels) == 1 else f"{', '.join(labels[:-1])} and {labels[-1]}"


_MIRRORED = (
    "Not turned or placed: the surveyed points fit only as a mirror image. Check the order of the"
    " columns."
)


def _not_turned(why: str | None, unit: str) -> str:
    if why == "mirror":
        return _MIRRORED
    if unit == "unknown":
        return (
            "Not turned or placed: the control points lie nearly on a line, and without their"
            " unit they give no size."
        )
    return "Sized from the points, not turned or placed: the control points lie nearly on a line."


def _not_placed(placement: dict, why: str | None, misfit: str | None) -> str:
    controls = placement["controls"]
    if misfit:
        return f"{misfit} The model is not placed."
    if placement["why"] == "few":
        if not controls["given"]:
            return "Not placed: no point is a control point."
        return (
            f"Not placed: {controls['used']} of {_many(controls['given'], 'control point')}"
            " could be used, and it takes 3."
        )
    if placement["why"] == "one-place":
        return "Not placed: the control points that could be used lie at one place."
    return f"Not placed: {why or placement['why']}."


def _at_checks(error: dict, checks: int, unit: str, placed_on: str) -> str:
    """The figure at the check points, `checks` of them given: one or two are each said, as two
    have no typical one."""
    n = error["points"]
    median, largest = length(error["median"], unit), length(error["max"], unit)
    at = f"At {_many(n, 'check point')}" if n >= checks else f"At {n} of {checks} check points"
    if n == 1:
        return f"{at}: off by {median}. {placed_on}"
    if n == 2:
        smaller = length(max(0.0, 2 * error["median"] - error["max"]), unit)
        return f"{at}: off by {smaller} and {largest}. {placed_on}"
    return f"{at}: {median} typical (median), {largest} largest. {placed_on}"


def _not_checked(placement: dict, unit: str) -> str:
    checks, used = placement["checks"]["given"], placement["controls"]["used"]
    if checks:
        held = (
            "the check point could not be used"
            if checks == 1
            else f"none of the {checks} check points could be used"
        )
        return f"Placed, not checked: {held} in this pass."
    first = f"Placed, not checked. {used} points place the model and none is held back."
    if (error := placement["error"]) is None:
        if used < (least := control_points.LEAST_LEFT_OUT):
            return f"{first} With fewer than {least} there is no figure for them."
        return f"{first} None can be judged left out: the others lie nearly on a line."
    typical = length(error["median"], unit)
    if (judged := error["points"]) < used:
        return (
            f"{first} {judged} of {used} can be judged left out one at a time: off by {typical}"
            " typical."
        )
    return f"{first} Left out one at a time, each is off by {typical} typical."


def line(placement: dict, unit: str, why: str | None, misfit: str | None) -> str:
    """The first line of the report's section."""
    if placement["state"] == "size-only":
        return _not_turned(placement.get("why"), unit)
    if placement["state"] == "not-placed":
        return _not_placed(placement, why, misfit)
    if not placement["checked"]:
        return _not_checked(placement, unit)
    placed_on = f"Placed on {_many(placement['controls']['used'], 'control point')}."
    return _at_checks(placement["error"], placement["checks"]["given"], unit, placed_on)


def _off(values: list[float], unit: str) -> str:
    said = [length(v, unit) for v in sorted(values)]
    if len(set(said)) == 1:
        return said[0]
    return listed(said) if len(said) == 2 else f"{said[0]} to {said[-1]}"


def _stand_out(far: list[str], errors: dict[str, float], unit: str, check: bool) -> str:
    others = [v for n, v in errors.items() if n not in far]
    one = len(far) == 1
    who = f"{'Check point' if check else 'Point'}{'' if one else 's'} {listed(far)}"
    said = (
        f"{who} {'stands' if one else 'stand'} out: off by {_off([errors[n] for n in far], unit)}"
    )
    if others:
        said += f" where the others are {length(float(np.median(others)), unit)}"
    if check:
        return f"{said}. {'It counts' if one else 'They count'} in the figure."
    do = "Set it aside" if one else "Set one aside"
    return (
        f"{said}. {'It is' if one else 'They are'} used. {do}, or check its height and where it is"
        " marked."
    )


_FLIPPED = (
    "The survey's up points the opposite way to the cameras'. Up is not taken from the points:"
    " check the sign of Z and the order of the axes."
)
_NO_UNIT = "The unit of the points is not given, so they place the model and give it no metres."


def notes(
    placement: dict, unit: str, errors: dict[str, float], left: dict[str, float]
) -> list[str]:
    """What the report says below its first line, naming the points."""
    out = []
    for check, found in ((False, left), (True, errors)):
        far = [n for n in found if n in placement["far"]]
        if far:
            out.append(_stand_out(sorted(far, key=_order), found, unit, check))
    if placement["flipped"]:
        out.append(_FLIPPED)
    if placement["state"] == "placed" and unit == "unknown":
        out.append(_NO_UNIT)
    if placement["aside"]:
        aside = sorted(placement["aside"], key=_order)
        out.append(f"Set aside, used for nothing: {', '.join(aside)}.")
    if placement["moved"]:
        by_role = {
            role: sorted((n for n, r in placement["moved"].items() if r == role), key=_order)
            for role in control_points.ROLES
        }
        said = "; ".join(
            f"{listed(labels)} {'set aside' if role == 'aside' else f'now {role}'}"
            for role, labels in by_role.items()
            if labels
        )
        out.append(f"The choice of roles was changed by hand: {said}.")
    if changed := placement["changed"]:
        what = "point" if len(changed) == 1 else "points"
        out.append(
            f"The coordinates of {what} {listed(changed)} changed since"
            f" {'its role was' if len(changed) == 1 else 'their roles were'} given."
        )
    return out


def _order(label: str) -> list:
    """Labels as a person counts them: P2 before P14."""
    return [(int(p), "") if p.isdecimal() else (0, p) for p in re.split(r"(\d{1,18})", label) if p]


def hand_notes(
    by: list[str], what: str, again: int, steered: int, ringed: int, waiting: int, centred: int = 0
) -> list[str]:
    """What is said of marks made by hand. `by` is how each point of the figure was marked and
    `what` those points are, `again` the check points and `steered` the control points marked
    after an error could be seen, `ringed` the marks made with a ring shown, `waiting` the points
    marked in fewer than two photographs, `centred` the marks whose place the program found."""
    out = []
    if {"hand", "both"} & set(by):
        words = (("hand", "marked by hand"), ("file", "from the file"), ("both", "both"))
        said = ", ".join(f"{by.count(k)} {w}" for k, w in words if by.count(k))
        if set(by) == {"hand"}:
            said = "all marked by hand"
        out.append(f"Of the {_many(len(by), what)}: {said}.")
    if again:
        which = "check point was" if again == 1 else "check points were"
        its = "its" if again == 1 else "their"
        out.append(f"{again} {which} marked again after {its} error could be seen.")
    if steered:
        which = "control point was" if steered == 1 else "control points were"
        out.append(f"{steered} {which} marked again after a check error could be seen.")
    if ringed:
        which = "mark was" if ringed == 1 else "marks were"
        out.append(f"{ringed} {which} made with a ring from earlier marks shown.")
    if centred:
        which = "mark was" if centred == 1 else "marks were"
        out.append(f"{centred} {which} centred on a printed target.")
    if waiting:
        out.append(f"{_many(waiting, 'point')} {'is' if waiting == 1 else 'are'} not yet marked.")
    return out


def limit(first: str, placement: dict, size: str) -> str:
    """The datasheet's line about an accuracy check for a model to be placed: the first line, what
    was done with points by count, and what the points say of the size."""
    out = [first if placement["checked"] else f"No accuracy check. {first}"]
    if far := len(placement["far"]):
        out.append(f"{_many(far, 'point')} {'stands' if far == 1 else 'stand'} out.")
    if aside := len(placement["aside"]):
        out.append(f"{_many(aside, 'point')} set aside.")
    if placement["moved"]:
        out.append("The choice of roles was changed by hand.")
    if placement["flipped"]:
        out.append(_FLIPPED)
    if covers := placement.get("covers"):
        out.append(covers)
    if placement["state"] != "not-placed" and size:
        out.append(size)
    elif placement["state"] == "placed" and (not covers or _NO_UNIT in placement["notes"]):
        out.append(_NO_UNIT)
    return " ".join(out)
