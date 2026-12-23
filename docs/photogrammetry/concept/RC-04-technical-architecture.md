# RC-04 — Technical Architecture

**Version:** 0.4 · Draft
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
   different (brief §1). A dense mesh from photographs alone needs a CUDA or HIP agent (section
   2.3).
3. **Nothing leaves without a statement.** Every result carries its frame, scale state, coverage
   and provenance (RC-03 §5).
4. **The originals never leave the person's disk** *(owner, 2026-11-27; RC-01)*. The Studio does
   all RAW processing locally and sends only what the reconstruction needs.
5. **The licensing boundary** ([licensing](../../LICENSING.md)). MIT code; copyleft tools only as
   separate processes; restricted weights never shipped; no data in the repository.
6. **Private by default.** Interiors and robot captures stay on the person's machines; renting a
   GPU needs a human's go each time.
7. **Whatever hardware the person has.** Metal on a Mac, CUDA on x86 or ARM, AMD through HIP or
   Vulkan, or only a CPU; nothing assumes an NVIDIA box. Step 0 measured all four GPU platforms on
   the owner's machines (an M4 Pro, a GB10, an X3).
8. **The engine is the product; the faces are thin.** The Studio, the web, the HTTP API, the MCP
   server and the CLI call one engine service and hold no logic of their own.

## 2. Stack decisions

### 2.1 Engine: Python 3.12, one package

The engine is the Python package `recon` in `src/recon`, managed with `uv`, linted with `ruff`,
tested with `pytest` (as today). Python because the registration core (pycolmap), the GPU stages
(PyTorch, gsplat), RAW decoding (rawpy) and Open3D are Python-first, and every prototype ran in
it *(Step 0)*. The on-disk formats are language-neutral (RC-03), so a Rust coordinator or agent
stays possible; it is reconsidered only on a measurement that Python is the bottleneck, which the
preview's latency measurements (section 4.4) and RC-P7 provide *(proposed; answers sketch Q1)*.

### 2.2 Registration: COLMAP through pycolmap

pycolmap 4.2 gives COLMAP's SIFT, matching, incremental mapper and global mapper (GLOMAP's, as
`pycolmap.global_mapping`) from one package *(Step 0, RC-P1)*. Global mapping is the default for a
whole set at once: 3–4 times faster than incremental in RC-P1's mapping step, with the same pose
accuracy, but about twice the reprojection error (mean 1.9–2.9 px against 1.1–1.3 px) and a long
tail whose cause is unknown. So a global bundle adjustment follows it, and the recipe's fallback
re-runs incremental mapping on the photographs it leaves out. The incremental mapper is the
default for the preview of photographs without device poses, which adds them one at a time
(section 4); with device poses the preview places photographs by those poses and matching checks
them ([ADR-0001](../../adr/ADR-0001-preview-poses-from-the-device.md)).

Packaging *(Step 0)*: PyPI's `pycolmap` wheels are CPU-only (Linux x86_64, macOS arm64, Windows);
PyPI's `pycolmap-cuda12` covers CUDA on Linux x86_64, rented machines; CUDA on Linux aarch64
uses conda-forge's CUDA build, as RC-P1 and RC-P2 did on the GB10.

### 2.3 Dense, mesh, texture, splat

| Stage | Default | Where it runs | Basis |
|---|---|---|---|
| Dense depth | COLMAP PatchMatch stereo (`pycolmap.patch_match_stereo`) | CUDA agents; AMD GPUs through COLMAP's HIP backend in a ROCm container | RC-P2: 38 views at 2000 px in 1,169 s on a GB10 (CUDA), 3,205 s on an X3 (HIP) |
| Mesh from a dense cloud | COLMAP's Delaunay meshing | Agents with conda-forge's pycolmap or a COLMAP program; PyPI's wheel has only Poisson, untested there | RC-P4 meshed with it; pycolmap's Poisson aborted there. Open3D's Poisson is untested *(to verify)* |
| Mesh from depth | Open3D TSDF fusion (`UniformTSDFVolume`) | Any | RC-P10 (`ScalableTSDFVolume` returned no surface) |
| Texture | mvs-texturing (`texrecon`, BSD-3), as an external program | Any agent (CPU) | RC-P4 textured with it: 52.5 s, 16.2% of faces unseen, 89.2% of the area from one photograph. Its quality is what is open |
| Splat, CUDA | gsplat 1.5 | CUDA agents | RC-P2, RC-P4 |
| Splat, laptop | Brush (Apache-2.0, wgpu: Metal, Vulkan), as an external program | Macs and machines with Vulkan | Tools overview; not run in Step 0 *(to verify in the build, including a headless mode)* |
| Learned first pass | MapAnything, Apache checkpoint, an optional stage behind the agreement check | CUDA agents with enough memory | RC-P8: never sets scale |
| Underwater | Refractive COLMAP's flat- and dome-port models (New BSD), as a separate program *(to verify; not run in Step 0)* | Agents that have it | RC-P12 modelled a flat interface with AquaMVS's calibration: +0.017% scale |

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
| Web UI | SvelteKit 2 with Svelte 5, Vite, static build served by the engine | *(owner, 2026-12-22)* |
| 3D scene | three.js with Spark for splats, one scene for cameras, points, meshes and splats | RC-P6 |
| Studio | Electron wrapping the web UI and starting the local engine | *(owner, 2026-11-27)*; macOS first, then Linux and Windows *(owner, 2026-12-22)* |
| Engineering view | A Rerun recording export | RC-P6 |

