# ADR-0054: Measured shapes are kept in model units and sized when read

**Status:** Accepted
**Date:** 2027-01-01
**TA anchor:** [RC-TA §contracts/engine-api](RC-TA.md#contractsengine-api)

## Context

[PRD-0004](../prd/PRD-0004-true-measures.md), piece 6, adds paths, heights, angles, areas,
volumes and sections to the distance between two points. Its threat is a number that looks true and
is not.

## Decision

- **A table of their own.** `shapes(id, reconstruction, frame, kind, name, visible, shape, result,
  source, created_at)`. `measurements` is unchanged, so no Studio draws a volume as a length. The
  table is made with the first shape and dropped with the last, and the project's schema is 6 only
  between the two: an older Studio refuses the project only while it holds a shape.
- **Bounds.** 200 shapes a project; 2 to 200 spots of a path, 3 to 200 corners of an outline, 3 to
  50 spots of a plane or a floor; 64 KB a shape, 1 MB a result. An archive is judged by the same
  rules, and by the columns.
- **Model units.** `result` holds what came of the mesh with no size. The size in force is applied at
  each read, so a better size changes every figure.
- **The mesh** is the full one behind what the person sees: dense, else fused. In a pass with two
  frames it is the one of the frame the spots were clicked in, else nothing is measured. Its file,
  size and hash are recorded; another file, or another up, works the figure out again. Points, splat
  and the quick preview are refused.
- **Level** is needed for a height above a spot, an angle from level and an area seen from above. It
  comes from three or more spots of floor, or from surveyed points that place the model and have
  check points: the typical check error over the narrower spread of the control points, at most
  2 degrees. No other source of up records how sure it is in a pass (GPS, how the camera was held,
  the path flown, the phone's record), so none gives level. A model that was not turned upright
  gives no volume or section; a dense mesh whose up was not checked gives no level-based figure.
- **Path, height and angle** are answered in the request. **Area, volume and section** run in a child
  with a limit of 6 GB and 600 s, one at a time a project. Killed, out of memory, timed out,
  cancelled, or a Studio stopped in the middle each end in a stated reason, with a retry.
- **Said, not shown as surer than it is.** Over 20% of an outline without surface: no figure. Over
  1%: a volume is a range with no plus-or-minus, an area is of what is there with no plus-or-minus.
  A rough surface: the coarse copy's area. No size: model units. A size from GPS: no
  plus-or-minus. A plus-or-minus comes with what it covers.
- **Who.** The owner adds and changes. A paired phone reads figures and sentences. A share and an
  agent get nothing. One CSV of every distance and shape goes to the owner, and with the owner's
  model export.
- **An earlier pass** takes no new shape. Its shapes are shown, renamed, hidden and deleted.
- No shape reads or writes a surveyed point, a hand mark or the record of what was served
  ([ADR-0050](ADR-0050-points-are-marked-by-hand-and-nothing-of-the-survey-guides-it.md)); the
  size, as for a distance, records what it serves.

## Alternatives considered

- **Add columns to `measurements`.** An older Studio draws every row as a length.
- **Keep figures in metres.** A better size would not reach what was measured before.
- **Take up from the camera record or GPS with an assumed error.** The figure would rest on a number
  nobody measured.
- **A new stage on a node.** A measurement would wait for a node, and change the server's protocol.
- **Create the table in every project.** An older Studio refuses an archive with a table it does not
  know.

## Consequences

- Most passes give level only after three spots of floor are clicked.
- A shape of the quick preview is not possible.
- A result is recomputed after an import only where the mesh differs.
- An older Studio refuses to open, or to import, a project that holds a shape.
