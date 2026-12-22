# RC-04 — Technical Architecture

**Version:** 0.2 · Draft
**Date:** 2026-12-22
**Inputs:** [RC-01 Vision](RC-01-vision.md) v0.12 · [RC-03 Data Catalog](RC-03-data-catalog.md) ·
[brief](RC-brief.md) · [architecture sketch](RC-architecture-sketch.md) ·
[Step 0 close-out](../../wip/step0-closeout-2026-11-27.md) ·
[hardware and parallelism](../../wip/hardware-and-parallelism.md) ·
[tools overview](../../reference/tools-overview.md) · [licensing](../../LICENSING.md) ·
[GPU rental spec](../../wip/gpu-rental-p7.md) · the prototypes' READMEs and `pyproject.toml` files ·
the advisor's review of v0.1 (2026-12-22)

---

## Purpose

This document turns the architecture sketch into the decisions the build starts from: the stack,
where each piece runs, how the preview works, how work leaves the laptop, how the capture app
talks to the Studio, the repository layout, the libraries, and the first build. The sketch stays
as the record of how the shape was reached; where the two differ, this document holds.

Each decision is marked: *(owner, date)* when the owner made it, *(Step 0)* when a prototype
measured it, *(proposed)* when this document proposes it for the owner to confirm. The sketch's
open questions are answered or carried in section 12, with the owner's questions at the end.

## 1. Guiding constraints

1. **The preview first** *(owner, 2026-11-29)*. Every choice that trades preview speed against
   anything else favours the preview, except honesty about scale and coverage.
2. **The laptop alone is a complete product.** Offline, the Studio captures, previews and runs the
   full pass as far as its hardware allows; more machines make it faster and complete it, never
   different (brief §1). A dense mesh from photographs alone needs a CUDA or HIP worker (section
   2.3).
3. **Nothing leaves without a statement.** Every result carries its frame, scale state, coverage
   and provenance (RC-03 §5).
4. **The originals never leave the person's disk** *(owner, 2026-11-27; RC-01)*. The Studio does
   all RAW processing locally and sends only what the reconstruction needs.
5. **The licensing boundary** ([licensing](../../LICENSING.md)). MIT code; copyleft tools only as
   separate processes; restricted weights never shipped; no data in the repository.
6. **Private by default.** Interiors and robot captures stay on the person's machines; renting a
   GPU needs a human's go each time.
7. **Four GPU platforms.** Metal (M4 Pro), CUDA on ARM (GB10), HIP or Vulkan (X3), CUDA on x86
   (rented). Nothing assumes one NVIDIA box.
8. **The engine is the product; the faces are thin.** The Studio, the web, the HTTP API, the MCP
   server and the CLI call one engine service and hold no logic of their own.

## 2. Stack decisions

### 2.1 Engine: Python 3.12, one package

The engine is the Python package `recon` in `src/recon`, managed with `uv`, linted with `ruff`,
tested with `pytest` (as today). Python because the registration core (pycolmap), the GPU stages
(PyTorch, gsplat), RAW decoding (rawpy) and Open3D are Python-first, and every prototype ran in
it *(Step 0)*. The on-disk formats are language-neutral (RC-03), so a Rust coordinator or worker
stays possible; it is reconsidered only on a measurement that Python is the bottleneck, which the
preview's latency measurements (section 4.4) and RC-P7 provide *(proposed; answers sketch Q1)*.

### 2.2 Registration: COLMAP through pycolmap

pycolmap 4.2 gives COLMAP's SIFT, matching, incremental mapper and global mapper (GLOMAP's, as
`pycolmap.global_mapping`) from one package *(Step 0, RC-P1)*. Global mapping is the default for a
whole set at once: 3–4 times faster than incremental in RC-P1's mapping step, with the same pose
accuracy, but about twice the reprojection error (mean 1.9–2.9 px against 1.1–1.3 px) and a long
tail whose cause is unknown. So a global bundle adjustment follows it, and the recipe's fallback
re-runs incremental mapping on the photographs it leaves out. The incremental mapper is the
default for the preview, which adds photographs one at a time (section 4).

