# ADR-0055: Photographs of several flights get one GPS height each

**Status:** Accepted
**Date:** 2027-01-01
**TA anchor:** [RC-TA §contracts/agent-stage](RC-TA.md#contractsagent-stage)

## Context

A drone's height reading can be set anew between two flights. Measured on one real set of 146
photographs, two flights nine minutes apart: the second's heights stand 58 m from the first's by
the same cameras, only 84 positions fit one similarity, and the GPS gives no size. Each flight
alone gives the same size within 0.1% (2.1292 and 2.1269 metres a unit).

## Decision

**Only where the plain fit ([ADR-0013](ADR-0013-gps-in-photographs-gives-size-up-and-place.md)) is
refused, or leaves out over 10% of the positions,** the photographs are split into flights and
fitted with one similarity and one height a flight beyond the first. A set whose plain fit works
gets the result it got before, byte for byte.

- **A flight** is one camera's photographs (make, model and body) with no break over 120 s in
  their capture times. The node reads times and camera from its working copies; without times there
  is no split.
- **A flight is judged only if it would pass by itself:** 10 kept positions and 70% of its own,
  size 10 times and width 5 times its miss. Another one is left out and named. Two must be judged.
- **Only the height is a flight's own.** Fitted each alone, the flights agree within 1.5% in size
  and 2 degrees in rotation. With a horizontal offset allowed each, as a test only, the offsets
  agree within 3 m. Otherwise the result is the plain one, and a refusal says how they differ.
- **A drift sideways within that limit is fitted too.** Between two real flights over a theatre 21 m
  across the receiver stood 1.6 m aside: one place for both bent the fit by 1.3%, and the GPS was
  refused. With it all 146 positions fit, and the size is within 0.1% of each flight's own
  (2.1287 against 2.1298 and 2.1277 metres a unit).
- **The jump is not noise:** at least 5 m and 3 times the height's RMS miss, else no split.

The height of the place is the first flight's. The statement says that the reading jumped and that
heights above sea level are not known to better than the jump, and so does the georeference's note.
The uncertainty is the larger of the miss and 2 m over the longest single flight, not the capture.

`sfm/colmap` is version 27 and `datasheet/full` 29. The limits are first guesses, tried on
synthetic flights built to the figures above.

## Alternatives considered

- **Take the heights out of the fit.** A level flight then gives no up.
- **Clusters of heights in place of times.** It splits wherever noise or a wrong join makes a step.
- **An offset in all three directions.** A block of cameras joined in the wrong place would be
  hidden by the offset.
- **Split always.** Sets that work today would change, and each offset takes something from the fit.

## Consequences

- A small jump that the plain fit absorbs as a tilt is accepted as before.
- Positions of a few metres of noise can make a good pair of flights disagree by more than the
  limits; the result is then the refusal of before.
- A straight corridor flight is not judged, so a set of one and a block is not split.
- Decided with it: the raise of the stage version also carries the half pixel of the printed
  markers' corners into `recon.markers.locate`.
