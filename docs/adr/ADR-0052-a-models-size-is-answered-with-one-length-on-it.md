# ADR-0052: A model's size is answered with one length drawn on it

**Status:** Accepted
**Date:** 2027-01-01
**TA anchor:** [RC-TA §contracts/engine-api](RC-TA.md#contractsengine-api)

## Context

A person who is no surveyor asks of a model: can I trust a length on it? The report answered with
tables of control and check points and their errors
([PRD-0004](../prd/PRD-0004-true-measures.md), "Sharpest threat"). The owner could not read them,
nor a drawing with a map of points in different shapes.

## Decision

The report's first section, and **Size** on the Live page, are one card with two levels.

- **Level 1** is the model with one length drawn on it like a tape measure, one sentence, one smaller
  line and one button. Its states: tested by surveyed points; lined up on surveyed points and tested
  by none; sized by one bar or typed length; two or more lengths, each as the others size it; the
  model's own metres, with what they rest on; and no size. It uses no surveying words and no
  shapes. A surveyed spot that does not fit is always named, in one line, and opened on request.
- **Level 2**, folded under **The numbers**, holds the tested lengths, the check points and the
  scale bars with every word and control they have.

Honesty rules:

- A tested length joins two check points; a control point never ends one. Its model length is under
  the placement fitted without both.
- The count and the worst figure are of every pair of check points that the person has not set
  aside, the doubtful ones too. Nothing is left out by the Studio. A point left out by the person is
  said beside the figure.
- A difference is never shown smaller than it is by more than half of the unit shown; under 1 cm it
  is "less than 1 cm".
- Lengths share their ends and are not independent tests: no percentage or probability is made of
  them.
- Level 1 does not say "accurate" or "accuracy".
- A length or a spot's distance is an error against the survey: it is recorded as served before it
  goes, or not served ([ADR-0050](ADR-0050-points-are-marked-by-hand-and-nothing-of-the-survey-guides-it.md)).
- Lengths are computed by the service, when asked. A pass whose fused surface is in another frame
  than its cameras has none.
- A paired phone gets the count, the worst and one length, with no end made of a hand mark, and no
  button that changes anything. The known lengths of bars are the Studio owner's.

- **The rest of the report is folded** under "All the details" (owner, 2027-01-01). In view stay the
  picture, what is wrong and what to do next. The folded line says how many things the model does not
  know, and a failure to load is said in view: folding hides no problem.

- **Nothing pulls a person towards the nicer figure.** "Leave it out" and "Keep it" look alike, the
  effect on the worst length is said beside them, and so is that the report names what was left out.
  The lengths are counted with the spots they lie between, and where a spot is further off than any
  length is wrong, that is said: a length does not see an error across it.

## Alternatives considered

- **A map of the points**, with a shape and a colour for control, check and far points. It needs the
  words it was drawn to replace, and the owner could not read it.
- **One accuracy figure or a grade.** A median or a letter says nothing of what was measured, and
  claims more than a few points can show.
- **A colour map of error over the surface.** The error is known at the surveyed points only.
- **A still picture on the report.** A length seen from one side can be read as another length.

## Consequences

- The report loads a 3D view: the viewing copy the Live page draws, once it is scrolled into view.
  Without it the sentence stands alone.
- Lengths between far check points say nothing of places far from them all.
- Two lengths that disagree do not say which is wrong; the service names one only from three.
