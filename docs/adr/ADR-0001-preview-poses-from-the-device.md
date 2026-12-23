# ADR-0001: Preview poses come from the device where it has them

**Status:** Accepted. Superseded in part by [ADR-0002](ADR-0002-confirm-per-photograph-by-triangulation.md), which replaces the confirmation rule only.
**Date:** 2026-12-23
**TA anchor:** [RC-TA §components/preview-engine](RC-TA.md#components)

## Context

The live preview of [RC-04](../photogrammetry/concept/RC-04-technical-architecture.md) §4.1 builds
its picture by incremental structure from motion: each photograph joins the model by matching, the
device's pose is used to choose pairs and to align a component, and a photograph that does not join
is placed by its prior. With a phone capture (ARKit poses, depth on LiDAR models) this ranks the
weaker source first.

- **Matching registers few phone frames.** RC-P8 ran COLMAP incremental with exhaustive matching on
  every twelfth ARKitScenes `vga_wide` frame: 15/90, 11/106, 21/125, 68/133 and 179/218. The E2E-1
  preview on five rooms (60 photographs each, 2026-12-23) joined 0, 3, 6, 16 and 20 of 60; a photo
  every 0.5 s raised one textured room to 48/60 and a low-texture room only to 16/60.
- **Where it registers, it adds nothing the preview needs.** Joined cameras agree with ARKit to
  1.0–1.4 cm median. Components that disagree (0.3–0.95 m off) are wrong shapes, so the preview hid
  them and labelled their photographs `pending`.
- **The device path is measured against an independent reference.** RC-P10's TSDF from ARKit poses
  and LiDAR depth meets the wall-length limit on 183 of 190 distances against the Faro scans of three
  rooms, and fuses a frame in milliseconds; the preview's matching takes 0.5–0.9 s a photograph.
- **The full pass already trusts the device.** Amendment 1 item 11 of the
  [build plan](../wip/build-plan-e2e-2026-12-22.md) moved `mesh/tsdf` to prior poses after the
  matched poses gave 2,273 pieces and a 4.55 m room. The preview and the full pass disagree about
  which poses are right.
- [RC-01](../photogrammetry/concept/RC-01-vision.md) asks for the handheld scanner and says the
  capture app's own position for each photograph brings the preview closest to it. Its "sparse
  shape, no dense geometry" is written for photographs far apart with no position attached.

## Decision

For a photograph with a usable device pose, the preview places it at that pose, at once, and never
hides it. Where the capture carries depth, the preview's picture is a surface integrated from the
device's poses and depth, the same TSDF the full pass runs. Image matching becomes a check: it marks
a photograph confirmed, reports its agreement with the device, and raises a warning where the two
disagree. The full pass may refine poses with matching and position priors in bundle adjustment.

For photographs without device poses (a DSLR, a GoPro, a drone card) the preview stays incremental
structure from motion, and a camera is drawn only once registered.

## Consequences

- **Positive:** every photograph appears where it was taken, whatever the room's texture; nothing
  moves later; the preview and the full pass draw the same geometry; per-photograph cost drops.
- **Positive:** coverage and gaps can be computed on a surface, not on sparse points (RC-04 §4.1
  step 7).
- **Negative:** the preview inherits the device's tracking error. ARKit drift is not corrected
  live; the agreement check is the only live signal of it.
- **Negative:** without depth (a phone with no LiDAR) the preview has poses but no surface; that
  case keeps sparse points from matching, placed in the device's frame.
- **Neutral:** the agreement thresholds (0.10 m median, 0.30 m max) are not derived from a
  measurement and stay *(proposed)* until the real phone's 12 MP photographs are measured
  (RC-04 §11).

## Alternatives considered

- **Keep matching primary, tune it** (closer photo spacing, more pairs, lower thresholds). RC-P8's
  exhaustive matching is its ceiling on these frames, and low-texture rooms stay below a third.
- **Learned reconstruction (MapAnything) for the preview.** It places every frame (RC-P8) but needs
  a GPU and seconds per batch, and its accuracy on these rooms is no better than ARKit's.
- **Show matching where it registers, the device elsewhere** (the E2E-1 behaviour). Two sources in
  one picture produced overlapping cameras and points that do not line up with the photographs.