### 2.5 Stores

| Store | Choice | Basis |
|---|---|---|
| Project catalog | SQLite, one per project, `recce/catalog.sqlite` (RC-03 §3.2) | *(proposed; answers sketch Q3)*: a project is a folder that copies |
| Engine state (agents, tasks, leases, jobs) | SQLite in `$RECCE_DATA_DIR/engine.sqlite` on each machine that coordinates | *(proposed)*: one writer per machine; no Postgres to run |
| Large tables | Apache Parquet through pyarrow | RC-03 §4 |
| Artifacts | Content-addressed files in `$RECCE_DATA_DIR/cache/<sha256[:2]>/<sha256>` (default `~/.cache/recce/cache/`); keep-class objects in the project folder | *(proposed; answers sketch Q2)*: no object store until a rented pool needs staging |

## 3. Modules and where they run

The owner's direction *(owner, 2026-12-22)*: a relatively simple product, thought of as a system
anyone can run with what they have. Work in the field with what is at hand, send the heavy work
to a machine at home or a rented one, have a coordinator, and split the system into modules with
one responsibility each. Five modules: the capture app, the Studio, the station, the Recce
server (with four parts) and the render agent. The same server program runs on any machine.

```mermaid
flowchart LR
  subgraph Field["In the field"]
    PH["Capture app<br/>takes photographs with pose"]
    ST["Studio<br/>the person's workbench:<br/>projects, develop, preview"]
  end
  subgraph Server["Recce server (built into the Studio,<br/>on a machine at home, or rented)"]
    CO["Coordinator<br/>jobs, tasks, placement"]
    SO[("Store<br/>working sets and results by hash")]
    WEB["Web<br/>jobs and results"]
    SH["Share gateway<br/>public, read-only"]
  end
  subgraph Agents["Render agents (any machine)"]
    A1["The laptop"]
    A2["A home machine"]
    A3["Rented GPUs"]
  end
  V["Anyone with a share link"]
  PH -- "photos as taken" --> ST
  ST -- "full-pass job + working set" --> CO
  CO --> SO
  CO -- "tasks (agents pull)" --> A1 & A2 & A3
  A1 & A2 & A3 -- "outputs by hash" --> SO
  SO -- "results, datasheet, gap list" --> ST
  ST -- "publish a share" --> CO
  CO -- "bundle" --> SH
  V -- "browser, nothing to install" --> SH
```

| Module | Responsibility | Runs on | Never does |
|---|---|---|---|
| **Capture app** | Takes photographs with ARKit's pose, intrinsics and depth; sends each to a Studio as it is taken | The phone | Reconstruct; talk to the server |
| **Studio** | The person's workbench: the project folder and its catalog, import, develop, **the preview** and the gap list, starting full passes, publishing shares | The laptop | Hand originals to anyone (constraint 4) |
| **Coordinator** (in the Recce server) | Accepts a full-pass job, splits it into tasks, places each on a render agent by capability, cost and privacy, retries lost tasks, assembles the result | The Recce server | Run the preview; hold a project's catalog |
| **Store** (in the Recce server) | Working sets, intermediate outputs and results, by hash; deletion with a receipt | The Recce server | Hold originals |
| **Web** (in the Recce server) | Jobs and results for the person | The Recce server | Serve anyone but paired Studios and the person's own login |
| **Share gateway** (in the Recce server, its own process) | Serves published shares to anyone with the link, read-only | The Recce server | Serve anything not published; reach the store or the coordinator |
| **Render agent** | Runs one stage on one piece of work: pulls a task, fetches inputs by hash, returns outputs by hash | Any machine with the agent installed: the laptop, a home PC with or without a GPU, a rented GPU | Know about projects, people or shares |
| **Station** | The Studio in a mode for a robot's operator: receives capture sets, runs the preview, returns the gap list | Beside the operator, or on the robot | Steer the robot |

