# ADR-0015: A collapsed re-fit is not a measurement

**Status:** Accepted. Supersedes in part
[ADR-0014](ADR-0014-the-focal-length-test-leaves-out-points-behind-a-camera.md): its retry of a
singular covariance, and its use of every re-fit as a measurement.
**Date:** 2026-12-28
**TA anchor:** [RC-TA §contracts/agent-stage](RC-TA.md#contractsagent-stage)

## Context

ADR-0014 misses two things, found the same day.

**A re-fit can collapse.** With the focal length held wrong, the solver can put nearly every point
behind a camera: 201 of 204 on a made-up scene, in CI's run on Linux, and on a Mac with the start
points moved by one part in a million. All of them are left out, and the rise comes from the few
that remain: 7.8 there, and minus 1.0 elsewhere, which turns a good set `undetermined`.

**The covariance of real passes is singular for two more reasons.** The test works on a random
sample of 5,000 points. On a kitchen table of 143 phone photographs, some samples leave a few
photographs with 3 to 8 points, and the covariance comes out in 9 of 20 samples; with all 85,286
points it is computed (0.000057). On a drone flight a stray camera with one photograph makes it
fail in 12 of 12.

## Decision

Decided 2026-12-28.

- **A re-fit that leaves out more than 5% of the points is not used.** The same holds for the fit
  that the held values are compared with: without it there is no rise at all. A fit of the file's
  focal length that collapses is refused.
- **One sound re-fit gives the rise.** This is weaker than the two-sided test: the other held value
  is not measured.
- **With no sound re-fit, `error_rise` is null** and the state is never `determined`: it is
  `from-prior` if the file's focal length fits, else `undetermined`.
- **`focal.refits_failed` counts the held values that gave no sound rise** (0, 1 or 2).
  `focal.points_left_out` counts no point of a re-fit that is not used.
- **Only where the first covariance is singular,** it is computed again without the photographs
  under 10 of the test's points, and with the lens of another camera under 3 photographs held. This
  replaces ADR-0014's retry at 3 points.

The other rules of ADR-0014 stand. The 5% and the 10 points are first guesses. The most seen behind
a camera on 129 real and made-up models is 0.46% of the points for one re-fit; a collapse is about
98%.

## Alternatives considered

- **Loosening the test that caught it.** Rejected: it hides a meaningless rise.
- **A limit on the number of points left out, not the share.** Rejected: it does not scale with the
  sample.
- **The covariance from all points, always.** Rejected: it computes on the kitchen table, costs time
  on large sets, and does not cure the stray camera.
- **No verdict whenever any re-fit fails.** Rejected: it throws away a sound one-sided measurement.

## Consequences

- `sfm/colmap` is version 17.
- On the kitchen table the covariance comes out in 20 of 20 samples, and on the drone flight in 12
  of 12. The relative uncertainties are about 0.00025 and 0.00042 against the limit of 0.05, and
  both verdicts change from `undetermined` to `determined`.
- On 129 stored models three verdicts change in all, each from the covariance rule, none from the
  5% limit.
- This is precision under the fitted model, not accuracy: the kitchen table's solved focal length is
  10.5% above the file's, and the reason is not known.
- Under version 16, a large `points_left_out` in a stored `focal` block marks a collapsed re-fit,
  and that block's `error_rise` and state are suspect.
- A verdict from before version 17 of `undetermined`, with `relative_uncertainty` null and a rise
  well above 0.03, is suspect.
- The datasheet's lens limit has no wording of its own for a rise that could not be tested.
  Not written yet; the wording to use: "The focal length could not be tested on this model: the test's re-fits
  lost most of their points. It is not shown to be determined."
