# RFC-0012: Capture advice: next-best view

> Status · Draft v0.1 · 2026-12-23
> TA anchor · [RC-TA §components/preview-engine](../adr/RC-TA.md) · §contracts/engine-api
> Related · [Gap-list interface](../reference/gap-list-interface.md) · [RC-03 §5.4](../photogrammetry/concept/RC-03-data-catalog.md) · [RFC-0002](RFC-0002-coverage-rule-thresholds.md)
> Closes into · ADR (pending)
> Why this is an RFC · Where to stand next is the engine's job (an agent inventing positions put 0 of 3 shots where a photographer can stand), and several methods can compute a viewpoint.

## The question

How is a viewpoint computed for a gap, and what is an actor profile's shape?

Advice is layered: regions and image evidence first, viewpoints derived per actor (person, robot, drone) and only when scale is metric. In RC-M3 an agent inventing positions put 0 of 3 shots where a photographer can stand and 3 of 3 with the engine's spots.

## Use cases

- A person told where to stand and what to shoot.
- A robot's planner reading `gaps.json` for the next run's capture steps.

## Goals

- A viewpoint a person or robot can reach, that sees the gap, from a useful range and angle.

## Constraints

C3 (the advice states scale), C8 (the engine computes it; faces and agents read it).

## Proposed approach

Sample candidate poses on the reachable free space around the gap, score each by the support and angle it would add, and return the best few with the reason. Profiles set reach and height. *(proposed)*

## Alternatives considered

- **An agent proposes positions.** Rejected: 0 of 3 reachable in RC-M3.
- **A learned next-best-view model.** Not rejected; no permissive model was evaluated.
- **Regions only, no viewpoint.** The MVP; it leaves the person to decide where to stand.

## Trade-offs

Free space needs a surface model; the preview's TSDF gives one for interiors and not for sparse sets.

## Open questions

- How does a viewpoint behave without metric scale?

## Closing evidence

In the first build's room, the second run closing the gaps the first left, using the engine's viewpoints: the share of advised viewpoints a person could reach, and the gaps closed.

Closing gate: the second capture run of the first build (RC-04 §11, item 3).

## How this closes

An ADR naming the method and the profile fields; the gap list's `viewpoint` field follows.

## Links

- [RC-03 §5.4](../photogrammetry/concept/RC-03-data-catalog.md)
