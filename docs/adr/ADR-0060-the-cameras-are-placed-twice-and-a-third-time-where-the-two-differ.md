# ADR-0060: The cameras are placed twice, and a third time where the two differ

**Status:** Accepted
**Date:** 2027-01-01
**TA anchor:** [RC-TA §contracts/agent-stage](RC-TA.md#contractsagent-stage)

## Context

One set of 44 photographs (ETH3D `delivery_area`) is solved to 5 mm rms of the laser truth as a
rule; 4 of 146 solves were wrong, by up to 475 mm. The matching database is practically the same:
the order of placing goes wrong now and then. The mean reprojection error hardly tells. The camera
positions do (3.7 and 9.4% of the scene's extent from a good model, 0.015% between good ones), and so
does the share of verified matches within 1 px of the cameras' epipolar lines (86.1% good, 85.2 and
79.5% bad).

## Decision

**The pass places twice from one database; where the two agree, the first stands**, so a sound set
comes out as before. Where they differ, it places a third time and keeps the one the photographs
support best, before the last adjustment
([ADR-0041](ADR-0041-the-principal-point-is-found-where-the-photographs-tell-it.md)) and on the lens
type that [ADR-0056](ADR-0056-a-poor-pass-tries-the-other-lens-type.md) kept. The second placing
takes the next photograph by another rule, the third starts from a pair at 24 degrees: a seed alone
gives the same order. Neither needs the threads (both run on one fewer), nor the pairs fitted again.

| Question | Rule |
|---|---|
| A camera stands apart | after a similarity fit, over 0.5% of the extent off, or turned over 1 degree |
| Two placings differ | more than 1 photograph, or 2% of them, is placed by one alone or stands apart |
| Another piece of the set | a try shares under half of the smaller's photographs, or under 3, with the first |
| A repeat raises | it is a try with no model; a cancel and a lack of memory go through |
| Too dear to repeat | the first placing took over 1 hour |

**Of another piece nothing is judged.** Where the second try is one, the first stands and no third
is made; a third that is one takes no part. A try that joins the first's piece to another shares
that piece and is judged. The pass says nothing of it (`pieces`): its `models` tell the pieces.

**Which is kept.** The share within 1 px is taken over the photographs all candidates placed, in
pairs of 50 matches or more; those within 0.3 points of the best stay. Of these, the most
photographs supported by their own matches, give or take the tolerance, then the larger share. A
placing with under 65% of the largest's photographs is left out. So a bent model does not win by
placing a few more; one that places over half as much again does. No absolute limit on the share
serves: on 13 sets it ran from 3.5 to 18% not within 4 px, and moved 0.1 points between sound solves.

**What the pass says.** `sfm.placing` in the stats. Differences under 2% of the extent and 2 degrees,
or in no more photographs than tolerated, are chosen among without a word (`close`). The datasheet
has a sentence for `chosen`, `unconfirmed` (no other try is close to the kept one: the model may be
wrong) and `once`. `check_placing` of `build_from_images` switches the check off, for comparison.
`sfm/colmap` is version 28 and `datasheet/full` 30.

## Alternatives considered

- **A limit on the reprojection error or the share:** neither tells a bent model across sets.
- **Another seed alone** gives the same order, **a forced first pair** no model where it fails, and
  **placing side by side** doubles the memory of mapping.

## Consequences

- A differing set costs two more mappings, four in all at most with the second lens try.
- The memory estimate stands: mappings run one after another (a held earlier model is not measured).
- Two placings that bend alike agree. A first placing that fails outright is not repeated.

## Measured on photographs (2027-01-01)

Two bent solves of delivery_area as the first placing: 477 and 482 mm rms before the last
adjustment, 16 after the check. Ten runs from one's database: the first placing was bent in five, the
kept one in none. 13 ETH3D sets, two solves each: none worse beyond the spread between solves; 5 of
26 went to a third try. Time: 10 to 30% more in most. Measured before pieces were told apart.
