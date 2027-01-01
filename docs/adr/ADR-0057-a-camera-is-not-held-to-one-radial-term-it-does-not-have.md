# ADR-0057: A camera is not held to one radial term for want of its files' data

**Status:** Accepted
**Date:** 2027-01-01
**TA anchor:** [RC-TA §contracts/agent-stage](RC-TA.md#contractsagent-stage)

## Context

On a surveyed set of 40 photographs by one camera, 24 files had lost their EXIF. Being unknown and
under 30, they were solved with one radial term, which cannot follow that lens (k1 -0.064, k2
0.051): the model bends. Measured 2027-01-01 at 29 surveyed points, each judged by a fit without
it, on the same matches: 21.7 mm rms (largest 62); 3.6 with `OPENCV` from the start; 3.4 as one
camera with the other 16; 5.4 with one term while mapping and `OPENCV` in the last adjustment.

## Decision

**Photographs that say nothing start as a known camera of their size.** A group with no make, model,
lens name or focal length takes the camera model and starting focal length of the known camera whose
photographs have its pixel size, also turned by a quarter. It stays a camera of its own, and the
borrowed focal length is never held. Nothing is guessed where the cameras of that size differ in
focal length or lens type, or one is a fisheye by its maker's name alone (a lens name that says
fisheye is taken over). A lens setting or a `camera_model` wins; a port's rule stands.

**A one-term camera is given `OPENCV` in the adjustment of
[ADR-0041](ADR-0041-the-principal-point-is-found-where-the-photographs-tell-it.md)**, k1 taken over,
in one step with its centre. It keeps it when all hold, else it is adjusted again as it was mapped:

| Condition | Limit |
|---|---|
| The centre's own rules (port, fisheye, focal length, 8 photographs in the model) | as ADR-0041 |
| Photographs of this camera | more than 3 |
| The centre is told and freed | as ADR-0041 |
| Standard deviation of the distortion at the corners and edge middles | at most 0.01 of the long side |
| The distortion | one-to-one over the picture |
| The camera's mean reprojection error | falls from the mapping's |

**Where the limits come from.** 320 made models (strong and weak shapes, 3 to 29 photographs, four
lenses), measured by a similarity fit to the true positions and points:

- Tangential terms and the centre stand in for each other. Judged with the centre held, accepted
  models were up to 5 times further from the truth; with the centre required to be told, at most
  1.12 times, and the bent ones typically at half the error or less.
- With the centre told, all accepted models but two had a deviation of at most 0.0051. The two
  (0.08 and 0.17) gained much, but their points sit in the middle of the picture and the corners
  are extrapolated: they are refused.

**What the pass says.** In `sfm.cameras`, `chosen_by` `same size as a known camera` with
`same_size_as`, which the datasheet words; and `lens_upgrade`: `upgraded`, `why` where not, `std`.

It supersedes "the camera model stays" of ADR-0041 for one-term cameras. A set with no such camera
and no such photographs is solved byte for byte as before. It is part of `sfm/colmap` 27.

## Alternatives considered

- **`OPENCV` from the start for every unknown camera.** Best on the measured set; a few weak
  photographs then fit terms nothing tells, during mapping, where they cannot be judged.
- **One camera with the known one.** A second body or lens of the size would share its parameters.
- **Upgrade with the centre held, then free the centre.** The first judgement misses the confound.
- **Judge the terms without requiring the centre.** It gains on more weak sets and can bend others.

## Consequences

- A camera of the same pixel size is not always the same camera: its start can be wrong, and the
  solve then has to move from it.
- Small sets with few points across the frame are refused and stay as before.
- A one-term set that is refused takes one more adjustment.
- The limits come from made models. The measured set is not run with this code.
