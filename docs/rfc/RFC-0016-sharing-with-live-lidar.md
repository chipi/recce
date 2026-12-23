# RFC-0016: Sharing with live lidar scouting

> Status · Draft v0.1 · 2026-12-23
> TA anchor · [RC-TA §components/station](../adr/RC-TA.md)
> Related · [LL-01 vision](../live-lidar/concept/LL-01-vision.md) · [RC-04 §3](../photogrammetry/concept/RC-04-technical-architecture.md)
> Closes into · ADR (pending)
> Why this is an RFC · Two products may share the gap-list format, the station or the viewer; sharing couples their release cycles, so the choice has alternatives with real costs.

## The question

Do Recce and live lidar scouting share the gap-list format, the station, or the viewer?

Live lidar scouting is a sister product with its own vision and a different engine (lidar odometry, sensor timing, a stream that does not stop). Nothing in Step 0 measured it.

## Use cases

- A robot's operator uses one station for both products.
- A share viewer opens a lidar model.

## Goals

- No coupling that blocks either product's design.

## Constraints

The separation of the two products (owner, 2026-11-29).

## Proposed approach

Share nothing until live lidar has a prototype; then compare the two gap lists field by field. *(proposed)*

## Alternatives considered

- **Share the gap-list format now.** Rejected: the lidar vision has no gap list yet.
- **Share the viewer.** Plausible; unmeasured against a lidar scene.
- **Share the station.** Plausible; the station itself is not built.

## Trade-offs

Early sharing saves duplicate work and binds both products to one format before one is understood.

## Open questions

- What does a lidar gap look like?

## Closing evidence

The live lidar vision's first prototype's outputs, compared with `gaps.json` field by field.

Closing gate: the live lidar vision's first prototype.

## How this closes

An ADR for what is shared, or a note that nothing is.

## Links

- [LL-01](../live-lidar/concept/LL-01-vision.md)
