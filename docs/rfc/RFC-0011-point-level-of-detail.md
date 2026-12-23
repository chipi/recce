# RFC-0011: The point level-of-detail format

> Status · Draft v0.1 · 2026-12-23
> TA anchor · [RC-TA §stack/dense](../adr/RC-TA.md) · §components/studio-ui
> Related · [RC-04 §2.4](../photogrammetry/concept/RC-04-technical-architecture.md) · [RC-05 §6](../photogrammetry/concept/RC-05-design-system.md)
> Closes into · ADR (pending)
> Why this is an RFC · A large cloud needs a level-of-detail format for the scene, and Potree-style octrees, 3D Tiles and a custom format each fit a different delivery path.

## The question

How is a large point cloud streamed to the scene with levels of detail?

Spark renders the splat (RC-P6: a 1,000,000-gaussian splat with a mesh at 59.9 fps on the X3 and 50.0 fps on the iPhone 15 Pro). The format for a point cloud past that size, and for a share's viewer, is open.

## Use cases

- A room's dense cloud in the Studio.
- A share's viewer on a phone.

## Goals

- 60 fps on the M4 Pro and 30 fps on the iPhone for the scene sizes RC-05 §6 names.

## Constraints

C1 (the preview never waits on an export), C5.

## Proposed approach

Prefer an existing permissive format over a custom one: Potree's octree for clouds (BSD-style), 3D Tiles where LOD splats land. Choose by loading the first dense cloud in the Studio's scene. *(proposed)*

## Alternatives considered

- **Potree octree.** Mature for clouds; separate viewer code.
- **3D Tiles.** A standard with LOD splats added in 2026; larger tooling surface.
- **A custom tiled format.** Rejected before evidence: it costs a viewer and a writer for no known gain.

## Trade-offs

An existing format ties the scene to its loader; a custom one ties the project to its maintenance.

## Open questions

- Does the share's viewer use the same format as the Studio?

## Closing evidence

A dense cloud past the scene's point budget loaded through each candidate in the Studio's three.js scene, frame rate and load time recorded on the M4 Pro and the iPhone.

Closing gate: the first scene past the scene's point budget.

## How this closes

An ADR naming the format for clouds and, if different, for shares.

## Links

- [Tools overview](../reference/tools-overview.md)
