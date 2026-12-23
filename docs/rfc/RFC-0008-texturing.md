# RFC-0008: Texturing quality

> Status · Draft v0.1 · 2026-12-23
> TA anchor · [RC-TA §stack/dense](../adr/RC-TA.md)
> Related · [RC-04 §2.3](../photogrammetry/concept/RC-04-technical-architecture.md) · [tools overview](../reference/tools-overview.md)
> Closes into · ADR (pending)
> Why this is an RFC · The owner's complaints are blurry textures and colour seams; whether the permissive default is good enough or texturing is built is a choice with real alternatives and a licence boundary.

## The question

Is mvs-texturing good enough against the owner's seven complaints, or is texturing built?

RC-P4 textured the courtyard with mvs-texturing in 52.5 s: 16.2% of faces unseen, 89.2% of the textured area from one photograph, a median texel of 10.2 mm on seen faces, seam colour difference median ΔE 2.48 against 2.14 inside patches. The numbers are a first measurement; whether they are good enough is not judged.

## Use cases

- A heritage model with fine surface detail.
- A game asset with a clean atlas.

## Goals

- A texture whose seams and blur the person does not notice at the viewing distance.
- A permissively licensed path.

## Constraints

C5 (OpenMVS is AGPL: a separate program at most), C7.

## Proposed approach

Keep mvs-texturing as the default stage and judge it on the benchmark set against the owner's complaints. If it fails, evaluate a projective texturing of our own on the TSDF mesh with xatlas for the atlas. *(proposed)*

## Alternatives considered

- **OpenMVS texturing.** Rejected as a library: AGPL-3.0, plug-in only.
- **Build texturing now.** Rejected before evidence: mvs-texturing has a first number and is BSD-3.
- **Colour from vertices or the splat only.** Considered: no atlas at all; it cannot meet a game asset's need.

## Trade-offs

Building texturing buys control over seams and costs a stage to maintain; keeping mvs-texturing is free and fixed.

## Open questions

- Does the atlas need a de-lighting pass for game assets?

## Closing evidence

Texel size, single-photograph share, hole share and seam ΔE on the benchmark set's textured meshes, judged against targets the owner sets, with a few meshes shown to the owner.

Closing gate: the first build with a textured product.

## How this closes

An ADR confirming mvs-texturing as the stage or opening its replacement.

## Links

- [Step 0 close-out, the seven complaints](../reference/step0-closeout-2026-11-27.md)
