# ADR-0030: Few points is also few beside the other photographs

**Status:** Accepted
**Date:** 2026-12-29
**TA anchor:** [RC-TA §contracts/agent-stage](RC-TA.md#contractsagent-stage)

## Context

[ADR-0024](ADR-0024-a-weak-photograph-is-judged-in-every-round.md) judges a photograph on under 100
triangulated points. The accuracy test then fails on ETH3D kicker on Linux: the same photograph
joins the second round on 131 points and is 23.7 degrees off, so nothing judges it. The median
photograph of that run has 1,960 points and the next weakest, placed right, 215. A count of points
grows with the features and the working size, which a fixed number does not follow.

On the kept run, the rule as ADR-0024 has it, applied to that photograph:

| Photograph | Points | Error | Standing points within 12 px | Placements of 20 that agree |
|---|---|---|---|---|
| the wrong one | 131 | 23.7 degrees | 6 of 28 | 0 |
| the eight next weakest | 215 to 597 | at most 0.40 degrees | 54% to 88% | 20 each |

## Decision

Decided 2026-12-29. Amends ADR-0024.

- **A photograph is judged on under 100 triangulated points, or under a tenth of the median** of the
  points of the photographs in the model it is judged in. The higher of the two limits holds.
- **Each round takes its own median**, and `sfm_stats.weak` says each judged round's limit.
- **What ADR-0024 does with a weak photograph is unchanged**, as is the model mostly weak
  photographs, where the first round's are not judged.

## Alternatives considered

- **A higher fixed number.** Rejected: 200 takes in half of pipes' count between its weakest (120)
  and its median (340) for no evidence, and does nothing for a set with more features.
- **A quarter of the median, or more.** It gives more room over 131. Rejected: it judges five or
  more right photographs of kicker and none of them is in doubt.
- **A share of the median alone.** Rejected: where the median is under 1,000 it judges fewer than
  the fixed 100 does.

## Consequences

- `sfm/colmap` is version 24.
- A set of few points per photograph, or evenly weak, is judged as before: a tenth of its median is
  under 100. Fewer than half of a model's photographs are under a tenth of its median, so the share
  alone never makes a model mostly weak.
- On kicker the limit is about 200 points. Its next weakest right photograph has 167 to 215 across
  runs, so some runs judge it too; it stays in every one of them.
- Judging a right photograph of kicker takes under 1 s.
- The margin over the one case is 1.5 times: a wrong pose held by more than a tenth of the median
  is not judged here.
- Two photographs that join together and are wrong together can still confirm each other.
