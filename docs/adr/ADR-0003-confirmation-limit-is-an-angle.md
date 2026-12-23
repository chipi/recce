# ADR-0003: The confirmation limit is an angle, and skipped photographs are matched later

**Status:** Accepted. Supersedes the reprojection limit of [ADR-0002](ADR-0002-confirm-per-photograph-by-triangulation.md) (its `CONFIRM_MAX_REPROJ_PX` = 4 px) only; its other rules stand.
**Date:** 2026-12-23
**TA anchor:** [RC-TA §components/preview-engine](RC-TA.md#components)

## Context

The first captures from the iPhone app (2026-12-23, iPhone 15 Pro, 1920 x 1440 video frames with
LiDAR depth, tracking normal throughout) were mostly held by the live Studio:

- **Desk, 89 photographs:** 7 confirmed. 51 `not_checked`, 18 `too_few_tracks`, 12
  `disagrees_with_device`.
- **Living room, 529 photographs:** 62 confirmed. 218 `not_checked`, 110 `too_few_tracks`, 99
  `disagrees_with_device`.

Two causes, measured on the same runs replayed offline (`scripts/preview_run.py`) and into a local
Studio (`scripts/replay_capture.py`):

- **Skipped photographs were never matched.** With more than `MATCH_BACKLOG_MAX` = 3 photographs
  waiting, a device-placed photograph is skipped to keep the live view fast, and nothing came
  back for it: it stayed `not_checked` after the run had ended.
- **4 px is a different angle at every image size.** At the synthetic scene's 300 px focal length
  it is 0.76 degrees, at ARKitScenes' 534 px 0.43 degrees, and on the phone at the working size
  (1,131 px) 0.20 degrees. That is below the device's own rotation noise, which ADR-0002 measured
  at a median of 0.3 to 0.8 degrees and recorded as a Negative ("4 px is close to the device's
  rotation error"). On the desk, the confirmed photographs' medians run from 1.0 to 4.0 px, and
  the held ones continue from 4.1 to 16.1 px with no gap: the limit cut one distribution of
  device noise in two, plus one outlier at 25.3 px.

## Decision

- **The limit is `CONFIRM_MAX_REPROJ_DEG` = 1 degree**, applied in each photograph's pixels as
  `focal * tan(1 degree)`: 5.2 px at 300 px, 9.3 px at 534 px, 19.7 px at 1,131 px
  (`device_model.limit_px`). It sits above the device's median rotation noise (0.8 degrees) and
  below the error the check exists for (10 cm at 3 m is 1.9 degrees). It was set from those two
  numbers before the phone runs were judged with it. The verdict and the `pose_disagreement`
  gap report each photograph's own `limit_px`; the quality summary adds `limit_deg`.
- **Skipped photographs are matched later.** When the matcher has nothing new waiting, it matches
  one skipped photograph, oldest first, and looks again (`PreviewSession.catch_up`,
  `ProjectRuntime._catch_up`). The end of a run matches every one still skipped before the
  global pass. The live view stays as fast as before, and nothing stays `not_checked`.

## Results

Predicted before the run (desk): 34 of the 35 photographs held as `disagrees_with_device` at 4 px
confirm, the one at 25.3 px stays flagged, `too_few_tracks` stays at 4.

| Desk, 89 photographs | Confirmed | Disagrees | Too few tracks | Not checked | Points |
|---|---|---|---|---|---|
| Live Studio before | 7 | 12 | 18 | 51 | n/a |
| Local Studio, before | 29 | 27 | 9 | 23 | 4,883 |
| Local Studio, catch-up only | 48 | 36 | 4 | 0 | 6,473 |
| Offline, catch-up and 1 degree | 83 | 1 | 4 | 0 | 10,771 |

The prediction held exactly.

| Living room, 529 photographs | Confirmed | Disagrees | Too few tracks | No pairs | Not checked | Points |
|---|---|---|---|---|---|---|
| Live Studio before | 62 | 99 | 110 | n/a | 218 | 5,731 |
| Offline, catch-up only | 169 | 210 | 115 | 35 | 0 | 18,292 |
| Offline, catch-up and 1 degree | 364 | 15 | 115 | 35 | 0 | 38,179 |

The 115 `too_few_tracks` (median 5.5 px, well inside the limit: their tracks agree, too few pass
the three-view and 2-degree rules) and the 35 `no_pairs_matched` are untouched by this change.

Detection, offline on the desk: ten recorded poses moved by a fixed distance (seed 7):

| Move | 4 px (0.20 degrees) | 1 degree |
|---|---|---|
| 10 cm sideways to the walk | 10 of 10 flagged, 42 clean flagged | 7 of 10, 8 clean |
| 10 cm across the camera's view | not run | 6 of 10, 6 clean |
| 5 cm sideways to the walk | not run | 1 of 10, 6 clean |
| 5 cm across the view | not run | 2 of 10, 8 clean |

At 4 px nearly half the clean photographs were flagged, so a flag said little; at 1 degree a flag
is mostly a real error, and some real errors pass.

## Consequences

- **Positive:** real captures are confirmed at the rate the synthetic and replayed data were;
  the model has twice the points; a flag is evidence again.
- **Negative:** detection is weaker than ADR-0002 hoped. Three of the ten 10 cm moves pass, and
  most 5 cm moves pass. Two reasons:
  - A move along the camera's view is weakly visible to one photograph: the passing ones had
    shift directions 0.84 to 0.97 along the view and medians of 16 to 19 px.
  - A moved photograph is judged on tracks triangulated with it. COLMAP places a new point to fit
    its rays or drops the ray, so the tracks that survive fit its pose. Not measured yet; this is
    a reading of the triangulator.
- **Negative:** a photograph confirmed at the end of the run may have been held during it; the
  phone sees `not_checked` turn into a verdict seconds or minutes late.
- **Neutral:** the other rules of ADR-0002 (2 degrees, three views, 30 tracks) are unchanged.

## Next

Judge a photograph on points that exist without it (leave one out): before it is triangulated,
reproject its correspondences to points of the other photographs, and confirm from those. It gets
its own ADR, gated on the same perturbation table.

## Alternatives considered

- **Keep 4 px and correct the device poses by bundle adjustment with pose priors.** A product
  decision ADR-0002 rejected (nothing moves; the two sources stop being independent); not a fix
  for a limit in the wrong unit.
- **A larger fixed pixel limit (for example 8 px).** The same mistake at a different number: it
  would be 0.86 degrees on the phone and 1.5 degrees at the synthetic scene's focal length.
- **Never skip, match every photograph as it arrives.** At one photograph a second and several
  seconds a match, the live view falls minutes behind the phone.
