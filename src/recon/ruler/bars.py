"""Scale bars marked by their two ends (ADR-0051): how long a bar is in the model, what size each
gives, and how the bars compare with each other.

A hand mark is taken to be no better than `LEAST_NOISE_PX`; where the marks themselves fit worse,
what they leave is taken instead, over all bars together. The cameras' own errors are not in the
figure: several bars that disagree widen it (`scale.combine`)."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import numpy as np

from recon.project import measure, scale
from recon.ruler import marking

LEAST_NOISE_PX = 1.0
# The marks do not see the cameras' own errors: no bar is said to be surer than this.
_LEAST_RELATIVE = 0.002
# A bar is named as disagreeing when the others' size differs by more standard deviations than
# this, and by more than a percent.
_APART_SIGMAS = 2.0
_APART_LEAST = 0.01


@dataclass(frozen=True)
class Span:
    """A bar between its two marked ends. `length` in model units, None where an end has no
    position (`why`, by end) or both are at one place. `variance` is that of `length` for 1 px
    of noise on each mark; `squares` and `dof` are what the marks leave. `at` holds the two
    ends in the model where it has a length."""

    length: float | None
    why: dict[str, str | None]
    one_place: bool = False
    variance: float = 0.0
    squares: float = 0.0
    dof: int = 0
    flagged: bool = False
    at: tuple[tuple[float, ...], ...] = ()


def span(
    a: Sequence[marking.Mark], b: Sequence[marking.Mark], shots: Mapping[str, marking.Shot]
) -> Span:
    ends = {"a": marking.position(a, shots), "b": marking.position(b, shots)}
    why = {end: found.why for end, found in ends.items()}
    if any(found.point is None for found in ends.values()):
        return Span(None, why)
    along = ends["b"].point - ends["a"].point
    length = float(np.linalg.norm(along))
    if not length > measure.LEAST_LENGTH:
        return Span(None, why, one_place=True)
    along = along / length
    covariance = ends["a"].covariance + ends["b"].covariance
    residuals = [r for found in ends.values() for r in found.residuals.values()]
    return Span(
        length,
        why,
        variance=float(along @ covariance @ along),
        squares=float(sum(r * r for r in residuals)),
        # Each end: two numbers a mark, three of them taken by the position.
        dof=sum(2 * len(found.residuals) - 3 for found in ends.values()),
        flagged=any(marking.left_out(marks, shots).flagged for marks in (a, b)),
        at=tuple(tuple(float(v) for v in ends[end].point) for end in ("a", "b")),
    )


@dataclass(frozen=True)
class Measured:
    """A bar with a length in the model, and the length a person gave it."""

    id: str
    span: Span
    metres: float
    sigma_m: float


@dataclass(frozen=True)
class Others:
    """A bar as the others size it: `factor` metres a model unit by them alone, and `apart`, the
    fraction by which the length they give it is longer than the one it was given."""

    factor: float
    apart: float


@dataclass(frozen=True)
class Judged:
    estimates: dict[str, scale.Estimate]
    others: dict[str, Others]
    disagreeing: list[str]  # the most out first
    noise_px: float
    factor: float
    relative: float
    spread: float | None  # the largest less the smallest size, as a fraction of the combined
    agree: bool | None


def judged(found: list[Measured]) -> Judged:
    """What one or several bars say; `found` is not empty."""
    dof = sum(m.span.dof for m in found)
    left = math.sqrt(sum(m.span.squares for m in found) / dof) if dof else 0.0
    # An rms of few residuals is itself uncertain, and as often too small as too large: widened by
    # its own sampling error, a half for the two of one bar seen in two photographs an end.
    if dof:
        left *= 1 + 1 / math.sqrt(2 * dof)
    noise = max(LEAST_NOISE_PX, left)
    estimates = {
        m.id: scale.Estimate(
            m.metres / m.span.length,
            math.hypot(
                max(noise * math.sqrt(m.span.variance) / m.span.length, _LEAST_RELATIVE),
                m.sigma_m / m.metres,
            ),
        )
        for m in found
    }
    combined = scale.combine(list(estimates.values()))
    others, out = {}, []
    for m in found if len(found) > 1 else []:
        rest = scale.combine([e for key, e in estimates.items() if key != m.id])
        own = estimates[m.id]
        others[m.id] = Others(rest.factor, rest.factor / own.factor - 1)
        sigmas = abs(math.log(rest.factor / own.factor)) / math.hypot(own.relative, rest.relative)
        # With two, the other is no judge: which of them is wrong cannot be told.
        if len(found) > 2 and sigmas > _APART_SIGMAS and abs(others[m.id].apart) > _APART_LEAST:
            out.append((-sigmas, m.id))
    factors = [e.factor for e in estimates.values()]
    several = len(found) > 1
    return Judged(
        estimates,
        others,
        [key for _, key in sorted(out)],
        noise,
        combined.factor,
        combined.relative,
        (max(factors) - min(factors)) / combined.factor if several else None,
        combined.agree if several else None,
    )
