# RFC-0010: The develop module

> Status · Draft v0.1 · 2026-12-23
> TA anchor · [RC-TA §components](../adr/RC-TA.md) · §stack/engine
> Related · [RC-03 §3.2](../photogrammetry/concept/RC-03-data-catalog.md) · [RFC-0014](RFC-0014-benchmark-set.md)
> Closes into · ADR (pending)
> Why this is an RFC · Lens correction can come from profiles or from the reconstruction's own calibration, and the preset format fixes what a saved recipe means for years, so the choices have real alternatives.

## The question

Which libraries correct the lens and match colour, what is the preset format, and how are presets evaluated across scenes?

The develop module is its own module (owner, 2026-11-27). RC-P5 chose the minimal rawpy route: one white balance and one exposure for the whole set registers 14 of 14 with the most even colour.

## Use cases

- RAW from a DSLR or mirrorless camera, set-wide.
- Light groups found and matched across runs.

## Goals

- A set whose colour agrees across photographs.
- Presets saved with every reconstruction that used them.

## Constraints

C5 (darktable and Chemigram are separate programs or out), C3 (provenance records the preset).

## Proposed approach

Start from the rawpy route with set-wide settings; add lens correction from the calibration the reconstruction already solves, and a lens-profile database as a second source; a preset is the develop fields with a name and a version (RC-03 §3.2). *(proposed)*

## Alternatives considered

- **darktable as the pipeline.** Considered: stock darktable on RC-P5's RAW files is neutral; it is GPL, so a separate process.
- **Chemigram.** Registered 7 of 14 photos with dark, yellow-green renders as driven in RC-P5; the cause is not investigated.
- **Camera JPEGs only.** Rejected: underwater colour needs the RAW (RC-P12).

## Trade-offs

Own code gives a stable, testable module and costs lens and colour work that darktable already does.

## Open questions

- How are light groups found without EXIF agreement?

## Closing evidence

Presets compared on the benchmark set: registered share and colour spread per preset, on at least two scenes beyond RC-P5's pipes.

Closing gate: the develop module's build.

## How this closes

ADRs: the lens-correction source; the preset format.

## Links

- [RC-P5 README](https://github.com/chipi/recce/tree/main/prototypes/RC-P5-raw)
