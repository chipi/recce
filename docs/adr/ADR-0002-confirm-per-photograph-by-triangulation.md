# ADR-0002: Confirm each photograph by triangulation at its device pose

**Status:** Accepted; its reprojection limit (4 px) superseded by [ADR-0003](ADR-0003-confirmation-limit-is-an-angle.md). Supersedes the confirmation rule of [ADR-0001](ADR-0001-preview-poses-from-the-device.md) only; its placement rule (a photograph with a usable device pose stands at that pose on arrival and is never hidden) stands.
**Date:** 2026-12-23
**TA anchor:** [RC-TA §components/preview-engine](RC-TA.md#components)

## Context

ADR-0001 builds a free model by incremental structure from motion, aligns each component to the
device poses with one similarity (RANSAC, 0.5 m), confirms a component whole when its median offset
is within 0.10 m, judges it again every ten cameras, and on a failed judgement hides the component
and withdraws every camera in it.

- **The free model drifts and the rule withdraws good photographs.** On a 300-photograph replayed
  phone walk (`Loop12-300`, 640x480, ARKit poses) the model drifts about 0.20 m. The old rule
  announced 182 confirmations in the replay (218 in an earlier run) and ended with 12 (15).
- **The local geometry is sound.** Probe A decomposed the essential matrix of each of 1,188 verified
  pairs and compared it with the device's relative pose: rotation differs by a median of 0.3 to 0.8
  degrees (90th percentile 1.3 to 3.5), translation direction by 2 to 3 degrees; 150 of 195
  photographs in a pair have at least three agreeing pairs. The drift accumulates along the chain.
- **One similarity cannot absorb drift that grows along a walk.**

## Decision

A photograph with a usable device pose is confirmed on its own, from points triangulated at the
device poses. The image-made model is not aligned to the poses.

- Device-posed photographs share one `pycolmap.Reconstruction` in the device frame. Each is
  registered at its pose (`cam_from_world`) once it has a verified pair, and
  `IncrementalMapper.triangulate_image` makes tracks of three or more photographs from its
  matches. No bundle adjustment runs and no pose moves.
- A track counts when it has `CONFIRM_MIN_TRACK_VIEWS` = 3 photographs and a triangulation angle of
  `CONFIRM_MIN_TRI_ANGLE_DEG` = 2 degrees or more (depth to about a twentieth of the range, finer
  than a 0.15 m pose error at 3 m). A photograph is confirmed with `CONFIRM_MIN_TRACKS` = 30
  counted tracks within `CONFIRM_MAX_REPROJ_PX` = 4 px and a median error of all its counted tracks
  within 4 px. 30 and 4 px are COLMAP's `abs_pose_min_num_inliers` and `filter_max_reproj_error`.
- A photograph that fails stays at its device pose, unconfirmed, with `too_few_tracks` or
  `disagrees_with_device` in a `photo_held` event and its verdict. One with no verified pair is
  held with the solver's reason. A flagged photograph is judged again when a later one matches it
  and at the end of the run; a confirmed one stays confirmed. No group is judged or withdrawn.
- Flagged photographs raise the `pose_disagreement` gap again, from this judgement: per stretch of
  the walk, with each photograph's reason and reprojection error.
- The quality state and datasheet report the counts confirmed, flagged and unjudgeable, and the
  median and 95th percentile of the reprojection error in px, in place of the fit residual and the
  offset in metres, which no longer exist: the poses are used as given.
- A point is shown only while two photographs the tracks do not flag see it; the others wait and
  appear if their photograph is confirmed. The model keeps them. A camera carries `reprojection_px`
  and a null `agreement_m`. A snapshot lists `unaligned` photographs without a pose: their model
  has a frame of its own, is not aligned and is not drawn. The alignment code is removed.
- Photographs without a device pose keep the incremental structure-from-motion path.

## Results

On the 300-photograph walk, replayed offline into a fresh `PreviewSession` (N, T and a as above,
none tuned after a result):

- **Confirmed:** 210 of 300 (70%). 52 have no verified pair (unjudgeable), 38 are flagged. Of the
  248 that can be judged, 210 (84.7%) are confirmed. The old rule ended with 12.
- **Missed: median reprojection error of 2 px or less.** The median over confirmed photographs of
  each one's median error is 2.9 px (95th percentile 4.0); 20.5% of photographs are at 2 px or
  less. Offline on the final state, over tracks within 4 px alone, 1.2 px and 91%. The device's
  own rotation noise (0.3 to 0.8 degrees is 3 to 7 px here) is not adjusted away.
- **Missed: flag exactly the 10 poses moved by 0.3 m** (random directions, seed 7). Three of the
  ten have no verified pair and are unjudgeable anyway. Of the seven confirmed in the clean run,
  six are flagged and `000017` stays confirmed. Two neighbours lose confirmation and three gain
  it. On the clean walk 38 of the 248 judgeable photographs (15%) are flagged at 4 px.
- **Cost:** the median `match` is 0.55 s before and 0.47 s after (mean 0.59 and 0.45, 95th
  percentile 0.99 and 0.69), on a shared machine. The model grew from 105 points to 24,000, and the
  gap update, vectorised, takes 0.05 s; before that it took 0.30 s at 14,000 points.

## Consequences

- **Positive:** one disagreement costs one photograph; points are in the device's metric frame; no
  alignment step; every number the report gives is a measured pixel error.
- **Negative:** a pose error along the line of motion passes. A 0.3 m shift along the arc of the
  synthetic corner is confirmed with 266 three-view tracks (median 2.0 px). Loops narrow the blind
  spot, they do not close it.
- **Negative:** 4 px is close to the device's rotation error. Offline on the final state, 204, 231
  and 238 of 248 registered photographs are confirmed at 4, 6 and 8 px. Not changed here: it was
  not chosen before the measurement.
- **Negative:** with a device pose present, the model of unposed photographs is not drawn.
- **Negative:** a confirmed photograph is never judged again, so one confirmed early on a short
  baseline stays confirmed even if later tracks would flag it.
- **Neutral:** a limited-tracking pose is not trusted: the images place the photograph (`photo_placed`,
  `placed_by` images, not counted confirmed), retried at run end, else it is drawn marked.

## Alternatives considered

- **Position priors in bundle adjustment.** Adds an adjustment to every photograph, moves cameras
  (ADR-0001: nothing moves) and mixes the device's error into the poses, so the two sources are no
  longer independent; it still fits the drift with one global model.
- **The two-view check alone** (Probe A per pair). A pair fits a pose moved along its baseline,
  the likeliest walking error: with two-view tracks counted, a photograph shifted 0.3 m along the
  arc has 211 tracks within 4 px (median 1.9 px) and is confirmed. Three-view tracks catch the
  other directions; the blind spot along the line of motion remains.
- **Loosen the similarity fit's thresholds.** Rejected because a single similarity cannot fit
  accumulated drift: a limit loose enough for the end of the walk accepts a component wrong at its
  start, and the whole component is still confirmed or withdrawn together.
- **Ignore flagged photographs' observations when judging their neighbours.** Cascades: 176 of 300
  confirmed against 205 in the same replay without it. Not used.
