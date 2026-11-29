# Live scout — vision, first draft

**Version:** 0.1 · Draft, work in progress
**Date:** 2026-11-29
**Status:** A separate vision from [RC-01](../concept/RC-01-vision.md), started on the owner's
decision (2026-11-29). RC-01 is photogrammetry only; this one is the live lidar scout. The
working title is "live scout"; the name is open.

---

## Know the place before you get there

People who have to go into an unmapped place (a forest, a cave, a tunnel, a collapsed building)
go in blind or send someone first. A small autonomous vehicle can go first instead: a drone over
the canopy, a rover into the tunnel. What it lacks today is a way to show the people waiting what
it is seeing, as it sees it. The usual pattern is to fly or drive, bring the recording back,
process it for hours, and look at the result once the moment to decide has passed.

**The live scout shows the place to the people while the vehicle is still out.** The vehicle
carries a lidar and cameras and streams what it can over its link. On the laptop the place draws
itself as the vehicle moves: the ground under the trees, the shape of the tunnel, the way
through, the things worth a closer look, and, as plainly, what the vehicle has not seen. The
people decide where to go, what to bring and whether to go at all, from a place they have
already seen.

## The cases

**A drone over the jungle.** The canopy hides the ground from photographs; a lidar's pulses reach
it through gaps in the leaves. The drone flies a pattern, and the laptop shows the terrain under
the trees as it fills in: slopes, streams, clearings, a mound that looks built. What cannot be
redone: the flight time on one battery, the daylight, the window before the team moves.

**A rover into a tunnel.** No satellite signal, no daylight, a radio link that fades with every
bend. The rover places itself from its own lidar sweeps; the laptop shows the tunnel growing
ahead of it, where it branches, where it narrows, where it is blocked. When the link drops, the
picture says how old it is. What cannot be redone: the time, and possibly the rover.

**A robot into a damaged building.** The robot-in-a-hazard case from RC-01, live: the responders
outside see the layout grow while the robot moves, not after the run.

**The test rig: a lidar on the owner's car.** Not a use case but the first experiment: streets
nearby, open sky, a stream that does not stop. It tests the live model under easy conditions
before the hard ones.

## What it shares with Recce, and what it does not

Shared: the idea that the capture answers back while the place is still in reach; the gap list
(what is unseen, and where to go to see it); the datasheet's honesty about what is solid,
inferred or unseen; the person's own machines and no cloud; the station beside the operator; the
person's own agent through MCP; robotics-lab's mission planner on the robot side.

Different: the input is lidar sweeps and frames as a stream, not photographs in runs. The core is
lidar odometry and mapping, not structure from motion. There is no pause between runs, so there
is no quick pass and full pass rhythm, only a live model that has to keep up and a full pass on
the whole recording afterwards. Whether the two share a code base, a viewer or only a gap-list
format is open.

## The live model

Each sweep lands in place as it arrives; the cameras colour it where there is light. The ground
already covered turns solid and what lies beyond stays empty. The vehicle keeps its whole
recording on board; what crosses the link is what the live model needs, within the link's
budget, and the rest follows when the vehicle is back. The live model has a time budget per
sweep (a 10 Hz lidar gives 100 ms), and when it falls behind it says so rather than lagging
quietly.

**Candidates.** Things worth a closer look (a structure under the trees, a collapse, a side
passage, a shape that does not belong) are marked as candidates, by rules on shape and ground or
by the person's own agent. A candidate stays a candidate until someone has seen it.

**What the scout reports about itself.** Point density by distance and speed, where the lidar
saw the ground and where it did not, how old each part of the picture is. A gap is named as one
of three things: go there again, process it differently, or this sensor cannot see it.

## Bets

1. **The live model keeps up** with a lidar at 10 Hz on a laptop or a GPU beside it.
2. **The link carries enough** for the people to decide on, through the canopy and around a few
   bends of a tunnel, and the model is honest about what it has not received.
3. **The ground shows through the canopy** from a small drone's lidar at a useful density.
4. **Candidates are worth looking at:** the ones marked are mostly worth the walk.

None of these is measured. Step 0 measured nothing with a lidar on a vehicle.

## What it refuses to be

Not a navigation system: the live model is for people to decide from, never for a vehicle to
steer by; the vehicle's own autonomy steers it. Not a detector that decides what is there: the
system says what is unseen and what looks worth a look; whether a place is safe is the people's
judgement. Not a cloud service.

## First steps

1. The car test rig: a roof lidar, a laptop, a recording of nearby streets; replay it at real
   speed into a live model and measure whether it keeps up.
2. Choose the lidar odometry: KISS-ICP (MIT) as the permissive baseline; MOLA (GPL-3.0-only and
   BSD-3-Clause packages) and FAST_LIO (GPL-2.0) only as external processes, per
   [Licensing](../LICENSING.md). Licences checked on GitHub, 2026-11-29.
3. The recording format: MCAP (MIT), which ROS 2 writes and reads.
4. Then a drone over open ground, then canopy, then a tunnel.

## Open

- The sensors: which lidar on the car, the drone and the rover; timing between lidar, cameras
  and the motion sensor; calibration of the lidar against the cameras.
- What the link carries, and how a fading link shows on screen.
- Temporary things (cars, people) kept out of the map of the place; bare earth under vegetation.
- Faces and number plates blurred before anything leaves the vehicle, wherever people are.
- Starting from what already exists: public airborne lidar and open map data as the first layer,
  before the scout goes.
- The relationship to Recce: one product with two engines, or two products sharing the gap list.
- A name.

## Sources

**What the owner said (2026-11-29).** Autonomous vehicles equipped with a lidar, sent out to
work on their own; robots and drones as well, with a car as the experiment. Data streamed in real
time and rendered as it arrives, not downloaded. The key use: a true recce ahead, a drone over
the jungle showing on the laptop how the terrain looks and what is interesting, a small vehicle
sent into a tunnel to explore before the people get there.

**From the review of RC-01 v0.10 (advisor, 2026-11-29).** Two products were in one document; the
live lidar model is the most at-risk bet; the car rig does not exercise the canopy or the
tunnel; "the way through" sits close to navigation, and the workable line is that the system
says what is unseen while safety is a human or robot judgement. It also named drone software that
maps in real time (DJI Terra, Pix4D), not checked here.

**From the screenshots the owner shared (2026-11-29).**

- MOLA cloud: upload a ROS 1, ROS 2 or MCAP recording; topics found automatically; lidar-inertial
  SLAM with loop closure; georeferencing with GNSS; LAS, PLY and KMZ out; camera intrinsics from
  video and lidar-to-camera extrinsics with a board. The batch shape of the problem.
- A real-time lidar and camera pipeline on ROS 2: 31 ms of a 100 ms budget per sweep; ground
  removal and grouping points into objects.
- A study of a Waymo-trained 3D detector: 64% of missed cars with one to five lidar points got no
  box at all; failures split into more data, a better model or a better sensor.
- A Maya site flagged by agents in public airborne lidar, not yet verified on the ground.
- OpenGeoWorld: 3D surroundings from open map data in the browser (MIT); GLB, GeoJSON and 3D
  Tiles out. OSM data is ODbL.

**The text RC-01 v0.10 carried** is in that version of the file (git history, commit eb571c0).
