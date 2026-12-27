# RC-03 — Data Catalog

**Version:** 0.3 · Draft
**Date:** 2026-12-23
**Audit:** [2026-12-23](../../reference/RC-audit-2026-12-23.md); not marked v1.0: it waits on the pose-source value for an ARKit pose, manifest version 2 with robotics-lab and the scale-state name (open 9, 1 and 3).
**Inputs:** [RC-01 Vision](RC-01-vision.md) v0.13 · [brief](RC-brief.md) ·
[architecture sketch](RC-architecture-sketch.md) §2, §3, §8 ·
[robotics-lab contract](../../reference/robotics-lab-contract.md) ·
[capture-set amendments](../../reference/capture-set-amendments.md) ·
[gap-list interface](../../reference/gap-list-interface.md) ·
[public datasets](../../reference/public-datasets.md) · [licensing](../../LICENSING.md) ·
`src/recon/capture_set.py` · the Step 0 prototypes' READMEs · the advisor's review of v0.1
(2026-12-22)

---

## Purpose

This document lists every kind of data Recce reads, keeps and hands over: the conventions every
number obeys, the files that come in, the project on disk, the reconstruction model, the
documents that go out (datasheet, provenance, gap list, products), the quality numbers, the
reference data, and what is private. Anyone writing an ingest, a stage, an export or a face
starts here. The stack behind the files (which libraries read them, which store holds them, which
machine) is [RC-04 Technical Architecture](RC-04-technical-architecture.md).

Every item has one of five origins, marked where it is not obvious:

- **code**: read or written by `src/recon` today;
- **agreed**: agreed with robotics-lab (2026-11-23, 2026-11-24) or decided by the owner;
- **measured**: measured in Step 0, with the prototype named;
- **sketch**: from the [architecture sketch](RC-architecture-sketch.md), a hypothesis the build
  tests;
- *(proposed)*: this document's proposal, for the owner to confirm.

## 1. Conventions every number obeys

| Quantity | Convention | Origin |
|---|---|---|
| Length | Metres when the scale state is metric; "model units" otherwise, and every length says which | Agreed (robotics-lab's RFC-0025 §5, "the main trap") |
| World axes | Right-handed, z up. A `+y` world is rotated into z-up on ingest; a left-handed world is refused, never mirrored | Code |
| Camera axes, engine | OpenCV: looks down +z, +y down, as COLMAP | Code |
| Camera axes, input | Stated per set: `opencv` or `opengl` (looks down −z, +y up, as ARKit and Blender) | Code; capture-set amendment 3 |
| Pose, engine | World-to-camera rigid transform (COLMAP's form) | Code |
| Pose, on the wire | Position `{x, y, z}` and orientation as a quaternion named `{x, y, z, w}`, never a bare array | Agreed (robotics-lab answer a, 2026-11-24); code |
| Planar heading | Yaw in radians about +z, zero along +x, counter-clockwise positive (REP-103) | Agreed |
| Time | Wall-clock nanoseconds since the Unix epoch, plus a clock epoch id so a simulator reset is not misread | Agreed |
| Angles in reports | Degrees, named `_deg` | Gap-list design |
| Image pixels | COLMAP's corner-based convention: the centre of the top-left pixel is at (0.5, 0.5) | COLMAP's documentation |
| Colour | Linear scene-referred inside the develop stage; sRGB (IEC 61966-2-1, D65 white) for anything shown or exported as 8-bit | Measured (RC-P5 applies the sRGB curve) |
| Hashes | SHA-256 over the file's bytes, lower-case hex | Agreed |
| Cache key | A derived artifact is named by the hash of its inputs' hashes, its parameters and its implementation's version, so changing one parameter re-runs only what depends on it | Sketch §3 |
| Versions | Every document carries its schema as an integer field named after itself (`"manifest": 1`, `"gap_list": 1`, `"datasheet": 1`); a reader accepts its own and older versions and refuses a newer one | Code (`SUPPORTED_MANIFEST`); gap-list design |

### Identifiers

| Id | Prefix | Rule | Origin |
|---|---|---|---|
| Project, run, reconstruction | `prj-`, `run-`, `rec-` | A short prefix and a random suffix | *(proposed)* |
| Capture set | `cs-` | As above | Gap-list design |
| Gap list | `gl-` | Content-addressed from the reconstruction, the ruleset and the thresholds: the same input gives the same id | Gap-list design |
| Gap | `gap-` | Allocated per project, never reused, kept when a gap is matched across re-runs | Gap-list design |
| Viewpoint, frame | `vp-`, `frm-` | A frame's id changes whenever its definition changes | Gap-list design |
| Photo | The photo's file name within its run, with its `sha256` beside it in every outgoing document | Gap-list design (photo ids in the `DSC_6487.JPG` style); the sha256 beside it *(proposed)* |

A photo's file name is content (a home scan's "kids bedroom.heic" says something), so telemetry
carries only the hash (section 5.6).

### Scale state

Every reconstruction, product and gap list states one of four scale states (sketch §2; the
gap-list design, agreed with robotics-lab). Nothing leaves Recce without it.

| State | Means | Comes from |
|---|---|---|
| `metric` | Lengths are metres in the frame of the given poses, exactly | Priors with `source: truth` (a simulator), or an exact external frame |
| `metric-from-priors` | Metres from priors that carry an uncertainty | Priors with `source: belief` or `device`: a robot's map (cuVSLAM), ARKit, GPS or RTK |
| `scaled-by-markers` | Metres from references in the scene | Markers, a scale bar, control points, a typed known dimension (section 2.4) |
| `arbitrary` | No size is known; the datasheet says "size unknown" | Photographs alone, with no usable GPS in their files and no reference |

A learned first pass never sets scale: its metric scale was up to 41% off in RC-P8 (measured).
RC-01 v0.13 names a toolbox of references, not only markers, so `scaled-by-markers` now covers all
of them; whether to rename it is an open question for the owner, since the term is agreed with
robotics-lab (Open 3).

The frame's `placement.status` says how the model is tied to a named frame: `exact` (priors with
`source: truth`), `estimated` (with `residual_rms_m`, `priors_used`, `priors_rejected`) or `none`
(gap-list design).

