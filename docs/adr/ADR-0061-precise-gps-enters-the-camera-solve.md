# ADR-0061: Precise GPS enters the camera solve

**Status:** Accepted
**Date:** 2027-01-01
**TA anchor:** [RC-TA §contracts/agent-stage](RC-TA.md#contractsagent-stage)

## Context
A similarity ([ADR-0013](ADR-0013-gps-in-photographs-gives-size-up-and-place.md)) cannot straighten
a bent model. On a real RTK flight (215 photographs straight down) cameras left out of the fit stood
389 mm rms from their positions, and 58 mm after one adjustment to every second position. The owner
decided (2027-01-01) that a drone's precise GPS helps solve the cameras whenever photographs carry it.

## Decision
**Precise means the file says so.** Each stated deviation is over 0 and at most 5 cm east and north,
10 cm up, and an `RtkFlag`, where there is one, says 50 (fixed). Read: DJI's `RtkStd*` and
`RtkFlag`, and Pix4D's `Camera:GPSXYAccuracy` and `GPSZAccuracy`, as OpenDroneMap reads them. EXIF's
horizontal error and DOP state no height and no fixed solution. Absent is unknown.

**One adjustment after the lens centre's** (pycolmap's pose prior adjuster): each position weighted
by its deviation (1 cm at least), centre and distortion free, held loosely first. Fisheyes and
cameras of under 8 precise photographs keep their lens; a set taken through a port is not
straightened at all. An adjustment that failed to align is not one.

**The focal length** from the file (`from-prior`) is held. A `determined` one is freed and may move
2%; an `undetermined` one, which nothing vouches for, is freed where adjustments from it and from one
2% longer end within 0.5%, and may move 10%. A freed one refused for the lens or the positions is
tried once held. A whole real flight moved 0.2%; 90 of its photographs ran 9% off, and passed the
two-start check.

**Before any adjustment** only positions far from a similarity and a smooth bend (a quadratic
surface over the ground) are set aside, over 3 m and 5 times the median: a bend is metres.

**Every fifth position is held back** from every adjustment, the last one too, chosen before any.
Kept only where the last model's held-back cameras, all but the worst 5%, are off by at most 0.8 of
what they were, and under 30 cm, or 10 deviations where that is more. Also: 20 precise photographs
at least; positions not on a line; reprojection up by at most 5% or 0.02 px; at most 5% of points
newly behind a camera; focal length within 10%, centre within 2% of the long side. Where they agree
already (5 cm, or 2 deviations of the three together), the model stays and is placed by them.

**Wrong positions** among those that adjust are found with a robust loss: further than 25 cm or 8
deviations, they are left out. Over 10% is believed only as one offset together. A held-back one is
never left out for what the trial found. The Studio names the files left out.

**Flights get no offset of their own.** A smaller flight that jumped is left out; two equal halves
that disagree leave the model as it was. An offset cannot be told from the bend: fitted by
similarity, two flights with none stood 2.1 m apart.

The model is then placed by the precise positions; `residual_m` and `uncertainty_rel` are measured
at the held-back ones. The size's floor is 10 cm over the flight, not 2 m. Positions are sent with
`std_m` only where precise (feature `precise_positions`; `sfm/colmap` 29, `datasheet/full` 31).

**The height is not claimed.** Straight down from one height a longer lens and lower ground look
alike, so the pass says the ground may be off by 1% of the flying height. A capture like that whose
solve precise GPS neither corrected nor agrees with is warned of as possibly bent: 20 photographs,
80% within 15 degrees of straight down, heights spread under 5% of that height, ground wider.

## Evidence (made flights, 112 photographs from 100 m, rms against the true ground)
| Case | Shape before | After |
|---|---|---|
| Bent model, 5 seeds, tilts, changing heights | 0.4 to 2.0 m | 0.05 m |
| Positions 0.3 or 2 m wrong, said to be 1.5 cm | 1.37 m | refused, unchanged |
| Second flight 30 cm aside: bent model; sound model | 1.37; 0.37 m | 0.11; 0.10 m |
| 58 m jump, equal halves | 1.37 m | refused |
| 90 photographs in 2 or 3 strips, bent 5 and 9 m, focal length held | 5.5, 8.7 m | 0.05, 0.07 m |
| Exactly one height, focal length 1% and 3% off | height 1.9, 4.0 m | 1.0, 3.0 m |
| File's focal length 6% off, held: straight down; 20 degrees off it | 0.7; 2.9 m | 0.2 m; refused |
| Positions with a smooth 0.4 m dome in them | 0.37 m | 0.13 m, said "5 cm" |
| Positions 10 or 20 cm noisy, said to be 1.5 cm | 0.37 m | refused (reprojection; misfits) |

**The check cannot see** a smooth bias in the positions, which held-back cameras share. The warning fired on 5 of 5 made flights tilted 0 to 10 degrees or rising 5 m of 100, none
tilted 12 degrees or more, rising 10 m, round a subject, along or up a wall, or over a floor by hand.

## Alternatives considered
Priors during mapping (a wrong flag would split the model unjudged); a focal length always free (it
ran to ten times its value); acceptance by reprojection (blind to a bend); per-flight offsets.

## Consequences
- The limits are first guesses, on made flights; only an earlier form ran on a real one.
- A wrong held focal length stays, and the ground's height with it; a tilted set loses positions.
- Rolling shutter and the antenna's lever arm are not modelled. Old passes are not solved again.
