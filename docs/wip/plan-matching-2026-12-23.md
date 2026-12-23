# Plan: matching, lenses, scale and what to borrow (2026-12-23)

**Status:** draft for the owner. Inputs: the two iPhone captures of 2026-12-23 (desk, 89 photographs;
living room with kitchen and dining room, 529), two advisor reviews of the matching path, a review of
ten competing products, and [ADR-0003](../adr/ADR-0003-confirmation-limit-is-an-angle.md).

## Where we are

With ADR-0003 (catch-up matching, a 1 degree limit), offline on the same captures:

| Capture | Confirmed | Disagrees | Too few tracks | No pairs | Time per photograph |
|---|---|---|---|---|---|
| Desk, 89 | 83 | 1 | 4 | 1 | 1.9 s |
| Living room, 529 | 364 | 15 | 115 | 35 | 1.8 s |

Matching runs on one CPU thread, step after step: SIFT on a 3200 x 2400 upsample of the working image
(4,000 features), brute-force matching against 20 partners, two-view verification, triangulation,
judgement. Some steps reread the whole database for every photograph, so a long capture slows as it
grows. Neither the MacBook nor the X3 has a GPU pycolmap can use (no CUDA build); the X3 has 32
cores, the MacBook 14.

## Principles

- **Images first, device poses second.** A GoPro indoors or underwater and a DSLR have no position.
  Matching must stand on the images; device poses speed it up and check it.
- **Every step is measured on the same captures** with `scripts/preview_run.py` and
  `scripts/replay_capture.py`, against a prediction written before the run. `tests/preview` passes
  at every step.
- **The report says what set scale, frame and lens,** and how sure it is.

## Steps

### 1. Measure (small)

Per-stage timings in each photograph's latency record (`steps_s`: extract, match, cache,
triangulate, judge, hold, gaps), partners, verified pairs and keypoints; `preview_run.py --keep-work`
keeps the database. **Gate:** times per stage on both captures; results unchanged.

### 2. Use the cores, a setting for them, and drop repeated reads (small)

- `recon studio --threads N` (default: all cores but one) for extraction and matching;
  `--gpu auto|off` used where pycolmap or the matcher has a GPU.
- Matching across threads (`num_threads`), not one.
- Read the verified-pair table once per pass instead of per held photograph; skip the full pair scan
  in seeding when nothing is unposed; measure `DatabaseCache.create` and keep one cache if it
  dominates.

**Gate:** living room from 1.8 s to 1.0 s per photograph or less; results unchanged.

### 3. Partners by view overlap (medium)

Choose partners by the distance between look-at points (camera centre plus LiDAR depth along the view)
and a 60 degree view-angle cut instead of 90; without poses, the latest frames plus the partners of
the best partners. **Gate:** no-pairs (35) down, confirmed (364) up, disagrees not up.

### 4. A better matcher: LightGlue, and the GPU where there is one (medium; owner approved the dependencies)

Experiment, not a switch: SuperPoint or ALIKED with LightGlue (Apache 2.0 code; check each weight's
licence against `docs/LICENSING.md`), on the Mac's GPU through PyTorch's Metal backend, against SIFT on
the same two captures and on ETH3D. **Gate:** too-few-tracks and no-pairs down on both captures at
equal or lower time per photograph; ETH3D image-only registration not worse. Kept behind a setting
until it wins.

### 5. Pipeline extraction (medium)

Extract features on the placement thread, idle most of the time, into the database before the
matcher needs them. **Gate:** on the live Studio, received-to-registered p50 from 7.3 s down; nothing
skipped at the end of a run.

### 6. Judging on plain surfaces and leave-one-out (medium, own ADRs)

- Depth-assisted judgement: lift a partner's matched keypoints with its LiDAR depth and reproject them
  into this photograph, so a pan in place or a plain wall is judgeable without three-view tracks.
- Leave-one-out: judge a photograph only on points that exist without it (ADR-0003, Next).

**Gate:** too-few-tracks (115) down; detection of 10 cm moves not worse (at least 7 of 10 sideways,
clean flagged at most 8).

### 7. Image-only path (medium to large, own ADR)

Measure it first: ETH3D image-only, today's code, as the baseline (never measured on real data).
Then retrieval or transitive partners for loop closure, catch-up for unposed photographs too, one
camera per run and sensor.

### 8. Lens stage (medium to large, own ADR)

- A lens model per camera: `SIMPLE_RADIAL` for phone video (frozen ARKit intrinsics), `OPENCV` for
  DSLR, mirrorless and GoPro linear, `OPENCV_FISHEYE` for GoPro wide and DJI.
- Estimated once per run on the first photographs, then fixed; stored and reused as a calibration
  file per device and lens (OpenDroneMap's `cameras.json`, RealityCapture's camera database with
  soft priors).
- The 1 degree limit measured between rays, not in pixels, so wide-lens corners are not flagged; a
  photograph whose lens is not yet calibrated reports `lens_uncalibrated`.

### 9. Scale and frame without device poses (medium, own ADR)

In order: up from gravity (ARKit, GoPro GPMF, EXIF); printed markers and scale bars (`cv2.aruco`,
`references.json` in RC-03); a typed measured distance; GPS outdoors as a weak prior; metric depth
cameras. The report names the source and its error.

## Borrowed from the competition

| From | What | Where it lands |
|---|---|---|
| Revo Scan | A separate cause beside tracking: too fast, too dark, exposure clipped | Capture screen, small |
| Revo Scan | Keep going when tracking is lost; "go back to the last good view" | Capture screen, small |
| RealityScan | Colour the covered surface by quality, not just seen or unseen | Coverage veil, medium |
| RealityScan | A first check after the first photographs: will this set register | Capture screen, small |
| RealityScan | Components: name the islands that did not join, merge by a measured distance | Gap list, medium |
| RealityScan, ODM, Meshroom | A camera and lens database; a reusable calibration file per device | Step 8 |
| ODM | A rolling-shutter switch for video frames | Step 8 |
| Pix4D | A traffic-light quality report with the threshold printed beside each check | Quality report, small |
| Pix4D | Initial against optimised intrinsics as a check (over 5% flags a bad prior) | Step 8 |
| Pix4D | "Calibrated in one block" as the headline; several blocks as a warning | Quality report, small |
| Metashape | Gradual selection with stated criteria, re-optimise after each pass | End-of-run pass, medium |
| ODM | Quality presets that state their cost | Studio, small |
| KIRI | Detect a featureless subject on the phone (few keypoints) and say so | Capture screen, small |

Not copied: cloud-only processing, plan-based limits on photographs, opaque scores, neural surfaces
presented as measured geometry, the survey thresholds of aerial mapping, a node-graph editor.

## Order

1 and 2 first (a day), then 3 and 4 side by side (4 as an experiment), then 5 and 6. Steps 7 to 9 each
start with their ADR, after the owner has seen 1 to 6 on the live Studio. The small capture-screen
borrowings go with the next app build.