**Who coordinates what** *(owner, 2026-12-22)*:

- **The preview** is coordinated by the Studio that holds the project, always. It is where the
  photographs land, every second counts, and in the field there may be no connection.
- **A full pass** is a job the Studio hands to a Recce server, whose coordinator spreads it over
  render agents and returns the results. The laptop can close meanwhile, unless the server is the
  Studio's own.

### 3.1 Deployments

One program, three places, and a person picks what fits what they own:

| Deployment | Who it suits | What runs where |
|---|---|---|
| **The laptop alone** | Anyone, to start; the field with no connection | The Studio with its built-in server and a render agent on the laptop. The full pass runs as far as the laptop's hardware allows (section 2.3) |
| **Laptop and a machine at home** | Someone with an always-on PC, with or without a GPU | The Recce server and a render agent on the home machine; more agents on any other machine they own |
| **Laptop and a rented server** | Someone with no machine at home, or a job too large for theirs | The Recce server on a rented cloud machine for the job, destroyed with its disk afterwards, with rented GPU agents |

Any of the three adds rented GPU agents for a large job, with the person's go each time. A project
marked `stays_home` never goes to rented machines. The owner's own deployment is the second: the
server on the X3, an agent on the GB10 (hardware and parallelism note).

**Connecting** *(proposed)*. Recce assumes no particular network: a home network, a VPN the
person already uses (Tailscale, WireGuard) or a public address all work the same way.

- **The server's own authority.** At first start a server makes a private certificate authority,
  signs its own certificate and its clients' with it; clients pin that authority, so the server
  can renew its certificate without breaking any pairing.
- **Pairing.** The person starts pairing on the server; it shows a one-time code or QR, valid
  for minutes and for one use, and the pairing listener is open only then, rate-limited per
  address. The Studio or the agent receives a client certificate.
- **The private API** asks for a client certificate during the TLS handshake (mutual TLS), so an
  unpaired request never reaches the application.
- **Unpairing.** The server lists its paired clients (name, fingerprint, paired at, last seen);
  the person removes one and its certificate is refused from then on. A Studio's certificate
  lasts until removed; a rented agent's expires with its job.
- **Browsers** do not carry client certificates: the web module admits the person by a login they
  set (a password or a passkey) over the same TLS, with a session cookie.
- **A rented server** gets its authority's fingerprint to the Studio through the provisioning run
  that created it, and is destroyed with its disk when the job ends, so no working set outlives it.
- **Rented agents and a server at home.** A server behind a home router is reachable by rented
  agents through the person's VPN if they use one, through an outbound tunnel to a relay (as the
  share gateway, section 3.2, with mutual TLS end to end), or through one port the person opens;
  chosen per deployment. The owner's first build uses the owner's VPN.

Results, datasheet and gap list come back to the project when the Studio next reaches the server.
The server keeps job records, the working set by hash and the results; the project catalog stays
in the project folder. How one project stays in step on two computers is open (section 12).

**What leaves the laptop** *(owner, 2026-11-27)*: the working set, never the originals: the
developed images at the full pass's working resolution, the camera solution, and the preview's
features and pairs. When an original must travel (full-detail texture, colour corrected by range
underwater) is open in RC-01, and decided with the first project that needs it.

### 3.2 Shares

A share is a link the person sends to someone without Recce (a buyer, a friend, an archaeologist),
who opens the model in a browser *(owner, 2026-12-22)*. Viewers install nothing and have no
account, so the share gateway is the one part of the system meant for the open internet.

- **Publishing copies, it does not expose.** The Studio publishes to its Recce server; the server
  hands the bundle to the gateway, which accepts bundles only from its own server and has no write
  route for viewers. The gateway serves bundles and nothing else; it has no route to the store,
  the coordinator or the web.
- **The bundle is built from an allow-list** *(proposed)*: the chosen products reduced for the
  web (a mesh, a splat), the presentation's camera path, and the "About this model" card's fields
  from the datasheet (scale statement, coverage, accuracy, limits with photo ids replaced by
  numbers). Photographs go only if the person adds them, with their EXIF stripped. The
  georeference is left out unless the person opts in. File names, paths and notes never go.
