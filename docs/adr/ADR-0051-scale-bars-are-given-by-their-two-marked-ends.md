# ADR-0051: Scale bars are given by their two marked ends

**Status:** Accepted
**Date:** 2026-12-31
**TA anchor:** [RC-TA §contracts/engine-api](RC-TA.md#contractsengine-api)

## Context

A diver or a surveyor lays a bar of known length in the scene, with no code on it
([PRD-0004](../prd/PRD-0004-true-measures.md), piece 4). The person says its length and marks its
two ends by hand, as surveyed points are marked
([ADR-0050](ADR-0050-points-are-marked-by-hand-and-nothing-of-the-survey-guides-it.md)).

## Decision

- **Bars belong to a project.** `references/bars/bars.json` holds `{"format": 1, "bars": [{id, name,
  length, unit, sigma, aside, marks: [{end, run_id, photo_id, sha256, x, y, width, height, at}]}]}`.
  `length` is the text typed, `sigma` how good it is in `unit`, or null. It is read as strictly as
  `marks.json`: at most 50 bars, 2,000 marks and 1 MB. A file that cannot be read gives no size, is
  said, and is not written over.
- **A bar's end is no surveyed point.** It has no role, enters no figure against a survey, and
  nothing is recorded of what was shown. The marking code is the surveyed points' own.
- **Each bar whose ends have a position is one estimate**: metres over model length. Its
  uncertainty adds, in quadrature, the ends' triangulation covariance along the bar and the
  length's own (half its last digit, at most 1%, unless said). A hand mark is taken to be no better
  than 1 px; where the marks of all bars leave more, that is used, widened by its own sampling
  error (1 + 1/√(2n) for n spare measurements: a half more for one bar with two photographs an end). The marks' part is at least
  0.2%, since the cameras' own errors are not in it.
- **Bars are checked against each other.** From two, the report says by how much they differ, and
  the listing gives each bar's length as the others size it. From three, a bar more than two
  standard deviations and 1% from the others is named. It stays in the size until a person sets it
  aside, which is said. Agreement between bars is not called accuracy: "No accuracy check" stays.
  `checked` is true from two known lengths that agree, as for typed distances. The report's
  "Measuring" is then ready beside those words (owner, 2026-12-31): two lengths that agree are
  enough to measure by, and prove no accuracy.
- **Precedence.** Control points come first and the bars are stated as a difference from them, with
  the doubt about the unit beyond 1.2 times. A model with its own metres (exact poses, phone
  positions, GPS, printed markers) keeps them and bars check it, unless the person trusts the known
  lengths for that pass (`PUT /projects/{id}/scale`, `trust: "reference"`). A model without a size
  takes theirs. Bars and typed distances are combined into one estimate, and each is named.
- **State.** `from-bars` wherever a bar is part of the size in force, else as before. `bars` in the
  scale answer holds counts, names of bars and sentences, and is null where the project has none.
- **One frame.** A bar's size is of the cameras' frame. A pass whose fused surface stands in another
  takes no size from bars and says so. The preview takes none.
- **Applied when read.** Nothing of a pass changes but its record, `scale.bars`: what was given,
  the file's hash, the bars used, their factor and uncertainty.
- **Who sees what.** The bar routes are the Studio owner's. A paired phone and an agent read the
  scale answer and a share gets one sentence: no pixel, photograph or position of a mark.

## Alternatives considered

- **Make a bar two surveyed points.** A bar has a length and no coordinates, and its ends would get
  roles and enter figures against a survey.
- **Keep `from-reference` with a count of bars.** Fewer places switch on the state, but the size's
  short name then says "your distance" for a bar.
- **Keep bars in the catalog with the typed distances.** A typed distance belongs to one pass's
  frame; a bar is in the photographs and serves every pass.
- **Drop the bar that disagrees.** The size would change with no one deciding.
- **Call agreeing bars unchecked.** Three bars would then rank below two typed distances.
- **Carry the cameras' uncertainty into each bar.** It needs the solve's covariance; the floor and
  the widening by disagreement stand in for it.

## Consequences

- An older phone app shows `size unknown` for `from-bars`, or `size checked` where two agree.
- A very exact bar is claimed no better than 0.2%, though its marks may be better.
- One bar's error by the cameras' own drift is not seen; a second bar elsewhere in the scene shows
  it.
- A photograph rejected or deleted leaves its marks unused at once and the pass's record behind
  until a bar next changes.
- Run on made scenes only.
