# RFC-0029: Surveyed points, scale bars and GPS inside the camera solve

> Status · Draft v0.3 · 2027-01-01
> TA anchor · [RC-TA §contracts/agent-stage](../adr/RC-TA.md#contractsagent-stage)
> Related · [PRD-0004](../prd/PRD-0004-true-measures.md) (piece 7) · [ADR-0013](../adr/ADR-0013-gps-in-photographs-gives-size-up-and-place.md) · [ADR-0049](../adr/ADR-0049-control-points-place-a-model-when-it-is-read.md) · [ADR-0050](../adr/ADR-0050-points-are-marked-by-hand-and-nothing-of-the-survey-guides-it.md) · [ADR-0055](../adr/ADR-0055-one-gps-height-per-flight.md)
> Closes into · ADR (pending)
> Why this is an RFC · It changes what the cameras depend on, what a check point is independent of and what a change of role costs, with four workable designs. A measurement decides before code: a wrong choice bends good models, or makes figures look better and mean less.

**Decided (owner, 2027-01-01):** where a project has surveyed points, they also help solve the
cameras, mainly for drone flights and hurried captures. `pyceres` may become a dependency if it is
needed. Which design, and how it is offered, stay open.

## The question

Does anything a person knows about the world enter the **bundle adjustment** (the step that moves
cameras and points together until they agree with the photographs), and if so how? Today nothing
does. GPS gives size, up and place on the node after
it (ADR-0013); surveyed points do the same when a model is read (ADR-0049); printed markers and
bars size it. Each is a **similarity**: one shift, one turn, one size for the whole model. It cannot
straighten a model that is **bent**: a long wall, a corridor, a drone block that domes, an underwater
pass. A check point then shows an error that no placement removes. Professional photogrammetry
programs put control points and camera position priors into the adjustment.

## What is measured

| Measured | Figure | Source | What it says of bending |
| --- | --- | --- | --- |
| A summit set, 2018, 40 photographs; 20 points, each left out of the fit that judges it | 10.8 mm rms at 3,200 px, 12.0 at 6,400. Two more points are 10 cm off in height, for the published cameras too | [v2 plan](../wip/v2-plan-2026-12-26.md) | Nothing: no bend term was fitted |
| The same matches, the lens centre freed in one more adjustment | rms 12.0 to 5.1 mm, median 9.4 to 3.0, largest 32.7 to 12.9 | v2 plan; [ADR-0041](../adr/ADR-0041-the-principal-point-is-found-where-the-photographs-tell-it.md) gives 12.0 to 6.9 for the built rule | Much of what looked like survey error was the camera model |
| A quarry drone flight with RTK, 430 photographs (a prototype, not the engine) | With no priors in the solve, 7.9 m median from RTK after a fit. With priors on half, a dome remains: centre 0.24 m, outer ring 0.09 m | [RC-P8](https://github.com/chipi/recce/tree/main/prototypes/RC-P8-learned) | This set bends, and position priors change the bend |
| The same flight's ground against survey points | Spread (std) 0.27 m as mapped with priors, 0.15 m after an adjustment tied to all RTK centres, 0.11 m with the focal length free too. The mean offset goes from -1.00 to -0.46 m | RC-P8, "The height offset against the survey" | A part that no shift removes falls when positions enter the adjustment |
| Two flights whose height reading jumps by 58 m; a receiver 1.6 m aside between flights | One height and one small drift a flight make all 146 positions fit | ADR-0055 | A fault of the receiver, not of the model's shape |
| The half pixel in the printed sheet's corners | 0.50 px off before, within 0.05 px after; 0.22 to 0.92 mm before, 0.05 to 0.30 mm after, on a drawn sheet | [open list](../wip/open-2026-12-31.md) | Nothing: a fault of reading marks |
| A summit set, 40 photographs, 24 without camera data and solved with one radial term | 21.7 mm rms at 29 points; 3.6 mm with the full lens model, no points in the solve | [ADR-0057](../adr/ADR-0057-a-camera-is-not-held-to-one-radial-term-it-does-not-have.md) | A bend of the camera model, mended without points in the solve |

**A small bend in today's engine** (2027-01-01, not re-run by the prototype). The summit, each point
judged by a similarity fit that left it out, and the same with a bend allowed:

| Year | Similarity | With a bend |
| --- | --- | --- |
| 2022 | 3.6 mm | 3.7 mm |
| 2018 | 5.5 mm | 3.3 mm |
| 2024 (13 points) | 8.5 mm | 4.6 mm |

Two sets of three hold a bend the similarity cannot remove.

**What is not known.** Whether an adjustment with the marks removes that bend: no real set is run
through design A or B. The drone flight is the closest: it ran in a prototype with another lens
rule, and its ground figures compare a terrain grid, not points marked in photographs. Iuvanum's
points are mostly not visible in the photographs (open list), so that set cannot serve.

## What pycolmap 4.2.1 offers

Read from the installed package; "tried" means run on 2027-01-01 on a synthetic model of six cameras.
Looked at again for the prototype: the options of the adjustment hold one loss for every residual,
and the configuration can hold a pose, a camera's lens or a point, and weigh none. A position prior
belongs to a sensor's data, that is to a camera's place, never to a 3D point.

| Need | Offered |
| --- | --- |
| A camera position prior with its own 3x3 covariance | Yes: `PosePrior`, Cartesian or WGS84. One fallback standard deviation where a file gives none |
| Priors during mapping | Yes: `use_prior_position` with a robust loss, off by default and off in Recce. Not tried here |
| A last adjustment with priors | Yes: `create_pose_prior_bundle_adjuster`, with a robust loss. It first moves the **whole model** onto the priors, held points included (tried) |
| A marked point as a new 3D point with its observations | Yes: append 2D points, `add_point3D` (tried) |
| Hold that point at a fixed place | Yes: `add_constant_point` (tried). Hard: it does not move at all |
| A **weight** on a 3D point's surveyed position, or on one observation | Not found in the API |
| Custom cost functions | Not usable: they need `pyceres`, which is not installed and is a new dependency. Without it the adjuster's `problem` cannot be read (tried) |
| Uncertainty of cameras and points | `estimate_ba_covariance`. Not established: whether it counts prior residuals |
| A separate height offset for each flight | No |
| A bend term | No |

The pass's stored model (`sfm_tar`) holds only the **undistorted** model: an adjustment there cannot
refit the lens. One that does runs inside `sfm/colmap` or needs the distorted model as a new output.

## Designs

| | A: a last adjustment with the control marks | B: GPS priors, in mapping or in the last adjustment | C: a bend fitted after the solve | D: leave it |
| --- | --- | --- | --- | --- |
| How | Place the model as today, add each control point held or weighted at its surveyed place, adjust | Give each camera its position and covariance; for each flight subtract its height offset first (ADR-0055) | Similarity plus a few bend terms (a dome: one) fitted to the control points; cameras and solve untouched | Similarity only; the check error says how wrong the model is |
| Mends | A bend between and near the control points; focal and distortion where the lens is refit | A dome and drift where positions are good (RTK); little with metres of noise | The one shape of bend it has terms for | Nothing |
| Can break | One wrong point or mark pulls the model; with few photographs around a point, a local dent | A wrong flight offset or a drifting receiver bends a good model; a mapping with priors can split | Extrapolates wildly outside the points; every extra term lowers error at the fitted points whether or not it is real | Nothing |
| Cost | Minutes for the adjustment (not measured), then every dense product again | A flag and the priors, if in mapping; then a full solve and every product again | Seconds | None |
| The mesh from the cameras | Made again: the cameras moved | Made again | Vertices bent when read; a splat and `placement.json` (one 4x4) cannot carry it | Unchanged |

**Weighting in A.** The library gives hard or nothing. A hard 10 cm error goes into the model. The
soft hold works and needs no dependency: three synthetic cameras with fixed poses, along the three
axes, see the surveyed place at their middle, with focal length `D s / (sqrt(2) sigma)` for their
distance `D`, an image residual's standard deviation `s` in pixels and the survey's `sigma` in
metres. Neither `pyceres` nor an own solver is needed for it.

**What the prototype measured** ([RC-P15](https://github.com/chipi/recce/tree/main/prototypes/RC-P15-points-in-the-solve),
2027-01-01, made scenes, no real set; median error at check points, before to after):

| Finding | Figure |
| --- | --- |
| The lens must be refit, with the term it lacks | A 34 m corridor, 5 mm survey: 20.0 mm before, 17.9 with the lens held or refit as it is, 6.6 with a one-term camera made `OPENCV` |
| It gains where the survey is fine beside the bend | Corridor 5 mm: 20.7 to 10.3; dome 5 mm: 30.5 to 21.9; dome 50 mm: 61.9 to 61.4 |
| It can make a model worse | 110 of 1,146 runs, by a median of 3.2 mm and at most 31.9; better in 471, by a median of 8.8 |
| A sound strong orbit | Not moved at 20 and 50 mm; worse in 8% of runs at 5 mm (at most 24.4 to 26.5) |
| No rule read from control points decides well whether to keep it | Always keeping is wrong in 9.6% of runs; leaving one control point out, in 17.9% |
| A point 10 cm off is named where 10 cm is large beside the survey | 6 points, 5 mm: 94%; 6 points, 20 mm: 44 to 62%; 10 points, 20 mm: under 10%; 50 mm: almost never |

**B with marks** does not combine as it stands: the prior adjuster moves held points with the rest.

## Design B: measured and built for precise GPS (2027-01-01)

The owner decided that precise (RTK) GPS enters the solve whenever the photographs carry it.
[ADR-0061](../adr/ADR-0061-precise-gps-enters-the-camera-solve.md) records what is built: a last
adjustment with priors, not mapping with priors, kept only where held-back cameras say so.

| Flight, before the build | Positions after the solve only | In a last adjustment |
| --- | --- | --- |
| Real RTK flight, 215 photographs; every second position used, judged at the other 107 | 389 mm rms, largest 790 | 58 mm, largest 122 |
| The same, positions blurred to 2 m | 389 mm in shape | 389 mm: no gain |
| 112 photographs, positions simulated at 3 cm; 60 reference points, shape after a similarity | 720 mm | 65 mm; the ground stayed 0.7 m high |

GPS of metres gains nothing, so B is built for precise positions only. Designs A and C, and B with
marks, stay open; surveyed points do not enter the solve.

## Design A: measured on real photographs (2027-01-01)

The prototype's adjustment (`prototypes/RC-P15-points-in-the-solve/run_on_model.py`, lens upgraded),
rms at points that took no part. The flight: UseGeo, straight down, 430 x 380 m, reference points
of the authors' own adjustment, 50 to 54 judged, survey 2 cm. The summits: 8 random halves of the
points and one fixed, survey 5 mm.

| Set | Before | Against all matches | Against 1,000 tie points |
| --- | --- | --- | --- |
| Flight, 112 photographs: 6 points at the edge, 10, 6 and 4 inside | 1.31, 1.14, 0.69 m | no gain, 0.87, 0.39 m | 0.09, 0.11, 0.08 m |
| Flight, 224 photographs: the same | 1.07, 0.94, 0.53 m | 1.04, 0.83, 0.41 m | 0.12, 0.07, 0.07 m |
| Summits 2018, 2021, 2022, 2024 | 3 to 12 mm | 0.89 to 1.02 times | 1.17, 2.02, 2.21, 1.16 times (medians) |

- Against all matches the survey is outweighed: their errors are not independent, as the adjustment
  takes them to be. How many tie points to take was chosen on the 112-photograph flight.
- On sound models the strong pull does harm. The leave-one-out error at the control points tells:
  it falls to 0.07 to 0.47 of before in the 6 cases of the flight, and to 0.89 at best in the 36 of
  the summits (one of those fell to 0.89 and was worse at the points judged). **Kept only where it
  falls to 0.8 or less**, the limit design B has for its held-back cameras, all 42 are decided
  rightly.
- Open: one flight alone; a second place before it is built into the engine.

## Independence

The hard part. Today a role changes and the figure follows at once, and nothing of the survey
touches the cameras. With points inside the solve:

- **A check point is never in the adjustment**: not its position, not its marks, not as a weak
  observation. Its marks are read only afterwards, from the adjusted cameras.
- **Nothing chosen by looking at check errors.** Weights come from the stated accuracy of the survey
  and of a mark, the same for every project. No weight, loss or term count is a setting in the
  Studio.
- **A change of control role means adjusting again.** Until the new adjustment is done, the old
  model's error at a point that was control in it is not a check figure and is not served.
- **Placement stays instant and stays the default.** The adjustment is a separate act a person
  starts. Both models are kept, and the report says which one its figures are of.
- **Tuning by trial is recorded.** As ADR-0050 records marks moved after an error was served, a role
  changed and an adjustment made after that are counted and said: *"Adjusted again twice after check
  errors were shown."*
- **Marks made later**: a check mark needs no new adjustment. A control mark does; until then the
  report says how many control marks the model does not use.
- **The report says**: the adjustment used N control points; the error at check points before and
  after it; that control errors are not accuracy; and for each point its weight and what is left over.
- **The experiment spends independence**: designs and limits chosen on a set are tuned to it. One
  set, named before the run, is opened only for the final figures.

## A wrong point

The summit has two points 10 cm off in height. The rule:

- A weight follows the survey's stated accuracy. A file that states none is an open question below.
- A robust loss lets a far point lose its pull, never silently: the point is named with its
  disagreement and weight, and the person may set it aside (PRD-0004: "shown, not dropped").
- A test passes only if the summit with points 14 and 15 as control gives check errors within the
  run-to-run spread of the run without them.

## Existing projects, versions and stored results

- A project that does not ask for the adjustment gets today's result. No stored pass changes.
- The adjustment is its own stage, keyed by the solved model and the hash of the control points,
  their marks and the weights. Dense mesh and splat are keyed by its output, so they are made again
  and the unadjusted ones stay.
- If it needs the distorted model, `sfm/colmap` gets a new output and version, which marks stored
  passes out of date. Passes made before cannot be adjusted without solving again; the matching
  database a node keeps (ADR-0025) may spare the matching.
- Surveyed coordinates are the owner's (ADR-0049). A node gets them as metres about an origin that
  stays in the Studio, as it gets GPS positions (ADR-0013).

## Alternatives considered

- **Refine only the camera model.** Done for the lens centre (ADR-0041), with much gained on one
  set. It does not use what a person knows.
- **Points in the mapping from the start.** The mapper takes no held points, and a change of role
  would cost a full solve.
- **Replace the placement with the adjustment.** A late file would wait for a new pass (ADR-0049).
- **Use another program's adjustment.** A second camera model, and figures that are not Recce's.

## Proposal (recommended, not decided)

**D stays until real sets say otherwise.** The bend is measured on two summit years, and A with a
soft hold is prototyped on made scenes. Next: `run_on_model.py` of RC-P15 on the summit's years, with
the limits below agreed before the run. Where A passes, it is built as a separate act a person
starts, which keeps both models and states the check error of each; no rule switches to it by
itself. B is not prototyped. C only measures: as a product it changes a model without the
photographs agreeing.

## Closing evidence

**Step 0, no solve.** For each set, from the pass's triangulated points: fit the similarity, then the
similarity with one dome term and with one bend term along the long axis. Compare the error at each
point from a fit **that left it out**; the fitted error falls with any extra term and decides nothing.
Solve each set three times first and record the spread between runs.

| Set | What it needs first |
| --- | --- |
| Summit, five years (9 to 29 points, pixel positions given) | Nothing |
| EuroSDR drone block: 8 control points, about 59 stations, called independent by its authors | Marks by hand in the photographs; how many are visible is not known |
| A long or corridor set, or an underwater pass with bars at several places (Soneva: the bar lengths against each other) | The first is not in hand |

**Step 1, only where Step 0 shows a bend.** A prototype runs A and B on the solved models. Per set:
median, rms and largest check error; the same at an unused set held to the end; camera movement; the
time taken.

Proposed limits, to be agreed before the first run:

| Design | Build it when | Do not build it when |
| --- | --- | --- |
| A | On at least one set the median check error falls by a third, on no set does it rise by more than the run-to-run spread, and the wrong-point test passes | Any set gets worse beyond the spread, or a 10 cm wrong point moves other check points beyond it |
| B | On the drone block the check error left after one shift falls by a quarter, and on a consumer-GPS flight it does not rise | The gain needs settings chosen for that flight, or a consumer-GPS model gets worse |
| C | Never as a product; it only measures | |

**Stop rule.** If Step 0 finds no set where a bend term lowers the left-out error by more than the
run-to-run spread, neither A nor B is built for shape, the ADR records D, and the question reopens
with a set that shows a bend. An ADR names the design built, or D.

## Open questions (owner)

Answered 2027-01-01: surveyed points are to help the solve, and `pyceres` may become a dependency
if needed (the prototype needs none).

1. Is a person-started adjustment that remakes the mesh acceptable beside instant placement?
2. A points file states no accuracy: ask the person for one figure, or assume one and say so? The
   weight of the survey and the wrong-point test both rest on it.
3. Where the check error rises after an adjustment, is the adjusted model still offered? A choice
   made by check errors spends their independence.

Closing gate: Step 0, then Step 1 if it finds a bend. An ADR names the design built, or D.
