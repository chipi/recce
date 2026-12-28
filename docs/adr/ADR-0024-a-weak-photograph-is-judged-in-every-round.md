# ADR-0024: A weak photograph is judged in every round, and by the points its pose explains

**Status:** Accepted
**Date:** 2026-12-28
**TA anchor:** [RC-TA §contracts/agent-stage](RC-TA.md#contractsagent-stage)

## Context

[ADR-0016](ADR-0016-a-photograph-that-joins-on-few-points-is-placed-again.md) places a weak
photograph again where it joins in the second round. The accuracy test then fails once on ETH3D
kicker: the same photograph is 3.42 degrees off, over the bound of 2. The kept run shows that it
joined in the first round, on 15 triangulated points, where the rule does not run.

The rule would not have refused it. It is matched with two photographs, and most of the points those
matches reach fit no pose. Placements from three quarters of them find the same few and agree.
Measured on three kept runs, the pose the pipeline kept against the reference:

| Run | Error | Standing points within 12 px | Placements of 20 within 5 degrees and 5% of it |
|---|---|---|---|
| second round, before ADR-0016 | 49.2 degrees | 3 of 23 | 0 |
| second round, before ADR-0016 | 90.2 degrees | 3 of 23 | 0 |
| first round, with ADR-0016 | 3.42 degrees | 8 of 22 | 20 |

On the third run, the placements are 1.2 to 4.9 degrees from the reference, their median pose 2.27
and the placement from all 22 points 2.01: no pose from these points is within the bound reliably.

## Decision

Decided 2026-12-28. Amends ADR-0016.

- **The pose explains the standing points.** A weak photograph stays only where at least half of the
  points that stand without it, or 15 of them, lie within 12 px of where its pose sees them. The 15
  is what the second round asks of a pose; 12 px is the absolute pose estimator's own limit.
- **The 20 placements stay as ADR-0016 has them**, with their 5 degrees and 5%.
- **Every round of the camera solve is judged**: after the first round, the second and the rerun
  after the agreement check, each photograph in the model on under 100 triangulated points that the
  second round has not judged.
- **Not in a model that is mostly weak photographs**: where more than half are on under 100 points,
  only the second round's are judged, as before. Nothing stands there to judge them by.

## Alternatives considered

- **Tighter agreement, 1 degree and 1%.** It refuses the third run (7 of 20 agree) and costs less on
  right photographs (see below), but at 1.5 degrees 12 agree: the limit would be fitted to one case.
- **The median of the placements as the pose.** Rejected: 2.27 degrees on the third run.
- **A share of 0.4 and no floor of 15.** Cheaper on right photographs, but the third run is one
  point under it (8 of 22), and on this photograph the count of fitting points does not tell a right
  pose from one 2 to 3 degrees wrong: right ones explain 8 to 10 of 23, those 2.1 to 2.2 degrees
  off 9.
- **Running ADR-0016's rule in the first round, unchanged.** Rejected: 20 of 20 placements agree.

## Consequences

- `sfm/colmap` is version 22.
- **Kicker loses this photograph, right placements included.** In 80 extensions of two kept models
  and 16 first rounds with other seeds, it lands from 0.2 to over 90 degrees off and explains at
  most 10 of 23 or 24 points. Of the extensions, 41 put it within 2 degrees, and ADR-0016's rule
  kept all of those, along with 29 that were 2.1 degrees or more off.
- Right photographs of the three kept models cut down to a few standing points, 150 cases each, are
  refused (ADR-0016's rule, then this one): 46 and 46 cases at 6 points, 13 and 13 at 10, 3 and 11
  at 15, 1 and 5 at 23, none and none at 40. These are cut from one set's well-supported
  photographs, not from photographs that are weak by themselves.
- The accuracy test places 30 of 31 photographs of kicker in three runs, the worst camera 0.21 to
  0.26 degrees off; all 14 of pipes (0.33) and all 38 of courtyard (0.32) in one run each.
- The margin is small on the other side too: the most any pose explains on this photograph is 11 of
  23, and 12 would keep it.
- Two photographs that join together and are wrong together can still confirm each other.
- The registration of photographs without phone poses does not run this test.
