# ADR-0017: The focal test keeps points of every photograph, and a cropped picture's focal length is read against the whole frame

**Status:** Accepted
**Date:** 2026-12-28
**TA anchor:** [RC-TA §contracts/agent-stage](RC-TA.md#contractsagent-stage)

## Context

Two faults in what the focal-length test is given, both found on the owner's iPhone sets.

Listening station is 424 video frames. Four passes solved its focal length as 1,667.1 to 1,668.0 px
and every one reported it `undetermined`. The test draws 5,000 points from the model's 135,627
alike; that leaves photographs with no point at all, the covariance is singular, and taking out
the photographs under ten points does not mend it. On the whole model the covariance exists and
the uncertainty is 0.01%.

Kitchen2 is 155 photographs of 2268 x 4032 px from an iPhone 15 Pro, whose files state 24 mm in
35 mm terms. Read against the picture's own diagonal that is 2,037 px at the working size; eight
passes solved 2,258 to 2,262 px. The 16:9 picture is the camera's 4:3 frame with its top and bottom
cut off, and the 24 mm is stated for the 4:3 frame: against that frame it is 2,219 px, 1.8% from
the solved value.

## Decision

Decided 2026-12-28.

- **The test's sample keeps 30 points of every photograph**, then fills up to 5,000 from the
  rest. A long set's sample is larger than 5,000.
- **A 35 mm-equivalent focal length is read against the maker's whole frame** where the picture is
  wider than it: 4:3 for Apple. Other makers keep the picture's own diagonal.

## Alternatives considered

- **The covariance on the whole model.** It exists there, but its cost grows with the points of a
  large set, and the re-fits would still run on a sample that starves photographs.
- **A larger fixed sample.** Rejected: any fixed number starves a set long enough.
- **The whole frame's shape for every maker.** Rejected: only Apple's files are measured; a maker
  that states the cropped picture's own equivalent would be read 9% too long.

## Consequences

- `sfm/colmap` is version 19.
- On the stored models: Listening station's two latest passes read `determined` (uncertainty 0.05%,
  error rise 0.89 and 1.21); Kitchen2 stays `determined`.
- A set whose focal length is taken from its file (`from-prior`) starts 9% nearer on an iPhone's
  16:9 pictures. No such pass is measured.
- The test's cost on a set of thousands of photographs is not measured.
