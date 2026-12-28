# RFC-0026: The lens, the port and a trial on a part of the set

> Status · Draft v0.2 · 2026-12-27 · revised after an independent review; the owner decided to follow
> it
> TA anchor · [RC-TA §contracts/agent-stage](../adr/RC-TA.md#contractsagent-stage) · §components/studio-engine
> Related · [RFC-0009](RFC-0009-refraction-and-housing-ports.md) · [ADR-0013](../adr/ADR-0013-gps-in-photographs-gives-size-up-and-place.md) · [the ruler](../reference/ruler.md) · [v2 plan](../wip/v2-plan-2026-12-26.md) (known distances, the camera set-up, rig and turntable sets)
> Closes into · ADR (pending)
> Why this is an RFC · The lens and the port can be asked of a person, read from a calibration, calculated, tried against the matches or left to the solver, each fails on some set, and a wrong choice gives no model or a bent one that looks good.

## The question

How does Recce know the lens and what stands in front of it (air, a flat port, a dome) well enough
to place the cameras, what do the photographs themselves hold of it, and what does Recce say where
they do not?

[RFC-0009](RFC-0009-refraction-and-housing-ports.md) asks how refraction is modelled exactly. This
RFC asks what the camera stage starts from and holds, and does not close that one.

## What exists (2026-12-27)

The code is described as of this date.

| What | Where | Today |
|---|---|---|
| Is it a fisheye | `fisheye_rule` in `stages/camera_meta.py` | `fisheye` in the lens name, else the maker's name (`FISHEYE_CAMERAS`), stated as a guess. A short focal length does not count (fixed with `sfm/colmap` 15) |
| Camera model | `colmap_model`; `_model_for` in `sfm.py` | `OPENCV_FISHEYE` for a fisheye; else `OPENCV` or `SIMPLE_RADIAL`; `OPENCV` behind a `flat` or `unknown` port |
| Which photographs share a lens | `_camera_groups` in `sfm.py` | By make, model, lens, focal lengths, size and, since `sfm/colmap` 16, the body's serial number as a hash. Where the files give no serial number, two cameras of one model on a bar share one lens |
| Starting focal length | `focal_pixels`, `_camera_params` | From the file's 35 mm equivalent; a fisheye whose file says none starts at half the long side. Times `PORT_FOCAL`: flat 1.33, dome 1.0, unknown 1.15. No change of shape |
| Trust in that start | `_set_prior_flags` | Port `unknown`: a non-fisheye's focal length is marked not known. A fisheye's is marked known (fixed with `sfm/colmap` 15) |
| What a person sets | `workflows.py`: `port`, `lens` | `uw-dslr` and `uw-action` set port `unknown`; `uw-action` and `action` set lens `wide`, which reaches only a camera whose file states no focal length. No Studio setting overrules the lens type |
| Whether the photographs hold the focal length | `determine_focal` in `sfm_checks.py` | Asked after the model exists: `determined`, `from-prior` or `undetermined`. Where they do not hold it, the file's value is held if it fits. Points behind a camera are left out of its error figures ([ADR-0014](../adr/ADR-0014-the-focal-length-test-leaves-out-points-behind-a-camera.md), 2026-12-28) |
| Under water, in the report | `stages/datasheet.py` | A limit: refraction at the port is not modelled |
| Preview | `recon.preview` | Grows a model one photograph at a time, at the device's pose where there is one, at most 4,000 features a photograph. Its camera is a pinhole with one radial term; it knows no port and no fisheye |

A preview is fed by a capture and by imported photographs whose files state a focal length. A
project whose photographs it never places has no live preview
([first project](../guide/first-project.md)).

## Evidence

Hand runs on the ladder's host, 2026-12-27. One run of each case: they show what happened, not how
often. The calculations and tests below are scripts outside the product.

### The two sets

| | Set A, "coral tray" | Set B, "reef" |
|---|---|---|
| Photographs | 228, GoPro HERO10, 5568x4176 | 200 consecutive of one camera of a two-camera rig, GoPro HERO13, 5568x4872 (5,123 per camera) |
| Subject | Coral fragments on a flat plastic grid in a tank | An open reef with relief |
| Ships with | A calibration file: in air f 2671.62 px (fy 2669.86), principal point offset 19.16 and 8.67 px, k1 0.0064, k2 0.0018, rectilinear; the refractive interface: glass 6 mm from the lens, 3 mm thick, tilted under 1 degree, indices 1.0003, 1.473, 1.333 | Scale bars of 0.3 m at five places with their depths (3.8 to 10.2 m); the plot's corners by GPS |
| Note | Recce's intake ignores the file: it is not a picture | The two cameras' clocks differ by about six seconds |

### Set A: two different failures

The full pass in the Studio ran with the port `unknown`: a fisheye whose focal length is marked not
known, the setting under which the solving library verifies no pair. It failed after 35 minutes:
"no model: the photographs did not match each other".

A reproduction by hand, to keep the matching database, ran with no port, so the focal length was
trusted (83 minutes). It failed differently: pairs verified, and the mapper placed 3 photographs.
The table is the reproduction's.

| Matching, in the reproduction | Pairs |
|---|---|
| With raw matches | 25,878, every pair |
| Verified with 15 or more inliers | 12,307 |
| Verified with 100 or more | 11,809 (best 8,486 inliers) |
| Verified only as uncalibrated | 11,753 |
| Verified as calibrated | 374 |
| Verified as planar or panoramic | 180 |
| Photographs the mapper placed | 3 of 228 |

In the reproduction the matches were there and the lens was wrong.

### Set A, the placing step again on that database, only the lens start changed

| Lens start | Placed of 228 | What the solver did |
|---|---|---|
| File's "15 mm equivalent" (2413 px), fisheye, all free | 3 | Focal ran to 3260 px, large distortion |
| That times 1.33, fisheye, all free | 2 | Focal ran to 5481 by 6654 px |
| Fisheye with distortion held at zero, focal free, two starts | Six models of 14 to 19 each | Focal ran to about 130,000 and 61,000 px: a wrong lens type, frozen |
| Fisheye behind a flat port by Snell's law, file's or publisher's focal, held or free | No model | |
| **Rectilinear behind a flat port by Snell's law from the publisher's in-air focal length and principal point, all held** (under water 3561 px, k1 0.402, k2 0.114, k3 0.398, fitted to within 2.5 px over the frame) | **226, one model** | 192,046 points, 1.24 px reprojection, under nine minutes |
| The same start, everything free | No result: stopped after over an hour | |

The calculation in the row that solves leaves out the file's small in-air distortion (k1, k2).

### A test against the matches, without a solve ("the ray test")

Each matched point of a pair becomes a viewing ray under a candidate model. The figure is the
median share of a pair's matches that one rigid camera movement explains.

| Candidate | Set A, 40 best verified pairs | Set B, 12 best raw pairs |
|---|---|---|
| Rectilinear, flat port | 67% (publisher's focal) | 34%, no clear peak |
| Rectilinear, no port | 30% (publisher's focal) | 32%, no clear peak |
| Fisheye, flat port | 29% (publisher's focal), 28% (file's) | 48%, peak at an in-air focal length of 2600 px |
| Plain fisheye | 17%, 15%, 14% at 1.33, 1.15 and 1.0 times the file's focal | 20% |

With no port set Recce starts a plain fisheye at 1.0 times the file's focal length; with `unknown`,
at 1.15.

The test ranks candidates; its figure is not a measurement:

- The inlier threshold is 0.75 px for a plain model and in effect 1.0 px for a model behind a port,
  whose in-air focal length sets it.
- The figure drifts upward with the focal length for any model, so only a peak inside the swept
  range means something.
- On the tray the winner is scored at the publisher's focal length only. Rectilinear without a port
  is not tried at the under-water focal length, and rectilinear behind a port is not swept. The test
  shows the lens type there, not that the port is found without knowing the focal length.
- The reef scan is 12 pairs, one draw each, in steps of about 300 px, with no spread. One finer sweep
  of rectilinear behind a port takes 30 pairs.

For the lens type the tray result is decisive. On the reef, 48% against 34% is suggestive; the free
solve below is the better evidence there, since a rectilinear form misfits the solved lens by
449 px rms.

### Set B

| Run | Result |
|---|---|
| As Recce runs it (fisheye, port `unknown`, the committed code) | Failed in five minutes with the same sentence: 8,022 pairs with 15 or more raw matches (best 6,976), all verified with 0 inliers, configuration "degenerate" |
| The best pair, the library called directly, the same fisheye camera | Verification that uses the lens data: 6,395 inliers of 6,976. Verification that ignores it: 0 |
| The best pair, a plain pinhole | About 6,480 either way |
| Focal length trusted, nothing else changed | 1,839 pairs verified, 200 of 200 placed, 166,802 points, 1.30 px. Lens left free: 3293 px, k 0.176, 0.417, -0.459, 0.735 |
| Snell's law for an equidistant fisheye behind a flat port from 2600 px in air (calculation) | 3484 px, k 0.117, 0.292, -0.646, 1.023: up to 62 px from the solved lens at mid-field |
| That calculated lens held fixed | No model |

The reef needs no trial: the fix to the focal length's flag places all 200.

The reef's lens is not an ideal equidistant fisheye. No in-air focal length brings "equidistant plus
flat port" closer to the solved lens than 36 px rms (worst 76 px), at 2568 px, near the ray test's
2600. A held lens of an idealised form cannot reach it, so that failure says nothing about holding a
measured one.

### The port, by calculation

For the tray's rectilinear lens a flat port moves the frame's corner 841 px beyond what 1.333 times
the focal length gives. Two radial terms fit the change of shape to 10 px, three to 1.3 px. No run
shows what this costs: the two-term trial did not run, and the model Recce takes behind a port has
two terms.

### One viewpoint

A calculated port treats the camera as having one viewpoint. A simple model (6 mm gap, 3 mm glass,
thin-plate geometry, not a ray trace of a real housing) puts the error at the corners under 1 px
beyond about 1 m and about 2 px at 0.3 to 0.5 m, for a calibration used near the distance it was
made at. RC-P12's 4.8% scale error ([RFC-0009](RFC-0009-refraction-and-housing-ports.md)) is another
camera and housing at close range and does not transfer in size.

### What the two sets say

- A focal length marked not known breaks a fisheye set: the pairs verify to nothing. The coral pass
  has the same setting. This fault and the focal-length rule for fisheyes are fixed
  (`sfm/colmap` 15).
- The lens type differs between two cameras of one maker: the maker's name does not give it.
- The port matters on the tray. Today it is a fixed factor with no change of shape.
- A measured in-air calibration, carried under water by the calculation and held, solves the tray.
  No other trial on it places more than 19 photographs.
- Matching does not depend on the lens. Verifying the reef's 8,022 pairs again under another lens
  takes 5 to 65 seconds (41 and 65 where pairs verify).

The owner's point, as a photographer: a fisheye is a kind of lens, how it maps the view, and has
nothing to do with focal length. Rectilinear lenses are made well under 14 mm, and an action camera
delivers straightened pictures in some modes.

### What v0.1 claimed and the evidence does not support

| v0.1 claimed | What the evidence shows |
|---|---|
| The tray's pair table is the pass as Recce runs it | It is the reproduction's, with no port. The pass ran with port `unknown` |
| "A flat scene does not determine the lens; a scene with relief can" | Not shown. The two runaway focal lengths come from a fisheye model with distortion frozen at zero on a rectilinear lens. The trial that would test it (the rectilinear lens behind the port, everything free) gave no result. What matters is whether the photographs hold the lens; a flat scene shot at varied tilts does |
| The "matrix not positive definite" lines of the free trial | They are not in the saved logs. The one saved stack of a stuck trial is in the search for a starting pair |
| "A held lens works when measured and fails when only estimated" | The second half is not shown: the reef's held lens has an idealised form |
| The calculated reef lens has the same shape as the solved one | It is up to 62 px from it |
| A trial on a part of the set is the way to the lens | The reef needs none, and matches already made can be verified under another lens |
| The reef's ray test takes 30 pairs | Its table's figures take 12 |
| "The port matters in both sets" | The reef places 200 of 200 with no calculated port |

### Reported elsewhere (not verified here)

| Report | Source |
|---|---|
| Scale the in-air focal length by about 1.3, or calibrate under water in the housing | [A practical guide](https://oceanrep.geomar.de/id/eprint/61802/7/DSM0001_Practical%20Guide%20for%20Underwater%20Photogrammetric%20Reconstruction_v1.0_final.pdf) |
| A flat port gave a focal length about 34% longer than in air, lens values an order of magnitude less stable than a dome's, and 30 cm of error on a reference distance | [ISPRS 2017](https://isprs-archives.copernicus.org/articles/XLII-2-W3/481/2017/isprs-archives-XLII-2-W3-481-2017.pdf) |
| Distortion terms absorb refraction, so a plausible focal length does not show it was handled | [Sensors](https://doi.org/10.3390/s26216871) |
| A flat-port calibration holds at one working distance | [ISPRS 2022](https://isprs-archives.copernicus.org/articles/XLVIII-2-W2-2022/127/2022/isprs-archives-XLVIII-2-W2-2022-127-2022.pdf) |
| Explicit refraction in the solver exists as an extension of COLMAP, and as a warp of the pictures before solving | [Refractive COLMAP](https://arxiv.org/pdf/2403.08640), [a warp](https://arxiv.org/pdf/2610.07788) |

Metashape is also reported not to model the port.

## Proposed design *(proposed)*

### A. Two separate properties

**Lens type** is rectilinear or fisheye: how the lens maps the view in air. **What is in front of
it** is air, a flat port or a dome. Neither is read from the focal length. The maker's name is a
starting guess and nothing more.

### B. The port is calculated

- **Flat:** Snell's law at the glass, applied to the lens's in-air behaviour, gives the longer
  focal length and the change of shape, for either lens type. The result is fitted to a camera
  model the solver has, with enough radial terms to hold it.
- **Dome:** nothing changes when the lens sits at its centre.
- **Inputs:** port type; salt or fresh water, salt by default; optionally glass thickness, gap and
  dome radius.

This replaces the fixed factors. It treats the camera as having one viewpoint, a start that holds
beyond about 1 m and weakens in close-up work, so the datasheet keeps a stated limit for the port.

### C. The next candidate lens, on the matches already made

Matching does not depend on the lens, so another candidate costs a verification and a placing, not a
matching.

- A ray test over the whole set's best pairs, with the solving library's own camera models and with
  spreads, ranks the candidates.
- Where placing fails, Recce places again with the next candidate on the kept matches.

There is no part of the set to choose and no risk of a part standing for the whole.

### D. What is held

A calibration that comes with a set, or that a person supplies, is held. It is what solves the coral
tray, so it is built first among the new things.

The rule is `determine_focal`'s, extended from the focal length to the lens, and from the file's
value to a calculated or measured lens. It depends on that test leaving out points behind a camera ([ADR-0014](../adr/ADR-0014-the-focal-length-test-leaves-out-points-behind-a-camera.md)).

| The lens Recce has | The photographs hold the lens | They do not |
|---|---|---|
| Measured (a calibration, carried under water by the calculation where needed) | Held | Held |
| Calculated from an idealised lens | A start, never held | Held; the pass is `partial` with "shape not verified", and the ruler's flatness check runs |

An in-air calibration of the same camera and mode, shot on land at any time and carried under water
by the calculation, is the answer for a set whose photographs do not hold the lens. A person does it
once per camera, and it becomes the lens list.

A pass fails only when the cameras cannot be placed.

### E. A camera set-up per project, reusable

It extends the [camera set-up of the v2 plan](../wip/v2-plan-2026-12-26.md#a-camera-set-up-the-owner-assembles-owner-2026-12-27).

| Field | Choices |
|---|---|
| Lens type | Auto, Normal, Fisheye |
| Where shot | Air or under water |
| Port | Auto, Flat, Dome |
| Calibration | None, a calibration shot, a file, a lens list |
| Rig | Single, several |
| Reference | None, scale bars, markers, GPS, depths |

Everything is automatic by default and a person's setting always wins. The set-up stays behind
"Auto". One visible line at import says what Auto assumed, with a way to change it. The under-water
workflows ask the port when a project is created: the `unknown` start is wrong for a flat port and
for a dome. The rig and reference fields come later.

### F. A calibration file that comes with a set

Import notices it and offers it. A file that states a refractive interface fills the port's inputs.

### G. The ruler gets a check it lacks

[The ruler](../reference/ruler.md) measures known lengths only when given a file of them
(`--lengths`). It gains:

- whether a flat scene comes out flat, since a wrong port or lens bends it into a bowl;
- known lengths and depths read from a set's own file.

### H. A trial on a part of the set, later

The owner's ask: test on about the first hundred photographs and iterate fast. It comes after C and
D, only where matching the whole set takes long, and only where the lens is in doubt: a type guessed
from the maker, a port set, no focal length in the file, or an earlier pass that failed on placing.
It never runs for a phone capture.

It is a fallback: it overrides the default only when the default fails its solve and the alternative
passes. Its lens is a start, never held. Its model is not delivered.

| How it fails | What that asks of it |
|---|---|
| A consecutive stretch has small baselines, and may look straight down over flat ground | Several stretches, away from both ends |
| Two cameras of one model share one lens where the files give no serial number | It runs per camera, which the grouping does not give for such files |
| A confident wrong choice breaks sets that solve today | It does not override a default that solves |

### Not built now

- Explicit refraction in the solver: it does not cure a set whose photographs do not hold the lens.
- The rig and reference fields of the camera set-up.
- A focal length prior inside the adjustment.

## Built so far

[ADR-0018](../adr/ADR-0018-a-guessed-fisheye-is-placed-again-as-a-normal-lens.md) (2026-12-28)
builds part of step 2 ahead of step 1: the lens type as a person's setting (**Auto**, **Normal**,
**Fisheye**, from A and E), and placing again with the next lens on the matches already made (C),
for two cases only: a fisheye guessed from the maker's name is tried as a normal lens, and a camera
whose files state no focal length as a fisheye. The ray
test, the calculated port, the calibration file and the rest of the camera set-up are not built.

## Order of building *(proposed)*

| Step | Holds |
|---|---|
| 1 | A calibration from a file, held |
| 2 | The ray test and placing again with the next lens, with a manual override. "Normal" for the lens is the smallest first step |
| 3 | The reference (scale bars and depths) and the flatness check |
| 4 | The trial on a part of the set |
| 5 | The rig |

The [v2 plan](../wip/v2-plan-2026-12-26.md) says what comes before step 1.

## Alternatives considered

| Alternative | Why not |
|---|---|
| Keep the fixed factors and let the solver absorb the rest, as Metashape users are reported to do | No change of shape at a flat port; fails on the tray; a bent model looks good |
| A trial on a part of the set as the first step | Matches can be verified again under another lens in seconds; a part may not stand for the whole |
| Explicit refraction in the solver | Exact, also for close-up work, but a new dependency or a fork of the solving library, and no cure where the photographs do not hold the lens |
| Warp the pictures to a pinhole view before solving | Changes every pixel the dense stages read |
| Always self-calibrate | Works on the reef, fails on the tray |
| Always ask the person the lens | They often do not know which mode their camera was in. The port is asked, under water only |
| A lens database alone | Helps, and cannot know the mode or the housing |

## Trade-offs

- Placing again with another lens lengthens a failing pass by one placing for each candidate.
- A held calibration that is wrong for the mode shot is followed without protest by the solver.
- A held calculated lens gives a model whose shape is not verified; the report says so and the model
  is still delivered.

## Open questions

| Question | Leaning |
|---|---|
| How is "the photographs hold the lens" measured for distortion, not only the focal length? | Extend `determine_focal`; not designed |
| How often does the ray test choose wrongly? | Measure on sets with known lenses |
| Are matches from a guided run, which used the first lens's geometry, fit for the next lens? | Not known |
| Which lens list, under which licence? | A person's own calibrations first |
| Dome ports off centre | Not covered until measured |
| Which working distance does a flat port take? | Not known |
| How does a rig pair shots when the clocks disagree? | From the pictures (v2 plan) |

## Closing evidence

1. The reef set through a full pass in the Studio, `complete`, Recce choosing lens and port.
2. The coral tray solved from its calibration file through the Studio, `complete`, and its model
   against the publisher's in-air reference models.
3. The reef's five scale bars and their depths against the model, with the flatness check.
4. A set in air from a rectilinear lens under 14 mm equivalent, and one from a real fisheye, each
   chosen rightly.
5. The ray test's rate of false choices on sets with known lenses.
6. The ruler's three runs against three on the sets that solve today, showing no loss.

Closing gate: the four sets above through a full pass.

## How this closes

An ADR for the lens type and port as separate properties, the port's calculation, what is held, and
placing again with the next lens. The trial, the camera set-up and the rig take their own ADR if they
outgrow it.

## Decided by the owner (2026-12-27)

| Question | Decision |
|---|---|
| Does the camera set-up show at project creation, or stay behind Auto? | Behind Auto, with one visible line at import and a way to change it. The under-water workflows ask the port at creation |
| What becomes of a set whose photographs do not hold the lens and that has no calibration? | `partial`, with the limit stated. It fails only when the cameras cannot be placed |
| Where does a trial run? | Only where the lens is in doubt, never for a phone capture |
