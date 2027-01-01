# ADR-0061: Precise GPS enters the camera solve

**Status:** Accepted
**Date:** 2027-01-01
**TA anchor:** [RC-TA §contracts/agent-stage](RC-TA.md#contractsagent-stage)

## Context

A similarity ([ADR-0013](ADR-0013-gps-in-photographs-gives-size-up-and-place.md)) cannot straighten
a bent model. On a real RTK flight (215 photographs straight down, 430 x 430 m) cameras left out of
the fit stood 389 mm rms from their positions, and 58 mm after one adjustment to every second
position. The owner decided (2027-01-01) that a drone's precise GPS helps solve the cameras
whenever the photographs carry it.

## Decision

**Precise means the file says so.** Each stated deviation is over 0 and at most 5 cm east and north,
10 cm up, and an `RtkFlag`, where there is one, says 50 (fixed). Read: DJI's `RtkStd*` and
`RtkFlag`, and Pix4D's `Camera:GPSXYAccuracy` and `GPSZAccuracy`, as OpenDroneMap reads them. EXIF's
horizontal error and DOP state no height and no fixed solution. Absent is unknown.

**One adjustment after the lens centre's** (pycolmap's pose prior adjuster): each position weighted
by its deviation (1 cm at least), lenses free, held loosely first. The focal length is held where an
adjustment from one 2% longer does not end within 0.5% of the other: straight down from one height
nothing tells it. Fisheyes, ports and cameras of under 8 precise photographs keep their lens.

**Kept only where cameras held back say so** (every fifth precise one): at most 0.8 of their error
before, and under 30 cm or 10 deviations. Also: 20 precise photographs at least; positions not on a
line; reprojection up by at most 5% or 0.02 px; at most 5% of points newly behind a camera; focal
length within 10%, centre within 2% of the long side. Where they agree already (5 cm or 3
deviations), the model stays.

**Wrong positions** are found by an adjustment with a robust loss: further than 25 cm or 8
deviations, they are left out and named. Over 10% is believed only as one offset together (the
median miss from it under the limit above).

**Flights get no offset of their own.** A smaller flight whose heights or place jumped is left out
by the rule above; two equal halves that disagree leave the model as it was. An offset cannot be told
from the bend: one similarity and an offset a flight put two flights with none 2.1 m apart.

The model is then placed by the positions used; the size's floor is 10 cm over the flight, not 2 m.
Positions are sent with `std_m` only where precise. The server lists `precise_positions`;
`sfm/colmap` is version 29, `datasheet/full` 31.

**The height is not claimed.** Straight down from one height a longer lens and lower ground look
alike, so the pass says the ground may be off by 1% of the flying height. A flight like that with
no precise GPS in its solve is warned of as possibly bent: 20 photographs, 80% within 15 degrees of
straight down, heights spread under 5% of the flying height, ground wider than it.

## Evidence (made flights, 112 photographs from 100 m, rms against the true ground)

| Case | Shape before | After |
|---|---|---|
| Bent model, 5 seeds, tilts, changing heights | 0.4 to 2.0 m | 0.05 m |
| Positions 0.3 or 2 m wrong, said to be 1.5 cm | 1.37 m | refused, unchanged |
| Second flight 30 cm aside: bent model; sound model | 1.37; 0.37 m | 0.12; 0.11 m |
| Same, no offset | | 0.05 m |
| 58 m jump, equal halves | 1.37 m | refused |
| Exactly one height, focal length 1% and 3% off | height 1.9, 4.0 m | 1.0, 3.0 m |

The warning fired on 5 of 5 made flights tilted 0 to 10 degrees or rising 5 m of 100, and on none
tilted 12 degrees or more, rising 10 m, round a subject, along or up a wall, or over a floor by hand.

## Alternatives considered

- **Priors during mapping:** a wrong flag would split the model before anything judged it.
- **Free focal length always:** from exactly one height it ran to ten times its value.
- **Accept by reprojection error:** it does not see a bend.
- **Per-flight offsets from the residuals:** they follow the bend and did not settle.

## Consequences

- The limits are first guesses, tried on made flights and the real figures above; the built rule has
  not run on a real flight. Rolling shutter and the antenna's lever arm are not modelled.
- Old passes are not solved again by themselves; an older server says so in the datasheet.
