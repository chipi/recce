"""The size of a model from distances a person typed, and how sure that is.

A model's lengths are in model units. A reference is two points of it and the real distance
between them: factor = metres / model length. Its uncertainty is relative (a fraction), from two
independent parts added in quadrature:

- picking: each end is off by `end`, so the segment by sqrt(2) * `end`. `end` is the click
  (2 screen pixels, when the Studio says what a pixel covered) with the mesh's own detail there
  (half the picked triangle's edge, at most 1% of the segment), never below 0.2% of the segment;
  0.5% of the segment when neither is known.
- the typed distance: half a unit of the last digit typed, at most 1% of it (a person who types
  "2" read a tape, not a figure good to half a metre), unless they say how good it is.

Several references give the mean weighted by 1 / sigma^2. When they differ by more than their
sigmas allow, the mean's sigma is widened by the Birge ratio sqrt(chi^2 / (n - 1)).
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

from recon.gps import UNKNOWN_ERROR

# A "±" a person reads is this many standard deviations: the truth is within it 19 times in 20.
SHOWN_SIGMAS = 2
UNITS = {"mm": 0.001, "cm": 0.01, "m": 1.0, "in": 0.0254, "ft": 0.3048}
CLICK_PIXELS = 2.0
_END_FLOOR = 0.002
_END_UNKNOWN = 0.005
_DETAIL_CAP = 0.01
_TYPED_CAP = 0.01
# Beyond these a set of references is said to disagree.
_BIRGE_AGREES = 2.0
_SPREAD_AGREES = 0.01
_NUMBER = re.compile(r"\d{1,7}(?:\.\d{0,6})?|\.\d{1,6}")


def typed(distance: str, unit: str) -> tuple[float, float]:
    """(metres, sigma in metres) of a distance as typed; ValueError when it is not one."""
    if unit not in UNITS:
        raise ValueError(f"the unit is one of {', '.join(UNITS)}")
    text = distance.strip().replace(",", ".")
    if not _NUMBER.fullmatch(text) or not float(text) > 0:
        raise ValueError("the distance is a number above zero, such as 2.45")
    decimals = len(text.partition(".")[2])
    metres = float(text) * UNITS[unit]
    return metres, assumed_sigma(metres, 0.5 * 10**-decimals * UNITS[unit])


def assumed_sigma(metres: float, last_digit: float) -> float:
    return min(last_digit, _TYPED_CAP * metres)


def of_metres(metres: float) -> float:
    """The sigma of a distance that came as a number: by its shortest decimal form."""
    text = f"{metres:.6f}".rstrip("0")
    return assumed_sigma(metres, 0.5 * 10 ** -max(1, len(text.partition(".")[2])))


def end_sigma(length: float, pixel: float | None, detail: float | None) -> float:
    if pixel is None and detail is None:
        return _END_UNKNOWN * length
    click = CLICK_PIXELS * (pixel or 0.0)
    mesh = min((detail or 0.0) / 2, _DETAIL_CAP * length)
    return max(math.hypot(click, mesh), _END_FLOOR * length)


def ends_relative(length: float, pixel: float | None, detail: float | None) -> float:
    """What picking both ends adds to the uncertainty of a length, as a fraction of it."""
    return math.sqrt(2) * end_sigma(length, pixel, detail) / length


@dataclass
class Estimate:
    factor: float  # metres per model unit
    relative: float  # its standard uncertainty, as a fraction


def estimate(
    length: float, metres: float, sigma_m: float, pixel: float | None, detail: float | None
) -> Estimate:
    picking = ends_relative(length, pixel, detail)
    return Estimate(metres / length, math.hypot(picking, sigma_m / metres))


@dataclass
class Combined:
    factor: float
    relative: float
    spread: float  # the largest difference of one reference from the mean, as a fraction
    agree: bool


def combine(found: list[Estimate]) -> Combined:
    weights = [1 / (e.factor * e.relative) ** 2 for e in found]
    total = sum(weights)
    mean = sum(w * e.factor for w, e in zip(weights, found, strict=True)) / total
    sigma = math.sqrt(1 / total)
    spread = max(abs(e.factor - mean) / mean for e in found)
    birge = 0.0
    if len(found) > 1:
        chi2 = sum(w * (e.factor - mean) ** 2 for w, e in zip(weights, found, strict=True))
        birge = math.sqrt(chi2 / (len(found) - 1))
    agree = birge <= _BIRGE_AGREES or spread <= _SPREAD_AGREES
    return Combined(mean, sigma * max(1.0, birge) / mean, spread, agree)


# The engine's scale states, as the Studio's answer names them.
_METRIC = {
    "metric": "metric",
    "metric-from-priors": "metric-from-priors",
    "scaled-by-markers": "from-markers",
}
_OWN = {
    "metric": "exact poses",
    "metric-from-priors": "the phone's positions",
    "from-markers": "the printed markers",
}
_OWN_STATEMENT = {
    "metric": "In metres, from exact poses.",
    "metric-from-priors": (
        "Metres from the device's own pose estimates; not checked against a reference."
    ),
    "from-markers": "Sized from the printed markers in the scene, assuming they were printed at"
    " 100% and lie flat.",
}


_GPS = "the GPS in the photographs' files"
_GPS_STATEMENT = "Metres from the GPS in the photographs' files; not checked against a reference."


# Who says what the model's own metres are, before "... longer".
_OWN_SAYS = {
    "exact poses": "The exact poses say",
    "the phone's positions": "The phone's positions say",
    "the printed markers": "The printed markers say",
    _GPS: "The GPS in the photographs' files says",
}


# Two sizes further apart than this are no matter of measuring: a unit is wrong.
_UNIT_APART = 1.2


def _unit_doubt(source: str, factor: float, points: float) -> str | None:
    """Said when another source of size and the points' differ by more than measuring explains:
    a fit absorbs a wrong unit, so nothing else tells."""
    times = max(factor / points, points / factor)
    if not times > _UNIT_APART:
        return None
    many = f"{times:.0f}" if times >= 10 else f"{times:.2g}"
    return f"The points' size differs from {source} by {many} times: check the unit of the points."


def has_size(base_state: str) -> bool:
    """Whether a reconstruction is in metres by itself."""
    return base_state in _METRIC


def _percent(fraction: float) -> str:
    return f"{abs(fraction) * 100:.1f}%"


def _against(who: str, source: float, points: float) -> str:
    """What another source of size says of a length the points give."""
    apart = source / points - 1
    if abs(apart) < 0.0005:
        return f"{who} the same within 0.1%."
    return f"{who} {_percent(apart)} {'longer' if apart > 0 else 'shorter'}."


def _from_points(
    points: dict, named: str, own: str | None, found: Combined | None, references: int
) -> dict:
    said = ["The size comes from the control points."]
    doubts = []
    if own is not None:
        said.append(_against(_OWN_SAYS[named], 1.0, points["factor"]))
        source = "the exact poses" if named == "exact poses" else named
        doubts.append(_unit_doubt(source, 1.0, points["factor"]))
    if found is not None:
        one = references == 1
        who = "Your distance says" if one else "Your distances say"
        said.append(_against(who, found.factor, points["factor"]))
        source = "your distance" if one else "your distances"
        doubts.append(_unit_doubt(source, found.factor, points["factor"]))
    said += [d for d in doubts if d]
    return {
        "state": "from-points",
        "factor": points["factor"],
        "uncertainty": points["relative"],
        "checked": points["relative"] is not None,
        "disagreement": found.factor / points["factor"] - 1 if found else None,
        "trust": None,
        "statement": " ".join(said),
    }


def effective(
    base_state: str,
    base_relative: float | None,
    references: list[Estimate],
    trust: str = "model",
    gps: bool = False,
    said: str | None = None,
    points: dict | None = None,
) -> dict:
    """The one scale every surface shows: the model's own, or the person's distances.

    A model already in metres keeps its own scale, and the references are a check of it, unless
    the person chose to trust them. Surveyed control points that place the model give its size
    over all of these (ADR-0049): `points` is their `factor` and `relative` uncertainty, None
    where no point checks them, and each other source is stated as a difference from them."""
    own = _METRIC.get(base_state)
    # `metric-from-priors` is the phone's tracking or the files' GPS; the words say which.
    gps = gps and own == "metric-from-priors"
    named = _GPS if gps else _OWN.get(own or "", "")
    found = combine(references) if references else None
    n = len(references)
    out: dict = {
        "state": own or "arbitrary",
        "factor": 1.0 if own else None,
        "uncertainty": base_relative if own else None,
        "references": n,
        "agreement": found.spread if found and n > 1 else None,
        "disagreement": found.factor - 1.0 if own and found else None,
        "trust": trust if own and found else None,
        "model_state": own or "arbitrary",
        # Whether the model's own metres are the files' GPS, as the datasheet's `scale.gps` says.
        "gps": gps,
        "checked": own == "from-markers",
        "statement": said
        or (_GPS_STATEMENT if gps else _OWN_STATEMENT.get(own or "", "Size unknown.")),
    }
    if points is not None:
        return out | _from_points(points, named, own, found, n)
    if found is None:
        return out
    if not found.agree:
        apart = _percent(found.spread)
        together = f"{n} distances you gave disagree: they differ by up to {apart}."
    elif n > 1:
        together = f"{n} references agree within {_percent(found.spread)}."
    else:
        together = "From one distance you gave: unchecked."
    if own is None or trust == "reference":
        out |= {
            "state": "from-reference",
            "factor": found.factor,
            "uncertainty": found.relative,
            "checked": n > 1 and found.agree,
            "statement": together,
        }
        if own is not None:
            out["statement"] += f" It differs from {named} by {_percent(found.factor - 1)}."
        return out
    difference = found.factor - 1.0
    way = "longer" if difference > 0 else "shorter"
    which = "your distance says" if n == 1 else "your distances say"
    matches = found.agree and abs(difference) <= max(2 * found.relative, _SPREAD_AGREES)
    out["checked"] = out["checked"] or matches
    says = f"{which} {_percent(difference)} {way} than {named}"
    # With a check to report, the model's own statement must not go on to say there is none.
    out["statement"] = (
        out["statement"]
        .replace("; not checked against a reference", "")
        .replace(f" {UNKNOWN_ERROR}", "")
        .replace(" Measure one long distance to check it.", "")
    )
    out["statement"] += (
        f" Checked: {says}, within the {_percent(2 * found.relative)} the pick can tell."
        if matches
        else f" But {says}."
    )
    if n > 1 and not found.agree:
        out["statement"] += f" {together}"
    return out
