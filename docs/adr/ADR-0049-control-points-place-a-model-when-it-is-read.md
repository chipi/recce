# ADR-0049: Control points place a model when it is read

**Status:** Accepted
**Date:** 2026-12-31
**TA anchor:** [RC-TA §contracts/engine-api](RC-TA.md#contractsengine-api)

## Context

[ADR-0048](ADR-0048-check-points-are-given-to-a-project-and-judged-in-the-studio.md) gives surveyed
points to a project as check points only. [PRD-0004](../prd/PRD-0004-true-measures.md), piece 2,
has some of them give the model its size, up and place. The owner decided the rules below on
2026-12-31.

## Decision

**Roles.** Each point is **control** (fitted), **check** (held back) or **aside** (neither, and
always named). Roles belong to the project, in `references/check_points/roles.json`.

- Candidates are the points seen in two or more photographs by the observations file. The default
  uses surveyed coordinates and labels only, never a model or an error.
- With 10 candidates or fewer all are control. From 11, `round(n/3)` are check. They are ordered by
  farthest-point sampling from the one farthest from the middle, ties by label; the first four are
  control, and the check points are taken at even steps through the rest.
- A role, once kept, stays. A replaced file keeps the roles of the labels it still holds and assigns
  new labels only; a label whose coordinates changed is named. A check point a pass cannot use never
  turns a control into a check or the reverse.
- A person may change any role or hold none back. The report says the choice was changed by hand and
  names what differs from the default.

**Placement.** The plain least-squares similarity onto **all** usable control points, none dropped.
It needs three usable ones not nearly on a line. Nearly on a line gives the size only. Left over
above 20% of the points' spread gives nothing.

**Figures.** With check points, the first figure is the error at them: typical (median), largest,
count; no control error stands beside it. With none held, four or more controls give each point's
error from a fit that left it out, and the report says "Placed, not checked". A point more than
three times the typical error of its role is named and stays.

**One size.** While placed, the points give the size over markers, typed distances, GPS and phone
poses, each stated as a difference, measured against the pass's scale without the points. A
measurement's "±" comes from the check error over the points' spread, and is absent when nothing
checks. With the unit unknown the points give up and place, and no metres. A survey whose up points
opposite to the cameras' up is said, and its up is not applied.

**Applied when the model is read.** The service computes the placement on request. No file of a pass
changes except its record ([ADR-0042](ADR-0042-a-pass-records-everything-that-was-chosen.md)),
which names the roles, the files' hashes, the unit, the similarity and the figures.
`survey = origin + s · R · model + t` in float64. The origin and every map coordinate stay with the
Studio's owner: a paired phone, a share and an agent get figures and counts only. Removing the
points, or turning placement off, returns the model to what it was.

**From now on.** Giving the files places the model at once. A project that already has check points
is not placed until the person presses "Place the model"; replacing its files does not place it.

**Downloads** stay in the model's own frame. An exported model of a placed pass carries
`placement.json` (a 4x4 matrix from the files' coordinates, the origin, the unit and a sentence on
the frame).

## Alternatives considered

- **Apply the points in the camera solve on the node.** A file that arrives late would need a new
  pass. It belongs with points inside bundle adjustment (PRD-0004, piece 7).
- **Rewrite the products in the Studio.** It breaks their hashes and means transforming splats.
- **A robust fit for placement.** It drops a bad control point without saying so.
- **Hold back the first or last labels.** Labels follow the order of surveying, so the held points
  sit on one side.
- **Choose check points by their error.** The figure then describes the choice, not the model.

## Consequences

- Downloaded files keep the model's frame. The plan, the rough surface and the advice keep the
  pass's own vertical; the floor grid is not drawn where the points give another up.
- A share and the phone show figures only.
- A check figure says nothing about places far from the check points.
- Figures differ from ADR-0048's: a fit that leaves a point out now leaves out that point alone, by
  plain least squares. ADR-0048's robust fit of six points or more could leave other points out too.
  The ruler is version 0.7.
- A placed pass is computed again for each change of a role, and its record is rewritten for every
  full pass of the project.
- The phone's app reads the state `from-points` from this version on; an older app says "size
  unknown" for it, or "size checked" where a check point checks it.
- The decision changes with points inside the camera solve.
