# RC-02 — Project Concept

**Version:** 0.4 · Draft
**Date:** 2026-12-23
**Audit:** [2026-12-23](../../reference/RC-audit-2026-12-23.md); not marked v1.0: it waits on the owner's confirmation of the architecture choices marked *(proposed)* in RC-04, which RC-02 repeats.
**Inputs:** [RC-01 Vision](RC-01-vision.md) v0.13 · [RC-03 Data Catalog](RC-03-data-catalog.md) ·
[RC-04 Technical Architecture](RC-04-technical-architecture.md) ·
[RC-05 Design System](RC-05-design-system.md) · [brief](RC-brief.md) ·
[Step 0 close-out](../../reference/step0-closeout-2026-11-27.md)

---

## What Recce is

Recce is an open-source photogrammetry engine and studio. It turns photographs into 3D
reconstructions (camera poses, point clouds, meshes, gaussian splats) and shows, while the place
is still in reach, what is covered, what is missing and where to stand to close it. When the gaps
are closed it finishes the reconstruction on whatever machines the person can reach, at home or
rented for a night, and hands it over with a datasheet that says how far it can be trusted: true
size or "size unknown", its frame, where it is solid, inferred or unseen, and how it was made.

It runs on the person's own laptop as the Recce Studio, reaches their home machines over their
own network, and has no Recce cloud.

## The problem it solves

A capture set can only be judged after the capture is over, and by then the place is out of
reach: the diver is back on the boat, the drone's battery is flat, the robot has left the
building, the seller has the keys back. The desktop photogrammetry tools that RAW cameras,
underwater work and large sets depend on answer after the capture, on one large machine. Phone
apps and drone software already show alignment while shooting, but not for that work. Recce
brings the answer between runs to that work (RC-01, "What makes Recce").

Two things started the project (brief §0): robots that need a model they can place back into
their map, at a known scale, with an honest statement of what it does not know; and a
photogrammetrist who bought a €20,000 workstation because 1,500 RAW photographs of an underwater
site would not assemble on a laptop in a day. The owner's complaints about existing tools' output
(brief §0) each got a first number in Step 0: blurry textures, melted geometry, holes, colour
seams, wrong colour underwater, untrustworthy scale, slowness
([Step 0 close-out](../../reference/step0-closeout-2026-11-27.md), "The seven complaints").

## What it covers

| | Covered |
|---|---|
| **Captures** | A phone with the capture app; DSLR and mirrorless RAW; GoPro and other video; drones with GPS and RTK; robots' capture sets; underwater behind a flat port (a dome port later) |
| **Use cases** | The heritage diver, the survey drone, the robot in a hazard, the enthusiast, the estate agent (RC-01) |
| **The work** | Ingest and develop, the preview as photographs arrive, the gap list, the full pass (dense geometry, mesh, texture, splat), scale and accuracy from a toolbox of references, the datasheet and the quality report, exports for tools and robots, shares by link |
| **Machines** | The laptop alone (macOS first, then Linux and Windows); a GPU next to it; the person's home machines over their own network; rented CUDA GPUs for a night |
| **Readers of the result** | A person, through the Studio, the web or a share link (no Recce or account needed); a robot's planner, through `gaps.json` and the capture-set format; an agent, through MCP |

## How it is used

Every capture has five steps (RC-01, "What every capture shares"): plan, capture in runs,
preview as the photographs arrive, the full pass when the gaps are closed, and the hand-over with
the datasheet. The preview is the heart of the product *(owner, 2026-11-29)*: the standard is a
handheld 3D scanner, where the model draws itself as the person moves and the holes stay visibly
empty.

A project holds one place. Its photographs stay ordinary files in the project's folder, one
subfolder per capture run; Recce keeps its own work beside them, as a catalog, and never changes
an original (RC-03 §3).

## The surfaces

| Surface | What it is | Detail |
|---|---|---|
| **Recce Studio** | The web interface and the local engine, packaged in Electron *(owner, 2026-11-27)* | RC-04 §6 |
| **Recce on the web** | The same interface, served by the Recce server to paired clients | RC-04 §6 |
| **Recce server** | Coordinates full passes over render agents, keeps working sets and results, and serves shares; runs at home, on a rented cloud machine, or inside the Studio *(owner, 2026-12-22)* | RC-04 §3 |
| **Shares** | A link anyone can open, anonymous or protected, from the server's share gateway *(owner, 2026-12-22)* | RC-04 §3.2 |
| **Capture app** | iPhone first; photographs with ARKit's pose, intrinsics and depth, sent to the Studio as they are taken; ships from this repository, minimal *(owner, 2026-12-22)* | RC-04 §5 |
| **Station** | The engine beside a robot's operator, receiving capture sets and returning the gap list | RC-01, RC-04 §3 |
| **Render agents** | Do the heavy work on any machine with the agent: the laptop, a home PC, rented GPUs | RC-04 §3.3 |
| **HTTP API, MCP, CLI** | The same verbs for programs, agents and robots | RC-04 §2.4 |

