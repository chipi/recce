# ADR-0002: Confirm each photograph by triangulation at its device pose

**Status:** Accepted. Supersedes the confirmation rule of [ADR-0001](ADR-0001-preview-poses-from-the-device.md) only; its placement rule (a photograph with a usable device pose stands at that pose on arrival and is never hidden) stands.
**Date:** 2026-12-23

## Context

ADR-0001 places a photograph at its device pose and lets image matching confirm it. The matching
builds a free reconstruction by incremental structure from motion, aligns each component to the
device poses with one similarity (RANSAC, 0.5 m), and confirms a component as a whole when the
median offset is at most 0.10 m. A component is judged again every ten cameras, and a failed
judgement hides the component and withdraws every camera in it.

- **The free model drifts, so the rule withdraws good photographs.** On a 300-photograph replayed
  phone walk (`Loop12-300`, 640x480, ARKit poses) the free model drifts about 0.20 m. The old rule
  announced 182 confirmations in the replay (218 in an earlier run) and kept 12 (15) at the end of
  the run.
- **The local geometry is sound.** Probe A decomposed the essential matrix of each verified pair in
  the walk's database and compared it with the device's relative pose. Of 1,188 verified pairs the
  rotation differs by a median of 0.3 to 0.8 degrees (90th percentile 1.3 to 3.5 degrees) across
  baseline bins, and the translation direction by a median of 2 to 3 degrees. 150 of the 195
  photographs that are in a verified pair have at least three agreeing pairs. The drift is
  accumulation along the chain of the free reconstruction, not bad matches or bad device poses.
- **A single similarity cannot absorb accumulated drift.** One rotation, translation and scale fits
  the whole component; drift that grows along the walk leaves residuals that the median test reads
  as disagreement, whichever camera is at fault.

## Decision

A photograph with a usable device pose is confirmed per photograph, from points triangulated at the
device poses. The image-made model is not aligned to the poses.

