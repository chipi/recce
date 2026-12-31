# ADR-0048: Check points are given to a project and judged in the Studio

**Status:** Accepted
**Date:** 2026-12-31
**Superseded in part:** [ADR-0049](ADR-0049-control-points-place-a-model-when-it-is-read.md) supersedes "check
points only": some points place the model.
**TA anchor:** [RC-TA §contracts/engine-api](RC-TA.md#contractsengine-api)

## Context

The report says that no accuracy check was made, and surveyed points are read only by the accuracy
tool from the command line. The computing that tool does is what a person needs
([PRD-0004](../prd/PRD-0004-true-measures.md), piece 1). The risk the PRD names is a figure that
looks true and is not: an error left over at the points a fit used is small by construction.

## Decision

- **The two files belong to the project**, kept as given under `references/check_points/`, with the
  unit the person names (`m`, `mm`, `ft`, `unknown`). A backup and an export carry them.
- **The Studio's service computes the result on request** from a full pass's stored cameras, with
  the ruler's own functions, and keeps it in memory per pass and files. Nothing of a pass is
  rewritten, no stage version changes and nothing runs on a node.
- **The points are check points only.** They do not size, move or turn the model.
- **The figure is the error at each point from a fit that left it out**: median, largest and count.
  It needs four usable points. With three there is a fit and no figure; the error left over at the
  points of that fit is not shown.
- **A point more than three times the median is named**, and stays in the figures.
- **The model's own size is compared** with the points' where the model has one and the unit is
  given. Where it has none, the report says that the fit sized it for this check only.
- **The result is shown where it arises**: each point on the photographs that see it (given, model
  and survey marks on a region cut from the picture the pass was made from) and on the model at its
  triangulated position, coloured by its left-out error. No figure is computed for this beyond the
  pixel distance between two marks.
- A datasheet as the Studio serves it, a share and the agent's quality view carry the result as one
  line in place of "No accuracy check"; without a figure the line says why there is none.
- **The one line carries what the report says of the model's size**, in the same words: how much
  larger or smaller it is than the points say, or that the fit sized it for this check only. No
  agreement of sizes is said finer than a left-out point's typical error across the points' spread.
- **A model that does not fit the points is said as that**, with the size of the misfit, and not as
  missing data. Points that lie nearly on a line are warned of.
- **With fewer than six usable points all of them are fitted** by least squares: the robust fit's
  three of a triple are then more than half of the points, and which three it keeps is chance.

## Alternatives considered

- **Compute in the datasheet stage.** Points given after a pass would need the pass run again, and a
  node would hold the survey.
- **Keep the points with a pass.** They describe the place, not one reconstruction of it.
- **Show the residual of the fit to all points.** It reads as accuracy and is not one.
- **A second implementation in the service.** Two figures for one thing drift apart.

## Consequences

- The service reads a project's photograph records and a pass's cameras to answer, and the first
  answer for a large set of points takes seconds. The files are bounded: 1 MB each, 200 points,
  20,000 observations.
- A point given twice, or in one photograph twice, is refused, by the ruler too.
- A region of a photograph is served at up to its full detail, decoded anew on each request, and
  the printed scale sheet is looked for again when asked, because the pass keeps no corners. That
  look is stated as its own, not the pass's record.
- The ruler's figures for check points change (which points are fitted, one photograph under two
  names counts once, duplicate labels and names are refused, numbers are read strictly and may
  reach 1e11), so the ruler is version 0.6 and earlier scorecards are measured again.
- One computation at a time runs for a project, and a result is kept until the files, the pass or
  the records of the photographs it rests on change.
- A kept file that cannot be read is said in fixed words: an exception's own text can name a
  folder, and the line reaches a share.
- The figure holds for the photographs and points given. It says nothing of parts of the model far
  from them.
- Control points, which place the model, are a later piece.
