# ADR-0050: Points are marked by hand, and nothing of the survey guides the hand

**Status:** Accepted
**Date:** 2026-12-31
**TA anchor:** [RC-TA §contracts/engine-api](RC-TA.md#contractsengine-api)

## Context

Surveyed points often come with no file of where each is seen
([PRD-0004](../prd/PRD-0004-true-measures.md), piece 3). A person then marks them. A mark placed
where the software says the surveyed point is pulls towards the answer, and a model so marked
cannot be checked by it.

## Decision

- **The points may be given alone.** The observations file may be empty or absent. Until something
  is marked the report says how many points wait, and nothing is placed or checked.
- **Hand marks have their own file**, `references/check_points/marks.json`:
  `{"format": 1, "marks": [{label, run_id, photo_id, sha256, x, y, width, height, at, shown,
  after_figure}], "seen": [label], "removed": [label]}`. `x` and `y` are pixels of the observations file's frame. A mark
  belongs to a photograph's run and id, never its name, and holds the bytes and size it was made
  on. It is read as strictly as `roles.json`, at most 2,000 marks and 1 MB.
- **A hand mark wins** over the file's row for the same point and photograph. The row is listed as
  replaced and returns when the hand mark goes. A new observations file replaces only the file's
  marks. A new points file keeps the hand marks of labels that are gone, unused and listed.
  Removing the points removes the marks.
- **A mark that no longer fits is kept and not used**, with the reason: the photograph deleted,
  rejected, not placed in the pass, or changed in bytes or size.
- **Roles never follow hand marks.** A project whose points come with a file keeps
  [ADR-0049](ADR-0049-control-points-place-a-model-when-it-is-read.md): roles among the points the
  file sees twice. Every label has a role where the points were given with no observations, or once
  a hand mark exists for a label the file does not see twice: the other labels are then filled in by
  the same farthest-point rule, from coordinates and labels, whichever label was marked and in
  whatever order. The roles ADR-0049 gives stay as they are.
- **Independence.** No marking route returns or uses, for anything drawn in a photograph, a
  surveyed position, a pixel or photograph order derived from one, or an error against the survey.
  Guides come from the point's own marks and the cameras. The surveyed coordinates only order the
  points to mark.
- **The server records what it showed**: `shown` is `none`, `line` or `ring` from the marks before
  this one, and a changed mark keeps the most it was shown.
- **A check point changed after its error was served is recorded.** Each answer that carries a
  point's error against the survey (the report, the datasheet, the point's photographs) puts the
  label in `seen` before it goes. A mark made or moved on such a check point has `after_figure`; one
  removed puts the label in `removed`. Removing marks clears neither list. A figure that could be
  computed and was served to nobody sets nothing. Where the points place nothing, every point is a
  check point.
- **The report says it**, in counts and words: marked by hand or from the file, check points marked
  again after their error could be seen, marks made with the point's place shown, and points not
  yet marked. The pass's record holds the marks' hash.
- **Marks stay with the Studio's owner.** A phone, a share and an agent get counts and words. A
  backup and an export carry the file; run and photograph ids survive an import.

## Alternatives considered

- **Add hand marks to `observations.csv`.** A replaced file would drop them, and names do not say
  which of two photographs was marked.
- **Flag once the error could be computed.** Marking the controls first would flag nearly every
  check point, though nobody had seen a figure.
- **Choose roles from the points marked so far.** The split would follow the order of marking.
- **Guide by the surveyed position once the model is placed.** Faster to mark, and the check is lost.
- **Let the page say what it showed.** A record the client writes proves nothing.

## Consequences

- A mark's answer triangulates single points; the figures and records are computed after it.
- The first hand mark on a label the file does not see twice can turn a model with no check
  point into one whose check points are still to be marked: "placed, not checked" until they are.
- Reading the report writes `marks.json`, also for a project that has no hand mark.
- Removing the points forgets what was served.
- `observations.csv` can be downloaded merged. A hand mark on a photograph whose source name another
  shares cannot be written there and is counted.
