# ADR-0038: A side never photographed is told from the cameras

**Status:** Accepted
**Date:** 2026-12-30
**TA anchor:** [RC-TA §contracts/engine-api](RC-TA.md#contractsengine-api)

## Context

The rough surface of a pass stands only where the solve has points
([ADR-0037](ADR-0037-a-pass-brings-a-rough-surface-with-its-evidence.md)), so a side of a subject
that no photograph shows is not on it, and the advice says nothing of it. For a subject one walks
round it is the advice that matters most. A wrong one sends a person round a wall.

## Decision

The Studio derives it on request from the pass's cameras (`recon.unseen`), only where the pass's up
is known. No stage changes and no stored pass is solved again.

- **The subject** is where the level lines of sight meet, seen from above.
- **The set goes round** when the lines of sight are far from parallel (a wall), at least 60% of the
  photographs look level enough to stand on a side (a flight straight down), at least 55% of those
  have the subject in the width of the picture (a room seen from inside), at least 15% of the sparse
  points lie within 0.6 of the camera distance of the subject (a room photographed across), and
  they cover at least 150 degrees of the circle (a facade taken from an arc). Cameras that lie in a
  plane standing within 10 degrees of upright say nothing: a sweep over the top, or a model whose
  vertical was taken wrongly.
- **The gap** is the widest between the directions of those photographs, so rings at two heights
  count together. It is a side left out from 75 degrees, and from three of the person's own steps.
- **The words are an offer**, with the number of photographs that fills the gap at the person's own
  step, held between 10 and 20 degrees.
- **Something standing there** (sparse points from a little under the cameras' height up, at 0.7 to
  1.0 of their distance, over 40% of the gap) makes the sentence say so and ranks it below the
  parts. No points there says nothing.
- **Nothing is said** where the photographs fell into parts, or 3 or more and 5% of them were not
  placed: they may be of that side.
- From 90 degrees it ranks above the parts few photographs see.
- **Fixed** where the later pass covers the earlier gap, with at least 3 new photographs inside it.

## Alternatives considered

- **Holes in the rough surface.** A side never photographed leaves no surface and no points, the
  same as open air.
- **The preview's live rings.** Most sets have no live preview, and once a pass stands the preview
  says nothing in this block.
- **Say nothing where something stands in the gap.** The points cannot tell a wall from a cupboard
  one can walk past; the person can.
- **The coach's open ring** (`walk-around-not-closed`). It names a share of the circle and no place,
  takes the spot all cameras look at in space, and speaks from 60 degrees of a set 80% inward. It
  stays in the report as it is.
- **"Go round once more, from higher up" for a set taken at one height.** No real set has been held
  against it, so it is not built.

## Consequences

- The limits are first guesses. They are held against one walk round a table, one underwater walk
  round a wreck, ETH3D's rooms and facades and a few other sets, with gaps made by leaving
  photographs out of a finished solve. No person has followed the advice.
- On a long or ragged path the subject's middle moves towards the gap, and the gap is said smaller
  than it is; its middle holds better than its width.
- A gap over 210 degrees, and a walk that looks past the subject in much of its photographs, are
  missed.
- Where the engine takes the vertical wrongly by less than the guard sees, the directions are
  wrong too.
