# Plan: large sets, cameras, scale, development and print (2026-12-24)

Working note. The owner's direction of 2026-12-24, after the underwater study
([underwater flows](underwater-flows-2026-12-24.md)):

- Several dives are several sessions (runs) of one project: photographs keep arriving into the
  project, whatever the water, light or time of day. No separate "dive" concept.
- Sets of 2,000 to 20,000 photographs are the target; the owner shoots test sets of that size.
- RAW is developed by a pipeline stage; video is an input like photographs (a GoPro shoots either).
- Measurement is a key purpose of photogrammetry: reference points and scales come in.
- Development has a small panel with presets and a calibration step: a preset at import, or the
  person opts in and works it out by hand, with a preview, as the 3D preview works.
- Print and Sketchfab export do everything the practitioners do.
- Viewing and reporting (orthomosaics, plan views, measurements in reports, change between
  surveys) are a later, separate section.

## 1. Test plan

Each set is shot by the owner and stays in the data cache, never in git. Each carries references
for scale (section 3): two printed marker sheets in view, and three to five distances measured with
a tape between marker centres or features, written down as ground truth.

| Set | What | Photographs | Sessions | Checks |
|---|---|---|---|---|
| S0 | Desk (exists) | 89, LiDAR | 1 | Regression: LiDAR and photo-only agree |
| S1 | Living room (exists) | 529, LiDAR | 1 | Regression |
| S2 | One big object outdoors (a statue, a facade, a car) | about 1,000 | 1 | Scale from markers against the tape; print export |
| S3 | The apartment | 2,000 to 5,000 | 3 or more, different days and light | Sessions joining one model; matching across sessions; light differences |
| S4 | A large set | about 10,000 | several | Memory and time per stage per node; partitioning |
| S5 | The same scene, several cameras | 300 to 1,000 each | 1 per camera | Phone, GoPro photos, GoPro video, Nikon, Sony and Fuji RAW: registration, sharpness, colour, scale error per camera |
| U1 | The friend's dive set with its Metashape result | as shot | as shot | Recce against Metashape: registered photographs, time, texture, geometry, colour |

Measured on every run: photographs registered, reprojection error, time and peak memory per stage
and node, distance error against the tape, whether the print export is watertight and manifold. The
results go in a table per set, as the overnight plan did.

What to ask the friend for (U1):

- The original photographs (RAW where shot RAW), all dives, unchanged.
- Camera, lens, housing and port (dome or flat), lights or strobes, depth and visibility.
- Any scale bars, targets or measured distances, and where they are.
- The Metashape result: the exported model (OBJ or PLY with textures), the processing report (PDF),
  the settings per step (alignment accuracy, key and tie point limits, depth-map quality, filtering),
  the time per step and the machine it ran on.
- Permission to use the set for testing, and whether any of it may appear in published material.

## 2. Inputs: RAW and video

- **RAW develop stage** (RFC-0010): rawpy over LibRaw (licences already cleared in LICENSING.md).
  Set-wide settings, as RC-P5 found best for registration: one white balance and one exposure for a
  light group. Two outputs per photograph: a neutral working copy for matching, and the graded copy
  for the texture (section 4). Nikon NEF, Sony ARW and Fuji RAF are tested first (S5).
- **Cost of developing RAW, measured** (2026-12-24, rawpy 0.28 over LibRaw 0.22.2, ETH3D `pipes`,
  Nikon NEF 6080 × 4044, 27 MB each, one thread on an Apple M4 Pro): full-size AHD demosaic 1.27 s
  and JPEG 0.1 s per photograph; half size (3040 × 2022, enough for matching) 0.32 s. Across 14
  cores about 0.1 s per photograph: 2,000 RAW files in 3 to 4 minutes, 20,000 in about 35 minutes on
  one machine, or split across nodes as a stage. 20,000 NEFs are about 540 GB.
- **Video frames**: OpenCV's video reader (already a dependency, built with FFmpeg). Frames are taken
  by sharpness and by motion: a new frame when the view has moved enough, the sharpest in each
  window, so a 10-minute GoPro clip gives hundreds of usable frames, not thousands of blurred ones.
  Each frame keeps its time in the clip and the clip's camera metadata.

## 3. Scale and reference points

- **Printed markers.** A sheet the Studio prints: two ArUco markers a known distance apart (a scale
  bar), and single markers with IDs (reference points). OpenCV detects them in the photographs; the
  reconstruction triangulates their corners; each scale bar gives a scale, and their spread gives the
  scale's uncertainty. The datasheet's scale state moves from "arbitrary" to "from 3 scale bars,
  ±0.4%".
- **A distance by hand.** In the viewer: pick two points, type the distance. One distance gives a
  scale with no stated uncertainty; two or more give one.
