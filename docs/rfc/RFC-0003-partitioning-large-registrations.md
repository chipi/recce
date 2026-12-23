# RFC-0003: Partitioning large registrations

> Status · Draft v0.1 · 2026-12-23
> TA anchor · [RC-TA §components/server](../adr/RC-TA.md) · §stack/registration
> Related · [RC-04 §2.2](../photogrammetry/concept/RC-04-technical-architecture.md) · [RFC-0005](RFC-0005-when-renting-pays.md)
> Closes into · ADR (pending)
> Why this is an RFC · A registration of 1,500 high-resolution photographs may not fit one machine in a day; how to cut the view graph and merge the pieces has several plausible answers that trade accuracy against parallelism.

## The question

How is a large registration cut into clusters, solved on different machines and merged, and does GLOMAP's global approach change the answer?

The central bet is that splitting the expensive work across machines beats the best single machine after transfer costs. RC-P1 measured GLOMAP at 3 to 4 times faster than incremental mapping with the same pose accuracy and about twice the reprojection error (1.9 to 2.9 px against 1.1 to 1.3 px), cause unknown. Registering 38 full-size images peaked at 28 GB resident memory on the M4 Pro; 500 is untested.

## Use cases

- A diver's 1,500 RAW photographs of a wreck that will not assemble on a laptop in a day.
- A drone survey of several flights, registered per flight and merged.

## Goals

- Merged poses that match a single-machine run within 0.1 degrees of rotation and 0.1% of the scene's extent in position (the RC-P7 criterion).
- A cut that a render agent can solve with only its slice's images.

## Constraints

C4 (originals stay home; a cluster's working images travel), C7 (any hardware), C2 (the laptop alone still registers a set that fits it).

## Proposed approach

Cluster the view graph, solve each cluster independently, merge through the images the clusters share, then run a global bundle adjustment. *(proposed)* The preview's pairs seed the graph (RC-04 §4.3). The cut and the merge are tested first on COLMAP's Graham Hall set (1,273 images) against a single-machine run.

## Alternatives considered

- **No partition: one machine always.** Rejected as the default: it is the baseline the bet measures against, and it fails on memory beyond a few hundred full-size images.
- **Spatial tiles with overlap.** Considered; unmeasured.
- **GLOMAP's global solve on the whole graph, parallel only in matching.** Plausible: the matching is the parallel part today. It does not reduce the mapper's memory.
- **A distributed bundle adjustment.** Not evaluated.

## Trade-offs

Merging through shared images costs accuracy at the seams and needs overlap, which means some photographs are sent to two machines.

## Open questions

- How much overlap between clusters keeps the 0.1% criterion?
- Does the clustered solve keep GLOMAP's speed advantage or lose it to the merge?

## Closing evidence

RC-P7's registration half: the set cut into clusters solved on different machines and merged, poses within 0.1 degrees and 0.1% of the extent of a single-machine run, with wall-clock and transfer time recorded against the fastest single machine.

Closing gate: RC-P7 (run in the build after the first build, RC-04 §11).

## How this closes

One or two ADRs: the cut and the merge rule; whether the full pass partitions by default or on a size threshold.

## Links

- [RC-brief, RC-P7](../photogrammetry/concept/RC-brief.md)
- [GPU rental spec](../reference/gpu-rental-p7.md)
