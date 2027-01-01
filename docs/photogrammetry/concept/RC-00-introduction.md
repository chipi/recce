# RC-00 — Introduction

**Version:** 0.3 · Draft, audited 2026-12-23
**Date:** 2026-12-23

**Audit:** [2026-12-23](../../reference/RC-audit-2026-12-23.md). No document is marked v1.0; the
audit lists what each one waits on.

---

## What this package is

The concept package says what Recce is, why it has the shape it has, and what the build starts
from. Recce is an open-source photogrammetry engine and studio that shows, while the place is
still in reach, what a capture has covered and what it is missing, then finishes the
reconstruction on whatever power the person can reach, their own or rented, and hands it over with a datasheet that states its limits.

The package was written after Step 0, in which eleven of the thirteen planned prototypes tested the
technology on public datasets and seven mock-ups worked out the product with the owner. Every
measured number it cites comes from one of them; a number marked proposed is a starting value,
not a measurement.

## How to read it

| If you want | Read |
|---|---|
| The idea, in a few pages | [RC-02 Project Concept](RC-02-project-concept.md) |
| What Recce is for and how it feels to use | [RC-01 Vision](RC-01-vision.md) |
| To write code that reads or writes Recce's data | [RC-03 Data Catalog](RC-03-data-catalog.md) |
| To build the engine, the Studio, the capture app or a worker | [RC-04 Technical Architecture](RC-04-technical-architecture.md) |
| To build a screen | [RC-05 Design System](RC-05-design-system.md), with the mock-ups as reference |
| The owner's decisions and where the project came from | [Brief](RC-brief.md), §0 and §4 |
| The evidence behind a number | The [Step 0 close-out](../../reference/step0-closeout-2026-11-27.md) and the prototype's README |
| What the audit found and fixed | [RC audit, 2026-12-23](../../reference/RC-audit-2026-12-23.md) |
| What is true about the architecture now, and the open questions | [RC-TA](../../adr/RC-TA.md) and the [RFCs](../../rfc/index.md) |

Read in order, the package goes from why (RC-01, RC-02) to what (RC-03) to how (RC-04, RC-05).

## The documents

| Document | Status | Says |
|---|---|---|
| RC-00 Introduction | This page | How to read the package |
| RC-01 Vision | v0.13 | Every capture is a one-time chance; the preview first; five use cases; the bets |
| RC-02 Project Concept | v0.4 | The whole project on a few pages |
| RC-03 Data Catalog | v0.3 | Conventions, the capture set, the project on disk, the reconstruction model, the datasheet, the gap list, quality numbers |
| RC-04 Technical Architecture | v0.5 | The stack, where things run, the preview pipeline, the capture app, libraries, the first build, the open questions for Phase 2 |
| RC-05 Design System | v0.3 | Principles, tokens, type, the 3D scene's grammar, components |

