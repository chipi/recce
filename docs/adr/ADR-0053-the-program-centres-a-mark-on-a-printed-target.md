# ADR-0053: The program centres a mark on a printed target

**Status:** Accepted
**Date:** 2027-01-01
**TA anchor:** [RC-TA §contracts/engine-api](RC-TA.md#contractsengine-api)

## Context

Surveyors print quartered targets, black and white in four quarters. A mark set by hand on one is
as exact as the hand. The photograph holds the centre to a fraction of a pixel.
[ADR-0050](ADR-0050-points-are-marked-by-hand-and-nothing-of-the-survey-guides-it.md) lets nothing
of the survey guide a mark: a program that places one may use the photograph alone.

## Decision

- After a click in the zoomed view, or **C** at a pending mark, the Studio asks for the centre of
  a quartered target near it. The answer moves the pending mark and nothing else: the person saves
  it, or takes their own click back.
- The finder (`src/recon/ruler/target.py`) takes a grey picture and a pixel. It takes no label, no
  survey, no other mark and no camera, and the route takes a photograph and a pixel.
- It answers only where it is sure: the quartered pattern scores high at one place, its borders are
  two straight lines that cross there, its quarters are even, and it does not repeat as a
  chessboard or a printed marker does. Otherwise it says nothing.
- A mark saved where the finder put it is recorded with `"centred": true` in `marks.json` or
  `bars.json`, absent otherwise, and the report counts such marks of surveyed points. The Studio's
  page asks for it, and the service records it only where the finder, run again when the mark is
  saved, finds a centre within half a pixel of the mark.
- The files stay format 1, and a file without the key reads as before.

## Consequences

- A Studio without this decision refuses a `marks.json` or `bars.json` that holds the key, says
  that it is no file of hand marks (or of scale bars), uses none of it and writes nothing over it.
  A new format number would end the same way and would also change files that hold no such mark.
- A printed marker's corner whose cells are arranged as a target's quarters are can be taken for
  one. The person sees the mark move and decides.
- Small, blurred and steeply seen targets are left to the hand.

- **Measured on real targets (2027-01-01):** 1,082 marks that surveyors made in five years of one
  summit, with a click 0, 8 and 15 px off. It answers for 25% of them (12 to 35% by year); 98% of the
  answers lie within 1.5 px of the surveyors' mark, 0.35 px in the middle. Of 2,388 places on plain
  ground it took one for a target. A lower limit (0.8 to 1.15) finds no more and errs more: the
  targets it leaves are small or seen steeply, and there the person's own click stands.

## Alternatives considered

- **Placing the mark without asking.** A wrong centre would go into a file unseen.
- **A template of one target.** Targets differ in size, shape and turn; the turned-ring comparison
  needs none.
- **Recording nothing.** The report could not say that a program placed marks.
