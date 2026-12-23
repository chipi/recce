# RFC-0006: When an original must travel

> Status · Draft v0.1 · 2026-12-23
> TA anchor · [RC-TA §constraints/C4](../adr/RC-TA.md) · §contracts/engine-api
> Related · [RC-04 §3.1](../photogrammetry/concept/RC-04-technical-architecture.md) · [RC-01, Open](../photogrammetry/concept/RC-01-vision.md)
> Closes into · ADR (pending)
> Why this is an RFC · Constraint C4 says originals never leave; full-detail texture and range-corrected colour underwater may need them, so the rule has plausible exceptions that need a decision.

## The question

When, if ever, does an original photograph leave the person's disk, and under what consent?

The working set (developed images at the full pass's working resolution, the camera solution, the preview's features and pairs) travels. Full-detail texture and colour corrected by range underwater may need the original or a tile of it.

## Use cases

- A heritage model needs 8K textures from RAW originals.
- An underwater colour correction depends on range per pixel and on the RAW's unclipped red channel (RC-P12).

## Goals

- Keep C4 as the default and name any exception explicitly.
- A person always knows what left, to which machine, and can delete it with a receipt (RC-03 §8).

## Constraints

C4, C6, C1 (the preview never waits on a transfer).

## Proposed approach

Keep originals home. For a stage that needs full detail, send a derived tile at the resolution the stage needs, not the original; if only the original serves, ask per project, name the machine, and record it in provenance. *(proposed)*

## Alternatives considered

- **Never send an original.** Rejected as absolute: it blocks full-detail texture on a rented GPU.
- **Send originals whenever a job asks.** Rejected: it breaks the promise that photographs stay under the person's control.
- **Run texture and colour correction only on the person's machines.** Considered: honest and simple; it leaves heavy texturing to the laptop and home machines.

## Trade-offs

Tiles add a stage and a cache; asking per project adds a prompt.

## Open questions

- Is a derived tile enough for the full-detail texture the first project needs?

## Closing evidence

The first project that needs full-detail texture or range-corrected colour, with the stage run once on tiles and once on originals, and the difference in the product measured.

Closing gate: owner captures. RC-01 decides this with the first project that needs it.

## How this closes

An ADR amending constraint C4 with the exception, or confirming it unchanged.

## Links

- [RC-03 §8](../photogrammetry/concept/RC-03-data-catalog.md)
