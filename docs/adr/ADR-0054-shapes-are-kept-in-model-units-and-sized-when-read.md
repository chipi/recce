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
  comes from three or more spots of floor, on any mesh, or from surveyed points that place the model
  and have check points: the tilt of the fit from the control points' spread and the check points'
  errors (`similarity.tilt_degrees`), at most 2 degrees. No other source of up records how sure it is
  in a pass (GPS, how the camera was held, the path flown, the phone's record), so none gives level.
  A model that was not turned upright, and a dense mesh whose up was not checked, give no volume or
  section; on such a dense mesh level comes from floor spots only.
- **Path, height and angle** are answered in the request. **Area, volume and section** run in a child
  with a limit of 6 GB and 600 s, one at a time a project. Killed, out of memory, timed out,
  cancelled, or a Studio stopped in the middle each end in a stated reason, with a retry.
- **One surface is counted** by an area and a volume: the one the outline's corners lie on, joined
  through triangles inside the outline and the depth band. Another surface over or under it is left
  out and said. A joined surface that lies over itself, or corners on no surface, leave no
  plus-or-minus and say so.
- **Said, not shown as surer than it is.** Over 20% of an outline with nothing counted, or lying over
  itself: no figure. Over 1% with nothing counted: a volume is a range with no plus-or-minus, an area
  is of what is there with no plus-or-minus. Each hole is filled level with the surface round it, and
  the words say that a deeper pit or a higher peak inside it is not covered; one hole wider than a
  third of the outline's own width gives no range. A rough surface: the coarse copy's area, with the
  model's own beside it. No size: model units. A size from GPS: no plus-or-minus. A plus-or-minus
  comes with what it covers.
- **Drawn as counted.** The result holds the counted cells with their heights, the flat base and
  the band, and the page draws those and no guess of its own. A stored result is bounded field by
  field where it is read.
- **Who.** The owner adds and changes. A paired phone reads figures and sentences. A share and an
  agent get nothing. One CSV of every distance and shape goes to the owner, and with the owner's
  model export.
- **An earlier pass** takes no new shape. Its shapes are shown, renamed, hidden and deleted.
- No shape reads or writes a surveyed point, a hand mark or the record of what was served
  ([ADR-0050](ADR-0050-points-are-marked-by-hand-and-nothing-of-the-survey-guides-it.md)); the
  size, and level taken from the points, record what they serve only when a figure that rests on
  them goes out.

## Alternatives considered

- **Add columns to `measurements`.** An older Studio draws every row as a length.
- **Keep figures in metres.** A better size would not reach what was measured before.
- **Count the highest surface over each cell.** A roof or a rock above level ground is then a heap.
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