- All device-posed photographs live in one `pycolmap.Reconstruction`, in the device frame. Each is
  registered at its device pose (`cam_from_world`, as the engine's `Pose` stores it) once it has a
  verified pair, and COLMAP's incremental triangulator (`IncrementalMapper.triangulate_image`)
  makes tracks from its matches with the earlier photographs. No bundle adjustment runs and no pose
  moves. Tracks of two photographs are not triangulated (COLMAP's default).
- A track counts for a photograph when it has at least `CONFIRM_MIN_TRACK_VIEWS` = 3 photographs
  and a triangulation angle of at least `CONFIRM_MIN_TRI_ANGLE_DEG` = 2 degrees. The photograph is
  confirmed when at least `CONFIRM_MIN_TRACKS` = 30 counted tracks reproject within
  `CONFIRM_MAX_REPROJ_PX` = 4 px and the median error of all its counted tracks is within 4 px.
  The constants are COLMAP's own anchors where it has one (30 is `abs_pose_min_num_inliers`, 4 px is
  `filter_max_reproj_error`); the angle keeps depth known to about a twentieth of the range, which
  is finer than a 0.15 m pose error at 3 m.
- A photograph that fails is not confirmed and stays at its device pose, with the reason in a
  `photo_held` event and the quality verdict: `too_few_tracks` (fewer than 30 counted tracks) or
  `disagrees_with_device` (enough tracks, but they do not close). A photograph with no verified
  pair is held with the solver's reason (`no_pairs_matched`, `too_few_matches`).
- A flagged photograph is judged again when a later photograph matches it, and at the end of the
  run. A confirmed photograph stays confirmed. Nothing is withdrawn, and nothing is judged as a
  group.
- `photo_confirmed`, `photo_held` and `points_added` keep their shapes. A camera carries
  `reprojection_px` (the median error at confirmation) and, in the device frame, `agreement_m` is
  null: the images no longer put the camera anywhere to measure an offset from. The agreement
  report of the quality state lists the device reconstruction with its confirmed and flagged
  counts.
- Photographs without a device pose keep the incremental structure-from-motion path unchanged.
  The alignment code (`_align_component`, the 0.10 m and 0.30 m thresholds, `_rejudge`, the
  `points_reset` after a global adjustment) is removed, since nothing reaches it.

## Consequences

Measured on the 300-photograph walk, replayed offline into a fresh `PreviewSession` (placing and
matching each photograph in turn):

- **Confirmed:** 210 of 300 (70.0%). 56 photographs have no verified pair at all and cannot be
  judged. Of the 244 that have one, 210 (86.1%) are confirmed; 28 are flagged
  `disagrees_with_device` and 6 `too_few_tracks`. The old rule ended with 12 of 300.
- **Reprojection error:** the median over a confirmed photograph's counted tracks, at the moment
  it is confirmed, has a median of 2.9 px across photographs; 20.5% are at 2 px or less. The
  target of 2 px is not met. Offline on the final state, over the tracks within 4 px alone, the
  median across photographs is 1.2 px and 91% of photographs are at 2 px or less. The remaining
  error is the device's own: 0.3 to 0.8 degrees of rotation is 3 to 7 px at this focal length, and
  nothing adjusts a pose.
- **Perturbation:** 10 device poses moved by 0.3 m in random directions (seed 7). Three of the ten
  have no verified pair and are unconfirmed anyway. Of the seven the clean run confirmed, six are
  flagged and one (`000017`) stays confirmed. Two photographs next to the moved ones lose their
  confirmation, and three gain one, so the flagged set is not exactly the perturbed set.
- **Cost:** matching a photograph (`PreviewSession.match`) takes a median of 0.52 s before and
  0.77 s after on the walk (mean 0.56 and 0.84, 95th percentile 0.94 and 1.29), on a loaded
  machine. Registering and judging costs less than the old structure from motion (0.21 s against
  0.32 s of `_register_pending`); the increase is the gap update, which was cheap only because the
  old model held 105 points and now reads 25,000 (0.30 s against 0.06 s).
- **Positive:** a photograph is judged on its own tracks, so one disagreement costs one
  photograph, not a component; every point is at the device's metric scale and frame; the model
  needs no alignment step.
- **Negative:** the check is blind to a pose error along the line of motion. Photographs taken
  along a near-straight path give tracks that fit a camera shifted along it: a 0.3 m shift along
  the arc of the synthetic corner scene is confirmed with 266 three-view tracks within 4 px
  (median 2.0 px). Parallax from other directions, as in a loop, narrows the blind spot but does
  not remove it.
- **Negative:** the 4 px limit sits close to the device's own rotation error, so 34 of the 244
  photographs that can be judged (14%) are flagged on a clean walk. A looser limit changes that
  (offline on the final state, confirmed of the 248 registered: 204 at 4 px, 231 at 6 px, 238 at
  8 px); it is not changed here because it was not chosen before the measurement.
- **Negative:** the `pose_disagreement` gap kind and the quality `residual_rms_m` read offsets in
  metres between image-made and device cameras; with none they stay empty or zero. They need a
  rule on reprojection.
- **Negative:** a session that mixes device-posed and unposed photographs draws only the posed
  ones: the image-made component of the unposed ones is in its own frame and is not aligned.
- **Neutral:** all device-posed photographs share one frame. Two runs from different device
  sessions with different world frames would need one reconstruction each.

## Alternatives considered

- **Position priors in bundle adjustment.** The free model stays, and COLMAP's position prior
  pulls it toward the device. This adds a bundle adjustment to every photograph, moves cameras
  (ADR-0001 says nothing moves), and mixes the device's error into the adjusted poses, so the
  confirmation no longer compares two independent sources. It also still fits the accumulated drift
  with a global model instead of judging each photograph on its own tracks.
- **The two-view check alone.** Compare each verified pair's relative pose with the device's, as
  Probe A does. It needs no triangulation, but a pair is consistent with a pose moved along the
  baseline between the two photographs, which is the likeliest error in a walk. The synthetic scene
  shows it: with two-view tracks counted, a photograph shifted 0.3 m along the arc has 211 tracks
  within 4 px at a median of 1.9 px, and is confirmed. Tracks of three or more photographs catch
  other directions of error (a shift upward or away from the corner is flagged) and are what this
  decision counts; the blind spot along the line of motion remains.
- **Loosen the thresholds of the similarity fit.** Raising the 0.10 m median or the 0.5 m RANSAC
  limit keeps the free model and accepts the drift. It is rejected because a single similarity
  cannot fit accumulated drift: a limit loose enough to keep the end of the walk also accepts a
  component that is wrong at its start, and every confirmation is still shared by the whole
  component.
- **Remove flagged photographs' observations from the judgement of others.** Tried on the walk
  after the first measurement: a photograph flagged for disagreeing no longer counts as a view for
  its neighbours. It cascades; 176 of 300 are confirmed instead of 205 in the same replay without
  it, with 59 flagged `disagrees_with_device`. Not used.