Packaging *(Step 0)*: PyPI's `pycolmap` wheels are CPU-only (Linux x86_64, macOS arm64, Windows);
PyPI's `pycolmap-cuda12` covers CUDA on Linux x86_64, the rented workers; the GB10 (Linux aarch64)
uses conda-forge's CUDA build, as RC-P1 and RC-P2 did.

### 2.3 Dense, mesh, texture, splat

| Stage | Default | Where it runs | Basis |
|---|---|---|---|
| Dense depth | COLMAP PatchMatch stereo (`pycolmap.patch_match_stereo`) | CUDA workers (GB10, rented); the X3 through COLMAP's HIP backend in a ROCm container | RC-P2: 1,169 s on the GB10, 3,205 s on the X3, 38 views at 2000 px |
| Mesh from a dense cloud | COLMAP's Delaunay meshing | Machines with conda-forge's pycolmap or a COLMAP program (the GB10, the X3's container); PyPI's wheel has only Poisson, untested there | RC-P4 meshed with it; pycolmap's Poisson aborted there. Open3D's Poisson is untested *(to verify)* |
| Mesh from depth | Open3D TSDF fusion (`UniformTSDFVolume`) | Any | RC-P10 (`ScalableTSDFVolume` returned no surface) |
| Texture | mvs-texturing (`texrecon`, BSD-3), as an external program | The X3 | RC-P4 textured with it: 52.5 s, 16.2% of faces unseen, 89.2% of the area from one photograph. Its quality is what is open |
| Splat, CUDA | gsplat 1.5 | GB10, rented | RC-P2, RC-P4 |
| Splat, laptop | Brush (Apache-2.0, wgpu: Metal, Vulkan), as an external program | M4 Pro, X3 | Tools overview; not run in Step 0 *(to verify in the build, including a headless mode)* |
| Learned first pass | MapAnything, Apache checkpoint, an optional stage behind the agreement check | GB10 | RC-P8: never sets scale |
| Underwater | Refractive COLMAP's flat- and dome-port models (New BSD), as a separate program *(to verify; not run in Step 0)* | Workers that have it | RC-P12 modelled a flat interface with AquaMVS's calibration: +0.017% scale |

A Mac has no COLMAP dense path and no gsplat; on the laptop alone the full pass is registration,
a Brush splat and a mesh fused from the depth the capture app recorded, if any *(Step 0; sketch
Q16 stays open)*.

### 2.4 Engine service and faces

| Face | Stack | Decision |
|---|---|---|
| Engine service | FastAPI on Uvicorn; JSON over HTTP; server-sent events for progress and the preview's growth | *(proposed; the sketch named FastAPI or Litestar)*: the MCP SDK and the prototypes already sit on Starlette |
| HTTP API | Versioned under `/api/v1`; an OpenAPI schema generated from the code | *(proposed)* |
| MCP server | The official MCP Python SDK, stdio, as a client of the HTTP API with a token | Agreed with robotics-lab ([gap-list interface](../../wip/gap-list-interface.md), answer d, 2026-11-24) |
| CLI `recon` | argparse, as today; calls the engine in-process, no server needed | Exists |
| Web UI | SvelteKit 2 with Svelte 5, Vite, static build served by the engine | *(proposed; the owner reopened the framework on 2026-11-24, to be decided on the mock-ups' evidence; the owner's Orrery uses SvelteKit; the mock-ups are plain HTML)* |
| 3D scene | three.js with Spark for splats, one scene for cameras, points, meshes and splats | RC-P6 |
| Studio | Electron for macOS and Windows (Linux too) wrapping the web UI and starting the local engine | *(owner, 2026-11-27)* |
| Engineering view | A Rerun recording export | RC-P6 |

### 2.5 Stores

| Store | Choice | Basis |
|---|---|---|
| Project catalog | SQLite, one per project, `recce/catalog.sqlite` (RC-03 §3.2) | *(proposed; answers sketch Q3)*: a project is a folder that copies |
| Engine state (workers, tasks, leases, jobs) | SQLite in `$RECCE_DATA_DIR/engine.sqlite` on each machine that coordinates | *(proposed)*: one writer per machine; no Postgres to run |
| Large tables | Apache Parquet through pyarrow | RC-03 §4 |
| Artifacts | Content-addressed files in `$RECCE_DATA_DIR/cache/<sha256[:2]>/<sha256>` (default `~/.cache/recce/cache/`); keep-class objects in the project folder | *(proposed; answers sketch Q2)*: no object store until a rented pool needs staging |

## 3. Where things run

```mermaid
flowchart LR
  subgraph Field["In the field"]
    PH[Capture app<br/>iPhone]
    ST[Studio<br/>laptop: UI + engine<br/>coordinates the preview]
    RB[Robot station<br/>beside the operator]
  end
  subgraph Home["At home, on the tailnet"]
    HE[Home engine<br/>X3: coordinates full passes]
    GB[GB10 worker<br/>CUDA]
    X3W[X3 worker<br/>CPU, HIP]
  end
  subgraph Rented["Rented, per job"]
    RW[CUDA workers]
  end
  PH -- photos as they are taken --> ST
  RB -- capture sets --> ST
  ST -- full-pass job + working set by hash --> HE
  HE --> GB & X3W & RW
  HE -- results, datasheet --> ST
```

**The engine that holds a project coordinates its preview** *(proposed; this amends the owner's
2026-11-23 decision "the coordinator runs on the X3, always on; the laptop is a client and a
worker", recorded in brief §4)*. The preview runs where the photographs land: the Studio on the
laptop, or a station beside a robot's operator. Latency rules here, and the laptop has the data.

**A full pass is a job handed to the home engine** *(proposed)*. When the person starts a full
pass, the Studio sends the job (workflow, recipe, the hashes it needs) to the home engine on the
X3 and uploads the part of the working set the home engine does not already hold. The home engine
coordinates the job to the end, across its own workers and any rented ones, and the laptop can
close. Results, datasheet and gap list come back to the project when the Studio next reaches home.
With no home engine (alone, offline), the Studio runs the full pass itself as far as its hardware
allows. For the first build the home engine holds job records, the working set by hash and the
results; Recce on the web, served there, shows jobs and results, not the project catalog. How one
project stays in step on two computers is open (section 12).

**What leaves the laptop** *(owner, 2026-11-27)*: the working set, never the originals: the
developed images at the full pass's working resolution, the camera solution, and the preview's
features and pairs. When an original must travel (full-detail texture, colour corrected by range
underwater) is open in RC-01, and decided with the first project that needs it.

**Workers pull** *(proposed; the sketch §9 leaning, which RC-P7 confirms)*. A worker registers its
backends, memory, installed stage implementations and availability, then pulls leased tasks over
HTTP from the coordinator. A lease is 60 seconds, renewed by heartbeat; a task whose lease lapses
is offered again. Tasks are idempotent: their outputs are named by the cache key (RC-03 §1), so a
repeated task finds its result in the cache. Ray is reconsidered only if RC-P7 shows the own
protocol outgrowing one module.

**Data moves by hash.** A worker fetches inputs from the coordinator's store by hash and caches
them.

**Rented workers** come from OpenTofu declarations in `infra/`, join the tailnet with an expiring
key, run the same worker container as the other CUDA workers, and are destroyed with their disks
after the job. Starting a pool needs a human's go; an agent may propose one. The
[GPU rental spec](../../wip/gpu-rental-p7.md) has the X3 pushing to the rented machine over SSH and
a tailnet rule that lets only the X3 reach it; the pull protocol needs the reverse: the rented
worker reaches the coordinator's port. That rule changes when RC-P7 is prepared, and a provider
whose machines are containers (where the tailnet client runs in userspace) needs its proxy for the
worker's outbound calls, or the provider is a VM host *(proposed: OpenTofu over Terraform, for its
open licence; the provider chosen when RC-P7 runs; sketch Q12)*.

**Worker packaging.** Container images per backend: CUDA x86_64 (PyPI's `pycolmap-cuda12`, torch,
gsplat), CUDA arm64 for the GB10 (conda-forge's CUDA pycolmap and the CUDA toolkit, since gsplat
compiles its kernels against `nvcc` on first import, RC-P2), ROCm for the X3 (COLMAP's HIP build,
RC-P2), and CPU; a native install on the Macs. The GB10's GPU is shared on a schedule; its worker
advertises itself only in the `free` window *(Step 0)*.

## 4. The preview

The preview is the product's centre (RC-01, "The preview first"). It is a deliberate compromise:
quick, sparse and right about the gaps.

### 4.1 One photograph arriving

```mermaid
flowchart LR
  A[Photo lands] --> B[Hash, index<br/>reduce to working size]
  B --> C[SIFT features]
  C --> D[Pair selection<br/>neighbours only]
  D --> E[Match + verify]
  E --> F{Registers?}
  F -- yes --> G[Add to model<br/>triangulate, local adjust]
  F -- no --> H[Hold; retry after<br/>the next photos]
  G --> I[Coverage + gap list<br/>for the touched region]
  I --> J[Event to the Studio]
```

1. **Reduce.** The photograph is decoded once and reduced to a working size (long side 1,600 px
   to start, tuned on the measurements) *(proposed)*.
2. **Features.** COLMAP SIFT on the reduced image.
3. **Pairs.** Never every other photograph. With prior poses (the capture app, a robot), the k
   nearest by position and view direction; without them, the last photographs of the run plus
   retrieval over the project with COLMAP's vocabulary tree (a tree file the Studio ships; its licence to verify)
   *(proposed: k = 20 to start)*.
4. **Register.** COLMAP's incremental mapper, driven step by step through pycolmap 4.2's
   `IncrementalMapper` (`begin_reconstruction`, `find_next_images`, `register_next_image`,
   `triangulate_image`, `adjust_local_bundle`, `adjust_global_bundle`), as COLMAP's
   `custom_incremental_pipeline.py` example does (the calls verified on the installed 4.2.1). A
   global adjustment runs every n new photographs or when the person pauses.
5. **Priors.** `register_next_image` estimates a pose from matches and takes no initial pose, so
   placing a photograph by its prior when matching fails is Recce's own code; COLMAP contributes
   position priors in bundle adjustment and `align_reconstruction_to_locations` for the similarity
   transform to the priors' frame. With priors the preview is metric-from-priors from the first
   photographs.
6. **Not registered.** A photograph that does not join is held and retried after later ones; if
   it stays out it becomes a `photo_not_joined` gap with its reason (RC-03 §5.4). Separate
   components are kept and shown as separate, never forced together (RC-P10).
7. **Coverage and gaps** are recomputed for the region the new points touched, not the whole
   model. A sparse preview has no surface, so its coverage is RC-P3's per-region coverage over the
   sparse points, with support from depth where the capture app recorded it *(proposed; the rule's
   thresholds are open, RC-03)*.
8. **The event** carries the new camera, the new points and the changed gaps, so the Studio's
   scene adds them without reloading (RC-M1's build-up, live instead of replayed).

### 4.2 Run by run

When a run arrives all at once (a card, a robot's set), the same pipeline runs over the run in
capture order, features fanned out over the laptop's cores, and the preview grows in front of the
person as in section 4.1. For a first run with no model yet, global mapping over the run is
faster than adding photographs one at a time, and the incremental mapper continues from the
reconstruction it produces; later runs are added incrementally *(proposed)*.

### 4.3 From preview to full pass

The full pass starts from the preview's poses at full resolution: features and matches again at
full size, the preview's pairs as the first candidates, a global bundle adjustment, then scale and
frame from the references (RC-03 §2.4), then dense, mesh, texture and splat. The full
reconstruction records the preview as its `parent` (RC-03 §4.1).

### 4.4 What the first build measures

RC-01's bet 1 is two times: a photograph landing to its place in the preview, and a run's last
photograph to its gap list. Step 0 timed only whole sets of 14 to 38 photographs. RC-P1's full-size
numbers on the M4 Pro (SIFT about 0.7 s per 6048 px image, matching about 15 ms per pair,
incremental mapping about 1 s per image) suggest 1–3 s per photograph at 1,600 px with k = 20; an
estimate, not a measurement. What threatens the budget, and is measured first:

- **The database cache.** pycolmap's `DatabaseCache.create` loads every image's correspondences;
  adding a photograph reloads it, a cost that grows with the project.
- **The global adjustment** every n photographs on a project of hundreds.
- **Retrieval**, which re-indexes the project's images per call.
- **Memory of the full pass:** registering 38 full-size images took 28 GB on the M4 Pro (Step 0);
  500 is untested.

The working budget until measured: 5 seconds per photograph and 2 minutes from a run's end to its
gap list, for a project of up to 500 photographs *(proposed; the owner sets the final numbers)*. If
Python is the bottleneck in a measured step, that step is the first candidate for native code
(section 2.1).

## 5. The capture app

The capture app ships, from this repository, minimal *(owner, 2026-12-22)*.

| Part | Choice |
|---|---|
| Location | `apps/ios/`, an Xcode project, Swift and SwiftUI |
| Device | iPhone 15 Pro (the owner's) first; LiDAR devices get depth, others do not |
| Capture | ARKit world tracking with scene depth; a shutter button; the still from `ARSession.captureHighResolutionFrame(completion:)` (iOS 16 or later), which carries the frame's pose |
| Image encoding | The still arrives as an 8-bit YCbCr pixel buffer and the app encodes it: HEIC at high quality, so the set says `lossy: true` *(proposed; the alternative is lossless PNG, about 20 MB at 12 MP, too large to stream photograph by photograph)* |
| Per photograph | Image, pose as ARKit gives it, intrinsics, tracking state, depth and confidence, exposure (RC-03 §2.3) |
| Pairing | The Studio shows a QR code with every address it can be reached on, a one-time token and its certificate fingerprint; the app pins that certificate; the QR is shown again when the Studio's network changes |
| Transport | HTTPS to the Studio over the local network (a Wi-Fi network, or the phone's own hotspot in the field) or the tailnet; one request per photograph as it is taken; a local queue that survives a lost connection; the manifest and cameras at the end of the run |
| On screen, first version | Pairing, the camera, the shutter, photographs taken and acknowledged, the tracking state (RC-05 §9); the Studio shows the preview |
| Later | The preview on the phone (RC-M8), guided capture from the gap list |
| Tests | XCTest for the capture-set writer against the engine's JSON Schemas |

The app writes nothing the engine would have to guess: it writes ARKit's convention as-is and
states it (`pose_convention`); the engine converts and records the conversion.

Verified on the device in the first build: the still's resolution on the iPhone 15 Pro (12 MP is
expected, not 48 MP or ProRAW); that `sceneDepth` is present on the high-resolution frame; iOS's
local-network permission prompt (`NSLocalNetworkUsageDescription`) and whether a tailnet address
triggers it; the hotspot case.

## 6. The Studio

The Studio is the web UI and the engine, packaged in Electron *(owner, 2026-11-27)*.

- **Processes.** Electron's main process starts the engine as a child process on 127.0.0.1 with a
  random port and a per-launch token, waits for its health check, and opens the window on the
  engine's UI. Closing the Studio stops the engine, unless a job is running, in which case the
  Studio asks.
- **The phone's door.** The engine also listens on the local network or tailnet interface, with
  TLS and the pairing token, while a capture session with a paired phone is active; it closes when
  the session ends. Pairing is the moment the token is exchanged.
- **The engine inside the Studio** is a standalone Python runtime (python-build-standalone,
  installed with uv; its builds avoid GPL libraries and ship their licence texts, which the Studio
  includes) with `recon` and its libraries *(proposed; proven when the first Studio installs on a
  clean Mac and a clean Windows machine)*.
- **External programs the Studio needs.** A clean machine has no ExifTool and no Brush, and
  ingest (EXIF, XMP) and the laptop's splat depend on them. The Studio ships both as separate
  programs in its resources (ExifTool under Perl's Artistic licence, Brush under Apache-2.0)
  *(proposed; the owner's decision)*.
- **Recce on the web** is the same UI served by the home engine over the tailnet (section 3).
  RC-01 lists shared links as a surface; their design, and any exposure beyond the tailnet, is
  later (section 12).

## 7. Repository layout

```text
src/recon/              # the engine package
  capture_set.py        # exists: reader and pose conversion
  components.py         # exists: connected components report
  cli.py                # exists: recon inspect, colmap-model, components
  schemas/              # JSON Schemas for every RC-03 document
  ingest/               # files, EXIF, video frames, capture sets, duplicates
  develop/              # RAW to linear, white balance, presets (its own module)
  model/                # the reconstruction model, Parquet and JSON I/O, COLMAP import and export
  preview/              # section 4
  stages/               # stage contracts and implementations, the registry
  recipes/              # workflow and recipe loading, selection, fallbacks
  quality/              # coverage, support, the quality state, the datasheet
  gaps/                 # the gap list
  export/               # PLY, GLB, USDZ, splat formats, Rerun
  service/              # FastAPI app, events, the MCP server
  coord/                # jobs, tasks, leases, placement
  worker/               # the worker agent
apps/studio/            # the web UI and the Electron shell
apps/ios/               # the capture app
workers/                # container files per backend
infra/                  # OpenTofu for rented pools
tests/                  # unit, integration, slow (datasets, GPUs)
prototypes/  mockups/  docs/  scripts/
```

`apps/`, `workers/` and `infra/` are created when their first file lands, and AGENTS.md's layout
table gains them then.

## 8. Libraries

The owner approved the libraries "the prototypes used and RC-04 lists" *(owner, 2026-12-22)*; they
are added once this concept package is closed. The table marks which ones a prototype already ran
and which are new here; the new ones are listed for the owner once more (section 12).

| Group | Library | Licence | Used for | Prototype |
|---|---|---|---|---|
| Core | numpy, scipy | BSD-3 | Arrays, geometry, optimisation | Every prototype; scipy in RC-P10, RC-P12 |
| Core | pycolmap (`pycolmap-cuda12` on CUDA x86_64) | BSD-3 | Features, matching, mapping, adjustment, dense | RC-P1, P2, P3, P5, P9 |
| Core | pyarrow | Apache-2.0 | Parquet tables | New |
| Core | jsonschema | MIT | Validating every RC-03 document | New |
| Core | pydantic | MIT | Typed documents and API payloads | New |
| Ingest | rawpy | MIT, with LibRaw compiled in under its CDDL-1.0 option | RAW decoding | RC-P5, RC-P12 |
| Ingest | Pillow | MIT-CMU | JPEG, PNG, TIFF basics | New |
| Ingest | pi-heif | BSD-3, bundling libheif and libde265 (LGPL-3.0) as shared libraries | HEIC decoding only; chosen over pillow-heif, whose wheels also bundle the GPL x265 encoder (both wheels listed, 2026-12-22) | New |
| Ingest | tifffile | BSD-3 | 16-bit TIFF | RC-P12 |
| Ingest | opencv-python-headless | Apache-2.0; its bundled FFmpeg has no x264 or x265 | Video frames (`cv2.VideoCapture`), undistortion, markers (ArUco and AprilTag through `cv2.aruco`) | RC-P12 |
| Ingest | ExifTool | Perl's terms (Artistic or GPL) | EXIF and XMP | New; an external program, never imported |
| Geometry | open3d | MIT | TSDF fusion, point clouds | RC-P10 |
| Geometry | trimesh | MIT | Mesh I/O, GLB export | New |
| Service | fastapi, uvicorn, httpx | MIT, BSD-3, BSD-3 | Engine service, worker client | New |
| Agents | mcp | MIT | MCP server | RC-P3 |
| Export | rerun-sdk | MIT or Apache-2.0 | Engineering view | RC-P6 |
| GPU worker | torch, gsplat | BSD-3 with bundled Apache and MIT parts; Apache-2.0 | Splat training | RC-P2, RC-P4 |
| Optional | MapAnything (Apache checkpoint) | Apache-2.0 | Learned first pass | RC-P8 |
| Programs | mvs-texturing (`texrecon`), Brush, Refractive COLMAP, COLMAP's CUDA and HIP builds | BSD-3, Apache-2.0, New BSD, BSD-3 | Texture, laptop splat, underwater, dense | `texrecon` RC-P4; COLMAP builds RC-P2; Brush and Refractive COLMAP new |
| UI | svelte, @sveltejs/kit, vite, three, @sparkjsdev/spark, electron | MIT | Studio and web | three and Spark RC-P6; the rest new |
| Dev | pytest, pytest-cov, ruff, hypothesis, Playwright | MIT, MIT, MIT, MPL-2.0, Apache-2.0 | Tests and lint | pytest, ruff exist; the rest new |

PyAV is not used: its wheels bundle an FFmpeg built with x264 and x265, which are GPL, and
importing it would break the licensing boundary. OpenCV's FFmpeg covers frame extraction; an
`ffmpeg` program, run separately, is the fallback.

Every Python library is permissive, or bundles an LGPL library as a shared library (pi-heif), or
compiles in LibRaw under its CDDL-1.0 option (rawpy), or,
for hypothesis, is MPL-2.0 at file level and used only in tests. ExifTool and the programs row run
as separate processes. GPU and optional libraries sit in their own dependency groups, so the
Studio's engine on a Mac installs neither torch nor gsplat.

## 9. Cross-cutting

- **Observability.** OpenTelemetry logs, metrics and traces to an observability stack the person
  runs, with ids, hashes, stage names, sizes and timings only (RC-03 §5.6). A full pass's trace
  shows which machine did what and how long each transfer took.
- **Security.** The engine listens on 127.0.0.1 by default; on the tailnet with a token for the
  home engine and workers; on the local network only during a capture session with a paired phone,
  with TLS. Nothing is exposed to the public internet in the concept phase.
- **Determinism.** Seeds are recorded; GPU stages that are not deterministic say so in
  provenance (RC-03 §5.3).
- **Deletion** reaches every copy and ends with a receipt (RC-03 §8).
- **AI is optional** *(owner, 2026-11-27)*. Recce is complete without it; the coach, when the
  person connects their own model, reads only through the MCP tools, and every number it writes
  is checked against the fact it cites (RC-M1 to RC-M5).

## 10. Testing

| Level | What | Where it runs |
|---|---|---|
| Unit | Pure logic: conversions, schemas, coverage rules, gap rules, placement | `make test`, every push |
| Integration | Small synthetic and licensed fixtures through ingest, the preview and the datasheet | `make test`, every push |
| Slow | Public datasets and GPU stages, against the Step 0 numbers as a floor | On demand, on the owner's machines |
| Benchmark | The owner's captures with measured references; gates a recipe change | On demand |
| Capture app | XCTest for the writer; a capture set from the device read by `recon inspect` | Xcode |
| Studio | Playwright against the web UI; the Electron build starts and opens a project | CI for the web UI; the build on release |

Every RC-03 example document is validated against its JSON Schema in the unit tests.

## 11. The first build

The build starts at home with the phone: an object on a table, then a whole room (brief §4, owner
2026-11-27). The first build is done when all of these hold:

1. **The capture app** writes a capture set (version 2) and sends each photograph to the Studio as
   it is taken; the verification list of section 5 is answered.
2. **An object** on a table: the preview grows photograph by photograph with coverage and a gap
   list, and the measurements of section 4.4 are recorded.
3. **A room, in two runs:** the second run closes gaps the first left, and the gap list says so
   (RC-01's smallest test).
4. **The full pass** runs on the home engine with one GPU worker (the GB10 in its free window, or
   one rented GPU with the owner's go) and comes back with a mesh, a splat and a datasheet.
5. **The datasheet** states the scale from the phone's priors and is checked against a tape
   measure on at least five room dimensions.

RC-P7 (distribution across machines and a rented GPU, the project's central bet) runs in the build
after this, on the [GPU rental spec](../../wip/gpu-rental-p7.md), with its access rule changed for
the pull protocol (section 3).

## 12. Open questions

From the sketch's §10, with where each stands:

| # | Question | Stands |
|---|---|---|
| 1 | Engine language beyond Python | Python; revisited on the measurements and RC-P7 (section 2.1) |
| 2 | Artifact store | Content-addressed files (section 2.5); object storage only if a rented pool needs staging |
| 3 | Metadata store | SQLite per project and per coordinating machine (section 2.5) |
| 4 | Worker protocol | Own pull protocol, 60 s leases (section 3); Ray revisited on RC-P7 |
| 5 | Partitioning large registrations | Open; RC-P7 |
| 6 | Metal and ROCm coverage | Measured in Step 0 (section 2.3); Brush on Metal to verify |
| 7 | Texturing | mvs-texturing, from RC-P4; its quality against the seven complaints is open |
| 8 | Refraction | Refractive COLMAP as a separate program (section 2.3); housing ports, flat and dome, untested |
| 9 | The develop module | rawpy route *(Step 0, RC-P5)*; lens correction and preset format open |
| 10 | Splat renderer, point LOD | Spark *(Step 0, RC-P6)*; the point LOD format open |
| 11 | Capture advice | Layered (sketch §9); the next-best-view method open |
| 12 | Rented workers | OpenTofu; the provider and the access rule when RC-P7 runs |
| 13 | When renting pays | RC-P7 |
| 14 | Recipe selection | Open; the first build proposes `object-walkaround` and `interior` and says why |
| 15 | The benchmark set | Starts with the first build's room and its tape-measured dimensions |
| 16 | A dense path on Macs | Open; depth from the capture app covers interiors meanwhile |
| 17 | What leaves the laptop | The working set, never the originals (section 3) |
| 18 | The field client | Decided: the Studio in Electron *(owner, 2026-11-27)* |
| 19 | Sharing with live lidar scouting | Open; see the [live lidar vision](../../live-lidar/concept/LL-01-vision.md) |
| 20 | One project on two computers | New; open (RC-01, "The project format") |

For the owner:

1. **The coordinator split** (section 3): the Studio coordinates the preview and hands full passes
   to the home engine, amending the 2026-11-23 decision that the X3 always coordinates.
2. **The new libraries** in section 8 marked "New", which no prototype has run.
3. **The capture app's image encoding:** HEIC at high quality, or something else.
4. **Shipping ExifTool and Brush** inside the Studio.
5. **How the capture app reaches the phone:** Xcode on a connected device, or TestFlight with a
   paid Apple Developer account.
6. **The preview's budget** once the first build has measured it (section 4.4).
7. **Shared links:** RC-01 lists them as a surface; this document defers them. Which holds.
8. **The Studio's first platforms:** macOS only first, or macOS and Windows together.
