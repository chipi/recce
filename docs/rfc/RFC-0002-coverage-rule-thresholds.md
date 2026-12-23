# RFC-0002: The coverage rule's thresholds

> Status · Draft v0.1 · 2026-12-23
> TA anchor · [RC-TA §components/preview-engine](../adr/RC-TA.md) · §constraints/C3
> Related · [RC-03 §6](../photogrammetry/concept/RC-03-data-catalog.md) · [RC-03 §5.4](../photogrammetry/concept/RC-03-data-catalog.md) · [RFC-0014](RFC-0014-benchmark-set.md)
> Closes into · ADR (pending)
> Why this is an RFC · Where light, shadow and hatching fall, and when a region becomes a gap, are decisions with alternatives (one rule, a rule per purpose, a learned rule), and each changes what the person is told to re-shoot.

## The question

Which values of support, range and triangulation angle make a region covered, thin or missing, and does one rule serve every purpose?

Support is the number of frames that saw a surface, log-scaled to 32 and discounted for one-sided views (RC-03 §6). RC-M2 measured that surfaces no frame saw are 52.4 mm from the reference scan and those seen by 32 or more frames 14.7 mm. The thresholds that set the overlay and the gap list are the mock-up's; the gap kind `thin_angle` uses 15 degrees as a placeholder.

## Use cases

- A person decides from the overlay whether to shoot again.
- A robot's planner reads `thin_angle` and `few_photos` gaps as the next run's capture steps.
- A project's purpose is `measurement`, `web_viewing`, `robot_localisation` or `game_asset`, and the tolerance differs by purpose.

## Goals

- A threshold the datasheet can defend against a reference.
- A gap list that neither floods the person with minor gaps nor hides a weak region.

## Constraints

C3 (every result states its coverage). The same rule feeds the overlay, the gap list and the datasheet, so they cannot disagree.

## Proposed approach

Fit the thresholds to measured error. *(proposed)*

1. On reference scans (RC-P10's Faro rooms and the first build's tape-measured room), plot surface error against support, range and angle.
2. Set the covered and thin boundaries where the error crosses each purpose's tolerance: 2% or 2 cm for walls in `measurement`.
3. Keep one rule with a per-purpose threshold table, not a rule per purpose.

## Alternatives considered

- **Keep RC-M2's thresholds.** Rejected: they were set on one mock-up's data, with no reference for the angle.
- **A different rule per purpose.** Rejected for now: it multiplies the overlays the person must learn; a threshold table per purpose keeps one rule.
- **A learned threshold per recipe**, fitted from the benchmark set. Not rejected, deferred until [RFC-0014](RFC-0014-benchmark-set.md) has a set to fit on.

## Trade-offs

Strict thresholds produce more gaps and more re-shooting; loose ones let weak regions pass and the datasheet's accuracy statement weakens.

## Open questions

- Is the angle rule's 15 degrees right for interiors and for underwater?
- Does support from depth maps (the TSDF's views) and support from sparse points need separate thresholds?

## Closing evidence

Error-against-support, range and angle curves on at least two reference scans, one of them the first build's room measured with a tape, showing where the error crosses each purpose's tolerance.

Closing gate: the first build (RC-04 §11, item 5), against reference scans.

## How this closes

One ADR, "The coverage rule", with the threshold table by purpose; RC-03 §6 and §5.4 cite it and their open item closes.

## Links

- [RC-03 open item 2](../photogrammetry/concept/RC-03-data-catalog.md)
- [RC-05 open item 4](../photogrammetry/concept/RC-05-design-system.md)
