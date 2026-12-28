# ADR-0016: A photograph that joins on few points is placed again

**Status:** Accepted
**Date:** 2026-12-28
**TA anchor:** [RC-TA §contracts/agent-stage](RC-TA.md#contractsagent-stage)

## Context

The second registration round takes a photograph on as few as 15 inliers, and can leave it tens of
degrees wrong. On ETH3D kicker one photograph joins on 22 triangulated points, where the next
weakest has 180, and in 16 of 40 extensions of one kept model it is 49 to 67 degrees off.

No earlier check sees it. Its own error is 0.88 px. Its points are triangulated with it, most of
them seen by one other photograph, so placing it again from them returns the same wrong pose with
eight seeds out of eight. The points that stand without it tell: the model before the round holds 23
that its verified matches reach, and the wrong pose explains 3 of them within 12 px.

## Decision

Decided 2026-12-28.

- **A photograph that joins the second round on under 100 triangulated points is placed again** from
  the points its verified matches reach that two other photographs see.
- **Those points come from the model before the round or the one after it, whichever has more.** The
  first owes nothing to any photograph that joined; a separate piece that joins is held by points
  only the second has.
- **20 placements, each from three quarters of the points**, each with a fixed seed.
- **A placement agrees within 5 degrees and 5% of the cameras' extent.** Under half agreeing, or
  under five points to place from, the photograph is taken out as `not positioned reliably`.

The 100 points and the two tolerances are first guesses from one set.

## Alternatives considered

- **Placing it again from its own triangulated points.** Rejected: measured, it confirms the wrong
  pose.
- **A higher minimum of points.** Rejected: the same photograph has 28 placed right and 22 placed
  wrong; a limit between the two rests on one case.
- **The agreement check's share of matches.** It already runs and does not take this one out.

## Consequences

- `sfm/colmap` is version 18.
- On the kept kicker model, in 40 extensions: 15 wrong placements, all refused with no placement of
  20 agreeing; 25 right ones, all kept with 19 or 20 agreeing.
- Right photographs cut down to a few independent points, 150 cases each, are refused in 1 case
  at 23 points, 4 at 15, 7 at 10 and 47 at 6, and in none at 40. A right photograph with very
  little independent support can be left out.
- Two photographs that join together and are wrong together can confirm each other.
- The first round, the rerun after the agreement check and the registration of photographs without
  phone poses do not run this test.
- The datasheet counts such a photograph with those the guard takes out.
