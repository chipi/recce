# ADR-0014: The focal-length test leaves out points behind a camera

**Status:** Accepted. Supersedes the focal-length rule of
[ADR-0010](ADR-0010-refuse-or-say-what-photographs-do-not-determine.md) only.
Superseded in part by [ADR-0015](ADR-0015-a-collapsed-refit-is-not-a-measurement.md), which replaces
the retry of a singular covariance and the use of every re-fit.
**Date:** 2026-12-28
**TA anchor:** [RC-TA §contracts/agent-stage](RC-TA.md#contractsagent-stage)

## Context

ADR-0010's test refits a model with the focal length held wrong and compares mean reprojection
errors. A point can then end up behind a camera, or nearly in its plane, where its error can be
about 1e154 px: one such point is the whole mean.

On 119 stored solves of two public test sets, the median rise of the error was 6.6e150 (101 solves
over 1,000). With such points left out it is 3.26 (none over 1,000), in a range of 0.008 to 6.74.
In most solves the rise condition had checked nothing, and `determined` had rested on the
covariance alone. In two solves the verdict was wrong: `from-prior`, with a model held at the file's
focal length, 1.5% off, swapped in.

## Decision

Decided 2026-12-28, after an independent review of 2026-12-27.

- **A point whose error is longer than the picture's long side is left out of both sides of every
  comparison.** The same points are left out with the focal length free and held wrong. The
  datasheet's `focal.points_left_out` counts them.
- **A file's focal length that puts points behind a camera is not accepted:** more than 1% of the
  points, counting those over the cutoff with it held and not with the focal length free.
- **A singular covariance is computed again** without the photographs that hold fewer than 3 of the
  test's points: one photograph on 2 points makes a whole model's covariance singular.

The other rules stand. The focal length is `undetermined` when the rise is under 3% with it held
20% short or 25% long, or when the covariance is singular or over 5%. Where it is undetermined and
the file names a focal length, that one is held if the fit stays within 20%. The evidence did not
move either threshold.

The cutoff and the 1% are first guesses.

## Alternatives considered

- **A median error.** Robust too. Rejected: the 3% and 20% thresholds are set on means, and a
  median changes what they mean.
- **Leaving points out of the held-wrong side only.** Rejected: it biases the comparison.
- **A cap on each point's error.** Rejected: it hides how many points are affected.

## Consequences

- `sfm/colmap` is version 16.
- Verdicts of earlier passes may differ. A stored datasheet's `focal` block shows which may be
  wrong:
  - `error_rise` over about 100: the rise condition checked nothing;
  - `error_rise` at or under 0.03, or negative, with `undetermined` or `from-prior`: the error it
    is measured against may have been swamped;
  - `relative_uncertainty` null with `parallel_views` false: a weakly tied photograph may be the
    reason;
  - `undetermined` with `prior_pixels` set: the file's focal length was tried and refused, on a
    comparison that may have been swamped.
- A few real but very large errors are left out with the rest. The count shows them.
- The decision changes with a real capture that the test judges wrongly.