- **Two kinds** *(owner, 2026-12-22)*: **anonymous** and **protected**. What makes them hold:
  - an unguessable link: at least 128 random bits in the path, and the gateway never lists
    bundles *(built)*;
  - a password, checked by the gateway with a slow hash, rate-limited per link, then a
    short-lived cookie *(built, 2026-12-23)*. The server keeps a per-share salt and an scrypt hash
    (N=2^15, r=8, p=1, 32 MiB), never the password. The gateway asks on a small form and allows 5
    wrong passwords per share in 5 minutes, then answers 429 until the window passes; the counts
    live in the gateway's memory, so a restart clears them. A right password sets a signed cookie
    for one hour, scoped to that share's path (HttpOnly, SameSite=Strict, Secure over TLS), and
    the key that signs it is kept beside the bundles so cookies outlive a restart. The password
    also guards the share's data files, not only its page;
  - an invite: a per-recipient token, revocable on its own *(proposed; not built)*;
  - expiry, enforced by the gateway, not only by the publisher *(built, 2026-12-23)*. A share
    carries an optional lifetime (1 second to 365 days); the gateway answers 410 with a short page
    once it has passed, and the server's share listing marks the share expired. The Studio offers
    never, 1 day, 7 days or 30 days. An expired share's bundle stays on disk until it is revoked;
  - revoking deletes the bundle *(built)*, with its settings and view count. Deleting a project
    revokes all its shares, and the deletion receipt lists them (RC-03 §8) *(proposed)*.
- **View counts** *(built, 2026-12-23)*: the gateway counts the opens of each share's index page,
  not every asset, and a protected share counts only after the password. The count is written
  atomically beside the bundles, so a restart keeps it; the server lists it and the Studio shows
  it per share. A reload counts again, and the gateway keeps no viewer identity. The gateway runs
  as one process per bundles directory: the view counter's lock and the password rate limit are
  per process, so a second gateway on the same directory could lose counts and double the
  allowed guesses.
- **Reaching the internet** depends on the deployment *(proposed)*. A rented server has a public
  address, and its gateway listens there. A server at home needs a way in: the gateway opens an
  outbound tunnel to a public relay the person chooses, so no port opens on the home router. The
  laptop alone cannot share; the Studio queues the share until it reaches a server.
- **A `stays_home` project** asks before its first share, since a share leaves home by design.
- No viewer analytics beyond counts the person can see; no Recce-run service in between.

### 3.3 Render agents

A render agent is what the sketch calls a worker.

**Agents pull** *(proposed; the sketch §9 leaning, which RC-P7 confirms)*. An agent pairs with a
server, registers its backends, memory, installed stage implementations and availability, then
pulls leased tasks over HTTPS. A lease is 60 seconds, renewed by heartbeat; a task whose lease
lapses is offered again. Tasks are idempotent: their outputs are named by the cache key (RC-03
§1), so a repeated task finds its result in the cache. Pulling means an agent needs only to reach
its server, never the other way round, so an agent behind a home router or on a rented machine
works the same. Ray is reconsidered only if RC-P7 shows the own protocol outgrowing one module.

**Data moves by hash.** An agent fetches inputs from the store by hash and caches them.

**Rented render agents** come from OpenTofu declarations in `infra/`, pair with the server using a
key that expires with the job, run the same agent container as any CUDA agent, and are destroyed
with their disks after the job. Starting a pool needs a human's go; an agent may propose one. The
provider is chosen when RC-P7 runs; the [GPU rental spec](../../wip/gpu-rental-p7.md) was written
for a push over SSH and changes to the pull protocol then *(proposed: OpenTofu over Terraform, for
its open licence; sketch Q12)*.

