# RFC-0014: The benchmark set

> Status · Draft v0.1 · 2026-12-23
> TA anchor · [RC-TA §constraints/C3](../adr/RC-TA.md) · §stack/gate
> Related · [RC-03 §6](../photogrammetry/concept/RC-03-data-catalog.md) · [RFC-0002](RFC-0002-coverage-rule-thresholds.md) · [RFC-0013](RFC-0013-recipe-selection.md)
> Closes into · ADR (pending)
> Why this is an RFC · Recipe changes are gated on measured scores, and the set that gates them holds private photographs, so what it contains and where it lives are decisions with alternatives.

## The question

Which captures form the benchmark set, how are their reference dimensions measured, which metrics gate a recipe change, and where does the set live?

The set starts with the first build's room and its tape-measured dimensions. It holds private photographs, so it cannot be committed.

## Use cases

- A recipe change is accepted or refused on measured scores.
- A regression in scale error is caught before a release.

## Goals

- A gate a person can run in a night on their machines.

## Constraints

C5 (no data in the repository), C3.

## Proposed approach

Start with the first build's room (at least five tape-measured dimensions), RC-P10's public rooms with their Faro references and one drone scene; gate on registered share, scale error and the coverage curve; keep the set in the private data repository next to the owner's data. *(proposed)*

## Alternatives considered

- **Public datasets only.** Safe to share; it lacks the owner's cameras, so it cannot gate their recipes.
- **The owner's captures only.** Representative; not reproducible by anyone else.
- **A mix, with the private part gated locally.** Proposed.

## Trade-offs

A mixed set is reproducible in part and fully representative only for the owner.

## Open questions

- Which metric alone fails a recipe change, and which only warns?

## Closing evidence

The first build's room measured with a tape on at least five dimensions, scored by the proposed metrics, plus a rerun showing the metrics separate a good recipe from a deliberately degraded one.

Closing gate: the first build's room (RC-04 §11, item 5).

## How this closes

An ADR naming the set, the metrics, the gate rule and where the set lives.

## Links

- [Public datasets](../reference/public-datasets.md)
