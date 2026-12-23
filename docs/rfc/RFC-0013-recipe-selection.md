# RFC-0013: Recipe selection

> Status · Draft v0.1 · 2026-12-23
> TA anchor · [RC-TA §components](../adr/RC-TA.md) · §stack/engine
> Related · [RC-03 §3.3](../photogrammetry/concept/RC-03-data-catalog.md) · [RFC-0014](RFC-0014-benchmark-set.md)
> Closes into · ADR (pending)
> Why this is an RFC · The engine proposes a recipe from evidence; which evidence, and how sure it must be before choosing unasked, are product-shaping decisions with alternatives.

## The question

Which evidence drives the proposed recipe, and how confident must it be before the engine chooses without asking?

Evidence candidates: EXIF and XMP, image count, sequence, priors, a tagged capture type. The first build proposes `object-walkaround` and `interior` and says why.

## Use cases

- A phone object walk-round.
- A room.
- A drone set with RTK priors.

## Goals

- A recipe the person can read, override and compare (RC-M4).

## Constraints

C3 (the recipe is saved with the reconstruction), C8.

## Proposed approach

Rules over the evidence first, each stating its reason, with the person's override recorded; ask when no rule reaches a stated confidence. *(proposed)*

## Alternatives considered

- **Always ask.** Rejected: it defeats the opinionated default.
- **A classifier over image statistics.** Not rejected; no labelled set exists to train on.
- **A tagged capture type only.** Simple; it asks the person to know the recipe's vocabulary.

## Trade-offs

Rules are legible and brittle at the edges; asking is robust and slows the first use.

## Open questions

- What confidence floor lets a rule act unasked?

## Closing evidence

Recipe proposals on the owner's first captures and the benchmark set, each compared with the recipe the owner would choose, with agreement and the cases where a rule was wrong.

Closing gate: owner captures.

## How this closes

An ADR listing the evidence order and the confidence floor.

## Links

- [RC-04 §12 context](../photogrammetry/concept/RC-04-technical-architecture.md)