## The design position

- **Quality on the model.** Coverage, confidence and gaps are light, shadow and texture on the
  surface; every claim opens its evidence (RC-05).
- **The engine shows how it works.** The reconstruction builds itself on screen, can be replayed,
  and small labs explain the physics behind a weak capture.
- **AI is optional** *(owner, 2026-11-27)*. Recce is complete without it; a person's own AI,
  connected through MCP, coaches on top, its numbers checked against Recce's.
- **Opinionated defaults, strategies on view.** The engine proposes a workflow and a recipe from
  the evidence and says why; the person can switch or override; strategies are compared side by
  side, and recipe changes are gated on measured scores.

## What Recce is not

Not a cloud service. Not a survey instrument: reconstructions state their limits instead of
claiming a grade. Not the controller of robots or drones: they capture with their own software,
and Recce tells them what is missing. Not dependent on AI (RC-01, "What Recce refuses to be").
Not the live lidar scout, which has its own vision
([LL-01](../../live-lidar/concept/LL-01-vision.md)).

## The data

Everything Recce reads, keeps and hands over is in [RC-03](RC-03-data-catalog.md): the
conventions (right-handed, z up, metres or "model units", four scale states), the capture set
shared with robotics-lab, the project folder and its catalog, the reconstruction model in JSON and
Parquet, and the documents that leave with every reconstruction (datasheet, provenance, gap list,
products).

## The technical position

[RC-04](RC-04-technical-architecture.md) fixes the stack and proposes the shape of the build for
the owner to confirm:

- A Python engine (`recon`) on COLMAP through pycolmap; dense depth on CUDA and HIP render agents,
  gsplat on CUDA; Brush for splats on the laptop (to verify in the build).
- Five modules with one responsibility each *(owner, 2026-12-22)*: the Studio coordinates the
  preview; a Recce server (at home, in the cloud or inside the Studio) coordinates full passes
  over render agents and serves shares.
- Render agents pull leased tasks over HTTP *(proposed)*; data moves by content hash.
- Thin faces over one engine service; one three.js scene with Spark for splats.

## The licence and its boundary

The repository is MIT. Copyleft tools run only as separate programs; restricted model weights are
never shipped; no dataset or capture is ever committed ([licensing](../../LICENSING.md)).
Recipes and settings tuned on the owner's own cameras go to a separate private repository, not
yet created *(owner, 2026-11-26)*.

## Where it starts

The build starts with an object on a table, then a whole room (brief §4). The first build's test
is RC-01's smallest (RC-04 §11): one room at home, two capture runs with the
phone, the preview naming gaps after the first run and the second closing them, the full pass on
one GPU render agent, and the datasheet checked against a measured reference. Then RC-P7, the test of
the central bet that the work splits across machines and a rented GPU.

## What success looks like

RC-01, "What success looks like", holds the full list. In one line each:

- Nobody goes back to a site for a gap Recce could have shown before they left.
- The preview keeps up with the capture, and is right about the gaps.
- The full pass runs on power the person did not buy, at a cost they saw first.
- Every datasheet holds against a reference.
- Photographs and models stay under the person's control.

## What Step 0 proved, and what it did not

Step 0 proved the parts on public datasets: registration on three machines and three architectures,
dense depth on CUDA and HIP, scale from a robot's poses within 0.021%, an agent finding a weak
region from the quality state, mesh and splat together in a browser at 50 to 60 frames a second
([Step 0 close-out](../../reference/step0-closeout-2026-11-27.md)). It did not test the central bet:
splitting the work across machines and a rented GPU (RC-P7) was never run. A room from inside
photographs alone (RC-P10) was not proven, and the preview's speed, photograph by photograph, is
not measured (RC-01, bet 1). RC-02 describes a project whose core is still a bet.

How to read the whole package: [RC-00 Introduction](RC-00-introduction.md).
