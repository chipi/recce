# ADR-0056: A poor pass tries the other lens type, and every piece of the preview counts

**Status:** Accepted
**Date:** 2027-01-01
**TA anchor:** [RC-TA §contracts/agent-stage](RC-TA.md#contractsagent-stage)

## Context

Measured on one real set: 571 underwater photographs from two action cameras of one maker, 290 and
281, lens `auto`. The live preview, as a normal lens, placed all 571 in two pieces that do not
connect. The full pass took a fisheye from the maker's name, placed 61 in the largest of 23 pieces
and delivered a poor result.

[ADR-0021](ADR-0021-the-preview-is-evidence-for-the-full-pass.md) counted the preview's largest
piece alone (290 of 571, under 65%), so the normal lens was not tried first.
[ADR-0018](ADR-0018-a-guessed-fisheye-is-placed-again-as-a-normal-lens.md) tried the other type only
after no model or a handful.

## Decision

This supersedes those two rules of ADR-0021 and ADR-0018; the rest of both stands.

- **The preview's evidence counts every piece of more than 5 photographs.** The solve's document
  has `placed_photos`, the photographs in such pieces, beside `placed`, which keeps its meaning.
- **Each maker-guessed camera is judged by its own photographs:** it is tried as a normal lens
  first where over 5 and at least 65% of them are listed. A document without the list is read as
  before.
- **A guessed lens type is also tried as the other where the largest model holds under 65% of the
  photographs**, on the matches already made. It is tried once, and never for a lens setting, a
  `camera_model` or a lens name.
- **Which is kept:** a type that places over one that does not; else the more photographs in the
  largest model; where the two differ by at most 2% of the photographs, the smaller mean
  reprojection error; on equal errors, the first.
- **The result says what happened.** `lens` has `first_placed` and `placed` where the second won,
  or `kept_first`, `first_placed` and `second_placed` where it did not; the datasheet says each in
  a sentence.

`sfm/colmap` is version 27 and `datasheet/full` 29.

## Alternatives considered

- **Count the largest piece and lower the share.** Two cameras that never saw the same cannot give
  one piece; the share of one camera is then under half, whatever the limit.
- **Try the other type only where the preview disagrees.** A set with no preview keeps the fault.
- **Judge by reprojection error first.** A few photographs fit closely under a wrong lens.
- **Split the set by camera and solve each.** It delivers two models where one is asked for.

## Consequences

- A poor pass with a guessed lens takes one more verification and one more mapping, also where the
  lens is not the cause, such as a set that is two unconnected pieces.
- Files that state no focal length, video frames among them, are guessed too.
- On a near tie the type can change on a small difference in reprojection error.
- The limits are first guesses. The choice rule is tested with the mapping stood in for; the real
  set is not run with this code.
