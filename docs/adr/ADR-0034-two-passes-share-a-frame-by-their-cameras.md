# ADR-0034: Two passes are brought into one frame by their cameras, in the Studio's service

**Status:** Accepted
**Date:** 2026-12-29
**TA anchor:** [RC-TA §contracts/engine-api](RC-TA.md#contractsengine-api)

## Context

[Compare in 3D](../uxs/UXS-0001-compare-two-passes.md) flips between the models of two passes under
one camera. Each pass of photographs alone has its own origin, turn and size.

## Decision

- The link is the photographs both passes placed, matched by run and photograph, never by order.
- The later pass is fitted onto the earlier one by a similarity of their camera centres, with the
  robust fit and the limit that already bring the preview onto a pass (least median of squares, error
  at most 0.2 of the cameras' spread).
- The Studio's service computes it, at `GET /projects/{id}/passes/alignment`; the browser applies the
  matrix. Where there is no fit the answer says why, with the figures.
- Everything is shown in the earlier pass's frame, so the earlier pass's size and up hold. Where only
  the later pass determined up, the view takes it, turned into that frame.

## Alternatives considered

- **Fit in the browser.** A second robust fit to keep in step with the engine's.
- **Fit the surfaces.** It needs both models loaded and hides the changes a person looks for.
- **Order of the cameras in each file.** A pass that placed one photograph fewer pairs the wrong ones.

## Consequences

- A difference of a few millimetres can be the fit and not a change.
- Passes that share fewer than three photographs, or whose shared cameras lie on a line, are not
  lined up. Two passes at the phone's poses are the exception: they share its frame, and are drawn as
  they are.
