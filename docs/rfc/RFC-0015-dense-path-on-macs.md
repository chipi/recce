# RFC-0015: A dense path on Macs

> Status · Draft v0.1 · 2026-12-23
> TA anchor · [RC-TA §stack/dense](../adr/RC-TA.md) · §constraints/C2
> Related · [RC-04 §2.3](../photogrammetry/concept/RC-04-technical-architecture.md)
> Closes into · ADR (pending)
> Why this is an RFC · A Mac has no COLMAP dense path and no gsplat; a portable path, a Metal splat, or sending dense work out are plausible and change what the laptop alone delivers.

## The question

Does a Mac get a portable dense path (Metal or CPU), or does dense work always go to a CUDA or HIP agent?

On the laptop alone the full pass is registration, a Brush splat and a mesh fused from the depth the capture app recorded, if any. Brush (Apache-2.0, wgpu: Metal, Vulkan) is untested in Step 0, headless mode included.

## Use cases

- A Mac user with a phone's depth maps and no GPU box.
- A photographs-only set on a Mac.

## Goals

- The laptop alone delivers the best product its hardware allows (C2).

## Constraints

C2, C7.

## Proposed approach

Keep depth fusion (TSDF) as the laptop's mesh path; verify Brush on Metal and headless; evaluate a portable multi-view stereo on a public scene only if a photographs-only Mac case matters. *(proposed)*

## Alternatives considered

- **Always send dense to an agent.** Simple; it breaks the laptop-alone promise for photographs-only sets.
- **A CPU PatchMatch.** Slow; unmeasured.
- **A Metal implementation of PatchMatch.** Our own work; none evaluated.

## Trade-offs

Depth fusion is fast and needs depth; the other paths work from photographs and cost more.

## Open questions

- How good is a TSDF mesh from phone depth against a PatchMatch mesh on the same room?

## Closing evidence

The first build run on a Mac: the TSDF mesh and the Brush splat for the room, scored against the tape-measured dimensions, with the photographs-only case recorded as unmet or met.

Closing gate: the first build on a Mac.

## How this closes

An ADR stating what the laptop alone produces for each input kind.

## Links

- [Tools overview](../reference/tools-overview.md)
