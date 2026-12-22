# LL-01 — Vision: live lidar scouting

**Version:** 0.3 · Draft for brainstorming
**Date:** 2026-12-22
**Inputs:** the owner's direction (2026-11-29) · the review of RC-01 v0.10 (2026-11-29) · the
screenshots the owner shared (2026-11-29, summarised under Sources) · the owner's answer on who
moves the vehicle (2026-12-22)
**Working title:** live lidar scouting; prefix LL until the product has a name. A sister product
to [Recce](../../photogrammetry/concept/RC-01-vision.md), which is photogrammetry only.

Marks used here: *(owner)* is the owner's direction; *(proposed)* is a proposal for the owner to
accept, change or drop.

---

## Know the place before you get there

People who have to go into an unmapped place (a forest, a cave, a tunnel, a collapsed building)
go in blind, or send someone first and wait for them to come back and describe it. A small
autonomous vehicle can go first instead: a drone over the canopy, a rover into the tunnel. What
is missing is a way for the people waiting to see what the vehicle sees, as it sees it. Today the
pattern is to fly or drive, bring the recording back, process it for hours, and look at the map
when the moment to decide has passed.

**Live lidar scouting shows the place to the people while the vehicle is still out.** The vehicle
carries a lidar and cameras and streams what it can over its radio link. On the laptop the place
draws itself as the vehicle moves: the ground under the trees, the shape of the tunnel, the way
through, the things worth a closer look and, just as plainly, what the vehicle has not seen. The
people decide where to go, what to bring and whether to go at all, from a place they have
already seen. *(owner: "a true recce ahead")*

## Use cases

**A drone over the jungle** *(owner)*. The canopy hides the ground from photographs; a lidar's
pulses reach it through the gaps in the leaves. The drone flies a pattern, and the laptop shows
the terrain under the trees as it fills in: slopes, streams, clearings, a mound that looks built.
What cannot be redone: the flight time on one battery, the daylight, the window before the team
moves.

**A rover into a tunnel** *(owner)*. No satellite signal, no daylight, a radio link that fades
with every bend. The rover places itself from its own lidar sweeps; the laptop shows the tunnel
growing ahead of it, where it branches, narrows or is blocked. When the link drops, the picture
says how old it is. What cannot be redone: the time, and possibly the rover.

**A robot into a damaged building** *(proposed)*. After a fire or an earthquake, the responders
outside see the layout grow while the robot moves. Recce covers this case after the run, from
photographs; live scouting covers it during the run, from lidar.

**A cave, a mine, a culvert** *(proposed)*. The same shape as the tunnel, for cavers, mine
inspectors and the people who maintain drains and culverts.

**The test rig: a lidar on the owner's car** *(owner)*. Not a use case but the first experiment:
nearby streets, open sky, a stream that does not stop. It tests the live map under easy
conditions before the hard ones.

## What every scouting run shares

*(proposed)*

1. **Start from what is known.** Before the vehicle goes, the laptop shows what already exists:
   public airborne lidar, open map data, an earlier run. The live map is drawn on top of it.
2. **Send the vehicle.** It explores on its own, or an operator steers it with the live map as
   their view, and the two can trade places during a run *(owner, 2026-12-22)*. When it explores
   on its own, its autonomy may use the gap list to choose where to look next; this product
   supplies that list and does not steer.
3. **Watch the place appear.** The live map grows from the vehicle's lidar sweeps and frames,
   with coverage, the gap list and candidates worth a closer look.
4. **Decide.** Send the vehicle further, send it back to a gap, or go in.
5. **After the run.** The full recording comes back with the vehicle; a full pass turns it into a
   clean map with a datasheet. Its photographs can go to Recce for a photographic reconstruction.

## The live map

**Each sweep lands in place as it arrives.** A lidar turning ten times a second produces a sweep
every 100 ms; lidar odometry places each sweep against the ones before it, and the cameras colour
it where there is light. The ground already covered turns solid and what lies beyond stays
empty. Under a canopy the lidar finds the ground through the gaps where no photograph can; in a
tunnel, with no satellite signal and no daylight, the sweeps themselves are what places the
vehicle.

**It keeps up, or says it does not.** The live map has a time budget per sweep. When it falls
behind, it says so rather than lagging quietly. When the link fades, every part of the map shows
how old it is.

**The link carries what the map needs.** The vehicle keeps its whole recording on board. Over the
link goes a reduced stream, chosen to fit the link's budget; the rest follows when the vehicle is
back. On a vehicle with its own computer, the live map can be built on board and only the map
sent.

**Candidates.** Things worth a closer look (a structure under the trees, a collapse, a side
passage, a shape that does not belong) are marked as candidates, by rules on shape and ground or
by the person's own agent. A candidate stays a candidate until someone has seen it.

**What the scout reports about itself.** Point density by distance and speed, where the lidar saw
the ground and where it did not, how old each part of the map is, and how far the vehicle's own
position may have drifted. Each gap is named as one of three things: go there again, process it
differently, or this sensor cannot see it.

## Surfaces

*(proposed)*

| Surface | Who | Where | What runs there |
|---|---|---|---|
| **The laptop app** | The people waiting | Beside them, in the field | The live map, the gap list, candidates, the decision |
| **The vehicle node** | The vehicle | On board, optional | Recording, a reduced stream, the live map when the vehicle has the computer for it |
| **The full pass** | Nobody directly | The laptop, a home machine, a rented GPU | The clean map from the whole recording |
| **Agents** | A person's own agent | Anywhere | Candidates, the gap list, through MCP |

## What success looks like

