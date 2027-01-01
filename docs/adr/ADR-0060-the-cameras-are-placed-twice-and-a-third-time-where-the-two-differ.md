# ADR-0060: The cameras are placed twice, and a third time where the two differ

**Status:** Accepted
**Date:** 2027-01-01
**TA anchor:** [RC-TA §contracts/agent-stage](RC-TA.md#contractsagent-stage)

## Context

One set of 44 photographs (ETH3D `delivery_area`, 1,600 px, 5 threads) is solved to 5 mm rms of the
laser truth as a rule; 4 of 146 solves were wrong, among the last 64 by 475 and 116 mm. The matching
database is practically the same, and one bad database gave bad, good, good when placed again: the
order of placing goes wrong now and then. All photographs are placed and the mean reprojection
error hardly tells (0.46 px good, 0.50 and 0.56 bad). The camera positions do (3.7 and 9.4% of the
scene's extent from a good model, against 0.015% between good ones), and so does the share of
verified matches within 1 px of the finished cameras' epipolar lines (86.1% good, 85.2 and 79.5%).

## Decision

**The pass places twice from one database; where the two agree, the first stands**, so a sound set
comes out as before. Where they differ, it places a third time and keeps the one the photographs
support best. This happens before the last adjustment
([ADR-0041](ADR-0041-the-principal-point-is-found-where-the-photographs-tell-it.md)), on the lens
type that [ADR-0056](ADR-0056-a-poor-pass-tries-the-other-lens-type.md) kept.

**Each placing goes another way.** A seed alone left the order of placing as it was. So the second also takes the next photograph by another rule
(`MAX_VISIBLE_POINTS_RATIO`) and the third starts from a pair at a wider angle (24 degrees).

| Question | Rule |
|---|---|
| A camera stands apart | after a similarity fit, over 0.5% of the extent off, or turned over 1 degree |
| Two placings differ | more than 1 photograph, or 2% of them, is placed by one alone or stands apart |
| Too few to judge | no model, or fewer than 2 photographs in common: they differ |
| Too dear to repeat | the first placing took over 1 hour |

Separate pieces are not counted: a split of the largest model shows as photographs missing. The
extent is the cameras' spread, or their distance to the scene where that is more. **One weak
photograph apart is tolerated**: the first placing's stands, and `sfm.placing.moved` names it.

**Which is kept.** The share within 1 px is taken over the photographs all candidates placed, in
pairs of 50 matches or more; those within 0.3 points of the best stay. Of these, the most photographs
supported by their own matches (40% within 4 px), give or take the tolerance, then the larger share. A placing with under 65% of the largest's photographs is left out. So a bent
model does not win by placing more, and one weak photograph more does not outweigh the share.

On 13 laser-measured sets the share of matches not within 4 px ran from 3.5 to 18% between sets,
so no absolute limit serves; between sound solves of 12 of them it moved by at most 0.1 points.

**Cost.** On a made set of 48 photographs (3,000 features, 5 threads) extraction took 13 s, matching
114 s and each placing 23 s: the check adds 15% to such a solve, a third placing 15% more. The limit
is on the placing's own seconds, not a share of the solve: a kept database's matching time is not
known, and there the placing is the whole solve.

**What the pass says.** `sfm.placing` in the stats. Where the tries differ by little (no more
photographs than tolerated over 2% of the extent or 2 degrees apart) the best is kept without a
word (`close`). The datasheet has a sentence for `chosen` (far apart, the best supported kept),
`unconfirmed` (no other try is close to it: the model may be wrong) and `once`. `check_placing` of `build_from_images` switches the check off, for comparison. `sfm/colmap` is
version 28 and `datasheet/full` 30.

## Alternatives considered

- **A limit on the reprojection error or the share:** neither tells a bent model across sets.
- **Another seed alone** gives the same order, **a forced first pair** no model where it fails, and
  **placing side by side** doubles the memory of mapping.

## Consequences

- A differing set costs two more mappings, four in all at most with the second lens try.
- The memory estimate stands: mappings run one after another, and an earlier model held beside the
  next is taken to fit the estimate's room over measured mapping (not measured).
- Two placings that bend alike agree; nothing here tells that. A first placing that fails outright
  is not repeated.
- The hour, the tolerance and the ways of placing are choices.

## Measured on photographs (2027-01-01)

Two bent solves of delivery_area given as the first placing: 477 and 482 mm rms from the laser truth
before the last adjustment, 16 after the check. Ten runs from the first one's database: the first
placing was bent in five, the kept one in none. 13 ETH3D sets, two solves each: none made worse
beyond the spread between solves; 5 of 26 went to a third try, one with something to say
(electro, three weak photographs moved by 4%). Time: 10 to 30% more in most.
