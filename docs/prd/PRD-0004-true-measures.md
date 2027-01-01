# PRD-0004 True measures: markings, known points and measuring on the model

> **Status:** Draft, 2026-12-31. A proposal for 0.3, beside
> [PRD-0003](PRD-0003-from-photographs-to-a-finished-result.md). Nothing here is built beyond what
> "What exists" names.
> Sources: the owner, 2026-12-31 ("markings are key to establish true measures; we rely on the data
> sets that bring them and make sure we understand them"); the science review of 2026-12-30
> ([v2 plan](../wip/v2-plan-2026-12-26.md)); the plan for scale and reference points of 2026-12-24
> ([plan](../wip/plan-cameras-scale-print-2026-12-24.md), section 3);
> [ADR-0013](../adr/ADR-0013-gps-in-photographs-gives-size-up-and-place.md); a reading of the data
> sets on the project's machines on 2026-12-31; the code named below.
> Anchors: [PA §audiences/drone-crew](RC-PA.md), [§audiences/diver](RC-PA.md),
> [§promises/honest-datasheet](RC-PA.md), [§principles/say-what-is-unknown](RC-PA.md),
> [§principles/standard-terms](RC-PA.md)

**Why this is a PRD.** It argues for what a person does to make a model measure true, and what they
are told about how true it is. How points enter the camera solve and how a file is read belong to
RFCs; what is on screen to a UX spec.

## The problem

A model from photographs alone is consistent, not true. Its size, its place and its up come from
somewhere outside the photographs, and how far to trust a length is known only when something
independent checks it.

Recce can size a model in four ways today, and check one in none that a person can reach:

- The report says *"No accuracy check: no reference or check points were given"* until check
  points are given. Before piece 1 of this document the Studio had no place to give them.
- The only marking Recce understands is its own printed sheet. A diver's scale bar, a surveyor's
  target and a calibration board mean nothing to it.
- A marking gives size, and nothing else: not where the model sits, not which way is up, and it
  does not take part in solving the cameras.
- A person can measure one thing on the model: the distance between two points. Piece 6 adds the
  rest.

## Two words

- A **control point** is a point whose true position is known and that Recce *uses*: to size, turn
  and place the model.
- A **check point** is the same kind of point, *held back*. Recce does not use it; it only says how
  far the model is from it. The error at check points is the accuracy of the model. The error at
  control points is not: the model was fitted to them.

A model with control points and no check points has been corrected and not checked, and the report
says so.

## What exists

| | State |
| --- | --- |
| Distance between two picked points, with its "±" from how exactly the points were picked | Built (Studio) |
| A typed known distance sets the size; several are combined, a disagreement is said | Built (`src/recon/project/scale.py`) |
| Recce's printed sheet: two ArUco markers, 50 mm sides, centres 150 mm apart. Found in the photographs, each corner worked out from every photograph that sees it, lengths that disagree by more than 2% give no size | Built (`src/recon/markers.py`) |
| Size, up and place from GPS in the files, applied after the solve | Built (ADR-0013) |
| Surveyed points as check points: `label,X,Y,Z` and `photo,label,x,y`, fitted, each judged by a fit that left it out | Built (Studio's report, and the command line; `src/recon/ruler/control_points.py`) |
| Check points seen on their photographs and on the model; the printed sheet seen on its photographs, by a fresh look | Built (Studio) |
| Control points that size, turn and place a model when it is read, with check points held back ([ADR-0049](../adr/ADR-0049-control-points-place-a-model-when-it-is-read.md)) | Built (Studio; the accuracy tool with `--point-roles`) |
| A laser scan or reference cameras to compare with | Built, command line only (`src/recon/ruler/`) |
| Known lengths between points of the model, as a file | Built, command line only (`src/recon/ruler/scale.py`) |
| Marking a point by hand, with the other photographs offered ([ADR-0050](../adr/ADR-0050-points-are-marked-by-hand-and-nothing-of-the-survey-guides-it.md)) | Built |
| A bar given by its two marked ends, several in one scene ([ADR-0051](../adr/ADR-0051-scale-bars-are-given-by-their-two-marked-ends.md)) | Built (Studio) |
| A surveyor's printed target: a rough click moves onto its centre, which the person saves or not ([ADR-0053](../adr/ADR-0053-the-program-centres-a-mark-on-a-printed-target.md)). It is not found by itself in a photograph | Built (Studio) |
| Path, height, angle, area, volume and section on the model ([ADR-0054](../adr/ADR-0054-shapes-are-kept-in-model-units-and-sized-when-read.md)) | Built (Studio); run on made meshes only |
| Any printed marking but our sheet; points or GPS inside the solve | Missing |

## The data sets this is built on

Read on the project's machines on 2026-12-31. What a set can prove depends on what it brings: the
points' positions, and where each is seen in the photographs.

| Set | It brings | Seen in the photographs | It can prove |
| --- | --- | --- | --- |
| **HovoPhoto40**: a summit, 40 photographs in each of five years (CC BY 4.0) | Surveyed points by total station: 22 in 2018, 9 to 29 in the other years, in a local frame | Yes, as a file: 116 to 321 pixel positions a year. The targets are printed quartered circles, not codes | Control and check points from a file; the error at points held back; the same points across five years |
| **Soneva reef plots**: under water, two action cameras (CC BY 4.0) | Scale bars of 0.5 m, and their depth | The pixel positions of both ends of each bar, for six surveys. Some ends are seen once only | A scale bar given by its two marked ends, with no code on it; several bars in one scene |
| **Iuvanum theatre**: a drone, 146 photographs (CC BY 4.0) | 63 points by RTK, in map coordinates; a laser scan | No file. Small white squares are visible | Marking a point by hand in the photographs; a model in map coordinates; a surface checked against a scan |
| **AquaMVS**: a laboratory tank, a rig of 13 cameras (CC BY 4.0) | A board with known corners | A ChArUco board, by its documentation | A coded board found by itself, under water |

Behind these four, to be opened further: **EuroSDR RPAS** (a quarry flown by five drone instruments, each with precise positions of its
own; 8 control points and about 59 surveyed stations that its authors call independent checkpoints;
no pixel positions in the files read; CC BY 4.0 by its record, which asks that its paper be cited;
only the second of its three parts is on the project's machines), **MANATEE** (coded circular targets and a bar visible in
the photographs, no file of lengths), **Sweet Corals** (bars of 0.3 m, no pixel positions),
**ETH3D** (laser scans of 13 scenes and reference cameras, no points; the courtyard is in use).

Not known yet, and named so that nobody builds on a guess:

- HovoPhoto40's files do not state their unit; the accuracy tool's note says the points are good to
  about 4 mm, and two of them are 10 cm off in height.
- Which 15 of Iuvanum's 63 points its authors used as control points, and its map projection.
- MANATEE's bar lengths and the identity of its targets: its paper has them, the files do not.
- The size of AquaMVS's board squares, in the lines read.
- Only one photograph of each set was looked at for visible targets.

## The idea

**A person gives Recce what they know, Recce says what it did with it, and what is held back says
how true the model is.**

| A person has | They do | Recce does | The report says |
| --- | --- | --- | --- |
| A tape and nothing else | Type one or more distances between points they pick | Sizes the model; with two or more, says how well they agree | *Size from 2 distances, within 0.6%. No accuracy check.* |
| A printed marking: our sheet, a coded target, a board | Lay it in view | Finds it in the photographs by itself | *Size from 3 bars, within 0.4%.* |
| A bar or a target with no code | Mark its two ends, or its centre, in a few photographs | Offers the same point in the other photographs, for a yes or a no | The same, and how many photographs each end is seen in |
| Surveyed points, as a file | Add the file to the project, and mark each point if no file says where it is seen | Uses some to size, turn and place the model; holds the rest back | *Placed on 10 control points. At 12 check points: 8 mm typical, 31 mm largest.* |
| GPS in the files | Nothing | As today, and later inside the solve | *Size and place from GPS, good to metres.* |

- **Held back by default.** From 11 points seen in two photographs, Recce holds some back without
  being asked, and says which. A person may change the choice; they cannot hide it.
- **Every number carries where it comes from**: which points, which bars, how many photographs saw
  each, and what was left out and why.
- **A point that does not fit is shown, not dropped in silence.** HovoPhoto40 has two such points; a
  person should see them stand out and decide.
- **It is the same in every later version.** The points, the marks and the choice of what is held
  back are part of the project's record ([ADR-0042](../adr/ADR-0042-a-pass-records-everything-that-was-chosen.md)).

### Where it lives in the six steps

| Step of [PRD-0003](PRD-0003-from-photographs-to-a-finished-result.md) | What is added |
| --- | --- |
| 1 Photographs | A file of points or lengths joins the set, as a photograph does |
| 2 Align | The markings found, the points marked, and what they give: size, up, place. "Take more, or go on?" also asks for a marking seen too seldom |
| 3 to 5 | Nothing. The model is placed when it is read; the products stay in the model's own frame until piece 7 |
| 6 Finish | The report's own screen: what the model was placed on, the error at what was held back, and every limit. Measuring on the model |

### Measuring on the model

One layer, on the shape or the colour, with every result kept in the project and exported as a
table.

| Tool | Answers |
| --- | --- |
| Distance, and a path of several | How long, how far round |
| Height above a plane a person sets | How high above the floor, the deck, the sea bed |
| Area on the surface, and seen from above | How much wall, how much ground |
| Volume above or below a plane | How much was dug out, how much is heaped |
| Angle | How steep |
| Section | The outline where a plane cuts the model |
| Change between two passes | Where it grew or shrank, and by how much ([UXS-0001](../uxs/UXS-0001-compare-two-passes.md)) |

Each says how sure it is. Where the model has no size, a tool gives its result in the model's own
units and says so; where the model has holes, a volume says what it could not close.

## The order

Each piece is usable alone and is proven on a named set before the next begins.

| # | Piece | Proven on |
| --- | --- | --- |
| 1 | Check points in the Studio: the two files the accuracy tool reads, and the error at them in the report. **Built 2026-12-31** ([ADR-0048](../adr/ADR-0048-check-points-are-given-to-a-project-and-judged-in-the-studio.md)) | HovoPhoto40, 2018 |
| 2 | Control and check points: some place the model, the rest are held back. **Built 2026-12-31** ([ADR-0049](../adr/ADR-0049-control-points-place-a-model-when-it-is-read.md)); run on 2018 only | HovoPhoto40, all five years |
| 3 | Marking a point by hand, with Recce offering it in the other photographs. **Built 2026-12-31** ([ADR-0050](../adr/ADR-0050-points-are-marked-by-hand-and-nothing-of-the-survey-guides-it.md)); not run on Iuvanum | Iuvanum |
| 4 | A bar by its two marked ends; several bars. **Built 2026-12-31** ([ADR-0051](../adr/ADR-0051-scale-bars-are-given-by-their-two-marked-ends.md)); not run on Soneva | Soneva |
| 5 | More printed markings found by themselves: a coded board first | AquaMVS; then MANATEE |
| 6 | Measuring on the model: height, path, area, volume, angle, section. **Built 2027-01-01** ([ADR-0054](../adr/ADR-0054-shapes-are-kept-in-model-units-and-sized-when-read.md)): the service and the Studio's Live page; run on made meshes only | A set whose true figures are known; to be chosen |
| 7 | Points and GPS inside the camera solve, not after it ([RFC-0029](../rfc/RFC-0029-points-and-gps-inside-the-solve.md), open) | HovoPhoto40 and a drone set with RTK |

Piece 1 is small: the computing exists. Piece 7 is the science review's point and changes the
camera solve; it needs an RFC and its own measurement first.

## What is left out

| Left out | Why |
| --- | --- |
| Laser scans in the Studio as a reference to check against | Later; the accuracy tool reads PLY today, and Iuvanum's scan is in a format it does not read |
| A network of targets designed by Recce for a site | After the common markings are understood |
| Certified accuracy, as a surveyor signs it | Recce states what it measured and how; it signs nothing |
| Map projections beyond carrying the points' own frame through | [ADR-0013](../adr/ADR-0013-gps-in-photographs-gives-size-up-and-place.md) names one frame; more is its own decision |

## Settled on 2026-12-31 (owner)

| Point | Decision |
| --- | --- |
| Measuring on the model | Belongs to 0.3 |
| Which printed marking first | Left to the project, which takes them in this order: a plain bar marked by its two ends (any bar a diver or a surveyor owns; Soneva), then a surveyor's printed target (HovoPhoto40), then a coded board |
| The four sets to rely on | HovoPhoto40, Soneva, Iuvanum and EuroSDR. EuroSDR's and Iuvanum's points have to be marked in the photographs by hand, so piece 3 comes before either is used. AquaMVS and MANATEE wait for coded markings |
| How many points are held back | Up to about ten points all are used, and the report gives the error at each point from a fit that left it out, as the accuracy tool does today. Above that, about a third are held back. A person may change the split and may hold back none; the report then says "placed, not checked" |

## Sharpest threat

The sharpest threat: a number that looks true and is not. A model placed on control points shows
small errors at those points by construction, and a person reads them as accuracy. If the error at
held-back points is not the first thing the report shows, and "not checked" is not said as plainly
as today, this work makes Recce's figures look better and mean less.
