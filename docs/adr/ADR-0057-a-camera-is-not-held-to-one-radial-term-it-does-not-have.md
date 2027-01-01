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
photographs have its pixel size, also turned by a quarter. It stays a camera of its own. The
borrowed focal length is a start only: COLMAP is not told it is a prior, so verification and
registration do not rest on it, and it is never held. A fisheye keeps the prior flag, as COLMAP
cannot verify one without. Nothing is guessed where the cameras of that size differ in focal length
or lens type, or one is a fisheye by its maker's name alone (a lens name that says fisheye is taken
over). A lens setting or a `camera_model` wins; a port's rule stands. A second lens try takes the
group's own data, and then nothing says it was borrowed.

**A one-term camera is given `OPENCV` in the adjustment of
[ADR-0041](ADR-0041-the-principal-point-is-found-where-the-photographs-tell-it.md)**, k1 taken over,
in one step with its centre. It keeps it when all hold, else it is adjusted again as it was mapped:

| Condition | Limit |
|---|---|
| The centre's own rules (port, fisheye, focal length, 8 photographs in the model) | as ADR-0041 |
| Photographs of this camera | more than 3 |
| The centre is told and freed | as ADR-0041 |
| Standard deviation of the distortion at the corners and edge middles | at most 0.005 of the long side |
| The distortion | one-to-one over the picture |
| The camera's mean reprojection error | falls from the mapping's |

**Limits,** from 320 made models (3 to 29 photographs, four lenses), by a similarity fit to the true
positions and points. Judged with the centre held, accepted models were up to 5 times further from
the truth; with the centre required to be told, at most 1.12 times, the bent ones typically at half
the error or less. 90 of 96 accepted had a deviation of at most 0.005. The other six are refused:
four (0.0051) gained at most 0.2 mm, two (0.08, 0.17) have corners extrapolated.

**"Error falls"** compares the camera's mean reprojection error after the joint adjustment with the
same camera as the mapping left it, centre in the middle, not with a one-term camera with its centre
freed. The centre alone can make it fall: it only guards against an adjustment that ends worse.

**What the pass says.** In `sfm.cameras`, `chosen_by` `same size as a known camera` with
`same_size_as`, which the datasheet words; and `lens_upgrade`: `upgraded`, `why` where not, `std`.

It supersedes "the camera model stays" of ADR-0041 for one-term cameras; other sets are solved as
before, under `sfm/colmap` 27.

## Alternatives considered

- **`OPENCV` from the start for every unknown camera.** Best on the measured set; a few weak
  photographs then fit terms nothing tells, during mapping, where they cannot be judged.
- **One camera with the known one.** A second body or lens of the size would share its parameters.
- **Upgrade with the centre held, then free the centre.** The first judgement misses the confound.
- **Judge the terms without requiring the centre.** It gains on more weak sets and can bend others.

## Consequences

- A camera of the same pixel size is not always the same camera. On made scenes with a second body
  of 1.4, 0.71 and 2 times the focal length, strong sets come out alike under the old rule, this one
  and a trusted prior; weak sets (near-flat, along a wall) differ in both directions.
- Weak sets stay as before, at one more adjustment.

## Measured on photographs (2027-01-01)

**13 ETH3D sets** at 1,600 px, the camera data taken from 60% of the photographs; camera positions
against the laser-based ones, rms. The upgrade alone was better in 11 and within 2% in two. With it:

| Set | No borrowing | Start only (chosen) | Trusted prior |
|---|---|---|---|
| electro | 14.6 mm | 6.6 | 9.6 |
| delivery_area | 7.8 | 5.5 | 5.3 |
| courtyard | 18.9 | 12.9 | 15.8 |
| meadow (placed of 15) | 115.5 (10) | 47.2 (14) | 103.4 (15) |
| office | 42.1 | 38.1 | 13.9 |
| kicker, relief, relief_2, terrains | 15.8, 8.4, 8.5, 9.9 | 6.3, 4.2, 3.8, 4.1 | 7.2, 5.0, 6.1, 4.5 |
| pipes, playground, terrace, facade | 12.8, 3.8, 11.5, 19.8 | 11.7, 3.8, 8.9, 19.6 | 11.1, 3.8, 8.7, 23.7 |

One solve each: two solves of one set can differ by several mm. In all of them the files without
data are from the known camera; a second body is measured on made scenes only.

**The summit** at 3,200 px, before the prior was made a start only: 2022, 15.6 mm with one point
left out to 3.6 mm with none; 2018, 7.0 to 4.9 mm.