**Agent packaging.** Container images per backend: CUDA x86_64 (PyPI's `pycolmap-cuda12`, torch,
gsplat), CUDA arm64 (conda-forge's CUDA pycolmap and the CUDA toolkit, since gsplat compiles its
kernels against `nvcc` on first import, RC-P2), ROCm for AMD GPUs (COLMAP's HIP build, RC-P2), and
CPU; a native install on Macs. An agent on a machine whose GPU is shared advertises itself only
while the GPU is free.

## 4. The preview

The preview is the product's centre (RC-01, "The preview first"). It is a deliberate compromise:
quick, sparse and right about the gaps.

### 4.1 One photograph arriving

With a device pose ([ADR-0001](../../adr/ADR-0001-preview-poses-from-the-device.md)), the
photograph is placed at that pose when it lands and, where it carries depth, integrated into a
TSDF surface (the full pass's `mesh/tsdf`, run incrementally); steps 2–4 below then confirm it
and measure its agreement with the device, and a disagreement is a warning, never a hidden
photograph. Without a device pose, the steps below build the preview.

Placing a photograph takes milliseconds and matching it about a second, so they run on separate
workers: one places photographs in upload order as they arrive, one matches them in the same
order and may lag, and one re-extracts the surface, with at most one extraction waiting. With
more than three photographs waiting to be matched, a photograph the device placed is left
unchecked (`not_checked`), so confirmation stays seconds behind the walk instead of minutes.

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
   model. With depth, coverage is measured on the TSDF surface: how many photographs saw a region,
   from what range and angle. A sparse preview has no surface, so its coverage is RC-P3's
   per-region coverage over the sparse points *(proposed; the rule's thresholds are open, RC-03)*.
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
| Image encoding | A setting in the app *(owner, 2026-12-22)*. The still arrives as an 8-bit YCbCr pixel buffer and the app encodes it. Default: HEIC at high quality (about 2–3 MB at 12 MP), the best compromise that streams photograph by photograph; the set says `lossy: true`. Options: JPEG (larger, and what an Android app writes, since not every Android phone encodes HEIC) and lossless PNG (about 20 MB, for a capture saved and sent at the end of the run). The engine reads all three |
| Per photograph | Image, pose as ARKit gives it, intrinsics, tracking state, depth and confidence, exposure (RC-03 §2.3) |
| Pairing | The Studio shows a QR code with every address it can be reached on, a one-time token and its certificate fingerprint; the app pins that certificate; the QR is shown again when the Studio's network changes |
| Transport | HTTPS to the Studio over the local network (a Wi-Fi network, or the phone's own hotspot in the field) or a VPN the person uses; one request per photograph as it is taken; a local queue that survives a lost connection; the manifest and cameras at the end of the run |
| On screen, first version | Pairing, the camera, the shutter, photographs taken and acknowledged, the tracking state (RC-05 §9); the Studio shows the preview |
| Later | The preview on the phone (RC-M8), guided capture from the gap list |
| Tests | XCTest for the capture-set writer against the engine's JSON Schemas |

The app writes nothing the engine would have to guess: it writes ARKit's convention as-is and
states it (`pose_convention`); the engine converts and records the conversion.

Verified on the device in the first build: the still's resolution on the iPhone 15 Pro (12 MP is
expected, not 48 MP or ProRAW); that `sceneDepth` is present on the high-resolution frame; iOS's
local-network permission prompt (`NSLocalNetworkUsageDescription`) and whether an address on a VPN
triggers it; the hotspot case.

## 6. The Studio

The Studio is the web UI, the engine and a built-in Recce server, packaged in Electron *(owner, 2026-11-27)*.

- **Processes.** Electron's main process starts the engine as a child process on 127.0.0.1 with a
  random port and a per-launch token, waits for its health check, and opens the window on the
  engine's UI. Closing the Studio stops the engine, unless a job is running, in which case the
  Studio asks.
- **The phone's door.** The engine also listens on the local network or VPN interface, with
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
- **Recce on the web** is the same UI served by the Recce server's web module, behind the
  person's own login (section 3.1). Shares are the share gateway's (section 3.2).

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
  coord/                # the coordinator: jobs, tasks, leases, placement
  agent/                # the render agent
  share/                # the share gateway, its own process
apps/studio/            # the web UI and the Electron shell
apps/ios/               # the capture app
agents/                 # container files per backend
infra/                  # OpenTofu for rented pools
tests/                  # unit, integration, slow (datasets, GPUs)
prototypes/  mockups/  docs/  scripts/
```

`apps/`, `agents/` and `infra/` are created when their first file lands, and AGENTS.md's layout
table gains them then.

## 8. Libraries

The owner approved every library in this table *(owner, 2026-12-22)*. The table marks which ones a
prototype already ran and which are new here. The Python libraries are in `pyproject.toml` since
2026-12-22: the core as the package's dependencies, torch and gsplat as the `gpu` extra (so the
Studio's engine on a Mac installs neither), hypothesis in the `dev` group. The rest arrive with the
code that needs them: MapAnything as an optional plug-in, the UI and Playwright with `apps/studio/`,
the external programs per machine or inside the Studio.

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
| Service | fastapi, uvicorn, httpx | MIT, BSD-3, BSD-3 | Engine service, agent client | New |
| Agents | mcp | MIT | MCP server | RC-P3 |
| Export | rerun-sdk | MIT or Apache-2.0 | Engineering view | RC-P6 |
| GPU agent | torch, gsplat | BSD-3 with bundled Apache and MIT parts; Apache-2.0 | Splat training | RC-P2, RC-P4 |
| Optional | MapAnything (Apache checkpoint) | Apache-2.0 | Learned first pass | RC-P8 |
| Programs | mvs-texturing (`texrecon`), Brush, Refractive COLMAP, COLMAP's CUDA and HIP builds | BSD-3, Apache-2.0, New BSD, BSD-3 | Texture, laptop splat, underwater, dense | `texrecon` RC-P4; COLMAP builds RC-P2; Brush and Refractive COLMAP new |
| UI | svelte, @sveltejs/kit, vite, three, @sparkjsdev/spark, electron | MIT | Studio and web | three and Spark RC-P6; the rest new |
| Fonts | IBM Plex Sans, Mono, Serif (`@fontsource/ibm-plex-*`) | SIL OFL-1.1 | Shipped with the Studio (RC-05 §3) | The mock-ups, from Google Fonts; bundled since 2026-12-23 |
| Icons | Phosphor (`phosphor-svelte`) | MIT | Light weight, fill for a selected state (RC-05 §3) | New, 2026-12-23 |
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
- **Security.** Only the share gateway serves the open internet, read-only (section 3.2). The
  Studio's engine listens on loopback, and on the local network only during a capture session with
  a paired phone (TLS and the pairing token). The Recce server's private API answers only paired
  Studios and agents (mutual TLS, section 3.1), whatever network it sits on.
- **Determinism.** Seeds are recorded; GPU stages that are not deterministic say so in
  provenance (RC-03 §5.3).
- **Deletion** reaches every copy, shares included, and ends with a receipt (RC-03 §8).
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
4. **The full pass** runs on a Recce server with one GPU render agent (in the owner's deployment, the server on the X3 and the agent on the GB10 in its free window, or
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
| 4 | Agent protocol | Own pull protocol, 60 s leases (section 3.3); Ray revisited on RC-P7 |
| 5 | Partitioning large registrations | Open; RC-P7 |
| 6 | Metal and ROCm coverage | Measured in Step 0 (section 2.3); Brush on Metal to verify |
| 7 | Texturing | mvs-texturing, from RC-P4; its quality against the seven complaints is open |
| 8 | Refraction | Refractive COLMAP as a separate program (section 2.3); housing ports, flat and dome, untested |
| 9 | The develop module | rawpy route *(Step 0, RC-P5)*; lens correction and preset format open |
| 10 | Splat renderer, point LOD | Spark *(Step 0, RC-P6)*; the point LOD format open |
| 11 | Capture advice | Layered (sketch §9); the next-best-view method open |
| 12 | Rented agents | OpenTofu; the provider and the access rule when RC-P7 runs |
| 13 | When renting pays | RC-P7 |
| 14 | Recipe selection | Open; the first build proposes `object-walkaround` and `interior` and says why |
| 15 | The benchmark set | Starts with the first build's room and its tape-measured dimensions |
| 16 | A dense path on Macs | Open; depth from the capture app covers interiors meanwhile |
| 17 | What leaves the laptop | The working set, never the originals (section 3) |
| 18 | The field client | Decided: the Studio in Electron *(owner, 2026-11-27)* |
| 19 | Sharing with live lidar scouting | Open; see the [live lidar vision](../../live-lidar/concept/LL-01-vision.md) |
| 20 | One project on two computers | New; open (RC-01, "The project format") |

Decided by the owner on 2026-12-22, from the questions of v0.2:

- The modules of section 3, with the Studio coordinating the preview and a Recce server
  coordinating full passes; the server runs inside the Studio, on a machine at home, or rented.
- Recce is a relatively simple product, designed as a system anyone can run with what they have;
  the owner's own machines are one deployment, not the design (section 3.1).
- All the libraries in section 8, including those marked "New".
- The Studio ships ExifTool, Brush and the IBM Plex fonts.
- The capture app's image encoding is a setting; HEIC at high quality by default.
- TestFlight, under the owner's Apple Developer account.
- Shares come from the Recce server's share gateway, anonymous or protected, and do not assume
  the viewer has anything installed.
- Platforms: macOS first, then Linux and Windows.
- SvelteKit for the web UI.

Still open for the owner:

1. **The preview's budget** once the first build has measured it (section 4.4).
