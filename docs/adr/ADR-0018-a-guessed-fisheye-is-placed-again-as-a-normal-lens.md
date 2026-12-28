# ADR-0018: A lens setting wins, and a guessed lens type that does not place is tried as the other

**Status:** Accepted
**Date:** 2026-12-28
**TA anchor:** [RC-TA §contracts/agent-stage](RC-TA.md#contractsagent-stage)

## Context

A set of 228 GoPro HERO10 photographs under water failed its full pass after 100 minutes: 12,593 of
25,878 pairs verified, then 2 photographs placed. The solve started from a fisheye model, because
the maker's name makes a GoPro one. The pictures are straightened: the live preview, which uses a
rectilinear model, placed 223 of the same photographs, and a hand run with a rectilinear
calibration placed 226. No setting could say so: `lens` `wide` reached only files with no focal
length.

Features and raw matches do not depend on the lens. On a copy of the failed pass's database, with
its descriptors deleted, the cameras were made rectilinear and the same matches verified again, on
8 threads:

- Verification took 355 seconds: 11,873 pairs verified, 225 photographs with a partner.
- Placing took 222 seconds and placed 226 of 228 photographs in one model, 103,795 points at
  1.02 px reprojection.
- The focal length solved as 2,050 px at 3,200 px wide and reads `determined`. The set's published
  in-air calibration, times water's 1.333, gives about 2,047 px at that width.

The matching that pass had done took 80 minutes on 16 cores.

The action-camera workflows sent `wide`, which made a camera whose file states no focal length a
fisheye. Under `auto` such a camera starts as a normal lens, and an unnamed action camera with a
real fisheye needs a way back to it. No set of this kind has been measured.

## Decision

Decided 2026-12-28.

- **The lens setting is `auto`, `normal` or `fisheye`, and a person's choice wins.** `normal` makes
  no camera of the set a fisheye, `fisheye` makes every one a fisheye. `wide`, from stored jobs and
  older Studios, means `fisheye`. The action-camera workflows send `auto`. A job's `camera_model`
  still decides above both.
- **Under `auto`, a guessed lens type that does not place is tried as the other, once.** Failing
  means what fails a pass: no model, or a handful of the photographs. The matches already made are
  verified again under the new cameras; nothing is matched again.
  - A fisheye by the maker's name alone is placed again as a normal lens.
  - Else a camera whose file states neither a focal length nor a 35 mm equivalent, and whose lens
    name decided nothing, is placed again as a fisheye.
  - A camera whose file states a focal length stays normal: a set that fails for another reason
    pays no second attempt.
  - A lens name that says fisheye, the lens setting and `camera_model` are never overridden.
- **The result says so**: `lens` in the stats and a sentence in the datasheet. The pass is judged as
  any other. Where both types fail, the error says both were tried.

## Alternatives considered

- **Try every normal lens as a fisheye.** A set that fails for another reason would pay a second
  attempt, and a stated focal length already says what the camera is.
- **A ray test before the first solve** ([RFC-0026](../rfc/RFC-0026-lens-port-and-the-trial.md), C).
  It ranks candidates without a solve. Not built now: placing again is the smaller step, and costs
  nothing where the first type solves.
- **Never guess from the maker.** A real GoPro fisheye would then start as a normal lens and fail or
  bend, and those are the common case of the action-camera workflows.
- **Match the photographs again.** The raw matches are the same under either lens.

## Consequences

- `sfm/colmap` and `datasheet/full` are version 20.
- A pass that needs the second type takes one more verification and one more placing. A set that
  fails for another reason takes both too before it says so, where its type was guessed.
- The second verification is not guided: COLMAP's verification of existing matches runs no second
  search along each pair's geometry.
- A file with no focal length starts as a normal lens, in the action-camera workflows too, and is a
  fisheye only if the normal lens does not place it.
- A real fisheye whose file states a focal length, from a maker not on the list and with no lens
  name that says so, is not tried as a fisheye.
- In a set that holds both a maker-guessed camera and one whose file states nothing, only the
  maker-guessed one changes.
- A wrong type whose solve is bent but not a handful is delivered as it is: only a failure is tried
  again.
- A Studio that sends `normal` or `fisheye` to a server from before this version is refused.