Three working documents sit beside them: the [brief](RC-brief.md) (the record of the owner's
decisions and the prototype plan), the [architecture sketch](RC-architecture-sketch.md) (how the
architecture's shape was reached; RC-04 holds where the two differ) and the
[use cases](RC-use-cases.md).

## Glossary

Recce uses the standard terms of photogrammetry first. Its own mission words appear only beside
them: a *sortie* is a capture run, the *debrief* is the quality report, the *brief for the next
sortie* is the gap list; no other military vocabulary (brief, "Name and terminology"). Scale is
always one of four states, and "size unknown" is a real answer. Where older documents (the
architecture sketch, the brief, the use cases) say *worker*, this package says *render agent*.

### Capture

| Term | Meaning |
|---|---|
| **Capture set** | The files one capture run writes: images, depth, a manifest, cameras (RC-03 §2.2); the format shared with robotics-lab |
| **Capture run** | One continuous act of shooting; a project keeps one subfolder per run. Mission word: *sortie* |
| **Capture app** | The iPhone app that takes photographs with ARKit's pose, intrinsics and depth and sends each to a Studio as it is taken |
| **Original** | A photograph as the camera wrote it; it never leaves the person's disk |
| **Prior** | A pose given with a photograph (from a robot, ARKit, GPS or RTK) that the engine weighs and reports on, never trusts silently |
| **Pose source** | Where a prior comes from: `truth`, `belief` or `device` (the value for an ARKit pose is open, RC-03 open 9) |
| **Frame** | A named, right-handed, z-up coordinate system a model is placed in |
| **Scale state** | One of `metric`, `metric-from-priors`, `scaled-by-markers`, `arbitrary`; `arbitrary` reads "size unknown" |
| **Reference** | Something that fixes scale or checks accuracy: markers, a scale bar, control and check points, a known dimension, a reference scan, a colour chart |
| **Working set** | What leaves the laptop for a full pass: developed images at working resolution, the camera solution, the preview's features and pairs; never the originals |

### Reconstruction and quality

| Term | Meaning |
|---|---|
| **Reconstruction** | Camera poses, points and surfaces made from a capture set; a *preview* or a *full* one |
| **Registration** | Finding each photograph's camera pose, with COLMAP or GLOMAP |
| **Preview** | The quick, sparse reconstruction that grows as photographs arrive and is right about the gaps; the Studio coordinates it. Older drafts of RC-01 say *quick pass* |
| **Full pass** | The complete reconstruction at full resolution, run as a job over render agents: registration, dense depth, mesh, texture, splat |
| **Gap list** | The places a capture has not covered, each with where to stand, what to shoot and why; `gaps.json` for a robot. Mission word: *brief for the next sortie* |
| **Coverage** | How many photographs saw a region, from what range and angle |
| **Support** | The coverage number: frames that saw a surface, log-scaled to 32, discounted for one-sided views (RC-03 §6) |
| **Quality state** | The measured numbers per region and reconstruction that an agent can read (RC-03 §5.1) |
| **Datasheet** | The document that leaves with every reconstruction: scale statement, frame, coverage, accuracy, limits, how it was made |
| **Quality report** | The readable report whose every claim opens its evidence. Mission word: *debrief* |
| **Provenance** | The record of how a reconstruction was made: recipe, versions, seeds, machines |
| **Workflow, recipe** | A workflow says which stages run and in what order; a recipe fills each stage with an implementation and parameters; both are versioned YAML |
| **Stage** | One named, versioned step of the pipeline, such as `mesh/tsdf`; its outputs are keyed by a hash of its input hashes, parameters and version (the *cache key*) |
| **TSDF** | A truncated signed distance volume, fused from depth maps into a surface; the preview and the full pass share it |
| **Splat** | A gaussian splat: a scene drawn as many oriented gaussians |
| **Structured model** | A building in parts (walls, floors, openings), each tagged measured, inferred or unknown with a sigma |

### The system

| Term | Meaning |
|---|---|
| **Recce** | The project and the product; short for reconnaissance; also a verb ("recce the wreck") |
| **`recon`** | The engine package and the command |
| **Engine** | The Python package that does all the work; every face calls it and holds no logic of its own |
| **Studio** | The person's workbench: the web UI, the engine and a Recce server, to be packaged in Electron. *Recce Studio* in RC-01 |
| **Recce server** | The program that coordinates full passes, keeps blobs and accepts shares; it runs inside the Studio, on a machine at home, or rented |
| **Coordinator** | The part of the Recce server that accepts jobs, splits them into tasks and leases them out |
| **Store** | The Recce server's content-addressed blobs |
| **Render agent** | A process on any machine that pulls a leased task, runs one stage and returns the outputs by hash. *Worker* in older documents |
| **Job, task, lease** | A job is a full pass; a task is one stage on one piece of work; a lease is an agent's 60-second claim on a task, renewed by heartbeat |
| **Station** | The Studio in a mode for a robot's operator |
| **Share, share gateway** | A share is a link anyone can open; the gateway is the separate process that serves published bundles, read-only |
| **Pairing** | The one-time exchange (a code today, a QR planned) that gives a phone, a Studio or an agent its token |
| **Project, catalog** | A project is a folder that holds one place; its catalog is the SQLite index of its runs and photographs |
| **MCP** | The Model Context Protocol; the way a person's own agent reads Recce's numbers and runs its verbs |
| **E2E-1** | The first end-to-end slice of the build: phone, Studio, preview, full pass, share |

### The process

| Term | Meaning |
|---|---|
| **Step 0** | The prototype and mock-up phase, closed 2026-11-27 |
| **RC-P*n*, RC-M*n*** | A Step 0 prototype or mock-up |
| **Concept package** | RC-00 to RC-05: what the project is, at the idea level |
| **PRD, UXS** | A product requirements argument for one experience; a static visual contract for one surface |
| **RFC, ADR** | An open technical question with alternatives; a settled decision with its rationale, append-only |
| **RC-PA, RC-IA, RC-TA** | The product, information-architecture and technical reference documents |
| **Closing evidence, gate** | The evidence that closes an RFC, and the point in the build where it appears |

## The prototypes and mock-ups

| Prototypes (RC-P1 to RC-P13) | Mock-ups (RC-M1 to RC-M7) |
|---|---|
| The eleven that ran live in `prototypes/RC-P<n>-<slug>/`, each with a README stating its "proven when" criterion and its result, and most with what it did not cover. RC-P7 has no folder; RC-P11 is the capture app in `apps/ios/` | Live in `mockups/RC-M<n>-<slug>/`, each with the owner's verdict per concept |
| Nine proven, one partly, one not proven, two that did not run in Step 0: RC-P7 (distribution, the central bet) waits for the build; RC-P11 (the capture app) is built and pairs with a Studio, and its device checks are open | Seven built, every concept kept; RC-M8 (the phone's capture view) follows the capture app |

Prototypes made after Step 0 follow the same form and are not in this table:
[RC-P14, a quick shape](https://github.com/chipi/recce/tree/main/prototypes/RC-P14-quick-shape)
(2026-12-31);
[RC-P15, surveyed points in the solve](https://github.com/chipi/recce/tree/main/prototypes/RC-P15-points-in-the-solve)
(2027-01-01).

Where the package and a prototype's README disagree about a measurement, the README holds and the
package is corrected.

## How this package was made

The owner set the direction in conversation; an AI coding agent working for the owner wrote the prototypes,
the mock-ups and these documents; an advisor model reviewed each document as it was finished, and
the owner decided what the reviews raised. Decisions are dated and attributed in the brief.

## What is not in this package

- **The live lidar scout**, a sister product with its own vision
  ([LL-01](../../live-lidar/concept/LL-01-vision.md)).
- **Formal specifications** (PRDs, RFCs, ADRs, UX specs). They live in `docs/prd`, `docs/rfc`,
  `docs/adr` and `docs/uxs`. The three reference documents ([RC-PA](../../prd/RC-PA.md),
  [RC-IA](../../uxs/RC-IA.md), [RC-TA](../../adr/RC-TA.md)) and nineteen RFCs exist; no PRD or UX
  spec is written yet.
- **Data.** No dataset or capture is in the repository; they live in a local cache
  (`RECCE_DATA_DIR`).
- **Tuned recipes and per-device settings**, which go to a separate private repository, not yet created.