- **Reference points across sessions.** Markers with the same ID seen in two sessions tie them
  together (the reef plots' permanent targets), and later fix the frame for change between surveys.
- LiDAR captures keep their metric scale, checked against markers when present.

## 4. Development: panel, presets, calibration

- **At import**: a preset (None, Daylight, Shallow tropical, Green lake, Deep with lights, or a
  saved one), applied to the whole set.
- **The panel** (opt in): a few sample photographs from each light group, with white balance,
  exposure, contrast and an underwater dehaze, shown live; saved as a named preset with a version.
- **Calibration**: a colour chart in the scene (or a grey card) gives the white balance and colour
  matrix directly; without one, a picked neutral point.
- **After the reconstruction**: range-based colour correction (Sea-thru-like), using each pixel's
  distance from the model, for the texture only. Matching always uses the neutral copy.

## 5. Print and Sketchfab export

- Exports: GLB (exists), OBJ with MTL and texture, PLY, STL, and 3MF with colour.
- Print preparation: close holes to a watertight mesh, an optional base under the lowest points, a
  size in millimetres (longest side, or a true scale such as 1:100 once the scale is known), a check
  of thin parts (masts, rails) with the thinnest found, and splitting into pieces that fit a printer
  bed.
- Sketchfab: upload from the Studio with the person's own API token, as a draft they publish
  themselves, with the datasheet's facts in the description.

## 6. Stereo depth cameras (owner, 2026-12-24)

The robot case: a robot carries a stereo depth camera, so Recce takes what such a camera records.
The owner has two: a Luxonis OAK-D Lite (passive stereo: two mono cameras and a colour camera, no
projector) and an Intel RealSense D435f (active stereo: two infrared cameras with a dot projector,
and a colour camera). Their facts here are from memory and are checked when the tests start.

- **Closest to the phone case**: colour photographs with a depth map each, in metres. Unlike the
  phone there is usually no pose per frame (no ARKit), so the poses come from the photographs
  (COLMAP), and the depth then gives what photographs alone cannot: true size without markers, and
  a fused mesh on blank surfaces.
- **What differs between cameras**: where depth comes from (passive stereo fails on blank walls;
  an infrared projector fixes that indoors and washes out in sunlight); whether depth is aligned to
  the colour camera or to the left infrared one (the recording carries the transform); the depth
  range and noise (it grows with the square of distance); rolling or global shutter; an IMU or not.
- **Input**: one neutral form first, a folder of colour images, depth images (16-bit, millimetres),
  intrinsics and, when present, poses and IMU: the capture-set format the phone already uses,
  extended with the depth-to-colour transform. Then readers for what the cameras write: RealSense
  `.bag` recordings and the OAK's recordings. Their libraries' licences are checked first
  (LICENSING.md).
- **Pipeline**: a new Input step "Depth camera", and a workflow "Depth camera" (and "Robot" later,
  with RFC-0019's link): poses from the photographs, scale from the depth, fused mesh and texture
  as for the phone, dense mesh and splat as for cameras. The datasheet says where the scale came
  from and how depth and photographs disagree.
- **Tests**: set S6, the desk and one room with each camera, beside the iPhone's capture of the
  same scene: registration, scale against the tape, surface noise against the phone's LiDAR.

## Cameras, working size, upright and print as built

- **Working size** (`service/fullpass.py`). A full pass sends copies with a long side of 1600 px
  when the project has depth and 3200 px when it has none, never upscaled. A `working_size` from
  640 to 8192 px overrides it. The datasheet's provenance records the size and the JPEG quality.
- **Camera grouping** (`sfm.py`, photographs without poses). Each photograph is turned upright, and
  its working copy carries make, model, lens, focal length and size as taken. One camera per group
  of equal values and size.
- **Camera model** (`stages/camera_meta.py`), unless the pass names one: `OPENCV_FISHEYE` for
  GoPro, DJI Osmo Action and Insta360, and for anything under 14 mm (35 mm equivalent);
  `SIMPLE_RADIAL` for a set under 30 photographs of a camera that says nothing about itself;
  `OPENCV` otherwise.
- **Upright** (`sfm.py`). The vertical comes from the cameras' level image axes, from the plane of a
  ring of cameras, or, when all look one way, from a path that shows a flight over the ground. When
  none of these decides, the model is not turned, and the datasheet says "Orientation not
  determined".
- **Left out.** With phone poses on at least half the photographs, the rest are not used, and the
  datasheet counts them.
- **Print export frames** (`export.py`). A product GLB is y-up; Recce's working frame and its PLY
  files are z-up; GLB, OBJ and PLY exports are y-up; STL and 3MF are z-up.
- **Wall.** A shell wall is a whole, odd number of voxels, never thinner than asked; the report
  gives `wall_mm_actual`.
- **Closed print.** A print that is not watertight is an error in the report (`print.error`), and no
  STL or 3MF is written.
- **The file's own form** (`export.as_written`). A cut leaves points closer than a print file's
  32-bit coordinates tell apart. Pieces are welded within 0.0001 mm (`WELD_MM`), collapsed triangles
  and flaps removed, then judged and written in that form.
- **Cameras brought home** (`stages/sfm_colmap.py`, `service/pass_cameras.py`). A full pass returns
  its cameras and sparse points in its final frame. The Live view draws them and maps the preview's
  layers onto them by a similarity fitted on the cameras both hold
  ([RC-TA](../adr/RC-TA.md#the-full-pass)). Not yet seen on a real pass through the nodes.

## Order of work

1. The photo-only model on screen: Fit frames it, the overlay does not cover it, the datasheet counts
   the registered photographs.
2. Scale and reference points (section 3): markers and the two-point distance.
3. Export and print preparation (section 5).
4. Video frames (section 2).
5. RAW develop stage, then the development panel and presets (sections 2 and 4).
6. The test sets as the owner shoots them (section 1); U1 when the friend's set arrives.
