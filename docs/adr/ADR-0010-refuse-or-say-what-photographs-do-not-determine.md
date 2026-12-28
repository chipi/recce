# ADR-0010: What photographs do not determine is refused or said

**Status:** Accepted. Superseded in part by [ADR-0014](ADR-0014-the-focal-length-test-leaves-out-points-behind-a-camera.md), which replaces the focal-length rule only.
**Date:** 2026-12-26
**TA anchor:** [RC-TA §contracts/agent-stage](RC-TA.md#contractsagent-stage)

## Context

A review on 2026-12-26 found models that fit their photographs to a tenth of a pixel and are wrong.
Twelve photographs straight down give a focal length of 1,150 for a true 700, so heights are wrong
by the same share. Eight photographs turned on one spot give a model with invented depth. Printed
markers that disagree with each other by 140% still give "True size". A low reprojection error says
that a model agrees with the photographs, not that they allow only that model.

## Decision

- **No baseline is refused.** Before mapping, each matched pair is asked whether a rotation alone
  explains it, over a range of focal lengths and one radial term. When no three photographs are
  linked by any baseline and most of those that matched only turned, the pass fails with "These
  photographs were taken from one spot" or "are the same picture". A part of a set that only turns
  stays, and is a limit.
- **Markers that disagree give no size.** Every bar and every marker's mean side agree within 2%.
  With three or more markers one that disagrees is left out and named. A corner that reprojects
  over 2 px is not used. A size from markers says that it assumes a sheet printed at 100% and lying
  flat: no photograph can show that.
- **The focal length has a state.** `determined`, `from-prior` or `undetermined`, in the
  datasheet's `focal`. It is undetermined when the reprojection error rises under 3% with the focal
  length held 20% short or 25% long, or when bundle adjustment's covariance of it is singular or
  over 5%. Where it is undetermined and the file names a focal length, that one is held if the fit
  stays within 20%. An undetermined one is a limit, and the scale statement says that heights and
  depths do not hold.

## Alternatives considered

- **A threshold on triangulation angles.** Rejected: the model of a panorama invents its baselines,
  so its angles look sound.
- **COLMAP's two-view geometry types.** Rejected: a wall or a seabed with a baseline is also
  "planar or panoramic".
- **A share of pairs that only turn.** Rejected: a long panorama with a short walk beside it is a
  valid model of what the walk saw.
- **The covariance alone for the focal length.** Rejected: the panorama's is 1.8% with the focal
  length 33% off.
- **Refusing an undetermined focal length.** Rejected: lengths along the surface still hold, and a
  straight-down survey is a common way to photograph.

## Consequences

- A set taken from one spot gives no product at all.
- The thresholds come from synthetic scenes and three ETH3D sets, not from a tripod, a housing or a
  printed sheet. A real capture that they judge wrongly is the reason to revisit them.
- A panorama held in the hand moves enough to pass the pair test; the cameras' spread against the
  depth they see is a second check, and states a limit.
- The focal length test is two more bundle adjustments on at most 5,000 points.