### Pose source

Every prior pose names its source: `truth` (a simulator; exact) or `belief` (a robot's or a
phone's own estimate, such as cuVSLAM or ARKit) (agreed). This document adds `device` for a
reading from a sensor with no estimator behind it (a GPS fix, a gimbal angle) *(proposed; to agree
with robotics-lab with the manifest's version 2)*. Priors are inputs the engine weighs and reports
on, never trusted silently.

An ARKit pose is a `belief`: visual-inertial tracking estimates it (owner, 2026-12-23). The capture
app and `scripts/simulate_phone.py --as-arkit` both write `source: "belief"`.

## 2. What comes in

### 2.1 Photographs and video

| Source | Format | Notes |
|---|---|---|
| DSLR and mirrorless | NEF, ARW, CR3, RAF, DNG | RAW is the default for the develop stage (RC-P5) |
| iPhone camera app | HEIC (24 MP by default; 48 MP in HEIF Max), JPEG, ProRAW DNG | ProRAW carries the phone's Smart HDR processing (verified 2026-11-24); whether matching tolerates the per-photo tone and texturing does not is reasoning in the use cases, not measured |
| Any camera | JPEG, PNG, TIFF (8 or 16 bit) | A lossy source is marked lossy in the catalog |
| Video (GoPro, phone, drone) | MP4, MOV | Frame selection picks sharp, well-spaced frames (section 2.5) |
| GoPro telemetry | GPMF in the MP4 | GPS and IMU as `device` priors |
| Drone | JPEG or DNG with EXIF GPS and XMP gimbal tags (ExifTool's `XMP-drone-dji` group: `GimbalYawDegree`, `RtkFlag`, `AbsoluteAltitude`) | Positions as priors; `RtkFlag` raises their weight. Built: EXIF GPS only (below); the XMP tags are not read |
| Every file | EXIF, XMP, maker notes | Camera body, lens, focal length, exposure, time, GPS |

Every file is hashed on arrival and indexed by its hash; a second copy of the same bytes is left
out as a duplicate. The original is never changed, moved or renamed. RC-04 §8 lists the libraries
that read each format.

**A GPS position in a file** ([ADR-0013](../../adr/ADR-0013-gps-in-photographs-gives-size-up-and-place.md))
is read from EXIF at intake and kept in the photograph's record as `gps`, with `source: "device"`.
It is not a pose, so it is not a row of the `priors` table (section 3.2): a full pass of a capture
with no depth and no poses builds the `positions` job document from the records, as metres from
the capture's mean position, and `sfm/colmap` uses it to give the model its size, up and place.
The datasheet states `metric-from-priors`, `scale.gps` and, where up is taken,
`frame.georeference`:

```json
{ "datum": "WGS84", "axes": "east-north-up",
  "origin": { "latitude": 0.0, "longitude": 0.0, "altitude_m": 0.0 },
  "note": "Altitude is as the files give it (above sea level by EXIF's convention, not checked)." }
```

The origin is where the model's zero lies; the numbers above are placeholders.

### 2.2 The capture set

The capture set is the format robots and Recce's own capture app write: photographs with their
poses, intrinsics and optional depth, in one folder (agreed 2026-11-23). `recon inspect`,
`recon colmap-model` and `recon components --capture-set` read it today (code).

```text
<capture set>/
  manifest.json      # "manifest": 1; run_id; site; targets; frame; pose_convention; clock
  images/000001.png  # stills, never re-encoded; robots: lossless or uncompressed
  depth/000001.png   # optional; 16-bit, millimetres; same index as images/; 0 = no data
  images.json        # per image: index, file, sensor, sha256, pose, actual settings
  cameras.json       # per sensor: model, width, height, fx, fy, cx, cy; mount (camera to base)
```

The fields the code reads today (`src/recon/capture_set.py`):

| File | Field | Rule |
|---|---|---|
| `manifest.json` | `manifest` | Integer ≥ 1; a newer one than the reader knows is refused |
| | `run_id`, `frame.name` | Optional |
| | `pose_convention` | `direction` (`camera_to_world`, `world_to_camera`), `camera_axes` (`opencv`, `opengl`), `world_up` (`+z`, `+y`), `handedness` (`right` only) |
| `images.json` | `images[]` | Each: `index` (required), `file` (required), `sensor` (default `cam0`), `sha256`, `pose` |
| | `pose` | `position {x, y, z}`, `orientation {x, y, z, w}`, `frame`, `source` |
| `cameras.json` | Keyed by sensor | `model`, `width`, `height`, `fx`, `fy`, `cx`, `cy`; required for every sensor an image names. The only model read today is `pinhole` (COLMAP's `PINHOLE`); distortion models follow with the first real camera |

Fixed by the agreement: exposure, gain and white balance locked for a capture with the actual
per-frame values recorded; no processing applied (no undistortion, gamma or contrast); the pose
is the camera's, not the robot's, nearest tick within 0.1 s; wall-clock nanoseconds plus a clock
epoch; `site` and `targets` (the gap ids the set was taken for) in the manifest (decided
2026-11-24).

**Depth.** A depth image may have a different resolution from its colour image: ARKit's scene
depth is much smaller than the photograph, a RealSense D435f aligns depth to colour. The manifest
says which: `depth.registration` is `aligned` (same camera as the colour image, scaled to it) or
`own_intrinsics`, with a `depth` sensor entry in `cameras.json` and its mount relative to the
colour camera *(proposed)*. A confidence image has the depth image's shape.

**Version 2.** The [capture-set amendments](../../reference/capture-set-amendments.md) (drafted
2026-11-24, not yet sent) add, all additively: per-image `intrinsics`; per-image `format` and
`bit_depth` with the native extension kept, and `lossy: true` on a set that holds any lossy image;
`pose_convention` (amendment 3, which the reader already accepts under version 1, so the code is
ahead of the agreement); `pose_sigma` (`rotation_deg`, `position_m`) or a 6×6 covariance, and
`tracking_state` where no number exists; `confidence/000001.png`. With them go the `device` pose
source and the depth registration above *(proposed)*.

Robotics-lab expects its first real capture sets from its Jetson robot: a RealSense D435f's colour
and aligned 16-bit depth, with the camera pose cuVSLAM believes (`source: belief`)
([robotics-lab contract](../../reference/robotics-lab-contract.md), 2026-12-21).

### 2.3 What the capture app writes

The capture app (iPhone first) writes a capture set, version 2. Per photograph:

| Field | From ARKit | Notes |
|---|---|---|
| Image | `ARSession.captureHighResolutionFrame(completion:)`, the high-resolution still with its pose, where the device supports it | Its resolution on the owner's iPhone 15 Pro is checked when the app is built *(to verify)* |
| Pose | `ARCamera.transform`: camera-to-world, right-handed, y-up world, OpenGL camera axes | Written as-is with `pose_convention`; the engine converts on ingest and records the conversion. The app never converts |
| Intrinsics | `ARCamera.intrinsics` (fx, fy, px, py from the top-left corner), per frame | Per-image `intrinsics` |
| Tracking | `ARCamera.trackingState` (normal, limited with a reason, not available) | `tracking_state`; a limited frame's pose is weighed down |
| Depth | `ARFrame.sceneDepth.depthMap` on LiDAR devices, in metres | Written as 16-bit millimetres, `depth.registration: aligned` |
| Depth confidence | `ARFrame.sceneDepth.confidenceMap` (`ARConfidenceLevel` low, medium, high) | `confidence/` as 0, 1, 2 |
| Exposure | `ARCamera.exposureDuration`, `exposureOffset` | Actual per-frame values |
| Location | Core Location, when the person allows it | A `device` prior; off by default for interiors |

### 2.4 Scale and accuracy references

The toolbox RC-01 names, plus the references the datasheet checks against. Each is data the full
pass reads; the datasheet records which it used.

| Reference | Data | Format *(proposed)* |
|---|---|---|
| Markers | Printed AprilTag or ArUco markers with known side length, found in the photographs | `references.json`: family, id, side length in metres |
| Scale bar | Two markers or two points at a measured distance | `references.json`: two ids and the distance with its uncertainty |
| Control points | Points measured on site (total station, RTK GNSS) | CSV: id, x, y, z, sigma, frame (an EPSG code for a geographic frame) |
| Check points | Control points held back from the solution | As control points, with `role: check` |
| Recorded positions | The capture app's, a drone's or a robot's poses | Already in the capture set or EXIF |
| A known dimension | Two picked points and a typed length | In the catalog, with who typed it and when |
| A reference scan | A laser or structured-light scan of the place (as ETH3D's Faro scans in Step 0) | PLY, with its frame and how it was registered |
| Colour charts | A chart in the scene, with its published reference values | Chart type and the photographs that show it |

### 2.5 Derived inputs

| Data | What | Rule |
|---|---|---|
| Video frames | A frame chosen from a video | Identified by the video's sha256 and the frame's presentation time; written as a lossless image file in the cache and treated as a photograph from then on *(proposed)* |
| Masks | Which pixels of a photograph belong to the subject | An 8-bit image per photograph, same size, 255 = subject; cached by the cache-key rule; the mask stage's implementation in provenance (sketch §3) |
| Developed images | A photograph after the develop stage | Cached by the cache-key rule; never written over an original |

## 3. The project on disk

A project holds one place (RC-01, "The Studio: a darkroom and a catalog for reconstruction", paragraph "A project holds one place"). It is a folder the person names
and can copy, back up or move; Recce finds its photographs again by their hashes.

```text
Wreck-2027/                          # the project folder
  runs/
    2027-06-12-dive-1/               # one subfolder per capture run; originals as they came
      DSC_0001.NEF
      ...
    2027-06-12-iphone-1/             # a capture set from the app, kept as written
      manifest.json  images/  depth/  images.json  cameras.json
  references/                        # markers, scale bars, control points, charts (section 2.4)
  recce/                             # Recce's work; never inside runs/
    project.json                     # id, name, schema version, settings
    catalog.sqlite3                  # the index (section 3.2); its store is RC-04's
    workflows/<name>.yaml
    recipes/<name>.yaml
    reconstructions/<rec-id>/
      model/                         # the reconstruction model (section 4)
      quality.json                   # the measured quality state (section 5.1)
      datasheet.json                 # section 5.2
      provenance.json                # section 5.3
      gaps.json                      # section 5.4
      report/                        # the quality report, the datasheet's readable side
      products/                      # mesh, cloud, splat, exports (section 5.5)
```

*(proposed: the layout.)* Retention follows the sketch §8: originals, manifests, final products,
provenance and quality records are kept until the person deletes the project; derived data
(developed images, features, matches, depth maps) is a cache that can be dropped and rebuilt; a
task's scratch is deleted when it ends. Where the cache lives is RC-04 §2.5.

### 3.1 project.json

```json
{
  "project": 1,
  "id": "prj-4k2m9q",
  "name": "Wreck 2027",
  "created_at": "2027-06-12T07:41:00Z",
  "purpose": "measurement",
  "stays_home": true,
  "default_workflow": "underwater-survey",
  "frame": { "id": null, "georeference": null }
}
```

*(proposed)*. `purpose` is one of the gap list's four purposes: `measurement`, `web_viewing`,
`robot_localisation`, `game_asset`. `stays_home` keeps the project's working set off rented
machines; interior and robot projects default to `true` (sketch §4). A georeference found from the
photographs' GPS belongs to one reconstruction and is in its datasheet (section 2.1), not here.

### 3.2 The catalog

The catalog is the project's index, as a Lightroom catalog is: rebuilt from the files if it is
lost, except for what only it holds (develop settings, typed dimensions, notes, history). Its
tables *(proposed)*. The code (`src/recon/project/store.py`, 2026-12-23) writes `runs`, `photos`,
`priors`, `reconstructions`, `jobs`, `shares` and `history`; `metadata`, `sensors`,
`develop_groups` and `references` are not built yet:

| Table | One row per | Key fields |
|---|---|---|
| `runs` | Capture run | id, folder, kind (`camera`, `capture_set`, `video`), device, started_at, ended_at, notes; for a robot's set: `site`, `targets`, `run_id`, the robot's frame id |
| `photos` | Original file, or a chosen video frame | id (file name in the run; for a video frame `<video file>#<pts>`), sha256, run, format, lossy, width, height, taken_at, sensor, duplicate_of; for a video frame the video's sha256 and the presentation time; `left_out` in its record where an import took it for a stray picture (`no_camera_data`: a full pass leaves it out) or a person included it again (`included`) |
| `metadata` | Photo | sha256, EXIF and XMP as JSON |
| `sensors` | Camera body and lens | id, make, model, lens, serial, calibration source (`exif`, `given`, `estimated`) |
| `develop_groups` | Group of photos sharing their light | id, run, sensor, settings, matched_to |
| `priors` | Prior pose of a photo | photo, position, quaternion, frame, source, sigma, tracking_state |
| `references` | Scale or accuracy reference | id, kind, data, entered_by, entered_at |
| `reconstructions` | Reconstruction | id, kind (`preview`, `full`), recipe, recipe_version, parent, status, created_at, folder |
| `history` | Change the person or an agent made | id, at, who, client, what |
| `jobs` | Full-pass job sent to a Recce server | id, kind, state, progress, result, error, created_at, server, stages *(code; not in the first draft of this table)* |
| `shares` | Published share | id, url, kind, created_at, reconstruction, revoked_at, server *(code)* |

**Develop settings** *(proposed; the module is its own, owner 2026-11-27)*: the RAW decode
(demosaic, black and white levels), lens correction (source: a lens profile or the reconstruction's
own calibration), white balance (set-wide or per group, as temperature and tint or a reference
patch), exposure in stops, tone curve, and the colour matching that makes groups agree. A preset is
the same fields with a name and a version, saved with every reconstruction that used it.

### 3.3 Workflows and recipes

A workflow says which stages a project runs, in what order, where it pauses and where each pass
runs; a recipe fills each stage with an implementation and parameters (sketch §3). Both are YAML
files, versioned, and saved with every reconstruction they produced.

```yaml
recipe: underwater-survey
version: 1
stages:
  develop:  { impl: develop/minimal, params: { wb: set-wide } }
  pairs:    { impl: pairs/retrieval, params: { k: 40 } }
  poses:    { impl: poses/glomap }
  fallback: { when: "registered < 0.9", then: { poses: poses/colmap-incremental, scope: unregistered } }
  colour:   { impl: colour/range-aware }
```

Recipes, per-device corrections and tuned settings learned from the owner's own cameras live in a
separate private repository, not yet created; the public engine reads them from a path (owner, 2026-11-26).

## 4. The reconstruction model

The engine's core (sketch §2). On disk it is language-neutral: JSON for structure and a columnar
format for the large tables (Apache Parquet, sketch §2). COLMAP's text and binary models are an
import and export, never the internal truth.

```text
model/
  model.json         # "model": 1; frame; scale state; counts; generations; the files below with their sha256
  sensors.json       # per sensor: camera model, intrinsics, distortion, their uncertainty, source
  images.parquet     # per image: id, sha256, sensor, registered, reason, pose, pose sigma, prior used
  points.parquet     # per 3D point: id, x, y, z, colour, error, track length, triangulation angle
  tracks.parquet     # per observation: point id, image id, keypoint x, y
  components.json    # connected components of the view graph, and the weak links between them
```

| Entity | Fields that matter beyond COLMAP's | Why |
|---|---|---|
| Image | `registered`, with a `reason` when not (the solver's `reason_code`, such as `too_few_matches`); pose sigma | The gap list names photos that did not join and why |
| Sensor | Calibration `source` and its uncertainty | A phone's calibration is given; a DSLR's is estimated |
| Point | Triangulation angle; error; track length | Coverage and confidence are computed from these |
| Frame | `name`, `id`, `axes` (`up` is `+z` or `null`), `units` (`m` or `model`), scale state, placement | A model never leaves without saying what its scale means |
| Component | Images and points per connected part; the links between parts | RC-P10: with photos only, one of five rooms registered as one component and the other four split into two to four; `recon components` reports each break (measured) |

A camera model is one of COLMAP's (`PINHOLE`, `SIMPLE_RADIAL`, `OPENCV`, `OPENCV_FISHEYE`, and so
on) or, underwater, a refractive one for a flat interface, with the interface's distance and the
water's index (RC-P12). A dome port needs a different refraction model, not yet built (RC-P12,
"Not covered").

### 4.1 Preview and full reconstructions

Both are reconstructions in the same model format *(proposed)*. A preview (`kind: preview`) is
sparse, built on reduced photographs, and grows photograph by photograph. `model.json` lists its
`generations`: for each, the photographs added, the time, and the sha256 of the image and point
tables it produced. While the preview grows, each generation's tables are kept; once it is final,
only the last tables are kept, and the Studio replays how the preview grew from the generations
list over the final model, as RC-M1 replays a finished reconstruction. A full reconstruction (`kind: full`) has
a `parent`: the preview whose poses it started from, or none.

### 4.2 Structured models

A structured model (RC-P13) describes a building in parts (walls, floors, openings, passages),
each tagged `measured`, `inferred` or `unknown` with a sigma. Its format follows the first build
that needs it; RC-P13's `scene.json` is the starting point.

## 5. What goes out

### 5.1 The quality state

`quality.json` is the measured quality state of one reconstruction, the input to both the
datasheet and the gap list. RC-P3 proved its version 0 (measured): an agent with three MCP read
tools over it named a held-out region. Its fields, from RC-P3: `scale` (state, reason),
`registration` (images, registered, rate, components, component sizes), per-image verdicts and
reasons, `reprojection` (mean, p95, p99 and max in pixels, mean track length), `frame` (id, how it
was aligned, residual, up) and `regions` (coverage per region). With device poses the preview
has no fit to leave a residual: `registration` carries `placed_by_device`, `confirmed`, `flagged`,
`unjudgeable` and `placed_by_images` photograph counts and `reprojection_px` (`median` and `p95` over the confirmed
photographs, each one's median error over its counted tracks), and `frame` carries no
`residual_rms_m` (ADR-0002).

### 5.2 The datasheet

`datasheet.json` travels with every reconstruction that leaves Recce; it summarises the quality
state for the person who acts on the result. The quality report (the *debrief*) is its readable
side, generated from it, never the other way round.

```json
{
  "datasheet": 1,
  "reconstruction": "rec-8h2k1p",
  "kind": "full",
  "made_at": "2027-06-13T02:10:44Z",
  "scale": {
    "state": "scaled-by-markers",
    "method": "scale_bar",
    "references": ["ref-bar-1"],
    "uncertainty_rel": 0.0028,
    "statement": "True size, from a 1.000 m scale bar; lengths within 0.3%."
  },
  "frame": { "name": "site", "id": "frm-wreck-2027", "axes": { "up": "+z", "handedness": "right", "units": "m" },
             "placement": { "status": "estimated", "residual_rms_m": 0.004 } },
  "registration": { "photos": 1460, "registered": 1412, "components": 1,
                    "not_joined": { "too_few_matches": 31, "separate_component": 17 } },
  "coverage": { "surface_share": { "seen_well": 0.81, "seen_weakly": 0.13, "not_seen": 0.06 },
                "rule": "support-1" },
  "accuracy": { "check_points": 4, "rmse_m": 0.006, "max_m": 0.011 },
  "products": [
    { "kind": "mesh", "file": "products/mesh.glb", "sha256": "…", "frame": "frm-wreck-2027" },
    { "kind": "splat", "file": "products/splat.spz", "sha256": "…", "frame": "frm-wreck-2027",
      "held_out_psnr_db": 28.1, "held_out_ssim": 0.86 }
  ],
  "limits": [ "The port side below the keel was seen by no photograph; the mesh there is filled, not measured." ],
  "provenance": { "file": "provenance.json", "sha256": "…" }
}
```

*(proposed: the field set; the example's numbers are illustrative.)* Rules:

- The scale statement is a sentence a person reads; with no reference it reads "Size unknown."
- A preview with device poses states its check in the scale statement and `registration`: the
  confirmed, flagged and unjudgeable counts and the median and 95th-percentile reprojection
  error in pixels. Its `frame.placement` carries `status: estimated` and a `basis`, and no
  `residual_rms_m`: the poses are used as given, not fitted (ADR-0002). A full pass that fits
  the model to priors still reports the residual.
- `coverage` uses a named rule (`support-1`) so two datasheets compare like with like. RC-M2's
  mock-up rule (frames on a log scale up to 32, discounted by up to 40% when every view came from
  one side; weak below 0.55) is the starting point, checked against references in the build.
- `accuracy` appears only when check points or a reference scan exist; otherwise it is absent,
  not zero.
- `limits` are sentences, each tied to a region or a photo in the model, so the report can open
  its evidence (RC-M3).

### 5.3 Provenance

`provenance.json` records how the reconstruction was made, enough to make it again, and carries
what robotics-lab reads from it (agreed: input checksums, tool and version, parameters, frame,
scale, time, and whether the poses were refined).

```json
{
  "provenance": 1,
  "reconstruction": "rec-8h2k1p",
  "inputs": [ { "kind": "photo", "sha256": "…" }, { "kind": "capture_set", "sha256": "…" } ],
  "frame": { "name": "site", "id": "frm-wreck-2027" },
  "scale_state": "scaled-by-markers",
  "poses_refined": true,
  "refined_poses": { "file": "model/images.parquet", "sha256": "…" },
  "workflow": { "name": "underwater-survey", "version": 3 },
  "recipe": { "name": "underwater-survey", "version": 1 },
  "stages": [
    { "stage": "poses", "impl": "poses/glomap", "version": "…", "licence": "BSD-3-Clause",
      "params": { }, "machine": "x3", "started_at": "…", "seconds": 412.6, "seed": 7,
      "inputs": ["…"], "outputs": ["…"], "deterministic": true }
  ],
  "conversions": [ { "what": "pose_convention", "from": "opengl,+y", "to": "opencv,+z" } ],
  "engine": { "name": "recon", "version": "0.1.0" }
}
```

*(proposed: the shape.)* Same input and parameters give the same output as far as the
implementations allow; where they do not (GPU nondeterminism), the stage says
`"deterministic": false`. A robot's refined poses are also written in the capture set's own
convention beside the model, so robotics-lab needs no Parquet reader *(proposed)*.

### 5.4 The gap list

`gaps.json` is written beside `provenance.json` by every reconstruction, preview included (decided
with robotics-lab, 2026-11-24). Its design, with the worked example, is the
[gap-list interface](../../reference/gap-list-interface.md); this catalog repeats its enumerations
without changing them:

- `frame` and `scale_state` repeated; viewpoints are usable as robot goals only when the scale is
  metric and the frame id is the robot's (`usable_as_goal`, `unusable_reason`).
- `kind`: on a sparse preview `thin_angle`, `few_photos`, `photo_not_joined`; on a preview with
  a depth surface (ruleset `gaps-2`, ADR-0001) `not_seen`, `no_depth` (the sensor returned
  nothing), `few_photos`, `grazing`, `far`, `pose_disagreement`; `no_scale` now; `holes`,
  `blurred_photo`, `missing_colour_reference`, `disconnected_components` later. `scope`:
  `region`, `photo` or `reconstruction`.
- `severity.level`: `critical`, `major`, `minor`, `info`; a priority per purpose.
- `status.state`: `open`, `planned`, `captured`, `closed`, `still_open`, `dismissed`,
  `superseded`; only a person dismisses.
- Each gap carries its `region` or photo, its `evidence`, `close_when` (the machine check that says
  it is closed), viewpoints, `landmark`, `hints` and `text` for a person.
- Viewpoints are camera poses; a robot subtracts its own mount. Planar viewpoints use REP-103 yaw.

### 5.5 Products

| Product | Formats | Notes |
|---|---|---|
| Camera poses and sparse points | The model (section 4); COLMAP text and binary; a Rerun recording | The poses are the asset; everything else is derived from them |
| Dense point cloud | PLY (binary, float32 positions, uint8 colour, float32 normals) | `cloud.ply` for robotics-lab (agreed) |
| Mesh | glTF 2.0 binary (GLB) with textures; PLY; OBJ; USDZ for Apple devices | `mesh.ply` for robotics-lab (agreed) |
| Gaussian splat | PLY (the 3DGS layout); SPZ (MIT); glTF with `KHR_gaussian_splatting` (ratified by Khronos) | Held-out-view PSNR and SSIM in the datasheet |
| Game asset | GLB with levels of detail and PBR textures | For Blender, Godot, Unity, Unreal |
| Presentation | A shared link with an "About this model" card from the datasheet | RC-M6 |
| Gazebo world | Robotics-lab designs the import (its RFC-0025 Q21) | Recce hands over mesh, frame and datasheet |

*(proposed: the formats; the brief lists the mesh, cloud and splat formats as open from the
start.)* Every product names its frame and repeats the scale state, and its hash is in the
datasheet.

### 5.6 Telemetry

Logs, metrics and traces carry ids, hashes, stage names, sizes, timings and error classes, never
file names, paths, EXIF, GPS, image content or notes (sketch §8). Telemetry goes only to an
observability stack the person runs themselves, if they run one; nothing reaches the project's
authors.

## 6. Quality numbers

The numbers the faces draw, the datasheet reports and an agent reads. Each has one definition.

| Number | Level | Definition | Step 0 reference (measured) |
|---|---|---|---|
| Registered share | Reconstruction | Registered photos ÷ photos offered | RC-P1: 14/14, 38/38 and 30 or 31 of 31 per scene and strategy |
| Components | Reconstruction | Connected parts of the view graph | RC-P10, photos only: one of five rooms as one component |
| Reprojection error | Reconstruction | Mean and p95, in pixels, of the distance between each observation and its projected point | RC-P1: mean 1.1–1.3 px COLMAP, 1.9–2.9 px GLOMAP |
| Track length | Point | Photos observing the point | RC-P3 |
| Triangulation angle | Point, region | Median angle between the rays observing a point, in degrees | Gap list `thin_angle`: below 15° (a placeholder, gap-list design) |
| Support | Surface | Frames that saw the surface, log-scaled to 32, discounted for one-sided views | RC-M2: 52.4 mm off where unseen, 14.7 mm at 32 or more frames |
| Scale error | Reconstruction | Relative error of a reference length | RC-P9: 0.021%; RC-P12: refractive +0.017%, pinhole −1.50% (−4.83% on one frame) |
| Check-point residual | Reconstruction | RMSE and maximum, in metres, of held-back control points | RC-P13 drone: 18 of 57 heights within 2σ with RTK alone; 50 of 50 check points within 2σ after one shift from 7 control points |
| F1 at a distance | Product | Precision and recall against a reference scan at a threshold | RC-P4: courtyard F1 at 5 cm 0.35, 0.88 from ground-truth poses |
| Held-out PSNR, SSIM | Splat | On photos held back from training | RC-P4: 27.7 dB garden, 29.2 dB counter |
| Texel size | Mesh | Millimetres per texel on seen faces | RC-P4: median 10.2 mm |
| Seam ΔE | Mesh | CIE76 ΔE across texture seams against inside patches | RC-P4: median 2.48 against 2.14 |
| Grey error | Underwater | Angle of grey patches from neutral, degrees | RC-P12: 31.1° with the camera's white balance, 1.4° after one white balance on the RAW |
| Preview latency | Preview | Time from a photograph landing to its place in the preview; from a run's last photograph to its gap list | RC-01 bet 1; not measured |

## 7. Reference data

| Data | What for | Licence | Where |
|---|---|---|---|
| Public datasets (ETH3D, Mip-NeRF 360, ARKitScenes, SQUID, AquaMVS, ODM samples and others) | Development, tests and benchmarks | Mostly non-commercial; see the [public datasets](../../reference/public-datasets.md) table | `$RECCE_DATA_DIR`, fetched by script, never committed |
| The owner's benchmark set | Recipe changes are gated on it | The owner's; private | `$RECCE_DATA_DIR`, outside git |
| Test fixtures | `tests/` | Each file states its licence; synthetic where possible | The repository, small |
| Camera and lens data | Starting intrinsics, distortion | Lensfun: the library is LGPL-3.0; its database's licence *(to verify)*; read at run time, not vendored | Installed by the person |
| Colour charts | Underwater and develop checks | The chart maker's published values | `references/` per project |
| Model weights (learned first pass, masks) | Optional stages | Never shipped; each plug-in states its weights' licence ([licensing](../../LICENSING.md)) | Downloaded by the person per plug-in |

## 8. What is private, and where it may go

| Data | Leaves the laptop | Goes to a rented render agent | Notes |
|---|---|---|---|
| Originals | No | No | RC-01: "The originals never leave the person's disk." When an original must travel (full-detail texture, colour corrected by range underwater) is open in RC-01 |
| The working set: developed images at the working resolution, features, matches, the camera solution | To the person's own machines | To a rented render agent or a Recce server on a rented cloud machine (RC-04 §3) only for a project that is not `stays_home`, and only with the person's go for that rental | Derived from the originals, so it carries their content |
| Quality state, datasheet, provenance, gap list | Yes | Yes | No image content; photo file names inside them are content (section 1) |
| Products | Where the person sends them | When produced there | |
| A share bundle: products reduced for the web, the camera path, the About card's fields | To the share gateway, when the person publishes (RC-04 §3.2) | Only if the gateway is there | Built from an allow-list; photographs only if added, EXIF stripped; a `stays_home` project asks first |
| Telemetry | Only to the person's own observability stack | No | Section 5.6 |

A position on a map stays with the Studio. A job carries metres from the capture's mean position
and no latitude or longitude. `frame.georeference` is not in an agent's answer, a paired phone's
datasheet or a share; it is in `datasheet.json` and travels with a project export, as the
originals' EXIF does
([ADR-0013](../../adr/ADR-0013-gps-in-photographs-gives-size-up-and-place.md)).

Deleting a project removes its originals, products and records, purges matching cache entries on
every render agent that holds them, revokes its shares, and produces a receipt that lists them (sketch §8;
RC-04 §3.2).

## 9. Versioning

- Every document in this catalog has an integer schema version in its own name field.
- An addition that an older reader can ignore keeps the version; a reader ignores fields and enum
  values it does not know. A change an older reader would misread raises the version.
- The capture set's version is shared with robotics-lab and changes only together.
- Each schema gets a JSON Schema file when its first writer is built, and the tests validate every
  example in this document against it *(proposed)*.

## Open

The questions that need a technical decision are consolidated in
[RC-04 §12](RC-04-technical-architecture.md), with an RFC each. What stays here is what only this
document can say.

1. **Manifest version 2.** Send the amendments (section 2.2), the `device` pose source and the
   depth registration to robotics-lab and agree them, now that its first real capture sets are
   expected from the D435f.
2. **The coverage rule.** RC-M2's support rule is a mock-up's; its thresholds are set against
   reference scans in the build.
3. **`scaled-by-markers` or `scaled-by-references`.** The state now covers every reference in the
   toolbox; renaming it changes a term agreed with robotics-lab. The owner's decision.
4. **More gap kinds** (for example low texture, reflective surfaces): proposed to the gap-list
   design when the first preview finds them, not added here.
5. **Photo identity in outgoing documents.** File name plus sha256 (this draft), or an opaque
   `img-` id so no file name ever leaves the project; the second changes the gap-list design.
6. **Geographic frames:** closed (2026-12-27) by
   [ADR-0013](../../adr/ADR-0013-gps-in-photographs-gives-size-up-and-place.md): WGS84,
   east-north-up axes and the latitude, longitude and altitude of the model's zero.
7. **The structured model's format** (section 4.2).
8. **The capture app's still resolution** while ARKit tracks, on the owner's iPhone.
9. **The pose source of an ARKit pose:** decided, `belief` (owner, 2026-12-23); the capture app
   follows.
