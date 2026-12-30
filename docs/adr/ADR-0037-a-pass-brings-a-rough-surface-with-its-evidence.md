# ADR-0037: A pass brings a rough surface with its evidence

**Status:** Accepted
**Date:** 2026-12-30
**TA anchor:** [RC-TA §contracts/agent-stage](RC-TA.md#contractsagent-stage)

## Context

After a first look the person needs to see where they are and where photographs are missing, while
they are still at the place. The owner approved an action plan drawn on a rough surface on
2026-12-30. A first look of photographs without a preview names no place at all: the solve's tracks,
which say which photographs see which point, are not kept.

A surface made from the solve's own points alone (outliers removed, normals turned towards the
photographs that see them, Poisson, cut back where no point stands) reads clearly, takes seconds and
is a few megabytes.

## Decision

- **`sfm/colmap` makes it, with every solve that has enough points**, as the optional output
  `rough_ply`. The stage holds the tracks. `datasheet/full` is given no tracks: its inputs would
  have to include the whole undistorted set, on a node chosen for 3 GB.
- **The stage's version does not change.** A new version solves every stored set again. A stored
  solve from before has no surface, and every solve of new photographs has one.
- **It is made by a program of its own** (`python -m recon.rough`), so that a fault in the library
  or a kill for memory takes that program and not the solve. No pass fails for want of it.
- **Each vertex carries its evidence:** how many photographs see the eight points around it, the
  widest angle between their rays, and one of those photographs (an index into the pass's cameras).
  The file is a binary PLY that a viewer reads as a coloured mesh.
- The datasheet names it in `rough` (file, hash, size), not among `products`: it is no result to
  export or share.
- **The Studio derives the places** from the surface and the pass's cameras when asked. The limits
  are first guesses, and a changed limit applies to stored passes without a new solve.

## Alternatives considered

- **Make it in the datasheet's step.** Cheaper to change, but that step has no tracks, and the at
  most 20,000 points it could be given say nothing of who sees them.
- **A stage of its own.** A node from before would not offer it, and every recipe, its cache and
  its failure rules would grow for a few seconds of work.
- **Evidence from the dense mesh.** It exists only after a dense mesh was asked for and made, not
  after a first look.
- **Store the tracks instead.** Megabytes to tens of megabytes that every reader would turn into
  the same surface.

## Consequences

- The surface stands only where the solve has points. A side of the subject that no photograph
  shows is not on it, and the advice cannot send the person there.
- An older server refuses a result with an output it does not know, and with it the whole solve. A
  node sends the surface only to a server whose health lists `rough_surface`; a pass on an older
  server has none.
- The camera solve takes seconds longer: see [RC-TA](RC-TA.md#contractsagent-stage).
- The limits of a weak part (at most four photographs, or less than 10 degrees between them, less
  for what is farther than usual) and of a place are first guesses, held against a few sets and no
  real return to a place.
