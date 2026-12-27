# ADR-0013: GPS in the photographs' files gives a model its size, up and place

**Status:** Accepted.
**Date:** 2026-12-27
**TA anchor:** [RC-TA §contracts/agent-stage](RC-TA.md#contractsagent-stage)

## Context

A model of photographs alone has a size of its own, unless printed markers or a typed distance
give it one. A drone writes into each photograph where it was taken. A consumer receiver is good
to metres, which over a flight of hundreds of metres is a usable size, and over a few steps is
noise. A position on a map also says where a person was. RC-03 left open how a georeferenced
project names its frame.

## Decision

Decided 2026-12-27.

**Size, up and place are applied on the render node, as markers are.** The Studio reads the
position at intake. For a capture with no depth and no poses, it sends a `positions` job document:
each photograph's east, north and up metres from the capture's mean position, with the file's own
error figures where it gives them. `sfm/colmap` fits the solved camera centres onto them and
applies the similarity (size and rotation, no shift) to the model, so every product is made in
metres with z up. Printed markers, where they give a size, keep it: GPS then gives up and place,
and the difference in size is reported.

**The geographic frame is named by its own fields.** After the job, the Studio writes into the
datasheet:

`frame.georeference = {"datum": "WGS84", "axes": "east-north-up",
"origin": {"latitude", "longitude", "altitude_m"}, "note"}`

The origin is where the model's zero lies. The altitude is as the files give it, above sea level
by EXIF's convention. This closes RC-03's open question 6.

**Privacy.** Latitude and longitude do not leave the Studio in the job: the origin stays in the
Studio's record of the job. `frame.georeference` is not in an agent's answer, not in the datasheet
a paired phone gets and not in a share. It stays in `datasheet.json` and travels with a project
export, as the originals' EXIF does.

**The limits are first guesses.** The model is left as it was, with the reason in the datasheet,
when fewer than 10 placed photographs with an altitude are kept by the fit, or under 70% of those
with a position; when the median miss is over 5 m; or when the cameras' spread (RMS from their
middle) is under 10 times the RMS miss. A position over 10 m from the fitted camera is left out
and named. A flight narrower across than 5 times the RMS miss gets a size and no up and no
georeference. The stated uncertainty is the larger of the RMS miss and 2 m, over the flight's
length. They are tried on synthetic flights and on one real flight.

## Alternatives considered

- **A conversion factor in the datasheet, the model left in its own units.** Rejected: exports
  stay in arbitrary units, and up never reaches the geometry.
- **The Studio rewrites the downloaded products.** Rejected: it breaks their hashes and means
  transforming splats.
- **The positions sent as the `poses` document.** Rejected: the stage treats those as trusted
  poses that it holds fixed, and a GPS position is neither.
- **The uncertainty from random halves of the cameras.** Rejected: GPS errors move together over
  a flight, so halves agree far better than the size is right.
- **An EPSG code of a geographic system with a local origin.** Rejected: EPSG:4979 states
  heights above the ellipsoid, and EXIF's altitude is above sea level.
- **A UTM zone code with offsets in metres.** Rejected: a zone adds a projection, its distortion
  and its edges to a frame that is local.
- **An earth-centred origin, or a PROJ topocentric string.** Rejected: a person cannot read the
  first, and the second ties the datasheet to one library's notation.

## Consequences

- The server and the render nodes must be updated: a server without the `positions` feature is
  sent nothing, and the datasheet says so.
- Heights take EXIF's sea-level altitude as ellipsoidal. Only the change across a flight enters
  the fit, at most about a decimetre per kilometre.
- A drift of the receiver that grows along a flight goes into the size and leaves no miss; the
  2 m floor on the uncertainty stands for it.
- Drone makers' XMP, video GPS and RTK accuracy are not read.
- The decision changes with: a real capture that the limits judge wrongly; a set with control or
  check points that shows the stated uncertainty is wrong; positions good to centimetres (RTK),
  which would want weights and a fit inside bundle adjustment; or a consumer that needs a
  projected system, which would be an export, not the frame.

## Evidence

One real drone flight, measured before the feature by a one-off fit: 77 of 77 photographs fitted,
the flight 333 m across, horizontal disagreement median 0.84 m (largest 2.14 m), vertical median
0.59 m (largest 2.55 m), size from random halves of the cameras varying by 0.34%. The feature
itself is not yet run on a real flight.