- The people see the place, and what was not seen, before they have to decide whether to go in.
- The live map keeps up with the vehicle, and says how old each part is when it cannot.
- No one walks towards a candidate the map marked, only to find nothing, more often than they
  would have without it.
- The recording comes back whole, and the full pass turns it into a map with a datasheet.

## What makes it

- **Live, on the person's machines.** Existing lidar mapping tools build the map after the run, or
  in a cloud; this one draws it while the vehicle is out, on a laptop beside the people.
- **Honest about the unseen.** The map shows what the vehicle did not see as clearly as what it
  did, and how old each part is.
- **Candidates, not conclusions.** It points at what looks worth a look; people decide.
- **Open.** Open source, the person's own vehicles and machines, no service to send data to.

## Bets

None of these is measured; Step 0 measured nothing with a lidar on a vehicle.

1. **The live map keeps up** with a lidar at 10 Hz, on a laptop or a GPU beside it.
2. **The link carries enough** for the people to decide on, through the canopy and around a few
   bends of a tunnel, and the map is honest about what it has not received.
3. **The ground shows through the canopy** from a small drone's lidar at a useful density.
4. **Candidates are worth the walk.**

## What it refuses to be

Not a navigation system: the live map is for people to decide from, and its gap list is data a
vehicle's own explorer may use to choose its next goal, the way Recce's gap list feeds
robotics-lab's planner. Path planning, obstacle avoidance and control stay with the vehicle's own
software; the live map is never a safety map to drive by. Not a detector that decides what is there: it says what
is unseen and what looks worth a look; whether a place is safe is the people's judgement. Not a
cloud service.

## Where it starts

*(proposed)*

1. **The car test rig.** A roof lidar, a laptop, a recording of nearby streets; replay it at real
   speed into a live map and measure whether it keeps up. Then live, on the road.
2. **The building blocks.** Lidar odometry: KISS-ICP (MIT) as the permissive baseline; MOLA
   (GPL-3.0-only and BSD-3-Clause packages) and FAST_LIO (GPL-2.0) only as external processes, per
   [Licensing](../../LICENSING.md); licences checked on GitHub, 2026-11-29. The recording format:
   MCAP (MIT), which ROS 2 writes and reads.
3. **Then the hard places:** a drone over open ground, then canopy, then a tunnel.

## Relation to Recce

Shared, *(proposed)*: the idea that a capture answers back while the place is still in reach;
the gap list as a format; the datasheet's honesty about what is solid, inferred or unseen; the
person's own machines and no cloud; the viewer; agents through MCP; robotics-lab's mission
planner on the robot side.

Different: lidar sweeps as a stream instead of photographs in runs; lidar odometry instead of
structure from motion; no pause between runs, so a live map and a full pass on the whole
recording afterwards, instead of a preview between runs.

Whether the two share a code base, a viewer or only the gap-list format is open.

## Questions for the owner

To shape the next version:

1. **Who is the person?** The owner exploring; search and rescue; cavers; archaeologists on
   survey; tunnel, mine and drain inspection; someone else?
2. **Who moves the vehicle?** Answered *(owner, 2026-12-22)*: both. The vehicle explores on its
   own, or an operator steers it using the live map. Open from it: how control passes between the
   two during a run, and what the gap list has to carry for an explorer to use it (frontiers,
   reachability, age).
3. **Which vehicles and sensors** does the owner have or plan to get: which drone, which rover,
   which lidar, and what budget?
4. **The link.** Which radio, and how far does it need to reach: a few hundred metres over the
   canopy, a few bends into a tunnel?
5. **Product shape.** An app on the laptop only, a box on the vehicle as well, or a mode inside
   Recce Studio?
6. **Robotics-lab.** Are these robotics-lab's robots and Mission Control, or a separate stack?
7. **After the run.** Does the recording's photography go to Recce as a matter of course?
8. **A name.**

## Sources

**The owner's direction (2026-11-29).** Autonomous vehicles equipped with a lidar, sent out to
work on their own; robots and drones as well, with a car as the experiment. Data streamed in real
time and rendered as it arrives, not downloaded. The key use is a true recce ahead: a drone over
the jungle showing on the laptop how the terrain looks and what is interesting; a small vehicle
sent into a tunnel to explore before the people get there. A separate vision from Recce, in the
same repository, with its own folder.

**The review of RC-01 v0.10 (advisor, 2026-11-29).** Two products were in one document. The live
lidar map is the most at-risk bet; the car rig does not exercise the canopy or the tunnel; "the
way through" sits close to navigation, and the workable line is that the system says what is
unseen while safety is a human or robot judgement. It named drone software that maps in real
time (DJI Terra, Pix4D), not checked here.

**The screenshots the owner shared (2026-11-29).**

- MOLA cloud: upload a ROS 1, ROS 2 or MCAP recording; topics found automatically; lidar-inertial
  SLAM with loop closure; georeferencing with GNSS; LAS, PLY and KMZ out; camera intrinsics from
  video and lidar-to-camera extrinsics with a board. The batch shape of the problem.
- A real-time lidar and camera pipeline on ROS 2: 31 ms of a 100 ms budget per sweep; ground
  removal and grouping points into objects. Temporary objects belong out of a map of the place.
- A study of a Waymo-trained 3D detector: 64% of missed cars with one to five lidar points got no
  box at all; failures split into more data, a better model or a better sensor.
- A Maya site flagged by agents in public airborne lidar, not yet verified on the ground: a recce
  can start from data that already exists, and a find stays a candidate.
- OpenGeoWorld: 3D surroundings from open map data in the browser (MIT); GLB, GeoJSON and 3D
  Tiles out. OSM data is ODbL.
