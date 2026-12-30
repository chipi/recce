# ADR-0041: The principal point is found where the photographs tell it

**Status:** Accepted
**Date:** 2026-12-30
**TA anchor:** [RC-TA §contracts/agent-stage](RC-TA.md#contractsagent-stage)

## Context

The camera solve from photographs alone held every camera's principal point (the lens centre) in
the middle of the picture, which is COLMAP's default. A real lens sits a few thousandths of the
width aside. Measured on 2026-12-30 against ETH3D's calibration (3,200 px, 8,000 features), one
more adjustment with the centre free brought the camera positions of all 13 sets nearer the truth,
and on a surveyed set of 40 photographs the error at check points fell from 12.0 to 6.9 mm.

Some photographs cannot tell the centre: in a flight straight down or along a wall it looks like a
camera moved sideways or turned. Freed there, it goes wherever the noise takes it.

## Decision

**One adjustment after the model stands and its focal length is judged**, before the vertical, GPS,
markers and undistortion. It stops where the mapper's own global adjustment does, and is solved
directly up to 5,000 photographs. The mapping,
the guards and the focal length test run as they did, with the centre held.

**Each camera is judged alone.** Its centre is freed when all of these hold, else its whole lens
stays exactly as the mapping left it:

| Condition | Limit |
|---|---|
| The set's focal length is `determined` | not `from-prior` or `undetermined` |
| The model's photographs, all cameras together | at least 8 |
| Standard deviation of the centre, from the adjustment's covariance | at most 0.001 of the long side |
| The centre's move from the middle | at most 0.02 of the long side |
| The adjustment | adds no more than 5% of the points behind a camera |

A camera refused after the adjustment is held and the others are adjusted again without it.

**Where the limits come from** (2026-12-30). 340 random parts and runs of 3 to 45 photographs of
ETH3D sets, against the truth, 288 made-up models with a known centre, and nine sets with 1 to 6
photographs given a camera of their own:

- A full set's deviation was at most 0.00045. A made-up weak set's (straight down over flat or
  uneven ground, along a wall, into a corridor, a narrow arc) was at least 0.0036: all are refused.
- Of parts under 0.001, a model of 8 photographs or more was at worst 1.25 times further from the
  truth for the adjustment; one of 3 to 5 photographs, up to 1.9 times.
- **The count is the model's, not the camera's.** A camera of a few photographs in a larger model
  is told by its points (deviation under 0.001 in 108 of 110), and freeing it never took the model
  further from the truth. Holding it whole keeps a centre that is wrong: on the surveyed set, with
  its camera of 4 photographs held the error at check points stayed 11.5 mm, and with both free it
  was 7.0.
- The furthest a freed centre moved was 0.0058. The limit of 0.02 is a guard past that.

**Held, as before, for want of a measurement:**

- A camera behind a housing's port (any `port`): refraction is not a central projection, and no set
  with a truth says what a freed centre absorbs there.
- A fisheye (`OPENCV_FISHEYE`): no set with a truth.
- Photographs with the phone's intrinsics: ARKit states the centre, and it is held with the rest.
  Photographs registered into such a model keep it too.

**The camera model stays.** FULL_OPENCV with the centre free added little over OPENCV and lost on
some sets (terrace 3.1 to 3.6 mm, facade 15.3 to 15.6 mm). A set's few photographs of another
orientation or zoom step keep the model the files give them (SIMPLE_RADIAL under 4).

**What the pass says.** Each entry of `sfm.cameras` carries `width`, `height` and `centre`:
`refined`, `why` where it is not, and the `std` and `shift` found (shares of the long side). The
report says nothing of it.

`sfm/colmap` is version 26.

## Alternatives considered

- **Free it inside the mapping.** The mapper judges and places photographs with the centre free
  while the model is still small and weak, which is where it cannot be told. The guards and their
  limits were measured with it held.
- **Free it for every camera, or for none.** One flight straight down, or a stray camera in a good
  set, would take a wandering centre; holding all gives up the gain.
- **A rule on the geometry** (parallel views, a path on a line). The covariance measures what the
  rule would guess at, and it separated every weak set from every full one.

## Consequences

- Results change: stored solves are not served under the new version, so a product added to an older
  pass solves its cameras again, and the pass says they differ (ADR-0033). A kept matching database
  is still used (ADR-0025).
- Whatever reads the cameras takes the centre where it is. The ruler and the coach take a camera's
  size from the pass instead of twice its centre.
- On 1,294 photographs and 731,341 points the extra adjustment and its covariance took 6 minutes
  and a peak of 5.5 GB, beside a mapping of over 5 hours with a peak of 8.8 GB: the stage's memory
  estimate stands. The adjuster's own choice past 1,000 photographs (iterative) had not ended after
  30 minutes.
- Not run on a node, under water, with a fisheye or on a GPU.
